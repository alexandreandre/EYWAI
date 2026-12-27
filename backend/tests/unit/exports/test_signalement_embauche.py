"""Le signalement d'embauche par toute la chaîne : fiche, constructeur, écriture,
relecture. Seule la base est simulée."""

from __future__ import annotations

import base64
import copy
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.modules.dsn_export.domain.settings import ContactDeclaration, DsnSettings
from app.modules.exports.application import amorcage as service
from app.modules.exports.infrastructure import export_dsn as infra

pytestmark = pytest.mark.unit

SOCIETE = {
    "id": "c1",
    "siret": "73282932000074",
    "siren": "732829320",
    "company_name": "SOCIETE",
    "raison_sociale": "SOCIETE",
    "naf": "2229A",
    "code_naf": "2229A",
    "adresse": {"rue": "1 rue du test", "code_postal": "69000", "ville": "LYON"},
}
CONTACT = ContactDeclaration("CONTACT", "0102030405", "paie@exemple.fr", "01")
REGLAGES = DsnSettings(
    emetteur_siren="732829320",
    emetteur_nic="00074",
    emetteur_raison_sociale="SOCIETE",
    contact_emetteur_nom="CONTACT",
    contact_emetteur_email="paie@exemple.fr",
    contacts_declaration=[CONTACT],
    naf="2229A",
    idcc="0292",
    organismes_complementaires=[
        {"reference": "PREV", "organisme": "P0942", "nature": "prevoyance", "ordre": "1"},
        {"reference": "SANTE", "organisme": "P0942", "nature": "sante", "ordre": "2"},
    ],
)


def _fiche(nom="DUPONT", **champs):
    return {
        "id": nom,
        "first_name": "A",
        "last_name": nom,
        "nir": "180017512345678",
        "sexe": "M",
        "date_naissance": "1980-01-01",
        "lieu_naissance": "PARIS (75)",
        "nationalite": "Française",
        "adresse": {"rue": "1 rue X", "ville": "LYON", "code_postal": "69001"},
        "hire_date": "2026-12-01",
        "contract_type": "CDI",
        "statut": "Non-Cadre",
        "duree_hebdomadaire": 35.0,
        "is_temps_partiel": False,
        "job_title": "Operateur",
        "classification_conventionnelle": {"pcs": "674a", "idcc": "0292"},
        "specificites_paie": {},
        **champs,
    }


@pytest.fixture
def signaler(monkeypatch):
    class Requete:
        def __init__(self, donnees):
            self.donnees = donnees

        def __getattr__(self, nom):
            if nom == "execute":
                return lambda: SimpleNamespace(data=copy.deepcopy(self.donnees))
            return lambda *_a, **_k: self

    def jouer(fiches, *, periode="2026-12", reglages=REGLAGES, passes=None, quand=None):
        maintenant = quand or datetime(2026, 12, 27, 9, 5)

        class Horloge(datetime):
            @classmethod
            def now(cls, tz=None):
                return maintenant.replace(tzinfo=tz)

        lecteur = SimpleNamespace(
            contrat_passe_du_mois=lambda ident, _a, _m: (passes or {}).get(ident)
        )
        for module in (infra, service):
            monkeypatch.setattr(module, "get_company_data", lambda _c: dict(SOCIETE))
            monkeypatch.setattr(module.settings_repository, "charger", lambda _c: reglages)
        monkeypatch.setattr(infra, "supabase", Requete(fiches))
        monkeypatch.setattr(infra, "fiche_du_mois", lambda e, _a, _m: dict(e))
        monkeypatch.setattr(infra, "lecteur_contrats", lecteur)
        monkeypatch.setattr(infra.oeth_queries, "get_boeth_code_for_employee", lambda *_a: None)
        monkeypatch.setattr(service, "datetime", Horloge)
        rendu = service.signalements("c1", periode, motif="01")
        texte = base64.b64decode(rendu["contenu_base64"]).decode("iso-8859-15")
        return rendu, texte

    return jouer


def _valeurs(texte, rubrique):
    return [
        ligne.split(",", 1)[1][1:-1]
        for ligne in texte.splitlines()
        if ligne.startswith(f"{rubrique},")
    ]


def _raisons(lignes):
    return {ligne["nom"]: ligne["raison"] for ligne in lignes}


SANS_AFFILIATION = "ni mutuelle ni prévoyance dans son signalement"


@pytest.mark.parametrize(
    ("champs", "raison"),
    [
        ({"nir": "180017512345"}, "attendu 13 ou 15 chiffres"),
        ({"nir": "780017512345678"}, "doit commencer par 1 ou 2"),
        ({"nir": "en cours"}, "uniquement des chiffres"),
        ({"lieu_naissance": None}, "lieu de naissance"),
        ({"lieu_naissance": None, "nir": "180019913912345"}, "lieu de naissance"),
        ({"adresse": None}, "code postal"),
        ({"contract_type": "Stage"}, "date de fin"),
        ({"contract_type": "Contrat de professionnalisation"}, "date de fin"),
        ({"last_name": "SMOŁA"}, "Caractère « Ł »"),
        ({"job_title": "a<b"}, "Caractère interdit"),
    ],
)
def test_une_fiche_refusee_est_nommee_et_n_emporte_pas_les_autres(signaler, champs, raison):
    rendu, texte = signaler([_fiche("BON"), _fiche(**champs)])
    assert _valeurs(texte, "S21.G00.30.002") == ["BON"]
    (refus,) = _raisons(rendu["exclus"]).values()
    assert raison in refus


@pytest.mark.parametrize(
    ("contrat", "nature", "dispositif"),
    [("Stage", "29", "99"), ("Contrat de professionnalisation", "02", "61"), ("CDI", "01", "99")],
)
def test_nature_et_dispositif_du_contrat(signaler, contrat, nature, dispositif):
    fin = None if contrat == "CDI" else "2027-08-31"
    _, texte = signaler([_fiche(contract_type=contrat, contract_end_date=fin)])
    assert _valeurs(texte, "S21.G00.40.007") == [nature]
    assert _valeurs(texte, "S21.G00.40.008") == [dispositif]
    assert _valeurs(texte, "S21.G00.40.010") == (["31082027"] if fin else [])


@pytest.mark.parametrize(
    ("nir", "lieu", "attendu"),
    [
        ("180019741112345", "SAINT DENIS", ("97", "FR")),
        ("180019741112345", "SAINT DENIS (974)", ("97", "FR")),
        ("180012A00412345", "AJACCIO", ("2A", "FR")),
        ("180019913912345", "PORTO", ("99", "PT")),
    ],
)
def test_lieu_de_naissance_declare(signaler, nir, lieu, attendu):
    rendu, texte = signaler([_fiche(nir=nir, lieu_naissance=lieu)])
    assert rendu["exclus"] == []
    assert (*_valeurs(texte, "S21.G00.30.014"), *_valeurs(texte, "S21.G00.30.015")) == attendu


def test_ce_qui_part_quand_meme_est_dit(signaler):
    rendu, _ = signaler(
        [
            _fiche("CDD", contract_type="CDD", contract_end_date="2027-01-31"),
            _fiche("NAT", nationalite=None),
            _fiche("PORTAGE", contract_type="Portage salarial"),
            _fiche("DEUX", hire_date="2026-12-14"),
            _fiche("SEUL"),
        ],
        passes={
            "DEUX": {"date_debut": "2026-12-01", "date_fin": "2026-12-10"},
            # Le contrat signalé, rangé depuis : ce n'est pas un autre contrat.
            "SEUL": {"date_debut": "2026-12-01", "date_fin": "2026-12-20"},
        },
    )
    assert _raisons(rendu["avis"]) == {
        "CDD": f"à compléter sur sa fiche (motif de recours du CDD) ; {SANS_AFFILIATION}",
        "NAT": f"nationalité vide, déclarée hors Union européenne ; {SANS_AFFILIATION}",
        "PORTAGE": f"contrat « Portage salarial » déclaré en CDI ; {SANS_AFFILIATION}",
        "DEUX": f"{SANS_AFFILIATION} ; son premier contrat du mois, du 01/12/2026, n'est pas signalé",
        "SEUL": SANS_AFFILIATION,
    }


def test_affiliations_reprises_des_collegues_dites(signaler):
    collegue = _fiche(
        "COLLEGUE",
        hire_date="2020-01-01",
        specificites_paie={
            "mutuelle": {"adhesion": True},
            "affiliations_psc": [{"id_affiliation": "7", "id_contrat": "1", "option": "A"}],
        },
    )
    rendu, texte = signaler([collegue, _fiche(specificites_paie={"mutuelle": {"adhesion": True}})])
    assert _raisons(rendu["avis"]) == {
        "DUPONT": "mutuelle et prévoyance reprises de ses collègues, à vérifier"
    }
    assert _valeurs(texte, "S21.G00.70.013") == ["1"]


def test_second_contrat_repris_du_cabinet_compte_a_sa_date(signaler):
    fiche = _fiche(
        hire_date="2025-09-01",
        specificites_paie={"dsn_reprise": {"date_debut_contrat": "2026-12-01"}},
    )
    _, texte = signaler([fiche])
    assert _valeurs(texte, "S21.G00.40.001") == ["01122026"]


def test_reglages_incomplets_disent_la_societe_pas_le_salarie(signaler):
    with pytest.raises(ValueError, match="Réglages DSN de la société à compléter : SIREN"):
        signaler([_fiche()], reglages=DsnSettings(contacts_declaration=[CONTACT], naf="2229A"))


def test_siret_faux_arrete_le_fichier(signaler, monkeypatch):
    monkeypatch.setitem(SOCIETE, "siret", "73282932000075")
    with pytest.raises(ValueError, match="Société : .*clé de contrôle"):
        signaler([_fiche()])


def test_ponctuation_collee_ecrite_comme_la_norme(signaler):
    rendu, texte = signaler([_fiche(job_title="Chef d’équipe", lieu_naissance="L’ISLE (84)")])
    assert rendu["exclus"] == []
    assert _valeurs(texte, "S21.G00.40.006") == ["Chef d'équipe"]
    assert _valeurs(texte, "S21.G00.30.007") == ["L'ISLE"]


def test_norme_2027_rappelee_des_janvier(signaler):
    rendu, _ = signaler([_fiche()], quand=datetime(2027, 1, 4, 9, 0))
    assert "P27V01" in rendu["message"]
    assert "P27V01" not in signaler([_fiche()])[0]["message"]
