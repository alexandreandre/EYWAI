"""Fin de la période de modulation (M1, 26/12/2026).

CCN métallurgie, art. 101.5.2 : en fin de période, les heures au-delà de la
moyenne sont payées en heures sup ; un manque ne réduit pas le salaire. Cartol :
période de 12 mois à partir de janvier (bulletins Quadra de 2026). Le bulletin
de décembre paie tout le solde positif et remet le compteur à 0.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from unittest.mock import patch

import pytest

from app.modules.modulation.application.payroll_hook import apply_modulation_hour_account_to_calendar
from app.modules.modulation.domain.compteur_reporte import (
    CODE_ALERTE_FIN_DE_PERIODE,
    alerte_fin_de_periode,
    compteur_du_mois,
    fin_de_periode_de_modulation,
)
from tests.unit.modulation.test_compteur_reporte import BILAN, CARTOL, FENETRE, HOOK, MOUVEMENTS

pytestmark = pytest.mark.unit


def _fins(settings, annee=2026):
    return [m for m in range(1, 13) if fin_de_periode_de_modulation(annee, m, settings)]


class TestPeriode:
    def test_cartol_douze_mois_depuis_janvier_finit_en_decembre(self):
        assert _fins(CARTOL) == [12]

    def test_un_mois_finit_chaque_mois(self):
        assert _fins(replace(CARTOL, reference_period_months=1)) == list(range(1, 13))

    def test_trois_mois_depuis_janvier(self):
        assert _fins(replace(CARTOL, reference_period_months=3)) == [3, 6, 9, 12]

    def test_six_mois_depuis_septembre(self):
        reglage = replace(CARTOL, reference_period_months=6, cycle_start_week_iso=date(2026, 9, 1))
        assert _fins(reglage) == []  # 2026 : la première période finit en février 2027
        assert fin_de_periode_de_modulation(2027, 2, reglage) is True
        assert fin_de_periode_de_modulation(2026, 2, reglage) is False

    def test_cinq_mois_comptes_depuis_le_depart(self):
        reglage = replace(CARTOL, reference_period_months=5, cycle_start_week_iso=date(2026, 9, 1))
        assert fin_de_periode_de_modulation(2027, 1, reglage) is True
        assert fin_de_periode_de_modulation(2027, 6, reglage) is True
        assert fin_de_periode_de_modulation(2027, 9, reglage) is False


class TestSolde:
    def test_le_positif_est_paye_et_le_compteur_revient_a_0(self):
        c = compteur_du_mois(14.0, 6.5, 1.25, 14.0, fin_de_periode=True)
        # 14 + 7,75 = 21,75 h payées, le 50 % du mois d'abord.
        assert (c.paye_25, c.paye_50, c.solde_apres) == (20.5, 1.25, 0.0)
        assert c.fin_de_periode and c.manque_efface == 0.0
        assert c.mouvement == -14.0

    def test_un_manque_est_efface_sans_retenue(self):
        c = compteur_du_mois(2.0, -7.01, 0.0, 14.0, fin_de_periode=True)
        assert (c.paye_25, c.paye_50, c.solde_apres, c.manque_efface) == (0.0, 0.0, 0.0, 5.01)

    def test_hors_fin_de_periode_rien_ne_change(self):
        c = compteur_du_mois(14.0, 6.5, 1.25, 14.0)
        assert (c.paye_25, c.paye_50, c.solde_apres, c.fin_de_periode) == (6.5, 1.25, 14.0, False)

    def test_toujours_au_compteur_garde_son_solde(self):
        c = compteur_du_mois(30.0, 4.0, 0.0, None, fin_de_periode=True)
        assert (c.paye_25, c.solde_apres, c.fin_de_periode) == (0.0, 34.0, False)

    def test_des_heures_saisies_a_la_main_font_foi(self):
        c = compteur_du_mois(14.0, 6.0, 0.0, 14.0, paye_impose=(3.0, 0.0), fin_de_periode=True)
        assert (c.paye_25, c.solde_apres) == (3.0, 17.0)


@pytest.fixture
def cartol():
    with (
        patch(f"{HOOK}.repo.get_modulation_settings", return_value=CARTOL),
        patch(f"{HOOK}.repo.list_movements_for_employee", return_value=list(MOUVEMENTS)),
        patch(f"{HOOK}.repo.insert_movement", return_value={"id": "mvt-1"}),
        patch(f"{HOOK}.sync_account_balance_cache"),
        patch(f"{HOOK}.sync_employee_modulation_counter"),
    ):
        yield


DECEMBRE = (date(2026, 11, 23), date(2026, 12, 27))


def _bulletin(mois, fenetre, override=None):
    with patch(f"{HOOK}.repo.get_hs_routing_override", return_value=override):
        _, _, r = apply_modulation_hour_account_to_calendar(
            "cartol", "s-be", 2026, mois, [], persister=False, bornes_variables=fenetre, bilan_des_semaines=BILAN
        )
    return r


def test_decembre_paie_tout_le_solde(cartol):
    r = _bulletin(12, DECEMBRE)
    # Solde d'avant 31,51 h (reprise de 14 h + crédit d'octobre) + 18,40 h : tout est payé.
    assert r.compteur_reporte["solde_avant"] == 31.51
    assert r.declaration_restante == (49.91, 0.0)
    assert r.compteur_reporte["solde_apres"] == 0.0
    assert r.compteur_reporte["fin_de_periode"] is True
    alerte = alerte_fin_de_periode(r.compteur_reporte)
    assert alerte["code"] == CODE_ALERTE_FIN_DE_PERIODE and not alerte["critique"]
    assert "49,91 h payées" in alerte["message"]


def test_octobre_ne_change_pas(cartol):
    r = _bulletin(10, FENETRE)
    assert r.declaration_restante == (18.4, 0.0)
    assert "fin_de_periode" not in r.compteur_reporte
    assert alerte_fin_de_periode(r.compteur_reporte) is None


def test_toujours_au_compteur_en_decembre_garde_et_alerte(cartol):
    r = _bulletin(12, DECEMBRE, override="account_all")
    assert r.declaration_restante == (0.0, 0.0)
    assert r.compteur_reporte["solde_apres"] == 49.91
    alerte = alerte_fin_de_periode(r.compteur_reporte)
    assert "49,91 h restent au compteur" in alerte["message"]
