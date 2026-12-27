"""Pays de naissance déduit du numéro de sécurité sociale (table COG de l'INSEE)."""

from __future__ import annotations

import pytest

from app.modules.dsn_export.application.builder import _naissance
from app.modules.dsn_export.domain.pays_naissance import (
    _CODES_PAR_PAYS,
    pays_de_naissance_du_nir,
)


@pytest.mark.parametrize(
    ("code", "pays"),
    [
        ("139", "PT"),
        ("352", "DZ"),
        ("212", "AF"),
        ("324", "CG"),
        ("312", "CD"),
        # Codes d'extension : la première série du pays est pleine.
        ("353", "DZ"),
        ("380", "MA"),
        ("272", "AF"),
    ],
)
def test_pays_du_nir(code, pays):
    assert pays_de_naissance_du_nir(f"1800199{code}00123") == pays


@pytest.mark.parametrize("nir", ["180017500000123", "18001", "", "180019999900123", "180019710100123"])
def test_rien_ne_se_deduit(nir):
    """Né en France, NIR trop court, code inconnu, outre-mer."""
    assert pays_de_naissance_du_nir(nir) == ""


def test_table_sans_doublon():
    codes = [c for liste in _CODES_PAR_PAYS.values() for c in liste.split()]
    assert len(codes) == len(set(codes)) == 315
    assert all(len(p) == 2 and p.isupper() for p in _CODES_PAR_PAYS)


def test_embauche_nee_a_l_etranger_se_declare():
    lieu, departement, pays, avis = _naissance({"lieu_naissance": "PORTO (99)"}, "180019913900123")
    assert (lieu, departement, pays, avis) == ("PORTO", "99", "PT", [])


def test_la_declaration_du_cabinet_reste():
    fiche = {"specificites_paie": {"dsn_reprise": {"pays_naissance": "FR"}}}
    assert _naissance(fiche, "180019935200123")[1:3] == ("99", "FR")


def test_code_inconnu_garde_son_avertissement():
    *_, pays, avis = _naissance({"lieu_naissance": "X (99)"}, "180019999900123")
    assert pays == "" and "pays de naissance inconnu" in avis[0]
