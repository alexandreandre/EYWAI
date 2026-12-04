"""Prévoyance attribuée d'office selon le statut (retour du 04/12/2026).

« Quand je crée un salarié qui est non cadre, ça applique automatiquement la prévoyance
non-cadre » : la formule de la catégorie est posée à une fiche dont la prévoyance n'est pas
décidée ; une prévoyance décochée par la RH le reste. Relecture du 04/12 : une formule posée
n'est jamais remplacée par le serveur, et à l'import la DSN fait foi.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.prevoyance_formules.application import d_office
from app.modules.prevoyance_formules.domain import rules
from app.shared.domain.prevoyance_obligatoire import (
    CODE_CADRE_SANS_LIGNE,
    CODE_COCHEE_SANS_LIGNE,
    CODE_FORMULE_NON_ATTRIBUEE,
    alertes_prevoyance_de_la_fiche,
    cochee_sans_ligne,
    formule_non_attribuee,
)

pytestmark = pytest.mark.unit

TA = {"libelle": "Prévoyance TA", "salarial": 0.005, "patronal": 0.005, "base": "brut_plafonne"}
TB = {"libelle": "Prévoyance TB", "salarial": 0.0116, "patronal": 0.0116, "base": "tranche_2"}
CADRE_TA = {"libelle": "Prévoyance cadre TA", "salarial": 0.0, "patronal": 0.0158, "base": "brut_plafonne"}

NC = {"id": "nc", "libelle": "Prévoyance non-cadre", "statut_categoriel": "non_cadre", "lignes": [TA, TB], "is_active": True}
NC_B = {"id": "nc_b", "libelle": "Prévoyance non-cadre B", "statut_categoriel": "non_cadre", "lignes": [TA], "is_active": True}
CA = {"id": "ca", "libelle": "Prévoyance cadre", "statut_categoriel": "cadre", "lignes": [CADRE_TA], "is_active": True}
TOUS = {"id": "tous", "libelle": "Prévoyance de tous", "statut_categoriel": "tous", "lignes": [TA], "is_active": True}


def _lire(*formules):
    return lambda _societe: [dict(f) for f in formules]


# --- Laquelle est attribuée -------------------------------------------------------------------


def test_la_seule_formule_de_la_categorie_est_attribuee():
    assert rules.formule_d_office([NC, CA], cadre=False)["id"] == "nc"
    assert rules.formule_d_office([NC, CA], cadre=True)["id"] == "ca"


def test_deux_formules_sans_marque_rien_n_est_attribue():
    assert rules.formule_d_office([NC, NC_B, CA], cadre=False) is None


def test_deux_formules_celle_marquee_par_defaut_est_attribuee():
    assert rules.formule_d_office([NC, {**NC_B, "par_defaut": True}], cadre=False)["id"] == "nc_b"


def test_la_formule_de_la_categorie_passe_avant_celle_de_tous():
    assert rules.formule_d_office([TOUS, CA], cadre=True)["id"] == "ca"
    assert rules.formule_d_office([TOUS, CA], cadre=False)["id"] == "tous"


def test_une_formule_retiree_n_est_jamais_attribuee():
    assert rules.formule_d_office([{**NC, "is_active": False}, CA], cadre=False) is None


# --- Quand elle l'est -------------------------------------------------------------------------


def test_prevoyance_jamais_choisie_ou_cochee_sans_ligne_recoit_la_formule():
    for prevoyance in (None, {}, {"adhesion": True, "lignes_specifiques": []}):
        nouvelle = rules.prevoyance_d_office(prevoyance, [NC, CA], cadre=False)
        assert nouvelle["adhesion"] is True
        assert nouvelle["formule_id"] == "nc"
        assert nouvelle[rules.CLE_D_OFFICE] is True
        assert [l["libelle"] for l in nouvelle["lignes_specifiques"]] == ["Prévoyance TA", "Prévoyance TB"]


def test_une_prevoyance_decochee_par_la_rh_reste_decochee():
    assert rules.prevoyance_d_office({"adhesion": False}, [NC, CA], cadre=False) is None


def test_des_lignes_saisies_ou_reprises_de_la_dsn_restent():
    prevoyance = {"adhesion": True, "lignes_specifiques": [TA]}
    assert rules.prevoyance_d_office(prevoyance, [NC, CA], cadre=False) is None


def test_une_formule_posee_n_est_jamais_remplacee_par_le_serveur():
    """Même de l'autre catégorie, même posée d'office : seul le formulaire la remplace."""
    for prevoyance in (rules.attribuer_d_office(None, NC), rules.appliquer_formule(None, NC)):
        assert rules.prevoyance_d_office(prevoyance, [NC, CA], cadre=True) is None
    d_office_autre = rules.attribuer_d_office(None, NC)
    assert rules.prevoyance_d_office(d_office_autre, [NC, {**NC_B, "par_defaut": True}], cadre=False) is None


def test_statut_cadre_classification_non_cadre_la_formule_cadre_de_la_rh_reste():
    """Relecture du 04/12 : 5 fiches de Mont Blanc Composite ont ce profil ; la formule cadre
    choisie par la RH était remplacée en silence par la non-cadre à l'enregistrement."""
    fiche = {
        "statut": "Cadre",
        "classification_conventionnelle": {"statut_categoriel": "Non-Cadre"},
        "specificites_paie": {"prevoyance": rules.appliquer_formule(None, CA)},
    }
    assert d_office.prevoyance_a_la_creation("c1", fiche, lire_formules=_lire(NC, CA)) is fiche
    envoi = {"statut": "Cadre", "job_title": "Ingénieur"}
    assert d_office.prevoyance_au_changement_de_statut({**fiche, "company_id": "c1"}, envoi,
                                                       lire_formules=_lire(NC, CA)) is envoi


def test_une_formule_choisie_par_la_rh_dans_la_categorie_reste():
    prevoyance = rules.appliquer_formule(None, NC_B)
    assert rules.prevoyance_d_office(prevoyance, [NC, {**NC_B}, {**NC, "id": "x", "par_defaut": True}], cadre=False) is None


def test_marquer_par_defaut_ne_laisse_qu_une_formule_par_categorie():
    assert rules.ids_par_defaut_apres([NC, NC_B, CA], ["nc", "ca"], "nc_b", True) == ["ca", "nc_b"]
    assert rules.ids_par_defaut_apres([NC, NC_B, CA], ["nc", "ca"], "nc", False) == ["ca"]


# --- Création ---------------------------------------------------------------------------------


def test_creation_d_un_non_cadre_sans_prevoyance_choisie():
    fiche = {"statut": "Non-Cadre", "specificites_paie": {"prevoyance": {"adhesion": True, "lignes_specifiques": []}}}
    cree = d_office.prevoyance_a_la_creation("c1", fiche, lire_formules=_lire(NC, CA))
    assert cree["specificites_paie"]["prevoyance"]["formule_id"] == "nc"


def test_creation_avec_la_prevoyance_decochee():
    fiche = {"statut": "Cadre", "specificites_paie": {"prevoyance": {"adhesion": False}}}
    assert d_office.prevoyance_a_la_creation("c1", fiche, lire_formules=_lire(NC, CA)) is fiche


def test_creation_d_un_stagiaire_ou_d_un_mandataire():
    for fiche in ({"statut": "Non-Cadre", "contract_type": "Stage"},
                  {"statut": "Cadre", "specificites_paie": {"is_mandataire_social": True}}):
        assert d_office.prevoyance_a_la_creation("c1", fiche, lire_formules=_lire(NC, CA)) is fiche


# --- Changement de statut ---------------------------------------------------------------------


def _fiche_non_cadre_d_office():
    return {"id": "e1", "company_id": "c1", "statut": "Non-Cadre",
            "specificites_paie": {"prevoyance": rules.attribuer_d_office(None, NC)}}


def test_passage_cadre_hors_formulaire_la_formule_posee_reste():
    envoi = {"statut": "Cadre"}
    assert d_office.prevoyance_au_changement_de_statut(_fiche_non_cadre_d_office(), envoi,
                                                       lire_formules=_lire(NC, CA)) is envoi


def test_passage_cadre_d_une_fiche_sans_prevoyance_decidee():
    fiche = {"id": "e1", "company_id": "c1", "statut": "Non-Cadre", "specificites_paie": {}}
    maj = d_office.prevoyance_au_changement_de_statut(fiche, {"statut": "Cadre"}, lire_formules=_lire(NC, CA))
    assert maj["statut"] == "Cadre"
    assert maj["specificites_paie"]["prevoyance"]["formule_id"] == "ca"


def test_la_prevoyance_envoyee_par_l_ecran_prime():
    envoi = {"statut": "Cadre", "specificites_paie": {"prevoyance": {"adhesion": False}}}
    assert d_office.prevoyance_au_changement_de_statut(_fiche_non_cadre_d_office(), envoi,
                                                       lire_formules=_lire(NC, CA)) is envoi


def test_meme_categorie_rien_ne_change():
    envoi = {"statut": "Non-Cadre", "job_title": "Opérateur"}
    assert d_office.prevoyance_au_changement_de_statut(_fiche_non_cadre_d_office(), envoi,
                                                       lire_formules=_lire(NC, CA)) is envoi


# --- Import DSN -------------------------------------------------------------------------------


def _import(prevoyance, statut="Non-Cadre", **autres):
    return {"statut": statut, "specificites_paie": {"prevoyance": prevoyance, "mutuelle": {"adhesion": True}}, **autres}


def test_import_sans_prevoyance_dans_la_dsn_rien_n_est_attribue():
    """La DSN fait foi (relecture du 04/12) : plasturgie avant trois mois, salarié hors du
    contrat… le vrai bulletin n'a pas de prévoyance, la fiche importée non plus."""
    lues = []
    entree = _import({"adhesion": False}, hire_date="2026-11-02")
    payload = d_office.prevoyance_de_l_import("c1", entree, None, lire_formules=lambda c: lues.append(c) or [NC, CA])
    assert payload is entree
    assert payload["specificites_paie"]["prevoyance"] == {"adhesion": False}
    assert lues == []  # les formules ne sont même pas lues


def test_import_sans_prevoyance_l_alerte_de_la_fiche_le_dit():
    fiche = d_office.prevoyance_de_l_import("c1", _import({"adhesion": False}), None, lire_formules=_lire(NC, CA))
    alertes = alertes_prevoyance_de_la_fiche(fiche, formule_de_la_categorie=lambda: NC)
    assert [a["code"] for a in alertes] == [CODE_FORMULE_NON_ATTRIBUEE]


def test_import_affiliation_sans_montant_recoit_la_formule_de_sa_categorie():
    dsn = {"adhesion": True, "dsn": {"reference_contrat": "PREV-1"}}
    payload = d_office.prevoyance_de_l_import("c1", _import(dsn), None, lire_formules=_lire(NC, CA))
    prevoyance = payload["specificites_paie"]["prevoyance"]
    assert prevoyance["formule_id"] == "nc" and prevoyance[rules.CLE_D_OFFICE] is True
    assert prevoyance["dsn"] == {"reference_contrat": "PREV-1"}
    assert payload["specificites_paie"]["mutuelle"] == {"adhesion": True}


def test_import_affiliation_sans_montant_la_fiche_garde_ses_lignes():
    existante = {"specificites_paie": {"prevoyance": rules.appliquer_formule(None, NC_B)}}
    entree = _import({"adhesion": True})
    assert d_office.prevoyance_de_l_import("c1", entree, existante, lire_formules=_lire(NC, CA)) is entree


def test_import_les_lignes_de_la_dsn_restent_et_retrouvent_leur_formule():
    dsn = {"adhesion": True, "lignes_specifiques": [dict(TA, id="prevoyance_dsn"), dict(TB, id="prevoyance_dsn_2")]}
    payload = d_office.prevoyance_de_l_import("c1", _import(dsn), None, lire_formules=_lire(NC, CA))
    assert payload["specificites_paie"]["prevoyance"]["lignes_specifiques"] == dsn["lignes_specifiques"]
    assert payload["specificites_paie"]["prevoyance"]["formule_id"] == "nc"


def test_import_des_lignes_differentes_restent_sans_formule():
    dsn = {"adhesion": True, "lignes_specifiques": [dict(TA, salarial=0.0051)]}
    entree = _import(dsn)
    assert d_office.prevoyance_de_l_import("c1", entree, None, lire_formules=_lire(NC, CA)) is entree


def test_import_mensuel_ne_defait_pas_une_formule_posee():
    existante = _fiche_non_cadre_d_office()
    payload = d_office.prevoyance_de_l_import("c1", _import({"adhesion": False}), existante,
                                              lire_formules=_lire(NC, CA))
    assert "prevoyance" not in payload["specificites_paie"]


def test_import_fiche_decochee_reste_decochee():
    existante = {"specificites_paie": {"prevoyance": {"adhesion": False}}}
    entree = _import({"adhesion": False})
    assert d_office.prevoyance_de_l_import("c1", entree, existante, lire_formules=_lire(NC, CA)) is entree


def test_import_contrat_termine_rien_n_est_attribue():
    entree = _import({"adhesion": True}, contract_end_date="2026-06-30")
    assert d_office.prevoyance_de_l_import("c1", entree, None, aujourd_hui=date(2026, 12, 4),
                                           lire_formules=_lire(NC, CA)) is entree


def test_formules_illisibles_la_fiche_reste_telle_quelle(monkeypatch):
    def panne(_societe):
        raise RuntimeError("base injoignable")

    monkeypatch.setattr(d_office, "formules_de_la_societe", panne)
    fiche = {"statut": "Non-Cadre"}
    assert d_office.prevoyance_a_la_creation("c1", fiche) is fiche


# --- Alerte : sans prévoyance alors qu'une formule de sa catégorie existe ---------------------


def test_alerte_sur_la_fiche_d_un_non_cadre_sans_prevoyance():
    fiche = {"statut": "Non-Cadre", "specificites_paie": {"prevoyance": {"adhesion": False}}}
    alertes = alertes_prevoyance_de_la_fiche(fiche, formule_de_la_categorie=lambda: NC)
    assert [a["code"] for a in alertes] == [CODE_FORMULE_NON_ATTRIBUEE]
    assert "« Prévoyance non-cadre » pour les non-cadres" in alertes[0]["message"]


def test_pas_d_alerte_si_la_fiche_est_couverte_ou_sans_formule():
    couverte = {"statut": "Non-Cadre", "specificites_paie": {"prevoyance": {"adhesion": True}}}
    lue = []
    assert formule_non_attribuee(couverte, lambda: lue.append(1) or NC) is None
    assert lue == []  # les formules ne sont pas lues pour une fiche couverte
    assert formule_non_attribuee({"statut": "Non-Cadre"}, None) is None


def test_l_alerte_du_bulletin_tient_dans_l_ecran():
    alerte = formule_non_attribuee({"statut": "Non-Cadre"}, NC).alerte_du_bulletin()
    assert alerte["code"] == CODE_FORMULE_NON_ATTRIBUEE and alerte["critique"] is False
    assert len(alerte["message"]) <= 220


def test_l_alerte_dit_le_geste_entier_cocher_ne_pose_pas_la_formule():
    """Relecture du 04/12 : cocher la case seule ne pose aucune formule à l'écran."""
    alerte = formule_non_attribuee({"statut": "Non-Cadre"}, NC)
    assert "se pose d'elle-même" not in alerte.fiche
    assert "choisissez « Prévoyance non-cadre » dans « Formule de la société »" in alerte.fiche
    assert "choisissez la formule" in alerte.bulletin


# --- Alerte : adhésion cochée sans ligne ------------------------------------------------------


def test_non_cadre_coche_sans_ligne_le_bulletin_prend_le_taux_national():
    fiche = {"statut": "Non-Cadre", "specificites_paie": {"prevoyance": {"adhesion": True, "lignes_specifiques": []}}}
    alertes = alertes_prevoyance_de_la_fiche(fiche)
    assert [a["code"] for a in alertes] == [CODE_COCHEE_SANS_LIGNE]
    assert alertes[0]["message"].startswith(
        "Adhésion cochée sans lignes de contrat : le bulletin applique le taux national par défaut"
    )
    assert len(cochee_sans_ligne(fiche).alerte_du_bulletin()["message"]) <= 220


def test_cadre_coche_sans_ligne_garde_son_alerte_propre():
    fiche = {"statut": "Cadre", "specificites_paie": {"prevoyance": {"adhesion": True}}}
    assert [a["code"] for a in alertes_prevoyance_de_la_fiche(fiche)] == [CODE_CADRE_SANS_LIGNE]
    assert cochee_sans_ligne(fiche) is None


def test_statut_cadre_classification_non_cadre_coche_sans_ligne():
    """Le moteur lit le statut : branche cadre, aucune ligne ; l'alerte le dit."""
    fiche = {"statut": "Cadre", "classification_conventionnelle": {"statut_categoriel": "Non-Cadre"},
             "specificites_paie": {"prevoyance": {"adhesion": True}}}
    assert "le bulletin n'en porte aucune" in cochee_sans_ligne(fiche).fiche
    assert len(cochee_sans_ligne(fiche).alerte_du_bulletin()["message"]) <= 220


def test_pas_d_alerte_cochee_sans_ligne_avec_lignes_decochee_ou_stagiaire():
    assert cochee_sans_ligne({"statut": "Non-Cadre", "specificites_paie": {"prevoyance": {"adhesion": True, "lignes_specifiques": [TA]}}}) is None
    assert cochee_sans_ligne({"statut": "Non-Cadre", "specificites_paie": {"prevoyance": {"adhesion": False}}}) is None
    assert cochee_sans_ligne({"statut": "Non-Cadre", "contract_type": "Stage",
                              "specificites_paie": {"prevoyance": {"adhesion": True}}}) is None


# --- Catégorie : la même que l'écran (`cadreDeLaPrevoyance`, formulesPrevoyance.test.ts) ------

CAS_DE_CATEGORIE = [
    ({"statut": "Cadre"}, True, False),
    ({"statut": "Non-Cadre"}, False, False),
    ({"statut": "Cadre au forfait jour"}, True, False),
    ({"statut": "Cadre", "classification_conventionnelle": {"statut_categoriel": "Non-Cadre"}}, False, False),
    ({"statut": "Cadre", "classification_conventionnelle": {"statut_categoriel": "Cadre"}}, True, False),
    ({"statut": "Cadre", "specificites_paie": {"is_mandataire_social": True}}, False, True),
    ({"statut": "Cadre", "contract_type": "Mandat social"}, False, True),
    ({"statut": "Non-Cadre", "contract_type": "Stage"}, False, True),
]


@pytest.mark.parametrize(("fiche", "cadre", "hors"), CAS_DE_CATEGORIE)
def test_categorie_comme_l_ecran(fiche, cadre, hors):
    from app.shared.domain.prevoyance_obligatoire import cadre_de_la_prevoyance, hors_de_la_prevoyance

    assert cadre_de_la_prevoyance(fiche) is cadre
    assert hors_de_la_prevoyance(fiche) is hors
