"""Requêtes paie liées aux prêts employeur."""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Dict, List, Optional

from app.core.database import supabase
from app.modules.employee_loans.domain.constants import DEFAULT_LEGAL_INTEREST_RATE
from app.modules.employee_loans.domain.rules import (
    capital_du_au_debut_du_mois,
    compute_interest_benefit_in_kind,
)
from app.modules.employee_loans.infrastructure.queries import (
    TABLE_EMPLOYEE_LOAN_INSTALLMENTS,
    TABLE_EMPLOYEE_LOAN_REPAYMENTS,
    TABLE_EMPLOYEE_LOANS,
)
from app.modules.payroll.engine.baremes_loader import PREFIXE_BAREMES_FIGES
from app.modules.payroll.engine.lectures import lire_ou_arreter


def _bareme_actif(cle: str) -> Dict[str, Any]:
    """La version active d'un barème commun à toutes les sociétés, {} sans ligne.

    Les versions d'avant restent en base, désactivées : sans ce filtre, la
    première mise à jour du taux arrêtait le bulletin de chaque salarié."""
    res = lire_ou_arreter(
        lambda: (
            supabase.table("payroll_config")
            .select("config_data")
            .eq("config_key", cle)
            .eq("is_active", True)
            .is_("company_id", "null")
            .maybe_single()
            .execute()
        ),
        "Le taux de l'intérêt légal n'a pas pu être lu",
    )
    return (res.data.get("config_data") or {}) if res and res.data else {}


def get_legal_interest_rate(annee: Optional[int] = None) -> Decimal:
    """Taux d'intérêt légal annuel depuis payroll_config.

    Sans ligne en base, le taux par défaut. Une lecture ratée n'est pas une
    ligne absente : relue, puis `LectureIndispensable` (l'avantage en nature
    du prêt ne se calcule pas sur un taux supposé).

    `annee` : celle du bulletin. Un mois d'une année passée prend le taux figé
    avec les barèmes de cette année (`scripts/figer_baremes.py`), s'il y est.
    """
    bareme = _bareme_actif("taux_interet_legal")
    semestre = str(bareme.get("semestre") or "")[:4]  # « 2027-S1 »
    if annee is not None and semestre.isdigit() and int(semestre) > annee:
        bareme = _bareme_actif(f"{PREFIXE_BAREMES_FIGES}{annee}").get("taux_interet_legal") or bareme
    rate = bareme.get("taux_annuel")
    return DEFAULT_LEGAL_INTEREST_RATE if rate is None else Decimal(str(rate))


def get_active_loans_for_employee(employee_id: str) -> List[Dict[str, Any]]:
    res = (
        supabase.table(TABLE_EMPLOYEE_LOANS)
        .select("*")
        .eq("employee_id", employee_id)
        .eq("status", "active")
        .execute()
    )
    return res.data or []


def get_suspended_loans_with_pending_installment(
    employee_id: str, year: int, month: int
) -> List[Dict[str, Any]]:
    """Prêts suspendus avec échéance pending sur la période (à passer en skipped)."""
    res = (
        supabase.table(TABLE_EMPLOYEE_LOANS)
        .select("*")
        .eq("employee_id", employee_id)
        .eq("status", "suspended")
        .execute()
    )
    loans = res.data or []
    due: List[Dict[str, Any]] = []
    for loan in loans:
        inst = (
            supabase.table(TABLE_EMPLOYEE_LOAN_INSTALLMENTS)
            .select("*")
            .eq("loan_id", loan["id"])
            .eq("year", year)
            .eq("month", month)
            .maybe_single()
            .execute()
        )
        installment = inst.data if inst and inst.data else None
        if installment and installment.get("status") in ("pending", "partial"):
            due.append({**loan, "installment": installment})
    return due


def get_unsettled_installments_for_payroll(
    employee_id: str, payslip_year: int, payslip_month: int
) -> List[Dict[str, Any]]:
    """
    Pour chaque prêt actif : plus ancienne échéance non soldée (pending/partial),
    collectible si sa période <= période bulletin.
    """
    from app.modules.employee_loans.domain.rules import is_installment_collectible

    loans = get_active_loans_for_employee(employee_id)
    due: List[Dict[str, Any]] = []
    for loan in loans:
        inst_res = (
            supabase.table(TABLE_EMPLOYEE_LOAN_INSTALLMENTS)
            .select("*")
            .eq("loan_id", loan["id"])
            .in_("status", ["pending", "partial"])
            .order("installment_number")
            .limit(1)
            .execute()
        )
        rows = inst_res.data or []
        if not rows:
            continue
        installment = rows[0]
        if not is_installment_collectible(
            installment["year"],
            installment["month"],
            payslip_year,
            payslip_month,
        ):
            continue
        due.append({**loan, "installment": installment})
    return due


def get_loans_due_for_period(
    employee_id: str, year: int, month: int
) -> List[Dict[str, Any]]:
    """Deprecated: préférer get_unsettled_installments_for_payroll."""
    return get_unsettled_installments_for_payroll(employee_id, year, month)


#: Prêts versés au salarié : un brouillon ou un prêt annulé ne l'a jamais été.
STATUTS_PRET_VERSE = ("active", "suspended", "repaid", "defaulted")


def get_loans_for_benefit_in_kind(employee_id: str) -> List[Dict[str, Any]]:
    res = (
        supabase.table(TABLE_EMPLOYEE_LOANS)
        .select("id, principal_amount, annual_interest_rate, start_date, status")
        .eq("employee_id", employee_id)
        .in_("status", list(STATUTS_PRET_VERSE))
        .execute()
    )
    return res.data or []


def get_capital_repayments(loan_ids: List[str]) -> List[Dict[str, Any]]:
    """Capital remboursé, par prêt et par mois (bulletins et remboursements anticipés)."""
    if not loan_ids:
        return []
    res = (
        supabase.table(TABLE_EMPLOYEE_LOAN_REPAYMENTS)
        .select("loan_id, year, month, capital_amount")
        .in_("loan_id", loan_ids)
        .execute()
    )
    return res.data or []


def compute_total_loan_benefit_in_kind(
    employee_id: str, year: int, month: int
) -> float:
    """Somme des avantages en nature (intérêts) des prêts, pour le mois du bulletin.

    Un prêt ne compte qu'à partir du mois de son premier versement, sur le
    capital restant dû au début du mois du bulletin — jamais sur celui du jour
    de la génération (septembre recevait l'avantage d'un prêt du 01/10).
    """
    loans = lire_ou_arreter(
        lambda: get_loans_for_benefit_in_kind(employee_id),
        "Les prêts du salarié n'ont pas pu être lus",
    )
    if not loans:
        # Sans prêt, rien à lire de plus : le taux légal ne servirait à rien.
        return 0.0
    legal_rate = get_legal_interest_rate(year)
    repayments = lire_ou_arreter(
        lambda: get_capital_repayments([str(loan["id"]) for loan in loans]),
        "Les remboursements des prêts du salarié n'ont pas pu être lus",
    )
    total = Decimal("0")
    for loan in loans:
        capital = capital_du_au_debut_du_mois(
            loan,
            [r for r in repayments if str(r.get("loan_id")) == str(loan["id"])],
            year,
            month,
        )
        actual_rate = Decimal(str(loan.get("annual_interest_rate", 0)))
        total += compute_interest_benefit_in_kind(capital, legal_rate, actual_rate)
    return float(total)


def get_employee_outstanding_loans(employee_id: str) -> Dict[str, Any]:
    res = (
        supabase.table(TABLE_EMPLOYEE_LOANS)
        .select("*, employee:employees(id, first_name, last_name)")
        .eq("employee_id", employee_id)
        .in_("status", ["active", "suspended"])
        .execute()
    )
    loans = res.data or []
    total = sum(float(loan.get("remaining_capital") or 0) for loan in loans)
    return {
        "employee_id": employee_id,
        "total_remaining_capital": round(total, 2),
        "active_loans_count": len(loans),
        "outstanding_loans_count": len(loans),
        "loans": loans,
    }
