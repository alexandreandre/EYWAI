"""Écran « Arrêts et IJ » (retour d'Elsa du 16/11).

Le parcours d'Elsa : on enregistre l'arrêt (subrogation cochée ou non), on joint
si on veut les preuves (virement CPAM, IJ transmises par le salarié, décompte),
on saisit les IJ reçues du mois, et Martine verse le maintien. Ce module lit les
arrêts du mois et porte ce geste unique ; le rapprochement détaillé (imports,
clôture) reste dans `service.py`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.core.database import get_supabase_admin_client
from app.core.logging import get_logger
from app.modules.ijss_tracking.domain.arrets_du_mois import (
    ETAT_A_REPRENDRE_A_LA_MAIN,
    ETAT_COMPTE_PAR_LE_BULLETIN,
    ETAT_DANS_LA_PERIODE_SUIVANTE,
    ETAT_PORTE_A_LA_MAIN,
    ETAT_PORTE_A_LA_MAIN_APRES,
    ETAT_REMIS_SANS_REPORT,
    ETAT_REPORT_A_RECALCULER,
    ETAT_REPORT_AU_PROCHAIN_CALCUL,
    ETAT_REPORTE,
    TYPES_JUSTIFICATIF,
    bornes_arret,
    bulletin_calcule_avant,
    chiffres_du_bulletin,
    etat_du_maintien,
    etat_du_report,
    ij_estimees_du_bulletin,
    jours_dans_le_mois,
    refus_montant_ij,
)
from app.modules.ijss_tracking.domain.enums import IJSS_ELIGIBLE_ABSENCE_TYPES
from app.modules.ijss_tracking.domain.saisie_ijss import LIBELLE_IJSS_VALIDEES
from app.modules.ijss_tracking.infrastructure import repository as repo

logger = get_logger("modules.ijss_tracking.arrets")

BUCKET_JUSTIFICATIFS = "leave_attachments"
TABLE_JUSTIFICATIFS = "absence_request_justificatifs"


def _client():
    return get_supabase_admin_client()


def _urls_signees(chemins: list[str]) -> dict[str, str]:
    if not chemins:
        return {}
    try:
        from app.modules.absences.infrastructure.providers import storage_provider

        return storage_provider.create_signed_urls(
            chemins, BUCKET_JUSTIFICATIFS, expiry_seconds=3600
        )
    except Exception:
        logger.warning(
            "URLs signées des justificatifs d'arrêt indisponibles", exc_info=True
        )
        return {}


def _arrets_valides(company_id: str) -> list[dict[str, Any]]:
    return (
        _client()
        .table("absence_requests")
        .select(
            "id, employee_id, type, arret_type, selected_days, subrogation_active, "
            "attachment_url, filename, comment, created_at"
        )
        .eq("company_id", company_id)
        .eq("status", "validated")
        .in_("type", list(IJSS_ELIGIBLE_ABSENCE_TYPES))
        .execute()
    ).data or []


def _justificatifs(absence_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
    if not absence_ids:
        return {}
    lignes = (
        _client()
        .table(TABLE_JUSTIFICATIFS)
        .select("id, absence_request_id, kind, storage_path, filename, created_at")
        .in_("absence_request_id", absence_ids)
        .order("created_at")
        .execute()
    ).data or []
    urls = _urls_signees([l["storage_path"] for l in lignes if l.get("storage_path")])
    par_arret: dict[str, list[dict[str, Any]]] = {}
    for l in lignes:
        par_arret.setdefault(str(l["absence_request_id"]), []).append(
            {
                "id": str(l["id"]),
                "kind": l.get("kind") or "autre",
                "filename": l.get("filename"),
                "url": urls.get(l.get("storage_path") or ""),
                "created_at": l.get("created_at"),
            }
        )
    return par_arret


def _saisies_ij_du_mois(company_id: str, year: int, month: int) -> dict[str, float]:
    lignes = (
        _client()
        .table("monthly_inputs")
        .select("employee_id, amount")
        .eq("company_id", company_id)
        .eq("year", year)
        .eq("month", month)
        .eq("name", LIBELLE_IJSS_VALIDEES)
        .execute()
    ).data or []
    return {
        str(l["employee_id"]): round(abs(float(l.get("amount") or 0)), 2)
        for l in lignes
    }


def lister_arrets_du_mois(company_id: str, year: int, month: int) -> dict[str, Any]:
    """Les arrêts qui touchent le mois, un par ligne, du plus récent au plus ancien."""
    from app.modules.ijss_tracking.application.service import (
        _bulletins_du_mois,
        _fetch_employees,
    )

    tous_les_arrets = _arrets_valides(company_id)
    arrets = [
        a
        for a in tous_les_arrets
        if jours_dans_le_mois(a.get("selected_days"), year, month) > 0
    ]
    salaries = {str(e["id"]): e for e in _fetch_employees(company_id)}
    bulletins = _bulletins_du_mois(company_id, year, month)
    suivants: dict[str, dict[str, Any]] | None = None

    def bulletin_suivant(eid: str) -> dict[str, Any] | None:
        nonlocal suivants
        if suivants is None:
            annee_s, mois_s = (year, month + 1) if month < 12 else (year + 1, 1)
            suivants = _bulletins_du_mois(company_id, annee_s, mois_s)
        return suivants.get(eid)

    saisies = _saisies_ij_du_mois(company_id, year, month)
    periode = repo.get_or_create_period(company_id, year, month) or {}
    lignes_attendues = {
        str(l.get("absence_request_id") or ""): l
        for l in (
            repo.list_expected_lines(str(periode["id"])) if periode.get("id") else []
        )
    }
    pieces = _justificatifs([str(a["id"]) for a in arrets])
    certificats = _urls_signees(
        [a["attachment_url"] for a in arrets if a.get("attachment_url")]
    )

    jour_de_remise: list[int] = []

    def est_remis(bulletin: dict[str, Any] | None) -> bool:
        if not bulletin or bulletin.get("year") is None:
            return False
        from app.modules.payslips.domain.mise_a_disposition import remis_le_du_bulletin
        from app.modules.payslips.infrastructure.mise_a_disposition_queries import (
            jour_de_la_societe,
        )
        from app.shared.domain.temps_local import aujourd_hui_local

        if not jour_de_remise:
            jour_de_remise.append(jour_de_la_societe(company_id))
        remis = remis_le_du_bulletin(bulletin, jour=jour_de_remise[0])
        return bool(remis and remis <= aujourd_hui_local())

    def est_valide(bulletin: dict[str, Any] | None) -> bool:
        # Validé ou remis : il ne se régénère plus sans forçage, c'est le
        # bulletin suivant qui reprend l'arrêt (même règle qu'au moteur).
        return bool(bulletin) and (bulletin.get("status") == "valide" or est_remis(bulletin))

    report = _ReportDesArrets(company_id, year, month, bulletin_suivant, tous_les_arrets)

    # La subrogation qui s'applique : saisie, sinon la règle de la société (un
    # arrêt importé n'en a pas ; l'écran disait « non », le planning « oui »).
    from app.modules.absences.application.subrogation_effective import subrogations_effectives

    subrogations = subrogations_effectives(arrets)

    lignes: list[dict[str, Any]] = []
    for a in arrets:
        aid = str(a["id"])
        eid = str(a.get("employee_id") or "")
        emp = salaries.get(eid, {})
        debut, fin = bornes_arret(a.get("selected_days"))
        bulletin = bulletins.get(eid)
        pdata = (bulletin or {}).get("payslip_data") or None
        attendue = lignes_attendues.get(aid) or {}
        estimees = ij_estimees_du_bulletin(pdata)
        # Repli sur la ligne suivie : son 0 est celui posé à la création quand
        # le bulletin portait déjà le montant saisi, pas une estimation (« Martine
        # les estime à 0,00 € » était faux). Un vrai 0 vient du bulletin, plus haut.
        if estimees is None and float(attendue.get("ijss_theorique") or 0) > 0:
            estimees = round(float(attendue["ijss_theorique"]), 2)
        recues = attendue.get("ijss_brut_validated")
        # Arrêt enregistré après le calcul du bulletin : le dire, pas « pas de
        # maintien » ni 0 jour indemnisé (MAJI, 17/11). Un bulletin validé ne se
        # régénère plus : la même analyse que le moteur dit si le bulletin
        # suivant reprend l'arrêt (Elsa, 26/11), ou si rien n'est à reprendre
        # (déjà retenu, déjà porté à la main). Jamais une consigne qui ferait
        # retenir deux fois.
        etat = etat_du_maintien(pdata)
        etat_tardif = report.etat(a, bulletin, est_valide(bulletin))
        if etat_tardif is not None:
            etat = {
                "etat": etat_tardif,
                "montant_verse": 0.0,
                "montant_en_attente": 0.0,
                "motif": None,
            }
            if etat_tardif == ETAT_A_REPRENDRE_A_LA_MAIN:
                etat["motif"] = report.cause_a_la_main(a)
            reporte = report.bloc_reporte(a)
            if reporte is not None:
                # Arrêt en partie compté par le bulletin du mois : ses IJ et celles
                # du bloc reporté s'additionnent, l'une ne remplace pas l'autre.
                deja = estimees if report.en_partie_compte(a) else None
                estimees = round(float(deja or 0.0) + float(reporte.get("ijss_theorique") or 0.0), 2)
                etat["montant_verse"] = round(float(reporte.get("maintien_verse") or 0.0), 2)
        lignes.append(
            {
                "absence_id": aid,
                "employee_id": eid,
                "employee_name": f"{emp.get('last_name', '')} {emp.get('first_name', '')}".strip(),
                "type": a.get("type"),
                "arret_type": a.get("arret_type"),
                "date_debut": debut.isoformat() if debut else None,
                "date_fin": fin.isoformat() if fin else None,
                "jours_dans_le_mois": jours_dans_le_mois(
                    a.get("selected_days"), year, month
                ),
                "subrogation_active": bool(subrogations.get(aid)),
                "subrogation_saisie": isinstance(a.get("subrogation_active"), bool),
                "certificat_url": certificats.get(a.get("attachment_url") or ""),
                "certificat_filename": a.get("filename"),
                "ij_estimees": estimees,
                "ij_recues": round(float(recues), 2) if recues is not None else None,
                "ij_saisies_du_mois": saisies.get(eid),
                "ij_appliquees_le": attendue.get("applied_to_payslip_at"),
                "bulletin_id": (bulletin or {}).get("id"),
                "maintien": etat,
                "justificatifs": pieces.get(aid, []),
            }
        )
    lignes.sort(key=lambda l: (l["date_debut"] or "", l["employee_name"]), reverse=True)
    return {
        "year": year,
        "month": month,
        "periode_cloturee": periode.get("status") == "closed",
        "arrets": lignes,
    }


class _ReportDesArrets:
    """L'état d'un arrêt saisi après le calcul du bulletin de son mois, lu comme
    le moteur le lit (`payroll.application.arrets_reportes.analyser_le_report`) :
    tous les arrêts du salarié d'un seul appel, la période résolue comme le
    moteur, les heures d'une journée de son contrat.

    Les lectures (fiche, planning et saisies des mois suivants, bulletin repris
    voisin au forfait) ne se font que pour ces arrêts-là."""

    def __init__(
        self,
        company_id: str,
        year: int,
        month: int,
        bulletin_suivant: Any,
        tous_les_arrets: list[dict[str, Any]] | None = None,
    ) -> None:
        self.company_id = company_id
        self.year = year
        self.month = month
        self.bulletin_suivant = bulletin_suivant
        self.tous_les_arrets = list(tous_les_arrets or [])
        self.suivant = (year, month + 1) if month < 12 else (year + 1, 1)
        self.apres = (
            (self.suivant[0], self.suivant[1] + 1) if self.suivant[1] < 12 else (self.suivant[0] + 1, 1)
        )
        self._societe: dict[str, Any] | None = None
        self._fiches: dict[str, dict[str, Any]] = {}
        self._analyses: dict[tuple[str, bool], Any] = {}

    def _parametres(self) -> dict[str, Any]:
        if self._societe is None:
            ligne = (
                _client()
                .table("companies")
                .select("paie_jour_de_fin, paie_occurrence")
                .eq("id", self.company_id)
                .maybe_single()
                .execute()
            )
            self._societe = (getattr(ligne, "data", None) or {}) if ligne else {}
        return self._societe

    def _fiche(self, eid: str) -> dict[str, Any]:
        if eid not in self._fiches:
            ligne = (
                _client()
                .table("employees")
                .select("statut, is_forfait_jour, duree_hebdomadaire")
                .eq("id", eid)
                .maybe_single()
                .execute()
            )
            self._fiches[eid] = (getattr(ligne, "data", None) or {}) if ligne else {}
        return self._fiches[eid]

    def _est_au_forfait(self, eid: str) -> bool:
        from app.shared.domain.employment_rules import est_au_forfait_jours

        return est_au_forfait_jours(self._fiche(eid))

    def _heures_par_jour(self, eid: str) -> float:
        try:
            hebdo = float(self._fiche(eid).get("duree_hebdomadaire") or 0.0)
        except (TypeError, ValueError):
            hebdo = 0.0
        return hebdo / 5.0 if hebdo > 0 else 7.0

    def _periode(self, eid: str) -> tuple[Any, Any]:
        from app.modules.payroll.application.arrets_reportes import bornes_de_la_periode

        return bornes_de_la_periode(
            self.year, self.month, forfait_jours=self._est_au_forfait(eid), company_data=self._parametres()
        )

    def _deja_portes(self, eid: str, mois: tuple[int, int]) -> tuple[set[Any], float]:
        """Ce que la gestionnaire a porté à la main sur le bulletin de `mois`."""
        from app.modules.payroll.application.arrets_reportes import (
            dates_des_regularisations_manuelles,
            heures_reprises_a_la_main,
        )
        from app.modules.payroll.engine.corrections_manuelles import (
            est_regularisation_heures,
        )

        annee_s, mois_s = mois
        planning = (
            _client()
            .table("employee_schedules")
            .select("planned_calendar")
            .eq("employee_id", eid)
            .eq("year", annee_s)
            .eq("month", mois_s)
            .maybe_single()
            .execute()
        )
        planned = ((getattr(planning, "data", None) or {}) if planning else {}).get("planned_calendar")
        saisies = (
            _client()
            .table("monthly_inputs")
            .select("correction_ligne")
            .eq("employee_id", eid)
            .eq("year", annee_s)
            .eq("month", mois_s)
            .execute()
        ).data or []
        heures = heures_reprises_a_la_main(
            [s["correction_ligne"] for s in saisies if est_regularisation_heures(s)],
            self.year,
            self.month,
        )
        # Le forfait jours n'applique pas les régularisations antérieures du planning.
        dates = set() if self._est_au_forfait(eid) else dates_des_regularisations_manuelles(planned)
        return dates, heures

    def _analyse(self, eid: str, bulletin: dict[str, Any] | None, plus_tard: bool = False) -> Any:
        """Tous les arrêts du salarié d'un seul appel, comme `_preparer_le_report`.
        `plus_tard` : le geste à la main sur le bulletin d'après le suivant."""
        cle = (eid, plus_tard)
        if cle not in self._analyses:
            from app.modules.payroll.application.arrets_reportes import (
                analyser_le_report,
            )

            debut, fin = self._periode(eid)
            dates, heures = self._deja_portes(eid, self.suivant)
            if plus_tard:
                dates_apres, heures_apres = self._deja_portes(eid, self.apres)
                dates, heures = dates | dates_apres, heures + heures_apres
            voisins = []
            if debut.month != self.month:
                from app.modules.ijss_tracking.application.service import (
                    _bulletins_du_mois,
                )

                voisin = _bulletins_du_mois(self.company_id, debut.year, debut.month).get(eid)
                voisins = [voisin] if voisin else []
            self._analyses[cle] = analyser_le_report(
                [a for a in self.tous_les_arrets if str(a.get("employee_id") or "") == eid],
                [bulletin] if bulletin else [],
                (debut, fin),
                annee_origine=self.year,
                mois_origine=self.month,
                deja_portes=dates,
                heures_a_la_main=heures,
                heures_par_jour=self._heures_par_jour(eid),
                bulletins_repris_voisins=voisins,
            )
        return self._analyses[cle]

    @staticmethod
    def _jours(arret: dict[str, Any]) -> set[Any]:
        from datetime import date as _date

        jours = set()
        for d in arret.get("selected_days") or []:
            try:
                jours.add(_date.fromisoformat(str(d)[:10]))
            except ValueError:
                continue
        return jours

    def etat(self, arret: dict[str, Any], bulletin: dict[str, Any] | None, valide: bool) -> str | None:
        """None : l'état du maintien du bulletin dit vrai (arrêt connu au calcul)."""
        eid = str(arret.get("employee_id") or "")
        calcule_avant = bulletin_calcule_avant(bulletin, arret.get("created_at"))
        if not valide and not calcule_avant:
            return None
        _, fin = self._periode(eid)
        jours = self._jours(arret)
        du_mois = [d for d in jours if (d.year, d.month) == (self.year, self.month)]
        if du_mois and all(d > fin for d in du_mois):
            # Au forfait jours, la période d'octobre commence en septembre.
            return ETAT_DANS_LA_PERIODE_SUIVANTE
        if not valide:
            return "bulletin_a_recalculer"
        analyse = self._analyse(eid, bulletin)
        aid = str(arret["id"])
        if any(j.absence_id == aid for j in analyse.jours):
            etat = etat_du_report(aid, self.bulletin_suivant(eid))
            if etat == ETAT_REMIS_SANS_REPORT:
                # Le suivant était validé lui aussi : le geste à la main se fait
                # sur le bulletin d'après. Fait, la consigne disparaît.
                apres = self._analyse(eid, bulletin, plus_tard=True)
                if not any(j.absence_id == aid for j in apres.jours) and jours & apres.portes_a_la_main:
                    return ETAT_PORTE_A_LA_MAIN_APRES
            return etat
        if jours & analyse.a_reprendre_a_la_main:
            return ETAT_A_REPRENDRE_A_LA_MAIN
        if jours & analyse.portes_a_la_main and not jours & analyse.comptes:
            return ETAT_PORTE_A_LA_MAIN
        if calcule_avant:
            return ETAT_COMPTE_PAR_LE_BULLETIN
        return None

    def cause_a_la_main(self, arret: dict[str, Any]) -> str | None:
        """Pourquoi l'arrêt est à reprendre à la main : sa nature sur le bulletin
        d'origine (congé, activité partielle, autre) ou une ligne illisible."""
        analyse = self._analyses.get((str(arret.get("employee_id") or ""), False))
        jours = self._jours(arret)
        return next((c for d, c in (analyse.causes_a_la_main if analyse else ()) if d in jours), None)

    def en_partie_compte(self, arret: dict[str, Any]) -> bool:
        analyse = self._analyses.get((str(arret.get("employee_id") or ""), False))
        return bool(analyse) and bool(self._jours(arret) & analyse.comptes)

    def bloc_reporte(self, arret: dict[str, Any]) -> dict[str, Any] | None:
        """Le bloc de l'arrêt sur le bulletin suivant qui l'a repris."""
        suivant = self.bulletin_suivant(str(arret.get("employee_id") or ""))
        blocs = [
            bloc
            for bloc in ((suivant or {}).get("payslip_data") or {}).get("arrets_reportes") or []
            if str((bloc or {}).get("absence_id") or "") == str(arret.get("id"))
        ]
        if len(blocs) <= 1:
            return blocs[0] if blocs else None
        # Jours reportés en plusieurs suites (un calcul par suite) : leurs
        # montants s'additionnent à l'écran.
        return {
            **blocs[0],
            "du": min(str(b.get("du") or "") for b in blocs),
            "au": max(str(b.get("au") or "") for b in blocs),
            "maintien_verse": round(sum(float(b.get("maintien_verse") or 0.0) for b in blocs), 2),
            "ijss_theorique": round(sum(float(b.get("ijss_theorique") or 0.0) for b in blocs), 2),
            "nb_jours_indemnises": sum(int(b.get("nb_jours_indemnises") or 0) for b in blocs),
        }


def _arret_de_la_societe(company_id: str, absence_id: str) -> dict[str, Any]:
    arret = (
        _client()
        .table("absence_requests")
        .select(
            "id, employee_id, company_id, type, status, selected_days, subrogation_active"
        )
        .eq("id", absence_id)
        .maybe_single()
        .execute()
    )
    data = arret.data if arret else None
    if not data or str(data.get("company_id")) != str(company_id):
        raise LookupError("Arrêt introuvable.")
    if data.get("type") not in IJSS_ELIGIBLE_ABSENCE_TYPES:
        raise ValueError("Cette absence n'est pas un arrêt indemnisé par la CPAM.")
    if data.get("status") != "validated":
        raise ValueError("Cet arrêt n'est pas enregistré (validé).")
    return data


def _ligne_attendue_de_l_arret(
    company_id: str,
    arret: dict[str, Any],
    periode: dict[str, Any],
    year: int,
    month: int,
) -> dict[str, Any]:
    """La ligne du suivi pour cet arrêt et ce mois ; créée si le bulletin n'a pas
    encore été synchronisé ou fait."""
    aid = str(arret["id"])
    from app.modules.ijss_tracking.application.service import _bulletins_du_mois

    bulletin = _bulletins_du_mois(company_id, year, month).get(
        str(arret["employee_id"])
    )
    for l in repo.list_expected_lines(str(periode["id"])):
        if str(l.get("absence_request_id") or "") == aid:
            # Bulletin recalculé depuis : la ligne reprend ses chiffres (elle
            # restait figée sur un bulletin d'avant l'arrêt, MAJI 17/11).
            if bulletin and calcul_non_repris(l, bulletin):
                return rafraichir_la_ligne(l, bulletin) or l
            return l
    chiffres = chiffres_de_la_ligne(bulletin)
    ligne = repo.upsert_expected_line(
        {
            "company_id": company_id,
            "period_id": str(periode["id"]),
            "employee_id": str(arret["employee_id"]),
            "absence_request_id": aid,
            "payslip_id": (bulletin or {}).get("id"),
            "period_year": year,
            "period_month": month,
            "ijss_theorique": 0.0,
            **chiffres,
            "subrogation_active": bool(arret.get("subrogation_active")),
        }
    )
    if not ligne:
        raise RuntimeError("La ligne de suivi de cet arrêt n'a pas pu être créée.")
    return ligne


def rafraichir_la_ligne(
    ligne: dict[str, Any], bulletin: dict[str, Any] | None
) -> dict[str, Any] | None:
    """La ligne de suivi reprend les chiffres du bulletin actuel du mois."""
    if not bulletin:
        return None
    return repo.update_expected_line(
        str(ligne["id"]),
        {
            **chiffres_de_la_ligne(bulletin),
            "payslip_id": bulletin.get("id") or ligne.get("payslip_id"),
        },
    )


#: Le calcul du bulletin que la ligne a repris (son `generated_at`).
CLE_CALCUL_REPRIS = "bulletin_genere_le"


def chiffres_de_la_ligne(bulletin: dict[str, Any] | None) -> dict[str, Any]:
    """Les chiffres du bulletin, avec la trace du calcul repris."""
    chiffres = chiffres_du_bulletin((bulletin or {}).get("payslip_data"))
    chiffres["calculation_snapshot"][CLE_CALCUL_REPRIS] = (bulletin or {}).get("generated_at")
    return chiffres


def calcul_non_repris(ligne: dict[str, Any], bulletin: dict[str, Any]) -> bool:
    """Le bulletin a été recalculé depuis que la ligne l'a lu. Pas `updated_at` :
    le tableau de bord du suivi le réécrit à chaque ouverture (relecture du 17/11)."""
    snapshot = ligne.get("calculation_snapshot") or {}
    return bool(bulletin.get("generated_at")) and snapshot.get(CLE_CALCUL_REPRIS) != bulletin.get(
        "generated_at"
    )


def enregistrer_ij_recues(
    company_id: str,
    absence_id: str,
    year: int,
    month: int,
    montant: float,
    user_id: str,
) -> dict[str, Any]:
    """Les IJ du mois sont connues : un seul geste.

    Le montant est validé sur la ligne de l'arrêt, puis porté au bulletin par la
    saisie du mois (somme des arrêts du salarié) : bulletin pas encore fait, il
    le prendra à sa génération ; bulletin en cours, il est recalculé ; bulletin
    remis ou mois repris, rien ne change et la réponse dit quoi faire.
    """
    refus = refus_montant_ij(montant)
    if refus:
        raise ValueError(refus)
    montant = round(float(montant), 2)
    arret = _arret_de_la_societe(company_id, absence_id)
    if jours_dans_le_mois(arret.get("selected_days"), year, month) == 0:
        raise ValueError("Cet arrêt ne touche pas ce mois.")
    periode = repo.get_or_create_period(company_id, year, month)
    if not periode:
        raise RuntimeError("Le suivi du mois n'a pas pu être ouvert.")
    if periode.get("status") == "closed":
        raise ValueError("Le suivi IJ de ce mois est clôturé.")

    ligne = _ligne_attendue_de_l_arret(company_id, arret, periode, year, month)
    from app.modules.ijss_tracking.application.apply_to_payslip import (
        apply_validated_ijss_to_payslip,
        validate_expected_line_brut,
    )

    validate_expected_line_brut(
        company_id, str(ligne["id"]), user_id, montant, "manual"
    )

    employee_id = str(arret["employee_id"])
    total = round(
        sum(
            float(l.get("ijss_brut_validated") or 0)
            for l in repo.list_expected_lines(str(periode["id"]))
            if str(l.get("employee_id") or "") == employee_id
            and l.get("ijss_brut_validated") is not None
        ),
        2,
    )
    from app.modules.payslips.application.commands import _fetch_existing_payslip

    existant = _fetch_existing_payslip(employee_id, year, month)
    if not existant:
        from app.modules.ijss_tracking.application.apply_to_payslip import (
            _ecrire_saisie_ijss,
        )

        _ecrire_saisie_ijss(
            employee_id, company_id, year, month, total, str(ligne["id"])
        )
        repo.update_expected_line(
            str(ligne["id"]),
            {
                "applied_to_payslip_at": datetime.now(UTC).isoformat(),
                "applied_ijss_brut": total,
            },
        )
        return {
            "statut": "en_attente_du_bulletin",
            "message": f"IJ enregistrées ({montant:.2f} €). Le bulletin du mois les prendra à sa génération.",
            "montant": montant,
        }

    from app.modules.payslips.application.commands import refuser_si_remis
    from app.modules.payslips.application.dto import PayslipBadRequestError

    try:
        refuser_si_remis(existant, year, month)
    except PayslipBadRequestError:
        # Le montant reste noté sur l'arrêt ; le bulletin remis ne bouge pas.
        if _repris_par_le_bulletin_suivant(company_id, arret, year, month, existant):
            # Arrêt saisi après la remise, repris par le bulletin suivant : ce
            # montant paie ses jours là-bas (`arrets_reportes_bulletin`). Un
            # rappel de maintien à la main les compterait deux fois.
            from app.shared.domain.pluriel import MOIS_FR

            suivant = MOIS_FR[month % 12]
            return {
                "statut": "repris_par_le_bulletin_suivant",
                "message": (
                    f"IJ enregistrées ({montant:.2f} €). Le bulletin de {MOIS_FR[month - 1]} est remis ; "
                    f"l'arrêt est repris par le bulletin de {suivant}, qui prend ce montant pour ces "
                    f"jours à son calcul : recalculez le bulletin de {suivant} s'il est déjà fait."
                ),
                "montant": montant,
            }
        return {
            "statut": "bulletin_remis",
            "message": (
                f"IJ enregistrées ({montant:.2f} €). Le bulletin du mois est déjà remis : "
                "il ne change pas. Versez le maintien retenu sur le bulletin suivant, "
                "avec la prime « Rappel de maintien de salaire »."
            ),
            "montant": montant,
        }

    if total != montant:
        # Deux arrêts le même mois : la saisie porte la somme du salarié.
        repo.update_expected_line(str(ligne["id"]), {"ijss_brut_validated": total})
    try:
        apply_validated_ijss_to_payslip(company_id, str(ligne["id"]), user_id)
    finally:
        if total != montant:
            repo.update_expected_line(
                str(ligne["id"]), {"ijss_brut_validated": montant}
            )
    return {
        "statut": "bulletin_recalcule",
        "message": f"IJ enregistrées ({montant:.2f} €) et bulletin du mois recalculé.",
        "montant": montant,
    }


def _repris_par_le_bulletin_suivant(
    company_id: str, arret: dict[str, Any], year: int, month: int, bulletin: dict[str, Any] | None
) -> bool:
    """L'arrêt est-il repris par le bulletin suivant (fait, ou à son prochain calcul) ?
    Même lecture que l'écran du suivi (`_ReportDesArrets`). Lecture en échec : non."""
    try:
        from app.modules.ijss_tracking.application.service import _bulletins_du_mois

        annee_s, mois_s = (year, month + 1) if month < 12 else (year + 1, 1)
        suivants = _bulletins_du_mois(company_id, annee_s, mois_s)
        report = _ReportDesArrets(
            company_id, year, month, lambda eid: suivants.get(eid), _arrets_valides(company_id)
        )
        return report.etat(arret, bulletin, True) in (
            ETAT_REPORTE, ETAT_REPORT_AU_PROCHAIN_CALCUL, ETAT_REPORT_A_RECALCULER
        )
    except Exception:
        logger.warning("Report de l'arrêt %s non lu", arret.get("id"), exc_info=True)
        return False


def ajouter_justificatif(
    company_id: str,
    absence_id: str,
    kind: str,
    storage_path: str,
    filename: str | None,
    user_id: str,
) -> dict[str, Any]:
    if kind not in TYPES_JUSTIFICATIF:
        raise ValueError("Type de justificatif inconnu.")
    if (
        not storage_path
        or ".." in storage_path
        or not storage_path.startswith(f"{user_id}/")
    ):
        raise ValueError("Fichier introuvable : déposez-le de nouveau.")
    arret = _arret_de_la_societe(company_id, absence_id)
    ins = (
        _client()
        .table(TABLE_JUSTIFICATIFS)
        .insert(
            {
                "company_id": company_id,
                "absence_request_id": str(arret["id"]),
                "kind": kind,
                "storage_path": storage_path,
                "filename": filename,
                "created_by": user_id,
            }
        )
        .execute()
    )
    if not ins.data:
        raise RuntimeError("Le justificatif n'a pas été enregistré.")
    return ins.data[0]


def supprimer_justificatif(company_id: str, justificatif_id: str) -> None:
    res = (
        _client()
        .table(TABLE_JUSTIFICATIFS)
        .delete()
        .eq("id", justificatif_id)
        .eq("company_id", company_id)
        .execute()
    )
    if not res.data:
        raise LookupError("Justificatif introuvable.")
