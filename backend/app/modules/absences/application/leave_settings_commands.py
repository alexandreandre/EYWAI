"""Commands — paramètres congés / RTT."""

from __future__ import annotations

import calendar
import dataclasses
from datetime import date, datetime, timezone

from app.core.database import supabase
from app.modules.absences.application.leave_settings_queries import (
    _ensure_employee_in_company,
    get_leave_settings,
)
from app.modules.absences.application.cp_seniority_queries import (
    build_employee_cp_seniority_context,
    employee_cp_seniority_select,
)
from app.modules.absences.domain.cp_seniority import EmployeeCpSeniorityContext
from app.modules.absences.application.queries import _resolve_employee_rtt_base
from app.modules.absences.domain.rules import (
    _rtt_eligible_for_employee,
    compute_rtt_balance,
    get_rtt_year_end_status,
)
from app.modules.absences.domain.jtc import calculate_acquired_jtc
from app.modules.absences.domain.report_rtt import (
    ReportRtt,
    a_cloturer,
    note_avec_report,
    report_ecrit,
)
from app.modules.absences.domain.leave_policy import (
    CP_ACQUISITION_DAYS_PER_MONTH_DEFAULT,
    CP_ACQUISITION_DAYS_PER_MONTH_OUVRE,
    EmployeeLeaveAdjustment,
    LeavePolicySettings,
)
from app.modules.absences.infrastructure.leave_settings_repository import (
    get_adjustments_by_employees_year,
    get_employee_adjustment,
    get_leave_policy,
    list_company_adjustments_avec_reference,
    upsert_employee_adjustment,
    upsert_leave_policy,
)
from app.modules.absences.infrastructure.planning_cp_repository import (
    get_cp_opening_reference_dates,
)
from app.modules.absences.infrastructure.queries import get_employee_hire_date
from app.modules.absences.infrastructure.repository import absence_repository
from app.modules.absences.schemas.leave_settings import (
    EmployeeCpRecalage,
    EmployeeLeaveAdjustmentUpdate,
    LeaveAdjustmentImportRequest,
    LeaveSettingsUpdate,
    RttYearEndCloseRequest,
)
from app.modules.absences.schemas.leave_settings_responses import (
    CpRecalageResponse,
    EmployeeLeaveAdjustmentResponse,
    JtcAnnualRunRow,
    LeaveAdjustmentImportResult,
    LeaveSettingsResponse,
    RttYearEndCloseResult,
)
from app.modules.repos_compensateur.domain.entities import ReposCredit
from app.modules.repos_compensateur.infrastructure.repository import upsert_credit
from app.shared.domain.temps_local import aujourd_hui_local
from app.shared.reprise_paie import lire_bascule, rang_du_mois


def bulletin_reference_date(year: int, month: int | None = None) -> date:
    """Date de référence pour un solde CP issu d'un bulletin (fin de période paie)."""
    today = date.today()
    if month is not None and 1 <= month <= 12:
        _, last_day = calendar.monthrange(year, month)
        return min(date(year, month, last_day), today)
    if year < today.year:
        return date(year, 12, 31)
    return today


_WRITABLE_POLICY_KEYS = frozenset(
    {
        "cp_acquisition_days_per_month",
        "cp_counting_unit",
        "cp_reference_period_start_month",
        "cp_carryover_enabled",
        "cp_carryover_max_days",
        "rtt_annual_days",
        "rtt_use_calendar_formula",
        "rtt_use_forfait_jours_formula",
        "rtt_forfait_annual_days",
        "rtt_forfait_cp_ouvres_deduction",
        "rtt_forfait_cadres_only",
        "rtt_period_start_month",
        "rtt_period_end_month",
        "rtt_carryover_enabled",
        "rtt_year_end_reminder_enabled",
        "rtt_year_end_reminder_days_before",
        "repos_seniors_enabled",
        # La case « Compteur JTC » de l'écran ne s'enregistrait pas : ces clés
        # manquaient et le serveur les ignorait sans rien dire (vu le 23/11).
        "jtc_enabled",
        "jtc_annual_days",
        "jtc_absence_threshold_days",
    }
)


def _taux_legal(unite: str) -> float:
    return (
        CP_ACQUISITION_DAYS_PER_MONTH_OUVRE
        if unite == "ouvre"
        else CP_ACQUISITION_DAYS_PER_MONTH_DEFAULT
    )


def _acquisition_cp_changee(
    avant: LeavePolicySettings, apres: LeavePolicySettings
) -> bool:
    """Le réglage change-t-il le solde calculé à une date de reprise ?

    L'unité et le taux déplacent l'acquis ; le report déplace l'imputation des
    congés pris (N-1 d'abord au lieu de N)."""
    return (
        avant.cp_counting_unit,
        avant.cp_acquisition_days_per_month,
        avant.cp_carryover_enabled,
    ) != (
        apres.cp_counting_unit,
        apres.cp_acquisition_days_per_month,
        apres.cp_carryover_enabled,
    )


# Ouverture N-1 de sonde : assez grande pour que ni le plancher à zéro ni
# l'imputation des congés sur le N-1 (report) ne la tronquent.
_OUVERTURE_SONDE = 10_000.0


def _soldes_a_la_reprise(
    hire_date: date,
    validated: list[dict],
    ref: date,
    policy: LeavePolicySettings,
    n1: float,
    n: float,
) -> tuple[float, float]:
    """N-1 et N (sans plancher) à la date de reprise, pour des écarts donnés."""
    from app.modules.absences.domain.rules import compute_cp_period_balances

    calcul = compute_cp_period_balances(
        hire_date, validated, ref, policy=policy,
        adjustment=EmployeeLeaveAdjustment(cp_n1_opening_balance=n1, cp_n_opening_balance=n),
        _skip_adjustment_roll=True,
        reprise_au=ref,
    )
    return float(calcul["n1_remaining"]), float(calcul["n_remaining_brut"])


def _ecarts_qui_gardent_le_solde(
    hire_date: date,
    validated: list[dict],
    ref: date,
    ancienne: LeavePolicySettings,
    nouvelle: LeavePolicySettings,
    ancien_n1: float,
    ancien_n: float,
) -> tuple[float, float] | None:
    """Écarts N-1/N qui redonnent sous `nouvelle` le solde repris sous
    `ancienne` ; None si les écarts en place le redonnent déjà."""
    cible = _soldes_a_la_reprise(hire_date, validated, ref, ancienne, ancien_n1, ancien_n)
    if _soldes_a_la_reprise(hire_date, validated, ref, nouvelle, ancien_n1, ancien_n) == cible:
        return None
    sonde_n1, _ = _soldes_a_la_reprise(
        hire_date, validated, ref,
        dataclasses.replace(nouvelle, cp_carryover_max_days=None),
        _OUVERTURE_SONDE, 0.0,
    )
    nouveau_n1 = round(_OUVERTURE_SONDE + cible[0] - sonde_n1, 2)
    _, sonde_n = _soldes_a_la_reprise(hire_date, validated, ref, nouvelle, nouveau_n1, 0.0)
    return nouveau_n1, round(cible[1] - sonde_n, 2)


def rebaser_reprises_cp(
    company_id: str, ancienne: LeavePolicySettings, nouvelle: LeavePolicySettings
) -> int:
    """Réexprime les écarts des compteurs repris après un changement de calcul.

    Un compteur repris d'un bulletin (« Import CP bulletin », recalage) est
    stocké en ÉCART par rapport au calcul théorique à sa date de référence
    (cf. `apply_cp_solde_import`). Changer l'unité de décompte, le taux
    mensuel ou le report déplace ce théorique, donc le solde affiché — alors
    que le solde repris, lui, vient du cabinet et ne doit pas bouger.

    On prend le solde repris tel que l'ancien réglage le calcule, puis on
    cherche les écarts qui le redonnent sous le nouveau. Une simple
    différence de théoriques ne suffit pas : le plancher à zéro et, avec le
    report, l'imputation des congés pris sur le N-1 ne sont pas linéaires
    (10 jours d'août pour 6,24 acquis : N gonflé de 3,76). Au-delà de ces
    seuils, chaque solde suit son écart jour pour jour : une sonde suffit.
    Rend le nombre de lignes réécrites.
    """
    from app.modules.absences.infrastructure.queries import get_employee_hire_date

    reecrites = 0
    for row in list_company_adjustments_avec_reference(company_id):
        employee_id = str(row.get("employee_id") or "")
        ref_raw = row.get("cp_opening_reference_date")
        hire_raw = get_employee_hire_date(employee_id) if employee_id else None
        if not ref_raw or not hire_raw:
            continue
        hire_date = (
            date.fromisoformat(str(hire_raw)[:10]) if isinstance(hire_raw, str) else hire_raw
        )
        ref = date.fromisoformat(str(ref_raw)[:10])
        validated = absence_repository.list_validated_for_employees([employee_id])

        ancien_n1 = round(float(row.get("cp_n1_opening_balance") or 0), 2)
        ancien_n = round(float(row.get("cp_n_opening_balance") or 0), 2)
        nouveaux = _ecarts_qui_gardent_le_solde(
            hire_date, validated, ref, ancienne, nouvelle, ancien_n1, ancien_n
        )
        if nouveaux is None:
            continue
        nouveau_n1, nouveau_n = nouveaux
        upsert_employee_adjustment(
            company_id,
            employee_id,
            int(row.get("year") or ref.year),
            {
                "cp_n1_opening_balance": nouveau_n1,
                "cp_n_opening_balance": nouveau_n,
            },
        )
        reecrites += 1
    return reecrites


def update_leave_settings(
    company_id: str, body: LeaveSettingsUpdate
) -> LeaveSettingsResponse:
    current = get_leave_settings(company_id)
    ancienne = get_leave_policy(company_id)
    merged = current.model_dump()
    patch = body.model_dump(exclude_unset=True)
    merged.update(patch)

    # Changer d'unité : le taux suit l'unité. Sans taux fourni, ou avec le
    # taux légal de l'ANCIENNE unité (l'écran renvoie toujours le taux
    # affiché), on prend le taux légal de la nouvelle — 2,5 ouvrables ou
    # 2,083 ouvrés. Garder 2,5 dans la nouvelle unité ferait 30 jours par an.
    unite_demandee = patch.get("cp_counting_unit")
    if unite_demandee and unite_demandee != ancienne.cp_counting_unit:
        taux_fourni = patch.get("cp_acquisition_days_per_month")
        taux_legal_ancien = _taux_legal(ancienne.cp_counting_unit)
        if taux_fourni is None or round(float(taux_fourni), 3) == taux_legal_ancien:
            merged["cp_acquisition_days_per_month"] = _taux_legal(unite_demandee)

    if merged.get("rtt_use_forfait_jours_formula"):
        merged["rtt_use_calendar_formula"] = False
        merged["rtt_annual_days"] = None
    elif merged.get("rtt_use_calendar_formula"):
        merged["rtt_use_forfait_jours_formula"] = False
        merged["rtt_annual_days"] = None
    elif merged.get("rtt_annual_days") is not None:
        merged["rtt_use_calendar_formula"] = False
        merged["rtt_use_forfait_jours_formula"] = False

    payload = {k: merged[k] for k in _WRITABLE_POLICY_KEYS if k in merged}
    upsert_leave_policy(company_id, payload)
    nouvelle = get_leave_policy(company_id)
    if _acquisition_cp_changee(ancienne, nouvelle):
        rebaser_reprises_cp(company_id, ancienne, nouvelle)
    return get_leave_settings(company_id)


def update_employee_leave_adjustment(
    company_id: str,
    employee_id: str,
    year: int,
    body: EmployeeLeaveAdjustmentUpdate,
) -> EmployeeLeaveAdjustmentResponse:
    _ensure_employee_in_company(employee_id, company_id)
    patch = body.model_dump(exclude_unset=True)
    row = upsert_employee_adjustment(company_id, employee_id, year, patch)
    return EmployeeLeaveAdjustmentResponse(
        employee_id=employee_id,
        year=year,
        cp_n1_opening_balance=float(row.get("cp_n1_opening_balance") or 0),
        cp_n_opening_balance=float(row.get("cp_n_opening_balance") or 0),
        rtt_opening_balance=float(row.get("rtt_opening_balance") or 0),
        rtt_forfeited_at=row.get("rtt_forfeited_at"),
        rtt_forfeited_days=float(row.get("rtt_forfeited_days") or 0),
        note=row.get("note"),
    )


def _contexte_du_salarie(employee_id: str, company_id: str) -> EmployeeCpSeniorityContext | None:
    lignes = (
        supabase.table("employees")
        .select(employee_cp_seniority_select(include_id=True, include_status=True))
        .eq("id", employee_id)
        .eq("company_id", company_id)
        .limit(1)
        .execute()
    ).data or []
    return build_employee_cp_seniority_context(lignes[0]) if lignes else None


def _rtt_sans_ouverture(
    company_id: str,
    employee_id: str,
    hire_date: date,
    validated: list[dict],
    ref: date,
    policy: LeavePolicySettings,
    *,
    perdus: float,
    employee_ctx: EmployeeCpSeniorityContext | None = None,
) -> float:
    """Le solde RTT que donnerait le calcul seul, avec le forfait de la fiche.

    Le même droit que l'affichage : avec celui de la société, un forfait réduit
    (43 jours) se relisait à 5,87 jours du solde tapé. Non plafonné à zéro : des
    RTT pris au-delà du droit compteraient deux fois. `perdus` : les jours dont
    la perte a été validée pour l'année, que l'affichage retire aussi."""
    rtt = compute_rtt_balance(
        hire_date,
        validated,
        ref,
        policy=policy,
        adjustment=dataclasses.replace(
            EmployeeLeaveAdjustment.empty(), rtt_forfeited_days=perdus
        ),
        employee_ctx=employee_ctx or _contexte_du_salarie(employee_id, company_id),
        rtt_annual_base=_resolve_employee_rtt_base(employee_id, company_id, ref.year, policy),
    )
    return float(rtt["solde"]) - float(rtt.get("depassement") or 0.0)


def apply_rtt_solde_manual(
    company_id: str,
    employee_id: str,
    year: int,
    *,
    rtt_solde: float,
    note: str | None = None,
) -> EmployeeLeaveAdjustmentResponse:
    """Convertit un solde RTT absolu en ajustement d'ouverture (CP inchangés)."""
    from datetime import date

    _ensure_employee_in_company(employee_id, company_id)
    hire_raw = get_employee_hire_date(employee_id)
    if not hire_raw:
        raise ValueError("Date d'embauche manquante.")
    hire_date = date.fromisoformat(hire_raw) if isinstance(hire_raw, str) else hire_raw

    employee_ctx = _contexte_du_salarie(employee_id, company_id)
    if employee_ctx is None:
        raise LookupError("Employé introuvable dans cette entreprise.")

    policy = get_leave_policy(company_id)
    if not _rtt_eligible_for_employee(policy, employee_ctx):
        raise ValueError("Salarié non éligible aux RTT.")

    validated = absence_repository.list_validated_for_employees([employee_id])
    ref = date(year, 12, 31) if year != date.today().year else date.today()
    actuel = get_employee_adjustment(employee_id, year)
    rtt_opening = rtt_solde - _rtt_sans_ouverture(
        company_id,
        employee_id,
        hire_date,
        validated,
        ref,
        policy,
        perdus=actuel.rtt_forfeited_days,
        employee_ctx=employee_ctx,
    )

    payload: dict = {"rtt_opening_balance": round(rtt_opening, 2)}
    # Le solde tapé remplace aussi le report de l'année d'avant : sa trace
    # partie, rien ne viendra plus le corriger par-dessus.
    ancienne_note = note_avec_report(actuel.note, year - 1, None)
    if note:
        # Conserve l'éventuel marqueur « Import CP bulletin » en tête (il
        # pilote le mode de calcul CP/RTT du salarié).
        payload["note"] = _note_conservant_marqueur("rtt", rtt_solde, note, ancienne_note)
    elif report_ecrit(actuel.note, year - 1):
        payload["note"] = ancienne_note
    row = upsert_employee_adjustment(company_id, employee_id, year, payload)
    return EmployeeLeaveAdjustmentResponse(
        employee_id=employee_id,
        year=year,
        cp_n1_opening_balance=float(row.get("cp_n1_opening_balance") or 0),
        cp_n_opening_balance=float(row.get("cp_n_opening_balance") or 0),
        rtt_opening_balance=float(row.get("rtt_opening_balance") or 0),
        rtt_forfeited_at=row.get("rtt_forfeited_at"),
        rtt_forfeited_days=float(row.get("rtt_forfeited_days") or 0),
        note=row.get("note"),
    )


def _note_conservant_marqueur(
    compteur: str,
    solde_cible: float,
    note_utilisateur: str | None,
    ancienne_note: str | None,
    unite: str = "j",
) -> str:
    """Note d'audit APPOSÉE APRÈS l'ancienne : « Import CP bulletin » est du
    code (il ancre le calcul « fidèle au bulletin » sur le mois cité, cf.
    rules._bulletin_import_reference_date) — l'ancienne note reste donc en
    tête, intacte, pour ne pas changer le mode de calcul CP/RTT du salarié."""
    aujourd_hui = date.today().strftime("%d/%m/%Y")
    cible = f"{float(solde_cible):g}".replace(".", ",")
    partie = f"Ajustement manuel RH du {aujourd_hui} ({compteur} → {cible} {unite})"
    if note_utilisateur:
        partie += f" : {note_utilisateur}"
    ancienne = (ancienne_note or "").strip()
    if ancienne:
        return f"{ancienne} | {partie}"[:2000]
    return partie[:2000]


def apply_leave_solde_manual(
    company_id: str,
    employee_id: str,
    year: int,
    *,
    compteur: str,
    solde_cible: float,
    note: str | None = None,
) -> EmployeeLeaveAdjustmentResponse:
    """Convertit un solde AFFICHÉ cible en ajustement d'ouverture (RTT / JTC).

    Même recette que la reprise et le solde RTT manuel : théorique recalculé
    neutre, écart en écriture ABSOLUE. `jtc_opening_balance` est un DROIT
    absolu : droit = cible + pris. Les CP sont volontairement exclus (cf.
    EmployeeLeaveSoldeUpdate) : leur recalage passe par la reprise d'un
    bulletin (apply_cp_solde_import).
    """
    from app.modules.absences.domain.rules import compute_jtc_balance

    if compteur == "rtt":
        return apply_rtt_solde_manual(
            company_id, employee_id, year, rtt_solde=solde_cible, note=note
        )
    if compteur == "repos_compensateur":
        return apply_repos_solde_manual(
            company_id, employee_id, year, solde_cible=solde_cible, note=note
        )
    if compteur != "jtc":
        raise ValueError(
            "Seuls les compteurs RTT, JTC et repos compensateur sont ajustables "
            "ici ; le recalage des CP passe par la reprise d'un bulletin "
            "(compteurs importés)."
        )

    _ensure_employee_in_company(employee_id, company_id)
    policy = get_leave_policy(company_id)
    if not policy.jtc_enabled:
        raise ValueError("Les JTC ne sont pas activés pour cette société.")
    validated = absence_repository.list_validated_for_employees([employee_id])
    ajustement_actuel = get_employee_adjustment(employee_id, year)
    jtc = compute_jtc_balance(
        validated, date.today(), policy=policy, adjustment=ajustement_actuel
    )
    droit = round(float(solde_cible) + float(jtc["pris"]), 2)
    payload: dict = {"jtc_opening_balance": droit}
    if note:
        payload["note"] = _note_conservant_marqueur(
            compteur, solde_cible, note, ajustement_actuel.note
        )
    row = upsert_employee_adjustment(company_id, employee_id, year, payload)
    return _adjustment_response_from_row(employee_id, year, row)


def _solde_repos_affiche(employee_id: str) -> float:
    """Le solde de repos compensateur (heures) tel que la fiche l'affiche."""
    from app.modules.absences.application.queries import get_my_absence_balances

    for ligne in get_my_absence_balances(employee_id):
        if ligne.get("type") == "Repos compensateur":
            try:
                return float(ligne.get("remaining") or 0.0)
            except (TypeError, ValueError):
                return 0.0
    return 0.0


def _correction_repos_du_mois(employee_id: str, year: int, month: int) -> float:
    """Les heures d'une correction manuelle déjà posée ce mois-ci."""
    r = (
        supabase.table("repos_compensateur_credits")
        .select("heures")
        .match({"employee_id": employee_id, "year": year, "month": month, "source": "manual"})
        .execute()
    )
    return round(sum(float(x.get("heures") or 0.0) for x in (r.data or [])), 2)


def _heures_par_jour_de_repos(employee_id: str) -> float:
    from app.modules.absences.application.queries import _hours_per_rest_day_for_employee

    return float(_hours_per_rest_day_for_employee(employee_id) or 0.0)


def apply_repos_solde_manual(
    company_id: str,
    employee_id: str,
    year: int,
    *,
    solde_cible: float,
    note: str | None = None,
) -> EmployeeLeaveAdjustmentResponse:
    """Corrige le compteur de repos compensateur (heures) au solde voulu.

    Comme pour les RTT et les JTC (décision du 12/10/2026) : l'écart avec le
    solde affiché devient un crédit « manual » du mois en cours, que le bulletin
    lit avec les autres crédits de l'année ; une seconde correction du même mois
    remplace la première. Le motif reste dans la note du salarié, toujours.
    """
    _ensure_employee_in_company(employee_id, company_id)
    aujourd_hui = date.today()
    mois = aujourd_hui.month if year == aujourd_hui.year else 12
    deja = _correction_repos_du_mois(employee_id, year, mois)
    heures = round(float(solde_cible) - (_solde_repos_affiche(employee_id) - deja), 2)
    par_jour = _heures_par_jour_de_repos(employee_id)
    credit = ReposCredit(
        employee_id=employee_id,
        company_id=company_id,
        year=year,
        month=mois,
        source="manual",
        heures=heures,
        jours=round(heures / par_jour, 2) if par_jour else 0.0,
    )
    if not upsert_credit(credit):
        raise ValueError(
            "La correction du repos compensateur n'a pas été enregistrée : réessayez."
        )
    payload = {
        "note": _note_conservant_marqueur(
            "repos compensateur",
            solde_cible,
            note,
            get_employee_adjustment(employee_id, year).note,
            unite="h",
        )
    }
    row = upsert_employee_adjustment(company_id, employee_id, year, payload)
    return _adjustment_response_from_row(employee_id, year, row)


def _adjustment_response_from_row(
    employee_id: str, year: int, row: dict
) -> EmployeeLeaveAdjustmentResponse:
    return EmployeeLeaveAdjustmentResponse(
        employee_id=employee_id,
        year=year,
        cp_n1_opening_balance=float(row.get("cp_n1_opening_balance") or 0),
        cp_n_opening_balance=float(row.get("cp_n_opening_balance") or 0),
        rtt_opening_balance=float(row.get("rtt_opening_balance") or 0),
        rtt_forfeited_at=row.get("rtt_forfeited_at"),
        rtt_forfeited_days=float(row.get("rtt_forfeited_days") or 0),
        note=row.get("note"),
    )


def apply_cp_solde_import(
    company_id: str,
    employee_id: str,
    year: int,
    *,
    cp_n1_solde: float,
    cp_n_solde: float,
    rtt_solde: float | None = None,
    month: int | None = None,
    note: str | None = None,
) -> None:
    """Convertit des soldes CP/RTT affichés en soldes d'ouverture et upsert.

    `rtt_solde=None` : le compteur RTT n'est pas touché. C'est le cas de l'import
    d'un bulletin, qui n'apporte que les congés : un zéro d'office y effacerait
    les RTT des forfaits jours.
    """
    from app.modules.absences.domain.rules import compute_cp_period_balances
    from app.modules.absences.infrastructure.queries import get_employee_hire_date
    from app.modules.absences.infrastructure.repository import oublier_dates_de_reprise

    hire_raw = get_employee_hire_date(employee_id)
    if not hire_raw:
        raise ValueError("Date d'embauche manquante.")
    hire_date = date.fromisoformat(hire_raw) if isinstance(hire_raw, str) else hire_raw
    policy = get_leave_policy(company_id)
    validated = absence_repository.list_validated_for_employees([employee_id])
    ref = bulletin_reference_date(year, month)
    # L'acquis théorique se calcule avec la règle qui relira l'ouverture : une
    # reprise datée (mois d'entrée entier derrière une reprise datée après
    # l'entrée, rules._prorata_du_mois_d_entree). Avec un ajustement vide, le
    # mois d'entrée se comptait au prorata puis se relisait entier.
    periods = compute_cp_period_balances(
        hire_date,
        validated,
        ref,
        policy=policy,
        adjustment=dataclasses.replace(
            EmployeeLeaveAdjustment.empty(), cp_opening_reference_date=ref
        ),
        # Les arrêts maladie jusqu'à la reprise sont dans le solde importé.
        reprise_au=ref,
    )
    cp_n1_opening = cp_n1_solde - max(0.0, float(periods["n1_remaining"]))
    # Sans plancher : pour un solde repris de −0,43 j face à un décompte théorique
    # de −0,76 j, l'ouverture vaut +0,33 (et non −0,43 en partant de zéro).
    cp_n_opening = cp_n_solde - float(periods.get("n_remaining_brut", periods["n_remaining"]))

    payload: dict = {
        "cp_n1_opening_balance": round(cp_n1_opening, 2),
        "cp_n_opening_balance": round(cp_n_opening, 2),
        # Les congés pris jusqu'à cette date sont déjà dans le solde repris :
        # le moteur s'en sert pour ne pas les redéduire depuis le planning.
        "cp_opening_reference_date": ref.isoformat(),
    }
    if rtt_solde is not None:
        calcule = _rtt_sans_ouverture(
            company_id,
            employee_id,
            hire_date,
            validated,
            ref,
            policy,
            perdus=get_employee_adjustment(employee_id, year).rtt_forfeited_days,
        )
        payload["rtt_opening_balance"] = round(rtt_solde - calcule, 2)
    if note:
        # La note importée remplace l'ancienne, sauf la trace d'un report de RTT.
        report = report_ecrit(get_employee_adjustment(employee_id, year).note, year - 1)
        payload["note"] = note_avec_report(note, year - 1, report) if report else note
    upsert_employee_adjustment(company_id, employee_id, year, payload)
    # La date de reprise vient de changer : les congés du planning qu'elle
    # absorbe ne doivent plus compter dans le solde affiché relu ci-dessous.
    oublier_dates_de_reprise()
    _recaler_sur_le_solde_affiche(
        company_id, employee_id, year, month, payload, cp_n1_solde, cp_n_solde
    )


def _recaler_sur_le_solde_affiche(
    company_id: str,
    employee_id: str,
    year: int,
    month: int | None,
    payload: dict,
    cp_n1_solde: float,
    cp_n_solde: float,
) -> None:
    """Le solde affiché doit égaler le solde importé, au centième.

    Le calcul ci-dessus ignore ce que l'affichage ajoute ensuite : congés
    d'ancienneté de la convention, jours de fractionnement. Le solde repris de
    l'ancien logiciel les comprend déjà ; sans ce recalage ils comptaient deux
    fois (reprise Comitech, 28/09/2026 : +1 à +3 jours sur 10 salariés sur 17).
    L'ouverture est donc corrigée de l'écart entre l'affiché et l'importé.
    """
    from app.modules.absences.application.queries import get_absence_balances_for_payslip

    affiche = get_absence_balances_for_payslip(employee_id, year, month or 12)
    # Pas de compteur à cette date (fiche sortie avant la reprise, par exemple) :
    # rien à comparer, l'ouverture calculée plus haut reste.
    if not affiche:
        return
    ecart_n1 = cp_n1_solde - float(
        (affiche.get("conges_payes_periode_precedente") or {}).get("solde") or 0.0
    )
    ecart_n = cp_n_solde - float((affiche.get("conges_payes") or {}).get("solde") or 0.0)
    # L'affichage met un plancher à zéro : face à un solde repris négatif, un 0
    # affiché ne dit rien du solde réel (l'ouverture calculée plus haut fait foi) ;
    # un affiché positif, lui, se lit et se corrige (un jour d'ancienneté ajouté
    # à l'affichage : −0,76 attendu, 0,24 affiché).
    solde_n1_affiche = float((affiche.get("conges_payes_periode_precedente") or {}).get("solde") or 0.0)
    solde_n_affiche = float((affiche.get("conges_payes") or {}).get("solde") or 0.0)
    if cp_n1_solde < 0 and solde_n1_affiche <= 0:
        ecart_n1 = 0.0
    if cp_n_solde < 0 and solde_n_affiche <= 0:
        ecart_n = 0.0
    if abs(ecart_n1) < 0.005 and abs(ecart_n) < 0.005:
        return
    recale = dict(payload)
    recale["cp_n1_opening_balance"] = round(payload["cp_n1_opening_balance"] + ecart_n1, 2)
    recale["cp_n_opening_balance"] = round(payload["cp_n_opening_balance"] + ecart_n, 2)
    upsert_employee_adjustment(company_id, employee_id, year, recale)


_MOIS = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)

#: Le marqueur du mode « fidèle au bulletin » (rules._is_bulletin_cp_import).
_MARQUEUR_FIDELE = "Import CP bulletin"


def _fin_du_mois(annee: int, mois: int) -> date:
    return date(annee, mois, calendar.monthrange(annee, mois)[1])


def _jours(valeur: float) -> str:
    return f"{valeur:.2f}".replace(".", ",")


def marquer_cp_suivant_le_bulletin(employee_id: str, balances: list[dict]) -> list[dict]:
    """Signale les lignes de congés payés d'un salarié « fidèle au bulletin ».

    Même lecture que le moteur : l'ajustement applicable à l'année en cours porte
    le marqueur de l'import d'un bulletin.
    """
    ajustement = get_adjustments_by_employees_year([employee_id], date.today().year).get(
        employee_id
    )
    fidele = bool(ajustement and _MARQUEUR_FIDELE in (ajustement.note or ""))
    return [
        {**ligne, "suit_bulletin": fidele and str(ligne.get("type", "")).startswith("Congés Payés")}
        for ligne in balances
    ]


def _refus_de_recalage(
    company_id: str, employee_id: str, body: EmployeeCpRecalage, fin: date
) -> str | None:
    """Pourquoi ce recalage ne doit pas s'écrire, dit pour la RH ; None sinon."""
    mois = f"{_MOIS[body.month - 1]} {body.year}"
    if fin > date.today():
        return (
            f"Le mois de {mois} n'est pas terminé : recalez les congés sur la fin "
            "d'un mois écoulé, celui du dernier bulletin."
        )
    bascule = lire_bascule(company_id)
    if bascule is not None and rang_du_mois(body.year, body.month) < bascule.rang:
        logiciel = f" ({bascule.logiciel_precedent})" if bascule.logiciel_precedent else ""
        return (
            f"Jusqu'au {_fin_du_mois(bascule.annee, bascule.mois):%d/%m/%Y}, les soldes "
            f"viennent de la reprise{logiciel} : choisissez "
            f"{_MOIS[bascule.mois - 1]} {bascule.annee} ou un mois après."
        )
    dernier = get_cp_opening_reference_dates([employee_id]).get(employee_id)
    if dernier is not None and fin < dernier:
        return (
            f"Les congés de ce salarié sont déjà recalés au {dernier:%d/%m/%Y} : "
            f"choisissez {_MOIS[dernier.month - 1]} {dernier.year} ou un mois après."
        )
    if _MARQUEUR_FIDELE in (get_employee_adjustment(employee_id, body.year).note or ""):
        return (
            "Les congés de ce salarié suivent l'import de ses bulletins (« fidèle au "
            "bulletin ») : un recalage à la main changerait ce mode de calcul. "
            "Demandez à l'administrateur de réimporter le bulletin."
        )
    return None


def recaler_cp_rh(
    company_id: str, employee_id: str, body: EmployeeCpRecalage
) -> CpRecalageResponse:
    """Recalage RH des CP N-1 et N à la fin d'un mois écoulé.

    Une reprise datée, comme l'import d'un bulletin (`apply_cp_solde_import`) :
    le pied de bulletin et l'indemnité de départ la relisent, elle roule au
    1er juin comme une reprise, et l'empreinte des ajustements passe « À
    recalculer » les bulletins calculés de l'année. Les RTT ne bougent pas.
    Refusé avant la bascule de la société ou avant un recalage plus récent :
    la reprise la plus récente fait foi, on ne revient pas en arrière.
    """
    from app.modules.absences.application.queries import get_absence_balances_for_payslip

    _ensure_employee_in_company(employee_id, company_id)
    fin = _fin_du_mois(body.year, body.month)
    refus = _refus_de_recalage(company_id, employee_id, body, fin)
    if refus:
        raise ValueError(refus)

    precedente = (get_employee_adjustment(employee_id, body.year).note or "").strip()
    note = (
        f"Recalage RH du {date.today():%d/%m/%Y} au {fin:%d/%m/%Y} : "
        f"CP N-1 {_jours(body.cp_n1_solde)} j, CP N {_jours(body.cp_n_solde)} j — "
        # Le marqueur est du code : tapé dans un commentaire, il ferait passer
        # le salarié en mode « fidèle au bulletin ».
        + body.note.replace(_MARQUEUR_FIDELE, "Import CP du bulletin")
    )
    if precedente:
        note = f"{note} | Précédent : {precedente}"
    apply_cp_solde_import(
        company_id,
        employee_id,
        body.year,
        cp_n1_solde=body.cp_n1_solde,
        cp_n_solde=body.cp_n_solde,
        rtt_solde=None,
        month=body.month,
        note=note[:2000],
    )

    relu = get_absence_balances_for_payslip(employee_id, body.year, body.month) or {}
    n1 = (relu.get("conges_payes_periode_precedente") or {}).get("solde")
    n = (relu.get("conges_payes") or {}).get("solde")
    return CpRecalageResponse(
        employee_id=employee_id,
        date_reference=fin,
        cp_n1_solde=None if n1 is None else float(n1),
        cp_n_solde=None if n is None else float(n),
    )


def import_leave_adjustments(
    company_id: str, body: LeaveAdjustmentImportRequest
) -> LeaveAdjustmentImportResult:
    from app.modules.absences.infrastructure.queries import get_employee_hire_date

    errors: list[str] = []
    imported = 0
    employees = _employees_index(company_id)

    for idx, row in enumerate(body.rows, start=1):
        emp = _match_employee(employees, row)
        if not emp:
            label = row.email or row.matricule or f"{row.first_name} {row.last_name}"
            errors.append(f"Ligne {idx} : employé non trouvé ({label})")
            continue
        eid = str(emp["id"])
        hire_raw = get_employee_hire_date(eid)
        if not hire_raw:
            errors.append(f"Ligne {idx} : date d'embauche manquante")
            continue
        try:
            apply_cp_solde_import(
                company_id,
                eid,
                row.year,
                cp_n1_solde=row.cp_n1_solde,
                cp_n_solde=row.cp_n_solde,
                rtt_solde=row.rtt_solde,
            )
        except ValueError as exc:
            errors.append(f"Ligne {idx} : {exc}")
            continue
        imported += 1

    return LeaveAdjustmentImportResult(imported=imported, errors=errors)


def close_rtt_year_end(
    company_id: str,
    body: RttYearEndCloseRequest,
    user_id: str,
) -> RttYearEndCloseResult:
    """Solde les RTT restants d'une année : perdus, ou reportés sur la suivante.

    Le choix vient de l'accord de la société, la RH le fait à l'écran. Un report
    n'attend pas de réglage : il s'ajoute à l'ouverture de l'année suivante, où
    il reste corrigeable à la main, et ne change pas le bulletin de décembre.

    Après un RTT de décembre saisi ou annulé, le report se refait : le nouveau
    remplace l'ancien, sans s'y ajouter."""
    if body.reporter and aujourd_hui_local() <= date(body.year, 12, 31):
        raise ValueError(
            f"Le report se fait une fois l'année finie : au 1er janvier {body.year + 1}."
        )
    policy = get_leave_policy(company_id)
    closed = 0
    total = 0.0
    now = datetime.now(timezone.utc).isoformat()

    for employee_id in body.employee_ids:
        _ensure_employee_in_company(employee_id, company_id)
        hire_raw = get_employee_hire_date(employee_id)
        if not hire_raw:
            continue

        hire_date = (
            date.fromisoformat(hire_raw) if isinstance(hire_raw, str) else hire_raw
        )
        validated = absence_repository.list_validated_for_employees([employee_id])
        adj = get_employee_adjustment(employee_id, body.year)
        suivante = get_employee_adjustment(employee_id, body.year + 1)
        report = report_ecrit(suivante.note, body.year)
        employee_ctx = _contexte_du_salarie(employee_id, company_id)
        status = get_rtt_year_end_status(
            hire_date,
            validated,
            body.year,
            policy=policy,
            adjustment=adj,
            employee_ctx=employee_ctx,
            rtt_annual_base=_resolve_employee_rtt_base(
                employee_id, company_id, body.year, policy
            ),
        )
        remaining, a_faire = a_cloturer(status, report)
        if not a_faire:
            continue
        cloture = {
            "rtt_forfeited_at": now,
            "rtt_forfeited_days": 0 if body.reporter else remaining,
            "rtt_forfeited_by_user_id": user_id,
        }
        # Le report avant la clôture, la perte avant le retrait du report : coupé
        # entre les deux écritures, l'écran montre encore le salarié à clôturer.
        if body.reporter:
            _ecrire_le_report(
                company_id,
                employee_id,
                body.year,
                suivante,
                report,
                ReportRtt(remaining, float(status["pris"])),
            )
        upsert_employee_adjustment(company_id, employee_id, body.year, cloture)
        if report and not body.reporter:
            _ecrire_le_report(company_id, employee_id, body.year, suivante, report, None)
        closed += 1
        total += remaining

    total = round(total, 2)
    return RttYearEndCloseResult(
        closed_count=closed,
        total_days_forfeited=0.0 if body.reporter else total,
        total_days_carried=total if body.reporter else 0.0,
    )


def _ecrire_le_report(
    company_id: str,
    employee_id: str,
    year: int,
    suivante: EmployeeLeaveAdjustment,
    ancien: ReportRtt | None,
    nouveau: ReportRtt | None,
) -> None:
    """Pose le report à l'ouverture de l'année suivante, à la place de celui déjà
    écrit (None : le retire). Le solde et sa trace partent dans la même écriture : la refaire après
    une réponse perdue redonne le même solde."""
    upsert_employee_adjustment(
        company_id,
        employee_id,
        year + 1,
        {
            "rtt_opening_balance": round(
                suivante.rtt_opening_balance
                - (ancien.jours if ancien else 0.0)
                + (nouveau.jours if nouveau else 0.0),
                2,
            ),
            "note": note_avec_report(suivante.note, year, nouveau),
        },
    )


def _employees_index(company_id: str) -> list[dict]:
    resp = (
        supabase.table("employees")
        .select("id, first_name, last_name, email")
        .eq("company_id", company_id)
        .execute()
    )
    return resp.data or []


def _match_employee(employees: list[dict], row) -> dict | None:
    if row.email:
        email_lower = row.email.strip().lower()
        for e in employees:
            if (e.get("email") or "").lower() == email_lower:
                return e
    if row.first_name and row.last_name:
        fn = row.first_name.strip().lower()
        ln = row.last_name.strip().lower()
        for e in employees:
            if (e.get("first_name") or "").lower() == fn and (
                e.get("last_name") or ""
            ).lower() == ln:
                return e
    return None


def _parse_jtc_date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def build_jtc_annual_run(
    company_id: str,
    target_year: int,
    employees: list[dict],
    absence_days_by_employee: dict[str, float],
    policy: LeavePolicySettings,
) -> list[JtcAnnualRunRow]:
    """
    Droits JTC de `target_year`, calculés sur l'année civile précédente.

    Renvoie un aperçu : rien n'est écrit tant que la RH n'a pas appliqué.
    """
    if not policy.jtc_enabled:
        return []

    reference_year = target_year - 1
    settings = policy.jtc_settings
    year_start = date(reference_year, 1, 1)
    year_end = date(reference_year, 12, 31)
    rows: list[JtcAnnualRunRow] = []

    for employee in employees:
        hire_date = _parse_jtc_date(employee.get("hire_date"))
        if hire_date is None:
            continue
        # Réservés à l'atelier : False écarte le salarié, l'absence de marqueur
        # se signale et n'écrit rien (voir apply_jtc_annual_run).
        atelier = (employee.get("specificites_paie") or {}).get("jtc_atelier")
        if atelier is False:
            continue
        employee_id = str(employee.get("id"))
        absence_days = float(absence_days_by_employee.get(employee_id) or 0)
        exit_date = _parse_jtc_date(employee.get("exit_date"))
        acquired = calculate_acquired_jtc(
            settings=settings,
            reference_year=reference_year,
            hire_date=hire_date,
            exit_date=exit_date,
            absence_days=absence_days,
        )
        start = max(hire_date, year_start)
        end = min(exit_date, year_end) if exit_date else year_end
        presence_days = (end - start).days + 1 if end >= start else 0
        rows.append(
            JtcAnnualRunRow(
                employee_id=employee_id,
                first_name=str(employee.get("first_name") or ""),
                last_name=str(employee.get("last_name") or ""),
                presence_days=presence_days,
                absence_days=absence_days,
                acquired_days=acquired,
                perimetre_a_confirmer=atelier is not True,
            )
        )
    return rows


def apply_jtc_annual_run(company_id: str, target_year: int) -> int:
    """
    Écrit les droits JTC de `target_year` sur les salariés de la société.

    Recalcule l'aperçu au moment de l'application plutôt que de faire confiance
    à ce que le navigateur renvoie : les droits écrits sont donc toujours ceux
    des données du moment. Une fiche sans marqueur atelier n'est pas écrite :
    un droit donné à tort se voit moins qu'une ligne restée à confirmer.
    Renvoie le nombre de salariés mis à jour.
    """
    from app.modules.absences.application.leave_settings_queries import (
        get_jtc_annual_run,
    )

    run = get_jtc_annual_run(company_id, target_year)
    a_ecrire = [row for row in run.rows if not row.perimetre_a_confirmer]
    for row in a_ecrire:
        upsert_employee_adjustment(
            company_id,
            row.employee_id,
            target_year,
            {"jtc_opening_balance": row.acquired_days},
        )
    return len(a_ecrire)
