"""Signalement d'amorçage, motif 07 (changement de logiciel), tiré de la DSN mensuelle."""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.dsn_export.domain.amorcage import (
    PERMISES_MOTIF_07,
    amorcages_depuis_mensuelle,
    fichier_d_un_salarie,
    fichier_de_tous,
)
from app.modules.dsn_export.domain.fctu import _blocs

SIRET = "11122233300018"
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
    monkeypatch.setattr(service, "get_company_data", lambda cid: {"siret": SIRET})
    monkeypatch.setattr(service.etat_conformite, "DEPOSABLE", False)
    r = service.changement_de_logiciel("c1", "2026-10", essai=False)
    assert r["essai"] is True and appels["essai"] is True and appels["pour_signalement"] is True
    assert r["nom_fichier"] == "adv_changement_logiciel_2026_10_essai.dsn"
    octets = base64.b64decode(r["contenu_base64"])
    assert "DUPONT-LÉO".encode("iso-8859-15") in octets
    assert [s["nom"] for s in r["salaries"]] == ["DUPONT-LÉO", "MARTIN"]
