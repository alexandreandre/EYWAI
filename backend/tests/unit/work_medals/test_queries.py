"""Tests lecture médailles du travail : lire n'écrit rien."""

from __future__ import annotations

from unittest.mock import patch

from app.modules.work_medals.application import queries
from app.modules.work_medals.schemas.responses import WorkMedalSettings

REPO = "app.modules.work_medals.application.queries.work_medal_cases_repository"


def _ecritures(repo) -> list:
    return [
        appel
        for appel in repo.method_calls
        if appel[0].split(".")[-1] not in {
            "list_by_company", "list_by_employee", "count_by_status", "get_by_id",
        }
    ]


def test_list_cases_awaiting_rh_includes_legacy_statuses():
    with patch(REPO) as repo:
        repo.list_by_company.return_value = []
        queries.list_work_medal_cases("company-1", status="awaiting_rh")
    repo.list_by_company.assert_called_once_with(
        "company-1",
        status=None,
        statuses=["awaiting_rh", "awaiting_employee"],
        medal_level=None,
    )
    assert _ecritures(repo) == []


def test_summary_counts_legacy_without_writing():
    settings = WorkMedalSettings(company_id="company-1", enabled=True, tiers=[])
    with (
        patch(
            "app.modules.work_medals.application.queries.get_work_medal_settings",
            return_value=settings,
        ),
        patch(REPO) as repo,
    ):
        repo.count_by_status.side_effect = [2, 1]
        summary = queries.get_work_medal_summary("company-1")
    assert repo.count_by_status.call_args_list[0].args == (
        "company-1",
        ["awaiting_rh", "awaiting_employee"],
    )
    assert summary.awaiting_rh == 2
    assert summary.total_actionable == 2
    assert _ecritures(repo) == []


def test_employee_cases_read_once_without_writing():
    with patch(REPO) as repo:
        repo.list_by_employee.return_value = []
        assert queries.list_employee_work_medal_cases("emp-1") == []
    repo.list_by_employee.assert_called_once_with("emp-1")
    assert _ecritures(repo) == []
