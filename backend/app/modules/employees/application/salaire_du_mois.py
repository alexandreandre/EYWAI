"""Les fiches d'une société au salaire de base d'un mois donné.

La fiche porte le salaire d'aujourd'hui. Un calcul d'un mois passé qui le lit
paie ce mois au salaire d'après : le 05/12/2026, après le SMIC du 01/12 porté sur
les fiches, les heures chômées d'octobre de LEWIS étaient retenues à 12,51 €/h
(F6). Ici, chaque fiche reçoit le salaire que le bulletin du mois paie
(`salaire_du_bulletin`, historique de salaire), lu pour toute la liste. Une
fiche sans historique reste telle quelle.

PostgREST rend au plus 1 000 lignes par requête, sans le dire : l'historique se
lit par pages, et les salariés par paquets (l'adresse de la requête reste courte).
"""

from __future__ import annotations

from typing import Any

from app.modules.absences.infrastructure.pagination import fetch_all_rows
from app.modules.employees.domain.salary_timeline import salaire_du_bulletin

TAILLE_PAGE = 1000
TAILLE_PAQUET = 200


def _valeur(salaire: Any) -> float | None:
    valeur = salaire.get("valeur") if isinstance(salaire, dict) else salaire
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def _historiques_de_salaire(client: Any, company_id: str, ids: list[str]) -> list[Any]:
    lignes: list[Any] = []
    for k in range(0, len(ids), TAILLE_PAQUET):
        paquet = ids[k : k + TAILLE_PAQUET]

        def page(debut: int, taille: int, paquet: list[str] = paquet) -> list[Any]:
            donnees = (
                client.table("salary_history")
                .select("id, employee_id, effective_date, ancien_salaire, nouveau_salaire")
                .eq("company_id", company_id)
                .in_("employee_id", paquet)
                .order("id")
                .range(debut, debut + taille - 1)
                .execute()
                .data
            )
            return donnees if isinstance(donnees, list) else []

        lignes.extend(fetch_all_rows(page, page_size=TAILLE_PAGE))
    return lignes


def fiches_au_salaire_du_mois(
    client: Any, company_id: str, fiches: list[dict[str, Any]], year: int, month: int
) -> list[dict[str, Any]]:
    """`fiches` (lignes `employees`, avec `id` et `salaire_de_base`) au salaire
    du mois. `client` : le client Supabase de l'appelant. Rien n'est écrit."""
    ids = {str(f.get("id")) for f in fiches if f.get("id")}
    if not ids:
        return fiches
    lignes = _historiques_de_salaire(client, company_id, sorted(ids))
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
