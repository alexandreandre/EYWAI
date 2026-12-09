"""
Providers — storage, attestations de salaire, calendrier, événements familiaux.

Implémentations des interfaces du domain. Utilise uniquement app.core et
app.modules.absences.infrastructure (evenements_familiaux).
"""

from __future__ import annotations
from app.core.logging import get_logger

logger = get_logger("modules.absences.infrastructure.providers")

import calendar as cal_module
from datetime import date
from typing import Any, Dict, List, Optional

from app.core.database import supabase

from app.modules.absences.domain.enums import (
    IJSS_ELIGIBLE_TYPES,
    type_calendrier_projete,
)
from app.shared.domain.absence_calendar import (
    ABSENCE_TYPE_TO_CALENDAR_TYPE,
    ORIGINE_ABSENCE,
    TYPES_REMPLACES_PAR_UN_ARRET,
    strip_server_owned_keys,
)
from app.modules.absences.domain.jour_rendu_au_planning import (
    TYPES_TRAVAIL,
    heures_connues,
    heures_jour_temps_plein,
    jour_rendu_au_planning,
)
from app.modules.schedules.domain.conflits_arret import TYPE_MI_TEMPS_THERAPEUTIQUE
from app.shared.domain.employment_rules import is_forfait_jour
from app.modules.absences.domain.interfaces import (
    ICalendarUpdateService,
    IEvenementFamilialQuotaProvider,
    IStorageProvider,
)
from app.modules.absences.infrastructure.evenements_familiaux import (
    get_events_disponibles,
    get_solde_evenement,
)

BUCKET_LEAVE_ATTACHMENTS = "leave_attachments"


class StorageProvider(IStorageProvider):
    """URLs signées et téléchargement Supabase Storage."""

    def create_signed_upload_url(self, path: str, bucket: str) -> str:
        resp = supabase.storage.from_(bucket).create_signed_upload_url(path)
        url = resp.get("signedUrl") or resp.get("signedURL")
        if not url:
            raise RuntimeError(f"Clé signed URL non trouvée: {resp}")
        return url

    def create_signed_urls(
        self, paths: List[str], bucket: str, expiry_seconds: int = 3600
    ) -> Dict[str, str]:
        if not paths:
            return {}
        response = supabase.storage.from_(bucket).create_signed_urls(
            paths, expiry_seconds
        )
        if isinstance(response, dict) and response.get("error"):
            return {}
        url_map = {}
        for path, item in zip(paths, response):
            url = item.get("signedURL") or item.get("signedUrl")
            if url:
                url_map[path] = url
        return url_map

    def create_signed_url(
        self,
        path: str,
        bucket: str,
        expiry_seconds: int = 3600,
        download: bool = False,
    ) -> Optional[str]:
        options = {"download": True} if download else {}
        resp = supabase.storage.from_(bucket).create_signed_url(
            path, expiry_seconds, options
        )
        if not resp:
            return None
        return resp.get("signedURL") or resp.get("signedUrl")

    def download(self, bucket: str, path: str) -> Any:
        return supabase.storage.from_(bucket).download(path)


class CalendarUpdateProvider(ICalendarUpdateService):
    """Mise à jour employee_schedules.planned_calendar après validation absence."""

    def _day_entry(
        self,
        day: int,
        calendar_type: str,
        heures: float,
        *,
        arret_type: Optional[str] = None,
        subrogation_active: Optional[bool] = None,
        nombre_enfants: int = 0,
        historique_arrets_annee: Optional[List[Dict[str, Any]]] = None,
        origine: Optional[str] = None,
    ) -> Dict[str, Any]:
        entry: Dict[str, Any] = {
            "jour": day,
            "type": calendar_type,
            "heures_prevues": heures if calendar_type == "travail" else 0,
        }
        # Marqueur de provenance : une régénération de planning ne doit pas
        # effacer un jour issu d'une absence validée. Réservé aux jours de
        # l'absence — les jours de remplissage « travail » de la branche
        # « mois non planifié » n'en portent pas, sinon tout le mois serait
        # gelé contre les régénérations.
        if origine:
            entry["origine"] = origine
        if calendar_type == "arret_maladie" and arret_type:
            self._appliquer_meta_arret(
                entry,
                arret_type=arret_type,
                subrogation_active=subrogation_active,
                nombre_enfants=nombre_enfants,
                historique_arrets_annee=historique_arrets_annee,
            )
        return entry

    def _appliquer_meta_arret(
        self,
        entry: Dict[str, Any],
        *,
        arret_type: Optional[str],
        subrogation_active: Optional[bool] = None,
        nombre_enfants: int = 0,
        historique_arrets_annee: Optional[List[Dict[str, Any]]] = None,
        date_debut_arret_reel: Optional[str] = None,
        date_fin_arret_reel: Optional[str] = None,
    ) -> None:
        """Pose les métadonnées d'arrêt sans changer type/heures.

        Utilisé à la conversion (jours travaillés) ET sur les jours non
        travaillés de la période (week-end/repos/férié) : ces derniers
        gardent leur type pour ne pas déclencher une retenue 7 h, mais
        portent les bornes calendaires pour le moteur maintien/IJSS/
        prévoyance — y compris un mois qui ne contient que le week-end
        de débordement de l'arrêt.
        """
        if arret_type:
            entry["arret_type"] = arret_type
            entry["subrogation_active"] = (
                True if subrogation_active is None else bool(subrogation_active)
            )
            entry["nombre_enfants"] = int(nombre_enfants or 0)
            if historique_arrets_annee:
                entry["historique_arrets_annee"] = historique_arrets_annee
        if date_debut_arret_reel:
            entry["date_debut_arret_reel"] = date_debut_arret_reel
        if date_fin_arret_reel:
            entry["date_fin_arret_reel"] = date_fin_arret_reel

    @staticmethod
    def _appliquer_motif(
        entry: Dict[str, Any],
        motif_absence: Optional[str],
        periode_absence: Optional[Dict[str, str]],
    ) -> None:
        """Motif et bornes d'un congé parental d'éducation sur un jour converti
        (clés serveur) : le calendrier l'affiche, le moteur en tire le libellé
        de la retenue et la DSN le motif 632."""
        if not motif_absence:
            return
        entry["motif_absence"] = motif_absence
        if periode_absence:
            entry["periode_absence"] = dict(periode_absence)

    @staticmethod
    def _jours_d_une_autre_absence(employee_id: str) -> set[str]:
        """Jours (ISO) d'une demande validée autre qu'un arrêt qui écrit le
        calendrier (congé, RTT, récupération, sans solde…) : ils lui restent."""
        resp = (
            supabase.table("absence_requests")
            .select("type, selected_days, heures_par_jour")
            .eq("employee_id", employee_id)
            .eq("status", "validated")
            .execute()
        )
        return {
            str(d)[:10]
            for r in resp.data or []
            # Prise en heures : la journée reste celle du planning.
            if not r.get("heures_par_jour")
            and r.get("type") not in IJSS_ELIGIBLE_TYPES
            and type_calendrier_projete(str(r.get("type") or ""))
            for d in r.get("selected_days") or []
        }

    def update_calendar_from_days(
        self,
        employee_id: str,
        days: List[date],
        absence_type_str: str,
        *,
        arret_type: Optional[str] = None,
        subrogation_active: Optional[bool] = None,
        nombre_enfants: int = 0,
        historique_arrets_annee: Optional[List[Dict[str, Any]]] = None,
        demi_journees: Optional[Dict[str, str]] = None,
        adopter_jours_deja_types: bool = False,
        photos_avant: Optional[Dict[str, Dict[str, Any]]] = None,
        motif_absence: Optional[str] = None,
        periode_absence: Optional[Dict[str, str]] = None,
    ) -> List[tuple]:
        """Projette l'absence au planning. Rend les mois créés pour elle dont
        les autres jours sont à saisir (contrat dont la journée n'est pas sûre)."""
        # adopter_jours_deja_types : saisie RH directe au CALENDRIER — le jour
        # est DÉJÀ typé comme la cible quand la demande auto-créée se projette.
        # Sans adoption, la projection le sautait (ni conversion ni
        # rafraîchissement) et le jour restait ORPHELIN : pas d'origine
        # 'absence' (donc écrasable par copie de mois / apply-model) et pas de
        # photo entree_avant_absence (donc annulation sans restauration).
        # photos_avant : {"2026-07-14": {"type": ..., "heures_prevues": ...}}
        # — l'état du jour AVANT la saisie RH, fourni par l'appelant (le
        # calendrier ne le connaît plus au moment de la projection).
        type_mapping = ABSENCE_TYPE_TO_CALENDAR_TYPE
        # Demi-journées de CP : {"2026-09-14": "matin"}. Le jour converti porte
        # quotite_absence=0.5 (clé serveur, cf. SERVER_OWNED_ABSENCE_KEYS) que
        # le moteur de paie consomme (retenue/indemnité 0,5 jour) et que le
        # décompte de solde pondère.
        demi_par_date = demi_journees or {}
        is_arret = absence_type_str in IJSS_ELIGIBLE_TYPES
        new_calendar_type = "arret_maladie" if is_arret else type_mapping.get(absence_type_str)
        if not new_calendar_type:
            return []

        # Un arrêt de travail est calendaire (Cerfa) : il couvre aussi les
        # jours non travaillés. Ces jours ne sont PAS retypés `arret_maladie`
        # — un jour d'arrêt à 0 h est déduit comme un jour plein par le moteur
        # de brut (repli durée contractuelle, cf. TYPES_SIGNIFICATIFS_A_ZERO_
        # HEURE) et fausserait fériés payés, jours ouvrables et proratas. Les
        # vraies bornes de la période sont portées par les jours d'arrêt
        # convertis via date_debut/date_fin_arret_reel, que le moteur maintien/
        # IJSS/prévoyance (déjà calendaire) consomme.
        date_debut_arret_reel: Optional[str] = None
        date_fin_arret_reel: Optional[str] = None
        if is_arret and days:
            date_debut_arret_reel = min(days).isoformat()
            date_fin_arret_reel = max(days).isoformat()

        emp_row = (
            supabase.table("employees")
            .select("company_id, duree_hebdomadaire, is_temps_partiel, statut, is_forfait_jour")
            .eq("id", employee_id)
            .maybe_single()
            .execute()
        )
        if not emp_row or not emp_row.data or not emp_row.data.get("company_id"):
            raise ValueError(
                f"Employé {employee_id} sans company_id - impossible de mettre à jour le planning."
            )
        # Jours de remplissage d'un mois sans planning : la journée sûre
        # seulement (un jour au forfait, 7 h pour un temps plein de 35 h) ;
        # sinon « à saisir », que « ne remplir que les vides » complète ensuite
        # (relecture du 04/12 : durée / 5 inventait 4 h aux jours de repos
        # d'un temps partiel).
        heures_remplissage: Optional[float] = (
            1.0
            if is_forfait_jour(emp_row.data.get("statut"), emp_row.data.get("is_forfait_jour"))
            else heures_jour_temps_plein(
                emp_row.data.get("duree_hebdomadaire"), emp_row.data.get("is_temps_partiel")
            )
        )
        mois_a_saisir: List[tuple] = []
        # Un arrêt est prioritaire : il remplace aussi l'activité partielle,
        # l'absence non payée, l'école… Pas un mi-temps thérapeutique, où le
        # salarié travaille une partie du jour. Demandes lues au premier jour
        # concerné seulement.
        arret_prioritaire = is_arret and arret_type != TYPE_MI_TEMPS_THERAPEUTIQUE
        jours_d_une_autre_absence: Optional[set[str]] = None

        grouped_by_month: Dict[tuple, List[int]] = {}
        for d in days:
            key = (d.year, d.month)
            grouped_by_month.setdefault(key, []).append(d.day)

        for (year, month), day_list in grouped_by_month.items():
            schedule = (
                supabase.table("employee_schedules")
                .select("planned_calendar")
                .match(
                    {
                        "employee_id": employee_id,
                        "year": year,
                        "month": month,
                    }
                )
                .maybe_single()
                .execute()
            )

            if (
                not schedule
                or not schedule.data
                or not schedule.data.get("planned_calendar")
            ):
                num_days = cal_module.monthrange(year, month)[1]
                calendrier_prevu = []
                for day in range(1, num_days + 1):
                    est_weekend = date(year, month, day).weekday() >= 5
                    if day in day_list and not est_weekend:
                        entry = self._day_entry(
                            day,
                            new_calendar_type,
                            0,
                            arret_type=arret_type,
                            subrogation_active=subrogation_active,
                            nombre_enfants=nombre_enfants,
                            historique_arrets_annee=historique_arrets_annee,
                            origine=ORIGINE_ABSENCE,
                        )
                        if entry.get("type") == "arret_maladie":
                            self._appliquer_meta_arret(
                                entry,
                                arret_type=arret_type,
                                subrogation_active=subrogation_active,
                                nombre_enfants=nombre_enfants,
                                historique_arrets_annee=historique_arrets_annee,
                                date_debut_arret_reel=date_debut_arret_reel,
                                date_fin_arret_reel=date_fin_arret_reel,
                            )
                        demi = demi_par_date.get(date(year, month, day).isoformat())
                        if demi:
                            entry["quotite_absence"] = 0.5
                            entry["demi_journee"] = demi
                        self._appliquer_motif(entry, motif_absence, periode_absence)
                        calendrier_prevu.append(entry)
                    elif est_weekend:
                        # Jour de remplissage OU jour d'absence tombant le
                        # week-end : typé `weekend` (0 h), jamais `travail`
                        # 7 h — un arrêt multi-mois saisi par période rend
                        # cette branche courante sur les mois futurs.
                        weekend_entry = self._day_entry(day, "weekend", 0)
                        if day in day_list and is_arret:
                            self._appliquer_meta_arret(
                                weekend_entry,
                                arret_type=arret_type,
                                subrogation_active=subrogation_active,
                                nombre_enfants=nombre_enfants,
                                historique_arrets_annee=historique_arrets_annee,
                                date_debut_arret_reel=date_debut_arret_reel,
                                date_fin_arret_reel=date_fin_arret_reel,
                            )
                        calendrier_prevu.append(weekend_entry)
                    else:
                        calendrier_prevu.append(
                            self._day_entry(day, "travail", heures_remplissage)
                        )
                        if heures_remplissage is None:
                            if (year, month) not in mois_a_saisir:
                                mois_a_saisir.append((year, month))
                planned_calendar_json = {"calendrier_prevu": calendrier_prevu}
                supabase.table("employee_schedules").insert(
                    {
                        "employee_id": employee_id,
                        "company_id": emp_row.data["company_id"],
                        "year": year,
                        "month": month,
                        "planned_calendar": planned_calendar_json,
                        "actual_hours": {},
                        "payroll_events": {},
                        "cumuls": {},
                    }
                ).execute()
            else:
                planned_calendar = schedule.data["planned_calendar"]
                for entry in planned_calendar.get("calendrier_prevu", []):
                    if entry.get("jour") not in day_list:
                        continue
                    # WORK_TYPES = {'work', 'travail'} : apply-model écrit le
                    # type du modèle tel quel, un jour 'work' doit aussi
                    # pouvoir devenir une absence.
                    est_conversion = entry.get("type") in ("travail", "work")
                    if (
                        arret_prioritaire
                        and entry.get("type") in TYPES_REMPLACES_PAR_UN_ARRET
                        and entry.get("origine") != ORIGINE_ABSENCE
                    ):
                        if jours_d_une_autre_absence is None:
                            jours_d_une_autre_absence = self._jours_d_une_autre_absence(
                                employee_id
                            )
                        est_conversion = (
                            date(year, month, int(entry["jour"])).isoformat()
                            not in jours_d_une_autre_absence
                        )
                    # Saisie RH au calendrier : le jour porte déjà le type
                    # cible — on l'ADOPTE (origine + photo) au lieu de le
                    # sauter, sinon il reste orphelin (cf. docstring kwargs).
                    est_adoption = (
                        adopter_jours_deja_types
                        and entry.get("type") == new_calendar_type
                        and entry.get("origine") != ORIGINE_ABSENCE
                    )
                    if est_adoption:
                        photo = (photos_avant or {}).get(
                            date(year, month, int(entry["jour"])).isoformat()
                        )
                        if photo:
                            entry["entree_avant_absence"] = {
                                "type": photo.get("type"),
                                "heures_prevues": photo.get("heures_prevues"),
                            }
                        entry["type"] = new_calendar_type
                        entry["heures_prevues"] = 0
                        entry["origine"] = ORIGINE_ABSENCE
                        self._appliquer_motif(entry, motif_absence, periode_absence)
                        if new_calendar_type == "arret_maladie":
                            self._appliquer_meta_arret(
                                entry,
                                arret_type=arret_type,
                                subrogation_active=subrogation_active,
                                nombre_enfants=nombre_enfants,
                                historique_arrets_annee=historique_arrets_annee,
                                date_debut_arret_reel=date_debut_arret_reel,
                                date_fin_arret_reel=date_fin_arret_reel,
                            )
                        continue
                    # Re-projection d'un arrêt déjà posé (script de reprise,
                    # prolongation) : les métadonnées sont rafraîchies sans
                    # toucher type/heures, pour rester cohérentes sur tous
                    # les jours de l'arrêt.
                    est_rafraichissement = (
                        is_arret and entry.get("type") == "arret_maladie"
                    )
                    if not est_conversion and not est_rafraichissement:
                        # Week-end / repos / férié dans la période : bornes
                        # posées sans retypage, pour qu'un mois qui ne
                        # contient que le débordement week-end reste visible
                        # du moteur calendaire (prévoyance / IJSS).
                        if is_arret and entry.get("type") in (
                            "weekend",
                            "repos",
                            "ferie",
                        ):
                            self._appliquer_meta_arret(
                                entry,
                                arret_type=arret_type,
                                subrogation_active=subrogation_active,
                                nombre_enfants=nombre_enfants,
                                historique_arrets_annee=historique_arrets_annee,
                                date_debut_arret_reel=date_debut_arret_reel,
                                date_fin_arret_reel=date_fin_arret_reel,
                            )
                        continue
                    if est_conversion:
                        # Photo de l'entrée d'origine : la restauration à
                        # l'annulation rend au jour son vrai planning (heures
                        # réelles du modèle, convention forfait 0/1) au lieu
                        # d'un forfaitaire durée hebdo / 5.
                        entry["entree_avant_absence"] = {
                            "type": entry.get("type"),
                            "heures_prevues": entry.get("heures_prevues"),
                        }
                        entry["type"] = new_calendar_type
                        entry["heures_prevues"] = 0
                        # Branche nominale (le mois est déjà planifié) : c'est
                        # elle qui traite la quasi-totalité des validations,
                        # elle doit poser le marqueur au même titre que l'autre.
                        entry["origine"] = ORIGINE_ABSENCE
                        demi = demi_par_date.get(
                            date(year, month, int(entry["jour"])).isoformat()
                        )
                        if demi:
                            entry["quotite_absence"] = 0.5
                            entry["demi_journee"] = demi
                        self._appliquer_motif(entry, motif_absence, periode_absence)
                    if new_calendar_type == "arret_maladie":
                        self._appliquer_meta_arret(
                            entry,
                            arret_type=arret_type,
                            subrogation_active=subrogation_active,
                            nombre_enfants=nombre_enfants,
                            historique_arrets_annee=historique_arrets_annee,
                            date_debut_arret_reel=date_debut_arret_reel,
                            date_fin_arret_reel=date_fin_arret_reel,
                        )
                supabase.table("employee_schedules").update(
                    {"planned_calendar": planned_calendar}
                ).match(
                    {
                        "employee_id": employee_id,
                        "year": year,
                        "month": month,
                    }
                ).execute()
        return mois_a_saisir

    def rafraichir_meta_arret(
        self,
        employee_id: str,
        days: List[date],
        *,
        arret_type: Optional[str],
        subrogation_active: Optional[bool],
        nombre_enfants: int = 0,
        historique_arrets_annee: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """Les métadonnées d'un arrêt déjà posé, réécrites sur ses jours, SANS
        conversion : seuls les jours encore en arrêt, et les week-ends, repos et
        fériés de la période, les reçoivent. Un jour remis en travail au
        calendrier (reprise anticipée) le reste ; un mois sans planning n'est pas
        créé. Pour la modification d'un arrêt (nature, type, subrogation) :
        relecture du 09/12, la reprojection complète reconvertissait ces jours."""
        if not days:
            return
        debut, fin = min(days).isoformat(), max(days).isoformat()
        grouped: Dict[tuple, set] = {}
        for d in days:
            grouped.setdefault((d.year, d.month), set()).add(d.day)
        for (year, month), jours in grouped.items():
            schedule = (
                supabase.table("employee_schedules")
                .select("planned_calendar")
                .match({"employee_id": employee_id, "year": year, "month": month})
                .maybe_single()
                .execute()
            )
            calendrier = (schedule.data or {}).get("planned_calendar") if schedule else None
            if not isinstance(calendrier, dict):
                continue
            change = False
            for entry in calendrier.get("calendrier_prevu", []):
                if entry.get("jour") not in jours:
                    continue
                if entry.get("type") not in ("arret_maladie", "weekend", "repos", "ferie"):
                    continue
                self._appliquer_meta_arret(
                    entry,
                    arret_type=arret_type,
                    subrogation_active=subrogation_active,
                    nombre_enfants=nombre_enfants,
                    historique_arrets_annee=historique_arrets_annee,
                    date_debut_arret_reel=debut,
                    date_fin_arret_reel=fin,
                )
                change = True
            if change:
                supabase.table("employee_schedules").update({"planned_calendar": calendrier}).match(
                    {"employee_id": employee_id, "year": year, "month": month}
                ).execute()

    def poser_le_motif_du_conge_parental(
        self,
        employee_id: str,
        days: List[date],
        periode_absence: Optional[Dict[str, str]],
    ) -> None:
        """Un sans solde devenu congé parental (import d'un 632) : ses jours déjà
        en absence non rémunérée prennent le motif et les bornes du congé ; le
        type et les heures ne bougent pas."""
        grouped: Dict[tuple, set] = {}
        for d in days:
            grouped.setdefault((d.year, d.month), set()).add(d.day)
        for (year, month), jours in grouped.items():
            schedule = (
                supabase.table("employee_schedules")
                .select("planned_calendar")
                .match({"employee_id": employee_id, "year": year, "month": month})
                .maybe_single()
                .execute()
            )
            calendrier = (schedule.data or {}).get("planned_calendar") if schedule else None
            if not isinstance(calendrier, dict):
                continue
            change = False
            for entry in calendrier.get("calendrier_prevu", []):
                if entry.get("jour") in jours and entry.get("type") == "absence_non_remuneree":
                    self._appliquer_motif(entry, "conge_parental_education", periode_absence)
                    change = True
            if change:
                supabase.table("employee_schedules").update({"planned_calendar": calendrier}).match(
                    {"employee_id": employee_id, "year": year, "month": month}
                ).execute()

    def restore_calendar_from_days(
        self,
        employee_id: str,
        days: List[date],
        absence_type_str: str,
    ) -> List[date]:
        """Rend au planning les jours d'une absence validée puis ANNULÉE.

        Réciproque de la projection : un jour n'est restauré que s'il est
        encore marqué origine='absence' ET typé comme cette absence l'avait
        écrit — un jour requalifié depuis, ou couvert par une absence d'un
        autre type, reste intact (les chevauchements du même type sont exclus
        en amont par l'appelant). Les jours week-end/repos/férié d'un arrêt,
        jamais retypés mais porteurs des métadonnées calendaires, sont purgés
        de ces métadonnées. Le planning restauré vient de la photo
        `entree_avant_absence` posée à la conversion ; à défaut (absences
        validées avant cette photo), des autres jours travaillés du mois au
        même jour de semaine ; puis `weekend`, un jour au forfait, 7 h pour un
        temps plein de 35 h. Sinon le jour revient à saisir (sans heures) :
        la liste de ces jours est rendue, pour le dire à l'écran.
        """
        is_arret = absence_type_str in IJSS_ELIGIBLE_TYPES
        expected_type = type_calendrier_projete(absence_type_str)
        if not expected_type:
            return []
        # Les CP validés avant la bascule du mapping écrivaient 'conge' :
        # les deux types restent restaurables.
        expected_types = (
            {"conges_payes", "conge"}
            if expected_type == "conges_payes"
            else {expected_type}
        )

        emp_row = (
            supabase.table("employees")
            .select("company_id, duree_hebdomadaire, is_temps_partiel, statut, is_forfait_jour")
            .eq("id", employee_id)
            .maybe_single()
            .execute()
        )
        if not emp_row or not emp_row.data:
            return []
        # La journée du contrat seulement quand elle est sûre (temps plein de
        # 35 h) : jamais durée / 5 en silence (relecture du 04/12).
        heures_jour = heures_jour_temps_plein(
            emp_row.data.get("duree_hebdomadaire"), emp_row.data.get("is_temps_partiel")
        )
        forfait = is_forfait_jour(
            emp_row.data.get("statut"), emp_row.data.get("is_forfait_jour")
        )
        a_saisir: List[date] = []

        grouped_by_month: Dict[tuple, List[int]] = {}
        for d in days:
            grouped_by_month.setdefault((d.year, d.month), []).append(d.day)

        for (year, month), day_list in grouped_by_month.items():
            schedule = (
                supabase.table("employee_schedules")
                .select("planned_calendar")
                .match(
                    {
                        "employee_id": employee_id,
                        "year": year,
                        "month": month,
                    }
                )
                .maybe_single()
                .execute()
            )
            if (
                not schedule
                or not schedule.data
                or not schedule.data.get("planned_calendar")
            ):
                continue
            planned_calendar = schedule.data["planned_calendar"]
            entries = planned_calendar.get("calendrier_prevu", [])

            # Heures habituelles par jour de semaine, déduites des jours
            # travaillés du mois HORS période annulée (repli quand la photo
            # entree_avant_absence n'existe pas : temps partiels, 8,5 h/j,
            # forfait 0/1).
            # Un jour travaillé sans heures ne dit rien : il ne masque pas les
            # heures d'un autre jour de la même semaine (04/12).
            heures_par_weekday: Dict[int, float] = {}
            # Au forfait jours, un mois tenu en heures (et non en 0/1) : « 1 »
            # y serait faux, le jour revient à saisir.
            mois_en_heures = False
            for entry in entries:
                try:
                    jour = int(entry.get("jour"))
                except (TypeError, ValueError):
                    continue
                if jour in day_list:
                    continue
                if entry.get("type") not in ("travail", "work"):
                    continue
                heures = heures_connues(entry.get("heures_prevues"))
                if heures is None:
                    continue
                if heures > 1:
                    mois_en_heures = True
                wd = date(year, month, jour).weekday()
                if wd not in heures_par_weekday:
                    heures_par_weekday[wd] = heures

            for entry in entries:
                try:
                    jour = int(entry.get("jour"))
                except (TypeError, ValueError):
                    continue
                if jour not in day_list:
                    continue
                if entry.get("type") in expected_types and (
                    entry.get("origine") == ORIGINE_ABSENCE
                ):
                    wd = date(year, month, jour).weekday()
                    # La photo si elle dit quelque chose, sinon le même jour
                    # de la semaine, sinon le contrat quand il est sûr ;
                    # sinon à saisir, et dit (séance et relecture du 04/12).
                    entry["type"], entry["heures_prevues"] = jour_rendu_au_planning(
                        photo=entry.get("entree_avant_absence"),
                        jour_semaine=wd,
                        heures_meme_jour=heures_par_weekday.get(wd),
                        heures_jour_contrat=heures_jour,
                        forfait_jours=forfait,
                        mois_en_heures=mois_en_heures,
                    )
                    if entry["heures_prevues"] is None and entry["type"] in TYPES_TRAVAIL:
                        a_saisir.append(date(year, month, jour))
                    strip_server_owned_keys(entry)
                elif is_arret and entry.get("type") in ("weekend", "repos", "ferie"):
                    # Jour non retypé mais stampé des bornes/métadonnées de
                    # l'arrêt annulé : sans purge, le moteur calendaire
                    # verrait encore l'arrêt (maintien/IJSS/prévoyance).
                    strip_server_owned_keys(entry)

            supabase.table("employee_schedules").update(
                {"planned_calendar": planned_calendar}
            ).match(
                {
                    "employee_id": employee_id,
                    "year": year,
                    "month": month,
                }
            ).execute()
        return sorted(a_saisir)


class EvenementFamilialQuotaProvider(IEvenementFamilialQuotaProvider):
    """Quota et solde événements familiaux (délégation à services.evenements_familiaux)."""

    def get_events_disponibles(self, employee_id: str) -> List[Dict[str, Any]]:
        return get_events_disponibles(employee_id)

    def get_solde_evenement(
        self,
        employee_id: str,
        event_code: str,
        hire_date: Optional[date] = None,
    ) -> Dict[str, Any]:
        return get_solde_evenement(employee_id, event_code, hire_date)


storage_provider = StorageProvider()
calendar_update_provider = CalendarUpdateProvider()
evenement_familial_provider = EvenementFamilialQuotaProvider()
