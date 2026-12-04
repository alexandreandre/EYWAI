"""Routes « Modifier » et « Annuler l'avance » (lot AV1, 02/12/2026).

PATCH /api/saisies-avances/salary-advances/{id} et /{id}/cancel, sur le vrai
routeur et le vrai service, base en mémoire. Données fictives.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.modules.saisies_avances.api import router as routes
from app.modules.saisies_avances.application import service
from app.modules.users.schemas.responses import CompanyAccess, User
from tests.unit.base_en_memoire import BaseEnMemoire
from tests.unit.saisies_avances.test_avance_corriger_annuler import (
    SAL,
    SOC,
    _avance,
    _bulletin,
    _calculer,
    _versement,
)

pytestmark = pytest.mark.unit

BASE = "/api/saisies-avances/salary-advances"


def _client(role: str = "rh", societe: str = SOC) -> TestClient:
    compte = User(
        id="dddddddd-4444-4444-4444-444444444444",
        email="compte@societe-exemple.fr",
        first_name="R",
        last_name="H",
        is_platform_admin=False,
        is_group_admin=False,
        accessible_companies=[
            CompanyAccess(company_id=societe, company_name="Société", role=role, is_primary=True)
        ],
        active_company_id=societe,
    )
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[get_current_user] = lambda: compte
    return TestClient(app)


@pytest.fixture
def base(monkeypatch):
    memoire = BaseEnMemoire(
        {
            "employees": [{"id": SAL, "company_id": SOC}],
            "payslips": [_bulletin(10)],
            "salary_advances": [_avance()],
            "salary_advance_payments": [_versement()],
            "salary_advance_repayments": [],
            "salary_seizures": [],
            "salary_seizure_deductions": [],
            "monthly_inputs": [],
        }
    )
    memoire.brancher(monkeypatch)
    monkeypatch.setattr(service, "_au_dela_du_plafond_a_la_correction", lambda *_a, **_k: None)
    monkeypatch.setattr(
        routes.access_control_service, "require_employee_access", lambda *_a, **_k: None
    )
    return memoire


def test_modifier_le_montant(base):
    reponse = _client().patch(f"{BASE}/avance-1", json={"requested_amount": 300})

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert corps["requested_amount"] == 300.0
    assert corps["remaining_amount"] == 300.0
    assert corps["date_de_versement"] == "2026-10-14"
    # Le brouillon d'octobre, calculé avant, est régénéré tout de suite (S1b) ;
    # ici la vraie génération le refuse (fiche de test incomplète) : il garde
    # sa marque, et la réponse dit lequel et pourquoi.
    assert corps["bulletins_recalcules"] is None
    assert corps["a_regenerer"].startswith(
        "Le bulletin d'octobre 2026 (brouillon) n'a pas pu être recalculé tout seul (Impossible de générer"
    )
    assert corps["a_regenerer"].endswith(": régénérez-le, il ne se valide pas avant.")
    assert base.ligne("payslips", id="bulletin-10")["payslip_data"]["recalcul_en_attente"]


def test_modifier_dit_le_brouillon_a_regenerer(base):
    _calculer(10)
    corps = _client().patch(f"{BASE}/avance-1", json={"requested_amount": 300}).json()
    assert "octobre 2026" in corps["a_regenerer"]


def test_modifier_la_date(base):
    reponse = _client().patch(f"{BASE}/avance-1", json={"date_de_versement": "2026-11-05"})
    assert reponse.status_code == 200, reponse.text
    assert reponse.json()["date_de_versement"] == "2026-11-05"


def test_modifier_refuse_apres_un_bulletin_valide(base):
    _calculer(10)
    base.ligne("payslips", id="bulletin-10")["status"] = "valide"

    reponse = _client().patch(f"{BASE}/avance-1", json={"requested_amount": 300})

    assert reponse.status_code == 400
    assert "bulletin validé d'octobre 2026" in reponse.json()["detail"]


@pytest.mark.parametrize("corps", [{"requested_amount": 0}, {"requested_amount": -5}, {"requested_amount": 1.234}])
def test_montant_invalide(base, corps):
    assert _client().patch(f"{BASE}/avance-1", json=corps).status_code == 422


def test_annuler_avec_motif(base):
    reponse = _client().patch(f"{BASE}/avance-1/cancel", json={"motif": "Saisie en double"})

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    assert (corps["status"], corps["rejection_reason"]) == ("rejected", "Annulée par la RH : Saisie en double")
    assert corps["motif_non_annulable"] == "Avance déjà annulée."
    assert base.lignes("salary_advance_payments") == []


def test_annuler_sans_corps(base):
    reponse = _client().patch(f"{BASE}/avance-1/cancel")
    assert reponse.status_code == 200, reponse.text
    assert reponse.json()["rejection_reason"] == "Annulée par la RH"


def test_annuler_deux_fois_repond_200(base):
    client = _client()
    assert client.patch(f"{BASE}/avance-1/cancel").status_code == 200
    reponse = client.patch(f"{BASE}/avance-1/cancel")
    assert reponse.status_code == 200, reponse.text
    assert reponse.json()["motif_non_annulable"] == "Avance déjà annulée."


def test_generation_en_cours_repond_409(base, verrous_de_generation):
    _calculer(10)
    verrous_de_generation.tenus[(SAL, 2026, 10)] = "generation-en-cours"
    reponse = _client().patch(f"{BASE}/avance-1/cancel")
    assert reponse.status_code == 409
    assert "en cours de calcul" in reponse.json()["detail"]


def test_annuler_refuse_apres_un_bulletin_valide(base):
    _calculer(10)
    base.ligne("payslips", id="bulletin-10")["status"] = "valide"

    reponse = _client().patch(f"{BASE}/avance-1/cancel", json={})

    assert reponse.status_code == 400
    assert "bulletin validé" in reponse.json()["detail"]
    assert base.ligne("salary_advances", id="avance-1")["status"] == "paid"


def test_rejeter_une_avance_accordee_renvoie_vers_annuler(base):
    reponse = _client().patch(f"{BASE}/avance-1/reject", json={"rejection_reason": "Erreur"})
    assert reponse.status_code == 400
    assert "Annuler l'avance" in reponse.json()["detail"]


def test_avance_d_une_autre_societe(base):
    client = _client(societe="societe-2")
    assert client.patch(f"{BASE}/avance-1", json={"requested_amount": 300}).status_code == 404
    assert client.patch(f"{BASE}/avance-1/cancel").status_code == 404
    assert base.ligne("salary_advances", id="avance-1")["status"] == "paid"


def test_collaborateur_refuse(base):
    client = _client(role="collaborateur")
    assert client.patch(f"{BASE}/avance-1", json={"requested_amount": 300}).status_code == 403
    assert client.patch(f"{BASE}/avance-1/cancel").status_code == 403


@pytest.mark.parametrize("geste", ["modifier", "annuler"])
def test_la_regeneration_part_au_nom_de_l_auteur_du_geste(base, monkeypatch, geste):
    """Relecture du 04/12 : après « Modifier » ou « Annuler », la régénération
    partait sans auteur (`requested_by` vide)."""
    from app.modules.saisies_avances.application import regeneration

    auteurs: list = []
    monkeypatch.setattr(
        regeneration, "_generer", lambda bulletin, demande_par: (auteurs.append(demande_par), (True, ""))[1]
    )
    _calculer(10)  # octobre retient l'avance : le geste le change
    client = _client()
    if geste == "modifier":
        reponse = client.patch(f"{BASE}/avance-1", json={"requested_amount": 300})
    else:
        reponse = client.patch(f"{BASE}/avance-1/cancel", json={"motif": "Saisie en double"})

    assert reponse.status_code == 200, reponse.text
    assert auteurs == ["dddddddd-4444-4444-4444-444444444444"]
