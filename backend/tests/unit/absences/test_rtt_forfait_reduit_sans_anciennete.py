"""Droit RTT d'une année : forfait de la fiche, puis celui de la société."""
from unittest.mock import patch

import pytest

from app.modules.absences.application import queries
from app.modules.absences.domain.cp_seniority import EmployeeCpSeniorityContext
from app.modules.absences.domain.leave_policy import LeavePolicySettings

POLITIQUE = LeavePolicySettings(rtt_use_forfait_jours_formula=True, rtt_forfait_annual_days=216)


def _base(jours, *, annee=2026, apres_anciennete=None):
    ctx = EmployeeCpSeniorityContext(
        hire_date=None, is_forfait_jour=True, statut="Cadre", forfait_annual_days_override=jours
    )
    with patch.object(
        queries, "get_forfait_annual_days_adjusted", return_value=apres_anciennete
    ), patch(
        "app.modules.absences.application.cp_seniority_queries.load_employee_cp_seniority_context",
        return_value=ctx,
    ), patch(
        "app.modules.absences.application.leave_settings_queries._load_observed_holiday_ids",
        return_value=None,
    ):
        return queries._resolve_employee_rtt_base("e", "c", annee, POLITIQUE)


def test_le_forfait_de_43_jours_suit_le_temps_de_travail():
    plein = _base(None)
    assert _base(43.0) == pytest.approx(round(plein * 43 / 216, 2))


def test_sans_forfait_sur_la_fiche_celui_de_la_societe():
    assert _base(None) == _base(216.0)


def test_des_2027_les_conges_d_anciennete_ne_changent_plus_les_rtt():
    # 3 jours d'ancienneté : 3 congés en plus, 3 jours de forfait en moins. Le
    # nombre de RTT ne bouge pas (Quadra, janvier 2026 : le même pour tous).
    assert _base(None, annee=2027, apres_anciennete=213) == _base(None, annee=2027) == 13


def test_2026_garde_le_calcul_sur_lequel_les_reprises_sont_calees():
    assert _base(None, annee=2026, apres_anciennete=213) == _base(None, annee=2026) + 3
