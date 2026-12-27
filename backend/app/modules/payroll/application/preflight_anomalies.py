"""
Agrégation des anomalies pré-paie (revue avant lancement).
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, List, Optional

from app.shared.domain.pluriel import phrase_jours_a_completer, pluriel
from app.shared.reprise_paie import ORIGINE_IMPORTE, lire_bascule, rang_du_mois
from app.core.database import supabase
from app.core.logging import get_logger
from app.modules.badgeuse.application import punch_service as badgeuse_service
from app.modules.dsn_export.domain.contract_map import debut_du_contrat
from app.modules.dsn_export.domain.fiche_a_completer import (
    COLONNES_DE_LA_FICHE,
    manques_fiche_dsn,
)
from app.modules.payroll.application.periode_variables_service import (
    bulletins_sur_une_autre_fenetre,
    resoudre_fenetre_variables,
)
from app.modules.payroll.domain.primes_habituelles import (
    deja_saisie,
    message_prime,
    message_regle_a_verifier,
    primes_habituelles,
    synonymes_surs,
)
from app.modules.payroll.domain.smh_metallurgie import (
    classe_controlable,
    bareme_smh_manque,
    ecart_smh,
    message_smh,
    message_smh_absent,
    mois_pleins,
)
from app.modules.payroll.domain.retenues_reprises import (
    MOIS_DE_RAPPEL,
    message_retenue,
    retenues_du_bulletin_repris,
)
from app.modules.payroll.infrastructure import preflight_repository
from app.modules.payroll.schemas.preflight_responses import (
    HeuresSurArretSalarie,
    PreflightAnomaly,
    PreflightAnomalyCounts,
    PreflightAnomalyResolution,
    PreflightAnomaliesResponse,
    PreflightDayEcartDetail,
)
from app.modules.payroll_variables.domain.rules import (
    ce_que_la_regle_choisit,
    employee_matches_conditions,
)
from app.modules.schedules.application.periode_a_saisir_service import (
    charger_periodes_a_saisir,
    resume_api,
)
from app.modules.schedules.domain.arret_a_confirmer import (
    fin_d_arret_a_confirmer,
    message_arret_a_confirmer,
)
from app.modules.schedules.domain.ecart_rules import (
    compute_day_ecarts,
    compute_heures_supplementaires,
    compute_row_status,
    detect_absence_conflict_days,
    month_period_bounds,
    sum_hours,
    validated_absence_days_in_month,
)
from app.modules.schedules.domain.periode_a_saisir import libelle_plages, raisons_en_clair
from app.shared.domain.employment_rules import is_forfait_jour
from app.shared.domain.periode_variables import semaines_iso

logger = get_logger(__name__)

OPEN_STATUSES = frozenset({"a_traiter"})

#: Anomalies qui ne se justifient pas : seule la correction les range.
NON_JUSTIFIABLES = frozenset({"fiche_dsn"})



def _anomaly_id(employee_id: str, anomaly_type: str) -> str:
    return f"{employee_id}:{anomaly_type}"


def _employee_name(first: Any, last: Any) -> str:
    return f"{str(first or '').strip()} {str(last or '').strip()}".strip()


def _resolution_key(employee_id: str, anomaly_type: str) -> str:
    return f"{employee_id}:{anomaly_type}"


def _merge_resolution(
    anomaly: PreflightAnomaly,
    resolution_row: Optional[Dict[str, Any]],
) -> PreflightAnomaly:
    if not resolution_row:
        return anomaly
    status = str(resolution_row.get("status") or "justifie")
    if status not in ("justifie", "resolu"):
        status = "justifie"
    anomaly.status = status  # type: ignore[assignment]
    anomaly.resolution = PreflightAnomalyResolution(
        status=status,  # type: ignore[arg-type]
        motif=resolution_row.get("motif"),
        commentaire=resolution_row.get("commentaire"),
        resolved_by=str(resolution_row.get("resolved_by") or "") or None,
        resolved_at=resolution_row.get("resolved_at"),
    )
    return anomaly


def _build_counts(anomalies: List[PreflightAnomaly]) -> PreflightAnomalyCounts:
    counts = PreflightAnomalyCounts()
    for a in anomalies:
        if a.type == "ecart_heures":
            counts.ecart_heures += 1
        elif a.type == "heures_non_saisies":
            counts.heures_non_saisies += 1
        elif a.type == "pointage":
            counts.pointage += 1
        elif a.type == "conflit_absence":
            counts.conflit_absence += 1
        elif a.type == "hs_routing_pending":
            counts.hs_routing_pending += 1
        elif a.type == "hs_pointage_a_valider":
            counts.hs_pointage_a_valider += 1
        elif a.type == "fenetre_modifiee":
            counts.fenetre_modifiee += 1
        elif a.type == "fiche_dsn":
            counts.fiche_dsn += 1
        elif a.type == "absent_a_typer":
            counts.absent_a_typer += 1
        elif a.type == "retenue_a_poser":
            counts.retenue_a_poser += 1
        elif a.type == "prime_a_saisir":
            counts.prime_a_saisir += 1
        elif a.type == "minimum_annuel":
            counts.minimum_annuel += 1
        elif a.type == "arret_a_confirmer":
            counts.arret_a_confirmer += 1
        if a.severity == "bloquant":
            counts.bloquant += 1
        else:
            counts.a_verifier += 1
    return counts


def _anomalies_fiche_dsn(
    fiches: List[Dict[str, Any]], year: int, month: int
) -> List[PreflightAnomaly]:
    """Une anomalie bloquante par fiche à laquelle manque une rubrique DSN.

    Un embauché du mois encore en onboarding est regardé aussi : sa DSN est
    due comme celle des autres, et sa fiche se complète avant sa paie. Un
    contrat fini avant le mois n'est plus déclaré, même resté « en sortie ».
    """
    debut, fin = (d.isoformat() for d in month_period_bounds(year, month))
    anomalies: List[PreflightAnomaly] = []
    for emp in fiches:
        onboarding = emp.get("employment_status") == "en_onboarding"
        if onboarding and not (
            emp.get("hire_date") and str(emp["hire_date"])[:10] <= fin
        ):
            continue
        # Une fin avant le début est une faute de frappe, pas un contrat fini : à dire.
        terme = str(emp.get("contract_end_date") or "")[:10]
        if terme and terme < debut and terme >= debut_du_contrat(emp):
            continue
        manques = manques_fiche_dsn(emp)
        if not manques:
            continue
        message = (
            "Fiche à compléter pour la DSN : "
            f"{', '.join(m.champ for m in manques)}."
        )
        if onboarding:
            message += (
                " Encore en onboarding : passez-le en « Actif » pour générer son bulletin."
            )
        eid = str(emp["id"])
        anomalies.append(
            PreflightAnomaly(
                id=_anomaly_id(eid, "fiche_dsn"),
                employee_id=eid,
                employee_name=_employee_name(emp.get("first_name"), emp.get("last_name")),
                team_id=str(emp["team_id"]) if emp.get("team_id") else None,
                type="fiche_dsn",
                severity="bloquant",
                status="a_traiter",
                message=message,
            )
        )
    return anomalies


def _anomalies_retenues_a_poser(
    company_id: str, year: int, month: int, employees: List[Dict[str, Any]]
) -> List[PreflightAnomaly]:
    """Prêts et saisies du dernier bulletin repris, sans prêt ni saisie ouverts dans Martine.

    Regardé les premiers mois après la bascule. Jamais bloquant, et sans effet sur la
    revue si la lecture échoue : c'est un rappel, pas un contrôle du calcul.
    """
    try:
        bascule = lire_bascule(company_id)
        if bascule is None or not 1 <= rang_du_mois(year, month) - bascule.rang <= MOIS_DE_RAPPEL:
            return []
        ids = [str(e["id"]) for e in employees]
        bulletins = (
            supabase.table("payslips")
            .select("employee_id, payslip_data")
            .eq("company_id", company_id)
            .eq("year", bascule.annee)
            .eq("month", bascule.mois)
            .eq("origine", ORIGINE_IMPORTE)
            .in_("employee_id", ids)
            .execute()
            .data
            or []
        )
        prets = (
            supabase.table("employee_loans")
            .select("employee_id")
            .eq("company_id", company_id)
            .in_("status", ["draft", "active"])
            .execute()
            .data
            or []
        )
        saisies = (
            supabase.table("salary_seizures")
            .select("employee_id")
            .eq("company_id", company_id)
            .eq("status", "active")
            .execute()
            .data
            or []
        )
    except Exception:  # noqa: BLE001 - un rappel ne doit pas faire tomber la revue
        logger.warning("Retenues reprises illisibles pour la société %s", company_id, exc_info=True)
        return []
    ouverts = {
        "pret": {str(p["employee_id"]) for p in prets},
        "saisie": {str(s["employee_id"]) for s in saisies},
    }
    par_id = {str(e["id"]): e for e in employees}
    anomalies: List[PreflightAnomaly] = []
    for bulletin in bulletins:
        eid = str(bulletin["employee_id"])
        emp = par_id.get(eid)
        if emp is None:
            continue
        retenues = retenues_du_bulletin_repris(bulletin.get("payslip_data"))
        for nature in ("pret", "saisie"):
            du_type = [r for r in retenues if r.nature == nature]
            if not du_type or eid in ouverts[nature]:
                continue
            anomalies.append(
                PreflightAnomaly(
                    id=_anomaly_id(eid, f"retenue_a_poser_{nature}"),
                    employee_id=eid,
                    employee_name=_employee_name(emp.get("first_name"), emp.get("last_name")),
                    team_id=str(emp["team_id"]) if emp.get("team_id") else None,
                    type="retenue_a_poser",
                    sub_type=nature,
                    severity="a_verifier",
                    status="a_traiter",
                    message=" ".join(message_retenue(r, bascule.libelle) for r in du_type),
                )
            )
    return anomalies


def _noms_de_la_regle(regle: Dict[str, Any]) -> List[str]:
    """Le nom de la règle et celui de la saisie qu'elle écrit (type de prime lié)."""
    type_de_prime = regle.get("company_bonus_types")
    libelle = type_de_prime.get("libelle") if isinstance(type_de_prime, dict) else None
    return [str(n) for n in (regle.get("label"), libelle) if n]


#: Les seuls salariés que la génération des variables traite.
_STATUTS_GENERES = ("actif", "active")


def _regles_du_salarie(
    emp: Dict[str, Any], automatiques: List[Dict[str, Any]]
) -> tuple[List[str], List[tuple[List[str], str, str]]]:
    """Les règles automatiques qui visent ce salarié.

    Deux listes : les noms des règles qui paient sans choisir (elles font taire le
    rappel), et celles qui ne paient que certains postes ou jours (noms, libellé,
    restriction : le rappel reste, il le dit). Rien pour un salarié que la
    génération ne traite pas (en sortie…). Une condition illisible ne fait jamais
    tomber la revue : la règle ne compte pas, le rappel reste.
    """
    if str(emp.get("employment_status") or "") not in _STATUTS_GENERES:
        return [], []
    sans_choix: List[str] = []
    avec_choix: List[tuple[List[str], str, str]] = []
    for regle in automatiques:
        try:
            if not employee_matches_conditions(emp, regle.get("conditions") or {}):
                continue
            restriction = ce_que_la_regle_choisit(regle)
        except Exception:  # noqa: BLE001 - une règle malformée garde le rappel
            logger.warning(
                "Règle de variables illisible (%s) : rappel de prime gardé",
                regle.get("label"),
                exc_info=True,
            )
            continue
        if restriction is None:
            sans_choix.extend(_noms_de_la_regle(regle))
        else:
            avec_choix.append(
                (_noms_de_la_regle(regle), str(regle.get("label") or ""), restriction)
            )
    return sans_choix, avec_choix


def _anomalies_primes_a_saisir(
    company_id: str, year: int, month: int, employees: List[Dict[str, Any]]
) -> List[PreflightAnomaly]:
    """Primes versées les deux derniers mois repris, rien de saisi ce mois-ci.

    Regardé les premiers mois après la bascule. Jamais bloquant, et sans effet sur la
    revue si la lecture échoue : c'est un rappel, pas un contrôle du calcul.

    Une prime qu'une règle automatique active prépare à chaque bulletin (réglage
    « préparer les variables avant le bulletin ») n'est pas à saisir : avant le
    lancement, la saisie n'existe pas encore, et la saisir à la main la paierait deux
    fois. Seulement pour les salariés actifs que la règle vise, et seulement si elle
    paie sans choisir de postes ni de jours (`ce_que_la_regle_choisit`) : sinon le
    rappel reste et dit de vérifier la règle. Réglage coupé : rien n'écrit la prime
    en mode paie, le rappel reste.
    """
    try:
        bascule = lire_bascule(company_id)
        if bascule is None or not 1 <= rang_du_mois(year, month) - bascule.rang <= MOIS_DE_RAPPEL:
            return []
        annee_avant, mois_avant = (
            (bascule.annee, bascule.mois - 1) if bascule.mois > 1 else (bascule.annee - 1, 12)
        )
        ids = [str(e["id"]) for e in employees]
        bulletins = (
            supabase.table("payslips")
            .select("employee_id, year, month, calcul_du_brut:payslip_data->calcul_du_brut")
            .eq("company_id", company_id)
            .in_("year", sorted({bascule.annee, annee_avant}))
            .in_("month", sorted({bascule.mois, mois_avant}))
            .eq("origine", ORIGINE_IMPORTE)
            .in_("employee_id", ids)
            .execute()
            .data
            or []
        )
        saisies_du_mois = (
            supabase.table("monthly_inputs")
            .select("employee_id, name")
            .eq("company_id", company_id)
            .eq("year", year)
            .eq("month", month)
            .execute()
            .data
            or []
        )
        regles = (
            supabase.table("company_payroll_variable_rules")
            .select(
                "label, enabled, generation_mode, rule_type, conditions, "
                "company_bonus_types(libelle)"
            )
            .eq("company_id", company_id)
            .execute()
            .data
            or []
        )
        reglage = (
            supabase.table("company_planning_settings")
            .select("auto_generate_payroll_variables_before_payslip")
            .eq("company_id", company_id)
            .limit(1)
            .execute()
            .data
            or []
        )
    except Exception:  # noqa: BLE001 - un rappel ne doit pas faire tomber la revue
        logger.warning("Primes reprises illisibles pour la société %s", company_id, exc_info=True)
        return []
    dernier: Dict[str, Dict[str, Any]] = {}
    avant: Dict[str, Dict[str, Any]] = {}
    for b in bulletins:
        cible = (
            dernier
            if (b["year"], b["month"]) == (bascule.annee, bascule.mois)
            else avant
            if (b["year"], b["month"]) == (annee_avant, mois_avant)
            else None
        )
        if cible is not None:
            cible[str(b["employee_id"])] = {"calcul_du_brut": b.get("calcul_du_brut")}
    saisies: Dict[str, List[str]] = {}
    for ligne in saisies_du_mois:
        saisies.setdefault(str(ligne["employee_id"]), []).append(str(ligne.get("name") or ""))
    # Présence ↔ assiduité, sauf si la société a les deux primes : décidé sur les
    # bulletins repris et les règles de la société, jamais sur les saisies du mois.
    synonymes = synonymes_surs(
        (
            str(l.get("libelle") or "")
            for b in bulletins
            for l in (b.get("calcul_du_brut") or [])
            if isinstance(l, dict)
        ),
        [nom for r in regles for nom in _noms_de_la_regle(r)],
    )
    avant_bulletin = bool(
        reglage and reglage[0].get("auto_generate_payroll_variables_before_payslip")
    )
    automatiques = [
        r
        for r in regles
        if avant_bulletin and r.get("enabled") and r.get("generation_mode") == "auto"
    ]
    anomalies: List[PreflightAnomaly] = []
    for emp in employees:
        eid = str(emp["id"])
        sans_choix, avec_choix = _regles_du_salarie(emp, automatiques)
        portees = saisies.get(eid, []) + sans_choix
        messages: List[str] = []
        for p in primes_habituelles(dernier.get(eid), avant.get(eid)):
            if deja_saisie(p.libelle, portees, synonymes):
                continue
            regle = next(
                ((libelle, restriction) for noms, libelle, restriction in avec_choix
                 if deja_saisie(p.libelle, noms, synonymes)),
                None,
            )
            messages.append(
                message_regle_a_verifier(p, bascule.libelle, *regle)
                if regle
                else message_prime(p, bascule.libelle)
            )
        if not messages:
            continue
        anomalies.append(
            PreflightAnomaly(
                id=_anomaly_id(eid, "prime_a_saisir"),
                employee_id=eid,
                employee_name=_employee_name(emp.get("first_name"), emp.get("last_name")),
                team_id=str(emp["team_id"]) if emp.get("team_id") else None,
                type="prime_a_saisir",
                severity="a_verifier",
                status="a_traiter",
                message=" ".join(messages),
            )
        )
    return anomalies


#: À partir d'octobre : avant, l'écart annuel ne dit rien d'utilisable.
_PREMIER_MOIS_SMH = 10


def _calendriers_du_mois_precedent(
    company_id: str, employee_ids: List[str], year: int, month: int
) -> Dict[str, List[Any]]:
    annee, mois = (year - 1, 12) if month == 1 else (year, month - 1)
    lignes = (
        supabase.table("employee_schedules")
        .select("employee_id, planned_calendar")
        .eq("company_id", company_id)
        .eq("year", annee)
        .eq("month", mois)
        .in_("employee_id", employee_ids)
        .execute()
        .data
        or []
    )
    return {str(ligne["employee_id"]): _jours_du_calendrier(ligne)[0] for ligne in lignes}


def _anomalies_arrets_a_confirmer(
    company_id: str,
    year: int,
    month: int,
    employees: List[Dict[str, Any]],
    schedule_by_emp: Dict[str, Dict[str, Any]],
    absences_by_emp: Dict[str, List[Dict[str, Any]]],
    resolutions_by_key: Dict[str, Dict[str, Any]],
) -> List[PreflightAnomaly]:
    """Un arrêt au tournant du mois, rien de saisi ensuite : le mois partirait payé plein.

    Jamais bloquant : la gestionnaire le justifie (reprise confirmée) ou saisit l'arrêt.
    Sans effet sur la revue si la lecture échoue : c'est un rappel, pas un contrôle du calcul.
    """
    try:
        calendriers = _calendriers_du_mois_precedent(
            company_id, [str(e["id"]) for e in employees], year, month
        )
    except Exception:  # noqa: BLE001 - un rappel ne doit pas faire tomber la revue
        logger.warning("Calendriers du mois précédent illisibles pour %s", company_id, exc_info=True)
        return []
    anomalies: List[PreflightAnomaly] = []
    for emp in employees:
        eid = str(emp["id"])
        prevus, reels = _jours_du_calendrier(schedule_by_emp.get(eid))
        fin = fin_d_arret_a_confirmer(
            calendriers.get(eid, []), prevus, reels, absences_by_emp.get(eid, []), year, month
        )
        if fin is None:
            continue
        anomalies.append(
            _merge_resolution(
                PreflightAnomaly(
                    id=_anomaly_id(eid, "arret_a_confirmer"),
                    employee_id=eid,
                    employee_name=_employee_name(emp.get("first_name"), emp.get("last_name")),
                    team_id=str(emp["team_id"]) if emp.get("team_id") else None,
                    type="arret_a_confirmer",
                    severity="a_verifier",
                    status="a_traiter",
                    message=message_arret_a_confirmer(fin, year, month),
                ),
                resolutions_by_key.get(_resolution_key(eid, "arret_a_confirmer")),
            )
        )
    return anomalies


def _anomalies_smh_metallurgie(
    company_id: str, year: int, month: int, employees: List[Dict[str, Any]]
) -> List[PreflightAnomaly]:
    """Minimum annuel de la métallurgie (art. 138 à 140), jamais bloquant.

    Sans effet sur la revue si la lecture échoue : c'est un rappel, pas un contrôle du calcul.
    """
    if month < _PREMIER_MOIS_SMH:
        return []
    classes = {
        str(e["id"]): classe
        for e in employees
        if (classe := classe_controlable(e.get("classification_conventionnelle"), e.get("contract_type")))
    }
    if not classes:
        return []
    if bareme_smh_manque(year):
        return [
            PreflightAnomaly(
                id=_anomaly_id(str(e["id"]), "minimum_annuel"),
                employee_id=str(e["id"]),
                employee_name=_employee_name(e.get("first_name"), e.get("last_name")),
                team_id=str(e["team_id"]) if e.get("team_id") else None,
                type="minimum_annuel",
                severity="a_verifier",
                status="a_traiter",
                message=message_smh_absent(year),
            )
            for e in employees
            if str(e["id"]) in classes
        ]
    try:
        bulletins = (
            supabase.table("payslips")
            .select(
                "employee_id, month, salaire_brut:payslip_data->salaire_brut, "
                "calcul_du_brut:payslip_data->calcul_du_brut, "
                "is_bulletin_sortie:payslip_data->is_bulletin_sortie"
            )
            .eq("company_id", company_id)
            .eq("year", year)
            .lte("month", month)
            .in_("employee_id", sorted(classes))
            .execute()
            .data
            or []
        )
    except Exception:  # noqa: BLE001 - un rappel ne doit pas faire tomber la revue
        logger.warning("Bulletins illisibles pour le minimum annuel de %s", company_id, exc_info=True)
        return []
    par_salarie: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for bulletin in bulletins:
        par_salarie[str(bulletin["employee_id"])].append(bulletin)
    anomalies: List[PreflightAnomaly] = []
    for emp in employees:
        eid = str(emp["id"])
        if eid not in classes:
            continue
        specificites = emp.get("specificites_paie") or {}
        ecart = ecart_smh(
            mois_pleins(par_salarie.get(eid, []), year, emp.get("hire_date"), emp.get("contract_end_date")),
            classe=classes[eid],
            annee=year,
            duree_hebdo=float(emp.get("duree_hebdomadaire") or 0) or None,
            forfait_jours=is_forfait_jour(emp.get("statut"), emp.get("is_forfait_jour")),
            jours_forfait=(
                float(specificites["forfait_annual_days"])
                if isinstance(specificites, dict) and specificites.get("forfait_annual_days")
                else None
            ),
        )
        if ecart is None:
            continue
        anomalies.append(
            PreflightAnomaly(
                id=_anomaly_id(eid, "minimum_annuel"),
                employee_id=eid,
                employee_name=_employee_name(emp.get("first_name"), emp.get("last_name")),
                team_id=str(emp["team_id"]) if emp.get("team_id") else None,
                type="minimum_annuel",
                severity="a_verifier",
                status="a_traiter",
                message=message_smh(ecart, year),
            )
        )
    return anomalies


def _heures(valeur: float) -> str:
    """20,4 h"""
    return f"{abs(valeur):.1f}".replace(".", ",") + " h"


def _heures_signees(valeur: float) -> str:
    """+22,1 h ; −3,5 h"""
    return f"{'+' if valeur >= 0 else '−'}{_heures(valeur)}"


def _avec_le_compteur_de_modulation(
    company_id: str, year: int, month: int, anomalies: List[PreflightAnomaly]
) -> List[PreflightAnomaly]:
    """Au compteur de modulation reporté (Cartol), l'écart d'heures dit ce que
    le bulletin fera : compteur au début, heures de la période, compteur
    ensuite, heures sup à payer. Calculé par les fonctions du bulletin
    (`prevision_compteur_modulation`). Sans prévision, le message reste."""
    from app.modules.payroll.application.prevision_compteur_modulation import (
        phrase_du_compteur,
        prevoir_les_compteurs,
        societe_au_compteur_reporte,
    )

    ecarts = [
        a for a in anomalies if a.type == "ecart_heures" and not a.is_forfait_jour
    ]
    if not ecarts:
        return anomalies
    try:
        if not societe_au_compteur_reporte(company_id):
            return anomalies
    except Exception:
        logger.warning("Réglage du compteur de modulation illisible", exc_info=True)
        return anomalies
    try:
        previsions = prevoir_les_compteurs(
            company_id, [a.employee_id for a in ecarts], year, month
        )
    except Exception:
        # Jamais l'écran entier en panne pour une prévision : les messages d'écart restent.
        logger.warning("Prévision du compteur de modulation impossible", exc_info=True)
        return anomalies
    if not previsions:
        return anomalies
    a_completer = {id(a) for a in ecarts}
    resultat: List[PreflightAnomaly] = []
    for a in anomalies:
        prevision = previsions.get(a.employee_id) if id(a) in a_completer else None
        if prevision is None:
            resultat.append(a)
            continue
        message = (
            f"Écart avec le planning : {_heures_signees(a.ecart or 0.0)}. "
            f"Au bulletin, les semaines se comptent sur l'horaire du contrat. "
            f"{phrase_du_compteur(prevision)}"
        )
        resultat.append(a.model_copy(update={"message": message}))
    return resultat


def build_preflight_anomalies(
    company_id: str, year: int, month: int
) -> PreflightAnomaliesResponse:
    emp_res = (
        supabase.table("employees")
        # Entrée et fin de contrat : la période à saisir s'arrête à la sortie,
        # comme au garde-fou de génération. Le reste : la fiche que lira la DSN.
        .select(
            "id, first_name, last_name, statut, is_forfait_jour, team_id, "
            "employment_status, duree_hebdomadaire, "
            f"{', '.join(COLONNES_DE_LA_FICHE)}"
        )
        .eq("company_id", company_id)
        # En sortie : départ créé, dernier bulletin encore à faire ; ses heures
        # et ses conflits se contrôlent comme ceux d'un actif. En onboarding :
        # seule sa fiche DSN se contrôle.
        .in_("employment_status", ["actif", "en_sortie", "en_onboarding"])
        .execute()
    )
    fiches = emp_res.data or []
    anomalies_fiche_dsn = _anomalies_fiche_dsn(fiches, year, month)
    employees = [e for e in fiches if e.get("employment_status") != "en_onboarding"]
    if not employees:
        return PreflightAnomaliesResponse(
            year=year,
            month=month,
            total=len(anomalies_fiche_dsn),
            total_open=len(anomalies_fiche_dsn),
            total_treated=0,
            counts=_build_counts(anomalies_fiche_dsn),
            anomalies=anomalies_fiche_dsn,
        )

    employee_ids = [str(e["id"]) for e in employees]
    emp_by_id = {str(e["id"]): e for e in employees}

    sched_res = (
        supabase.table("employee_schedules")
        .select("employee_id, planned_calendar, actual_hours")
        .eq("company_id", company_id)
        .eq("year", year)
        .eq("month", month)
        .in_("employee_id", employee_ids)
        .execute()
    )
    schedule_by_emp = {str(r["employee_id"]): r for r in (sched_res.data or [])}
    # Un seul juge de « ce qui manque » : mois civil ∪ fenêtre des variables,
    # comme le moteur et le garde-fou de génération.
    periodes = charger_periodes_a_saisir(company_id, employees, year, month)
    # L'écart d'heures se juge lui aussi sur la fenêtre des variables, pas sur
    # le mois civil : les jours d'après l'arrêté relèvent du mois suivant (une
    # salariée pointée à 0 h du 21 au 25/09 était marquée bloquante en septembre).
    jours_de_la_fenetre = _jours_de_la_fenetre(
        company_id, employee_ids, periodes, year, month, schedule_by_emp
    )

    absences: List[Dict[str, Any]] = []
    try:
        from app.modules.absences.infrastructure.repository import absence_repository

        absences = absence_repository.list_validated_for_employees(employee_ids)
    except Exception:
        absences = []

    absences_by_emp: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for a in absences:
        absences_by_emp[str(a.get("employee_id", ""))].append(a)

    start, end = month_period_bounds(year, month)
    badgeuse_summaries = badgeuse_service.get_company_period_summary(
        company_id=company_id,
        start=start,
        end=end,
        employee_ids=employee_ids,
    )

    resolution_rows = preflight_repository.list_resolutions(company_id, year, month)
    resolutions_by_key = {
        _resolution_key(str(r["employee_id"]), str(r["anomaly_type"])): r
        for r in resolution_rows
    }

    from app.modules.schedules.infrastructure import punch_accounting_repository as par

    pending_punch_reviews = par.list_overtime_reviews(
        company_id, year=year, month=month, status="pending"
    )
    pending_by_emp: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in pending_punch_reviews:
        pending_by_emp[str(row["employee_id"])].append(row)

    anomalies: List[PreflightAnomaly] = []
    heures_sur_arret: List[HeuresSurArretSalarie] = []

    for emp in employees:
        eid = str(emp["id"])
        name = _employee_name(emp.get("first_name"), emp.get("last_name"))
        team_id = str(emp["team_id"]) if emp.get("team_id") else None
        forfait = is_forfait_jour(emp.get("statut"), emp.get("is_forfait_jour"))

        par_mois = jours_de_la_fenetre.get(eid)
        if par_mois is None:
            par_mois = [_jours_du_calendrier(schedule_by_emp.get(eid))]
        planned_days = [d for prevus, _ in par_mois for d in prevus]
        actual_days = [d for _, reels in par_mois for d in reels]

        heures_prevues = sum_hours([d.get("heures_prevues") for d in planned_days])
        heures_faites = sum_hours([d.get("heures_faites") for d in actual_days])
        ecart = heures_faites - heures_prevues
        periode = periodes.get(eid)
        if periode is not None and periode.conflits:
            heures_sur_arret.append(
                HeuresSurArretSalarie(
                    employee_id=eid,
                    jours=[c.en_detail() for c in periode.conflits],
                )
            )
        if periode is not None and periode.absents_a_typer:
            from app.modules.schedules.domain.absent_a_typer import message_absents_a_typer

            anomalies.append(
                PreflightAnomaly(
                    id=_anomaly_id(eid, "absent_a_typer"),
                    employee_id=eid,
                    employee_name=name,
                    team_id=team_id,
                    type="absent_a_typer",
                    severity="bloquant",
                    status="a_traiter",
                    is_forfait_jour=forfait,
                    jours_manquants=[d.isoformat() for d in periode.absents_a_typer],
                    message=message_absents_a_typer(
                        str(emp.get("first_name") or name), periode.absents_a_typer
                    ),
                )
            )
        row_status = compute_row_status(
            planned_days,
            actual_days,
            year,
            month,
            forfait,
            a_saisir=(periode.statut == "a_saisir") if periode is not None else None,
        )

        if row_status == "a_saisir":
            resume = resume_api(periode) if periode is not None else {}
            bloquants = [j.jour for j in periode.bloquants] if periode is not None else []
            if bloquants:
                debut, fin = periode.fenetre
                # « Fenêtre des variables » ne parlait à personne (Elsa, 26/11) :
                # le mois de paie et ses pointages, en clair.
                message = (
                    f"{phrase_jours_a_completer(len(bloquants), month, debut, fin)} : "
                    f"{libelle_plages(bloquants)} ({raisons_en_clair(periode.bloquants)})."
                )
            else:
                message = "Calendrier du mois incomplet — heures planifiées manquantes."
            anomaly = PreflightAnomaly(
                id=_anomaly_id(eid, "heures_non_saisies"),
                employee_id=eid,
                employee_name=name,
                team_id=team_id,
                type="heures_non_saisies",
                severity="bloquant",
                status="a_traiter",
                heures_prevues=heures_prevues,
                heures_faites=heures_faites,
                ecart=ecart,
                is_forfait_jour=forfait,
                jours_manquants=resume.get("jours_manquants", []),
                fenetre=resume.get("fenetre"),
                message=message,
            )
            anomalies.append(
                _merge_resolution(
                    anomaly,
                    resolutions_by_key.get(_resolution_key(eid, "heures_non_saisies")),
                )
            )

        if row_status == "saisi_avec_ecart":
            # Jour par jour, mois par mois : les numéros de jour se répètent
            # d'un mois à l'autre dans une fenêtre à cheval.
            day_details = [
                d
                for prevus, reels in par_mois
                for d in compute_day_ecarts(prevus, reels, forfait=forfait)
            ]
            heures_sup = sum(
                compute_heures_supplementaires(prevus, reels) for prevus, reels in par_mois
            )
            sub_type = "heures_sup" if heures_sup > 0 else None
            if forfait:
                # En jours, quelle que soit l'unité posée (prévu en heures,
                # réel en jours) : la différence d'heures n'aurait pas de sens.
                ecart_jours = sum(d["ecart"] for d in day_details)
                message = (
                    f"Écart entre jours prévus et jours travaillés ({ecart_jours:+.0f} j)."
                )
            else:
                message = f"Écart significatif entre planifié et réel ({_heures_signees(ecart)})."
            if heures_sup > 0:
                # Jour par jour, sans retirer les jours en dessous du planning :
                # ce n'est pas ce que le bulletin paiera (retour d'Elsa du 09/12).
                # Au compteur de modulation, la phrase du compteur le remplace.
                message += f" Heures faites au-delà du planning, jour par jour : {_heures(heures_sup)}."

            anomaly = PreflightAnomaly(
                id=_anomaly_id(eid, "ecart_heures"),
                employee_id=eid,
                employee_name=name,
                team_id=team_id,
                type="ecart_heures",
                severity="bloquant",
                status="a_traiter",
                heures_prevues=heures_prevues,
                heures_faites=heures_faites,
                ecart=ecart if not forfait else None,
                is_forfait_jour=forfait,
                sub_type=sub_type,
                detail_jours=[
                    PreflightDayEcartDetail(**d) for d in day_details
                ],
                message=message,
            )
            anomalies.append(
                _merge_resolution(
                    anomaly,
                    resolutions_by_key.get(_resolution_key(eid, "ecart_heures")),
                )
            )

        validated_days = validated_absence_days_in_month(
            absences_by_emp.get(eid, []), year, month
        )
        conflict_days = detect_absence_conflict_days(
            planned_days, validated_days, year, month
        )
        if conflict_days:
            anomaly = PreflightAnomaly(
                id=_anomaly_id(eid, "conflit_absence"),
                employee_id=eid,
                employee_name=name,
                team_id=team_id,
                type="conflit_absence",
                severity="a_verifier",
                status="a_traiter",
                conflict_days=conflict_days,
                message=(
                    f"Conflit entre absences validées et calendrier "
                    f"({pluriel(len(conflict_days), 'jour')})."
                ),
            )
            anomalies.append(
                _merge_resolution(
                    anomaly,
                    resolutions_by_key.get(_resolution_key(eid, "conflit_absence")),
                )
            )

        badge_summary = badgeuse_summaries.get(eid)
        if badge_summary and badge_summary.days_with_anomalies > 0:
            anomaly = PreflightAnomaly(
                id=_anomaly_id(eid, "pointage"),
                employee_id=eid,
                employee_name=name,
                team_id=team_id,
                type="pointage",
                severity="a_verifier",
                status="a_traiter",
                days_with_pointage_anomalies=badge_summary.days_with_anomalies,
                message=(
                    f"{pluriel(badge_summary.days_with_anomalies, 'jour')} avec pointage "
                    "incohérent (entrée/sortie)."
                ),
            )
            anomalies.append(
                _merge_resolution(
                    anomaly,
                    resolutions_by_key.get(_resolution_key(eid, "pointage")),
                )
            )

        emp_pending = pending_by_emp.get(eid) or []
        if emp_pending:
            total_hs = round(
                sum(float(r.get("overtime_hours") or 0) for r in emp_pending), 2
            )
            anomaly = PreflightAnomaly(
                id=_anomaly_id(eid, "hs_pointage_a_valider"),
                employee_id=eid,
                employee_name=name,
                team_id=team_id,
                type="hs_pointage_a_valider",
                severity="a_verifier",
                status="a_traiter",
                ecart=total_hs,
                message=(
                    f"{pluriel(len(emp_pending), 'jour')} avec HS pointage à valider "
                    f"({total_hs:.2f} h)."
                ),
            )
            anomalies.append(
                _merge_resolution(
                    anomaly,
                    resolutions_by_key.get(
                        _resolution_key(eid, "hs_pointage_a_valider")
                    ),
                )
            )

    anomalies = _avec_le_compteur_de_modulation(company_id, year, month, anomalies)

    from app.modules.modulation.application import overtime_routing_queries as otr_q
    from app.modules.modulation.infrastructure import repository as mod_repo

    mod_settings = mod_repo.get_modulation_settings(company_id)
    if mod_settings.hs_routing_policy == "manual":
        routing_rows = otr_q.list_overtime_routing(company_id, year, month)
        for row in routing_rows:
            if row.get("status") == "validated":
                continue
            eid = str(row["employee_id"])
            emp = emp_by_id.get(eid) or {}
            anomaly = PreflightAnomaly(
                id=_anomaly_id(eid, "hs_routing_pending"),
                employee_id=eid,
                employee_name=str(row.get("employee_name") or _employee_name(
                    emp.get("first_name"), emp.get("last_name")
                )),
                team_id=str(emp["team_id"]) if emp.get("team_id") else None,
                type="hs_routing_pending",
                severity="bloquant",
                status="a_traiter",
                message=(
                    f"{float(row.get('total_hs_hours') or 0):.1f} h sup. — "
                    "décision payer / compteur requise."
                ),
            )
            anomalies.append(anomaly)

    # Bulletins du mois calculés sur une fenêtre qui a changé depuis : la paie
    # n'est plus celle que la gestionnaire croit avoir lancée.
    fenetre = resoudre_fenetre_variables(company_id, year, month)
    for ligne in bulletins_sur_une_autre_fenetre(company_id, year, month, fenetre):
        eid = str(ligne.get("employee_id") or "")
        emp = emp_by_id.get(eid)
        if not emp:
            continue
        ancien_debut, ancienne_fin = str(ligne.get("debut") or ""), str(ligne.get("fin") or "")
        ancienne = (
            f"{ancien_debut[8:10]}/{ancien_debut[5:7]} → {ancienne_fin[8:10]}/{ancienne_fin[5:7]}"
        )
        anomalies.append(
            PreflightAnomaly(
                id=_anomaly_id(eid, "fenetre_modifiee"),
                employee_id=eid,
                employee_name=_employee_name(emp.get("first_name"), emp.get("last_name")),
                team_id=str(emp["team_id"]) if emp.get("team_id") else None,
                type="fenetre_modifiee",
                severity="a_verifier",
                status="a_traiter",
                is_forfait_jour=is_forfait_jour(emp.get("statut"), emp.get("is_forfait_jour")),
                fenetre={
                    "debut": fenetre.debut.isoformat(),
                    "fin": fenetre.fin.isoformat(),
                    "semaines": semaines_iso(fenetre.debut, fenetre.fin),
                    "origine": fenetre.origine,
                },
                message=(
                    f"Bulletin calculé sur la fenêtre {ancienne} ; celle du mois est "
                    f"{fenetre.debut:%d/%m} → {fenetre.fin:%d/%m} : à régénérer."
                ),
            )
        )

    anomalies.extend(anomalies_fiche_dsn)
    anomalies.extend(_anomalies_retenues_a_poser(company_id, year, month, employees))
    anomalies.extend(_anomalies_primes_a_saisir(company_id, year, month, employees))
    anomalies.extend(_anomalies_smh_metallurgie(company_id, year, month, employees))
    anomalies.extend(
        _anomalies_arrets_a_confirmer(
            company_id, year, month, employees, schedule_by_emp, absences_by_emp, resolutions_by_key
        )
    )
    counts = _build_counts(anomalies)
    total_open = sum(1 for a in anomalies if a.status in OPEN_STATUSES)
    total_treated = len(anomalies) - total_open

    return PreflightAnomaliesResponse(
        year=year,
        month=month,
        total=len(anomalies),
        total_open=total_open,
        total_treated=total_treated,
        counts=counts,
        anomalies=anomalies,
        heures_sur_arret=heures_sur_arret,
    )


def justify_anomaly(
    *,
    company_id: str,
    employee_id: str,
    year: int,
    month: int,
    anomaly_type: str,
    motif: str,
    commentaire: Optional[str],
    resolved_by: str,
) -> Dict[str, Any]:
    if anomaly_type in NON_JUSTIFIABLES:
        raise ValueError(
            "Une fiche incomplète pour la DSN ne se justifie pas : complétez la fiche du salarié."
        )
    if motif == "autre" and not (commentaire or "").strip():
        raise ValueError("Un commentaire est obligatoire pour le motif « Autre ».")
    return preflight_repository.upsert_resolution(
        company_id=company_id,
        employee_id=employee_id,
        year=year,
        month=month,
        anomaly_type=anomaly_type,
        status="justifie",
        motif=motif,
        commentaire=commentaire,
        resolved_by=resolved_by,
    )


def remove_anomaly_justification(
    *,
    company_id: str,
    employee_id: str,
    year: int,
    month: int,
    anomaly_type: str,
) -> None:
    preflight_repository.delete_resolution(
        company_id=company_id,
        employee_id=employee_id,
        year=year,
        month=month,
        anomaly_type=anomaly_type,
    )


def acknowledge_preflight_launch(
    *,
    company_id: str,
    year: int,
    month: int,
    open_anomalies_count: int,
    anomaly_types_summary: List[str],
    commentaire: Optional[str],
    acknowledged_by: str,
) -> Dict[str, Any]:
    return preflight_repository.insert_acknowledgement(
        company_id=company_id,
        year=year,
        month=month,
        open_anomalies_count=open_anomalies_count,
        anomaly_types_summary=anomaly_types_summary,
        commentaire=commentaire,
        acknowledged_by=acknowledged_by,
    )


def _jours_du_calendrier(ligne: Optional[Dict[str, Any]]) -> tuple[list, list]:
    """(jours prévus, jours réels) d'une ligne employee_schedules."""
    ligne = ligne or {}
    prevu = ligne.get("planned_calendar") or {}
    reel = ligne.get("actual_hours") or {}
    return (
        list(prevu.get("calendrier_prevu", []) if isinstance(prevu, dict) else []),
        list(reel.get("calendrier_reel", []) if isinstance(reel, dict) else []),
    )


def _jours_de_la_fenetre(
    company_id: str,
    employee_ids: List[str],
    periodes: Dict[str, Any],
    year: int,
    month: int,
    schedule_by_emp: Dict[str, Dict[str, Any]],
) -> Dict[str, List[tuple[list, list]]]:
    """Par salarié, les (prévus, réels) de chaque mois, bornés à la fenêtre des variables."""
    from datetime import date

    fenetre = next((p.fenetre for p in periodes.values() if p is not None), None)
    if fenetre is None:
        return {}
    debut, fin = fenetre
    mois_couverts: List[tuple[int, int]] = []
    a, m = debut.year, debut.month
    while (a, m) <= (fin.year, fin.month):
        mois_couverts.append((a, m))
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)

    lignes: Dict[tuple[int, int], Dict[str, Dict[str, Any]]] = {(year, month): schedule_by_emp}
    for cle in mois_couverts:
        if cle in lignes:
            continue
        res = (
            supabase.table("employee_schedules")
            .select("employee_id, planned_calendar, actual_hours")
            .eq("company_id", company_id)
            .eq("year", cle[0])
            .eq("month", cle[1])
            .in_("employee_id", employee_ids)
            .execute()
        )
        lignes[cle] = {str(r["employee_id"]): r for r in (res.data or [])}

    def dans_la_fenetre(cle: tuple[int, int], jour: Dict[str, Any]) -> bool:
        try:
            return debut <= date(cle[0], cle[1], int(jour.get("jour") or 0)) <= fin
        except (TypeError, ValueError):
            return False

    resultat: Dict[str, List[tuple[list, list]]] = {}
    for eid in employee_ids:
        par_mois = []
        for cle in mois_couverts:
            prevus, reels = _jours_du_calendrier(lignes.get(cle, {}).get(eid))
            par_mois.append(
                (
                    [j for j in prevus if dans_la_fenetre(cle, j)],
                    [j for j in reels if dans_la_fenetre(cle, j)],
                )
            )
        resultat[eid] = par_mois
    return resultat
