"""Routes « Prolonger le CDD » et « Passer en CDI » : RH seulement, chaque geste tracé.

Le service est joué avec une fiche lue en base simulée : la mise à jour passe par
`update_employee`, qui reçoit les écritures des règles.
"""

from __future__ import annotations

from datetime import date
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.main import app
from app.modules.employees.application import contrat_en_cours as service
from app.modules.users.schemas.responses import CompanyAccess, User

pytestmark = pytest.mark.unit

_SOCIETE = "aaaaaaaa-1111-1111-1111-111111111111"
_FICHE = "cccccccc-3333-3333-3333-333333333333"
_ROUTER = "app.modules.employees.api.router"
_CDD = {
    "id": _FICHE,
    "company_id": _SOCIETE,
    "employment_status": "actif",
    "hire_date": "2026-09-21",
    "contract_type": "CDD",
    "contract_end_date": "2026-12-23",
    "specificites_paie": {},
    "classification_conventionnelle": {},
}


def _rh() -> User:
    return User(
        id="dddddddd-4444-4444-4444-444444444444",
        email="rh@societe-a.fr",
        first_name="Rita",
        last_name="Aitch",
        is_platform_admin=False,
        is_group_admin=False,
        accessible_companies=[
            CompanyAccess(company_id=_SOCIETE, company_name="Société A", role="rh", is_primary=True)
        ],
        active_company_id=_SOCIETE,
    )


@pytest.fixture
def client():
    app.dependency_overrides[get_current_user] = _rh
    try:
        with patch(f"{_ROUTER}._rh_employee", return_value=_SOCIETE) as garde:
            client = TestClient(app)
            client.garde = garde
            yield client
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def base():
    """La fiche lue, la mise à jour et la relecture, sans base."""
    with (
        patch.object(service, "_lire", return_value=dict(_CDD)) as lire,
        patch.object(service, "update_employee") as maj,
        patch.object(service, "get_employee_by_id", return_value={"id": _FICHE}),
    ):
        yield lire, maj


def test_prolonger_ecrit_la_fin_et_le_renouvellement_puis_trace(client, base):
    _, maj = base
    with patch(f"{_ROUTER}.log_audit_event") as audit:
        reponse = client.post(
            f"/api/employees/{_FICHE}/contract/renewal",
            json={"nouvelle_fin": "2027-03-31", "date_avenant": "2026-12-15"},
        )
    assert reponse.status_code == 200
    assert reponse.json() == {
        "message": "CDD prolongé jusqu'au 31/03/2027 (renouvellement 1).",
        "avertissements": [],
        "employee": {"id": _FICHE},
    }
    client.garde.assert_called_once()
    fiche_id, ecrit = maj.call_args[0]
    assert fiche_id == _FICHE
    assert ecrit["contract_end_date"] == "2027-03-31"
    assert ecrit["specificites_paie"]["historique_contrat"][0]["rang"] == 1
    assert audit.call_args.kwargs["action"] == "employee.contract.renewal"
    assert audit.call_args.kwargs["details"] == {
        "nouvelle_fin": "2027-03-31",
        "date_avenant": "2026-12-15",
        "avertissements": [],
    }


def test_prolonger_avec_un_avertissement_enregistre_et_le_dit(client, base):
    with patch(f"{_ROUTER}.log_audit_event"):
        reponse = client.post(
            f"/api/employees/{_FICHE}/contract/renewal",
            json={"nouvelle_fin": "2027-03-31", "date_avenant": "2026-12-28"},
        )
    assert reponse.status_code == 200
    assert "L1243-11" in reponse.json()["avertissements"][0]


def test_un_refus_garde_son_message_n_ecrit_rien_et_n_est_pas_trace(client, base):
    _, maj = base
    with patch(f"{_ROUTER}.log_audit_event") as audit:
        reponse = client.post(
            f"/api/employees/{_FICHE}/contract/renewal",
            json={"nouvelle_fin": "2026-12-20", "date_avenant": "2026-12-15"},
        )
    assert reponse.status_code == 400
    assert "Corriger" in reponse.json()["detail"]
    maj.assert_not_called()
    audit.assert_not_called()


def test_passer_en_cdi_ecrit_le_cdi_avec_sa_date_puis_trace(client, base):
    _, maj = base
    with patch(f"{_ROUTER}.log_audit_event") as audit:
        reponse = client.post(f"/api/employees/{_FICHE}/contract/cdi", json={"date_effet": "2026-12-24"})
    assert reponse.status_code == 200
    assert reponse.json()["message"].startswith("CDI à partir du 24/12/2026")
    ecrit = maj.call_args[0][1]
    assert ecrit["contract_type"] == "CDI"
    assert ecrit["contract_end_date"] is None
    assert ecrit["nature_a_partir_du"] == "2026-12-24"
    assert audit.call_args.kwargs["action"] == "employee.contract.cdi"


def test_passer_en_cdi_un_cdi_est_refuse(client, base):
    lire, maj = base
    lire.return_value = {**_CDD, "contract_type": "CDI", "contract_end_date": None}
    reponse = client.post(f"/api/employees/{_FICHE}/contract/cdi", json={"date_effet": "2026-12-24"})
    assert reponse.status_code == 400
    assert reponse.json()["detail"] == "Le contrat est déjà un CDI."
    maj.assert_not_called()


def test_un_corps_incomplet_est_refuse_avant_tout(client, base):
    lire, _ = base
    reponse = client.post(f"/api/employees/{_FICHE}/contract/renewal", json={"nouvelle_fin": "2027-03-31"})
    assert reponse.status_code == 422
    lire.assert_not_called()


def test_le_service_date_l_enregistrement_du_jour():
    with (
        patch.object(service, "_lire", return_value=dict(_CDD)),
        patch.object(service, "update_employee") as maj,
        patch.object(service, "get_employee_by_id", return_value={}),
    ):
        service.prolonger(
            _FICHE,
            _SOCIETE,
            service.ProlongationIn(nouvelle_fin=date(2027, 3, 31), date_avenant=date(2026, 12, 15)),
            aujourd_hui=date(2026, 12, 9),
        )
    assert maj.call_args[0][1]["specificites_paie"]["historique_contrat"][0]["enregistre_le"] == "2026-12-09"


def test_la_fiche_hors_societe_est_introuvable():
    requete = MagicMock()
    requete.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value.data = []
    with patch.object(service.supabase, "table", return_value=requete):
        with pytest.raises(service.GesteRefuse, match="introuvable"):
            service._lire(_FICHE, _SOCIETE)
