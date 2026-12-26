"""Prime d'assiduité : heures manquantes et forfait jours (Mont Blanc, 26/12/2026).

« Absence injustifiée » fait perdre les 50 € ; la prime va à tout le monde,
cadres et forfaits compris. Condition `signaler_heures_manquantes` : un jour
travaillé plus court que prévu (au-delà de 4 min), sans absence validée, rend
la prime « à vérifier » ; elle reste versée (le prévu ne suit pas toujours
l'horaire réel : fichier de variables de Mont Blanc d'octobre, 5 cas sur 10).
Au forfait jours, seules les absences comptent.
"""

from __future__ import annotations

import pytest

from app.modules.payroll_variables.domain.assiduite import (
    MENTION_HEURES_A_VERIFIER,
    evaluer_assiduite_du_mois,
    jours_a_verifier,
    motif_de_perte,
)
from app.modules.payroll_variables.domain.rules import conditions_du_type
from tests.unit.payroll_variables.test_retard_fait_perdre import DEBUT, FIN, _mois

pytestmark = pytest.mark.unit

PREVU = {"type": "travail", "heures_prevues": 7.5}
J = DEBUT


def _reel(heures, **arrondi):
    return {"type": "travail", "heures_faites": heures, "arrondi": {"heures": heures, "retard": 0, **arrondi}}


@pytest.mark.parametrize(
    "reel, signale",
    [
        (_reel(7.5), False),
        # 4 min de moins (7,43 h au centième) : sous le seuil, comme un retard de 4 min.
        (_reel(7.43), False),
        (_reel(7.42), True),  # 5 min
        (_reel(6.0), True),
        (_reel(0.47, motif="depart_manquant"), True),
        # Une heure saisie à la main, sans arrondi.
        ({"type": "travail", "heures_faites": 5.0}, True),
        # Journée non faite : une absence, pas des heures manquantes.
        (_reel(0.0), False),
    ],
)
def test_les_jours_ou_des_heures_manquent(reel, signale):
    assert (jours_a_verifier({J: PREVU}, {J: reel}, J, J) == [J]) is signale


def test_une_absence_validee_couvre_les_heures_manquantes():
    assert jours_a_verifier({J: PREVU}, {J: _reel(4.0)}, J, J, {J}) == []


def test_des_heures_manquantes_ne_font_jamais_perdre_seules():
    assert motif_de_perte(PREVU, _reel(6.0), retard_fait_perdre=True) is None


@pytest.mark.parametrize(
    "reel, attendu",
    [
        # Au forfait, le jour vaut 1 (pas 7,5 h) : ni retard ni heures.
        ({"type": "travail", "heures_faites": 1}, None),
        (_reel(7.5, retard=12), None),
        # Mais une absence, oui.
        ({"type": "arret_maladie", "heures_faites": 0}, "arret_maladie"),
        ({"type": "travail", "heures_faites": 0}, "journee_non_faite"),
    ],
)
def test_au_forfait_seules_les_absences_comptent(reel, attendu):
    assert motif_de_perte(PREVU, reel, retard_fait_perdre=True, au_forfait=True) == attendu


class TestMois:
    def test_un_depart_d_une_heure_plus_tot_rend_la_prime_a_verifier(self):
        prevu, reel = _mois(j16={"heures_faites": 7.0, "arrondi": {"debut": "04:00", "retard": 0, "heures": 7.0}})
        r = evaluer_assiduite_du_mois(prevu, reel, set(), DEBUT, FIN, montant=50, signaler_heures_manquantes=True)
        assert r["amount"] == 50.0
        assert r["details"]["a_verifier"] == MENTION_HEURES_A_VERIFIER
        assert r["details"]["jours_a_verifier"] == ["2026-10-16"]

    def test_sans_la_case_rien_n_est_signale(self):
        prevu, reel = _mois(j16={"heures_faites": 7.0, "arrondi": {"debut": "04:00", "retard": 0, "heures": 7.0}})
        r = evaluer_assiduite_du_mois(prevu, reel, set(), DEBUT, FIN, montant=50)
        assert r["amount"] == 50.0
        assert "a_verifier" not in r["details"]

    def test_une_prime_perdue_n_est_pas_a_verifier(self):
        prevu, reel = _mois(
            j7={"debut": "04:12", "arrondi": {"debut": "04:00", "retard": 12, "heures": 7.8}, "heures_faites": 7.8}
        )
        r = evaluer_assiduite_du_mois(
            prevu, reel, set(), DEBUT, FIN, montant=50, retard_fait_perdre=True, signaler_heures_manquantes=True
        )
        assert r["amount"] == 0.0
        assert "a_verifier" not in r["details"]

    def test_le_forfait_garde_la_prime_un_mois_sans_absence(self):
        prevu, reel = {}, {}
        for jour, p in _mois()[0].items():
            prevu[jour] = {**p, "heures_prevues": 7.5}
            reel[jour] = {"type": "travail", "heures_faites": 1}
        r = evaluer_assiduite_du_mois(
            prevu, reel, set(), DEBUT, FIN, montant=50, retard_fait_perdre=True,
            signaler_heures_manquantes=True, au_forfait=True,
        )
        assert r["amount"] == 50.0
        assert "a_verifier" not in r["details"]

    def test_mi_temps_25_euros(self):
        r = evaluer_assiduite_du_mois(*_mois(), set(), DEBUT, FIN, montant=50, duree_hebdomadaire=17.5)
        assert r["amount"] == 25.0


def test_la_case_se_garde_sur_une_regle_d_assiduite():
    conditions = {"periode_assiduite": "mois", "signaler_heures_manquantes": True}
    assert conditions_du_type("per_week_without_absence", conditions)["signaler_heures_manquantes"] is True
    assert "signaler_heures_manquantes" not in conditions_du_type("fixed_monthly", conditions)
