"""Réglages DSN saisis ou repris depuis l'application.

Retour de l'expert-comptable du 16/12/2026 : sa société créée dans Martine
n'avait aucun réglage DSN (émetteur, contacts, Urssaf) et aucun écran pour les
saisir ; la table ne se remplissait que par les scripts de reprise. L'écran
reprend une DSN déposée ou se corrige à la main, sans toucher aux blocs du cabinet.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.main import app
from app.modules.dsn_export.application import parametrage
from app.modules.dsn_export.domain.settings import (
    SOURCE_REPRISE,
    ContactDeclaration,
    DsnSettings,
)
from app.modules.users.schemas.responses import CompanyAccess, User

pytestmark = pytest.mark.unit

FIXTURE = Path(__file__).parent / "fixtures" / "sample_p26_minimal.txt"
SOCIETE_ID = "aaaaaaaa-1111-1111-1111-111111111111"
AUTRE_ID = "bbbbbbbb-2222-2222-2222-222222222222"
SOCIETE = {"id": SOCIETE_ID, "siret": "12345678900015", "urssaf_number": None}

BLOCS_DU_CABINET = DsnSettings(
    emetteur_siren="123456789",
    emetteur_nic="00011",
    emetteur_raison_sociale="ACME INDUSTRIE",
    emetteur_code_postal="69001",
    emetteur_ville="LYON",
    contact_emetteur_nom="MARTIN",
    contact_emetteur_email="rh@acme.example",
    contact_emetteur_telephone="0102030405",
    contacts_declaration=[ContactDeclaration(nom="MARTIN", telephone="0102030405", email="rh@acme.example")],
    versements=[{"organisme": "78861779300013", "urssaf": "1", "iban": "FR76X"}],
    organismes_complementaires=[{"reference": "P1", "organisme": "P0942", "ordre": "1"}],
    quotite_forfait_jours="21,67",
)


# --- Domaine ---------------------------------------------------------------


def test_une_correction_ne_touche_pas_aux_blocs_du_cabinet():
    corrige = parametrage.appliquer_modifications(
        BLOCS_DU_CABINET, {"contact_emetteur_nom": " DUPONT ", "naf": "25.61Z"}
    )
    assert corrige.contact_emetteur_nom == "DUPONT"
    assert corrige.naf == "2561Z"
    assert corrige.versements == BLOCS_DU_CABINET.versements
    assert corrige.organismes_complementaires == BLOCS_DU_CABINET.organismes_complementaires
    assert corrige.emetteur_raison_sociale == "ACME INDUSTRIE"


def test_une_cle_presente_a_vide_efface_une_cle_absente_garde():
    corrige = parametrage.appliquer_modifications(BLOCS_DU_CABINET, {"emetteur_raison_sociale": ""})
    assert corrige.emetteur_raison_sociale == ""
    assert corrige.emetteur_siren == "123456789"


def test_contacts_normalises_et_lignes_vides_ignorees():
    corrige = parametrage.appliquer_modifications(
        DsnSettings(),
        {
            "contacts_declaration": [
                {"nom": "Leroy", "telephone": "04 79 00 00 00", "email": "paie@x.fr", "code_destinataire": "1"},
                {"nom": "", "telephone": "", "email": ""},
            ]
        },
    )
    assert corrige.contacts_declaration == [
        ContactDeclaration(nom="Leroy", telephone="0479000000", email="paie@x.fr", code_destinataire="01")
    ]


def test_formats_refuses_avant_enregistrement():
    erreurs = parametrage.erreurs_de_saisie(
        DsnSettings(emetteur_siren="1234", emetteur_nic="12", contact_emetteur_email="sans-arobase")
    )
    assert len(erreurs) == 3


def test_reprise_d_une_dsn_de_la_societe():
    repris = parametrage.reprendre(SOCIETE, FIXTURE.read_bytes(), fichier="dsn.txt")
    assert repris.emetteur_siren == "123456789"
    assert repris.source == SOURCE_REPRISE
    assert repris.source_fichier == "dsn.txt"


def test_reprise_refusee_pour_une_autre_entreprise():
    with pytest.raises(parametrage.RepriseRefusee, match="SIREN"):
        parametrage.reprendre({"siret": "99999999900011"}, FIXTURE.read_bytes())


def test_reprise_refusee_pour_un_fichier_qui_n_est_pas_une_dsn():
    with pytest.raises(parametrage.RepriseRefusee, match="pas une DSN"):
        parametrage.reprendre(SOCIETE, b"nom;prenom\nDupont;Jean\n")


def test_la_reprise_garde_les_contrats_complementaires_que_la_dsn_ne_porte_pas():
    repris = DsnSettings(emetteur_siren="123456789", source=SOURCE_REPRISE)
    fusion = parametrage.fusionner_reprise(BLOCS_DU_CABINET, repris)
    assert fusion.organismes_complementaires == BLOCS_DU_CABINET.organismes_complementaires
    assert fusion.quotite_forfait_jours == "21,67"
    assert fusion.versements == []


def test_resume_dit_d_ou_vient_l_urssaf():
    assert parametrage.resume(SOCIETE, BLOCS_DU_CABINET)["urssaf_source"] == "reprise_dsn"
    fiche = {**SOCIETE, "urssaf_number": "788 617 793 00013"}
    assert parametrage.resume(fiche, DsnSettings())["urssaf_source"] == "fiche_societe"
    vide = parametrage.resume(SOCIETE, DsnSettings())
    assert vide["urssaf_siret"] is None and vide["complet"] is False
    assert "SIREN de l'émetteur" in vide["manques"]


def test_ce_que_la_norme_exige_de_l_entete_est_nomme():
    """Sans eux, le fichier entier est refusé (S10.G00.01.005, 01.006 ; S20.G00.07.001 à 003)."""
    champs = {**BLOCS_DU_CABINET.__dict__, "emetteur_code_postal": "", "emetteur_ville": "",
              "contacts_declaration": [ContactDeclaration()]}
    assert DsnSettings(**champs).manques() == [
        "code postal de l'émetteur",
        "ville de l'émetteur",
        "nom du contact de la déclaration",
        "téléphone du contact de la déclaration",
        "adresse électronique du contact de la déclaration",
    ]
    assert BLOCS_DU_CABINET.est_complet()


IBAN_VALIDE = "FR7630006000011234567890189"
SANS_URSSAF = DsnSettings(
    emetteur_siren="123456789", emetteur_nic="00011",
    emetteur_raison_sociale="CABINET TEST",
    emetteur_code_postal="69001",
    emetteur_ville="LYON",
    contact_emetteur_nom="MARTIN",
    contact_emetteur_email="paie@cabinet.example",
    contact_emetteur_telephone="0102030405",
    contacts_declaration=[ContactDeclaration(nom="MARTIN", telephone="0102030405", email="paie@cabinet.example")],
    versements=[{"organisme": "A0123", "iban": "FR76Y"}],
)


def test_urssaf_saisie_sans_dsn_a_reprendre():
    """Courriel de l'expert-comptable du 16/12 : pas de DSN à reprendre, l'Urssaf se saisit ici."""
    avant = parametrage.resume(SOCIETE, SANS_URSSAF)
    assert "SIRET de l'Urssaf destinataire" in avant["manques"] and avant["complet"] is False

    saisi = parametrage.appliquer_modifications(
        SANS_URSSAF,
        {"urssaf_siret": "788 617 793 00013", "urssaf_iban": "fr76 3000 6000 0112 3456 7890 189",
         "urssaf_bic": " agrifrpp "},
    )
    assert saisi.versements[0] == {
        "organisme": "78861779300013", "urssaf": "1", "iban": IBAN_VALIDE, "bic": "AGRIFRPP",
        "mode": "05", "saisi": "1",
    }
    assert saisi.versements[1] == {"organisme": "A0123", "iban": "FR76Y"}  # l'autre organisme ne bouge pas
    apres = parametrage.resume(SOCIETE, saisi)
    assert apres["urssaf_siret"] == "78861779300013" and apres["urssaf_source"] == "saisie"
    assert apres["urssaf_iban"] == IBAN_VALIDE and apres["complet"] is True
    assert parametrage.erreurs_de_saisie(saisi, {"urssaf_siret": "x"}) == []


def test_urssaf_reprise_inchangee_garde_sa_provenance_et_un_siret_efface_retire_le_versement():
    meme = parametrage.appliquer_modifications(
        BLOCS_DU_CABINET, {"urssaf_siret": "78861779300013", "urssaf_iban": "FR76X", "urssaf_bic": ""}
    )
    assert meme.versements == BLOCS_DU_CABINET.versements
    assert parametrage.resume(SOCIETE, meme)["urssaf_source"] == "reprise_dsn"

    retire = parametrage.appliquer_modifications(BLOCS_DU_CABINET, {"urssaf_siret": ""})
    assert retire.versements == []


def test_urssaf_formats_refuses_et_numero_cotisant_explique():
    cotisant = parametrage.appliquer_modifications(SANS_URSSAF, {"urssaf_siret": "123456789012345678"})
    erreurs = parametrage.erreurs_de_saisie(cotisant, {"urssaf_siret": "123456789012345678"})
    assert any("compte cotisant" in e for e in erreurs)

    mauvais = {"urssaf_siret": "78861779300013", "urssaf_iban": "FR7630006000011234567890188", "urssaf_bic": "AGRI"}
    erreurs = parametrage.erreurs_de_saisie(
        parametrage.appliquer_modifications(SANS_URSSAF, mauvais), mauvais
    )
    assert any("Clé de contrôle" in e for e in erreurs)
    assert any("BIC" in e for e in erreurs)


def test_un_iban_repris_douteux_ne_bloque_pas_la_correction_d_un_contact():
    corrige = parametrage.appliquer_modifications(BLOCS_DU_CABINET, {"contact_emetteur_nom": "DUPONT"})
    assert parametrage.erreurs_de_saisie(corrige, {"contact_emetteur_nom": "DUPONT"}) == []


def test_prelevement_urssaf_sans_iban_signale():
    sans_iban = DsnSettings(
        **{**BLOCS_DU_CABINET.__dict__, "versements": [{"organisme": "78861779300013", "urssaf": "1"}]}
    )
    assert "IBAN du prélèvement Urssaf" in parametrage.resume(SOCIETE, sans_iban)["manques"]


# --- API --------------------------------------------------------------------


def _utilisateur(role: str) -> User:
    return User(
        id="dddddddd-4444-4444-4444-444444444444", email="rh@acme.example",
        first_name="Rita", last_name="Aitch", is_platform_admin=False, is_group_admin=False,
        accessible_companies=[CompanyAccess(company_id=SOCIETE_ID, company_name="ACME", role=role, is_primary=True)],
        active_company_id=SOCIETE_ID,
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


ROUTER = "app.modules.dsn_export.api.router"


def test_api_lecture(client_rh):
    with patch(f"{ROUTER}._societe", return_value=SOCIETE), patch(
        f"{ROUTER}.settings_repository.charger", return_value=BLOCS_DU_CABINET
    ):
        reponse = client_rh.get("/api/dsn-parametrage")
    assert reponse.status_code == 200
    corps = reponse.json()
    assert corps["urssaf_siret"] == "78861779300013"
    assert corps["nombre_versements"] == 1
    assert corps["complet"] is True


def test_api_correction_enregistre_sans_perdre_les_versements(client_rh):
    with patch(f"{ROUTER}._societe", return_value=SOCIETE), patch(
        f"{ROUTER}.settings_repository.charger", return_value=BLOCS_DU_CABINET
    ), patch(f"{ROUTER}.settings_repository.enregistrer") as enregistrer:
        reponse = client_rh.put("/api/dsn-parametrage", json={"contact_emetteur_telephone": "01 02 03 04 05"})
    assert reponse.status_code == 200
    (cid, enregistre), _ = enregistrer.call_args
    assert cid == SOCIETE_ID
    assert enregistre.contact_emetteur_telephone == "0102030405"
    assert enregistre.versements == BLOCS_DU_CABINET.versements


def test_api_correction_refuse_un_siren_mal_forme(client_rh):
    with patch(f"{ROUTER}._societe", return_value=SOCIETE), patch(
        f"{ROUTER}.settings_repository.charger", return_value=DsnSettings()
    ), patch(f"{ROUTER}.settings_repository.enregistrer") as enregistrer:
        reponse = client_rh.put("/api/dsn-parametrage", json={"emetteur_siren": "12 34"})
    assert reponse.status_code == 422
    assert "9 chiffres" in reponse.json()["detail"]
    enregistrer.assert_not_called()


def test_api_reprise(client_rh):
    with patch(f"{ROUTER}._societe", return_value=SOCIETE), patch(
        f"{ROUTER}.settings_repository.charger", return_value=DsnSettings()
    ), patch(f"{ROUTER}.settings_repository.enregistrer") as enregistrer:
        reponse = client_rh.post(
            "/api/dsn-parametrage/reprise",
            files={"file": ("novembre.dsn", FIXTURE.read_bytes(), "text/plain")},
        )
    assert reponse.status_code == 200
    assert reponse.json()["emetteur_siren"] == "123456789"
    assert enregistrer.call_args[0][1].source_fichier == "novembre.dsn"


def test_api_reprise_d_une_autre_societe_refusee(client_rh):
    with patch(f"{ROUTER}._societe", return_value={"siret": "99999999900011"}), patch(
        f"{ROUTER}.settings_repository.charger", return_value=DsnSettings()
    ), patch(f"{ROUTER}.settings_repository.enregistrer") as enregistrer:
        reponse = client_rh.post(
            "/api/dsn-parametrage/reprise",
            files={"file": ("autre.dsn", FIXTURE.read_bytes(), "text/plain")},
        )
    assert reponse.status_code == 400
    enregistrer.assert_not_called()


def test_api_reservee_aux_rh(client_salarie):
    reponse = client_salarie.get("/api/dsn-parametrage")
    assert reponse.status_code == 403


def test_api_refuse_une_autre_societe(client_rh):
    reponse = client_rh.get(f"/api/dsn-parametrage?company_id={AUTRE_ID}")
    assert reponse.status_code == 403


def test_api_saisie_de_l_urssaf(client_rh):
    with patch(f"{ROUTER}._societe", return_value=SOCIETE), patch(
        f"{ROUTER}.settings_repository.charger", return_value=SANS_URSSAF
    ), patch(f"{ROUTER}.settings_repository.enregistrer") as enregistrer:
        reponse = client_rh.put(
            "/api/dsn-parametrage",
            json={"urssaf_siret": "78861779300013", "urssaf_iban": IBAN_VALIDE, "urssaf_bic": "AGRIFRPP"},
        )
        refus = client_rh.put("/api/dsn-parametrage", json={"urssaf_siret": "123456789012345678"})
    assert reponse.status_code == 200
    assert reponse.json()["urssaf_source"] == "saisie"
    assert reponse.json()["urssaf_bic"] == "AGRIFRPP"
    (_, enregistre), _ = enregistrer.call_args_list[0]
    assert enregistre.versements[0]["organisme"] == "78861779300013"
    assert refus.status_code == 422 and "compte cotisant" in refus.json()["detail"]
    assert enregistrer.call_count == 1
