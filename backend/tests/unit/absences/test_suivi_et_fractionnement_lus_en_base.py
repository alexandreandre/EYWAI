"""Ce que le calcul des congés lit en base : le début du suivi de la société et
les jours de fractionnement validés."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.absences.infrastructure import leave_settings_repository as repo

pytestmark = pytest.mark.unit


class _Table:
    def __init__(self, lignes):
        self.lignes = lignes

    def __getattr__(self, nom):
        if nom == "not_":
            return self
        return lambda *a, **k: self

    def execute(self):
        return SimpleNamespace(data=self.lignes)


def _base(monkeypatch, tables: dict) -> list[str]:
    lues: list[str] = []

    def table(nom):
        lues.append(nom)
        return _Table(tables.get(nom, []))

    monkeypatch.setattr(repo, "supabase", SimpleNamespace(table=table))
    repo.oublier_les_conventions()
    return lues


DROIT = {"employee_id": "e1", "company_id": "c1", "grant_year": 2026, "days_granted": 2}


def test_la_politique_porte_la_plus_ancienne_reprise(monkeypatch):
    _base(monkeypatch, {
        "company_leave_settings": [{"cp_carryover_enabled": True}],
        "employee_leave_adjustments": [{"cp_opening_reference_date": "2026-05-31"}],
    })
    assert repo.get_leave_policy("c1").cp_suivi_depuis == date(2026, 5, 31)


def test_sans_report_le_debut_du_suivi_ne_se_lit_pas(monkeypatch):
    lues = _base(monkeypatch, {"company_leave_settings": [{"cp_carryover_enabled": False}]})

    assert repo.get_leave_policy("c1").cp_suivi_depuis is None
    assert "employee_leave_adjustments" not in lues


@pytest.mark.parametrize(
    "allume, case, attendu",
    [(True, None, ((date(2026, 11, 1), 2.0),)), (False, None, ()), (True, False, ())],
)
def test_le_fractionnement_valide_suit_la_case_et_le_reglage(monkeypatch, allume, case, attendu):
    _base(monkeypatch, {
        "employee_cp_fractionnement_grants": [DROIT],
        "company_cp_fractionnement_settings": [{"company_id": "c1", "fractionnement_enabled": allume}],
        "employees": [{"id": "e1", "cp_fractionnement_actif": case}],
    })

    assert repo.get_applicable_adjustment("e1", 2026).cp_fractionnement == attendu
    assert repo.get_applicable_adjustments_by_employees(["e1"], 2026).get(
        "e1", repo.EmployeeLeaveAdjustment.empty()
    ).cp_fractionnement == attendu


def test_sans_droit_valide_une_seule_lecture_de_plus(monkeypatch):
    lues = _base(monkeypatch, {})

    repo.get_applicable_adjustment("e1", 2026)

    assert lues == ["employee_leave_adjustments", "employee_cp_fractionnement_grants"]


def test_une_absence_ancienne_se_lit_depuis_la_reprise(monkeypatch):
    """Un jour non rémunéré de 2027 pèse encore sur le report lu en 2029."""
    from app.core import database
    from app.modules.absences.application import queries

    planning = [
        {"year": 2027, "month": 3, "planned_calendar": {"calendrier_prevu": [
            {"jour": 10, "type": "absence_non_remuneree", "heures_prevues": 0},
        ]}},
    ]
    monkeypatch.setattr(database, "supabase", SimpleNamespace(table=lambda nom: _Table(planning)))
    ref = date(2029, 7, 31)

    assert queries.jours_non_assimiles_au_planning("e1", ref) == frozenset()
    assert queries.jours_non_assimiles_au_planning("e1", ref, 6, date(2026, 6, 1)) == {date(2027, 3, 10)}
