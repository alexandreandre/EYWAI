"""Prévoyance attribuée d'office selon le statut (retour du 04/12/2026).

« Quand je crée un salarié qui est non cadre, ça applique automatiquement la prévoyance
non-cadre » : la formule de la catégorie est posée à la création, à l'import DSN et au
changement de statut ; une prévoyance décochée par la RH le reste.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.prevoyance_formules.application import d_office
from app.modules.prevoyance_formules.domain import rules
from app.shared.domain.prevoyance_obligatoire import (
    CODE_FORMULE_NON_ATTRIBUEE,
    alertes_prevoyance_de_la_fiche,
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


def test_une_formule_de_l_autre_categorie_est_remplacee():
    prevoyance = rules.attribuer_d_office(None, NC)
    nouvelle = rules.prevoyance_d_office(prevoyance, [NC, CA], cadre=True)
    assert nouvelle["formule_id"] == "ca"
    assert len(nouvelle["lignes_specifiques"]) == 1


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


def test_passage_cadre_la_formule_cadre_remplace_la_non_cadre():
    maj = d_office.prevoyance_au_changement_de_statut(_fiche_non_cadre_d_office(), {"statut": "Cadre"},
                                                      lire_formules=_lire(NC, CA))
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


def test_import_nouvelle_fiche_sans_prevoyance_dans_la_dsn():
    payload = d_office.prevoyance_de_l_import("c1", _import({"adhesion": False}), None, lire_formules=_lire(NC, CA))
    assert payload["specificites_paie"]["prevoyance"]["formule_id"] == "nc"
    assert payload["specificites_paie"]["mutuelle"] == {"adhesion": True}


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
    entree = _import({"adhesion": False}, contract_end_date="2026-06-30")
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
