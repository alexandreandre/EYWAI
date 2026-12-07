"""Libellés de travail jamais montrés : origine d'import, classe au format Silae."""

from __future__ import annotations

import copy

import pytest

from app.modules.payroll.documents.bulletin_view import construire_vue_bulletin
from app.modules.payroll.documents.detail_du_bulletin import construire_detail
from app.modules.payroll.domain.libelle_affiche import classification_lisible, libelle_sans_origine
from tests.unit.payroll.test_bulletin_view import bulletin_avec_cotisations, bulletin_minimal

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("brut", "affiche"),
    [
        ("Prévoyance (import DSN)", "Prévoyance"),
        ("Prévoyance META TU1 (import bulletin mai)", "Prévoyance META TU1"),
        ("Prévoyance META TU2 (import bulletin)", "Prévoyance META TU2"),
        ("Prévoyance cadre TA (import DSN)", "Prévoyance cadre TA"),
        ("Mutuelle isolé + enfant(s) (Quadra)", "Mutuelle isolé + enfant(s)"),
        ("Non-cadre", "Mutuelle non-cadre"),
        ("Non-cadre · 118.76 € / 51.48 €", "Mutuelle non-cadre"),
        ("Cadre", "Mutuelle cadre"),
        ("Cotisation APEC (Cadres)", "Cotisation APEC (Cadres)"),
        ("Indemnité de rupture (part exonérée)", "Indemnité de rupture (part exonérée)"),
        ("", ""),
        (None, ""),
    ],
)
def test_l_origine_de_l_import_ne_s_affiche_pas(brut, affiche):
    assert libelle_sans_origine(brut) == affiche


@pytest.mark.parametrize(
    ("brut", "affiche"),
    [
        ("Groupe,D,Classe,8,", "Groupe D - Classe 8"),
        ("Groupe,A,Classe,1,", "Groupe A - Classe 1"),
        ("Groupe,,Classe,,", ""),
        ("2 A", "2 A"),
        ("700", "700"),
        ("Groupe 3", "Groupe 3"),
        (None, ""),
    ],
)
def test_la_classe_silae_se_lit_en_francais(brut, affiche):
    assert classification_lisible(brut) == affiche


def test_le_bulletin_imprime_la_classe_lisible():
    bulletin = bulletin_minimal()
    bulletin["en_tete"]["salarie"]["classification_brute"] = {
        "idcc": "3248",
        "niveau_dsn": "Groupe,D,Classe,8,",
    }
    assert construire_vue_bulletin(bulletin)["identite"]["classification"] == "Groupe D - Classe 8"


def _avec_prevoyance_importee():
    bulletin = copy.deepcopy(bulletin_avec_cotisations())
    rubrique = bulletin["cotisations_officielles"][0]
    rubrique["lignes"] = [
        {
            "libelle": "Prévoyance META TU1 (import bulletin mai)",
            "base": 2000.0,
            "taux_salarial": 0.005,
            "montant_salarial": 10.0,
            "taux_patronal": 0.005,
            "montant_patronal": 10.0,
        }
    ]
    return bulletin


def test_le_bulletin_et_le_detail_taisent_l_import_sans_toucher_au_bulletin_enregistre():
    bulletin = _avec_prevoyance_importee()
    for rendu in (construire_vue_bulletin(bulletin), construire_detail(bulletin)):
        assert "import bulletin" not in str(rendu)
    enregistre = bulletin["cotisations_officielles"][0]["lignes"][0]["libelle"]
    assert enregistre == "Prévoyance META TU1 (import bulletin mai)"


def test_le_bulletin_et_le_detail_nomment_la_mutuelle_reprise_d_une_dsn():
    """07/12 : le bulletin de l'expert-comptable imprimait « Non-cadre · 118.76 € / 51.48 € »."""
    bulletin = _avec_prevoyance_importee()
    ligne = bulletin["cotisations_officielles"][0]["lignes"][0]
    ligne["libelle"] = "Non-cadre · 118.76 € / 51.48 €"
    for rendu in (construire_vue_bulletin(bulletin), construire_detail(bulletin)):
        assert "Mutuelle non-cadre" in str(rendu)
        assert "118.76" not in str(rendu)
    assert ligne["libelle"] == "Non-cadre · 118.76 € / 51.48 €"
