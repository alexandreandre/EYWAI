"""Statut handicapé, contribution et médailles : lus par la RH seulement."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.modules.oeth_settings.api import router as oeth
from app.modules.work_medals.api import router as medailles


def _compte(rh: bool):
    return SimpleNamespace(
        id="u",
        active_company_id="co",
        is_platform_admin=False,
        has_access_to_company=lambda _c: True,
        has_rh_access_in_company=lambda _c: rh,
        get_role_in_company=lambda _c: "rh" if rh else "collaborateur",
    )


LECTURES = [
    lambda u: oeth.get_settings(current_user=u),
    lambda u: oeth.get_compliance(current_user=u),
    lambda u: oeth.get_employee_boeth("emp", current_user=u),
    lambda u: oeth.get_employee_boeth_history("emp", current_user=u),
    lambda u: oeth.get_annual_review(2026, current_user=u),
    lambda u: oeth.get_dsn_payload(2026, current_user=u),
    lambda u: medailles.get_settings_route(current_user=u),
    lambda u: medailles.list_cases_route(status=None, medal_level=None, current_user=u),
    lambda u: medailles.summary_route(current_user=u),
    lambda u: medailles.employee_cases_route("emp", current_user=u),
]


@pytest.mark.parametrize("lire", LECTURES)
def test_un_salarie_ne_lit_rien(lire):
    with pytest.raises(HTTPException) as refus:
        lire(_compte(rh=False))
    assert refus.value.status_code == 403


def test_la_rh_lit(monkeypatch):
    monkeypatch.setattr(oeth.queries, "get_employee_boeth", lambda e, c: (e, c))
    monkeypatch.setattr(
        oeth.access_control_service, "assert_employee_in_company", lambda *_: None
    )
    monkeypatch.setattr(medailles.queries, "list_work_medal_cases", lambda c, **_: [c])
    assert oeth.get_employee_boeth("emp", current_user=_compte(rh=True)) == ("emp", "co")
    assert medailles.list_cases_route(
        status=None, medal_level=None, current_user=_compte(rh=True)
    ) == ["co"]
