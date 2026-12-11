"""Seul le temps qui manque sous la durée du contrat est une absence.

Retour de l'expert-comptable du 10/12/2026 (semaine du 16 au 20/11/2026, contrat de 39 h) :
41,5 h prévues (8, 8, 8, 10,5, 7), 41 h faites (8, 8, 9, 9, 7). Martine payait 2 h sup et
retenait en même temps 0,5 h d'absence le jeudi : le surplus du mercredi (1 h) ne couvrait
qu'une partie du manque du jeudi (1,5 h). La demi-heure manquée est une heure sup de moins,
pas une absence : la semaine dépasse le contrat.
"""

from __future__ import annotations

import pytest

from app.modules.payroll.application.analyzer import analyser_horaires_du_mois

pytestmark = pytest.mark.unit

JOURS = (16, 17, 18, 19, 20)


def _semaine(prevues, faites):
    prevu = [
        {"annee": 2026, "mois": 11, "jour": j, "type": "travail", "heures_prevues": h}
        for j, h in zip(JOURS, prevues)
    ]
    reel = [
        {"annee": 2026, "mois": 11, "jour": j, "type": "travail", "heures_faites": h}
        for j, h in zip(JOURS, faites)
    ]
    return prevu, reel


def _total(ev, prefixe):
    return round(sum(e["heures"] for e in ev if str(e.get("type", "")).startswith(prefixe)), 2)


def test_semaine_au_dessus_du_contrat_pas_d_absence():
    prevu, reel = _semaine((8, 8, 8, 10.5, 7), (8, 8, 9, 9, 7))
    ev = analyser_horaires_du_mois(prevu, reel, 39.0, 2026, 11, "M.C.")
    assert _total(ev, "absence_injustifiee") == 0.0
    assert _total(ev, "travail_hs") == 2.0


def test_semaine_sous_le_contrat_retient_ce_qui_manque_sous_le_contrat():
    """38 h faites pour 39 h : 1 h retenue, pas les 3,5 h manquées sur le planning de 41,5 h."""
    prevu, reel = _semaine((8, 8, 8, 10.5, 7), (8, 8, 8, 7, 7))
    ev = analyser_horaires_du_mois(prevu, reel, 39.0, 2026, 11, "M.C.")
    assert _total(ev, "absence_injustifiee") == 1.0
    assert all(e["jour"] == 19 for e in ev if str(e.get("type", "")).startswith("absence_injustifiee"))


def test_une_vraie_absence_reste_retenue():
    """35 h prévues, 28 h faites (un jour manqué) : 7 h retenues, comme avant."""
    prevu, reel = _semaine((7, 7, 7, 7, 7), (7, 7, 0, 7, 7))
    ev = analyser_horaires_du_mois(prevu, reel, 35.0, 2026, 11, "A.B.")
    assert _total(ev, "absence_injustifiee") == 7.0


def test_un_samedi_travaille_couvre_le_manque_de_la_semaine():
    """35 h : 3 h manquées le mardi, 3 h faites le samedi non prévu. La semaine est au contrat."""
    prevu, reel = _semaine((7, 7, 7, 7, 7), (7, 4, 7, 7, 7))
    reel.append({"annee": 2026, "mois": 11, "jour": 21, "type": "travail", "heures_faites": 3.0})
    ev = analyser_horaires_du_mois(prevu, reel, 35.0, 2026, 11, "A.B.")
    assert _total(ev, "absence_injustifiee") == 0.0


def test_un_conge_pointe_travaille_ne_compte_qu_une_fois():
    """Relecture du 11/12 : congé du lundi (0 h au planning) aussi pointé 7 h, 4 h manquées le mardi.
    Les 7 h du lundi comptent une fois : la semaine fait 7 + 3 + 21 = 31 h pour 35 h, 4 h retenues."""
    prevu, reel = _semaine((7, 7, 7, 7, 7), (7, 3, 7, 7, 7))
    prevu[0] = {"annee": 2026, "mois": 11, "jour": 16, "type": "conges_payes", "heures_prevues": 0}
    ev = analyser_horaires_du_mois(prevu, reel, 35.0, 2026, 11, "A.B.")
    assert _total(ev, "absence_injustifiee") == 4.0
