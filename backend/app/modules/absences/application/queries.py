"""
Queries (cas d'usage lecture) du module absences.

Utilise domain (règles) et infrastructure (repository, providers, queries).
Retourne des dicts / listes de dicts compatibles avec les schémas de réponse API.
"""

from __future__ import annotations
from app.shared.domain.conge_parental import est_conge_parental
from app.shared.domain.effectif_seuils import effectif_retenu
from app.shared.seniority_reference import resolve_seniority_reference_date
from app.modules.payroll.infrastructure.arrets_connus import arrets_connus_du_salarie
from app.modules.payroll.infrastructure.salaires_de_reference import (
    poser_salaires_de_reference,
)
from app.core.logging import get_logger

logger = get_logger("modules.absences.application.queries")

import calendar
from datetime import date, datetime, timedelta
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

from app.core.database import supabase
from app.modules.absences.domain.enums import IJSS_ELIGIBLE_TYPES
from app.modules.absences.application.balance_display import balances_to_api_list
from app.modules.absences.domain.leave_policy import (
    DEFAULT_LEAVE_POLICY,
    EmployeeLeaveAdjustment,
    LeavePolicySettings,
    RTT_ANNUAL_DAYS_DEFAULT,
)
from app.modules.absences.domain.rules import (
    compute_absence_balances,
    compute_cp_balances_for_bulletin,
    count_absence_days_taken,
    debut_du_deroule_cp,
    poser_les_ajustements_des_compteurs,
    resolve_rtt_annual_base,
    validate_conge_paye_request_days,
)
from app.modules.absences.application.cp_seniority_queries import (
    compute_and_persist_grant,
    forfait_individuel_du_salarie,
    get_forfait_annual_days_adjusted,
    load_employee_cp_seniority_context,
)
from app.modules.absences.domain.cp_seniority import (
    CpSenioritySettings,
    EmployeeCpSeniorityContext,
)
from app.modules.absences.infrastructure.cp_seniority_repository import (
    get_cp_seniority_settings,
)
from app.modules.absences.infrastructure.leave_settings_repository import (
    get_applicable_adjustment,
    get_leave_policy,
)
from app.modules.absences.infrastructure.planning_cp_repository import (
    get_cp_opening_reference_dates,
)
from app.modules.absences.infrastructure.providers import (
    evenement_familial_provider,
    storage_provider,
)
from app.modules.absences.application.service import resolve_employee_id_for_user
from app.modules.absences.infrastructure.queries import (
    dernier_bulletin_repris,
    get_employee_hire_date,
    get_employee_company_id,
    get_employees_hire_dates_batch,
    get_planned_calendar,
    get_repos_credits_by_employee_year,
)
from app.modules.absences.infrastructure.repository import absence_repository
from app.modules.maintenance_settings.application.queries import get_maintenance_settings
from app.modules.payroll.engine.contexte import ChargerContexte
from app.modules.payroll.engine.maintien_salaire_service import (
    calculer_maintien,
    calculer_regularisation_at,
    _est_maintien_eligible_seniority,
    _mois_anciennete,
    _qualifier_arret,
    resolve_subrogation_active,
)
from app.modules.users.schemas.responses import User

BUCKET_LEAVE_ATTACHMENTS = "leave_attachments"


def resolve_nombre_enfants_employee(employee_id: str) -> int:
    """Nombre d'enfants à charge (specificites_paie ou 0)."""
    try:
        resp = (
            supabase.table("employees")
            .select("specificites_paie")
            .eq("id", employee_id)
            .maybe_single()
            .execute()
        )
        row = resp.data if resp else None
        if not row:
            return 0
        spec = row.get("specificites_paie") or {}
        if isinstance(spec, dict):
            for key in ("nombre_enfants", "nombre_enfants_a_charge", "enfants_a_charge"):
                val = spec.get(key)
                if isinstance(val, (int, float)) and val >= 0:
                    return int(val)
    except Exception:
        logger.exception("Lecture nombre_enfants employé %s", employee_id)
    return 0


def build_historique_arrets_annee(
    employee_id: str,
    year: int,
    *,
    exclude_request_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Historique des arrêts validés de l'année (pour continuité / carence employeur)."""
    try:
        resp = (
            supabase.table("absence_requests")
            .select("id, type, arret_type, selected_days, status")
            .eq("employee_id", employee_id)
            .eq("status", "validated")
            .execute()
        )
        rows = resp.data or []
    except Exception:
        logger.exception("Historique arrêts employé %s", employee_id)
        return []

    historique: List[Dict[str, Any]] = []
    for row in rows:
        if exclude_request_id and str(row.get("id")) == str(exclude_request_id):
            continue
        if row.get("type") not in IJSS_ELIGIBLE_TYPES:
            continue
        days_raw = row.get("selected_days") or []
        if not days_raw:
            continue
        parsed = sorted(_parse_absence_day(d) for d in days_raw)
        if parsed[0].year != year:
            continue
        historique.append(
            {
                "arret_type": row.get("arret_type") or "maladie_simple",
                "date_debut": parsed[0].isoformat(),
                "date_fin": parsed[-1].isoformat(),
            }
        )
    return historique


def _enrich_with_signed_urls(
    items: List[dict],
    path_key: str = "attachment_url",
    bucket: str = BUCKET_LEAVE_ATTACHMENTS,
) -> None:
    """Remplace les chemins par les URLs signées (modifie items en place)."""
    paths = [it[path_key] for it in items if it.get(path_key)]
    if not paths:
        return
    try:
        url_map = storage_provider.create_signed_urls(
            paths, bucket, expiry_seconds=3600
        )
        for it in items:
            if it.get(path_key) in url_map:
                it[path_key] = url_map[it[path_key]]
    except Exception as e:
        logger.warning(f'[WARNING] Erreur URLs signées: {e}')


def get_upload_url_signed(user_id: str, filename: str) -> dict:
    """Génère une URL signée pour l'upload d'un justificatif. Retourne {"path": ..., "signedURL": ...}."""
    _root, extension = filename.rsplit(".", 1) if "." in filename else (filename, "")
    if "." in filename and extension:
        extension = f".{extension}"
    else:
        extension = ""
    unique_filename = f"{datetime.now().isoformat()}-{uuid4().hex}{extension}"
    path = f"{user_id}/{unique_filename}"
    url = storage_provider.create_signed_upload_url(path, BUCKET_LEAVE_ATTACHMENTS)
    return {"path": path, "signedURL": url}


def _hours_per_rest_day(company_id: str | None) -> float:
    """Réglage société heures/journée de repos (défaut 7 h) — pivot unique
    jours↔heures du repos compensateur."""
    if not company_id:
        return 7.0
    try:
        from app.modules.repos_compensateur.infrastructure.settings_repository import (
            get_contingent_settings,
        )

        return float(get_contingent_settings(str(company_id)).hours_per_rest_day or 7.0)
    except Exception:
        return 7.0


def _hours_per_rest_day_for_employee(employee_id: str) -> float:
    """Variante par salarié — toute erreur (id inconnu, réseau) replie sur 7 h."""
    try:
        return _hours_per_rest_day(get_employee_company_id(employee_id))
    except Exception:
        return 7.0


def get_absence_requests(
    status: str | None = None, *, company_id: str
) -> List[dict]:
    """Liste des demandes pour une entreprise, enrichies employé + soldes + URLs signées."""
    requests = absence_repository.list_by_status(status, company_id=company_id)
    if not requests:
        return []

    employee_ids = list({req["employee"]["id"] for req in requests})
    today = date.today()
    hire_dates = get_employees_hire_dates_batch(employee_ids)
    validated_reqs = absence_repository.list_validated_for_employees(employee_ids)
    repos_credits_by_emp = get_repos_credits_by_employee_year(employee_ids, today.year)
    hprd = _hours_per_rest_day(company_id)

    balances_map: dict[str, List[dict]] = {}
    for emp_id in employee_ids:
        if emp_id not in hire_dates:
            continue
        hire_date = hire_dates[emp_id]
        emp_validated = [r for r in validated_reqs if r["employee_id"] == emp_id]
        policy, adjustment, rtt_base, cp_seniority = _leave_context(
            emp_id, today.year, company_id
        )
        extras = _cp_balance_extras(
            emp_id, today, company_id, policy, cp_seniority
        )
        soldes = compute_absence_balances(
            hire_date,
            emp_validated,
            today,
            repos_acquis=repos_credits_by_emp.get(emp_id, 0.0),
            rtt_annual_base=rtt_base,
            policy=policy,
            adjustment=adjustment,
            hours_per_rest_day=hprd,
            **extras,
        )
        balances_map[emp_id] = balances_to_api_list(
            soldes, policy=policy, cp_seniority=cp_seniority
        )

    for req in requests:
        emp_id = req["employee"]["id"]
        req["employee"]["balances"] = balances_map.get(emp_id, [])
        if req.get("type") == "evenement_familial" and req.get("event_subtype"):
            hire_date = hire_dates.get(emp_id)
            solde_data = evenement_familial_provider.get_solde_evenement(
                emp_id, req["event_subtype"], hire_date
            )
            req["event_familial_cycles_consumed"] = solde_data.get(
                "cycles_completed", 0
            )

    _enrich_with_signed_urls(requests)
    return requests


def get_absences_for_employee(employee_id: str) -> List[dict]:
    """Historique des demandes pour un employé, avec URLs signées des justificatifs."""
    data = absence_repository.list_by_employee_id(employee_id)
    if not data:
        return []
    _enrich_with_signed_urls(data)
    return data


def update_absence_request_signed_url_single(request_id: str) -> dict | None:
    """Met à jour une demande avec l'URL signée du justificatif si présent. Retourne la demande ou None."""
    data = absence_repository.get_by_id(request_id)
    if not data:
        return None
    if data.get("attachment_url"):
        try:
            url = storage_provider.create_signed_url(
                data["attachment_url"],
                BUCKET_LEAVE_ATTACHMENTS,
                expiry_seconds=3600,
            )
            if url:
                data["attachment_url"] = url
        except Exception as e:
            logger.warning(f'[WARNING] Erreur URL signée: {e}')
    return data


def get_absence_request_detail(
    user_id: str, company_id: str, absence_id: str
) -> dict:
    """Détail d'une absence pour le collaborateur connecté (avec statut attestation IJSS)."""
    employee_id = resolve_employee_id_for_user(user_id, company_id)
    if not employee_id:
        raise LookupError("Profil collaborateur sans employé associé.")
    row = absence_repository.get_by_id(absence_id)
    if not row:
        raise LookupError("Demande non trouvée.")
    if str(row.get("employee_id")) != str(employee_id):
        raise PermissionError("Accès refusé à cette absence.")
    enriched = update_absence_request_signed_url_single(absence_id)
    if enriched is None:
        raise LookupError("Demande non trouvée.")
    return enriched


def _get_employee_company_id(employee_id: str) -> str | None:
    return get_employee_company_id(employee_id)


#: Dès 2027, les congés d'ancienneté ne changent plus le nombre de RTT : le jour
#: de congé en plus et le jour de forfait en moins se compensent. Quadra donnait
#: le même droit à tous en janvier 2026 (13 à Cartol, 9 à LEWIS). 2026 garde
#: l'ancien calcul : les soldes repris du cabinet ont été calés dessus.
PREMIERE_ANNEE_RTT_SANS_ANCIENNETE = 2027


def _resolve_employee_rtt_base(
    employee_id: str,
    company_id: str | None,
    year: int,
    policy: LeavePolicySettings,
) -> float:
    from app.modules.absences.application.leave_settings_queries import (
        _load_observed_holiday_ids,
    )

    cid = company_id or _get_employee_company_id(employee_id)
    return rtt_annuels_du_salarie(
        employee_id,
        cid,
        year,
        policy,
        observed_holiday_ids=_load_observed_holiday_ids(cid) if cid else None,
    )


def rtt_annuels_du_salarie(
    employee_id: str,
    company_id: str | None,
    year: int,
    policy: LeavePolicySettings,
    *,
    observed_holiday_ids: list[str] | None,
    employee_ctx: EmployeeCpSeniorityContext | None = None,
    cp_seniority: CpSenioritySettings | None = None,
) -> float:
    """Droit RTT de l'année : forfait de la fiche (réduit : 43 jours donnent
    1,46 RTT, pas 7,33), sinon celui des réglages de la société. Une liste passe
    la fiche et les réglages déjà lus, pour ne pas relire salarié par salarié."""
    jours = None
    if policy.rtt_use_forfait_jours_formula and company_id:
        ancien_calcul = year < PREMIERE_ANNEE_RTT_SANS_ANCIENNETE and (
            cp_seniority is None
            or (cp_seniority.is_active and cp_seniority.forfait_reduction_enabled)
        )
        if ancien_calcul:
            jours = get_forfait_annual_days_adjusted(employee_id, company_id, year)
        if jours is None:
            jours = forfait_individuel_du_salarie(employee_id, employee_ctx)
    return resolve_rtt_annual_base(
        year, policy, observed_holiday_ids=observed_holiday_ids, forfait_days_override=jours
    )


def _leave_context(
    employee_id: str, year: int, company_id: str | None = None
) -> tuple:
    cid = company_id or _get_employee_company_id(employee_id)
    if not cid:
        return (
            DEFAULT_LEAVE_POLICY,
            EmployeeLeaveAdjustment.empty(),
            RTT_ANNUAL_DAYS_DEFAULT,
            CpSenioritySettings.disabled(),
        )
    policy = get_leave_policy(cid)
    adjustment = get_applicable_adjustment(employee_id, year)
    rtt_base = _resolve_employee_rtt_base(employee_id, cid, year, policy)
    cp_seniority = get_cp_seniority_settings(cid)
    return policy, adjustment, rtt_base, cp_seniority


def _cp_balance_extras(
    employee_id: str,
    ref_date: date,
    company_id: str | None,
    policy,
    cp_seniority: CpSenioritySettings,
) -> dict:
    ctx = load_employee_cp_seniority_context(employee_id)
    cid = company_id or _get_employee_company_id(employee_id)
    if cid and cp_seniority.is_active:
        compute_and_persist_grant(
            cid, employee_id, cp_seniority, ctx, ref_date, policy=policy
        )
    return {"cp_seniority": cp_seniority, "employee_ctx": ctx}


def _parse_hire_date(employee_id: str) -> date | None:
    hire_date_raw = get_employee_hire_date(employee_id)
    if not hire_date_raw:
        return None
    return (
        date.fromisoformat(hire_date_raw)
        if isinstance(hire_date_raw, str)
        else hire_date_raw
    )


def _jours_dates(selected_days: list) -> list[date]:
    parsed_days: list[date] = []
    for day in selected_days:
        if isinstance(day, date):
            parsed_days.append(day)
        elif isinstance(day, str):
            parsed_days.append(date.fromisoformat(day[:10]))
    return parsed_days


def cp_shortfall_message(
    employee_id: str, selected_days: list, demi_journees: dict | None = None
) -> str | None:
    """Avertissement « Solde de congés payés insuffisant » d'une saisie RH :
    même solde que le contrôle d'une demande salarié (validés et en attente,
    CET compris), mais la pose est faite."""
    from app.modules.absences.domain.rules import (
        get_available_conge_paye_days,
        message_solde_cp_insuffisant,
        quotite_demi_journees,
    )

    hire_date = _parse_hire_date(employee_id)
    if not hire_date:
        return None
    employee_requests = absence_repository.list_by_employee_id(employee_id)
    policy, adjustment, _, cp_seniority = _leave_context(employee_id, date.today().year)
    try:
        from app.modules.cet.application.queries import (
            get_cet_cp_extra_committed_for_absences,
        )

        extra_cet = get_cet_cp_extra_committed_for_absences(employee_id, date.today().year)
    except Exception:
        extra_cet = 0.0
    extras = _cp_balance_extras(employee_id, date.today(), None, policy, cp_seniority)
    disponible = get_available_conge_paye_days(
        hire_date,
        employee_requests,
        date.today(),
        policy=policy,
        adjustment=adjustment,
        extra_committed_days=extra_cet,
        **extras,
    )
    return message_solde_cp_insuffisant(
        disponible, quotite_demi_journees(_jours_dates(selected_days), demi_journees)
    )


def assert_employee_conge_paye_request_allowed(
    employee_id: str, selected_days: list, demi_journees: dict | None = None
) -> None:
    """
    Vérifie qu'une demande CP salarié ne dépasse pas le solde disponible
    (validés + pending). Lève ValueError ou LookupError.
    """
    hire_date = _parse_hire_date(employee_id)
    if not hire_date:
        raise LookupError("Date d'embauche non trouvée pour l'employé.")
    parsed_days = _jours_dates(selected_days)
    employee_requests = absence_repository.list_by_employee_id(employee_id)
    policy, adjustment, _, cp_seniority = _leave_context(employee_id, date.today().year)
    extra_cet = 0.0
    try:
        from app.modules.cet.application.queries import (
            get_cet_cp_extra_committed_for_absences,
        )

        extra_cet = get_cet_cp_extra_committed_for_absences(
            employee_id, date.today().year
        )
    except Exception:
        extra_cet = 0.0
    extras = _cp_balance_extras(
        employee_id, date.today(), None, policy, cp_seniority
    )
    validate_conge_paye_request_days(
        hire_date,
        employee_requests,
        parsed_days,
        policy=policy,
        adjustment=adjustment,
        extra_committed_days=extra_cet,
        demi_journees=demi_journees,
        **extras,
    )


def rtt_shortfall_message(
    employee_id: str, selected_days: list, demi_journees: dict | None = None
) -> str | None:
    """Phrase « Solde RTT insuffisant » si le solde du jour ne couvre pas la pose."""
    from app.modules.absences.domain.rules import (
        message_solde_rtt_insuffisant,
        quotite_demi_journees,
    )

    soldes = get_absence_balances_at_date(employee_id, date.today())
    if not soldes:
        return None
    parsed_days = [
        d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
        for d in selected_days
    ]
    return message_solde_rtt_insuffisant(
        float((soldes.get("rtt") or {}).get("solde") or 0),
        quotite_demi_journees(parsed_days, demi_journees),
    )


def refus_repos_seniors(
    employee_id: str, selected_days: list, demi_journees: dict | None = None
) -> str | None:
    """Phrase qui refuse une pose de repos senior (case éteinte, demi-journée,
    droit dépassé, date de naissance absente), ou `None`."""
    from app.modules.absences.domain.repos_seniors import (
        droit_repos_seniors,
        fin_de_prise,
        jours_repos_seniors_poses,
        premier_juin_de_rattachement,
        refus_pose_repos_seniors,
    )

    company_id = get_employee_company_id(employee_id)
    if not company_id:
        return None  # salarié inconnu : la création lève LookupError ensuite
    policy = get_leave_policy(company_id)
    jours = [
        d if isinstance(d, date) else date.fromisoformat(str(d)[:10])
        for d in selected_days
    ]
    if not policy.repos_seniors_enabled or demi_journees:
        return refus_pose_repos_seniors(
            enabled=policy.repos_seniors_enabled,
            jours_demandes=jours,
            demi_journees=bool(demi_journees),
            droit_par_periode={},
            deja_poses_par_periode={},
        )
    ctx = load_employee_cp_seniority_context(employee_id)
    validees = absence_repository.list_validated_for_employees([employee_id])
    periodes = {premier_juin_de_rattachement(j) for j in jours}
    droits = {
        p: droit_repos_seniors(
            ctx.birth_date, p, validees, date_embauche=_parse_hire_date(employee_id)
        )
        for p in periodes
    }
    deja = {p: jours_repos_seniors_poses(validees, p, fin_de_prise(p)) for p in periodes}
    return refus_pose_repos_seniors(
        enabled=True,
        jours_demandes=jours,
        demi_journees=False,
        droit_par_periode=droits,
        deja_poses_par_periode=deja,
    )


def get_absence_balances_at_date(
    employee_id: str, ref_date: date
) -> dict[str, dict[str, float]] | None:
    """Soldes CP / RTT / repos à une date de référence (même logique que la page Absences)."""
    hire_date = _parse_hire_date(employee_id)
    if not hire_date:
        return None
    validated_list = absence_repository.list_validated_for_employees([employee_id])
    repos_credits = get_repos_credits_by_employee_year([employee_id], ref_date.year)
    repos_acquis = repos_credits.get(employee_id, 0.0)
    policy, adjustment, rtt_base, cp_seniority = _leave_context(employee_id, ref_date.year)
    extras = _cp_balance_extras(employee_id, ref_date, None, policy, cp_seniority)
    return compute_absence_balances(
        hire_date,
        validated_list,
        ref_date,
        repos_acquis=repos_acquis,
        rtt_annual_base=rtt_base,
        policy=policy,
        adjustment=adjustment,
        hours_per_rest_day=_hours_per_rest_day_for_employee(employee_id),
        jours_non_assimiles=jours_non_assimiles_au_planning(
            employee_id,
            ref_date,
            getattr(policy, "cp_reference_period_start_month", 6),
            debut_du_deroule_cp(hire_date, adjustment, policy),
        ),
        **extras,
    )


def _reprise_posterieure_au_bulletin(employee_id: str, ref_date: date) -> bool:
    """La reprise des soldes de congés est-elle postérieure au bulletin ?

    Sans reprise datée, rien n'est bloqué : le comportement d'avant est
    conservé pour toutes les sociétés qui n'en ont pas.
    """
    try:
        reprise = get_cp_opening_reference_dates([employee_id]).get(employee_id)
    except Exception:
        logger.warning(
            "Date de reprise des congés illisible pour %s : compteurs calculés "
            "comme avant",
            employee_id,
            exc_info=True,
        )
        return False
    return bool(reprise) and ref_date < reprise


def _jour_iso(valeur: object) -> date | None:
    try:
        return date.fromisoformat(str(valeur)[:10])
    except ValueError:
        return None


def conges_jusqu_a(absences: list[dict], date_limite: date | None) -> list[dict]:
    """Les congés payés posés jusqu'à `date_limite` seulement.

    Un congé posé après l'arrêté des variables est payé sur le bulletin du mois
    suivant : il ne sort du solde imprimé qu'avec lui (décision du 28/09/2026,
    « congés dans la fenêtre des variables uniquement, pas d'exception »).
    """
    if date_limite is None:
        return absences
    retenues: list[dict] = []
    for absence in absences:
        if absence.get("type") != "conge_paye":
            retenues.append(absence)
            continue
        jours = [
            jour
            for jour in absence.get("selected_days") or []
            if (_jour_iso(jour) or date.max) <= date_limite
        ]
        if jours:
            retenues.append({**absence, "selected_days": jours})
    return retenues


def _date_de_sortie(employee_id: str) -> date | None:
    """Dernier jour travaillé du départ en cours, sinon fin de contrat prévue."""
    from app.core.database import supabase

    try:
        fiche = (
            supabase.table("employees")
            .select("contract_end_date, current_exit_id")
            .eq("id", employee_id)
            .limit(1)
            .execute()
            .data
        )
    except Exception:
        return None
    if not fiche:
        return None
    brut = fiche[0].get("contract_end_date")
    if fiche[0].get("current_exit_id"):
        try:
            depart = (
                supabase.table("employee_exits")
                .select("last_working_day, status")
                .eq("id", fiche[0]["current_exit_id"])
                .limit(1)
                .execute()
                .data
            )
            if depart and str(depart[0].get("status") or "") not in ("annulee", "cancelled"):
                brut = depart[0].get("last_working_day") or brut
        except Exception:
            pass
    return _jour_iso(brut)


def jours_non_assimiles_au_planning(
    employee_id: str, ref_date: date, start_month: int = 6, depuis: date | None = None
) -> frozenset[date]:
    """Jours « Absence non rémunérée » du planning, de l'ouverture de la période
    de congés précédente à `ref_date` : ils n'acquièrent aucun congé (C. trav.
    L3141-3 à L3141-5, cf. `cp_absences_non_assimilees`).

    `depuis` : la reprise des soldes (ou l'entrée) d'où les périodes se
    déroulent ; une absence d'il y a trois ans pèse encore sur le report.

    Une lecture ratée ne bloque pas le bulletin : elle se note en repli et les
    compteurs se calculent comme avant."""
    from app.core.database import supabase
    from app.modules.absences.domain.cp_absences_non_assimilees import (
        jours_non_assimiles_du_planning,
    )
    from app.modules.absences.domain.rules import get_cp_previous_reference_period

    debut, _ = get_cp_previous_reference_period(ref_date, start_month=start_month)
    if depuis is not None and depuis < debut:
        debut = depuis
    try:
        lignes = (
            supabase.table("employee_schedules")
            .select("year, month, planned_calendar")
            .eq("employee_id", employee_id)
            .gte("year", debut.year)
            .lte("year", ref_date.year)
            .execute()
            .data
        ) or []
    except Exception:
        logger.warning(
            "Planning illisible pour les absences non assimilées de %s",
            employee_id,
            exc_info=True,
        )
        return frozenset()
    lignes = [
        ligne
        for ligne in lignes
        if (debut.year, debut.month)
        <= (int(ligne.get("year") or 0), int(ligne.get("month") or 0))
        <= (ref_date.year, ref_date.month)
    ]
    return frozenset(
        j for j in jours_non_assimiles_du_planning(lignes) if debut <= j <= ref_date
    )


def _contrat_du_mois(employee_id: str, year: int, month: int) -> tuple[date | None, date | None]:
    """Début du contrat qui couvre le mois, et sa fin quand c'est un contrat rangé.

    Après « Nouveau contrat », la fiche porte la date d'entrée du nouveau
    contrat. Un mois de l'ancien se calcule sur la fiche rangée avec lui
    (`contrat_du_mois.fiche_du_mois`) : ses congés s'acquièrent aussi depuis le
    début de cet ancien contrat et jusqu'à sa fin. Ils partaient de la date
    d'embauche du nouveau : 0 jour acquis, et l'indemnité de congés du bulletin
    de sortie disparaissait à la régénération (tournage H.5, 20/10/2026).
    Sans contrat rangé sur le mois, la date d'embauche de la fiche, comme avant.
    """
    hire_date = _parse_hire_date(employee_id)
    if hire_date is None or (year, month) >= (hire_date.year, hire_date.month):
        return hire_date, None
    from app.modules.employees.application.contrat_du_mois import lecteur_contrats

    periode = lecteur_contrats.contrat_passe_du_mois(employee_id, year, month)
    if not periode:
        return hire_date, None
    fiche = periode.get("fiche") if isinstance(periode.get("fiche"), dict) else {}
    debut = _jour_iso(fiche.get("hire_date") or periode.get("date_debut"))
    return (debut or hire_date), _jour_iso(periode.get("date_fin"))


def get_absence_balances_for_payslip(
    employee_id: str,
    year: int,
    month: int,
    date_fin_prises: date | None = None,
    date_de_sortie: date | None = None,
    sans_la_reprise: bool = False,
) -> dict[str, object] | None:
    """Soldes affichés sur le bulletin : acquis à la fin du mois de paie, congés
    pris jusqu'à la fin de la fenêtre des variables (`date_fin_prises`).

    `date_de_sortie` : le dernier jour d'un départ connu de l'appelant (dossier
    de départ calculé avant que la fiche ne le porte) ; à défaut, la fin du
    contrat rangé qui couvre le mois, sinon celui de la fiche.

    `sans_la_reprise` : les droits recomptés depuis l'entrée, sans le solde
    repris ni la coupure du planning à sa date — pour un départ payé par
    l'ancien logiciel, dont le solde repris est celui d'après le solde de tout
    compte (dossier de départ seulement)."""
    hire_date, fin_du_contrat_range = _contrat_du_mois(employee_id, year, month)
    if not hire_date:
        return None
    _, last_day = calendar.monthrange(year, month)
    ref_date = date(year, month, last_day)
    # Rien ne s'acquiert après la sortie : une fin de CDD au 15/09 acquérait
    # jusqu'au 30/09 (8,33 jours au lieu de ce qui est dû au 15/09), et faussait
    # l'indemnité de congés du solde de tout compte.
    if date_de_sortie is not None:
        sortie = date_de_sortie
    elif fin_du_contrat_range is not None:
        sortie = fin_du_contrat_range
    else:
        sortie = _date_de_sortie(employee_id)
    sortie_dans_le_mois: date | None = None
    if sortie is not None and sortie < ref_date:
        ref_date = sortie
        sortie_dans_le_mois = sortie
        if date_fin_prises is not None and date_fin_prises > sortie:
            date_fin_prises = sortie

    # Les compteurs partent d'un solde repris à une date donnée ; les congés
    # antérieurs y sont réputés absorbés et ne sont plus décomptés. Demander
    # les compteurs d'un mois ANTÉRIEUR à cette reprise revient à remonter le
    # temps : le calcul ajoute alors le solde de reprise à une période entière
    # d'acquisition et produit un chiffre impossible — Colorplast janvier 2026,
    # 50 jours de solde pour 25 acquis et 0 pris, sur une reprise datée du
    # 31/08/2026. On ne produit donc aucun compteur : une case vide dit la
    # vérité, un solde faux serait lu comme un droit par le salarié.
    if not sans_la_reprise and _reprise_posterieure_au_bulletin(employee_id, ref_date):
        return None

    demandes = (
        absence_repository.list_validated_for_employees([employee_id], avec_coupure_de_reprise=False)
        if sans_la_reprise
        else absence_repository.list_validated_for_employees([employee_id])
    )
    validated_list = conges_jusqu_a(demandes, date_fin_prises)
    repos_credits = get_repos_credits_by_employee_year([employee_id], ref_date.year)
    repos_acquis = repos_credits.get(employee_id, 0.0)
    policy, adjustment, rtt_base, cp_seniority = _leave_context(employee_id, ref_date.year)
    if sans_la_reprise:
        adjustment = EmployeeLeaveAdjustment.empty()
    extras = _cp_balance_extras(employee_id, ref_date, None, policy, cp_seniority)
    # Absences injustifiées et sans solde du planning : aucun congé acquis.
    absences_non_assimilees = jours_non_assimiles_au_planning(
        employee_id,
        ref_date,
        getattr(policy, "cp_reference_period_start_month", 6),
        debut_du_deroule_cp(hire_date, adjustment, policy),
    )
    cp_lines = compute_cp_balances_for_bulletin(
        hire_date,
        validated_list,
        ref_date,
        policy=policy,
        adjustment=adjustment,
        date_de_sortie=sortie_dans_le_mois,
        jours_non_assimiles=absences_non_assimilees,
        **extras,
    )
    autres = compute_absence_balances(
        hire_date,
        validated_list,
        ref_date,
        repos_acquis=repos_acquis,
        rtt_annual_base=rtt_base,
        policy=policy,
        adjustment=adjustment,
        hours_per_rest_day=_hours_per_rest_day_for_employee(employee_id),
        jours_non_assimiles=absences_non_assimilees,
        **extras,
    )
    balances: dict[str, object] = {
        "date_reference": ref_date.strftime("%d/%m/%Y"),
        "conges_payes": cp_lines["periode_courante"],
        "conges_payes_periode_precedente": cp_lines["periode_precedente"],
        "rtt": autres["rtt"],
        "jtc": autres["jtc"],
        "repos_compensateur": autres["repos_compensateur"],
        "cp_seniority_days": autres.get("cp_seniority_days", 0),
    }
    # Repos seniors : la clé n'existe que si la case de la société est
    # allumée ; éteinte, le pied de bulletin reste exactement celui d'avant.
    if getattr(policy, "repos_seniors_enabled", False):
        balances["repos_seniors"] = autres["repos_seniors"]
    company_id = _get_employee_company_id(employee_id)
    if company_id:
        from app.modules.absences.application.fractionnement_queries import (
            apply_fractionnement_to_payslip_balances,
        )
        from app.modules.absences.application.cp_seniority_queries import (
            get_forfait_annual_days_adjusted,
        )

        balances = apply_fractionnement_to_payslip_balances(
            employee_id, company_id, year, month, balances
        )
        forfait_adj = get_forfait_annual_days_adjusted(
            employee_id, company_id, ref_date.year
        )
        if forfait_adj is not None:
            balances["forfait_annual_days_adjusted"] = forfait_adj
            cp_seniority_days = float(balances.get("cp_seniority_days") or 0)
            if cp_seniority_days > 0:
                from app.modules.absences.infrastructure.cp_seniority_repository import (
                    get_cp_seniority_settings,
                )

                cp_settings = get_cp_seniority_settings(company_id)
                base = cp_settings.forfait_annual_days_default
                balances["cp_seniority_forfait_note"] = (
                    f"Forfait annuel ajusté : {forfait_adj:.0f} j "
                    f"({base:.0f} − {cp_seniority_days:.0f} CP ancienneté)"
                )
    if not sans_la_reprise:
        _poser_les_pris_de_l_ancien_logiciel(
            balances,
            employee_id,
            getattr(adjustment, "cp_opening_reference_date", None),
            ref_date,
            compteurs_jusqu_a=lambda jour: compute_cp_balances_for_bulletin(
                hire_date,
                conges_jusqu_a(validated_list, jour),
                ref_date,
                policy=policy,
                adjustment=adjustment,
                date_de_sortie=sortie_dans_le_mois,
                jours_non_assimiles=absences_non_assimilees,
                **extras,
            ),
            report_sur_n1=bool(getattr(policy, "cp_carryover_enabled", True)),
        )
    return poser_les_ajustements_des_compteurs(balances)


def _poser_les_pris_de_l_ancien_logiciel(
    balances: dict[str, object],
    employee_id: str,
    reprise: date | None,
    ref_date: date,
    *,
    compteurs_jusqu_a: Callable[[date], dict[str, dict]],
    report_sur_n1: bool = True,
) -> None:
    """`pris_repris` : ce que « Total pris » doit compter en plus des congés que
    Martine décompte (retour d'Elsa du 08/12) : les jours pris chez l'ancien
    logiciel, lus sur son dernier bulletin, et ceux qu'un recalage à la main a
    absorbés depuis. Aucun solde ne change.

    Sans bulletin repris, ou à la période de congés suivante, rien n'est posé :
    l'impression retombe sur l'ajustement.
    """
    if reprise is None or reprise > ref_date:
        return
    try:
        repris = dernier_bulletin_repris(employee_id)
        if repris is None:
            return
        fin_du_bulletin, soldes = repris
        courant = (balances.get("conges_payes") or {}).get("periode")
        if fin_du_bulletin > reprise or (soldes.get("conges_payes") or {}).get("periode") != courant:
            return
        # Congés posés dans Martine, puis absorbés par un recalage plus récent.
        absorbes = 0.0
        if fin_du_bulletin < reprise:
            absorbes = count_absence_days_taken(
                absence_repository.list_validated_for_employees([employee_id], avec_coupure_de_reprise=False),
                "conge_paye",
                reprise,
                period_start=fin_du_bulletin + timedelta(days=1),
                period_end=reprise,
            )
        avant = compteurs_jusqu_a(reprise)
    except Exception:  # un affichage : jamais de bulletin empêché
        logger.warning("Congés pris avant la reprise illisibles pour %s", employee_id, exc_info=True)
        return
    n1 = soldes.get("conges_payes_periode_precedente") or {}
    sur_n1 = min(absorbes, max(0.0, float(n1.get("solde") or 0.0))) if report_sur_n1 else 0.0
    for cle, ligne, en_plus in (
        ("conges_payes_periode_precedente", "periode_precedente", sur_n1),
        ("conges_payes", "periode_courante", absorbes - sur_n1),
    ):
        compteur, ancien = balances.get(cle), soldes.get(cle)
        if not isinstance(compteur, dict) or not isinstance(ancien, dict):
            continue
        if ancien.get("periode") != compteur.get("periode"):
            continue
        balances[cle] = {
            **compteur,
            "pris_repris": round(
                float(ancien.get("pris") or 0.0) + en_plus - float(avant[ligne].get("pris") or 0.0), 2
            ),
        }


def get_my_absence_balances(employee_id: str) -> List[dict]:
    """Soldes (CP, RTT, repos, événement familial, sans solde) pour un employé. Raises LookupError si pas de hire_date."""
    today = date.today()
    hire_date = _parse_hire_date(employee_id)
    if not hire_date:
        raise LookupError("Date d'embauche non trouvée pour l'employé.")

    validated_list = absence_repository.list_validated_for_employees([employee_id])
    policy, adjustment, rtt_base, cp_seniority = _leave_context(employee_id, today.year)
    extras = _cp_balance_extras(employee_id, today, None, policy, cp_seniority)
    soldes = compute_absence_balances(
        hire_date,
        validated_list,
        today,
        repos_acquis=get_repos_credits_by_employee_year([employee_id], today.year).get(
            employee_id, 0.0
        ),
        rtt_annual_base=rtt_base,
        policy=policy,
        adjustment=adjustment,
        hours_per_rest_day=_hours_per_rest_day_for_employee(employee_id),
        **extras,
    )
    try:
        from app.modules.cet.application.queries import (
            get_cet_cp_extra_committed_for_absences,
        )

        cet_cp = get_cet_cp_extra_committed_for_absences(employee_id, today.year)
        if cet_cp > 0 and "conges_payes" in soldes:
            cp = dict(soldes["conges_payes"])
            cp["solde"] = round(max(0.0, float(cp.get("solde") or 0) - cet_cp), 2)
            soldes = {**soldes, "conges_payes": cp}
    except Exception:
        pass
    company_id = _get_employee_company_id(employee_id)
    if company_id:
        try:
            from app.modules.modulation.application.hour_account_queries import (
                get_employee_account_balance,
            )
            from app.modules.modulation.infrastructure import (
                repository as modulation_repo,
            )

            mod_settings = modulation_repo.get_modulation_settings(company_id)
            if (
                mod_settings.hour_account_enabled
                and mod_settings.recovery_absence_enabled
            ):
                bal = get_employee_account_balance(company_id, employee_id, today.year)
                # Compteur tenu : la ligne s'affiche toujours, même à zéro, que
                # les heures sup soient payées ou non (l'interrupteur « Tenir un
                # compteur de récupération » de la carte Heures supplémentaires).
                soldes = {
                    **soldes,
                    "compte_modulation": {
                        "acquis": bal.acquired_hours,
                        "pris": bal.taken_hours,
                        "solde": bal.account_balance_hours,
                    },
                }
        except Exception:
            pass
    if company_id:
        from app.modules.absences.application.fractionnement_queries import (
            droit_de_fractionnement_effectif,
        )

        frac = droit_de_fractionnement_effectif(employee_id, today.year)
        if frac:
            soldes = {
                **soldes,
                "fractionnement_days": float(frac.get("days_granted") or 0),
            }
    # Le congé parental d'éducation (sans solde de sous-type, saisi en jours
    # calendaires) ne compte pas dans les jours de « Congé sans solde ».
    ss_pris = count_absence_days_taken(
        [r for r in validated_list if not est_conge_parental(r)], "sans_solde", today
    )
    result = balances_to_api_list(soldes, policy=policy, cp_seniority=cp_seniority)
    result.append(
        {
            "type": "Congé sans solde",
            "acquired": 0,
            "taken": ss_pris,
            "remaining": "N/A",
        }
    )
    return result


def get_cp_solde_restant(employee_id: str) -> float:
    """Solde CP restant tel qu'AFFICHÉ à la RH (report N-1, ajustements,
    ancienneté, CET compris) — source unique pour décider un « sans solde »
    à la validation. 0.0 si la fiche n'a pas de date d'embauche."""
    try:
        balances = get_my_absence_balances(employee_id)
    except LookupError:
        return 0.0
    for row in balances:
        if row.get("type") == "Congés Payés":
            try:
                return float(row.get("remaining") or 0)
            except (TypeError, ValueError):
                return 0.0
    return 0.0


def get_employee_absence_balances_for_rh(
    company_id: str, employee_id: str
) -> List[dict]:
    """Soldes pour la fiche RH d'un collaborateur."""
    from app.modules.absences.application.leave_settings_queries import (
        _ensure_employee_in_company,
    )

    _ensure_employee_in_company(employee_id, company_id)
    return get_my_absence_balances(employee_id)


def get_my_monthly_calendar(employee_id: str, year: int, month: int) -> List[dict]:
    """Calendrier planifié du mois pour un employé (liste des jours)."""
    return get_planned_calendar(employee_id, year, month)


def get_my_absences_history(employee_id: str) -> List[dict]:
    """Historique des demandes pour un employé avec URLs signées des justificatifs."""
    data = absence_repository.list_by_employee_id(employee_id)
    if not data:
        return []
    _enrich_with_signed_urls(data)
    return data


def get_my_absences_page_data(employee_id: str, year: int, month: int) -> dict:
    """Soldes + calendrier + historique pour la page absences. Keys: balances, calendar_days, history."""
    today = date.today()
    hire_date_raw = get_employee_hire_date(employee_id)
    if not hire_date_raw:
        raise LookupError("Date d'embauche non trouvée.")
    hire_date = (
        date.fromisoformat(hire_date_raw)
        if isinstance(hire_date_raw, str)
        else hire_date_raw
    )

    validated_requests = absence_repository.list_validated_for_employees([employee_id])
    repos_credits = get_repos_credits_by_employee_year([employee_id], today.year)
    policy, adjustment, rtt_base, cp_seniority = _leave_context(employee_id, today.year)
    extras = _cp_balance_extras(employee_id, today, None, policy, cp_seniority)
    soldes = compute_absence_balances(
        hire_date,
        validated_requests,
        today,
        repos_acquis=repos_credits.get(employee_id, 0.0),
        rtt_annual_base=rtt_base,
        policy=policy,
        adjustment=adjustment,
        hours_per_rest_day=_hours_per_rest_day_for_employee(employee_id),
        **extras,
    )
    # Le congé parental d'éducation (sans solde de sous-type, saisi en jours
    # calendaires) ne compte pas dans les jours de « Congé sans solde ».
    ss_pris = count_absence_days_taken(
        [r for r in validated_requests if not est_conge_parental(r)], "sans_solde", today
    )

    balances_data = balances_to_api_list(
        soldes, policy=policy, cp_seniority=cp_seniority
    )
    balances_data.append(
        {
            "type": "Congé sans solde",
            "acquired": 0,
            "taken": ss_pris,
            "remaining": "N/A",
        }
    )

    calendar_data = get_planned_calendar(employee_id, year, month)
    history_data = absence_repository.list_by_employee_id(employee_id)
    if history_data:
        _enrich_with_signed_urls(history_data)

    return {
        "balances": balances_data,
        "calendar_days": calendar_data,
        "history": history_data,
    }


def get_my_evenements_familiaux(user_id: str, company_id: str) -> List[dict]:
    """Événements familiaux disponibles pour l'utilisateur (résolution employee_id via user_id)."""
    employee_id = resolve_employee_id_for_user(user_id, company_id)
    if not employee_id:
        return []
    return evenement_familial_provider.get_events_disponibles(employee_id)


def get_evenements_familiaux_du_salarie(employee_id: str, company_id: str) -> List[dict] | None:
    """Événements familiaux d'un salarié choisi par la RH, ou None s'il n'est pas de la société.

    La fenêtre « Nouveau congé » de la RH lisait la liste du compte connecté
    (/me), vide pour une RH qui n'a pas de fiche (défaut vu le 03/11).
    """
    if get_employee_company_id(employee_id) != str(company_id):
        return None
    return evenement_familial_provider.get_events_disponibles(employee_id)


def _parse_absence_day(d: Any) -> date:
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    s = str(d)[:10]
    return date.fromisoformat(s)


def _company_payload_for_contexte(company_row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "entreprise": {
            "identification": {
                "raison_sociale": company_row.get("name")
                or company_row.get("legal_name")
                or "",
                "siret": str(company_row.get("siret") or ""),
                "adresse": company_row.get("address")
                or company_row.get("headquarters_address")
                or "",
            },
            "parametres_paie": {
                "effectif": effectif_retenu(company_row, date.today().year).valeur,
            },
        }
    }


def _employee_payload_for_contexte(emp: Dict[str, Any]) -> Dict[str, Any]:
    sdb = emp.get("salaire_de_base") or {}
    if isinstance(sdb, dict):
        salaire_base = float(sdb.get("valeur") or 0)
    else:
        salaire_base = float(emp.get("salaire_base_mensuel") or 0)
    return {
        "first_name": emp.get("first_name") or "",
        "last_name": emp.get("last_name") or "",
        "nir": emp.get("nir") or "",
        "statut": emp.get("statut") or "Non-Cadre",
        "emploi": emp.get("job_title") or "",
        "type_contrat": emp.get("contract_type") or "",
        "date_conclusion_contrat": emp.get("date_conclusion_contrat") or "",
        "date_debut_execution": emp.get("date_debut_execution") or "",
        "date_naissance": emp.get("date_naissance") or "",
        "duree_hebdomadaire": float(emp.get("duree_hebdomadaire") or 35),
        "date_entree": emp.get("hire_date") or "",
        "seniority_reference_date": resolve_seniority_reference_date(emp) or "",
        "salaire_base": salaire_base,
        "taux_prelevement_source": float(emp.get("taux_prelevement_source") or 0),
        "prevoyance": emp.get("prevoyance") or "NON",
        "is_temps_partiel": bool(emp.get("is_temps_partiel")),
        "avantages_en_nature": emp.get("avantages_en_nature") or {},
        "convention_collective": emp.get("convention_collective") or {},
        "classification_conventionnelle": emp.get("classification_conventionnelle")
        or {},
        "mutuelle": emp.get("mutuelle") or {},
        "titres_restaurant": emp.get("titres_restaurant") or {},
        "transport": emp.get("transport") or {},
        "is_alsace_moselle": bool(emp.get("is_alsace_moselle", False)),
    }


def compute_subrogation_for_absence(
    absence: Dict[str, Any],
    employee_row: Dict[str, Any],
    settings_dict: Dict[str, Any],
    override: Optional[bool] = None,
) -> bool:
    """Calcule subrogation_active à partir des règles entreprise et de l'ancienneté."""
    arret_type = str(absence.get("arret_type") or "maladie_simple").strip()
    days_raw = absence.get("selected_days") or []
    if not days_raw:
        return resolve_subrogation_active(settings_dict, arret_type, False, override)
    parsed_days = sorted(_parse_absence_day(d) for d in days_raw)
    date_debut_arret = parsed_days[0]
    qualification = _qualifier_arret(arret_type)
    # Même ancienneté que le maintien du bulletin : la plus favorable de
    # l'entrée et de la date d'ancienneté de la fiche (reprise ou DSN).
    ancres = sorted(
        str(d)[:10]
        for d in (
            employee_row.get("hire_date") or employee_row.get("date_entree"),
            resolve_seniority_reference_date(employee_row),
        )
        if d
    )
    date_entree_raw = ancres[0] if ancres else None
    if isinstance(date_entree_raw, str) and date_entree_raw.strip():
        date_entree = date.fromisoformat(date_entree_raw[:10])
    elif isinstance(date_entree_raw, date):
        date_entree = date_entree_raw
    else:
        contrat = employee_row.get("contrat") or {}
        if isinstance(contrat, dict):
            de = contrat.get("date_entree")
            date_entree = (
                date.fromisoformat(str(de)[:10])
                if de
                else date(2000, 1, 1)
            )
        else:
            date_entree = date(2000, 1, 1)
    anciennete_mois = _mois_anciennete(date_entree, date_debut_arret)
    maintien_eligible = _est_maintien_eligible_seniority(
        settings_dict, qualification, anciennete_mois
    )
    stored = absence.get("subrogation_active")
    effective_override = override if override is not None else (
        stored if isinstance(stored, bool) else None
    )
    return resolve_subrogation_active(
        settings_dict, arret_type, maintien_eligible, effective_override
    )


def _infer_subrogation_active(
    settings_dict: Dict[str, Any],
    arret_type: str,
    override: Optional[bool],
    maintien_eligible: bool = True,
) -> bool:
    """Compatibilité — préférer compute_subrogation_for_absence ou resolve_subrogation_active."""
    return resolve_subrogation_active(
        settings_dict, arret_type, maintien_eligible, override
    )


def get_absence_maintenance_preview(
    absence_id: str,
    current_user: User,
    subrogation_active: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Aperçu moteur maintien pour une absence (arrêt qualifié).
    Contrôle : entreprise active = company de l'employé ; accès RH ou titulaire de la demande.
    """
    active_cid = current_user.active_company_id
    if not active_cid:
        raise ValueError(
            "Sélectionnez une entreprise active pour afficher l'aperçu maintien."
        )

    absence = absence_repository.get_by_id(absence_id)
    if not absence:
        raise LookupError("Absence introuvable.")

    arret_type = absence.get("arret_type")
    if arret_type is None or not str(arret_type).strip():
        raise ValueError(
            "Veuillez qualifier le type d'arrêt avant de calculer le maintien"
        )
    arret_type = str(arret_type).strip()

    emp_res = (
        supabase.table("employees")
        .select("*")
        .eq("id", absence["employee_id"])
        .maybe_single()
        .execute()
    )
    employee_row = emp_res.data if emp_res else None
    if not employee_row:
        raise LookupError("Absence introuvable.")
    emp_company = str(employee_row.get("company_id") or "")
    if emp_company != str(active_cid):
        raise LookupError("Absence introuvable.")

    my_employee_id = resolve_employee_id_for_user(
        str(current_user.id), str(active_cid)
    )
    is_owner = my_employee_id == absence.get("employee_id")
    can_rh = current_user.has_rh_access_in_company(str(active_cid))
    if not (is_owner or can_rh or current_user.is_platform_admin):
        raise LookupError("Absence introuvable.")

    co_res = (
        supabase.table("companies")
        .select("*")
        .eq("id", emp_company)
        .maybe_single()
        .execute()
    )
    company_row = (co_res.data if co_res else None) or {}

    days_raw = absence.get("selected_days") or []
    if not days_raw:
        raise ValueError("Aucune date renseignée pour cette absence.")
    parsed_days = sorted(_parse_absence_day(d) for d in days_raw)
    date_debut_periode = parsed_days[0]
    date_fin_periode = parsed_days[-1]
    # Comme le bulletin (A1, 18/11) : ni maintien ni IJ subrogées après le
    # dernier jour du contrat.
    from app.modules.payroll.application.planning_apres_sortie import date_de_sortie
    from app.modules.payroll.documents.payslip_generator import resolve_date_sortie

    # La même date que le bulletin : départ en cours, départ archivé d'un CDI,
    # la plus proche d'une fin de CDD et d'un dernier jour (relecture du 18/11).
    sortie = date_de_sortie(resolve_date_sortie(employee_row))
    fin_apres_la_sortie = None
    if sortie is not None and sortie < date_fin_periode:
        if sortie < date_debut_periode:
            raise ValueError(
                "Cet arrêt commence après le dernier jour du contrat : ni maintien "
                "ni IJ subrogées sur le bulletin, la Sécurité sociale paie le salarié."
            )
        fin_apres_la_sortie, date_fin_periode = date_fin_periode, sortie

    settings_model = get_maintenance_settings(emp_company)
    settings_dict = settings_model.model_dump(mode="json")

    sub_active = compute_subrogation_for_absence(
        absence,
        employee_row,
        settings_dict,
        override=subrogation_active,
    )

    nombre_enfants = int(absence.get("nombre_enfants") or 0)
    if not nombre_enfants:
        nombre_enfants = resolve_nombre_enfants_employee(str(absence["employee_id"]))

    historique = absence.get("historique_arrets_annee")
    if not historique:
        historique = build_historique_arrets_annee(
            str(absence["employee_id"]),
            date_debut_periode.year,
            exclude_request_id=absence_id,
        )

    temps_travail_row = (
        employee_row.get("temps_travail")
        if isinstance(employee_row.get("temps_travail"), dict)
        else {}
    )
    arret_data: Dict[str, Any] = {
        "arret_type": arret_type,
        "date_debut": date_debut_periode.isoformat(),
        "date_fin": date_fin_periode.isoformat(),
        "subrogation_active": sub_active,
        "nombre_enfants": nombre_enfants,
        "is_temps_partiel": bool(
            absence.get("is_temps_partiel")
            if absence.get("is_temps_partiel") is not None
            else employee_row.get("is_temps_partiel")
            or temps_travail_row.get("is_temps_partiel")
            or False
        ),
        "quotite_temps_partiel": float(
            absence.get("quotite_temps_partiel")
            or temps_travail_row.get("quotite")
            or 1.0
        ),
        "historique_arrets_annee": historique or [],
        "date_dernier_arret": absence.get("date_dernier_arret"),
        "salaire_periode_reelle": float(absence.get("salaire_periode_reelle") or 0.0),
    }
    from app.modules.absences.domain.date_accident import date_accident_de

    accident = date_accident_de(absence) or absence.get("date_accident")
    if accident:
        arret_data["date_accident"] = str(accident)[:10]
    # Mêmes arrêts connus que le bulletin : une prolongation n'y a pas de
    # nouvelle carence, et la carence payée de l'année s'y lit aussi.
    arrets_connus = arrets_connus_du_salarie(
        str(absence["employee_id"]), date_fin_periode.year, date_fin_periode.month
    )
    arret_data["arrets_connus"] = arrets_connus
    if settings_dict.get("paid_waiting_days_per_year"):
        debut_annee = date(date_debut_periode.year, 1, 1).isoformat()
        arret_data["arrets_annee"] = [
            a for a in arrets_connus if str(a.get("fin") or "") >= debut_annee
        ]
    # Mêmes bruts de référence que le bulletin pour l'estimation des IJSS.
    poser_salaires_de_reference(arret_data, absence.get("employee_id"))

    employee_map = _employee_payload_for_contexte(employee_row)
    company_map = _company_payload_for_contexte(company_row)

    contexte = ChargerContexte(employee_map, company_map, {})
    result = calculer_maintien(
        arret_data,
        contexte,
        settings_dict,
        date_debut_periode,
        date_fin_periode,
    )

    result = dict(result)
    if fin_apres_la_sortie is not None:
        from app.modules.payroll.documents.payslip_run_heures import (
            noter_l_arret_apres_la_sortie,
        )

        noter_l_arret_apres_la_sortie(
            {"fin_apres_la_sortie": fin_apres_la_sortie.isoformat()}, result
        )
    result["subrogation_mode"] = settings_dict.get("subrogation_mode", "when_maintien")
    # Ce que la société fait des IJSS sans subrogation : le pliant le dit.
    result["deduire_ijss_sans_subrogation"] = bool(
        settings_dict.get("deduire_ijss_sans_subrogation", False)
    )
    # Le moteur éteint la subrogation quand il n'y a rien à avancer (congé
    # parental sans maintien, maintien à zéro). Le badge doit suivre le
    # bulletin, pas la demande calculée avant ce recalcul.
    result["subrogation_active"] = result.get("subrogation_active", sub_active)
    result["maintien_eligible_seniority"] = _est_maintien_eligible_seniority(
        settings_dict,
        _qualifier_arret(arret_type),
        result.get("anciennete_mois") or 0,
    )
    return result


def get_absence_regularisation_at(
    absence_id: str,
    current_user: User,
) -> Dict[str, Any]:
    """
    Delta IJSS / maintien entre calcul maladie simple et AT (même absence, dates identiques).
    Réservé aux profils RH sur l'entreprise active ; l'absence doit être qualifiée AT (post-requalification).
    """
    active_cid = current_user.active_company_id
    if not active_cid:
        raise ValueError(
            "Sélectionnez une entreprise active pour la régularisation AT."
        )
    if not current_user.is_platform_admin and not current_user.has_rh_access_in_company(
        str(active_cid)
    ):
        raise PermissionError(
            "Accès réservé aux profils RH pour la régularisation AT."
        )

    absence = absence_repository.get_by_id(absence_id)
    if not absence:
        raise LookupError("Absence introuvable.")

    arret_type = str(absence.get("arret_type") or "").strip()
    if arret_type != "accident_travail":
        raise ValueError(
            "La régularisation AT s'applique uniquement si le type d'arrêt est "
            "« accident_travail » (après requalification)."
        )

    emp_res = (
        supabase.table("employees")
        .select("*")
        .eq("id", absence["employee_id"])
        .maybe_single()
        .execute()
    )
    employee_row = emp_res.data if emp_res else None
    if not employee_row:
        raise LookupError("Absence introuvable.")
    emp_company = str(employee_row.get("company_id") or "")
    if emp_company != str(active_cid):
        raise LookupError("Absence introuvable.")

    co_res = (
        supabase.table("companies")
        .select("*")
        .eq("id", emp_company)
        .maybe_single()
        .execute()
    )
    company_row = (co_res.data if co_res else None) or {}

    days_raw = absence.get("selected_days") or []
    if not days_raw:
        raise ValueError("Aucune date renseignée pour cette absence.")
    parsed_days = sorted(_parse_absence_day(d) for d in days_raw)
    date_debut_periode = parsed_days[0]
    date_fin_periode = parsed_days[-1]

    settings_model = get_maintenance_settings(emp_company)
    settings_dict = settings_model.model_dump(mode="json")

    sub_active = compute_subrogation_for_absence(
        absence, employee_row, settings_dict, override=None
    )

    temps_travail_row = (
        employee_row.get("temps_travail")
        if isinstance(employee_row.get("temps_travail"), dict)
        else {}
    )
    arret_data: Dict[str, Any] = {
        "arret_type": arret_type,
        "date_debut": date_debut_periode.isoformat(),
        "date_fin": date_fin_periode.isoformat(),
        "subrogation_active": sub_active,
        "nombre_enfants": int(absence.get("nombre_enfants") or 0),
        "is_temps_partiel": bool(
            absence.get("is_temps_partiel")
            if absence.get("is_temps_partiel") is not None
            else employee_row.get("is_temps_partiel")
            or temps_travail_row.get("is_temps_partiel")
            or False
        ),
        "quotite_temps_partiel": float(
            absence.get("quotite_temps_partiel")
            or temps_travail_row.get("quotite")
            or 1.0
        ),
        "historique_arrets_annee": absence.get("historique_arrets_annee") or [],
        "date_dernier_arret": absence.get("date_dernier_arret"),
        "salaire_periode_reelle": float(absence.get("salaire_periode_reelle") or 0.0),
    }
    # Mêmes bruts de référence que le bulletin pour l'estimation des IJSS.
    poser_salaires_de_reference(arret_data, absence.get("employee_id"))

    employee_map = _employee_payload_for_contexte(employee_row)
    company_map = _company_payload_for_contexte(company_row)

    contexte = ChargerContexte(employee_map, company_map, {})

    return calculer_regularisation_at(arret_data, contexte, settings_dict)
