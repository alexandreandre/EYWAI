# app/modules/cse/domain/delegation.py
"""
Calcul pur des heures de délégation CSE — art. R. 2314-1, R. 2315-5 et R. 2315-6.
Sans I/O : testable unitairement.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Literal, Optional, Sequence, Tuple

from app.modules.cse.domain.delegation_bareme import (
    EMPLOYER_NOTICE_DAYS,
    PLAFOND_MULTIPLIER,
    REPORT_WINDOW_MONTHS,
    TITULAIRE_ROLES,
    ZERO_CREDIT_ROLES,
    heures_mensuelles_legales,
)

DelegationHourSource = Literal["propre", "reportee", "mutualisee", "exceptionnelle"]


@dataclass(frozen=True)
class DelegationHourRecord:
    """Heure consommée (vue domaine)."""

    usage_date: date
    duration_hours: float
    source: DelegationHourSource = "propre"
    origin_month: Optional[date] = None


@dataclass(frozen=True)
class DelegationTransferRecord:
    """Mutualisation entre élus (vue domaine)."""

    period_year: int
    period_month: int
    from_employee_id: str
    to_employee_id: str
    hours: float
    employer_notified_at: Optional[date] = None


@dataclass(frozen=True)
class DelegationRequestRecord:
    """Bon de délégation prévu (L4)."""

    planned_date: date
    planned_hours: float
    status: Literal["planifie", "realise", "annule"] = "planifie"
    realized_hours: Optional[float] = None


@dataclass
class MonthlyBalanceInput:
    """Données d'entrée pour le calcul d'un mois.

    ``consumed_hours`` : heures prises sur le crédit. ``exceptional_hours`` : heures
    prises en plus du crédit pour des circonstances exceptionnelles (R. 2314-1),
    comptées à part. ``prior_monthly_unused`` : ce qui reste du crédit propre de
    chaque mois passé, sans les reports déjà reçus par ce mois.
    """

    year: int
    month: int
    role: str
    reference_headcount: int
    monthly_hours_override: Optional[float] = None
    consumed_hours: float = 0.0
    exceptional_hours: float = 0.0
    transfers_in: float = 0.0
    transfers_out: float = 0.0
    prior_monthly_unused: Dict[Tuple[int, int], float] = field(default_factory=dict)


@dataclass(frozen=True)
class MonthlyCreditDetail:
    """Détail du crédit et solde pour un mois donné."""

    year: int
    month: int
    credit_base: float
    reported_available: float
    transfers_in: float
    transfers_out: float
    monthly_cap: float
    available_hours: float
    consumed_hours: float
    remaining_hours: float
    overrun_hours: float
    is_near_limit: bool
    is_over_limit: bool
    warnings: Tuple[str, ...] = ()
    exceptional_hours: float = 0.0
    reported_used: float = 0.0
    own_unused: float = 0.0


def credit_base(
    role: str,
    reference_headcount: int,
    monthly_hours_override: Optional[float] = None,
) -> float:
    """
    Crédit mensuel de base d'un élu.
    Override prioritaire ; sinon barème légal pour titulaires ; 0 pour suppléants.
    """
    if monthly_hours_override is not None:
        return float(monthly_hours_override)
    role_norm = (role or "").strip().lower()
    if role_norm in TITULAIRE_ROLES:
        return heures_mensuelles_legales(reference_headcount)
    if role_norm in ZERO_CREDIT_ROLES:
        return 0.0
    return 0.0


def monthly_cap(credit_base_hours: float, titulaire_credit_hours: float = 0.0) -> float:
    """
    Plafond du mois : 1,5 fois le crédit de l'élu (R. 2315-5). L'élu sans crédit
    propre (suppléant) qui reçoit des heures est plafonné à 1,5 fois le crédit
    d'un titulaire (R. 2315-6).
    """
    base = credit_base_hours if credit_base_hours > 0 else titulaire_credit_hours
    return round(base * PLAFOND_MULTIPLIER, 2)


def _month_key(year: int, month: int) -> Tuple[int, int]:
    return (year, month)


def _prior_month(year: int, month: int) -> Tuple[int, int]:
    if month == 1:
        return (year - 1, 12)
    return (year, month - 1)


def _months_in_report_window(ref_year: int, ref_month: int) -> List[Tuple[int, int]]:
    """12 mois glissants précédant ref_month (exclus le mois ref)."""
    months: List[Tuple[int, int]] = []
    y, m = ref_year, ref_month
    for _ in range(REPORT_WINDOW_MONTHS):
        y, m = _prior_month(y, m)
        months.append((y, m))
    return months


def reported_available(
    ref_year: int,
    ref_month: int,
    prior_monthly_unused: Dict[Tuple[int, int], float],
) -> float:
    """Crédit propre non utilisé des 12 mois précédents (R. 2315-5)."""
    total = sum(
        max(0.0, prior_monthly_unused.get(key, 0.0))
        for key in _months_in_report_window(ref_year, ref_month)
    )
    return round(total, 2)


def compute_monthly_balance(inp: MonthlyBalanceInput) -> MonthlyCreditDetail:
    """
    Calcule le détail crédit/solde pour un mois.

    Les heures prises s'imputent d'abord sur les heures reçues d'un autre élu
    (elles ne valent que pour le mois), puis sur le crédit du mois, puis sur le
    report.
    """
    base = credit_base(inp.role, inp.reference_headcount, inp.monthly_hours_override)
    cap = monthly_cap(base, heures_mensuelles_legales(inp.reference_headcount))
    rep = reported_available(inp.year, inp.month, inp.prior_monthly_unused)
    tin = inp.transfers_in
    tout = inp.transfers_out
    own = max(0.0, base - tout)

    raw_available = own + rep + tin
    available = round(min(raw_available, cap) if cap > 0 else raw_available, 2)
    consumed = round(inp.consumed_hours, 2)
    remaining = round(max(0.0, available - consumed), 2)
    overrun = round(max(0.0, consumed - available), 2)

    imputable = min(consumed, available)
    after_received = max(0.0, imputable - tin)
    own_used = min(after_received, own)
    reported_used = round(min(after_received - own_used, rep), 2)

    warnings: List[str] = []
    if overrun > 0:
        warnings.append(
            f"{_heures(overrun)} de plus que le crédit du mois. Au-delà du crédit, "
            "seules des circonstances exceptionnelles justifient des heures."
        )
    is_near = overrun == 0 and available > 0 and consumed >= available * 0.8
    if is_near:
        warnings.append(f"Il reste {_heures(remaining)} ce mois-ci.")

    return MonthlyCreditDetail(
        year=inp.year,
        month=inp.month,
        credit_base=base,
        reported_available=rep,
        transfers_in=round(tin, 2),
        transfers_out=round(tout, 2),
        monthly_cap=cap,
        available_hours=available,
        consumed_hours=consumed,
        remaining_hours=remaining,
        overrun_hours=overrun,
        is_near_limit=is_near,
        is_over_limit=overrun > 0,
        warnings=tuple(warnings),
        exceptional_hours=round(inp.exceptional_hours, 2),
        reported_used=reported_used,
        own_unused=round(own - own_used, 2),
    )


def _heures(valeur: float) -> str:
    """« 2,5 h », « 10 h »."""
    return f"{valeur:g}".replace(".", ",") + " h"


def _consume_oldest_first(
    unused: Dict[Tuple[int, int], float], year: int, month: int, hours: float
) -> None:
    """Retire des reliquats les heures reportées utilisées, le plus ancien d'abord."""
    for key in reversed(_months_in_report_window(year, month)):
        if hours <= 0:
            return
        taken = min(hours, unused.get(key, 0.0))
        if taken > 0:
            unused[key] = round(unused[key] - taken, 2)
            hours = round(hours - taken, 2)


def compute_rolling_balances(
    role: str,
    reference_headcount: int,
    monthly_hours_override: Optional[float],
    monthly_consumed: Dict[Tuple[int, int], float],
    monthly_transfers_in: Dict[Tuple[int, int], float],
    monthly_transfers_out: Dict[Tuple[int, int], float],
    months: Sequence[Tuple[int, int]],
    monthly_exceptional: Optional[Dict[Tuple[int, int], float]] = None,
) -> Dict[Tuple[int, int], MonthlyCreditDetail]:
    """
    Calcule les soldes des mois d'un mandat (ordre chronologique).

    Chaque mois ne laisse en report que son propre crédit non utilisé : le report
    reçu n'est pas reporté une deuxième fois.
    """
    exceptional = monthly_exceptional or {}
    unused: Dict[Tuple[int, int], float] = {}
    results: Dict[Tuple[int, int], MonthlyCreditDetail] = {}

    for year, month in sorted(months):
        key = _month_key(year, month)
        detail = compute_monthly_balance(
            MonthlyBalanceInput(
                year=year,
                month=month,
                role=role,
                reference_headcount=reference_headcount,
                monthly_hours_override=monthly_hours_override,
                consumed_hours=monthly_consumed.get(key, 0.0),
                exceptional_hours=exceptional.get(key, 0.0),
                transfers_in=monthly_transfers_in.get(key, 0.0),
                transfers_out=monthly_transfers_out.get(key, 0.0),
                prior_monthly_unused=unused,
            )
        )
        results[key] = detail
        _consume_oldest_first(unused, year, month, detail.reported_used)
        unused[key] = detail.own_unused

    return results


def validate_transfer(
    from_role: str,
    from_credit_base: float,
    from_month_transfers_out: float,
    from_month_consumed: float,
    to_credit_base: float,
    titulaire_credit: float,
    hours: float,
    to_month_transfers_in: float,
    employer_notified_at: Optional[date],
    usage_date: date,
) -> Tuple[bool, List[str]]:
    """
    Valide une répartition d'heures entre élus (R. 2315-6). Retourne (ok, messages).

    Refuse seulement ce qui n'existe pas : un cédant sans crédit, ou plus d'heures
    que son crédit du mois. Le reste avertit.
    """
    warnings: List[str] = []
    from_role_norm = (from_role or "").strip().lower()
    if from_role_norm not in TITULAIRE_ROLES:
        return False, ["Seul un titulaire peut céder des heures de délégation."]
    if hours <= 0:
        return False, ["Le nombre d'heures doit être strictement positif."]
    left_to_give = round(max(0.0, from_credit_base - from_month_transfers_out), 2)
    if hours > left_to_give:
        return False, [
            f"Cet élu peut encore céder {_heures(left_to_give)} pour ce mois : "
            "seul le crédit du mois se partage."
        ]
    if from_month_consumed > left_to_give - hours:
        warnings.append(
            "Cet élu a déjà pris des heures ce mois-ci : vérifiez son compteur."
        )
    to_cap = monthly_cap(to_credit_base, titulaire_credit)
    if to_credit_base + to_month_transfers_in + hours > to_cap:
        warnings.append(
            f"Un élu ne peut pas disposer de plus de {_heures(to_cap)} dans le mois : "
            "les heures au-delà ne pourront pas être prises."
        )
    if employer_notified_at is None:
        warnings.append(
            "L'employeur doit être informé par écrit au moins "
            f"{EMPLOYER_NOTICE_DAYS} jours avant l'utilisation des heures."
        )
    elif (usage_date - employer_notified_at).days < EMPLOYER_NOTICE_DAYS:
        warnings.append(
            "Les heures reçues peuvent être prises à partir du "
            f"{(employer_notified_at + timedelta(days=EMPLOYER_NOTICE_DAYS)):%d/%m/%Y} "
            f"({EMPLOYER_NOTICE_DAYS} jours après l'information de l'employeur)."
        )
    return True, warnings


def aggregate_hours_by_month(
    hours: Sequence[DelegationHourRecord],
) -> Dict[Tuple[int, int], float]:
    """Heures prises sur le crédit par (année, mois), hors circonstances exceptionnelles."""
    return _sum_by_month([h for h in hours if h.source != "exceptionnelle"])


def aggregate_exceptional_by_month(
    hours: Sequence[DelegationHourRecord],
) -> Dict[Tuple[int, int], float]:
    """Heures prises en plus du crédit (circonstances exceptionnelles) par (année, mois)."""
    return _sum_by_month([h for h in hours if h.source == "exceptionnelle"])


def _sum_by_month(
    hours: Sequence[DelegationHourRecord],
) -> Dict[Tuple[int, int], float]:
    out: Dict[Tuple[int, int], float] = {}
    for h in hours:
        key = (h.usage_date.year, h.usage_date.month)
        out[key] = out.get(key, 0.0) + h.duration_hours
    return out


def aggregate_transfers_by_month(
    transfers: Sequence[DelegationTransferRecord],
    direction: Literal["in", "out"],
    employee_id: str,
) -> Dict[Tuple[int, int], float]:
    """Agrège les mutualisations entrantes ou sortantes par mois."""
    out: Dict[Tuple[int, int], float] = {}
    for t in transfers:
        key = (t.period_year, t.period_month)
        if direction == "in" and t.to_employee_id == employee_id:
            out[key] = out.get(key, 0.0) + t.hours
        elif direction == "out" and t.from_employee_id == employee_id:
            out[key] = out.get(key, 0.0) + t.hours
    return out


def annual_register_row(
    year: int,
    monthly_details: Dict[Tuple[int, int], MonthlyCreditDetail],
) -> Dict[str, float]:
    """Ligne de registre annuel pour un élu."""
    year_details = [d for (y, _), d in sorted(monthly_details.items()) if y == year]
    return {
        "theoretical_credit": round(sum(d.credit_base for d in year_details), 2),
        "consumed": round(sum(d.consumed_hours for d in year_details), 2),
        "exceptional": round(sum(d.exceptional_hours for d in year_details), 2),
        "reported_used": round(sum(d.reported_used for d in year_details), 2),
        "mutualised_received": round(sum(d.transfers_in for d in year_details), 2),
        "mutualised_given": round(sum(d.transfers_out for d in year_details), 2),
        "overrun": round(sum(d.overrun_hours for d in year_details), 2),
        "remaining_end_year": round(
            year_details[-1].remaining_hours if year_details else 0.0, 2
        ),
    }
