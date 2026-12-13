"""Débloquer un bulletin validé, remis ou non (Elsa et l'expert-comptable, 11/12/2026).

Le 29/10, la règle était « on ne reprend jamais un bulletin remis ». La pratique
la contredit : une erreur vue juste après la validation se corrige sur le mois
même, tant que la paie n'est pas partie. La RH débloque donc elle-même :

- le bulletin repasse en brouillon, il se corrige et se régénère comme un autre ;
- la version validée (données et PDF) reste dans l'historique ;
- le salarié ne voit plus le bulletin jusqu'à la nouvelle validation, et n'est
  prévenu de nouveau que si le bulletin a été recalculé.

Un bulletin repris de l'ancien logiciel ne se débloque pas : il ne se recalcule pas.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.core.database import supabase
from app.core.logging import get_logger
from app.modules.payroll.documents.verrou_generation import verrou_de_generation
from app.modules.payslips.application.commands import _refuser_si_importe, archiver_version
from app.modules.payslips.application.comparison_service import _ensure_edit_meta
from app.modules.payslips.application.dto import (
    PayslipBadRequestError,
    PayslipNotFoundError,
    UserContext,
)
from app.modules.payslips.domain.mise_a_disposition import remis_le_du_bulletin
from app.modules.payslips.infrastructure.mise_a_disposition_queries import jour_de_la_societe
from app.modules.payslips.infrastructure.readers import payslip_meta_reader
from app.shared.domain.temps_local import aujourd_hui_local

logger = get_logger(__name__)

#: Action de la version archivée : le bulletin validé, tel qu'il était avant le déblocage.
ACTION_DEBLOCAGE = "deblocage"
REFUS_DEJA_BROUILLON = (
    "Ce bulletin n'est pas validé : il se corrige directement, il n'y a rien à débloquer."
)


def _resume(motif: str | None) -> str:
    motif = " ".join((motif or "").split())
    return f"Bulletin validé débloqué : {motif}" if motif else "Bulletin validé débloqué pour correction"


def _remise_passee(bulletin: dict[str, Any]) -> date | None:
    """Le jour où le salarié a reçu cette version, s'il est passé."""
    remis = remis_le_du_bulletin(bulletin, jour=jour_de_la_societe(bulletin.get("company_id")))
    return remis if remis and remis <= aujourd_hui_local() else None


def _lire(payslip_id: str) -> dict[str, Any] | None:
    r = (
        supabase.table("payslips")
        .select(
            "id, company_id, employee_id, year, month, status, payslip_data, url, "
            "edit_history, pdf_storage_path, validated_at"
        )
        .eq("id", payslip_id)
        .maybe_single()
        .execute()
    )
    return r.data if r and r.data else None


def debloquer_bulletin_for_user(
    payslip_id: str, ctx: UserContext, *, motif: str | None = None
) -> None:
    """Repasse un bulletin validé en brouillon, version validée archivée.

    Lève PayslipNotFoundError, PayslipForbiddenError, PayslipBadRequestError.
    """
    meta = _ensure_edit_meta(payslip_meta_reader.get_payslip_meta(payslip_id), ctx)
    _refuser_si_importe(payslip_id)
    # Sous le verrou de génération : un recalcul lancé à côté ne s'intercale pas
    # entre la lecture du bulletin, son archive et son changement de statut.
    with verrou_de_generation(
        str(meta["employee_id"]), int(meta["year"]), int(meta["month"])
    ):
        bulletin = _lire(payslip_id)
        if not bulletin:
            raise PayslipNotFoundError("Bulletin non trouvé")
        if bulletin.get("status") != "valide":
            raise PayslipBadRequestError(REFUS_DEJA_BROUILLON)
        archiver_version(
            bulletin,
            edited_by=ctx.user_id,
            edited_by_name=ctx.display_name(),
            changes_summary=_resume(motif),
            action=ACTION_DEBLOCAGE,
            remis_le=_remise_passee(bulletin),
        )
        supabase.table("payslips").update({"status": "brouillon"}).eq(
            "id", payslip_id
        ).execute()
    logger.info("[deblocage] Bulletin %s débloqué par %s", payslip_id, ctx.user_id)
