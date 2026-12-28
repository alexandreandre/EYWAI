"""Règles métier CET — logique pure."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence


HOURS_PER_REST_DAY_DEFAULT = 7.0
OUVRES_TO_OUVRABLES_DEFAULT = 1.2

CP_COMMIT_STATUSES = ("pending", "validated", "applied_payroll")
CET_BALANCE_STATUSES = ("validated", "applied_payroll")


@dataclass(frozen=True)
class CetMovementRow:
    movement_type: str
    hours: float
    status: str
    days: float = 0.0
    year: int = 0


@dataclass(frozen=True)
class CetSettingsSnapshot:
    allow_deposit_hs: bool = True
    allow_deposit_cp: bool = False
    max_cp_days_per_year: float | None = None
    max_account_balance_days: float | None = None
    cp_unit: str = "ouvrables"
    ouvres_to_ouvrables_ratio: float = OUVRES_TO_OUVRABLES_DEFAULT
    hours_per_rest_day: float = HOURS_PER_REST_DAY_DEFAULT


def ouvrables_to_ouvres(ouvrables: float, ratio: float = OUVRES_TO_OUVRABLES_DEFAULT) -> float:
    if ratio <= 0:
        return 0.0
    return round(float(ouvrables) / ratio, 2)


def ouvres_to_ouvrables(ouvres: float, ratio: float = OUVRES_TO_OUVRABLES_DEFAULT) -> float:
    return round(float(ouvres) * ratio, 2)


def convert_cp_days_between_units(
    days: float,
    from_unit: str,
    to_unit: str,
    ratio: float = OUVRES_TO_OUVRABLES_DEFAULT,
) -> float:
    if from_unit == to_unit:
        return round(float(days), 2)
    if from_unit == "ouvres" and to_unit == "ouvrables":
        return ouvres_to_ouvrables(days, ratio)
    if from_unit == "ouvrables" and to_unit == "ouvres":
        return ouvrables_to_ouvres(days, ratio)
    return round(float(days), 2)


def heures_d_un_ajustement(hours: float, days: float, hours_per_rest_day: float) -> float:
    """Un ajustement se saisit en heures ou en jours ; les jours l'emportent, comme
    dans l'historique (`movement_balance_delta_days`). Avant le 28/12, un ajustement
    en jours s'affichait dans l'historique sans changer le solde."""
    return float(days) * hours_per_rest_day if days else float(hours)


def compute_cet_balance_hours(
    movements: Sequence[CetMovementRow],
    *,
    hours_per_rest_day: float = HOURS_PER_REST_DAY_DEFAULT,
) -> float:
    """Solde CET en heures (HS + CP convertis en heures)."""
    balance = 0.0
    for m in movements:
        if m.status not in CET_BALANCE_STATUSES:
            continue
        if m.movement_type == "deposit_hs":
            balance += float(m.hours)
        elif m.movement_type == "deposit_cp":
            balance += float(m.days) * hours_per_rest_day
        elif m.movement_type == "withdraw_rest":
            balance -= abs(float(m.hours))
        elif m.movement_type == "adjustment":
            balance += heures_d_un_ajustement(m.hours, m.days, hours_per_rest_day)
    return round(max(0.0, balance), 2)


def etat_du_compte_au_mois(
    movements: Sequence[dict],
    annee: int,
    mois: int,
    *,
    hours_per_rest_day: float = HOURS_PER_REST_DAY_DEFAULT,
) -> dict[str, float] | None:
    """Ce que le bulletin imprime (accord CET Mont Blanc), en heures, en cumul au
    dernier jour du mois : dépôts, repos pris, solde. None si le salarié n'a aucun
    mouvement validé à cette date : le compteur ne s'imprime pas à vide."""
    acquis = pris = 0.0
    aucun = True
    for m in movements:
        if str(m.get("status") or "") not in CET_BALANCE_STATUSES:
            continue
        if (int(m.get("year") or 0), int(m.get("month") or 0)) > (annee, mois):
            continue
        aucun = False
        type_mouvement = str(m.get("movement_type") or "")
        heures = float(m.get("hours") or 0.0)
        if type_mouvement == "deposit_hs":
            acquis += heures
        elif type_mouvement == "deposit_cp":
            acquis += float(m.get("days") or 0.0) * hours_per_rest_day
        elif type_mouvement == "withdraw_rest":
            pris += abs(heures)
        elif type_mouvement == "adjustment":
            heures = heures_d_un_ajustement(
                heures, float(m.get("days") or 0.0), hours_per_rest_day
            )
            if heures >= 0:
                acquis += heures
            else:
                pris += abs(heures)
    if aucun:
        return None
    return {
        "acquis": round(acquis, 2),
        "pris": round(pris, 2),
        "solde": round(max(0.0, acquis - pris), 2),
    }


def ecart_pour_atteindre_le_solde(
    movements: Sequence[dict],
    annee: int,
    mois: int,
    solde_voulu_heures: float,
    *,
    hours_per_rest_day: float = HOURS_PER_REST_DAY_DEFAULT,
) -> float:
    """Heures à ajouter (ou retirer) pour que le solde à la fin du mois soit celui
    que la RH saisit. Les mouvements des mois suivants restent en plus."""
    etat = etat_du_compte_au_mois(
        movements, annee, mois, hours_per_rest_day=hours_per_rest_day
    ) or {"acquis": 0.0, "pris": 0.0}
    return round(solde_voulu_heures - (etat["acquis"] - etat["pris"]), 2)


def compute_cet_balance_days(
    movements: Sequence[CetMovementRow],
    *,
    hours_per_rest_day: float = HOURS_PER_REST_DAY_DEFAULT,
) -> float:
    """Solde CET en jours équivalents."""
    hours = compute_cet_balance_hours(movements, hours_per_rest_day=hours_per_rest_day)
    if hours_per_rest_day <= 0:
        return 0.0
    return round(hours / hours_per_rest_day, 2)


def compute_cp_transferred_days_year(
    movements: Sequence[CetMovementRow],
    year: int,
) -> float:
    """Jours CP engagés sur l'année (pending + validés + appliqués paie)."""
    total = 0.0
    for m in movements:
        if m.movement_type != "deposit_cp":
            continue
        if m.year != year:
            continue
        if m.status not in CP_COMMIT_STATUSES:
            continue
        total += float(m.days)
    return round(total, 2)


def remaining_cp_transfer_quota(
    max_cp_days_per_year: float | None,
    transferred_days: float,
) -> float | None:
    """Reste transférable ; None = pas de plafond."""
    if max_cp_days_per_year is None:
        return None
    return round(max(0.0, float(max_cp_days_per_year) - transferred_days), 2)


def compute_cp_days_committed_for_absences(
    movements: Sequence[CetMovementRow],
    year: int,
    *,
    cp_debit_timing: str,
) -> float:
    """
    Jours CP à compter dans le solde CP disponible (absences).
    on_validation : pending + validated + applied_payroll
    on_payroll : seulement applied_payroll (validated en attente de paie)
    """
    total = 0.0
    for m in movements:
        if m.movement_type != "deposit_cp" or m.year != year:
            continue
        if m.status == "rejected":
            continue
        if cp_debit_timing == "on_payroll":
            if m.status != "applied_payroll":
                continue
        else:
            if m.status not in CP_COMMIT_STATUSES:
                continue
        total += float(m.days)
    return round(total, 2)


def compute_spareable_overtime_hours(
    overtime_hours_month: float,
    movements: Sequence[CetMovementRow],
) -> float:
    committed = sum(
        float(m.hours)
        for m in movements
        if m.movement_type == "deposit_hs"
        and m.status in CP_COMMIT_STATUSES
    )
    return round(max(0.0, overtime_hours_month - committed), 2)


def validate_deposit_hours(hours: float, spareable: float) -> None:
    if hours <= 0:
        raise ValueError("Le nombre d'heures à épargner doit être strictement positif.")
    if hours > spareable + 0.001:
        raise ValueError(
            f"Heures sup épargables insuffisantes : {spareable:.2f} h disponible(s), "
            f"{hours:.2f} h demandée(s)."
        )


def validate_deposit_cp(
    days: float,
    *,
    quota_remaining: float | None,
    cp_balance_available: float,
) -> None:
    if days <= 0:
        raise ValueError("Le nombre de jours à transférer doit être strictement positif.")
    if quota_remaining is not None and days > quota_remaining + 0.001:
        raise ValueError(
            f"Plafond annuel CET dépassé : il reste {quota_remaining:.2f} j "
            f"transférable(s), {days:.2f} j demandé(s)."
        )
    if days > cp_balance_available + 0.001:
        raise ValueError(
            f"Solde congés payés insuffisant : {cp_balance_available:.2f} j disponible(s), "
            f"{days:.2f} j demandé(s)."
        )


def validate_withdraw_hours(hours: float, balance: float) -> None:
    if hours <= 0:
        raise ValueError("Le nombre d'heures à retirer doit être strictement positif.")
    if hours > balance + 0.001:
        raise ValueError(
            f"Solde CET insuffisant : {balance:.2f} h disponible(s), "
            f"{hours:.2f} h demandée(s)."
        )


def validate_account_balance_cap(
    additional_days: float,
    current_balance_days: float,
    max_account_balance_days: float | None,
) -> None:
    if max_account_balance_days is None:
        return
    projected = current_balance_days + additional_days
    if projected > float(max_account_balance_days) + 0.001:
        raise ValueError(
            f"Plafond du compte CET dépassé : maximum {max_account_balance_days:.2f} j, "
            f"solde après opération {projected:.2f} j."
        )


def hours_to_rest_days(hours: float, hours_per_rest_day: float) -> float:
    if hours_per_rest_day <= 0:
        return 0.0
    return round(hours / hours_per_rest_day, 2)


def validate_request_deadline(today_day: int, deadline_day_of_month: int | None) -> None:
    """Bloque la création après le jour limite du mois (paramètre accord)."""
    if deadline_day_of_month is None:
        return
    if today_day > deadline_day_of_month:
        raise ValueError(
            f"Date limite de demande CET dépassée : les demandes doivent être "
            f"soumises avant le {deadline_day_of_month} du mois."
        )


def resolve_initial_workflow(
    validation_mode: str,
    *,
    has_manager: bool,
) -> tuple[str, str]:
    """
    Retourne (status, workflow_step) à la création d'un mouvement.
    """
    if validation_mode == "auto":
        return "validated", "approved_rh"
    if validation_mode in ("manager", "manager_then_rh") and has_manager:
        return "pending", "pending_manager"
    return "pending", "pending"


def movement_balance_delta_days(
    movement_type: str,
    hours: float,
    days: float,
    *,
    hours_per_rest_day: float,
) -> float:
    """Variation du solde en jours équivalents pour un mouvement validé."""
    if movement_type == "deposit_hs":
        return hours / hours_per_rest_day if hours_per_rest_day > 0 else 0.0
    if movement_type == "deposit_cp":
        return float(days)
    if movement_type == "withdraw_rest":
        return -abs(float(hours)) / hours_per_rest_day if hours_per_rest_day > 0 else 0.0
    if movement_type == "adjustment":
        if days:
            return float(days)
        return float(hours) / hours_per_rest_day if hours_per_rest_day > 0 else 0.0
    return 0.0


def compute_running_balance_days(
    movements: Sequence[CetMovementRow],
    *,
    hours_per_rest_day: float = HOURS_PER_REST_DAY_DEFAULT,
) -> list[float]:
    """Soldes cumulés après chaque mouvement (ordre chronologique ascendant attendu)."""
    balance = 0.0
    out: list[float] = []
    for m in movements:
        if m.status not in CET_BALANCE_STATUSES:
            out.append(round(balance, 2))
            continue
        balance += movement_balance_delta_days(
            m.movement_type,
            m.hours,
            m.days,
            hours_per_rest_day=hours_per_rest_day,
        )
        balance = max(0.0, balance)
        out.append(round(balance, 2))
    return out
