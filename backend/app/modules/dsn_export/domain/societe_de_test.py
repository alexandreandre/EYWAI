"""Une société de test ne produit que des fichiers d'essai.

Une société de test (companies.societe_de_test, migration 20261203000000) est
une société fictive : ses DSN mensuelles et ses signalements sortent toujours
avec S10.G00.00.005 = 01 (fichier d'essai), quel que soit le choix de l'appelant.
La règle s'applique là où la société est lue, et encore dans les générateurs,
qui reçoivent la ligne `companies` : aucun chemin d'export ne passe à côté.
"""

from __future__ import annotations

from typing import Any, Mapping, Optional

AVERTISSEMENT_SOCIETE_DE_TEST = (
    "Société de test : la DSN sort toujours en fichier d'essai (S10.G00.00.005 = 01), "
    "à déposer en mode test seulement. Elle ne vaut pas déclaration."
)


def est_societe_de_test(company: Optional[Mapping[str, Any]]) -> bool:
    return bool((company or {}).get("societe_de_test"))


def essai_impose(company: Optional[Mapping[str, Any]], essai: bool) -> bool:
    """Le fichier est d'essai si l'appelant le demande, ou si la société est de test."""
    return bool(essai) or est_societe_de_test(company)
