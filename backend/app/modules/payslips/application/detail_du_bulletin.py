"""Onglet « Détail » d'un bulletin et son impression : lecture seule.

Le bulletin enregistré est relu tel quel (`construire_detail`) ; rien n'est
recalculé ni écrit.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.modules.payroll.documents.detail_du_bulletin import construire_detail
from app.modules.payslips.application.dto import PayslipNotFoundError
from app.modules.payslips.infrastructure.queries import get_payslip_for_detail


def _ligne(payslip_id: str) -> dict[str, Any]:
    ligne = get_payslip_for_detail(payslip_id)
    if not ligne or not isinstance(ligne.get("payslip_data"), dict):
        raise PayslipNotFoundError("Bulletin introuvable")
    return ligne


def detail_de_la_ligne(ligne: dict[str, Any]) -> dict[str, Any]:
    detail = construire_detail(ligne["payslip_data"], ligne.get("cumuls"))
    detail["bulletin"] = {
        "id": ligne.get("id"),
        "annee": ligne.get("year"),
        "mois": ligne.get("month"),
        "statut": ligne.get("status") or "brouillon",
    }
    return detail


def lire_detail_du_bulletin(payslip_id: str) -> dict[str, Any]:
    """Le détail du bulletin (brut, cotisations, net, compteurs, heures, cumuls)."""
    return detail_de_la_ligne(_ligne(payslip_id))


def nom_du_pdf_detaille(detail: dict[str, Any]) -> str:
    bulletin = detail.get("bulletin") or {}
    salarie = str((detail.get("entete") or {}).get("salarie") or "salarie")
    ascii_ = unicodedata.normalize("NFKD", salarie).encode("ascii", "ignore").decode("ascii")
    base = re.sub(r"[^A-Za-z0-9]+", "-", ascii_).strip("-") or "salarie"
    annee, mois = bulletin.get("annee"), bulletin.get("mois")
    periode = f"{int(annee)}-{int(mois):02d}" if annee and mois else "bulletin"
    return f"bulletin-detaille-{periode}-{base}.pdf"


def pdf_du_detail(payslip_id: str, *, rendu: Any | None = None) -> tuple[bytes, str]:
    """(PDF détaillé, nom du fichier). `rendu` : remplaçable dans les tests."""
    from app.modules.payroll.documents.detail_du_bulletin_pdf import detail_en_pdf

    detail = lire_detail_du_bulletin(payslip_id)
    contenu = (rendu or detail_en_pdf)(detail, detail["bulletin"]["statut"])
    return contenu, nom_du_pdf_detaille(detail)
