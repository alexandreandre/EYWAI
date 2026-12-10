"""Repos de modulation que le compteur ne compte pas (retour d'Elsa du 09/12/2026).

C.R. (Cartol) : récupération de modulation validée le vendredi 02/10/2026, mais
un congé payé posé le même jour et le planning en « repos » sans horaire : le
débit du repos est écarté (il compte dans les semaines), le jour ne compte pas
non plus, et 3,67 h disparaissent du compteur sans rien dire. Le bulletin le
signale désormais.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.modulation.domain.compteur_reporte import (
    CODE_ALERTE_REPOS_NON_COMPTE,
    alerte_repos_non_comptes,
    repos_de_modulation_non_comptes,
)

pytestmark = pytest.mark.unit

FENETRE = (date(2026, 9, 21), date(2026, 10, 25))
RECUP = {"type": "recuperation_modulation", "selected_days": ["2026-10-02"]}


def _jour(j: int, type_: str, heures: float = 0.0, **extra) -> dict:
    return {"annee": 2026, "mois": 10, "jour": j, "type": type_, "heures_prevues": heures, **extra}


def test_un_repos_sans_horaire_sous_une_recuperation_est_signale():
    assert repos_de_modulation_non_comptes([_jour(2, "repos")], [RECUP], FENETRE) == [date(2026, 10, 2)]


def test_un_conge_paye_ordinaire_sous_une_recuperation_est_signale():
    planning = [_jour(2, "conges_payes", source_absence="conges_payes")]
    assert repos_de_modulation_non_comptes(planning, [RECUP], FENETRE) == [date(2026, 10, 2)]


@pytest.mark.parametrize(
    "jour",
    [
        _jour(2, "repos", 3.75),  # repos de modulation posé au planning, horaire gardé
        _jour(2, "conges_payes", source_absence="recuperation_modulation"),
        _jour(2, "travail", 3.75),  # récupération prise en heures
    ],
    ids=["repos_avec_horaire", "conge_de_recuperation", "en_heures"],
)
def test_un_repos_compte_n_est_pas_signale(jour):
    assert repos_de_modulation_non_comptes([jour], [RECUP], FENETRE) == []


def test_hors_periode_ou_hors_contrat_rien():
    assert repos_de_modulation_non_comptes([_jour(2, "repos")], [RECUP], (date(2026, 10, 5), date(2026, 10, 25))) == []
    assert repos_de_modulation_non_comptes(
        [_jour(2, "repos")], [RECUP], FENETRE, contrat=(date(2026, 10, 5), None)
    ) == []


def test_l_alerte_du_bulletin():
    alerte = alerte_repos_non_comptes(["2026-10-02"])
    assert alerte["code"] == CODE_ALERTE_REPOS_NON_COMPTE
    assert alerte["message"].startswith(
        "Compteur de modulation : le repos de modulation du 02/10 n'est pas compté."
    )
    assert alerte_repos_non_comptes([]) is None
    assert alerte_repos_non_comptes(None) is None
