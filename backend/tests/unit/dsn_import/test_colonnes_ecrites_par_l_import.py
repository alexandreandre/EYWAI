"""Les champs que l'import écrit sur une société existent dans la table (essai réel du 01/12).

« address » (dictionnaire) partait avec l'adresse à plat : la table n'a pas cette
colonne, et toute l'écriture était refusée (création, mise à jour, société vierge).
Colonnes relevées dans la base de test le 01/12/2026.
"""

from app.modules.dsn_import.application.societe_vierge import CHAMPS_D_IDENTITE, identite_de_la_dsn

COLONNES_DE_COMPANIES = {
    "company_name", "raison_sociale", "siret", "siren", "code_naf", "naf_ape", "effectif",
    "adresse_rue", "adresse_code_postal", "adresse_ville", "taux_at_mp", "paie_jour_de_fin",
    "paie_occurrence", "settings", "dsn_sync_mode", "is_active", "group_id", "idcc",
}


def test_les_champs_d_identite_sont_des_colonnes():
    assert set(CHAMPS_D_IDENTITE) <= COLONNES_DE_COMPANIES
    assert "address" not in CHAMPS_D_IDENTITE


def test_l_identite_posee_sur_la_societe_vierge_n_ecrit_que_des_colonnes():
    payload = {
        "company_name": "Établissement OYONNAX (00014)", "siret": "01837274800014", "siren": "018372748",
        "code_naf": "2229A", "naf_ape": "2229A",
        "address": {"rue": "14 rue Fictive", "code_postal": "01100", "ville": "OYONNAX"},
        "adresse_rue": "14 rue Fictive", "adresse_code_postal": "01100", "adresse_ville": "OYONNAX",
        "taux_at_mp": 2.5, "paie_jour_de_fin": 31, "paie_occurrence": -1,
        "dsn_organismes": [{"identifiant": "1"}], "_payroll_conflicts": [],
    }
    donnees = identite_de_la_dsn(payload, {"autre": 1})
    assert set(donnees) <= COLONNES_DE_COMPANIES
    assert donnees["settings"] == {"autre": 1, "dsn_import": {"organismes": [{"identifiant": "1"}]}}
