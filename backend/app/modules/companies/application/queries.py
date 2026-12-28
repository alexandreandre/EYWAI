"""
Requêtes (cas d'usage lecture) du module companies.

Délégation à l'infrastructure (repository, queries) et au service (calcul KPIs).
Comportement identique à l'ancien routeur api/routers/company.py.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from app.modules.companies.application.dto import (
    CompanyDetailsWithKpisDto,
    CompanyOverviewDto,
    CompanySettingsResultDto,
)
from app.modules.companies.domain.kpis import compute_company_kpis
from app.modules.companies.domain.overview import (
    compute_absenteeism,
    compute_alerts,
    compute_compliance_flags,
    compute_demographics,
    compute_movements,
)
from app.modules.companies.infrastructure.overview_queries import fetch_overview_raw
from app.modules.companies.infrastructure.queries import (
    fetch_company_with_employees_and_payslips,
)
from app.modules.companies.infrastructure.repository import company_repository
from app.modules.cse.application.cse_settings import (
    count_active_elected_members,
    get_company_cse_settings,
)
from app.shared.reprise_paie import lire_bascule

logger = logging.getLogger(__name__)


def get_company_details_and_kpis(
    company_id: str, current_user: Any
) -> CompanyDetailsWithKpisDto:
    """
    Détails entreprise + KPIs dashboard.
    company_id doit être l'entreprise active (résolu via service.resolve_company_id_for_user).
    """
    data = fetch_company_with_employees_and_payslips(company_id)
    company_data = data["company_data"]
    employees = data["employees"]
    payslips = data["payslips"]

    if not company_data:
        raise LookupError("Données de l'entreprise non trouvées.")

    from app.modules.payroll.application.payroll_kpi_queries import (
        resolve_company_payroll_series,
    )

    dsn_sync_mode = str(company_data.get("dsn_sync_mode") or "native").strip().lower()
    payroll_series = resolve_company_payroll_series(
        company_id,
        months=24,
        payslips=payslips,
        dsn_sync_mode=dsn_sync_mode,
    )
    kpis = compute_company_kpis(employees, payroll_series)
    company_data["reprise_paie"] = _reprise_pour_affichage(company_id)
    reste = _reste_du_valorisation_conges(company_id, company_data)
    if reste is not None:
        company_data["valorisation_conges_reste_du"] = reste
    return CompanyDetailsWithKpisDto(company_data=company_data, kpis=kpis)


def _reste_du_valorisation_conges(company_id: str, company_data: dict) -> dict | None:
    """CP-MAINT : au réglage « maintien », ce que les écarts gardés laissent à
    verser ; l'écran prévient avant qu'on quitte le réglage. None hors maintien ;
    `montant` None quand les bulletins n'ont pas pu être relus."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from app.modules.payroll.engine.valorisation_conges import (
        au_maintien,
        valorisation_de_la_societe,
    )

    if not au_maintien(valorisation_de_la_societe(company_data)):
        return None
    try:
        from app.core.database import get_supabase_admin_client
        from app.modules.absences.infrastructure.leave_settings_repository import (
            get_leave_policy,
        )
        from app.modules.payroll.infrastructure.reference_dixieme import (
            reste_du_de_la_societe,
        )

        mois_debut = int(get_leave_policy(company_id).cp_reference_period_start_month or 6)
        maintenant = datetime.now(ZoneInfo("Europe/Paris"))
        return reste_du_de_la_societe(
            get_supabase_admin_client(), company_id, mois_debut,
            annee=maintenant.year, mois=maintenant.month,
        )
    except Exception:  # l'écran prévient sans montant
        logger.warning("Reste dû de valorisation des congés illisible", exc_info=True)
        return {"montant": None, "salaries": None}


def _reprise_pour_affichage(company_id: str) -> dict | None:
    """La bascule de reprise, lisible par l'écran « Déclarations » ([B13]).

    « Source de paie » est un réglage d'alertes DSN, pas l'état de la reprise :
    il disait « Reprise en cours » chez des sociétés sans bascule. La bascule
    réelle (`company_payroll_takeover`) n'était visible nulle part.
    """
    bascule = lire_bascule(company_id)
    if bascule is None:
        return None
    annee, mois = bascule.premier_mois_calcule
    return {
        "dernier_mois_repris": f"{bascule.annee:04d}-{bascule.mois:02d}",
        "premier_mois_calcule": f"{annee:04d}-{mois:02d}",
        "logiciel_precedent": bascule.logiciel_precedent,
        "source": bascule.source,
    }


def get_company_overview(company_id: str, current_user: Any) -> CompanyOverviewDto:
    """Indicateurs RH consolidés pour la page Mon Entreprise."""
    company = company_repository.get_by_id(company_id)
    if not company:
        raise LookupError("Entreprise non trouvée.")

    raw = fetch_overview_raw(company_id)
    employees = raw["employees"]
    employee_ids = {str(e["id"]) for e in employees if e.get("id")}

    demographics = compute_demographics(employees)
    movements = compute_movements(employees, raw["exits"])
    absenteeism = compute_absenteeism(raw["absences"], employee_ids)
    company_cc_ids = raw.get("company_cc_ids") or set()
    jei_settings = raw.get("jei_settings")
    alerts = compute_alerts(
        company,
        employees,
        raw["mutuelle_employee_ids"],
        company_cc_ids,
        jei_settings,
        cdd_horizon_days=15,
    )
    compliance = compute_compliance_flags(
        company,
        demographics["total_headcount"],
        company_cc_ids,
        jei_settings,
        cse_settings=get_company_cse_settings(company_id).model_dump(mode="json"),
        active_elected_count=count_active_elected_members(company_id),
    )
    cdd_ending = next(
        (a.get("count", 0) for a in alerts if a.get("code") == "cdd_ending_soon"),
        0,
    )

    dsn_coverage: Optional[Dict[str, Any]] = None
    try:
        from app.modules.dsn_import.application.coverage import (
            compute_coverage,
            merge_dsn_alerts_into_overview,
        )

        dsn_coverage = compute_coverage(company)
        alerts = merge_dsn_alerts_into_overview(alerts, dsn_coverage)
    except Exception:
        pass

    return CompanyOverviewDto(
        demographics=demographics,
        movements=movements,
        absenteeism=absenteeism,
        alerts=alerts,
        compliance=compliance,
        cdd_ending_within_30_days=int(cdd_ending),
        dsn_coverage=dsn_coverage,
    )


def get_company_settings(
    company_id: str, current_user: Any
) -> CompanySettingsResultDto:
    """Retourne les settings de l'entreprise (contexte actif)."""
    settings = company_repository.get_settings(company_id)
    if settings is None:
        raise LookupError("Entreprise non trouvée.")
    return CompanySettingsResultDto(
        medical_follow_up_enabled=bool(settings.get("medical_follow_up_enabled")),
        settings=dict(settings),
    )
