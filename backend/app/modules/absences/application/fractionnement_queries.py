"""Requêtes et calcul fractionnement CP."""

from __future__ import annotations

import contextvars
import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any

from app.core.database import supabase
from app.modules.absences.application.fractionnement_prefill import (
    resolve_fractionnement_inputs,
)
from app.modules.absences.application.queries import _leave_context, _parse_hire_date
from app.modules.absences.domain.fractionnement import (
    FractionnementMbcInput,
    compute_fractionnement_days_mbc,
    ouvrables_to_ouvres,
)
from app.modules.absences.domain.fractionnement_legal import (
    FractionnementLegalInput,
    compute_fractionnement_legal,
)
from app.modules.absences.domain.rules import compute_cp_period_balances
from app.modules.absences.infrastructure import fractionnement_repository as frac_repo
from app.modules.absences.infrastructure.repository import absence_repository
from app.modules.payroll.application.payslip_commands import is_forfait_jour
from app.shared.domain.pluriel import accord

logger = logging.getLogger(__name__)

def _settings_to_api(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "company_id": str(row["company_id"]),
        "fractionnement_enabled": bool(row.get("fractionnement_enabled")),
        "cp_unit": row.get("cp_unit") or "ouvres",
        "ouvres_to_ouvrables_ratio": float(
            row.get("ouvres_to_ouvrables_ratio") or 1.2
        ),
        "fifth_week_deduction_ouvres": float(
            row.get("fifth_week_deduction_ouvres") or 5
        ),
        "calculation_method": row.get("calculation_method")
        or frac_repo.DEFAULT_CALCULATION_METHOD,
        "exclude_forfait_jours": bool(row.get("exclude_forfait_jours", True)),
    }


def get_fractionnement_settings(company_id: str) -> dict[str, Any]:
    return _settings_to_api(frac_repo.get_fractionnement_settings_row(company_id))


def update_fractionnement_settings(
    company_id: str, payload: dict[str, Any]
) -> dict[str, Any]:
    row = frac_repo.upsert_fractionnement_settings(company_id, payload)
    return _settings_to_api(row)


def _n1_et_report_ouvres_at_date(
    employee_id: str,
    company_id: str,
    ref_date: date,
    *,
    ratio: float,
    cp_unit: str,
) -> tuple[float, float]:
    """Solde N-1 à la date, et la part reportée d'avant la période précédente au
    1er juin (0 dans la période de la reprise : elle n'est pas connue)."""
    hire_date = _parse_hire_date(employee_id)
    if not hire_date:
        return 0.0, 0.0
    policy, adjustment, _, cp_seniority = _leave_context(
        employee_id, ref_date.year, company_id
    )
    from app.modules.absences.application.fractionnement_prefill import (
        build_employee_cp_seniority_context_from_db,
    )

    ctx = build_employee_cp_seniority_context_from_db(employee_id)
    validated = absence_repository.list_validated_for_employees([employee_id])
    periodes = compute_cp_period_balances(
        hire_date,
        validated,
        ref_date,
        policy=policy,
        adjustment=adjustment,
        cp_seniority=cp_seniority,
        employee_ctx=ctx,
    )
    solde = float(periodes["periode_precedente"].get("solde") or 0)
    report = float(periodes.get("report_anterieur") or 0)
    if cp_unit == "ouvres":
        return ouvrables_to_ouvres(solde, ratio), ouvrables_to_ouvres(report, ratio)
    return round(solde, 2), round(report, 2)


def compute_fractionnement_for_employee(
    employee_id: str,
    company_id: str,
    grant_year: int,
) -> dict[str, Any] | None:
    settings = get_fractionnement_settings(company_id)
    if not settings["fractionnement_enabled"]:
        return None

    emp_resp = (
        supabase.table("employees")
        .select("id, statut, is_forfait_jour, first_name, last_name, cp_fractionnement_actif")
        .eq("id", employee_id)
        .eq("company_id", company_id)
        .limit(1)
        .execute()
    )
    rows = emp_resp.data or []
    if not rows:
        return None
    emp = rows[0]
    if settings.get("exclude_forfait_jours", True) and is_forfait_jour(
        emp.get("statut"), emp.get("is_forfait_jour")
    ):
        return None
    if emp.get("cp_fractionnement_actif") is False:
        # Case décochée pour ce salarié (renonciation écrite, arbitrage du 23/11).
        return None

    ratio = settings["ouvres_to_ouvrables_ratio"]
    cp_unit = settings["cp_unit"]
    method = settings.get("calculation_method") or frac_repo.DEFAULT_CALCULATION_METHOD

    solde_n1, report_connu = _n1_et_report_ouvres_at_date(
        employee_id,
        company_id,
        date(grant_year, 10, 31),
        ratio=ratio,
        cp_unit=cp_unit,
    )

    inputs = resolve_fractionnement_inputs(
        company_id,
        employee_id,
        grant_year,
        ratio=ratio,
        cp_unit=cp_unit,
    )
    if report_connu and not inputs.get("report_june_manual_override"):
        # Les congés d'avant reportés au 1er juin sont dans le solde N-1 : la
        # formule les retire, sans attendre une saisie.
        inputs = {
            **inputs,
            "cp_reported_june_ouvres": report_connu,
            "auto_report_june_ouvres": report_connu,
            "prefill_source": {**(inputs.get("prefill_source") or {}), "report_june": "auto"},
        }
    reported = inputs["cp_reported_june_ouvres"]
    seniority = inputs["cp_seniority_deduction_ouvres"]
    inp_row = frac_repo.get_fractionnement_input(company_id, employee_id, grant_year)
    manual_solde = float((inp_row or {}).get("manual_solde_ouvrables") or 0)

    if method == "legal":
        validated = absence_repository.list_validated_for_employees([employee_id])
        result = compute_fractionnement_legal(
            FractionnementLegalInput(
                validated_requests=validated,
                grant_year=grant_year,
                cp_unit=cp_unit,
                fifth_week_deduction_ouvres=settings["fifth_week_deduction_ouvres"],
                ouvres_to_ouvrables_ratio=ratio,
            )
        )
    elif method == "manual":
        result = compute_fractionnement_days_mbc(
            FractionnementMbcInput(
                solde_cp_n1_ouvres=manual_solde / ratio if ratio else manual_solde,
                cp_reported_june_ouvres=0,
                cp_seniority_deduction_ouvres=0,
                fifth_week_deduction_ouvres=0,
                ouvres_to_ouvrables_ratio=ratio,
            )
        )
    else:
        result = compute_fractionnement_days_mbc(
            FractionnementMbcInput(
                solde_cp_n1_ouvres=solde_n1,
                cp_reported_june_ouvres=reported,
                cp_seniority_deduction_ouvres=seniority,
                fifth_week_deduction_ouvres=settings["fifth_week_deduction_ouvres"],
                ouvres_to_ouvrables_ratio=ratio,
            )
        )

    snapshot = {
        "solde_cp_n1_ouvres": solde_n1,
        "cp_reported_june_ouvres": reported,
        "cp_seniority_deduction_ouvres": seniority,
        "fifth_week_deduction_ouvres": settings["fifth_week_deduction_ouvres"],
        "calculation_method": method,
        "solde_ouvres": result.solde_ouvres,
        "solde_ouvrables": result.solde_ouvrables,
        "one_day_column": result.one_day_column,
        "two_days_column": result.two_days_column,
        "prefill_source": inputs.get("prefill_source"),
        "source": f"fractionnement_{method}",
    }

    return {
        "employee_id": employee_id,
        "first_name": emp.get("first_name") or "",
        "last_name": emp.get("last_name") or "",
        "grant_year": grant_year,
        "cp_reported_june_ouvres": reported,
        "cp_seniority_deduction_ouvres": seniority,
        "auto_report_june_ouvres": inputs.get("auto_report_june_ouvres"),
        "auto_seniority_deduction_ouvres": inputs.get(
            "auto_seniority_deduction_ouvres"
        ),
        "report_june_manual_override": inputs.get("report_june_manual_override"),
        "seniority_manual_override": inputs.get("seniority_manual_override"),
        "prefill_source": inputs.get("prefill_source"),
        "manual_solde_ouvrables": manual_solde,
        "solde_cp_n1_ouvres": solde_n1,
        "solde_ouvres": result.solde_ouvres,
        "solde_ouvrables": result.solde_ouvrables,
        "days_granted": result.days_granted,
        "calculation_snapshot": snapshot,
        "calculation_method": method,
    }


def apply_fractionnement_to_payslip_balances(
    employee_id: str,
    company_id: str,
    year: int,
    month: int,
    balances: dict[str, Any],
) -> dict[str, Any]:
    """
    Nomme sur le bulletin de novembre les jours de fractionnement validés. Le
    compteur, lui, les porte de novembre à leur prise (`cp_fractionnement`) :
    ajoutés ici, ils disparaissaient du bulletin de décembre.

    Lecture seule : construire un bulletin ne crée aucun droit. Un droit naît
    de la validation RH (« Valider tout » sur la campagne congés), jamais d'un
    affichage — sinon un calcul faux se figerait en base sans décision.
    """
    if month != 11:
        return balances
    settings = get_fractionnement_settings(company_id)
    if not settings["fractionnement_enabled"]:
        return balances

    grant_year = year
    existing = frac_repo.get_fractionnement_grant(employee_id, grant_year)
    if not existing or existing.get("status") != "validated":
        return balances
    if not fractionnement_actif_du_salarie(employee_id):
        return balances

    days = int(existing.get("days_granted") or 0)
    snapshot = existing.get("calculation_snapshot") or {}

    if days > 0:
        validated_at = (existing or {}).get("validated_at")
        balances["fractionnement"] = {
            "jours_acquis": days,
            "reference_date": f"31/10/{grant_year}",
            "libelle": f"{accord(days, 'Jour')} de fractionnement acquis : {days}",
            "source": snapshot.get("source", "fractionnement_mbc"),
            **({"validated_at": validated_at} if validated_at else {}),
        }
    return balances


_FILS_APERCU = 8


def list_fractionnement_preview(company_id: str, grant_year: int) -> list[dict[str, Any]]:
    emp_resp = (
        supabase.table("employees")
        .select("id, first_name, last_name, statut, is_forfait_jour, cp_fractionnement_actif")
        .eq("company_id", company_id)
        .in_("employment_status", ["actif", "active", "en_onboarding"])
        .execute()
    )
    def _ligne(emp: dict[str, Any]) -> dict[str, Any] | None:
        if is_forfait_jour(emp.get("statut"), emp.get("is_forfait_jour")):
            return None
        if emp.get("cp_fractionnement_actif") is False:
            return _ligne_decochee(emp, grant_year)
        computed = compute_fractionnement_for_employee(
            str(emp["id"]), company_id, grant_year
        )
        if not computed:
            return None
        grant = frac_repo.get_fractionnement_grant(str(emp["id"]), grant_year)
        computed["status"] = (grant or {}).get("status", "computed")
        computed["actif"] = True
        return computed

    # Une dizaine de lectures par salarié : en série, 67 salariés prenaient
    # 35 s (MBC, 26/11) et l'écran restait vide. En parallèle, ordre conservé.
    employes = list(emp_resp.data or [])
    with ThreadPoolExecutor(max_workers=_FILS_APERCU) as pool:
        # Une copie du contexte de l'appelant par salarié, faite ICI (dans le
        # fil appelant) : lecture seule, jetons et verrous suivent le calcul.
        futurs = [pool.submit(contextvars.copy_context().run, _ligne, e) for e in employes]
        lignes = [f.result() for f in futurs]
    return [ligne for ligne in lignes if ligne]


def _ligne_decochee(emp: dict[str, Any], grant_year: int) -> dict[str, Any]:
    """Un salarié décoché : listé à 0 jour, pour que la RH le voie et puisse le recocher."""
    return {
        "employee_id": str(emp["id"]),
        "first_name": emp.get("first_name") or "",
        "last_name": emp.get("last_name") or "",
        "grant_year": grant_year,
        "solde_cp_n1_ouvres": 0.0,
        "cp_reported_june_ouvres": 0.0,
        "solde_ouvres": 0.0,
        "solde_ouvrables": 0.0,
        "days_granted": 0,
        "status": "desactive",
        "actif": False,
    }


def fractionnement_actif_du_salarie(employee_id: str) -> bool:
    """La case « fractionnement » du salarié (cochée par défaut).

    Lue au bulletin : une lecture impossible ne fait pas tomber la paie, elle
    garde la case cochée (le comportement d'avant la case) et le journal le dit."""
    try:
        resp = (
            supabase.table("employees")
            .select("cp_fractionnement_actif")
            .eq("id", employee_id)
            .limit(1)
            .execute()
        )
    except Exception:
        logger.warning("Case de fractionnement illisible (%s) : cochée par défaut", employee_id, exc_info=True)
        return True
    rows = resp.data or []
    return not rows or rows[0].get("cp_fractionnement_actif") is not False


def droit_de_fractionnement_effectif(employee_id: str, grant_year: int) -> dict[str, Any] | None:
    """Le droit de l'année tel qu'il compte : aucun pour un salarié décoché, même
    validé avant (soldes affichés comme bulletin)."""
    grant = frac_repo.get_fractionnement_grant(employee_id, grant_year)
    if grant and not fractionnement_actif_du_salarie(employee_id):
        return None
    return grant


def set_fractionnement_actif(company_id: str, employee_id: str, actif: bool) -> dict[str, Any] | None:
    """Coche ou décoche le fractionnement d'un salarié de la société ; None si
    aucun salarié de cette société ne porte cet identifiant."""
    resp = (
        supabase.table("employees")
        .update({"cp_fractionnement_actif": bool(actif)})
        .eq("id", employee_id)
        .eq("company_id", company_id)
        .execute()
    )
    if not (resp.data or []):
        return None
    return {"employee_id": employee_id, "actif": bool(actif)}


def upsert_fractionnement_input(
    company_id: str,
    employee_id: str,
    grant_year: int,
    cp_reported_june_ouvres: float,
    cp_seniority_deduction_ouvres: float = 0.0,
    *,
    report_june_manual_override: bool = True,
    seniority_manual_override: bool = True,
    manual_solde_ouvrables: float | None = None,
) -> dict[str, Any]:
    return frac_repo.upsert_fractionnement_input(
        company_id,
        employee_id,
        grant_year,
        cp_reported_june_ouvres,
        cp_seniority_deduction_ouvres,
        report_june_manual_override=report_june_manual_override,
        seniority_manual_override=seniority_manual_override,
        manual_solde_ouvrables=manual_solde_ouvrables,
    )


def reset_fractionnement_input_to_auto(
    company_id: str,
    employee_id: str,
    grant_year: int,
) -> dict[str, Any]:
    settings = get_fractionnement_settings(company_id)
    ratio = settings["ouvres_to_ouvrables_ratio"]
    cp_unit = settings["cp_unit"]
    auto = resolve_fractionnement_inputs(
        company_id,
        employee_id,
        grant_year,
        ratio=ratio,
        cp_unit=cp_unit,
    )
    return frac_repo.upsert_fractionnement_input(
        company_id,
        employee_id,
        grant_year,
        auto["auto_report_june_ouvres"],
        auto["auto_seniority_deduction_ouvres"],
        report_june_manual_override=False,
        seniority_manual_override=False,
    )


def validate_fractionnement_grants(
    company_id: str,
    grant_year: int,
    *,
    validated_by: str | None = None,
) -> dict[str, Any]:
    preview = list_fractionnement_preview(company_id, grant_year)
    count = 0
    for row in preview:
        if row.get("actif") is False:
            continue
        frac_repo.upsert_fractionnement_grant(
            company_id,
            row["employee_id"],
            grant_year,
            grant_year,
            11,
            int(row["days_granted"]),
            row["calculation_snapshot"],
            status="validated",
            validated_by=validated_by,
        )
        count += 1
    return {"grant_year": grant_year, "validated_count": count, "status": "validated"}
