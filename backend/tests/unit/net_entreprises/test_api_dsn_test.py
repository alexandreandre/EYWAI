"""Client de l'API DSN de test : réponses simulées par httpx.MockTransport."""

from __future__ import annotations

import gzip

import httpx
import pytest

from app.modules.net_entreprises.domain.dsn_de_test import (
    DsnPasDEssai,
    est_fichier_d_essai,
    sous_le_siret_de_test,
)
from app.modules.net_entreprises.infrastructure import api_dsn_test as api
from app.modules.net_entreprises.infrastructure.api_dsn_test import (
    AuthentificationRefusee,
    ClientApiDsnTest,
    Declarant,
    ErreurApi,
    HoteRefuse,
    Jeton,
    lire_retours,
    verifier_hote,
)

DECLARANT = Declarant(siret="12345678901234", nom="TEST", prenom="Essai")
JETON = Jeton(valeur="QUJD", expire_le="Mon, 12 Aug 2013 17:04:39 GMT")

DSN_ESSAI = (
    "S10.G00.00.001,'Martine'\n"
    "S10.G00.00.005,'01'\n"
    "S10.G00.01.001,'111222333'\n"
    "S10.G00.01.002,'00018'\n"
    "S20.G00.05.001,'01'\n"
    "S21.G00.06.001,'111222333'\n"
    "S21.G00.06.002,'00018'\n"
    "S21.G00.11.001,'00018'\n"
    "S21.G00.40.019,'11122233300018'\n"
    "S21.G00.40.013,'00018'\n"
    "S90.G00.90.001,'11'\n"
).encode("iso-8859-15")


def _client(handler):
    vus = []

    def enregistre(request: httpx.Request) -> httpx.Response:
        vus.append(request)
        return handler(request)

    return ClientApiDsnTest(transport=httpx.MockTransport(enregistre)), vus


# --- Adresses ----------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "https://net-entreprises.fr/authentifier/1.0/",
        "https://depot.dsnrg.net-entreprises.fr/deposer-dsn/2.0/",
        "https://telechargement.dsnrg.net-entreprises.fr/telecharger-retour/1.0/a/1",
        "http://test-services.net-entreprises.fr/authentifier/1.0/",
        "https://consultation-edit.dsnrg.net-entreprises.fr:8443/lister-depots/2.0/",
        "https://evil.example/https://test-services.net-entreprises.fr/",
        "",
    ],
)
def test_hors_environnement_de_test_refuse(url):
    with pytest.raises(HoteRefuse):
        verifier_hote(url)


def test_adresses_de_test_permises():
    for url in (
        api.URL_AUTHENTIFICATION,
        api.URL_DEPOT,
        api.URL_RETOURS_FLUX + "abc",
        "https://telechargement-edit.dsnrg.net-entreprises.fr/telecharger-retour/1.0/x/1",
    ):
        assert verifier_hote(url) == url


def test_telechargement_hors_test_jamais_appele():
    client, vus = _client(lambda r: httpx.Response(200, content=b"x"))
    with pytest.raises(HoteRefuse):
        client.telecharger(JETON, "https://telechargement.dsnrg.net-entreprises.fr/telecharger-retour/1.0/a/1")
    assert vus == []


# --- Authentification ----------------------------------------------------------


def test_authentification_service_97_et_jeton():
    def handler(request):
        corps = request.content.decode("utf-8")
        assert request.url.host == "test-services.net-entreprises.fr"
        assert "<service>97</service>" in corps
        assert "<siret>12345678901234</siret>" in corps
        assert request.headers["Content-Type"] == "application/xml"
        assert request.headers["User-Agent"].startswith("Client-DSN (")
        return httpx.Response(200, text="SkVUT04=\n", headers={"Expires": "Mon, 12 Aug 2013 17:04:39 GMT"})

    client, vus = _client(handler)
    jeton = client.authentifier(DECLARANT, "mot<de>passe&")
    assert jeton.valeur == "SkVUT04="
    assert jeton.expire_le == "Mon, 12 Aug 2013 17:04:39 GMT"
    assert "mot&lt;de&gt;passe&amp;" in vus[0].content.decode()


@pytest.mark.parametrize("statut", [401, 403])
def test_authentification_refusee_une_seule_requete(statut):
    client, vus = _client(
        lambda r: httpx.Response(statut, headers={"WWW-Authenticate": 'Basic realm="net-entreprises.fr"'})
    )
    with pytest.raises(AuthentificationRefusee) as exc:
        client.authentifier(DECLARANT, "faux")
    assert len(vus) == 1
    assert exc.value.statut == statut
    assert exc.value.realm == "net-entreprises.fr"
    assert "faux" not in str(exc.value)


def test_authentification_reponse_inattendue():
    client, _ = _client(lambda r: httpx.Response(503))
    with pytest.raises(ErreurApi):
        client.authentifier(DECLARANT, "x")


# --- Dépôt ---------------------------------------------------------------------


def test_depot_gzip_iso_et_aee():
    def handler(request):
        assert request.url.host == "depot-edit.dsnrg.net-entreprises.fr"
        assert request.url.path == "/deposer-dsn/2.0/"
        assert request.headers["Authorization"] == "DSNLogin jeton=QUJD"
        assert request.headers["Content-Encoding"] == "gzip"
        assert "iso-8859-1" in request.headers["Content-Type"]
        assert gzip.decompress(request.content) == DSN_ESSAI
        return httpx.Response(200, json={"aee": {"idFlux": "F1spde", "etat": "01"}})

    client, _ = _client(handler)
    depot = client.deposer(JETON, DSN_ESSAI)
    assert depot.accepte is True
    assert depot.id_flux == "F1spde"


def test_depot_avis_de_rejet_422():
    client, _ = _client(lambda r: httpx.Response(422, text="<are><idflux>R123</idflux></are>"))
    depot = client.deposer(JETON, DSN_ESSAI)
    assert depot.accepte is False
    assert depot.statut_http == 422
    assert depot.id_flux == "R123"


def test_depot_jeton_expire():
    client, _ = _client(
        lambda r: httpx.Response(401, headers={"WWW-Authenticate": 'DSNLogin realm="Expiration du jeton"'})
    )
    with pytest.raises(AuthentificationRefusee) as exc:
        client.deposer(JETON, DSN_ESSAI)
    assert exc.value.realm == "Expiration du jeton"


# --- Retours -------------------------------------------------------------------

RETOURS = {
    "retours": {
        "flux": [
            {
                "id": "F1spde",
                "retour": [
                    {"publication": "20261226180000", "production": "20261226180000", "nature": "10",
                     "statut": "OK", "id": "1",
                     "url": "https://telechargement-edit.dsnrg.net-entreprises.fr/telecharger-retour/1.0/F1spde/1"},
                    {"publication": "20261226181000", "production": "20261226181000", "nature": "11",
                     "statut": "KO"},
                    {"nature": "94", "statut": "OK", "id": "3",
                     "url": "https://telechargement-edit.dsnrg.net-entreprises.fr/telecharger-retour/1.0/F1spde/3"},
                ],
            }
        ]
    }
}


def test_lire_retours_forme_du_guide():
    retours = lire_retours(RETOURS)
    assert [r.nature for r in retours] == ["10", "11", "94"]
    assert retours[0].telechargeable and not retours[1].telechargeable
    assert retours[2].libelle_nature == "Taux de prélèvement à la source (DGFiP)"
    assert retours[1].statut == "KO"


def test_lire_retours_tolerant():
    assert lire_retours({}) == []
    assert lire_retours("texte") == []
    seul = lire_retours({"retours": {"flux": {"id": "X", "retour": {"nature": "10", "statut": "OK"}}}})
    assert len(seul) == 1 and seul[0].id_flux == "X"


def test_lister_retours_flux_et_expires():
    def handler(request):
        assert request.url.path == "/lister-retours-flux/2.0/F1spde"
        return httpx.Response(200, json=RETOURS, headers={"Expires": "Sat, 26 Dec 2026 17:30:00 GMT"})

    client, _ = _client(handler)
    liste = client.lister_retours_flux(JETON, "F1spde")
    assert len(liste.retours) == 3
    assert liste.prochain_appel_apres == "Sat, 26 Dec 2026 17:30:00 GMT"


def test_identifiant_de_flux_nettoye():
    client, vus = _client(lambda r: httpx.Response(200, json={"retours": {}}))
    client.lister_retours_flux(JETON, "F1/../x?y")
    assert vus[0].url.path == "/lister-retours-flux/2.0/F1..xy"
    with pytest.raises(ErreurApi):
        client.lister_retours_flux(JETON, "///")


def test_plage_de_dates_validee():
    client, vus = _client(lambda r: httpx.Response(200, json={}))
    client.lister_retours_declarant(JETON, "20261226170000")
    assert vus[0].url.path == "/lister-retours-declarant/2.0/20261226170000"
    with pytest.raises(ErreurApi):
        client.lister_retours_declarant(JETON, "2026-12-26")


def test_telechargement_retour_plus_disponible():
    client, _ = _client(lambda r: httpx.Response(410))
    with pytest.raises(ErreurApi) as exc:
        client.telecharger(JETON, RETOURS["retours"]["flux"][0]["retour"][0]["url"])
    assert exc.value.statut == 410


# --- Fichier d'essai sous le SIRET du compte de test ---------------------------


def test_fichier_d_essai_reconnu():
    assert est_fichier_d_essai(DSN_ESSAI)
    assert not est_fichier_d_essai(DSN_ESSAI.replace(b"S10.G00.00.005,'01'", b"S10.G00.00.005,'02'"))


def test_fichier_reel_refuse():
    reel = DSN_ESSAI.replace(b"S10.G00.00.005,'01'", b"S10.G00.00.005,'02'")
    with pytest.raises(DsnPasDEssai):
        sous_le_siret_de_test(reel, "11122233300018", "99988877700055")


def test_siret_remplace_dans_les_seules_rubriques_d_identification():
    fichier, changees = sous_le_siret_de_test(DSN_ESSAI, "11122233300018", "99988877700055")
    texte = fichier.decode("iso-8859-15")
    assert changees == 6
    assert "S10.G00.01.001,'999888777'" in texte
    assert "S10.G00.01.002,'00055'" in texte
    assert "S21.G00.06.001,'999888777'" in texte
    assert "S21.G00.11.001,'00055'" in texte
    assert "S21.G00.40.019,'99988877700055'" in texte
    # Une autre rubrique qui vaut par hasard le NIC ne bouge pas, ni le compte S90.
    assert "S21.G00.40.013,'00018'" in texte
    assert "S90.G00.90.001,'11'" in texte
    assert texte.count("\n") == DSN_ESSAI.decode("iso-8859-15").count("\n")


def test_meme_siret_inchange():
    fichier, changees = sous_le_siret_de_test(DSN_ESSAI, "11122233300018", "11122233300018")
    assert fichier == DSN_ESSAI and changees == 0
