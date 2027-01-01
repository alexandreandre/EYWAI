"""Forfait logement du BOSS : « pour 1 pièce » ou « par pièce principale (si plusieurs pièces) »."""

import pytest

from app.modules.payroll.engine.avantage_logement import valeur_du_logement

pytestmark = pytest.mark.unit

#: Barème 2026 : première, deuxième et dernière tranches.
BAREME = [
    {"remuneration_max": 2002.5, "valeur_1_piece": 79.7, "valeur_par_piece": 42.6},
    {"remuneration_max": 2402.99, "valeur_1_piece": 93.0, "valeur_par_piece": 59.7},
    {"valeur_1_piece": 225.6, "valeur_par_piece": 212.3},
]


@pytest.mark.parametrize(
    ("salaire", "pieces", "attendu"),
    [
        (2200.0, 1, 93.0),
        (2200.0, None, 93.0),
        (2200.0, 3, 179.1),  # 3 x 59,70, et non 93 + 2 x 59,70
        (1900.0, 2, 85.2),
        (2002.49, 1, 79.7),
        (2002.5, 1, 93.0),  # « de 2 002,50 € à 2 402,99 € »
        (2402.99, 1, 93.0),
        (2403.0, 1, 225.6),
        (9000.0, 2, 424.6),
    ],
)
def test_valeur_du_logement(salaire, pieces, attendu):
    assert valeur_du_logement(BAREME, salaire, pieces) == attendu


def test_sans_bareme_rien():
    assert valeur_du_logement([], 2200.0, 3) == 0.0
