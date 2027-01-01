# app/modules/cse/application/delegation_service.py
"""
Orchestration heures de délégation conformes — domain + infrastructure.
"""

from __future__ import annotations

from calendar import monthrange
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from app.modules.cse.domain.exceptions import (
    DelegationNotFoundError,
    DelegationValidationError,
)
from app.modules.cse.domain.delegation import (
    DelegationHourRecord,
    DelegationTransferRecord,
    MonthlyCreditDetail,
    aggregate_exceptional_by_month,
    aggregate_hours_by_month,
    aggregate_transfers_by_month,
    annual_register_row,
    compute_rolling_balances,
    validate_transfer,
)
from app.modules.cse.domain.delegation_bareme import heures_mensuelles_legales
from app.modules.cse.infrastructure.delegation_queries import (
    count_active_employees,
    delete_delegation_hour_row,
    delete_delegation_transfer_row,
    fetch_delegation_config,
    fetch_delegation_hours_raw,
    fetch_delegation_requests,
    fetch_delegation_transfers,
    fetch_mandates_with_override,
    insert_delegation_request,
    insert_delegation_transfer,
    insert_payroll_entry,
    update_delegation_request,
    upsert_delegation_config_row,
)
from app.modules.cse.schemas import (
    DelegationConfigRead,
    DelegationConfigUpdate,
    DelegationCreditRead,
    DelegationHourCreate,
    DelegationQuotaRead,
    DelegationRegisterRow,
    DelegationRequestCreate,
    DelegationRequestRead,
    DelegationRequestUpdate,
    DelegationSummary,
    DelegationTransferCreate,
    DelegationTransferRead,
)


HEURES_PAR_JOUR = 24


def _month_bounds(year: int, month: int) -> Tuple[date, date]:
    last_day = monthrange(year, month)[1]
    return date(year, month, 1), date(year, month, last_day)


def _months_range(start: date, end: date) -> List[Tuple[int, int]]:
    months: List[Tuple[int, int]] = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.append((y, m))
        if m == 12:
            y, m = y + 1, 1
        else:
            m += 1
    return months


def _to_date(value: Any) -> Optional[date]:
    if not value:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()


def _resolve_reference_headcount(company_id: str) -> Tuple[int, Optional[date]]:
    config = fetch_delegation_config(company_id)
    if config:
        return int(config["reference_headcount"]), _to_date(config.get("reference_date"))
    return count_active_employees(company_id), None


def _mandates(company_id: str, employee_id: str) -> List[Dict[str, Any]]:
    """
    Mandats de l'élu, du plus ancien au plus récent. Un mandat fini, à son terme ou
    interrompu (sa date de fin devient celle du jour), compte encore pour ses mois.
    Un mandat décoché dont la fin reste à venir (import ancien) ne compte pas.
    """
    today = date.today()
    mandates = []
    for row in fetch_mandates_with_override(company_id, employee_id):
        start, end = _to_date(row.get("start_date")), _to_date(row.get("end_date"))
        if not start or not end:
            continue
        if not row.get("is_active", True) and end > today:
            continue
        override = row.get("monthly_hours_override")
        mandates.append(
            {
                "role": row.get("role") or "autre",
                "monthly_hours_override": float(override)
                if override is not None
                else None,
                "start_date": start,
                "end_date": end,
            }
        )
    return sorted(mandates, key=lambda m: m["start_date"])


def _month_of(day: date) -> Tuple[int, int]:
    return day.year, day.month


def _mandate_for_month(
    mandates: List[Dict[str, Any]], month: Tuple[int, int]
) -> Optional[Dict[str, Any]]:
    """Le mandat en cours ce mois-là (le plus récent si deux se suivent)."""
    for mandate in reversed(mandates):
        if _month_of(mandate["start_date"]) <= month <= _month_of(mandate["end_date"]):
            return mandate
    return None


def _monthly_details(
    company_id: str,
    employee_id: str,
    mandates: List[Dict[str, Any]],
    reference_headcount: int,
    until: Tuple[int, int],
) -> Dict[Tuple[int, int], MonthlyCreditDetail]:
    """
    Soldes mois par mois, du début du premier mandat jusqu'à ``until`` compris.

    Partir du début du mandat (quatre ans au plus) est nécessaire pour savoir quels
    reliquats ont déjà été utilisés. Un mois sans mandat n'ouvre aucun crédit.
    """
    started = [m for m in mandates if _month_of(m["start_date"]) <= until]
    first_month = min([_month_of(m["start_date"]) for m in started] + [until])
    hours = [
        DelegationHourRecord(
            usage_date=_to_date(h["date"]),
            duration_hours=float(h["duration_hours"]),
            source=h.get("source") or "propre",
        )
        for h in fetch_delegation_hours_raw(
            company_id,
            employee_id,
            _month_bounds(*first_month)[0],
            _month_bounds(*until)[1],
        )
    ]
    transfers = [
        DelegationTransferRecord(
            period_year=int(t["period_year"]),
            period_month=int(t["period_month"]),
            from_employee_id=str(t["from_employee_id"]),
            to_employee_id=str(t["to_employee_id"]),
            hours=float(t["hours"]),
        )
        for t in fetch_delegation_transfers(company_id, employee_id)
    ]
    monthly = {
        "monthly_consumed": aggregate_hours_by_month(hours),
        "monthly_exceptional": aggregate_exceptional_by_month(hours),
        "monthly_transfers_in": aggregate_transfers_by_month(transfers, "in", employee_id),
        "monthly_transfers_out": aggregate_transfers_by_month(
            transfers, "out", employee_id
        ),
    }

    details: Dict[Tuple[int, int], MonthlyCreditDetail] = {}
    for mandate in started:
        last_month = min(until, _month_of(mandate["end_date"]))
        soldes = compute_rolling_balances(
            role=mandate["role"],
            reference_headcount=reference_headcount,
            monthly_hours_override=mandate["monthly_hours_override"],
            months=_months_range(
                mandate["start_date"].replace(day=1), date(*last_month, 1)
            ),
            **monthly,
        )
        for month, solde in soldes.items():
            # Le mois où deux mandats se suivent, l'élu garde le plus élevé des deux :
            # les heures prises avant l'élection l'ont été sur l'ancien mandat.
            deja = details.get(month)
            if deja is None or solde.available_hours >= deja.available_hours:
                details[month] = solde
    if until not in details:
        details.update(
            compute_rolling_balances(
                role="autre",
                reference_headcount=reference_headcount,
                monthly_hours_override=None,
                months=[until],
                **monthly,
            )
        )
    return details


def _elected_in_period(company_id: str, start: date, end: date) -> List[Any]:
    """Une ligne par élu dont un mandat couvre tout ou partie de la période."""
    from app.modules.cse.infrastructure.cse_service_impl import get_elected_members

    today = date.today()
    by_employee: Dict[str, Any] = {}
    for member in get_elected_members(company_id, active_only=False):
        member_start, member_end = _to_date(member.start_date), _to_date(member.end_date)
        if not member.is_active and member_end > today:
            continue
        if member_start <= end and member_end >= start:
            by_employee.setdefault(member.employee_id, member)
    return list(by_employee.values())


def get_delegation_config(company_id: str) -> DelegationConfigRead:
    config = fetch_delegation_config(company_id)
    headcount_fallback = count_active_employees(company_id)
    if not config:
        return DelegationConfigRead(
            id="",
            company_id=company_id,
            reference_headcount=headcount_fallback,
            reference_date=date.today(),
            is_configured=False,
            current_headcount=headcount_fallback,
            credit_titulaire=heures_mensuelles_legales(headcount_fallback),
        )
    return DelegationConfigRead(
        id=config["id"],
        company_id=company_id,
        reference_headcount=int(config["reference_headcount"]),
        reference_date=_to_date(config.get("reference_date")) or date.today(),
        is_configured=True,
        current_headcount=headcount_fallback,
        credit_titulaire=heures_mensuelles_legales(int(config["reference_headcount"])),
    )


def upsert_delegation_config(
    company_id: str, data: DelegationConfigUpdate, updated_by: str
) -> DelegationConfigRead:
    existing = fetch_delegation_config(company_id)
    headcount = data.reference_headcount
    if headcount is None and existing and not data.initialize_from_current_headcount:
        headcount = int(existing["reference_headcount"])
    if headcount is None:
        headcount = count_active_employees(company_id)
    # Sans date envoyée, la date déjà enregistrée est gardée : elle ne passe pas à
    # aujourd'hui en silence.
    ref_date = (
        data.reference_date
        or (_to_date(existing.get("reference_date")) if existing else None)
        or date.today()
    )
    upsert_delegation_config_row(
        company_id=company_id,
        reference_headcount=int(headcount),
        reference_date=ref_date,
        created_by=updated_by,
    )
    return get_delegation_config(company_id)


def get_delegation_credit(
    company_id: str, employee_id: str, year: int, month: int
) -> DelegationCreditRead:
    ref_headcount, ref_date = _resolve_reference_headcount(company_id)
    mandates = _mandates(company_id, employee_id)
    mandate = _mandate_for_month(mandates, (year, month))
    detail = _monthly_details(
        company_id, employee_id, mandates, ref_headcount, (year, month)
    )[(year, month)]

    return DelegationCreditRead(
        employee_id=employee_id,
        year=year,
        month=month,
        role=mandate["role"] if mandate else "autre",
        reference_headcount=ref_headcount,
        reference_date=ref_date,
        credit_base=detail.credit_base,
        reported_available=detail.reported_available,
        transfers_in=detail.transfers_in,
        transfers_out=detail.transfers_out,
        monthly_cap=detail.monthly_cap,
        available_hours=detail.available_hours,
        consumed_hours=detail.consumed_hours,
        exceptional_hours=detail.exceptional_hours,
        remaining_hours=detail.remaining_hours,
        overrun_hours=detail.overrun_hours,
        is_near_limit=detail.is_near_limit,
        is_over_limit=detail.is_over_limit,
        warnings=list(detail.warnings),
        quota_hours_per_month=detail.credit_base,
    )


def get_delegation_quota_computed(
    company_id: str, employee_id: str
) -> Optional[DelegationQuotaRead]:
    """Compatibilité : quota = crédit de base calculé (barème + rôle + override)."""
    today = date.today()
    credit = get_delegation_credit(company_id, employee_id, today.year, today.month)
    if credit.credit_base <= 0 and not _mandate_for_month(
        _mandates(company_id, employee_id), (today.year, today.month)
    ):
        return None
    config = fetch_delegation_config(company_id)
    return DelegationQuotaRead(
        id=config["id"] if config else employee_id,
        company_id=company_id,
        collective_agreement_id=None,
        quota_hours_per_month=credit.credit_base,
        notes=(
            f"Barème légal R. 2314-1 — effectif réf. {credit.reference_headcount}"
            if credit.reference_headcount
            else "Crédit calculé"
        ),
        collective_agreement_name=None,
        credit_base=credit.credit_base,
        monthly_cap=credit.monthly_cap,
        reference_headcount=credit.reference_headcount,
        role=credit.role,
    )


def get_delegation_summary_enriched(
    company_id: str, period_start: date, period_end: date
) -> List[DelegationSummary]:
    elected = _elected_in_period(company_id, period_start, period_end)
    summaries: List[DelegationSummary] = []
    ref_year, ref_month = period_end.year, period_end.month

    for member in elected:
        credit = get_delegation_credit(
            company_id, member.employee_id, ref_year, ref_month
        )
        hours = fetch_delegation_hours_raw(
            company_id, member.employee_id, period_start, period_end
        )
        exceptional = sum(
            float(h["duration_hours"])
            for h in hours
            if h.get("source") == "exceptionnelle"
        )
        consumed = sum(float(h["duration_hours"]) for h in hours) - exceptional
        summaries.append(
            DelegationSummary(
                employee_id=member.employee_id,
                first_name=member.first_name,
                last_name=member.last_name,
                nom_usage=member.nom_usage,
                quota_hours_per_month=credit.credit_base,
                consumed_hours=round(consumed, 2),
                exceptional_hours=round(exceptional, 2),
                remaining_hours=credit.remaining_hours,
                period_start=period_start,
                period_end=period_end,
                credit_base=credit.credit_base,
                reported_available=credit.reported_available,
                transfers_in=credit.transfers_in,
                transfers_out=credit.transfers_out,
                monthly_cap=credit.monthly_cap,
                available_hours=credit.available_hours,
                overrun_hours=credit.overrun_hours,
                is_near_limit=credit.is_near_limit,
                is_over_limit=credit.is_over_limit,
                role=credit.role,
            )
        )
    return summaries


def create_delegation_transfer(
    company_id: str, data: DelegationTransferCreate, created_by: str
) -> DelegationTransferRead:
    if data.from_employee_id == data.to_employee_id:
        raise DelegationValidationError(
            "Choisissez deux élus différents : un élu ne se cède pas d'heures à lui-même."
        )
    period = (data.period_year, data.period_month)
    if not _mandate_for_month(_mandates(company_id, data.to_employee_id), period):
        raise DelegationValidationError(
            "Les heures de délégation se partagent seulement entre élus du CSE dont "
            "le mandat est en cours ce mois-là."
        )
    ref_headcount, _ = _resolve_reference_headcount(company_id)

    from_credit = get_delegation_credit(
        company_id, data.from_employee_id, data.period_year, data.period_month
    )
    to_credit = get_delegation_credit(
        company_id, data.to_employee_id, data.period_year, data.period_month
    )
    ok, warnings = validate_transfer(
        from_role=from_credit.role,
        from_credit_base=from_credit.credit_base,
        from_month_transfers_out=from_credit.transfers_out,
        from_month_consumed=from_credit.consumed_hours,
        to_credit_base=to_credit.credit_base,
        titulaire_credit=heures_mensuelles_legales(ref_headcount),
        hours=data.hours,
        to_month_transfers_in=to_credit.transfers_in,
        employer_notified_at=data.employer_notified_at,
        usage_date=date(data.period_year, data.period_month, 1),
    )
    if not ok:
        raise DelegationValidationError(" ; ".join(warnings))

    row = insert_delegation_transfer(
        {
            "company_id": company_id,
            "period_year": data.period_year,
            "period_month": data.period_month,
            "from_employee_id": data.from_employee_id,
            "to_employee_id": data.to_employee_id,
            "hours": str(data.hours),
            "employer_notified_at": data.employer_notified_at.isoformat()
            if data.employer_notified_at
            else None,
            "created_by": created_by,
        }
    )
    return DelegationTransferRead(
        id=row["id"],
        company_id=company_id,
        period_year=data.period_year,
        period_month=data.period_month,
        from_employee_id=data.from_employee_id,
        to_employee_id=data.to_employee_id,
        hours=float(row["hours"]),
        employer_notified_at=data.employer_notified_at,
        warnings=warnings,
        created_at=datetime.fromisoformat(row["created_at"])
        if isinstance(row["created_at"], str)
        else row["created_at"],
    )


def list_delegation_transfers(
    company_id: str,
    employee_id: Optional[str] = None,
    period_year: Optional[int] = None,
    period_month: Optional[int] = None,
) -> List[DelegationTransferRead]:
    rows = fetch_delegation_transfers(company_id, employee_id)
    out: List[DelegationTransferRead] = []
    for row in rows:
        if period_year and int(row["period_year"]) != period_year:
            continue
        if period_month and int(row["period_month"]) != period_month:
            continue
        notified = row.get("employer_notified_at")
        out.append(
            DelegationTransferRead(
                id=row["id"],
                company_id=company_id,
                period_year=int(row["period_year"]),
                period_month=int(row["period_month"]),
                from_employee_id=str(row["from_employee_id"]),
                to_employee_id=str(row["to_employee_id"]),
                hours=float(row["hours"]),
                employer_notified_at=datetime.fromisoformat(notified).date()
                if notified
                else None,
                warnings=[],
                created_at=datetime.fromisoformat(row["created_at"])
                if isinstance(row["created_at"], str)
                else row["created_at"],
            )
        )
    return out


def get_annual_register(company_id: str, year: int) -> List[DelegationRegisterRow]:
    elected = _elected_in_period(company_id, date(year, 1, 1), date(year, 12, 31))
    ref_headcount, _ = _resolve_reference_headcount(company_id)
    today = date.today()
    # Les mois à venir n'ont encore ouvert aucun crédit : le registre s'arrête au
    # mois en cours.
    until = min((year, 12), (today.year, today.month))
    rows: List[DelegationRegisterRow] = []
    for member in elected:
        details = _monthly_details(
            company_id,
            member.employee_id,
            _mandates(company_id, member.employee_id),
            ref_headcount,
            until,
        )
        rows.append(
            DelegationRegisterRow(
                employee_id=member.employee_id,
                first_name=member.first_name,
                last_name=member.last_name,
                nom_usage=member.nom_usage,
                year=year,
                role=member.role,
                **annual_register_row(year, details),
            )
        )
    return rows


def delete_delegation_hour(
    company_id: str, hour_id: str, employee_id: Optional[str] = None
) -> None:
    """Supprime une saisie. ``employee_id`` limite l'élu à ses propres heures."""
    if not delete_delegation_hour_row(company_id, hour_id, employee_id):
        raise DelegationNotFoundError("Heure de délégation introuvable")


def delete_delegation_transfer(
    company_id: str, transfer_id: str, from_employee_id: Optional[str] = None
) -> None:
    """Supprime une répartition. ``from_employee_id`` limite l'élu à ce qu'il a cédé."""
    if not delete_delegation_transfer_row(company_id, transfer_id, from_employee_id):
        raise DelegationNotFoundError("Répartition d'heures introuvable")


def sync_payroll_entry_for_hour(
    company_id: str,
    employee_id: str,
    delegation_hour_id: str,
    usage_date: date,
    duration_hours: float,
    is_overrun: bool,
) -> None:
    """Impute une heure de délégation en paie (rubrique DELEGATION_CSE)."""
    insert_payroll_entry(
        {
            "company_id": company_id,
            "employee_id": employee_id,
            "delegation_hour_id": delegation_hour_id,
            "year": usage_date.year,
            "month": usage_date.month,
            "hours": str(duration_hours),
            "is_overrun": is_overrun,
            "rubrique_code": "DELEGATION_CSE",
        }
    )


def _phrase_hors_mandat(day: date, mandate: Optional[Dict[str, Any]]) -> str:
    if not mandate:
        return (
            "Cette personne n'a pas de mandat au CSE. Ajoutez-la d'abord dans "
            "l'onglet Élus."
        )
    return (
        f"Le {day:%d/%m/%Y} n'est pas dans son mandat (du "
        f"{mandate['start_date']:%d/%m/%Y} au {mandate['end_date']:%d/%m/%Y})."
    )


def _nombre(heures: float) -> str:
    return f"{heures:g}".replace(".", ",")


def _verifier_heures_du_jour(
    company_id: str, employee_id: str, day: date, duration_hours: float
) -> None:
    """Une journée n'a que 24 heures : au-delà, c'est une faute de frappe."""
    deja = sum(
        float(row.get("duration_hours") or 0)
        for row in fetch_delegation_hours_raw(company_id, employee_id, day, day)
    )
    if deja + duration_hours <= HEURES_PAR_JOUR:
        return
    suite = f" ({_nombre(deja)} h déjà saisies ce jour-là)" if deja else ""
    raise DelegationValidationError(
        f"{_nombre(duration_hours)} h le {day:%d/%m/%Y}{suite} : une journée n'a que "
        "24 heures. Vérifiez la durée, ou saisissez une ligne par jour."
    )


def enrich_delegation_hour_create(
    company_id: str, employee_id: str, data: DelegationHourCreate
) -> Dict[str, Any]:
    """Prépare l'insertion d'une heure avec source et détection dépassement."""
    mandates = _mandates(company_id, employee_id)
    if not any(m["start_date"] <= data.date <= m["end_date"] for m in mandates):
        # Hors mandat, l'heure n'apparaîtrait dans aucun compteur.
        raise DelegationValidationError(
            _phrase_hors_mandat(data.date, mandates[-1] if mandates else None)
        )
    _verifier_heures_du_jour(company_id, employee_id, data.date, data.duration_hours)
    credit = get_delegation_credit(
        company_id, employee_id, data.date.year, data.date.month
    )
    source = data.source or "propre"
    # Un dépassement reste un dépassement : il n'est jamais rangé de lui-même dans les
    # circonstances exceptionnelles, sinon le compteur le cacherait.
    is_overrun = source != "exceptionnelle" and (
        credit.consumed_hours + data.duration_hours > credit.available_hours
    )
    return {
        "source": source,
        "origin_month": data.origin_month.isoformat() if data.origin_month else None,
        "is_overrun": is_overrun,
    }


def create_delegation_request(
    company_id: str, data: DelegationRequestCreate, created_by: str
) -> DelegationRequestRead:
    from app.modules.cse.schemas import DelegationRequestRead

    employee_id = data.employee_id or created_by
    row = insert_delegation_request(
        {
            "company_id": company_id,
            "employee_id": employee_id,
            "planned_date": data.planned_date.isoformat(),
            "planned_hours": str(data.planned_hours),
            "reason": data.reason,
            "status": "planifie",
            "employer_notified_at": data.employer_notified_at.isoformat()
            if data.employer_notified_at
            else None,
            "created_by": created_by,
        }
    )
    return DelegationRequestRead(
        id=row["id"],
        company_id=company_id,
        employee_id=employee_id,
        planned_date=data.planned_date,
        planned_hours=float(row["planned_hours"]),
        reason=data.reason,
        status="planifie",
        employer_notified_at=data.employer_notified_at,
        created_at=datetime.fromisoformat(row["created_at"])
        if isinstance(row["created_at"], str)
        else row["created_at"],
    )


def update_delegation_request_status(
    company_id: str,
    request_id: str,
    data: DelegationRequestUpdate,
    employee_id: Optional[str] = None,
) -> DelegationRequestRead:
    """Met à jour un bon. ``employee_id`` limite l'élu à ses propres bons."""
    from app.modules.cse.schemas import DelegationRequestRead

    updates: Dict[str, Any] = {}
    if data.status is not None:
        updates["status"] = data.status
    if data.realized_hours is not None:
        updates["realized_hours"] = str(data.realized_hours)
    if data.delegation_hour_id is not None:
        updates["delegation_hour_id"] = data.delegation_hour_id
    row = update_delegation_request(company_id, request_id, updates, employee_id)
    if not row:
        raise DelegationNotFoundError("Bon de délégation introuvable")
    planned = row.get("planned_date")
    if isinstance(planned, str):
        planned = datetime.fromisoformat(planned).date()
    notified = row.get("employer_notified_at")
    return DelegationRequestRead(
        id=row["id"],
        company_id=company_id,
        employee_id=str(row["employee_id"]),
        planned_date=planned,
        planned_hours=float(row["planned_hours"]),
        reason=row["reason"],
        status=row["status"],
        realized_hours=float(row["realized_hours"])
        if row.get("realized_hours") is not None
        else None,
        employer_notified_at=datetime.fromisoformat(notified).date() if notified else None,
        delegation_hour_id=row.get("delegation_hour_id"),
        created_at=datetime.fromisoformat(row["created_at"])
        if isinstance(row["created_at"], str)
        else row["created_at"],
    )


def get_payroll_delegation_entries(
    company_id: str, year: int, month: int, employee_id: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Entrées paie heures de délégation pour un mois (rubrique DELEGATION_CSE)."""
    from app.modules.cse.infrastructure.delegation_queries import fetch_payroll_entries

    rows = fetch_payroll_entries(company_id, year, month, employee_id)
    return [
        {
            "employee_id": str(r["employee_id"]),
            "hours": float(r["hours"]),
            "is_overrun": bool(r.get("is_overrun", False)),
            "rubrique_code": r.get("rubrique_code", "DELEGATION_CSE"),
            "delegation_hour_id": r.get("delegation_hour_id"),
        }
        for r in rows
    ]


def list_delegation_requests(
    company_id: str, employee_id: Optional[str] = None
) -> List[DelegationRequestRead]:
    rows = fetch_delegation_requests(company_id, employee_id)
    out: List[DelegationRequestRead] = []
    for row in rows:
        planned = row.get("planned_date")
        if isinstance(planned, str):
            planned = datetime.fromisoformat(planned).date()
        notified = row.get("employer_notified_at")
        out.append(
            DelegationRequestRead(
                id=row["id"],
                company_id=company_id,
                employee_id=str(row["employee_id"]),
                planned_date=planned,
                planned_hours=float(row["planned_hours"]),
                reason=row["reason"],
                status=row["status"],
                realized_hours=float(row["realized_hours"])
                if row.get("realized_hours") is not None
                else None,
                employer_notified_at=datetime.fromisoformat(notified).date()
                if notified
                else None,
                delegation_hour_id=row.get("delegation_hour_id"),
                created_at=datetime.fromisoformat(row["created_at"])
                if isinstance(row["created_at"], str)
                else row["created_at"],
            )
        )
    return out
