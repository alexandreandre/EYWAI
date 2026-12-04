"""Une absence posée ou annulée sur des jours qu'un bulletin validé a déjà lus.

Relecture du 04/12 : la pose et l'annulation réécrivent le planning même quand
le bulletin qui lit ces jours est validé (ou repris de l'ancien logiciel), sans
le dire. Le planning reste écrit : le bulletin du mois suivant lit les derniers
jours du mois par la fenêtre des variables, et une régularisation en a besoin.
Le bulletin validé, lui, ne change pas : l'écran le dit.
"""

from __future__ import annotations

import calendar
import logging
from collections.abc import Iterable
from datetime import date

logger = logging.getLogger(__name__)


def _mois_voisin(annee: int, mois: int, decalage: int) -> tuple[int, int]:
    rang = annee * 12 + (mois - 1) + decalage
    return rang // 12, rang % 12 + 1


def mois_des_bulletins_valides(
    employee_id: str, company_id: str, jours: Iterable[object]
) -> list[tuple[int, int]]:
    """(année, mois) des bulletins validés ou repris qui lisent l'un de ces
    jours : leur mois civil ou leur fenêtre des variables."""
    from app.modules.payroll.application.periode_variables_service import (
        resoudre_fenetre_variables,
    )
    from app.modules.schedules.infrastructure.vider_mois_queries import bulletins_du_salarie

    dates: list[date] = []
    for brut in jours:
        try:
            dates.append(brut if isinstance(brut, date) else date.fromisoformat(str(brut)[:10]))
        except ValueError:
            continue
    if not dates:
        return []
    proches = {
        _mois_voisin(d.year, d.month, decalage) for d in dates for decalage in (-1, 0, 1)
    }
    figes = sorted(
        {
            (int(b["year"]), int(b["month"]))
            for b in bulletins_du_salarie(employee_id, sorted({a for a, _ in proches}))
            if (int(b.get("year") or 0), int(b.get("month") or 0)) in proches
            and (
                str(b.get("status") or "") == "valide"
                or str(b.get("origine") or "") == "importe"
            )
        }
    )
    out: list[tuple[int, int]] = []
    for annee, mois in figes:
        premier = date(annee, mois, 1)
        dernier = date(annee, mois, calendar.monthrange(annee, mois)[1])
        fenetre = resoudre_fenetre_variables(str(company_id), annee, mois)
        if any(
            premier <= d <= dernier or fenetre.debut <= d <= fenetre.fin for d in dates
        ):
            out.append((annee, mois))
    return out


def phrase_bulletins_valides(mois: list[tuple[int, int]], *, annulation: bool) -> str | None:
    if not mois:
        return None
    lisibles = [f"{m:02d}/{a}" for a, m in mois]
    effet = "cette absence y figure toujours" if annulation else "cette absence n'y figure pas"
    if len(lisibles) == 1:
        tete = f"Le bulletin de {lisibles[0]} est déjà validé : il ne change pas, {effet}"
    else:
        liste = ", ".join(lisibles[:-1]) + f" et {lisibles[-1]}"
        tete = f"Les bulletins de {liste} sont déjà validés : ils ne changent pas, {effet}"
    return f"{tete}. Le planning, lui, est à jour : à régulariser au besoin sur un prochain bulletin."


def note_bulletins_valides(
    employee_id: str, company_id: str | None, jours: Iterable[object], *, annulation: bool = False
) -> str | None:
    """La phrase à afficher, ou None. Une lecture impossible ne bloque rien."""
    if not company_id:
        return None
    try:
        mois = mois_des_bulletins_valides(str(employee_id), str(company_id), jours)
    except Exception:
        logger.warning(
            "Bulletins validés illisibles pour l'avertissement d'absence (%s)",
            employee_id,
            exc_info=True,
        )
        return None
    return phrase_bulletins_valides(mois, annulation=annulation)


__all__ = ["mois_des_bulletins_valides", "note_bulletins_valides", "phrase_bulletins_valides"]
