"""Signalements d'amorçage : changement de logiciel (motif 07), embauche (motif 01)."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from app.modules.dsn_export.domain.amorcage import (
    PERMISES_MOTIF_01,
    PERMISES_MOTIF_07,
    amorcage_d_embauche,
    amorcages_depuis_mensuelle,
    fichier_d_un_salarie,
    fichier_de_tous,
)
from app.modules.dsn_export.domain.fctu import _blocs
from app.modules.dsn_export.domain.settings import ContactDeclaration, DsnSettings

SIRET = "11122233300018"
REGLAGES = DsnSettings(
    emetteur_siren="111222333",
    emetteur_nic="00018",
    emetteur_raison_sociale="SOCIETE",
    emetteur_code_postal="69001",
    emetteur_ville="LYON",
    contact_emetteur_nom="CONTACT",
    contact_emetteur_email="paie@exemple.fr",
    contact_emetteur_telephone="0102030405",
    contacts_declaration=[ContactDeclaration("CONTACT", "0102030405", "paie@exemple.fr", "01")],
)
JOUR = date(2026, 12, 26)


def _individu(nir: str, nom: str, prenom: str) -> str:
    return (
        f"S21.G00.30.001,'{nir}'\n"
        f"S21.G00.30.002,'{nom}'\n"
        f"S21.G00.30.004,'{prenom}'\n"
        "S21.G00.30.005,'01'\n"
        "S21.G00.30.006,'01011980'\n"
        "S21.G00.30.013,'01'\n"
        "S21.G00.30.014,'75'\n"
        "S21.G00.30.015,'FR'\n"
        "S21.G00.30.019,'M01'\n"
        "S21.G00.40.001,'01012020'\n"
        "S21.G00.40.009,'C1'\n"
        "S21.G00.50.001,'30112026'\n"
        "S21.G00.50.002,'2000.00'\n"
        "S21.G00.50.006,'8.20'\n"
        "S21.G00.86.001,'01'\n"
    )


MENSUELLE = (
    "S10.G00.00.001,'Martine'\n"
    "S10.G00.00.002,'Martine'\n"
    "S10.G00.00.003,'1.0'\n"
    "S10.G00.00.005,'01'\n"
    "S10.G00.00.006,'P26V01'\n"
    "S10.G00.00.008,'01'\n"
    "S10.G00.01.001,'111222333'\n"
    "S10.G00.01.002,'00018'\n"
    "S10.G00.01.003,'SOCIETE'\n"
    "S10.G00.02.002,'CONTACT'\n"
    "S10.G00.02.004,'paie@exemple.fr'\n"
    "S10.G00.02.005,'0102030405'\n"
    "S20.G00.05.001,'01'\n"
    "S20.G00.05.002,'01'\n"
    "S20.G00.05.003,'11'\n"
    "S20.G00.05.004,'1'\n"
    "S20.G00.05.005,'01112026'\n"
    "S20.G00.05.007,'05122026'\n"
    "S20.G00.05.008,'01'\n"
    "S20.G00.05.010,'01'\n"
    "S20.G00.07.001,'CONTACT IJ'\n"
    "S20.G00.07.002,'0102030405'\n"
    "S20.G00.07.003,'ij@exemple.fr'\n"
    "S20.G00.07.004,'01'\n"
    "S20.G00.07.001,'CONTACT PAIE'\n"
    "S20.G00.07.002,'0102030405'\n"
    "S20.G00.07.003,'paie@exemple.fr'\n"
    "S20.G00.07.004,'02'\n"
    "S21.G00.06.001,'111222333'\n"
    "S21.G00.06.002,'00018'\n"
    "S21.G00.06.003,'2229A'\n"
    "S21.G00.11.001,'00018'\n"
    "S21.G00.11.002,'2229A'\n"
    "S21.G00.11.003,'1 RUE DU TEST'\n"
    "S21.G00.11.008,'05'\n"
    "S21.G00.15.001,'CONTRAT-PREV'\n"
    "S21.G00.15.002,'P0942'\n"
    "S21.G00.15.005,'1'\n"
    "S21.G00.20.001,'URSSAF'\n"
    + _individu("1800175000001", "DUPONT", "Jean")
    + _individu("2850175000002", "MARTIN", "Anne")
    + "S90.G00.90.001,'60'\nS90.G00.90.002,'1'\n"
)


def test_un_signalement_par_salarie():
    amorcages = amorcages_depuis_mensuelle(MENSUELLE, siret=SIRET, constitue_le=JOUR)
    assert [(a.nom, a.prenom) for a in amorcages] == [("DUPONT", "Jean"), ("MARTIN", "Anne")]


def test_declaration_nature_08_motif_07():
    premier = amorcages_depuis_mensuelle(MENSUELLE, siret=SIRET, constitue_le=JOUR)[0]
    declaration = next(b for b in premier.blocs if "S20.G00.05.001" in b)
    assert declaration["S20.G00.05.001"] == "08"
    assert declaration["S20.G00.05.011"] == "07"
    assert declaration["S20.G00.05.012"] == SIRET
    assert declaration["S20.G00.05.007"] == "26122026"
    # Mois principal, champ et devise sont interdits au signalement.
    for interdit in ("S20.G00.05.005", "S20.G00.05.008", "S20.G00.05.010"):
        assert interdit not in declaration


def test_numeros_d_ordre_distincts():
    amorcages = amorcages_depuis_mensuelle(MENSUELLE, siret=SIRET, constitue_le=JOUR)
    numeros = [next(b for b in a.blocs if "S20.G00.05.004" in b)["S20.G00.05.004"] for a in amorcages]
    assert numeros == ["2612260001", "2612260002"]


def test_seules_les_rubriques_permises_et_aucun_bloc_interdit():
    for amorcage in amorcages_depuis_mensuelle(MENSUELLE, siret=SIRET, constitue_le=JOUR):
        texte = fichier_d_un_salarie(amorcage)
        rubriques = [ligne.split(",", 1)[0] for ligne in texte.splitlines()]
        assert all(r in PERMISES_MOTIF_07 or r.startswith("S90") for r in rubriques)
        for interdit in ("S21.G00.40", "S21.G00.86", "S21.G00.15", "S21.G00.85", "S21.G00.50", "S21.G00.20"):
            assert not any(r.startswith(interdit) for r in rubriques)
        assert "S21.G00.06.003" not in rubriques  # code APEN : interdit en 08
        assert "S21.G00.11.002" in rubriques  # code APET : obligatoire en 08


def test_un_seul_contact_et_un_seul_individu_par_fichier():
    premier = amorcages_depuis_mensuelle(MENSUELLE, siret=SIRET, constitue_le=JOUR)[0]
    blocs = _blocs(fichier_d_un_salarie(premier))
    assert sum("S20.G00.07.001" in b for b in blocs) == 1
    assert sum("S21.G00.30.002" in b for b in blocs) == 1


def test_fichier_unitaire_compte_une_declaration():
    premier = amorcages_depuis_mensuelle(MENSUELLE, siret=SIRET, constitue_le=JOUR)[0]
    lignes = fichier_d_un_salarie(premier).splitlines()
    assert lignes[-1] == "S90.G00.90.002,'1'"
    assert lignes[-2] == f"S90.G00.90.001,'{len(lignes)}'"


def test_fichier_de_tous_un_envoi_deux_declarations():
    amorcages = amorcages_depuis_mensuelle(MENSUELLE, siret=SIRET, constitue_le=JOUR)
    lignes = fichier_de_tous(amorcages).splitlines()
    assert sum(ligne.startswith("S10.G00.00.001,") for ligne in lignes) == 1
    assert sum(ligne.startswith("S20.G00.05.001,'08'") for ligne in lignes) == 2
    assert lignes[-1] == "S90.G00.90.002,'2'"
    assert lignes[-2] == f"S90.G00.90.001,'{len(lignes)}'"
    # Le fichier d'essai le reste.
    assert "S10.G00.00.005,'01'" in lignes


def test_sans_contact_refuse():
    sans_contact = "\n".join(
        ligne for ligne in MENSUELLE.splitlines() if not ligne.startswith("S20.G00.07")
    )
    with pytest.raises(ValueError, match="contact"):
        amorcages_depuis_mensuelle(sans_contact, siret=SIRET, constitue_le=JOUR)


def test_siret_illisible_refuse():
    with pytest.raises(ValueError, match="SIRET"):
        amorcages_depuis_mensuelle(MENSUELLE, siret="123", constitue_le=JOUR)


def test_route_branchee():
    from app.modules.exports.api.router import router

    assert "/api/exports/dsn-amorcage" in {r.path for r in router.routes}


def test_service_rend_l_essai_en_iso_8859_15(monkeypatch):
    import base64

    from app.modules.exports.application import amorcage as service

    appels = {}

    def faux_generer(company_id, periode, dsn_type, **kw):
        appels.update(kw)
        return MENSUELLE.replace("DUPONT", "DUPONT-LÉO").encode("iso-8859-15")

    monkeypatch.setattr(service, "generate_dsn_file", faux_generer)
    monkeypatch.setattr(service.settings_repository, "charger", lambda cid: REGLAGES)
    monkeypatch.setattr(service, "get_company_data", lambda cid: {"siret": SIRET})
    monkeypatch.setattr(service.etat_conformite, "DEPOSABLE", False)
    r = service.changement_de_logiciel("c1", "2026-10", essai=False)
    assert r["essai"] is True and appels["essai"] is True and appels["pour_signalement"] is True
    assert r["nom_fichier"] == "adv_changement_logiciel_2026_10_essai.dsn"
    octets = base64.b64decode(r["contenu_base64"])
    assert "DUPONT-LÉO".encode("iso-8859-15") in octets
    assert [s["nom"] for s in r["salaries"]] == ["DUPONT-LÉO", "MARTIN"]


# --- Embauche (motif 01) ---------------------------------------------------

CONTRAT = "".join(
    f"S21.G00.40.{n:03d},'{v}'\n"
    for n, v in (
        (1, "05102026"), (2, "06"), (3, "04"), (4, "623e"), (6, "Soudeur"), (7, "01"),
        (8, "99"), (9, "00000"), (11, "10"), (12, "151.67"), (13, "151.67"), (14, "10"),
        (16, "99"), (17, "3248"), (18, "200"), (19, SIRET), (20, "200"), (24, "99"),
        (26, "99"), (36, "01"), (37, "01"),
    )
)

EMBAUCHE = (
    MENSUELLE[: MENSUELLE.index("S21.G00.20.001")]
    + "S21.G00.15.001,'CONTRAT-SANTE'\n"
    "S21.G00.15.002,'779558501'\n"
    "S21.G00.15.005,'2'\n"
    "S21.G00.20.001,'URSSAF'\n"
    + _individu("1800175000001", "DUPONT", "Jean").split("S21.G00.40.001")[0]
    + CONTRAT
    + "S21.G00.70.004,'E'\n"
    "S21.G00.70.012,'9'\n"
    "S21.G00.70.013,'2'\n"
    "S21.G00.50.001,'31102026'\n"
    "S21.G00.50.002,'1.00'\n"
    "S21.G00.51.001,'05102026'\n"
    "S21.G00.51.013,'1.00'\n"
    "S21.G00.86.001,'07'\n"
    "S21.G00.86.002,'01'\n"
    "S21.G00.86.003,'27'\n"
    "S21.G00.86.005,'00000'\n"
    "S90.G00.90.001,'60'\nS90.G00.90.002,'1'\n"
)
A_L_HEURE = datetime(2026, 12, 26, 9, 5)


def _embauche(texte=EMBAUCHE, constitue_a=A_L_HEURE, rang=1):
    return amorcage_d_embauche(texte, constitue_a=constitue_a, rang=rang)


def _bloc(amorcage, rubrique):
    return next(b for b in amorcage.blocs if rubrique in b)


def test_embauche_declaration_motif_01_sans_siret_d_avant():
    declaration = _bloc(_embauche(), "S20.G00.05.001")
    assert declaration["S20.G00.05.001"] == "08"
    assert declaration["S20.G00.05.011"] == "01"
    assert declaration["S20.G00.05.007"] == "26122026"
    assert "S20.G00.05.012" not in declaration


def test_embauche_porte_le_contrat_et_aucun_montant():
    amorcage = _embauche()
    rubriques = {code for bloc in amorcage.blocs for code in bloc}
    assert rubriques <= PERMISES_MOTIF_01
    assert _bloc(amorcage, "S21.G00.40.009")["S21.G00.40.004"] == "623e"
    assert not any(code.startswith(("S21.G00.5", "S21.G00.78", "S21.G00.20")) for code in rubriques)
    assert "S21.G00.70.012" not in rubriques


def test_embauche_seulement_les_adhesions_citees():
    """CCH-13 de S20.G00.05.001 : une adhésion sans affiliation est refusée."""
    adhesions = [b["S21.G00.15.005"] for b in _embauche().blocs if "S21.G00.15.005" in b]
    assert adhesions == ["2"]


def test_embauche_affiliation_sans_adhesion_ecartee():
    """70.013 est « O » en colonne 08 : l'ancien chemin de la fiche ne la porte pas."""
    amorcage = _embauche(EMBAUCHE.replace("S21.G00.70.013,'2'\n", ""))
    assert not any(code.startswith(("S21.G00.70", "S21.G00.15")) for b in amorcage.blocs for code in b)


def test_embauche_anciennete_au_jour_du_signalement():
    assert _bloc(_embauche(), "S21.G00.86.002") == {
        "S21.G00.86.001": "07",
        "S21.G00.86.002": "02",
        "S21.G00.86.003": "2",
        "S21.G00.86.005": "00000",
    }
    premier_jour = _bloc(_embauche(constitue_a=datetime(2026, 10, 5, 8, 0)), "S21.G00.86.002")
    assert (premier_jour["S21.G00.86.002"], premier_jour["S21.G00.86.003"]) == ("01", "1")


def test_embauche_numero_d_ordre_unique_a_la_seconde():
    numeros = {
        _bloc(_embauche(constitue_a=h, rang=r), "S20.G00.05.004")["S20.G00.05.004"]
        for h in (A_L_HEURE, datetime(2026, 12, 26, 9, 5, 1))
        for r in (1, 2)
    }
    assert numeros == {"261226090500001", "261226090500002", "261226090501001", "261226090501002"}
    assert all(len(n) <= 15 for n in numeros)


@pytest.mark.parametrize(
    ("ligne", "attendu"),
    [
        ("S21.G00.40.004,'623e'\n", "code PCS-ESE"),
        ("S21.G00.30.015,'FR'\n", "prévenez l'équipe Martine"),
        ("S21.G00.15.005,'2'\n", "pas dans les réglages DSN"),
        ("S21.G00.40.036,'01'\n", "rubrique S21.G00.40.036"),
    ],
)
def test_embauche_incomplete_refusee_en_clair(ligne, attendu):
    with pytest.raises(ValueError, match=attendu):
        _embauche(EMBAUCHE.replace(ligne, ""))


def test_embauche_avant_l_entree_refusee():
    with pytest.raises(ValueError, match="date de début"):
        _embauche(constitue_a=datetime(2026, 10, 3, 8, 0))


def _service_embauches(monkeypatch, lignes):
    from app.modules.exports.application import amorcage as service

    appels = {}

    def faux_fichiers(company_id, periode, **kw):
        appels.update(kw)
        return lignes

    monkeypatch.setattr(service, "fichiers_des_embauches", faux_fichiers)
    monkeypatch.setattr(service.settings_repository, "charger", lambda cid: REGLAGES)
    monkeypatch.setattr(service, "get_company_data", lambda cid: {"siret": SIRET})
    monkeypatch.setattr(service.etat_conformite, "DEPOSABLE", False)
    return service.signalements("c1", "2026-10", motif="01", essai=False), appels


def test_service_embauche_rend_fichier_exclus_et_avis(monkeypatch):
    import base64

    r, appels = _service_embauches(
        monkeypatch,
        [
            {"fiche": {"last_name": "PARFAIT", "first_name": "Zoé"}, "raison": "entrée prévue"},
            {
                "fiche": {"last_name": "DUPONT", "first_name": "Jean"},
                "texte": EMBAUCHE,
                "avis": ["motif de recours du CDD"],
            },
            {
                "fiche": {"last_name": "VIDE", "first_name": "Léa"},
                "texte": EMBAUCHE.replace("S21.G00.40.004,'623e'\n", ""),
                "avis": [],
            },
        ],
    )
    assert r["essai"] is True and appels["essai"] is True
    assert r["nom_fichier"] == "adv_embauche_2026_10_essai.dsn"
    assert [s["nom"] for s in r["salaries"]] == ["DUPONT"]
    assert [(e["nom"], e["raison"]) for e in r["exclus"]] == [
        ("PARFAIT", "entrée prévue"),
        ("VIDE", "à compléter sur sa fiche : code PCS-ESE"),
    ]
    assert r["avis"][0]["nom"] == "DUPONT" and "motif de recours" in r["avis"][0]["raison"]
    assert b"S20.G00.05.011,'01'" in base64.b64decode(r["contenu_base64"])


def test_service_embauche_sans_entree_pas_de_fichier(monkeypatch):
    r, _ = _service_embauches(monkeypatch, [])
    assert r["contenu_base64"] == "" and r["salaries"] == [] and "rien à signaler" in r["message"]


def test_service_motif_et_mois_verifies():
    from app.modules.exports.application import amorcage as service

    with pytest.raises(ValueError, match="Motif"):
        service.signalements("c1", "2026-10", motif="02")
    with pytest.raises(ValueError, match="Mois"):
        service.signalements("c1", "2026-13", motif="01")


def _base_embauches(monkeypatch, fiches):
    """`fichiers_des_embauches` sans base : la fiche du jour vaut pour le mois."""
    from types import SimpleNamespace

    from app.modules.dsn_export.domain.settings import DsnSettings
    from app.modules.exports.infrastructure import export_dsn as infra

    class Requete:
        def table(self, _nom):
            return self

        def select(self, _colonnes):
            return self

        def eq(self, *_a):
            return self

        def execute(self):
            return SimpleNamespace(data=fiches)

    recus = []

    def faux_build(company, lignes, period, **kw):
        recus.append((lignes, kw))
        raise infra.DsnBuildError("Aucun salarié", ("NIR refusé",))

    monkeypatch.setattr(infra, "supabase", Requete())
    monkeypatch.setattr(infra, "get_company_data", lambda cid: {"siret": SIRET})
    monkeypatch.setattr(infra, "fiche_du_mois", lambda e, y, m: dict(e))
    monkeypatch.setattr(infra, "_fiche_dsn", lambda e, p: e)
    monkeypatch.setattr(infra.settings_repository, "charger", lambda cid: DsnSettings())
    monkeypatch.setattr(infra, "build_parsed_dsn_from_payroll", faux_build)
    lignes = infra.fichiers_des_embauches(
        "c1", "2026-12", essai=True, norme="P26V01", aujourd_hui=JOUR
    )
    return lignes, recus


def _fiche(nom, entree, **champs):
    return {
        "id": nom,
        "last_name": nom,
        "first_name": "A",
        "nir": "180017500000123",
        "date_naissance": "1980-01-01",
        "lieu_naissance": "PARIS (75)",
        "adresse": {"rue": "1 rue du Test", "code_postal": "75001", "ville": "PARIS"},
        "contract_type": "CDI",
        "hire_date": entree,
        "classification_conventionnelle": {"pcs": "623e"},
        **champs,
    }


def test_seules_les_entrees_effectives_du_mois(monkeypatch):
    lignes, recus = _base_embauches(
        monkeypatch,
        [
            _fiche("AVANT", "2026-11-30"),
            _fiche("FUTUR", "2026-12-28"),
            _fiche("ENTRE", "2026-12-01"),
            _fiche("SANSNIR", "2026-12-02", nir=""),
            _fiche("SANSDATE", None),
        ],
    )
    assert [(ligne["fiche"]["last_name"], ligne["raison"]) for ligne in lignes] == [
        ("ENTRE", "NIR refusé"),
        ("SANSNIR", "à compléter sur sa fiche : numéro de sécurité sociale"),
        ("FUTUR", "entrée prévue le 28/12/2026"),
    ]
    # Un seul salarié par fichier, sans contrôle des cotisations.
    assert [len(l) for l, _ in recus] == [1] and recus[0][1]["require_cotisation_codes"] is False
