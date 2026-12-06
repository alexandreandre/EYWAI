"""Heures de nuit lues sur les pointages : pause retirée, départ ou arrivée
manquants (LEWIS, 03/12/2026 : « Majoration heures de nuit 25 % », 20 h-4 h).

Profil aux heures seulement : le forfait jours n'a pas d'heures, la règle
l'exclut (`exclure_forfait_jours`) et son bulletin ne lit pas de pointages ;
le dernier test de la classe le vérifie.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.modules.payroll.documents.saisies_du_bulletin import (
    base_et_taux_d_une_variable,
    entree_de_prime,
)
from app.modules.payroll_variables.application import generate_monthly as gm
from app.modules.payroll_variables.domain.heures_de_nuit import (
    heures_de_nuit_des_pointages,
    minutes_de_nuit_du_poste,
)
from app.modules.payroll_variables.domain.hourly_rate import resolve_hourly_rate
from tests.unit.payroll_variables.test_primes_de_pointage import FICHE, _brancher

pytestmark = pytest.mark.unit

NUIT = ("20:00", "04:00")
DEBUT, FIN = date(2026, 9, 21), date(2026, 10, 25)
#: Semaine du lundi 19 au vendredi 23/10/2026.
SEMAINE = [date(2026, 10, 19) + timedelta(days=i) for i in range(5)]


class TestUnPoste:
    def test_poste_de_nuit_avec_pause_compte_ses_heures_faites(self):
        # 20 h-3 h 15 avec un quart d'heure de pause : 7 h, pas 7 h 15.
        assert minutes_de_nuit_du_poste("20:00", "03:15", 7.0, *NUIT) == 7 * 60

    def test_poste_de_nuit_sans_pause(self):
        assert minutes_de_nuit_du_poste("20:00", "03:00", 7.0, *NUIT) == 7 * 60

    def test_la_pause_est_prise_d_abord_sur_le_jour(self):
        # Cartol, 5 h-13 h 15 pour 7 h : l'heure de 5 h à 6 h reste de nuit.
        assert minutes_de_nuit_du_poste("05:00", "13:15", 7.0) == 60

    def test_pause_qui_deborde_sur_la_nuit(self):
        # 18 h-2 h pour 5 h : 3 h de pause, 2 h de jour → 1 h retirée de la nuit.
        assert minutes_de_nuit_du_poste("18:00", "02:00", 5.0, *NUIT) == 5 * 60

    def test_sans_depart_le_poste_court_sur_les_heures_faites(self):
        assert minutes_de_nuit_du_poste("20:12", None, 7.0, *NUIT) == 7 * 60
        assert minutes_de_nuit_du_poste("22:00", None, 7.0, *NUIT) == 6 * 60

    def test_sans_heures_l_amplitude_reste(self):
        assert minutes_de_nuit_du_poste("21:00", "05:00", None) == 7 * 60

    def test_poste_de_jour_rien(self):
        assert minutes_de_nuit_du_poste("12:00", "20:00", 7.5, *NUIT) == 0
        assert minutes_de_nuit_du_poste("04:00", None, 7.0, *NUIT) == 0

    def test_jour_a_zero_heure_rien(self):
        assert minutes_de_nuit_du_poste("20:00", "03:15", 0, *NUIT) == 0


def _semaine(arrivees: dict[date, str | None], heures: float = 7.0):
    prevu = {j: {"jour": j.day, "type": "travail", "heures_prevues": heures} for j in SEMAINE}
    reel = {}
    for j in SEMAINE:
        entree = {"jour": j.day, "type": "travail", "heures_faites": heures}
        if arrivees.get(j):
            entree["debut"] = arrivees[j]
        reel[j] = entree
    return prevu, reel


class TestLaFenetre:
    def test_lewis_quatre_arrivees_et_un_jour_repris_de_la_semaine(self):
        # J.-R.V., octobre : 20:00 × 3, 20:12, et le 23/10 sans arrivée.
        arrivees = dict(zip(SEMAINE[:4], ["20:00", "20:00", "20:00", "20:12"]))
        prevu, reel = _semaine(arrivees)
        res = heures_de_nuit_des_pointages(prevu, reel, DEBUT, FIN, *NUIT)
        assert res["heures"] == 35.0
        assert res["repris_de_la_semaine"] == ["2026-10-23"]
        assert res["dates_sans_heure_d_arrivee"] == []

    def test_un_seul_badge_ne_tranche_pas_la_semaine(self):
        prevu, reel = _semaine({SEMAINE[0]: "20:00"})
        res = heures_de_nuit_des_pointages(prevu, reel, DEBUT, FIN, *NUIT)
        assert res["heures"] == 7.0
        assert len(res["dates_sans_heure_d_arrivee"]) == 4

    def test_une_semaine_melangee_ne_reprend_rien(self):
        prevu, reel = _semaine({SEMAINE[0]: "20:00", SEMAINE[1]: "12:00", SEMAINE[2]: "20:00"})
        res = heures_de_nuit_des_pointages(prevu, reel, DEBUT, FIN, *NUIT)
        assert res["heures"] == 14.0
        assert res["repris_de_la_semaine"] == []
        assert res["dates_sans_heure_d_arrivee"] == ["2026-10-22", "2026-10-23"]

    def test_une_semaine_de_jour_ne_donne_rien(self):
        prevu, reel = _semaine({j: "12:00" for j in SEMAINE[:3]})
        res = heures_de_nuit_des_pointages(prevu, reel, DEBUT, FIN, *NUIT)
        assert res["heures"] == 0
        assert res["dates_sans_heure_d_arrivee"] == []

    def test_un_badge_arrivee_egale_depart_ne_fait_pas_une_nuit(self):
        # LEWIS, 23/09 : 15:45-15:45 pour 7 h, dans une semaine de jour.
        prevu, reel = _semaine({SEMAINE[0]: "08:00", SEMAINE[1]: "15:45", SEMAINE[2]: "08:00"})
        reel[SEMAINE[1]]["fin"] = "15:45"
        res = heures_de_nuit_des_pointages(prevu, reel, DEBUT, FIN, *NUIT)
        assert res["heures"] == 0

    def test_un_jour_hors_du_prevu_ne_reprend_jamais(self):
        arrivees = dict(zip(SEMAINE[:4], ["20:00"] * 4))
        prevu, reel = _semaine(arrivees)
        prevu[SEMAINE[4]] = {"jour": SEMAINE[4].day, "type": "repos", "heures_prevues": 0}
        res = heures_de_nuit_des_pointages(prevu, reel, DEBUT, FIN, *NUIT)
        assert res["heures"] == 28.0


REGLE_LEWIS = {
    "rule_type": "per_night_hour",
    "label": "Majoration heures de nuit 25 %",
    "amount": None,
    "rate": None,
    "conditions": {
        "nuit_de": "20:00",
        "nuit_a": "04:00",
        "majoration_pct": 25,
        "depuis_les_pointages": True,
        "exclure_cadres": True,
        "exclure_alternants": True,
        "exclure_forfait_jours": True,
    },
}


class TestLaRegleLewis:
    def _brancher(self, monkeypatch, fiche, prevu, reel):
        _brancher(monkeypatch, REGLE_LEWIS, fiche, prevu, reel)
        monkeypatch.setattr(gm, "_bornes_variables", lambda cid, a, m: (DEBUT, FIN))
        monkeypatch.setattr(gm, "_shift_payroll_summary", lambda *a, **k: {})
        import app.modules.planning.application.shift_payroll_aggregation as agg

        monkeypatch.setattr(agg, "aggregate_shift_payroll_metrics", lambda *a, **k: {})

    def test_profil_aux_heures_35_h_a_25_pourcent(self, monkeypatch):
        arrivees = dict(zip(SEMAINE[:4], ["20:00", "20:00", "20:00", "20:12"]))
        prevu, reel = _semaine(arrivees)
        self._brancher(monkeypatch, FICHE, prevu, reel)
        res = gm.generate_monthly_variables("c", 2026, 10, dry_run=True)
        (ligne,) = res["preview"]
        taux = round(resolve_hourly_rate(FICHE) * 25 / 100, 4)
        assert ligne["quantity"] == 35.0
        assert ligne["amount"] == round(taux * 35, 2)

    def test_le_taux_de_lewis_donne_168_75(self):
        # 35 h × 19,2853 × 25 % (taux d'octobre de J.-R.V.).
        assert round(round(19.2853 * 25 / 100, 4) * 35, 2) == 168.75

    @pytest.mark.parametrize(
        "fiche",
        [
            {**FICHE, "is_forfait_jour": True},
            {**FICHE, "statut": "Cadre"},
            {**FICHE, "contract_type": "Apprentissage"},
        ],
    )
    def test_forfait_jours_cadres_et_alternants_exclus(self, monkeypatch, fiche):
        prevu, reel = _semaine(dict.fromkeys(SEMAINE, "20:00"))
        self._brancher(monkeypatch, fiche, prevu, reel)
        assert gm.generate_monthly_variables("c", 2026, 10, dry_run=True)["preview"] == []


SAISIE_NUIT = {
    "name": "Majoration heures de nuit 25 %",
    "description": "Auto: majoration_heures_de_nuit_25",
    "amount": 168.75,
    "payroll_quantity": 35,
    "is_socially_taxed": True,
    "is_taxable": True,
}


class TestLaLigneDuBulletin:
    SAISIE = SAISIE_NUIT

    def test_base_et_taux_d_une_variable_generee(self):
        assert base_et_taux_d_une_variable(self.SAISIE) == {
            "base_et_taux": {"quantite": 35.0, "taux": 4.8214}
        }
        entree = entree_de_prime(self.SAISIE)
        assert entree["base_et_taux"]["quantite"] * entree["base_et_taux"]["taux"] == pytest.approx(
            168.75, abs=0.005
        )

    def test_une_saisie_a_la_main_garde_sa_ligne(self):
        assert base_et_taux_d_une_variable({**self.SAISIE, "description": "saisie RH"}) == {}
        assert base_et_taux_d_une_variable({**self.SAISIE, "payroll_quantity": None}) == {}

    def test_un_montant_corrige_a_la_main_n_affiche_pas_de_taux(self):
        assert base_et_taux_d_une_variable({**self.SAISIE, "manual_override": True}) == {}


class TestLeSalaireDuMois:
    """Octobre relu après le SMIC du 01/12/2026 porté sur la fiche : la
    majoration se calcule au salaire d'octobre (historique de salaire), celui
    que le bulletin paie (F6, 05/12/2026)."""

    def test_un_mois_passe_garde_son_taux_horaire(self, monkeypatch):
        from unittest.mock import MagicMock

        arrivees = dict(zip(SEMAINE[:4], ["20:00", "20:00", "20:00", "20:12"]))
        prevu, reel = _semaine(arrivees)
        fiche = {**FICHE, "salaire_de_base": {"valeur": 1897.39}}
        TestLaRegleLewis()._brancher(monkeypatch, fiche, prevu, reel)
        historique = MagicMock()
        historique.select.return_value = historique
        historique.eq.return_value = historique
        historique.in_.return_value = historique
        historique.order.return_value = historique
        historique.range.return_value = historique
        historique.execute.return_value = MagicMock(
            data=[
                {
                    "id": "h1",
                    "employee_id": fiche["id"],
                    "effective_date": "2026-12-01",
                    "ancien_salaire": {"valeur": 1867.06},
                    "nouveau_salaire": {"valeur": 1897.39},
                }
            ]
        )
        employes = gm.supabase.table.return_value
        gm.supabase.table.side_effect = lambda nom: historique if nom == "salary_history" else employes

        res = gm.generate_monthly_variables("c", 2026, 10, dry_run=True)

        (ligne,) = res["preview"]
        # 1 867,06 / 151,67 = 12,3103 €/h ; 25 % : 3,0776 € ; 35 h : 107,72 €
        # (109,47 € au salaire de la fiche, 1 897,39 €).
        taux = round(resolve_hourly_rate({**fiche, "salaire_de_base": 1867.06}) * 25 / 100, 4)
        assert ligne["amount"] == round(taux * 35, 2) == 107.72
