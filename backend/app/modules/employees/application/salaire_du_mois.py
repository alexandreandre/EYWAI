"""Les fiches d'une société au salaire de base d'un mois donné.

La fiche porte le salaire d'aujourd'hui. Un calcul d'un mois passé qui le lit
paie ce mois au salaire d'après : le 05/12/2026, après le SMIC du 01/12 porté sur
les fiches, les heures chômées d'octobre de LEWIS étaient retenues à 12,51 €/h
(F6). Ici, chaque fiche reçoit le salaire que le bulletin du mois paie
(`salaire_du_bulletin`, historique de salaire), en une lecture pour toute la
liste. Une fiche sans historique reste telle quelle.
"""

from __future__ import annotations

from typing import Any

from app.modules.employees.domain.salary_timeline import salaire_du_bulletin


def _valeur(salaire: Any) -> float | None:
    valeur = salaire.get("valeur") if isinstance(salaire, dict) else salaire
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def fiches_au_salaire_du_mois(
    client: Any, company_id: str, fiches: list[dict[str, Any]], year: int, month: int
) -> list[dict[str, Any]]:
    """`fiches` (lignes `employees`, avec `id` et `salaire_de_base`) au salaire
    du mois. `client` : le client Supabase de l'appelant. Rien n'est écrit."""
    ids = {str(f.get("id")) for f in fiches if f.get("id")}
    if not ids:
        return fiches
    lignes = (
        client.table("salary_history")
        .select("id, employee_id, effective_date, ancien_salaire, nouveau_salaire")
        .eq("company_id", company_id)
        .in_("employee_id", sorted(ids))
        .execute()
        .data
    )
    historiques: dict[str, list[dict[str, Any]]] = {}
    for ligne in lignes if isinstance(lignes, list) else []:
        if not isinstance(ligne, dict) or not ligne.get("effective_date"):
            continue
        eid = str(ligne.get("employee_id") or "")
        if eid in ids:
            historiques.setdefault(eid, []).append(ligne)
    if not historiques:
        return fiches
    resultat = []
    for fiche in fiches:
        timeline = historiques.get(str(fiche.get("id")))
        if not timeline:
            resultat.append(fiche)
            continue
        actuel = fiche.get("salaire_de_base")
        valeur = salaire_du_bulletin(timeline, year, month, _valeur(actuel))
        salaire = dict(actuel) if isinstance(actuel, dict) else {}
        salaire["valeur"] = valeur
        resultat.append({**fiche, "salaire_de_base": salaire})
    return resultat


__all__ = ["fiches_au_salaire_du_mois"]
