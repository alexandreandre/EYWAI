"""Les heures de congés payés d'un bulletin à l'heure.

Depuis le 04/12/2026, la ligne « Absence congés payés » se compte en jours (1,00 au
lieu de 6,20). Ce qui compte des heures les lit ici, jamais dans sa quantité."""

from __future__ import annotations

from typing import Any, Mapping


def _nombre(valeur: Any) -> float | None:
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        return None
    return float(valeur)


def heures_de_conges(bulletin: Mapping[str, Any]) -> float | None:
    """None : aucune ligne de congés, ou des heures qu'on ne peut pas retrouver."""
    taux_horaire = next(
        (
            _nombre(l.get("taux"))
            for l in bulletin.get("calcul_du_brut") or []
            if isinstance(l, Mapping) and str(l.get("libelle") or "").strip() == "Salaire de base"
        ),
        None,
    )
    total = None
    for ligne in bulletin.get("details_conges") or []:
        if not isinstance(ligne, Mapping) or not _nombre(ligne.get("perte")):
            continue
        if not str(ligne.get("libelle") or "").strip().startswith("Absence congés payés"):
            continue
        heures = _nombre(ligne.get("heures"))
        if heures is None and _nombre(ligne.get("taux")) is None:
            # Bulletin d'avant le 04/12 : la quantité est en heures, sans taux.
            heures = _nombre(ligne.get("quantite"))
        elif heures is None and taux_horaire:
            # En jours, avant que la ligne garde ses heures.
            heures = float(ligne["perte"]) / taux_horaire
        if heures is not None:
            total = (total or 0.0) + heures
    return None if total is None else round(total, 2)
