"""Rien n'est déposé sur net-entreprises au nom d'une société de test.

Le serveur refuse de marquer une DSN déposée, ne crée aucun suivi de dépôt et
n'envoie rien par l'API ; la base refuse une transmission notée envoyée. C'est
le pendant de la garde qui refuse la marque à une société dont une DSN est partie.
"""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.modules.net_entreprises.application import service
from app.modules.net_entreprises.domain.interfaces import (
    MESSAGE_SOCIETE_DE_TEST,
    DepotRefuseSocieteDeTest,
)
from app.modules.net_entreprises.domain.value_objects import TransmissionMode, TransmissionStatus
from app.modules.users.schemas.responses import CompanyAccess, User

pytestmark = pytest.mark.unit

SOCIETE = "aaaaaaaa-1111-4111-8111-111111111111"


def _marque(monkeypatch, valeur):
    def lire(_company_id):
        if isinstance(valeur, Exception):
            raise valeur
        return valeur

    monkeypatch.setattr(service.marque, "est_societe_de_test", lire)


def _transmettre():
    return service.record_and_transmit_dsn(
        company_id=SOCIETE, export_id="e1", period="2026-10",
        dsn_type="dsn_mensuelle_normale", xml_content=b"S10", user_id="u1",
    )


def test_aucune_dsn_d_une_societe_de_test_n_est_marquee_deposee(monkeypatch):
    _marque(monkeypatch, True)
    with patch.object(service.repository, "get_transmission") as lecture, \
         patch.object(service.repository, "update_transmission") as ecriture:
        with pytest.raises(DepotRefuseSocieteDeTest, match="Société de test"):
            service.mark_transmitted(SOCIETE, "t1", "DEPOT-1")
    lecture.assert_not_called()
    ecriture.assert_not_called()


def test_une_societe_de_test_n_a_ni_suivi_de_depot_ni_envoi_automatique(monkeypatch):
    _marque(monkeypatch, True)
    connecteur = MagicMock()
    with patch.object(service.settings, "NET_ENTREPRISES_ENABLED", True), \
         patch.object(service.repository, "get_config", return_value={"enabled": True, "mode": "api_certificat"}), \
         patch.object(service, "resolve_connector", return_value=connecteur), \
         patch.object(service.repository, "insert_transmission") as insertion, \
         patch.object(service.repository, "update_transmission") as ecriture:
        resultat = _transmettre()
    assert resultat == {
        "transmission_id": None,
        "status": TransmissionStatus.MANUAL.value,
        "mode": TransmissionMode.MANUAL.value,
        "message": MESSAGE_SOCIETE_DE_TEST,
    }
    insertion.assert_not_called()
    ecriture.assert_not_called()
    connecteur.submit_dsn.assert_not_called()


def test_une_marque_illisible_ferme_l_envoi_automatique(monkeypatch):
    _marque(monkeypatch, RuntimeError("base indisponible"))
    connecteur = MagicMock(mode=TransmissionMode.API_CERTIFICAT.value)
    with patch.object(service.repository, "get_config", return_value={"enabled": True}), \
         patch.object(service, "resolve_connector", return_value=connecteur), \
         patch.object(service.repository, "insert_transmission", return_value="t1"), \
         patch.object(service.repository, "update_transmission"):
        resultat = _transmettre()
    connecteur.submit_dsn.assert_not_called()
    assert resultat["mode"] == TransmissionMode.MANUAL.value
    assert resultat["transmission_id"] == "t1"


def test_une_vraie_societe_garde_son_suivi(monkeypatch):
    _marque(monkeypatch, False)
    with patch.object(service.repository, "get_config", return_value=None), \
         patch.object(service.repository, "insert_transmission", return_value="t1") as insertion, \
         patch.object(service.repository, "update_transmission"):
        resultat = _transmettre()
    insertion.assert_called_once()
    assert resultat["transmission_id"] == "t1"


def test_la_route_dit_pourquoi_le_depot_est_refuse(monkeypatch):
    from app.main import app

    _marque(monkeypatch, True)
    compte = User(
        id="dddddddd-4444-4444-4444-444444444444",
        email="rh@exemple.test",
        accessible_companies=[
            CompanyAccess(company_id=SOCIETE, company_name="Test — Essai", role="rh", is_primary=True)
        ],
        active_company_id=SOCIETE,
    )
    app.dependency_overrides[get_current_user] = lambda: compte
    try:
        reponse = TestClient(app).post(
            "/api/net-entreprises/transmissions/t1/mark-transmitted",
            json={"net_entreprises_ref": "DEPOT-1"},
            headers={"X-Active-Company": SOCIETE},
        )
    finally:
        app.dependency_overrides.pop(get_current_user, None)
    assert reponse.status_code == 409
    assert reponse.json()["detail"] == MESSAGE_SOCIETE_DE_TEST


# ----- La base tient les deux sens -----


MIGRATION = (
    Path(__file__).resolve().parents[4] / "supabase/migrations/20261203000000_societe_de_test.sql"
)


def test_la_base_refuse_une_dsn_envoyee_pour_une_societe_de_test():
    sql = " ".join(re.sub(r"--[^\n]*", "", MIGRATION.read_text(encoding="utf-8")).split())
    garde = sql[sql.index("create or replace function public.garde_dsn_envoyee_societe_de_test()"):]
    assert "new.status in ('sent', 'acknowledged', 'rejected')" in garde
    assert "or new.submitted_at is not null" in garde
    assert "c.id = new.company_id and c.societe_de_test" in garde
    assert (
        "before insert or update of status, submitted_at on public.dsn_transmissions" in sql
    )
    assert "drop trigger if exists dsn_transmissions_garde_societe_de_test" in sql
