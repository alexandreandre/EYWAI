"""Retraite progressive en P27V01 : S21.G00.40.085 et S21.G00.40.044.

Cahier technique 2027.1.3 : 40.085 « Maintien d'assiette pour les salariés en
forfait jours réduits » (p. 216), interdite hors unité « 20 - forfait jour »
(CCH-16 de 40.011, p. 189) ; 40.044 interdite hors temps partiel (CCH-12 de
40.014, p. 191). Salariés et montants inventés.
"""

from __future__ import annotations

import pytest

from app.modules.dsn_export.application.builder import build_parsed_dsn_from_payroll
from app.modules.dsn_export.domain.writer import encode_dsn_bytes

pytestmark = pytest.mark.unit

SOCIETE = {
    "siret": "12345678900015",
    "name": "SOCIETE TEST",
    "code_naf": "2562B",
    "address": {"rue": "1 RUE TEST", "code_postal": "75001", "ville": "PARIS"},
}
FORFAIT = {"is_forfait_jour": True, "statut": "Cadre"}
PARTIEL = {"is_temps_partiel": True, "duree_hebdomadaire": 28}


def _ligne_de(coti_id, montant=10.0):
    return {"coti_id": coti_id, "libelle": coti_id, "base": 500.0,
            "taux_salarial": 0.02, "montant_salarial": montant}


BASE = [_ligne_de("surcotisation_vieillesse_plafonnee"), _ligne_de("surcotisation_vieillesse_deplafonnee")]
COMPLEMENTAIRE = [_ligne_de("surcotisation_retraite_comp_t1"), _ligne_de("surcotisation_ceg_t1")]


def _fichier(periode, temps, reglage, surcotisation=(), **champs):
    specificites = {"retraite_progressive": reglage} if reglage is not None else {}
    if temps is FORFAIT:
        specificites["forfait_annual_days"] = 174
    fiche = {
        "id": "emp-1", "first_name": "Prenom", "last_name": "Nom", "nir": "1640175123456",
        "sexe": "M", "date_naissance": "1964-01-15", "lieu_naissance": "PARIS",
        "contract_type": "CDI", "hire_date": "2010-01-01", "statut": "Non-Cadre",
        "adresse": {"rue": "10 AVENUE TEST", "code_postal": "75010", "ville": "PARIS"},
        "idcc": "1486", "pcs": "389a", "job_title": "Technicien",
        "specificites_paie": specificites, **temps, **champs,
    }
    bulletin = {
        "salaire_brut": 3700.0,
        "synthese_net": {"net_imposable": 3000.0, "net_a_payer": 2900.0},
        "structure_cotisations": {"bloc_principales": list(surcotisation)},
    }
    dsn, avertissements = build_parsed_dsn_from_payroll(
        SOCIETE, [{"employee": fiche, "payslip_data": bulletin}], periode
    )
    return encode_dsn_bytes(dsn).decode("latin-1"), avertissements


def _valeurs(texte, rubrique):
    return [l.split(",", 1)[1].strip("'\r") for l in texte.splitlines() if l.startswith(rubrique + ",")]


def _reglage(vieillesse=True, complementaire=True, **champs):
    return {"actif": True, "quotite": 0.8, "date_debut": "2026-10-01",
            "vieillesse_temps_plein": vieillesse, "complementaire_temps_plein": complementaire, **champs}


# --- S21.G00.40.085 et 40.044 -------------------------------------------------


@pytest.mark.parametrize(
    "surcotisation, attendu",
    [(BASE, "01"), (BASE + COMPLEMENTAIRE, "02"), (COMPLEMENTAIRE, "03")],
    ids=["base_seule", "base_et_complementaire", "complementaire_seule"],
)
def test_forfait_jours_en_2027_la_rubrique_40_085(surcotisation, attendu):
    texte, avertissements = _fichier("2027-01", FORFAIT, _reglage(), surcotisation)
    assert _valeurs(texte, "S21.G00.40.085") == [attendu]
    assert _valeurs(texte, "S21.G00.40.044") == []
    assert not [a for a in avertissements if "40.044" in a or "40.085" in a]


@pytest.mark.parametrize("surcotisation, attendu", [(BASE, "01"), (BASE + COMPLEMENTAIRE, "02")])
def test_temps_partiel_en_2027_la_40_044_reste(surcotisation, attendu):
    texte, _ = _fichier("2027-01", PARTIEL, _reglage(), surcotisation)
    assert _valeurs(texte, "S21.G00.40.044") == [attendu]
    assert _valeurs(texte, "S21.G00.40.085") == []


def test_a_l_heure_et_a_temps_plein_en_2027_ni_l_une_ni_l_autre():
    """Fiche restée à 35 h : 40.044 (CCH-12) et 40.085 (CCH-16) sont interdites ; on le dit."""
    texte, avertissements = _fichier("2027-01", {"duree_hebdomadaire": 35}, _reglage(), BASE)
    assert _valeurs(texte, "S21.G00.40.044") == [] and _valeurs(texte, "S21.G00.40.085") == []
    assert any("temps plein" in a and "40.044" in a for a in avertissements)


def test_forfait_sans_surcotisation_au_bulletin_rien_et_averti():
    texte, avertissements = _fichier("2027-01", FORFAIT, _reglage())
    assert _valeurs(texte, "S21.G00.40.085") == []
    assert any("aucune surcotisation au bulletin" in a and "S21.G00.40.085" in a for a in avertissements)


@pytest.mark.parametrize("temps", [FORFAIT, PARTIEL], ids=["forfait", "partiel"])
def test_en_2026_rien_ne_change(temps):
    texte, _ = _fichier("2026-12", temps, _reglage(), BASE + COMPLEMENTAIRE)
    assert _valeurs(texte, "S21.G00.40.044") == ["02"]
    assert _valeurs(texte, "S21.G00.40.085") == []
    assert "S21.G00.75." not in texte


def test_en_2026_la_complementaire_seule_au_forfait_reste_vide_et_avertie():
    texte, avertissements = _fichier("2026-12", FORFAIT, _reglage(), COMPLEMENTAIRE)
    assert _valeurs(texte, "S21.G00.40.044") == []
    assert any("cahier 2026" in a for a in avertissements)
