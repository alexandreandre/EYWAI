"""Essai de l'API sur l'environnement de test : simulé, réel, verrou après refus."""

from __future__ import annotations

from typing import Any

import pytest

from app.modules.net_entreprises.application import essai_api_test as essai
from app.modules.net_entreprises.infrastructure.api_dsn_test import (
    AuthentificationRefusee,
    Jeton,
    ListeRetours,
    ResultatDepot,
    Retour,
)

DSN_ESSAI = (
    "S10.G00.00.005,'01'\n"
    "S10.G00.01.001,'111222333'\n"
    "S10.G00.01.002,'00018'\n"
    "S21.G00.06.001,'111222333'\n"
).encode("iso-8859-15")


class FauxRepo:
    def __init__(self) -> None:
        self.configs: list[dict[str, Any]] = []
        self.base_en_panne = False
        self.ecriture_en_panne = False

    def list_all_configs(self):
        return list(self.configs)

    def list_all_configs_ou_erreur(self):
        if self.base_en_panne:
            raise RuntimeError("base indisponible")
        return list(self.configs)

    def upsert_config(self, company_id, fields):
        if self.ecriture_en_panne:
            raise RuntimeError("écriture impossible")
        for c in self.configs:
            if c["company_id"] == company_id:
                c.update(fields)
                return c
        self.configs.append({"company_id": company_id, **fields})
        return self.configs[-1]

    def update_test_result(self, company_id, status, message):
        for c in self.configs:
            if c["company_id"] == company_id:
                c.update({"last_test_status": status, "last_test_message": message})


class FauxClient:
    def __init__(self, refuse: bool = False) -> None:
        self.refuse = refuse
        self.authentifications = 0
        self.depots: list[bytes] = []

    def authentifier(self, declarant, motdepasse):
        self.authentifications += 1
        if self.refuse:
            raise AuthentificationRefusee("Connexion refusée (HTTP 401).", 401, "net-entreprises.fr")
        return Jeton(valeur="J", expire_le="Sat, 26 Dec 2099 20:00:00 GMT")

    def deposer(self, jeton, contenu):
        self.depots.append(contenu)
        return ResultatDepot(True, 200, "F1", "Accusé d'enregistrement reçu.", {"idFlux": "F1"})

    def lister_retours_flux(self, jeton, id_flux):
        return ListeRetours(retours=[Retour(id_flux=id_flux, nature="94", statut="OK", id="3", url="https://x")])


@pytest.fixture
def repo(monkeypatch):
    faux = FauxRepo()
    monkeypatch.setattr(essai, "repository", faux)
    monkeypatch.setattr(essai, "_jeton", None)
    monkeypatch.setattr(essai, "_jeton_valable_jusqu", None)
    monkeypatch.setattr(essai, "_refus_local", None)
    return faux


@pytest.fixture
def sans_secret(monkeypatch):
    monkeypatch.delenv("NET_ENTREPRISES_TEST_PASSWORD", raising=False)
    monkeypatch.delenv("NET_ENTREPRISES_TEST_DECLARANT", raising=False)


@pytest.fixture
def avec_secret(monkeypatch):
    monkeypatch.setenv("NET_ENTREPRISES_TEST_PASSWORD", "secret-de-test")
    monkeypatch.setenv("NET_ENTREPRISES_TEST_DECLARANT", "99988877700055;TEST;Essai")


def test_sans_secret_tout_est_simule(repo, sans_secret, monkeypatch):
    client = FauxClient()
    monkeypatch.setattr(essai, "_client", client)
    assert essai.mode() == essai.MODE_SIMULE
    etat = essai.etat()
    assert etat["mode"] == "simule" and not etat["declarant_pose"]
    resultat = essai.deposer("c1", "2026-11", DSN_ESSAI, "11122233300018")
    assert resultat["mode"] == "simule"
    assert resultat["id_flux"].startswith("SIMULE-")
    assert "simulée" in resultat["message"]
    retours = essai.retours_du_flux("c1", resultat["id_flux"])
    assert [r["nature"] for r in retours["retours"]] == ["10", "11"]
    assert client.authentifications == 0 and client.depots == []


def test_declarant_incomplet_reste_simule(repo, monkeypatch):
    monkeypatch.setenv("NET_ENTREPRISES_TEST_PASSWORD", "x")
    monkeypatch.setenv("NET_ENTREPRISES_TEST_DECLARANT", "99988877700055;TEST")
    assert essai.mode() == essai.MODE_SIMULE


def test_reel_depose_sous_le_siret_de_test(repo, avec_secret, monkeypatch):
    client = FauxClient()
    monkeypatch.setattr(essai, "_client", client)
    resultat = essai.deposer("c1", "2026-11", DSN_ESSAI, "11122233300018")
    assert resultat["mode"] == "reel" and resultat["accepte"]
    assert resultat["id_flux"] == "F1"
    assert resultat["rubriques_siret_changees"] == 3
    assert b"S10.G00.01.001,'999888777'" in client.depots[0]
    # Le jeton est gardé : un second dépôt ne se reconnecte pas.
    essai.deposer("c1", "2026-11", DSN_ESSAI, "11122233300018")
    assert client.authentifications == 1
    assert essai.etat()["siret_de_test_fin"] == "0055"


def test_refus_verrouille_pour_toutes_les_societes(repo, avec_secret, monkeypatch):
    client = FauxClient(refuse=True)
    monkeypatch.setattr(essai, "_client", client)
    with pytest.raises(AuthentificationRefusee):
        essai.deposer("c1", "2026-11", DSN_ESSAI, "11122233300018")
    assert repo.configs[0]["last_test_status"] == essai.STATUT_REFUS
    # Une autre société n'essaie pas une seconde connexion.
    with pytest.raises(AuthentificationRefusee) as exc:
        essai.deposer("c2", "2026-11", DSN_ESSAI, "44455566600011")
    assert "verrouillé" in str(exc.value)
    assert client.authentifications == 1
    assert essai.etat()["verrouille"] is True
    # Après vérification du compte, un nouvel essai est autorisé.
    assert essai.autoriser_nouvel_essai() == 1
    assert essai.etat()["verrouille"] is False


def test_fichier_reel_jamais_depose(repo, avec_secret, monkeypatch):
    client = FauxClient()
    monkeypatch.setattr(essai, "_client", client)
    reel = DSN_ESSAI.replace(b"'01'", b"'02'", 1)
    with pytest.raises(ValueError):
        essai.deposer("c1", "2026-11", reel, "11122233300018")
    assert client.depots == [] and client.authentifications == 0


def test_retours_reels_marquent_le_94(repo, avec_secret, monkeypatch):
    monkeypatch.setattr(essai, "_client", FauxClient())
    retours = essai.retours_du_flux("c1", "F1")
    assert retours["mode"] == "reel"
    assert retours["retours"][0]["taux_pas"] is True


def test_taux_pas_simule_ne_lit_rien(repo, sans_secret):
    resultat = essai.taux_pas_du_retour("c1", "https://x")
    assert resultat["apercu"] is None and resultat["mode"] == "simule"


def test_routes_essai_branchees():
    from app.modules.net_entreprises.api.router import router

    chemins = {r.path for r in router.routes}
    for fin in ("etat", "depot", "retours", "retours/{id_flux}", "taux-pas", "autoriser-nouvel-essai"):
        assert f"/api/net-entreprises/essai-test/{fin}" in chemins


def test_verrou_illisible_ferme_l_essai_reel(repo, avec_secret, monkeypatch):
    """Relecture du 26/12 : une base illisible ne rouvre pas le compte commun."""
    client = FauxClient()
    monkeypatch.setattr(essai, "_client", client)
    repo.base_en_panne = True
    with pytest.raises(AuthentificationRefusee) as exc:
        essai.deposer("c1", "2026-11", DSN_ESSAI, "11122233300018")
    assert "verrou" in str(exc.value).lower()
    assert client.authentifications == 0


def test_refus_non_enregistre_tient_sur_l_instance(repo, avec_secret, monkeypatch):
    client = FauxClient(refuse=True)
    monkeypatch.setattr(essai, "_client", client)
    repo.ecriture_en_panne = True
    with pytest.raises(AuthentificationRefusee):
        essai.deposer("c1", "2026-11", DSN_ESSAI, "11122233300018")
    with pytest.raises(AuthentificationRefusee):
        essai.deposer("c2", "2026-11", DSN_ESSAI, "44455566600011")
    assert client.authentifications == 1
    assert essai.autoriser_nouvel_essai() == 1
    assert essai.refus_en_cours() is None


@pytest.mark.parametrize(("mode", "super_admin", "refuse"), [
    ("simule", False, False),
    ("reel", True, False),
    ("reel", False, True),
])
def test_compte_commun_reserve_au_super_admin_en_reel(monkeypatch, mode, super_admin, refuse):
    """Relecture du 26/12 : en réel, dépôts, retours et verrou du compte commun."""
    from fastapi import HTTPException

    from app.modules.net_entreprises.api import router

    monkeypatch.setattr(router, "_require_rh", lambda user, cid: None)
    monkeypatch.setattr(router.essai_api_test, "mode", lambda: mode)
    appels = []

    def exiger(user):
        appels.append(user)
        if not super_admin:
            raise HTTPException(status_code=403, detail="non")

    monkeypatch.setattr(router, "_exiger_super_admin", exiger)
    if refuse:
        with pytest.raises(HTTPException):
            router._compte_commun(object(), "c1")
    else:
        router._compte_commun(object(), "c1")
    assert bool(appels) is (mode == "reel")

