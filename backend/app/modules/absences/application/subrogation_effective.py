"""La subrogation qui s'applique à un arrêt : celle saisie, sinon la règle de la société.

Un arrêt importé (DSN, reprise de l'ancien logiciel) n'a pas de subrogation
saisie : la validation, le script de réparation et le bulletin appliquent alors
la règle de la société (mode de subrogation, ancienneté qui ouvre le maintien,
selon le type d'arrêt). L'écran « Arrêts & IJ » affichait « non » pour ces
arrêts (relecture du 09/12) : il montre désormais la même valeur que le planning.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from app.core.database import supabase
from app.core.logging import get_logger

logger = get_logger(__name__)


def subrogations_effectives(demandes: Iterable[Mapping[str, Any]]) -> dict[str, bool | None]:
    """{id : subrogation} ; None pour une demande sans type d'arrêt ni valeur saisie,
    ou dont la fiche est illisible. Une lecture par lot (fiches, réglages)."""
    from app.modules.absences.application.queries import compute_subrogation_for_absence
    from app.modules.maintenance_settings.application.queries import (
        get_maintenance_settings,
    )

    out: dict[str, bool | None] = {}
    a_calculer: list[Mapping[str, Any]] = []
    for d in demandes:
        rid = str(d.get("id") or "")
        sub = d.get("subrogation_active")
        if isinstance(sub, bool):
            out[rid] = sub
        elif d.get("arret_type"):
            a_calculer.append(d)
        else:
            out[rid] = None
    if not a_calculer:
        return out
    ids = sorted({str(d.get("employee_id")) for d in a_calculer if d.get("employee_id")})
    fiches: dict[str, dict[str, Any]] = {}
    try:
        res = supabase.table("employees").select("*").in_("id", ids).execute()
        fiches = {str(e["id"]): e for e in res.data or []}
    except Exception:
        logger.warning("Fiches illisibles pour la subrogation des arrêts", exc_info=True)
    reglages: dict[str, dict[str, Any]] = {}
    for d in a_calculer:
        rid = str(d.get("id") or "")
        fiche = fiches.get(str(d.get("employee_id")))
        if not fiche:
            out[rid] = None
            continue
        cid = str(d.get("company_id") or fiche.get("company_id") or "")
        if cid not in reglages:
            reglages[cid] = get_maintenance_settings(cid).model_dump(mode="json")
        out[rid] = compute_subrogation_for_absence(dict(d), fiche, reglages[cid], override=None)
    return out


__all__ = ["subrogations_effectives"]
