"""La période d'activité partielle que le bulletin paie, réglée par société.

Réglage dans `companies.settings` (clé `activite_partielle_periode`), sans
migration. Mois civil par défaut : l'allocation est liquidée mensuellement
(C. trav. R5122-14) et l'ancien logiciel paie de même (« Act. partiel.
JJMMAA », LEWIS). Une société peut demander la même période que les
variables (heures sup, paniers) : retour d'Elsa du 03/12/2026, « un champ
période d'activité partielle distinct, mois civil par défaut ».
"""

from __future__ import annotations

from typing import Any

CLE_PERIODE = "activite_partielle_periode"
PERIODE_MOIS_CIVIL = "mois_civil"
PERIODE_VARIABLES = "periode_des_variables"
PERIODES = (PERIODE_MOIS_CIVIL, PERIODE_VARIABLES)
LIBELLES_PERIODE = {
    PERIODE_MOIS_CIVIL: "mois civil",
    PERIODE_VARIABLES: "période des variables",
}


def periode_reglee(settings: Any) -> str:
    """La période réglée par la société ; le mois civil à défaut."""
    valeur = settings.get(CLE_PERIODE) if isinstance(settings, dict) else None
    return valeur if valeur in PERIODES else PERIODE_MOIS_CIVIL
