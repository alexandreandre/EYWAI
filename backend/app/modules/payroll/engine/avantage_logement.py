"""Avantage en nature logement au forfait (BOSS, Avantages en nature, § 420).

Le barème croise la rémunération brute et le nombre de pièces principales, en
deux colonnes : « pour 1 pièce » et « par pièce principale (si plusieurs
pièces) ». À plusieurs pièces, c'est donc leur nombre fois la seconde colonne ;
la première n'entre pas dans le calcul.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence


def _dans_la_tranche(salaire: float, plafond: float | None) -> bool:
    """« Inférieure à 2 002,50 € » exclut sa borne, « de 2 002,50 à 2 402,99 € »
    la comprend. La dernière tranche n'a pas de plafond."""
    if plafond is None:
        return True
    borne_exclue = round(float(plafond) * 100) % 10 == 0
    return salaire < plafond if borne_exclue else salaire <= plafond


def valeur_du_logement(
    bareme: Sequence[Mapping[str, Any]], salaire_mensuel: float, nombre_de_pieces: Any
) -> float:
    """Valeur mensuelle du logement, 0 sans barème. Appelée par les deux moteurs."""
    pieces = max(int(nombre_de_pieces or 1), 1)
    salaire = round(float(salaire_mensuel or 0.0), 2)
    for tranche in bareme:
        if _dans_la_tranche(salaire, tranche.get("remuneration_max")):
            if pieces == 1:
                return float(tranche["valeur_1_piece"])
            return round(pieces * float(tranche["valeur_par_piece"]), 2)
    return 0.0
