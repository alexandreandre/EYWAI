"""Poser une même absence à plusieurs salariés (séance du 04/12 : le pont du
12 et du 13, payé en CP). Mêmes contrôles que la création unitaire ; la
réponse dit, salarié par salarié, ce qui est créé et ce qui est refusé."""

from unittest.mock import patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.main import app
from app.modules.users.schemas.responses import CompanyAccess, User

_SOCIETE = "aaaaaaaa-1111-1111-1111-111111111111"
_A = "cccccccc-3333-3333-3333-333333333331"
_B = "cccccccc-3333-3333-3333-333333333332"
_C = "cccccccc-3333-3333-3333-333333333333"


def _utilisateur(role: str) -> User:
    return User(
        id="dddddddd-4444-4444-4444-444444444444", email="rh@societe-a.fr",
        first_name="Rita", last_name="Aitch", is_platform_admin=False, is_group_admin=False,
        accessible_companies=[CompanyAccess(company_id=_SOCIETE, company_name="Société A", role=role, is_primary=True)],
        active_company_id=_SOCIETE,
    )


@pytest.fixture
def client_rh():
    app.dependency_overrides[get_current_user] = lambda: _utilisateur("rh")
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def client_salarie():
    app.dependency_overrides[get_current_user] = lambda: _utilisateur("collaborateur")
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


_PONT = {"type": "conge_paye", "selected_days": ["2026-11-12", "2026-11-13"]}


def test_chaque_salarie_passe_par_la_creation_unitaire_et_le_refus_est_dit(client_rh):
    appels = []

    def creer(demande, utilisateur):
        appels.append(demande)
        if demande.employee_id == _B:
            raise HTTPException(status_code=400, detail="Impossible de créer une demande d'absence après le dernier jour travaillé (31/10/2026).")
        if demande.employee_id == _C:
            return {"id": "abs-c", "avertissement": "Solde de congés payés insuffisant"}
        return {"id": "abs-a"}

    with patch("app.modules.absences.api.router._creer_une_demande", side_effect=creer):
        reponse = client_rh.post(
            "/api/absences/requests/bulk",
            json={**_PONT, "employee_ids": [_A, _B, _C, _A]},
        )

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert corps["crees"] == 2 and corps["refuses"] == 1
    # Un salarié en double n'est posé qu'une fois.
    assert [d.employee_id for d in appels] == [_A, _B, _C]
    assert all(d.type == "conge_paye" and [j.isoformat() for j in d.selected_days] == _PONT["selected_days"] for d in appels)
    par_salarie = {r["employee_id"]: r for r in corps["resultats"]}
    assert par_salarie[_A] == {"employee_id": _A, "statut": "cree", "absence_id": "abs-a", "raison": None, "avertissement": None}
    assert par_salarie[_B]["statut"] == "refuse"
    assert "après le dernier jour travaillé" in par_salarie[_B]["raison"]
    assert par_salarie[_C]["avertissement"] == "Solde de congés payés insuffisant"


def test_une_panne_pour_un_salarie_n_arrete_pas_les_autres(client_rh):
    def creer(demande, utilisateur):
        if demande.employee_id == _A:
            raise RuntimeError("panne")
        return {"id": "abs-b"}

    with patch("app.modules.absences.api.router._creer_une_demande", side_effect=creer):
        reponse = client_rh.post("/api/absences/requests/bulk", json={**_PONT, "employee_ids": [_A, _B]})

    corps = reponse.json()
    assert reponse.status_code == 200
    assert corps["resultats"][0] == {
        "employee_id": _A, "statut": "refuse", "absence_id": None,
        "raison": "La demande n'a pas été enregistrée.", "avertissement": None,
    }
    assert corps["resultats"][1]["statut"] == "cree"


def test_reserve_a_la_rh(client_salarie):
    with patch("app.modules.absences.api.router._creer_une_demande") as creer:
        reponse = client_salarie.post("/api/absences/requests/bulk", json={**_PONT, "employee_ids": [_A]})
    assert reponse.status_code == 403
    creer.assert_not_called()


def test_sans_salarie_ou_demande_invalide_rien_n_est_cree(client_rh):
    with patch("app.modules.absences.api.router._creer_une_demande") as creer:
        vide = client_rh.post("/api/absences/requests/bulk", json={**_PONT, "employee_ids": []})
        demi_hors_jours = client_rh.post(
            "/api/absences/requests/bulk",
            json={**_PONT, "employee_ids": [_A], "demi_journees": {"2026-11-20": "matin"}},
        )
    assert vide.status_code == 422
    assert demi_hors_jours.status_code == 422
    creer.assert_not_called()
