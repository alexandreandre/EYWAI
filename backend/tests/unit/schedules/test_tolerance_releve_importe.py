"""Tolérance de pointage sur un relevé importé (F13, 05/12/2026).

LEWIS, octobre 2026 : le réglage de la société paie le théorique quand le
pointé s'en écarte de 30 min au plus (`within_tolerance_pay_theoretical`). Les
badges (badgeuse) suivaient la règle ; le relevé importé (paires de badges
d'un tableur) écrivait le pointé, 6,75 h pour un poste de 7 h commencé à
08:15. Le moteur en tirait une « absence injustifiée » de 0,25 h que l'ancien
logiciel ne retenait pas. Même règle pour un relevé importé : au-delà de la
tolérance, rien ne change.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from app.modules.schedules.application.timesheet_import.commit_service import (
    _upsert_employees_for_month,
    _upsert_employees_for_month_fast,
)
from app.modules.schedules.domain.punch_accounting_entities import (
    PunchAccountingSettings,
)
from app.modules.schedules.domain.punch_accounting_rules import (
    heures_du_releve_dans_la_tolerance,
)
from app.modules.schedules.schemas.persist import PersistTimesheetEmployee

pytestmark = pytest.mark.unit

LEWIS = PunchAccountingSettings(enabled=True, tolerance_minutes=30, within_tolerance_pay_theoretical=True)
_STATUT = "app.modules.schedules.application.timesheet_import.commit_service.get_employee_company_and_statut"


@pytest.mark.parametrize(
    ("heures", "attendu"),
    [
        pytest.param(6.75, 7.0, id="retard-15-min"),
        pytest.param(6.5, 7.0, id="retard-30-min"),
        pytest.param(6.25, 6.25, id="retard-45-min-rien-ne-change"),
        pytest.param(5.25, 5.25, id="retard-1-h-45-rien-ne-change"),
        pytest.param(7.25, 7.0, id="15-min-de-plus"),
        pytest.param(7.75, 7.75, id="45-min-de-plus-rien-ne-change"),
        pytest.param(0.0, 0.0, id="absent"),
        pytest.param(None, None, id="sans-valeur"),
    ],
)
def test_la_regle_de_la_societe(heures, attendu):
    assert heures_du_releve_dans_la_tolerance(heures, 7.0, LEWIS) == attendu


@pytest.mark.parametrize(
    "reglage",
    [
        PunchAccountingSettings(enabled=False),
        PunchAccountingSettings(enabled=True, within_tolerance_pay_theoretical=False),
        None,
    ],
)
def test_sans_la_regle_le_pointe_reste(reglage):
    assert heures_du_releve_dans_la_tolerance(6.75, 7.0, reglage) == 6.75


def test_sans_heures_prevues_le_pointe_reste():
    assert heures_du_releve_dans_la_tolerance(6.75, 0.0, LEWIS) == 6.75
    assert heures_du_releve_dans_la_tolerance(6.75, None, LEWIS) == 6.75


def _salarie(**jour):
    return PersistTimesheetEmployee.model_validate(
        {
            "employee_id": "e1",
            "days": [
                {"jour": 1, "heures": 6.75, "type": "travail", "nature": "reel", **jour},
                {"jour": 2, "heures": 5.25, "type": "travail", "nature": "reel"},
            ],
        }
    )


def _existant():
    return {
        "e1": {
            "planned_calendar": {
                "calendrier_prevu": [
                    {"jour": 1, "type": "travail", "heures_prevues": 7.0},
                    {"jour": 2, "type": "travail", "heures_prevues": 7.0},
                ]
            },
            "actual_hours": {"calendrier_reel": []},
        }
    }


def _reel(payload):
    return {e["jour"]: e.get("heures_faites") for e in payload["actual_hours"]["calendrier_reel"]}


@patch(_STATUT, return_value=("c1", "Non-Cadre"))
def test_l_import_paie_le_theorique_dans_la_tolerance(_statut):
    payloads, *_ = _upsert_employees_for_month(
        company_id="c1",
        year=2026,
        month=10,
        employees=[_salarie()],
        existing_rows=_existant(),
        reglage_pointage=LEWIS,
    )
    # Le 01 (retard de 15 min) : 7 h ; le 02 (1 h 45) : rien ne change.
    assert _reel(payloads[0]) == {1: 7.0, 2: 5.25}


def test_l_import_rapide_paie_le_theorique_dans_la_tolerance():
    payloads, *_ = _upsert_employees_for_month_fast(
        company_id="c1",
        year=2026,
        month=10,
        employees=[_salarie()],
        existing_rows=_existant(),
        employee_company_ids={"e1": "c1"},
        au_forfait=set(),
        reglage_pointage=LEWIS,
    )
    assert _reel(payloads[0]) == {1: 7.0, 2: 5.25}


def test_des_heures_retenues_par_le_fichier_restent():
    """Le client a tranché dans son fichier (colonne d'heures retenues, L16) :
    la tolérance ne les remplace pas."""
    payloads, *_ = _upsert_employees_for_month_fast(
        company_id="c1",
        year=2026,
        month=10,
        employees=[_salarie(heures_fixees_par_fichier=True)],
        existing_rows=_existant(),
        employee_company_ids={"e1": "c1"},
        au_forfait=set(),
        reglage_pointage=LEWIS,
    )
    assert _reel(payloads[0])[1] == 6.75


@patch("app.modules.schedules.application.timesheet_import.commit_service.schedule_repository")
@patch("app.modules.schedules.application.timesheet_import.commit_service.timesheet_import_repository")
@patch(_STATUT, return_value=("c1", "Non-Cadre"))
def test_l_enregistrement_d_un_lot_lit_le_reglage_de_la_societe(_statut, mock_repo, mock_sched, monkeypatch):
    from app.modules.schedules.application.timesheet_import import commit_service
    from app.modules.schedules.schemas.ai import (
        AiCalendarProposalResponse,
        AiDayEntry,
        AiEmployeeProposal,
    )
    from app.modules.schedules.schemas.timesheet_import import (
        TimesheetImportCommitRequest,
    )

    lus: list[str] = []
    monkeypatch.setattr(commit_service, "_reglage_de_pointage", lambda cid: lus.append(cid) or LEWIS)
    mock_repo.get_batch.return_value = {
        "id": "b1",
        "company_id": "c1",
        "status": "previewed",
        "file_hash": "h",
        "preview_json": AiCalendarProposalResponse(
            year=2026,
            month=10,
            source="test",
            employees=[
                AiEmployeeProposal(
                    raw_name="FICTIF",
                    employee_id="e1",
                    days=[AiDayEntry(jour=1, heures=6.75, type="travail", nature="reel")],
                    review_status="ok",
                    match_confidence="high",
                )
            ],
        ).model_dump(mode="json"),
        "summary_json": {},
    }
    mock_sched.list_schedules_for_employees.return_value = _existant()

    commit_service.commit_batch_bulk("b1", company_id="c1", request=TimesheetImportCommitRequest())

    (payloads,), _ = mock_sched.bulk_upsert_schedules.call_args
    assert lus == ["c1"]
    assert _reel(payloads[0])[1] == 7.0
