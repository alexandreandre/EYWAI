"""L'arrondi gardé au calendrier quand la gestionnaire enregistre (IMP-ARR).

Règle de la cliente : « elle modifiera à la main si c'est un cas isolé ». Une
correction à la main l'emporte toujours, et le retard d'un jour ne disparaît que
si on le retire.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.modules.schedules.application import commands
from app.modules.schedules.domain.arrondi_pointages import en_retard
from app.modules.schedules.schemas.requests import ActualHoursEntry, ActualHoursRequest

pytestmark = pytest.mark.unit

NOTE = {"debut": "06:00", "fin": "14:30", "pause": 30, "releve": 7.9, "heures": 8.0, "retard": 12}
JOUR = {
    "jour": 1,
    "type": "travail",
    "heures_faites": 8.0,
    "debut": "06:12",
    "fin": "14:36",
    "arrondi": NOTE,
}


def _enregistrer(stocke, *envoye, statut="Non-Cadre"):
    ecrit = {}

    def _upsert(employee_id, company_id, year, month, actual_hours=None, **_):
        ecrit.update(actual_hours)

    repo = SimpleNamespace(
        get_actual_hours=lambda *a: {"calendrier_reel": stocke},
        get_planned_calendar=lambda *a: {"calendrier_prevu": []},
        upsert_schedule=_upsert,
    )
    with (
        patch.object(commands, "schedule_repository", repo),
        patch.object(commands, "get_employee_company_and_statut", return_value=("societe", statut)),
    ):
        commands.update_actual_hours(
            "salarie",
            ActualHoursRequest(
                year=2026, month=10, calendrier_reel=[ActualHoursEntry.model_validate(e) for e in envoye]
            ),
        )
    return {e["jour"]: e for e in ecrit["calendrier_reel"]}


def test_un_jour_sans_note_s_enregistre_comme_avant():
    ecrits = _enregistrer(
        [],
        {"jour": 1, "type": "travail", "heures_faites": 7.0},
        {"jour": 2, "type": "travail", "heures_faites": 7.0, "debut": "07:00", "fin": None, "arrondi": None, "retard": None},
    )

    assert ecrits == {
        1: {"jour": 1, "type": "travail", "heures_faites": 7.0},
        2: {"jour": 2, "type": "travail", "heures_faites": 7.0, "debut": "07:00"},
    }


@pytest.mark.parametrize(
    "envoye",
    [
        pytest.param({"jour": 1, "type": "travail", "heures_faites": 8.0, "debut": "06:12"}, id="calendrier-du-mois"),
        pytest.param({"jour": 1, "type": "travail", "heures_faites": 8.0}, id="sans-arrivee-envoyee"),
        pytest.param({**JOUR}, id="jour-entier-renvoye"),
    ],
)
def test_enregistrer_sans_rien_changer_garde_tout(envoye):
    assert _enregistrer([JOUR], envoye)[1] == JOUR


def test_l_ecran_ne_fabrique_pas_de_note():
    invente = {**JOUR, "arrondi": {**NOTE, "retard": 0, "heures": 12}}

    assert _enregistrer([JOUR], invente)[1]["arrondi"] == NOTE
    assert "arrondi" not in _enregistrer([], invente)[1]


def test_retirer_un_quart_d_heure_laisse_le_retard():
    """Le calendrier du mois renvoie l'arrivée, pas le départ."""
    jour = _enregistrer([JOUR], {"jour": 1, "type": "travail", "heures_faites": 7.75, "debut": "06:12"})[1]

    assert jour["heures_faites"] == 7.75
    assert jour["arrondi"] == NOTE
    assert en_retard(jour)


def test_changer_l_arrivee_a_la_main_enleve_l_arrondi_et_le_retard():
    jour = _enregistrer([JOUR], {"jour": 1, "type": "travail", "heures_faites": 8.0, "debut": "06:00"})[1]

    assert jour["arrondi"] == {"a_la_main": True}
    assert not en_retard(jour)


def test_changer_le_depart_a_la_main_laisse_le_retard():
    jour = _enregistrer([JOUR], {**JOUR, "heures_faites": 9.0, "fin": "15:30"})[1]

    assert jour["arrondi"]["a_la_main"] is True
    assert "fin" not in jour["arrondi"]
    assert en_retard(jour)


def test_retirer_puis_remettre_un_retard():
    sans = _enregistrer([JOUR], {**JOUR, "retard": False})[1]
    assert not en_retard(sans)
    assert sans["arrondi"]["a_la_main"] is True
    assert "retard" not in sans

    avec = _enregistrer([sans], {**JOUR, "retard": True})[1]
    assert en_retard(avec)


def test_confirmer_un_retard_deja_note_ne_change_rien():
    assert _enregistrer([JOUR], {**JOUR, "retard": True})[1] == JOUR


def test_marquer_un_retard_sur_un_jour_saisi_a_la_main():
    stocke = {"jour": 1, "type": "travail", "heures_faites": 8.0}

    jour = _enregistrer([stocke], {**stocke, "retard": True})[1]

    assert jour["arrondi"] == {"retard": True, "a_la_main": True}


@pytest.mark.parametrize(
    "envoye",
    [
        {"jour": 1, "type": "conges_payes", "heures_faites": 0},
        {"jour": 1, "type": "travail", "heures_faites": 0},
        {"jour": 1, "type": "travail", "heures_faites": None},
    ],
)
def test_un_jour_qui_n_est_plus_travaille_perd_sa_note(envoye):
    assert "arrondi" not in _enregistrer([JOUR], envoye)[1]


def test_un_retard_ne_compte_que_sur_un_jour_travaille():
    assert not en_retard({**JOUR, "heures_faites": 0})
    assert not en_retard({**JOUR, "type": "arret_maladie"})
    assert en_retard({**JOUR, "type": "weekend"})


def test_la_lecture_du_calendrier_rend_la_note():
    lu = ActualHoursEntry.model_validate(JOUR).model_dump()

    assert lu["arrondi"] == NOTE
