"""Retraite progressive en P27V01 : S21.G00.40.085 et bloc S21.G00.75.

Cahier technique 2027.1.3 : 40.085 « Maintien d'assiette pour les salariés en
forfait jours réduits » (p. 216), interdite hors unité « 20 - forfait jour »
(CCH-16 de 40.011, p. 189) ; 40.044 interdite hors temps partiel (CCH-12 de
40.014, p. 191) ; bloc 75 « Aménagement du temps de travail » (p. 297-298),
motif 645, entre le 65 et le 70. Salariés et montants inventés.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.dsn_export.application.builder import build_parsed_dsn_from_payroll
from app.modules.dsn_export.domain.amenagement_temps_travail import bloc_retraite_progressive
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


# --- Bloc S21.G00.75 ----------------------------------------------------------


@pytest.mark.parametrize("temps", [FORFAIT, PARTIEL], ids=["forfait", "partiel"])
def test_le_motif_645_se_declare_aux_heures_comme_au_forfait(temps):
    texte, _ = _fichier("2027-02", temps, _reglage(date_debut="2027-02-08", date_fin="2028-06-30"))
    assert _valeurs(texte, "S21.G00.75.001") == ["645"]
    assert _valeurs(texte, "S21.G00.75.002") == ["08022027"]
    assert _valeurs(texte, "S21.G00.75.003") == ["30062028"]


def test_le_bloc_75_se_place_entre_le_contrat_et_les_affiliations():
    texte, _ = _fichier("2027-01", PARTIEL, _reglage(),
                        affiliations_psc=[{"option": "ISOLE", "population": "ENS",
                                           "id_affiliation": "1", "id_contrat": "1"}])
    blocs = [l[:10] for l in texte.splitlines()]
    ordre = [b for i, b in enumerate(blocs) if (i == 0 or blocs[i - 1] != b) and b in (
        "S21.G00.40", "S21.G00.75", "S21.G00.70", "S21.G00.71", "S21.G00.50")]
    assert ordre == ["S21.G00.40", "S21.G00.75", "S21.G00.70", "S21.G00.71", "S21.G00.50"]


def test_le_bloc_75_se_repete_chaque_mois_avec_la_meme_date():
    """« Elle doit rester la même dans cette rubrique sur toutes les DSN mensuelles. »"""
    for periode in ("2027-03", "2027-04", "2027-12"):
        texte, _ = _fichier(periode, PARTIEL, _reglage(date_debut="2027-03-01"))
        assert _valeurs(texte, "S21.G00.75.002") == ["01032027"], periode
        assert _valeurs(texte, "S21.G00.75.003") == []


def test_sans_reglage_ou_hors_periode_pas_de_bloc_75():
    for reglage in (None, _reglage(actif=False), _reglage(date_debut="2027-02-01"),
                    _reglage(date_fin="2026-12-31")):
        assert "S21.G00.75." not in _fichier("2027-01", PARTIEL, reglage)[0]


def _bloc(reglage, periode=(2027, 1), debut_contrat=date(2010, 1, 1), fin_contrat=None):
    return bloc_retraite_progressive(
        {"retraite_progressive": reglage}, annee=periode[0], mois=periode[1],
        debut_contrat=debut_contrat, fin_contrat=fin_contrat,
    )


def test_commencee_en_2026_elle_se_declare_depuis_le_1er_janvier_2027():
    """Fiche consigne net-entreprises n° 3394 (02/09/2026), cas 2."""
    bloc, avertissement = _bloc(_reglage(date_debut="2026-10-01"), periode=(2027, 5))
    assert bloc == {"S21.G00.75.001": "645", "S21.G00.75.002": "01012027"}
    assert avertissement is None


def test_le_debut_ne_precede_pas_le_contrat():
    """CCH-11 de 75.002 : un contrat commencé pendant la retraite progressive."""
    bloc, _ = _bloc(_reglage(), periode=(2027, 3), debut_contrat=date(2027, 3, 15))
    assert bloc["S21.G00.75.002"] == "15032027"


def test_un_contrat_fini_avant_le_debut_ne_porte_pas_de_bloc():
    """CCH-12 de 75.002 : le début ne dépasse pas la fin du contrat."""
    assert _bloc(_reglage(date_debut="2027-03-16"), periode=(2027, 3), fin_contrat=date(2027, 3, 15)) == (None, None)
    bloc, _ = _bloc(_reglage(date_debut="2027-03-15"), periode=(2027, 3), fin_contrat=date(2027, 3, 15))
    assert bloc["S21.G00.75.002"] == "15032027"


def test_finie_avant_le_contrat_ou_avant_2027_pas_de_bloc():
    assert _bloc(_reglage(date_fin="2027-03-10"), periode=(2027, 3), debut_contrat=date(2027, 3, 15)) == (None, None)
    assert _bloc(_reglage(), periode=(2026, 12)) == (None, None)


def test_sans_date_de_debut_pas_de_bloc_et_on_le_dit():
    bloc, avertissement = _bloc(_reglage(date_debut=None))
    assert bloc is None
    assert "date de début" in avertissement and "S21.G00.75" in avertissement


def test_le_bloc_75_suit_meme_sans_surcotisation():
    """L'aménagement porte sur le temps de travail, pas sur les cotisations."""
    assert _bloc(_reglage(vieillesse=False, complementaire=False))[0]["S21.G00.75.001"] == "645"
