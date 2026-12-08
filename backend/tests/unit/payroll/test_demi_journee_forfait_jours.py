"""Forfait jours, absence posée à la demi-journée (08/12).

Le cadre qui pose son matin travaille l'après-midi : ce jour compte 0,5 jour
travaillé, et un sans solde n'en retient que la moitié. Avant, la journée entière
sortait des jours travaillés, et une demi-journée sans solde retenait un jour.
"""
from __future__ import annotations

import calendar
from datetime import date

import pytest

from app.modules.payroll.engine.analyser_jours_forfait import (
    analyser_jours_forfait_du_mois,
    jours_payes_a_presenter_au_forfait,
)
from app.modules.payroll.engine.calcul_brut_forfait import calculer_salaire_brut_forfait

from .helpers import build_test_contexte

pytestmark = pytest.mark.unit

JOUR = 27
DEMI = {"quotite_absence": 0.5, "demi_journee": "matin"}


def _prevu(type_jour: str = "travail", **cles) -> list[dict]:
    """Octobre 2026 (22 jours ouvrés) ; le 27 porte l'absence."""
    jours = []
    for j in range(1, calendar.monthrange(2026, 10)[1] + 1):
        ouvre = date(2026, 10, j).isoweekday() <= 5
        entree = {
            "annee": 2026, "mois": 10, "jour": j,
            "type": "travail" if ouvre else "weekend", "heures_prevues": 1 if ouvre else 0,
        }
        if j == JOUR:
            entree.update({"type": type_jour, "heures_prevues": 0, **cles})
        jours.append(entree)
    return jours


def _reel(le_jour: float | None) -> list[dict]:
    """Chaque jour prévu pointé à 1 ; le 27 selon le cas (None : rien de saisi)."""
    reel = [
        {"annee": 2026, "mois": 10, "jour": j["jour"], "heures_faites": 1}
        for j in _prevu() if j["type"] == "travail" and j["jour"] != JOUR
    ]
    if le_jour is not None:
        reel.append({"annee": 2026, "mois": 10, "jour": JOUR, "heures_faites": le_jour})
    return reel


def _analyse(prevu: list[dict], reel: list[dict]) -> list[dict]:
    return analyser_jours_forfait_du_mois(prevu, reel, 2026, 10, "test")


def _travailles(evenements: list[dict]) -> float:
    return sum(e["heures"] for e in evenements if e["type"] == "travail_base")


def _brut(evenements: list[dict]) -> dict:
    ctx = build_test_contexte(
        statut="Cadre", salaire_base=4334.0, specificites_extra={"is_forfait_jour": True}
    )
    cal = [
        {**e, "date_complete": date(e["annee"], e["mois"], e["jour"]).isoformat()}
        for e in evenements
    ]
    return calculer_salaire_brut_forfait(ctx, cal, date(2026, 10, 1), date(2026, 10, 31), [])


@pytest.mark.parametrize("le_jour", [None, 0, 1])
@pytest.mark.parametrize("type_jour", ["rtt", "conges_payes", "absence_non_remuneree"])
def test_l_autre_moitie_du_jour_compte_travaillee(type_jour, le_jour):
    """Quel que soit le réel du jour, qui ne sait dire que 0 ou 1 au forfait."""
    evenements = _analyse(_prevu(type_jour, **DEMI), _reel(le_jour))
    assert _travailles(evenements) == 21.5
    du_jour = {e["type"] for e in evenements if e["jour"] == JOUR}
    assert du_jour == {type_jour, "travail_base"}


def test_mois_sans_pointage_compte_aussi_la_demi_journee():
    assert _travailles(_analyse(_prevu("rtt", **DEMI), [])) == 21.5


def test_journee_entiere_inchangee():
    assert _travailles(_analyse(_prevu("rtt"), _reel(0))) == 21.0


def test_hors_periode_la_demi_journee_ne_compte_pas():
    evenements = analyser_jours_forfait_du_mois(
        _prevu("rtt", **DEMI), _reel(0), 2026, 10, "test",
        date_debut_periode=date(2026, 10, 1), date_fin_periode=date(2026, 10, 20),
    )
    assert not [e for e in evenements if e["jour"] == JOUR]


def test_bulletin_porte_les_jours_et_le_salaire_reste_entier():
    res = _brut(_analyse(_prevu("rtt", **DEMI), _reel(0)))
    assert res["nombre_jours_travailles"] == 21.5
    assert res["salaire_brut_total"] == pytest.approx(4334.0)


@pytest.mark.parametrize("cles, jours", [(DEMI, 0.5), ({}, 1.0)])
def test_sans_solde_retient_ce_qui_est_pose(cles, jours):
    res = _brut(_analyse(_prevu("absence_non_remuneree", **cles), _reel(0)))
    ligne = next(
        x for x in res["lignes_composants_brut"] if x["libelle"].startswith("Absence non rémunérée")
    )
    assert ligne["quantite"] == jours
    assert res["salaire_brut_total"] == pytest.approx(4334.0 - ligne["perte"], abs=0.01)
    assert ligne["perte"] == pytest.approx(jours * 4334.0 / 21.67, abs=0.02)


def test_demi_conge_saisi_travaille_reste_ecrit_au_bulletin():
    """Réel à 1 un jour de demi-congé : l'autre moitié, pas un congé annulé."""
    jours = jours_payes_a_presenter_au_forfait(
        _prevu("conges_payes", **DEMI), _reel(1), date(2026, 10, 1), date(2026, 10, 31)
    )
    assert [(j["jour"], j["quotite_absence"]) for j in jours] == [(JOUR, 0.5)]
    assert jours_payes_a_presenter_au_forfait(
        _prevu("conges_payes"), _reel(1), date(2026, 10, 1), date(2026, 10, 31)
    ) == []
