"""Activité partielle : la retenue d'un mois passé au salaire de ce mois (F6, 05/12/2026).

LEWIS, octobre 2026, recalculé le 05/12 : deux salariés au SMIC avaient leurs
heures chômées d'octobre retenues à 12,51 €/h, le SMIC du 01/12, que la fiche
porte aujourd'hui (1 897,39 €). Le bulletin d'octobre paie pourtant le salaire
d'octobre (1 867,06 €, historique de salaire) : la retenue doit être faite au
même salaire, pas à celui de la fiche le jour du calcul.

Les deux générateurs, vrai chemin au bac à sable (`profils_salaries`).
"""

from __future__ import annotations

import pytest

from app.modules.activite_partielle.domain.calcul import LIBELLE_RETENUE
from tests.unit.payroll.profils_salaries import (  # noqa: F401
    DEUX_GENERATEURS,
    SOCIETE,
    banc,
)

pytestmark = pytest.mark.unit

AP = "activite_partielle"

#: Salaire d'octobre, hausse au 01/12 portée sur la fiche (SMIC du 01/12 aux
#: heures, hausse quelconque au forfait), et retenue d'un jour chômé (7 h) au
#: salaire d'octobre : 7 × 1 867,06 / 151,67 = 86,17 € (87,57 € au salaire de
#: la fiche) ; au forfait de 214 jours de la société, 7 × 4 100 / (22 × 214 /
#: 218) / 7 = 189,85 € (194,48 €).
SALAIRES = {
    "heures": (1867.06, 1897.39, 86.17),
    "forfait_jours": (4100.0, 4200.0, 189.85),
}


def _retenue(donnees: object) -> float:
    """Le montant de la ligne « Heures chômées (act. part.) », où qu'elle soit."""
    total = 0.0
    if isinstance(donnees, dict):
        if donnees.get("libelle") == LIBELLE_RETENUE and donnees.get("gain") is not None:
            total += float(donnees["gain"])
        for valeur in donnees.values():
            total += _retenue(valeur)
    elif isinstance(donnees, list):
        for valeur in donnees:
            total += _retenue(valeur)
    return round(total, 2)


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_la_retenue_d_octobre_est_au_salaire_d_octobre(banc, profil):  # noqa: F811
    octobre, decembre, attendu = SALAIRES[profil]
    banc.base.tables["salary_history"] = [
        {
            "id": "hausse-du-1er-decembre",
            "employee_id": f"salarie-{profil}",
            "company_id": SOCIETE,
            "effective_date": "2026-12-01",
            "ancien_salaire": {"valeur": octobre},
            "nouveau_salaire": {"valeur": decembre},
        }
    ]
    # Lundi 5 octobre chômé : 7 h.
    donnees = banc.generer(
        profil, jours={5: AP}, fiche_en_plus={"salaire_de_base": {"valeur": decembre}}
    )

    assert _retenue(donnees) == pytest.approx(-attendu, abs=0.01)
