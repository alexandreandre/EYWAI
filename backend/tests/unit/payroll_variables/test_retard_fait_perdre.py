"""Un retard fait perdre la prime (cliente du 03/12/2026, Mont Blanc Composite).

« Si retard, la prime assiduité de 50 € saute, et pour ceux qui commencent à 4 h
la prime présence de 5 € par jour saute aussi. » Condition `retard_fait_perdre`
de la règle : absente, rien ne change.
"""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

from app.modules.payroll_variables.application import generate_monthly as gm
from app.modules.payroll_variables.domain.assiduite import (
    evaluer_assiduite_des_semaines,
    evaluer_assiduite_du_mois,
)
from app.modules.payroll_variables.domain.jours_travailles import detail_jours_travailles
from app.modules.payroll_variables.domain.rules import conditions_du_type
from tests.unit.payroll_variables.test_primes_de_pointage import FICHE, _brancher

pytestmark = pytest.mark.unit

DEBUT, FIN = date(2026, 10, 1), date(2026, 10, 31)
#: Prime de présence de Mont Blanc : poste de 4 h.
PRESENCE = [{"de": "03:00", "a": "04:00"}]


def _mois(**particuliers):
    """Octobre au poste de 4 h (arrivée 3 h 52). `j7={...}` : le réel du 7."""
    prevu, reel = {}, {}
    jour = DEBUT
    while jour <= FIN:
        if jour.weekday() < 5:
            prevu[jour] = {"jour": jour.day, "type": "travail", "heures_prevues": 8.0}
            reel[jour] = {
                "jour": jour.day,
                "type": "travail",
                "heures_faites": 8.0,
                "debut": "03:52",
                "arrondi": {"debut": "04:00", "retard": 0, "heures": 8.0},
                **particuliers.get(f"j{jour.day}", {}),
            }
        jour += timedelta(days=1)
    return prevu, reel


RETARD_7 = {"j7": {"debut": "04:12", "arrondi": {"debut": "04:00", "retard": 12, "heures": 8.0}}}
PERMIS_7 = {"j7": {"debut": "04:03", "arrondi": {"debut": "04:00", "retard": 0, "heures": 8.0}}}


class TestAssiduite:
    def _mois(self, calendrier, **kw):
        prevu, reel = calendrier
        return evaluer_assiduite_du_mois(prevu, reel, set(), DEBUT, FIN, montant=50, **kw)

    def test_un_retard_fait_perdre_la_prime_du_mois(self):
        resultat = self._mois(_mois(**RETARD_7), retard_fait_perdre=True)

        assert resultat["amount"] == 0
        assert resultat["details"]["perdue"] == [{"jour": "2026-10-07", "motif": "retard"}]

    def test_sans_la_condition_rien_ne_change(self):
        assert self._mois(_mois(**RETARD_7))["amount"] == 50

    def test_sans_retard_la_prime_reste(self):
        assert self._mois(_mois(**PERMIS_7), retard_fait_perdre=True)["amount"] == 50

    def test_un_retard_retire_a_la_main_rend_la_prime(self):
        calendrier = _mois(j7={"debut": "04:12", "arrondi": {"retard": False, "a_la_main": True}})
        assert self._mois(calendrier, retard_fait_perdre=True)["amount"] == 50

    def test_un_retard_marque_a_la_main_la_fait_perdre(self):
        calendrier = _mois(j7={"arrondi": {"retard": True, "a_la_main": True}})
        assert self._mois(calendrier, retard_fait_perdre=True)["amount"] == 0

    def test_a_la_semaine_seule_la_semaine_du_retard_se_perd(self):
        prevu, reel = _mois(**RETARD_7)
        resultat = evaluer_assiduite_des_semaines(
            prevu, reel, set(), DEBUT, FIN, montant_par_semaine=6, retard_fait_perdre=True
        )
        perdues = [s for s in resultat["details"]["weeks"] if not s["eligible"]]
        assert perdues == [
            {"monday": "2026-10-05", "eligible": False, "reason": "retard", "jours": ["2026-10-07"]}
        ]


class TestPresence:
    def _jours(self, calendrier, **kw):
        prevu, reel = calendrier
        return detail_jours_travailles(prevu, reel, set(), DEBUT, FIN, plages_debut=PRESENCE, **kw)

    def test_un_retard_fait_perdre_la_prime_du_jour_seulement(self):
        detail = self._jours(_mois(**RETARD_7), retard_fait_perdre=True)

        assert detail["jours"] == 21
        assert detail["dates_en_retard"] == ["2026-10-07"]

    def test_quatre_minutes_ou_moins_gardent_la_prime(self):
        assert self._jours(_mois(**PERMIS_7), retard_fait_perdre=True)["jours"] == 22
        # Sans la condition : 4 h 03 pointé reste hors de la plage 3 h - 4 h, comme avant.
        assert self._jours(_mois(**PERMIS_7))["jours"] == 21

    def test_un_retard_a_un_autre_poste_ne_concerne_pas_cette_prime(self):
        calendrier = _mois(j7={"debut": "06:12", "arrondi": {"debut": "06:00", "retard": 12}})
        detail = self._jours(calendrier, retard_fait_perdre=True)

        assert detail["jours"] == 21
        assert detail["dates_en_retard"] == []

    def test_un_retard_sans_arrivee_connue_fait_perdre_le_jour(self):
        calendrier = _mois(j7={"debut": None, "arrondi": {"retard": True, "a_la_main": True}})
        detail = self._jours(calendrier, retard_fait_perdre=True)

        assert detail["jours"] == 21
        assert detail["dates_en_retard"] == ["2026-10-07"]

    def test_sans_la_condition_rien_ne_change(self):
        calendrier = _mois(j7={"debut": "03:58", "arrondi": {"debut": "04:00", "retard": True}})
        detail = self._jours(calendrier)

        assert detail["jours"] == 22
        assert detail["dates_en_retard"] == []


class TestGeneration:
    def _generer(self, monkeypatch, regle, calendrier, **kw) -> tuple[dict, MagicMock]:
        repo = _brancher(monkeypatch, regle, FICHE, *calendrier)
        return gm.generate_monthly_variables("c", 2026, 10, **kw), repo

    def _assiduite(self, **conditions):
        return {
            "rule_type": "per_week_without_absence",
            "label": "Prime d'assiduité",
            "amount": 50,
            "conditions": {"periode_assiduite": "mois", **conditions},
        }

    def _presence(self, **conditions):
        return {
            "rule_type": "per_worked_day",
            "label": "Prime de présence",
            "amount": 5,
            "conditions": {"plages_debut": PRESENCE, **conditions},
        }

    @pytest.mark.parametrize(("conditions", "attendu"), [({}, 50), ({"retard_fait_perdre": True}, 0)])
    def test_assiduite(self, monkeypatch, conditions, attendu):
        res, _ = self._generer(
            monkeypatch, self._assiduite(**conditions), _mois(**RETARD_7), dry_run=True
        )
        assert res["preview"][0]["amount"] == attendu

    @pytest.mark.parametrize(
        ("conditions", "attendu"), [({}, 22 * 5), ({"retard_fait_perdre": True}, 21 * 5)]
    )
    def test_presence(self, monkeypatch, conditions, attendu):
        # Arrivée à 3 h 58, marquée en retard à la main.
        calendrier = _mois(j7={"debut": "03:58", "arrondi": {"retard": True, "a_la_main": True}})
        res, _ = self._generer(monkeypatch, self._presence(**conditions), calendrier, dry_run=True)
        assert res["preview"][0]["amount"] == attendu


def test_la_condition_se_garde_sur_ses_deux_types_de_regle():
    for type_de_regle in ("per_week_without_absence", "per_worked_day"):
        assert conditions_du_type(type_de_regle, {"retard_fait_perdre": True}) == {"retard_fait_perdre": True}
    assert conditions_du_type("fixed_monthly", {"retard_fait_perdre": True}) == {}
