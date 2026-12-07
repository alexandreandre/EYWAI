"""Router API modulation."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.security import get_current_user
from app.modules.access_control.application.service import access_control_service
from app.modules.modulation.application import commands, queries
from app.modules.modulation.application import hour_account_commands, hour_account_queries
from app.modules.modulation.schemas.requests import (
    ChoixDuMoisRecuperation,
    ManualAdjustmentCreate,
    ModulationBalanceResponse,
    ModulationMovementSchema,
    ModulationOverviewRow,
    ModulationSettingsResponse,
    ModulationSettingsUpdate,
    OpeningBalanceCreate,
    OvertimeRoutingDecisionUpdate,
    OvertimeRoutingRow,
    PaiementSoldeRecuperation,
    RegleHeuresSupDuSalarie,
    SoldeReprisResponse,
    WeekTemplateSchema,
    WorkTimePeriodSchema,
    WorkTimePeriodUpdate,
)
from app.modules.users.schemas.responses import User

router = APIRouter(prefix="/api/modulation", tags=["Modulation"])


def _resolve_company_id(company_id: str | None, current_user: User) -> str:
    """Société visée, VÉRIFIÉE : le paramètre vient du client.

    Sans ce contrôle, passer le company_id d'une autre société donnait accès
    à ses réglages (audit sécurité 23/08/2026).
    """
    target = company_id or current_user.active_company_id
    if not target:
        raise HTTPException(status_code=400, detail="company_id requis.")
    if not current_user.is_platform_admin and not current_user.has_access_to_company(
        str(target)
    ):
        raise HTTPException(
            status_code=403, detail="Accès non autorisé pour cette entreprise."
        )
    return str(target)


def _require_rh(user: User, company_id: str) -> None:
    """Droit RH DANS la société visée.

    `user.role` est un rôle plat qui renvoie False pour les rôles `custom` :
    les directeurs porteurs de 100 % de permissions RH étaient refusés, alors
    que le reste de l'application les accepte via has_rh_access_in_company.
    """
    if user.is_platform_admin:
        return
    if not user.has_rh_access_in_company(str(company_id)):
        raise HTTPException(status_code=403, detail="Accès RH requis.")


def _require_rh_on_employee(user: User, company_id: str, employee_id: str) -> None:
    """Droit RH dans la société visée, sur un salarié de cette société.

    Le compteur d'heures d'un salarié se lisait par tout compte connecté,
    pour n'importe quel salarié : les mouvements sont filtrés sur le seul
    identifiant du salarié (audit du 25/09/2026, E7). 403 sans droit RH ;
    404 pour un salarié d'une autre société, comme require_employee_access
    (l'existence n'est pas révélée). Seule la page RH « Temps de travail »
    appelle ces lectures ; l'espace salarié ne les utilise pas.

    Les écritures manuelles (solde initial, ajustement) passent aussi par
    ici : sans cela, une RH de la société A inscrivait un mouvement au
    compteur d'un salarié de la société B.
    """
    _require_rh(user, company_id)
    if user.is_platform_admin:
        return
    access_control_service.assert_employee_in_company(company_id, employee_id)


@router.get("/settings", response_model=ModulationSettingsResponse)
def get_settings(
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(company_id, current_user)
    return queries.get_modulation_settings(str(cid))


@router.patch("/settings", response_model=ModulationSettingsResponse)
def update_settings(
    body: ModulationSettingsUpdate,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(company_id, current_user)
    _require_rh(current_user, cid)
    try:
        result = commands.update_modulation_settings(
            str(cid), body.model_dump(exclude_unset=True)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ModulationSettingsResponse(**result)


@router.get("/week-templates", response_model=list[WeekTemplateSchema])
def list_templates(
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(company_id, current_user)
    return queries.list_week_templates(str(cid))


@router.post("/week-templates", response_model=WeekTemplateSchema)
def create_template(
    body: WeekTemplateSchema,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(company_id, current_user)
    _require_rh(current_user, cid)
    row = commands.save_week_template(str(cid), body.model_dump())
    return WeekTemplateSchema(
        id=str(row.get("id")),
        name=row.get("name") or "",
        weekly_hours=float(row.get("weekly_hours") or 35),
        day_configs=row.get("day_configs") or [],
        modulation_tier=row.get("modulation_tier") or "neutral",
        is_active=bool(row.get("is_active", True)),
        team_id=row.get("team_id"),
        description=row.get("description"),
    )


@router.put("/week-templates/{template_id}", response_model=WeekTemplateSchema)
def update_template(
    template_id: str,
    body: WeekTemplateSchema,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(company_id, current_user)
    _require_rh(current_user, cid)
    row = commands.save_week_template(
        str(cid), body.model_dump(), template_id=template_id
    )
    return WeekTemplateSchema(
        id=str(row.get("id")),
        name=row.get("name") or "",
        weekly_hours=float(row.get("weekly_hours") or 35),
        day_configs=row.get("day_configs") or [],
        modulation_tier=row.get("modulation_tier") or "neutral",
        is_active=bool(row.get("is_active", True)),
        team_id=row.get("team_id"),
        description=row.get("description"),
    )


@router.delete("/week-templates/{template_id}")
def remove_template(
    template_id: str,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(company_id, current_user)
    _require_rh(current_user, cid)
    commands.delete_week_template(str(cid), template_id)
    return {"status": "ok"}


@router.get("/overview", response_model=list[ModulationOverviewRow])
def get_overview(
    year: int | None = Query(None),
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(company_id, current_user)
    return queries.get_modulation_overview(str(cid), year)


@router.get(
    "/employees/{employee_id}/balance",
    response_model=ModulationBalanceResponse,
)
def get_employee_balance(
    employee_id: str,
    year: int | None = Query(None),
    month: int | None = Query(None, ge=1, le=12),
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(company_id, current_user)
    _require_rh_on_employee(current_user, cid, employee_id)
    return hour_account_queries.get_employee_account_balance(
        str(cid), employee_id, year, month=month
    )


@router.get(
    "/employees/{employee_id}/movements",
    response_model=list[ModulationMovementSchema],
)
def get_employee_movements(
    employee_id: str,
    year: int | None = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(None, current_user)
    _require_rh_on_employee(current_user, cid, employee_id)
    return hour_account_queries.list_employee_movements(
        employee_id, year, limit=limit, offset=offset
    )


@router.post(
    "/employees/{employee_id}/opening-balance",
    response_model=ModulationMovementSchema,
)
def post_opening_balance(
    employee_id: str,
    body: OpeningBalanceCreate,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    """Remplace le solde repris de l'année choisie (l'ancien reste, « remplacé »).
    Sans année : 400. Remplacement incomplet, défait : 409 avec l'état laissé."""
    cid = _resolve_company_id(company_id, current_user)
    _require_rh_on_employee(current_user, cid, employee_id)
    try:
        return hour_account_commands.remplacer_solde_initial(
            str(cid),
            employee_id,
            body.hours,
            year=body.year,
            note=body.note,
            validated_by=str(current_user.id),
        )
    except hour_account_commands.SoldeInitialNonRemplace as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get(
    "/employees/{employee_id}/opening-balances",
    response_model=list[SoldeReprisResponse],
)
def get_opening_balances(
    employee_id: str,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    """Le solde repris de chaque année : l'écran dit ce que « Solde initial » remplace."""
    cid = _resolve_company_id(company_id, current_user)
    _require_rh_on_employee(current_user, cid, employee_id)
    return hour_account_commands.soldes_repris_du_salarie(employee_id)


@router.post("/adjustments", response_model=ModulationMovementSchema)
def post_adjustment(
    body: ManualAdjustmentCreate,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(company_id, current_user)
    _require_rh_on_employee(current_user, cid, body.employee_id)
    return hour_account_commands.create_manual_adjustment(
        str(cid),
        body.employee_id,
        body.hours,
        note=body.note,
        validated_by=str(current_user.id),
        year=body.year,
    )


@router.post(
    "/settings/apply-preset/{preset}",
    response_model=ModulationSettingsResponse,
)
def apply_preset(
    preset: str,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(company_id, current_user)
    _require_rh(current_user, cid)
    try:
        result = commands.apply_modulation_preset(str(cid), preset)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return ModulationSettingsResponse(**result)


@router.get("/workflow-status")
def get_workflow_status(
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    """Indicateurs pour l'étape workflow paie Modulation."""
    from app.modules.modulation.infrastructure import repository as repo

    from datetime import date

    cid = _resolve_company_id(company_id, current_user)
    ref_year = date.today().year
    pending = repo.count_pending_movements(str(cid))
    over_balance = repo.count_employees_over_balance_cap(str(cid), ref_year)
    settings = repo.get_modulation_settings(str(cid))
    return {
        "pending_movements": pending,
        "over_balance_employees": over_balance,
        "alert_count": pending + over_balance,
        "hour_account_enabled": settings.hour_account_enabled,
        "modulation_enabled": settings.enabled,
        "hs_routing_policy": settings.hs_routing_policy,
    }


@router.get("/work-time-periods", response_model=list[WorkTimePeriodSchema])
def list_work_time_periods(
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    from app.modules.modulation.application.reference_resolution import (
        list_work_time_periods as list_periods,
    )

    cid = _resolve_company_id(company_id, current_user)
    periods = list_periods(str(cid))
    return [
        WorkTimePeriodSchema(
            id=p.id,
            label=p.label,
            start_date=p.start_date,
            end_date=p.end_date,
            daily_reference_hours=p.daily_reference_hours,
            weekly_reference_hours=p.weekly_reference_hours,
            affects_payroll=p.affects_payroll,
            affects_planning=p.affects_planning,
            default_week_template_id=p.default_week_template_id,
            is_active=p.is_active,
        )
        for p in periods
    ]


@router.post("/work-time-periods", response_model=WorkTimePeriodSchema)
def create_work_time_period(
    body: WorkTimePeriodSchema,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    from app.modules.modulation.application import reference_period_commands as period_cmds

    cid = _resolve_company_id(company_id, current_user)
    _require_rh(current_user, cid)
    try:
        row = period_cmds.create_period(str(cid), body.model_dump(exclude={"id"}))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return WorkTimePeriodSchema(
        id=str(row.get("id")),
        label=row.get("label") or "",
        start_date=row.get("start_date"),
        end_date=row.get("end_date"),
        daily_reference_hours=row.get("daily_reference_hours"),
        weekly_reference_hours=row.get("weekly_reference_hours"),
        affects_payroll=bool(row.get("affects_payroll", True)),
        affects_planning=bool(row.get("affects_planning", False)),
        default_week_template_id=row.get("default_week_template_id"),
        is_active=bool(row.get("is_active", True)),
    )


@router.patch("/work-time-periods/{period_id}", response_model=WorkTimePeriodSchema)
def update_work_time_period(
    period_id: str,
    body: WorkTimePeriodUpdate,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    from app.modules.modulation.application import reference_period_commands as period_cmds

    cid = _resolve_company_id(company_id, current_user)
    _require_rh(current_user, cid)
    try:
        row = period_cmds.update_period(
            str(cid), period_id, body.model_dump(exclude_unset=True)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return WorkTimePeriodSchema(
        id=str(row.get("id")),
        label=row.get("label") or "",
        start_date=row.get("start_date"),
        end_date=row.get("end_date"),
        daily_reference_hours=row.get("daily_reference_hours"),
        weekly_reference_hours=row.get("weekly_reference_hours"),
        affects_payroll=bool(row.get("affects_payroll", True)),
        affects_planning=bool(row.get("affects_planning", False)),
        default_week_template_id=row.get("default_week_template_id"),
        is_active=bool(row.get("is_active", True)),
    )


@router.delete("/work-time-periods/{period_id}")
def delete_work_time_period(
    period_id: str,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    from app.modules.modulation.application import reference_period_commands as period_cmds

    cid = _resolve_company_id(company_id, current_user)
    _require_rh(current_user, cid)
    try:
        period_cmds.delete_period(str(cid), period_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok"}


@router.get("/overtime-routing", response_model=list[OvertimeRoutingRow])
def get_overtime_routing(
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    from app.modules.modulation.application import overtime_routing_queries as otr_q

    cid = _resolve_company_id(company_id, current_user)
    rows = otr_q.list_overtime_routing(str(cid), year, month)
    return [OvertimeRoutingRow(**r) for r in rows]


@router.put(
    "/overtime-routing/{employee_id}",
    response_model=OvertimeRoutingRow,
)
def put_overtime_routing(
    employee_id: str,
    body: OvertimeRoutingDecisionUpdate,
    year: int = Query(...),
    month: int = Query(..., ge=1, le=12),
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    from app.modules.modulation.application import overtime_routing_queries as otr_q

    cid = _resolve_company_id(company_id, current_user)
    _require_rh(current_user, cid)
    try:
        row = otr_q.upsert_overtime_routing_decision(
            str(cid),
            employee_id,
            year,
            month,
            body.hours_to_pay,
            body.hours_to_account,
            decided_by=str(current_user.id),
            note=body.note,
            validate=body.submit_validated,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return OvertimeRoutingRow(**row)


# --- Heures de récupération (spec 2026-11-05) --------------------------------


def _refuser_si_bulletin_fige(
    employee_id: str, year: int, month: int, current_user: User
) -> None:
    raison = hour_account_queries.raison_bulletin_fige(
        employee_id, year, month, bypass_lock=current_user.is_platform_admin
    )
    if raison:
        raise HTTPException(status_code=409, detail=raison)


@router.get("/recuperation/{employee_id}/etat")
def get_etat_recuperation(
    employee_id: str,
    year: int = Query(..., ge=2000, le=2100),
    month: int = Query(..., ge=1, le=12),
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    """Le compteur tel qu'il est en base : la carte du bulletin le compare au
    solde imprimé, qui a pu changer depuis le calcul."""
    from app.modules.modulation.application.payroll_hook import etat_recuperation_du_bulletin

    cid = _resolve_company_id(company_id, current_user)
    _require_rh_on_employee(current_user, cid, employee_id)
    return etat_recuperation_du_bulletin(cid, employee_id, year, month) or {}


@router.put("/recuperation/{employee_id}/mois")
def put_choix_du_mois_recuperation(
    employee_id: str,
    body: ChoixDuMoisRecuperation,
    year: int = Query(..., ge=2000, le=2100),
    month: int = Query(..., ge=1, le=12),
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    """Payer les heures sup du mois, les mettre au compteur, ou revenir à la
    règle de la société. Le bulletin se recalcule ensuite."""
    cid = _resolve_company_id(company_id, current_user)
    _require_rh_on_employee(current_user, cid, employee_id)
    _refuser_si_bulletin_fige(employee_id, year, month, current_user)
    try:
        hour_account_commands.choisir_le_mois(
            cid,
            employee_id,
            year,
            month,
            choix=body.choix,
            heures_sup=body.heures_sup,
            par=str(current_user.id),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok"}


@router.post("/recuperation/{employee_id}/paiement")
def post_paiement_solde_recuperation(
    employee_id: str,
    body: PaiementSoldeRecuperation,
    year: int = Query(..., ge=2000, le=2100),
    month: int = Query(..., ge=1, le=12),
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(company_id, current_user)
    _require_rh_on_employee(current_user, cid, employee_id)
    _refuser_si_bulletin_fige(employee_id, year, month, current_user)
    try:
        hour_account_commands.payer_le_solde(
            cid, employee_id, year, month, body.heures, par=str(current_user.id)
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok"}


@router.delete("/recuperation/{employee_id}/paiement")
def delete_paiement_solde_recuperation(
    employee_id: str,
    year: int = Query(..., ge=2000, le=2100),
    month: int = Query(..., ge=1, le=12),
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    cid = _resolve_company_id(company_id, current_user)
    _require_rh_on_employee(current_user, cid, employee_id)
    _refuser_si_bulletin_fige(employee_id, year, month, current_user)
    annules = hour_account_commands.annuler_paiement_du_mois(cid, employee_id, year, month)
    return {"status": "ok", "annules": annules}


@router.get("/employees/{employee_id}/regle-heures-sup")
def get_regle_heures_sup(
    employee_id: str,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    """La règle des heures sup du salarié (fiche du salarié)."""
    cid = _resolve_company_id(company_id, current_user)
    _require_rh_on_employee(current_user, cid, employee_id)
    return queries.regle_heures_sup_du_salarie(cid, employee_id)


@router.put("/employees/{employee_id}/regle-heures-sup")
def put_regle_heures_sup(
    employee_id: str,
    body: RegleHeuresSupDuSalarie,
    company_id: str | None = None,
    current_user: User = Depends(get_current_user),
):
    """« Règle de la société » (null), « Toujours payées » ou « Toujours au
    compteur ». Vaut pour les bulletins calculés ensuite ; aucun n'est recalculé."""
    from app.modules.modulation.infrastructure import repository as repo

    cid = _resolve_company_id(company_id, current_user)
    _require_rh_on_employee(current_user, cid, employee_id)
    try:
        pose = repo.set_hs_routing_override(cid, employee_id, body.regle)
    except repo.RegleHeuresSupIndisponible:
        raise HTTPException(
            status_code=409,
            detail="Ce réglage n'est pas encore disponible : la base n'a pas été mise à jour. Rien n'a été changé.",
        )
    if not pose:
        raise HTTPException(status_code=404, detail="Salarié introuvable dans cette société.")
    return queries.regle_heures_sup_du_salarie(cid, employee_id)
