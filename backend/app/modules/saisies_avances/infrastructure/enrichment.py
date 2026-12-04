"""
Écritures et lectures liées à l'enrichissement bulletin (saisies / avances).

Historique : salary_seizure_deductions, salary_advance_repayments.
Utilisé par application.service.enrich_payslip. Comportement identique au legacy
services.saisies_avances_integration pour les écritures et vérifications d'existence.
"""

from typing import Any, Dict, Optional

from app.core.database import supabase
from app.modules.saisies_avances.domain.rules import (
    CLE_RECALCUL_EN_ATTENTE,
    bulletin_importe,
    brouillons_calcules,
)


def get_existing_deduction(
    seizure_id: str, payslip_id: str
) -> Optional[Dict[str, Any]]:
    """Vérifie si une déduction pour cette saisie et ce bulletin existe déjà."""
    r = (
        supabase.table("salary_seizure_deductions")
        .select("id")
        .eq("seizure_id", seizure_id)
        .eq("payslip_id", payslip_id)
        .maybe_single()
        .execute()
    )
    # maybe_single() rend None sans ligne : ne pas lire .data dessus.
    return r.data if r and r.data else None


def get_existing_repayment(
    advance_id: str, payslip_id: str
) -> Optional[Dict[str, Any]]:
    """Récupère le remboursement déjà enregistré pour cette avance et ce bulletin."""
    r = (
        supabase.table("salary_advance_repayments")
        .select("id, repayment_amount, remaining_after")
        .eq("advance_id", advance_id)
        .eq("payslip_id", payslip_id)
        .maybe_single()
        .execute()
    )
    # maybe_single() rend None sans ligne : ne pas lire .data dessus.
    return r.data if r and r.data else None


def remboursements_d_avance_du_bulletin(payslip_id: str) -> list[Dict[str, Any]]:
    """Les remboursements d'avance que ce bulletin a retenus."""
    r = (
        supabase.table("salary_advance_repayments")
        .select("id, advance_id, repayment_amount")
        .eq("payslip_id", payslip_id)
        .execute()
    )
    return r.data or []


def supprimer_remboursement_d_avance(repayment_id: str) -> None:
    supabase.table("salary_advance_repayments").delete().eq("id", repayment_id).execute()


def supprimer_deductions_du_bulletin(payslip_id: str) -> None:
    """Retire les prélèvements de saisie enregistrés pour ce bulletin.

    Un recalcul refait la retenue sur le net du nouveau calcul : celle de
    l'ancien ne doit ni rester dans l'historique ni empêcher la nouvelle.
    """
    supabase.table("salary_seizure_deductions").delete().eq(
        "payslip_id", payslip_id
    ).execute()


def insert_seizure_deduction(
    seizure_id: str,
    payslip_id: str,
    year: int,
    month: int,
    gross_salary: float,
    net_salary: float,
    seizable_amount: float,
    deducted_amount: float,
) -> None:
    """Enregistre une ligne d'historique de prélèvement saisie sur bulletin."""
    supabase.table("salary_seizure_deductions").insert(
        {
            "seizure_id": seizure_id,
            "payslip_id": payslip_id,
            "year": year,
            "month": month,
            "gross_salary": gross_salary,
            "net_salary": net_salary,
            "seizable_amount": seizable_amount,
            "deducted_amount": deducted_amount,
        }
    ).execute()


def insert_advance_repayment(
    advance_id: str,
    payslip_id: str,
    year: int,
    month: int,
    repayment_amount: float,
    remaining_after: float,
) -> None:
    """Enregistre une ligne d'historique de remboursement d'avance sur bulletin."""
    supabase.table("salary_advance_repayments").insert(
        {
            "advance_id": advance_id,
            "payslip_id": payslip_id,
            "year": year,
            "month": month,
            "repayment_amount": repayment_amount,
            "remaining_after": remaining_after,
        }
    ).execute()


def brouillons_du_mois(employee_id: str, year: int, month: int) -> list[Dict[str, Any]]:
    """Les bulletins encore en brouillon du salarié pour ce mois (un par contrat),
    calculés par Martine : un bulletin repris de l'ancien logiciel n'est jamais marqué."""
    r = (
        supabase.table("payslips")
        .select("id, year, month, status, origine")
        .match({"employee_id": employee_id, "year": int(year), "month": int(month)})
        .eq("status", "brouillon")
        .execute()
    )
    return brouillons_calcules(list((r.data if r else None) or []))


def brouillons_a_partir_du_mois(employee_id: str, year: int, month: int) -> list[Dict[str, Any]]:
    """Les bulletins en brouillon du salarié, de ce mois et des mois suivants,
    calculés par Martine (les repris de l'ancien logiciel écartés)."""
    r = (
        supabase.table("payslips")
        .select("id, year, month, status, origine")
        .eq("employee_id", employee_id)
        .eq("status", "brouillon")
        .gte("year", int(year))
        .execute()
    )
    return [
        b
        for b in brouillons_calcules(list((r.data if r else None) or []))
        if (int(b.get("year") or 0), int(b.get("month") or 0)) >= (int(year), int(month))
    ]


def marquer_recalcul_en_attente(payslip_id: str, marque: Dict[str, Any]) -> bool:
    """Pose la marque « recalcul en attente » sur un brouillon (la validation le
    refuse jusqu'à sa régénération, qui réécrit le bulletin et l'efface).
    Rend False si le bulletin n'est plus un brouillon : rien n'est écrit."""
    r = (
        supabase.table("payslips")
        .select("id, status, origine, payslip_data")
        .eq("id", payslip_id)
        .maybe_single()
        .execute()
    )
    bulletin = r.data if r and r.data else None
    if not bulletin or bulletin.get("status") != "brouillon" or bulletin_importe(bulletin):
        return False
    donnees = dict(bulletin.get("payslip_data") or {})
    donnees[CLE_RECALCUL_EN_ATTENTE] = dict(marque)
    supabase.table("payslips").update({"payslip_data": donnees}).eq("id", payslip_id).eq(
        "status", "brouillon"
    ).execute()
    return True
