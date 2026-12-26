"""Horaire daté (lot H1, 26/12/2026) : une durée hebdomadaire qui change en cours de période.

Cas d'origine : 35 h jusqu'au 30/09/2026, 28 h dès le 01/10, période de paie d'octobre
du 21/09 au 20/10 (Cartol). Les semaines de septembre se comparent à 35 h, celle du
28/09 (coupée un jeudi) à 32,2 h, celles d'octobre à 28 h.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from unittest.mock import patch

import pytest

from app.modules.dsn_export.domain.changement_temps_travail import (
    CLE,
    appliquer_changement_temps_travail,
    blocs_changement_temps_travail,
)
from app.modules.dsn_export.domain.settings import DsnSettings
from app.modules.employees.application import commands
from app.modules.employees.domain.duree_datee import (
    CLE_DUREES,
    duree_au,
    fiche_du_mois,
    noter_changement_de_duree,
    seuil_de_la_semaine,
    seuils_du_bulletin,
    temps_au,
)
from app.modules.modulation.domain.compteur_reporte import (
    bilan_des_semaines,
    horaire_contractuel_par_jour,
)


def _fiche(**champs):
    return {
        "id": "emp-1",
        "company_id": "soc-1",
        "hire_date": "2020-01-01",
        "duree_hebdomadaire": 28.0,
        "is_temps_partiel": True,
        "classification_conventionnelle": {
            "pcs": "673c",
            CLE_DUREES: [
                {"a_partir_du": "2026-10-01", "duree_avant": 35.0, "temps_partiel_avant": False}
            ],
        },
        **champs,
    }


# --- Lecture -----------------------------------------------------------------


def test_la_duree_d_avant_vaut_jusqu_a_la_veille():
    fiche = _fiche()
    assert temps_au(fiche, date(2026, 9, 30)) == (35.0, False)
    assert temps_au(fiche, date(2026, 10, 1)) == (28.0, True)


def test_plusieurs_changements_se_lisent_dans_l_ordre():
    fiche = _fiche(duree_hebdomadaire=30.0)
    fiche["classification_conventionnelle"][CLE_DUREES].append(
        {"a_partir_du": "2027-02-01", "duree_avant": 28.0, "temps_partiel_avant": True}
    )
    assert duree_au(fiche, date(2026, 9, 1)) == 35.0
    assert duree_au(fiche, date(2026, 12, 1)) == 28.0
    assert duree_au(fiche, date(2027, 2, 1)) == 30.0


def test_le_bulletin_du_mois_lit_la_duree_du_dernier_jour():
    fiche = _fiche()
    septembre = fiche_du_mois(fiche, 2026, 9)
    assert (septembre["duree_hebdomadaire"], septembre["is_temps_partiel"]) == (35.0, False)
    assert fiche_du_mois(fiche, 2026, 10) is fiche  # déjà la durée de la fiche


def test_une_fiche_sans_changement_date_ne_change_pas():
    fiche = {"duree_hebdomadaire": 35.0, "classification_conventionnelle": {"pcs": "673c"}}
    assert fiche_du_mois(fiche, 2026, 10) is fiche
    assert seuils_du_bulletin(fiche, 2026, 10) == {}


def test_la_semaine_coupee_un_jeudi_a_un_seuil_entre_les_deux():
    # 28/09 (lundi) : lun-mer à 35 h (3 × 7), jeu-ven à 28 h (2 × 5,6).
    assert seuil_de_la_semaine(_fiche(), date(2026, 9, 28)) == pytest.approx(32.2)


def test_les_seuils_du_bulletin_d_octobre():
    seuils = seuils_du_bulletin(_fiche(), 2026, 10)
    assert seuils[date(2026, 9, 21)] == 35.0
    assert seuils[date(2026, 9, 28)] == pytest.approx(32.2)
    # Les semaines d'octobre ont la durée du mois : rien de particulier.
    assert date(2026, 10, 5) not in seuils
    # Novembre lit encore octobre (mois d'avant) : la semaine coupée y reste.
    assert seuils_du_bulletin(_fiche(), 2026, 11) == {date(2026, 9, 28): pytest.approx(32.2)}
    assert seuils_du_bulletin(_fiche(), 2026, 12) == {}


# --- Compteur de modulation reporté (Cartol) ---------------------------------


def _jour(d: date, heures: float) -> dict:
    return {"annee": d.year, "mois": d.month, "jour": d.day, "type": "travail", "heures_prevues": heures}


def test_le_compteur_plafonne_chaque_semaine_a_son_seuil():
    # Planning de 35 h (7 h par jour) la semaine du 21/09, contrat à 28 h au mois.
    semaine = [_jour(date(2026, 9, 21 + i), 7.0) for i in range(5)]
    sans = horaire_contractuel_par_jour(semaine, 28.0)
    avec = horaire_contractuel_par_jour(semaine, 28.0, {date(2026, 9, 21): 35.0})
    assert sum(sans.values()) == pytest.approx(28.0)
    assert sum(avec.values()) == pytest.approx(35.0)


def test_le_bilan_repartit_chaque_semaine_avec_son_seuil():
    # 43 − 35 = 8 h à 25 % la semaine à 35 h ; 43 − 28 = 15 h la semaine à 28 h.
    ecarts = {date(2026, 9, 21): 10.0, date(2026, 10, 5): 10.0}
    bilan = bilan_des_semaines(ecarts, 28.0, {date(2026, 9, 21): 35.0})
    assert bilan.semaines[0][2:] == (8.0, 2.0)
    assert bilan.semaines[1][2:] == (10.0, 0.0)


# --- Écriture de la liste ----------------------------------------------------


def _avant():
    return {
        "hire_date": "2020-01-01",
        "duree_hebdomadaire": 35.0,
        "is_temps_partiel": False,
        "classification_conventionnelle": {"pcs": "673c"},
    }


def test_un_changement_date_note_la_duree_d_avant():
    ecrite = noter_changement_de_duree(
        _avant(), {"pcs": "673c"}, duree_apres=28.0, temps_partiel_apres=True,
        a_partir_du=date(2026, 10, 1),
    )
    assert ecrite[CLE_DUREES] == [
        {"a_partir_du": "2026-10-01", "duree_avant": 35.0, "temps_partiel_avant": False}
    ]


def test_une_correction_a_la_meme_date_garde_la_duree_d_origine():
    fiche = _fiche()
    ecrite = noter_changement_de_duree(
        fiche, fiche["classification_conventionnelle"], duree_apres=30.0,
        temps_partiel_apres=True, a_partir_du=date(2026, 10, 1),
    )
    assert ecrite[CLE_DUREES] == [
        {"a_partir_du": "2026-10-01", "duree_avant": 35.0, "temps_partiel_avant": False}
    ]


def test_sans_changement_de_duree_la_liste_reste_telle_quelle():
    fiche = _fiche()
    # Le client renvoie une liste vieillie : ignorée.
    envoyee = {"pcs": "673c", CLE_DUREES: [{"a_partir_du": "2025-01-01", "duree_avant": 10}]}
    ecrite = noter_changement_de_duree(
        fiche, envoyee, duree_apres=28.0, temps_partiel_apres=True, a_partir_du=date(2026, 12, 1)
    )
    assert ecrite[CLE_DUREES] == fiche["classification_conventionnelle"][CLE_DUREES]


def test_une_date_au_debut_du_contrat_corrige_depuis_l_origine():
    ecrite = noter_changement_de_duree(
        _fiche(), {"pcs": "673c"}, duree_apres=24.0, temps_partiel_apres=True,
        a_partir_du=date(2020, 1, 1), debut_contrat=date(2020, 1, 1),
    )
    assert CLE_DUREES not in ecrite


# --- Fiche enregistrée (commande) --------------------------------------------


@contextmanager
def _enregistrement(**champs):
    with (
        patch.object(commands, "_employee_repository") as repo,
        patch.object(commands, "sync_auth_email_for_employee"),
        patch.object(commands, "_maybe_activate_after_onboarding"),
        patch.object(commands, "enrich_employee_profile_completeness", side_effect=lambda x: x),
        patch.object(commands, "periodes_deposees", return_value=frozenset({"2026-10"})),
        patch.object(commands, "_aujourd_hui", return_value=date(2026, 12, 26)),
        patch.object(commands.settings_repository, "charger", return_value=DsnSettings()),
    ):
        repo.get_by_id_only.return_value = {"id": "emp-1", "company_id": "soc-1", **_avant(), **champs}
        repo.update.return_value = {"id": "emp-1"}
        yield repo


def test_la_fiche_enregistree_avec_une_date_d_effet():
    with _enregistrement() as repo:
        commands.update_employee(
            "emp-1",
            {"duree_hebdomadaire": 28.0, "is_temps_partiel": True, "temps_travail_a_partir_du": "2026-10-01"},
        )
    ecrit = repo.update.call_args[0][1]
    assert "temps_travail_a_partir_du" not in ecrit
    classification = ecrit["classification_conventionnelle"]
    assert classification[CLE_DUREES][0]["a_partir_du"] == "2026-10-01"
    assert classification[CLE]["date"] == "2026-10-01"
    assert classification[CLE]["enregistre_le"] == "2026-12-01"


def test_sans_date_le_premier_du_mois_comme_avant():
    with _enregistrement() as repo:
        commands.update_employee("emp-1", {"duree_hebdomadaire": 28.0, "is_temps_partiel": True})
    classification = repo.update.call_args[0][1]["classification_conventionnelle"]
    assert classification[CLE_DUREES][0]["a_partir_du"] == "2026-12-01"
    assert classification[CLE]["date"] == "2026-12-01"
    assert "enregistre_le" not in classification[CLE]


def test_un_autre_enregistrement_garde_la_liste():
    stockee = _fiche()["classification_conventionnelle"]
    with _enregistrement(duree_hebdomadaire=28.0, is_temps_partiel=True, classification_conventionnelle=stockee) as repo:
        commands.update_employee("emp-1", {"classification_conventionnelle": {"pcs": "673c"}})
    assert repo.update.call_args[0][1]["classification_conventionnelle"][CLE_DUREES] == stockee[CLE_DUREES]


# --- DSN ---------------------------------------------------------------------


def test_la_dsn_du_mois_d_enregistrement_declare_la_vraie_date():
    avant = {**_avant(), "classification_conventionnelle": {}}
    apres = {**avant, "duree_hebdomadaire": 28.0, "is_temps_partiel": True}
    classification = appliquer_changement_temps_travail(
        avant, apres, aujourd_hui=date(2026, 12, 26), depuis_import=False,
        periodes_declarees=frozenset({"2026-10", "2026-11"}), debut_contrat="2020-01-01",
        date_effet=date(2026, 10, 1),
    )
    note = classification[CLE]
    assert (note["date"], note["enregistre_le"]) == ("2026-10-01", "2026-12-01")
    deposees = frozenset({"2026-10", "2026-11"})
    # Octobre et novembre sont partis sans le bloc : décembre le porte, daté du 01/10.
    assert blocs_changement_temps_travail(classification, "2026-11", deposees, "2020-01-01") == []
    blocs = blocs_changement_temps_travail(classification, "2026-12", deposees, "2020-01-01")
    assert blocs and blocs[0].date_modification == "01102026"
    # Une fois décembre parti, janvier ne le redéclare pas.
    assert blocs_changement_temps_travail(classification, "2027-01", deposees | {"2026-12"}, "2020-01-01") == []


# --- Relecture du 26/12 ------------------------------------------------------


def test_la_requete_de_l_ecran_garde_la_date_d_effet():
    from app.modules.employees.schemas.requests import UpdateEmployee

    lue = UpdateEmployee.model_validate(
        {"duree_hebdomadaire": 28, "temps_travail_a_partir_du": "2026-10-01"}
    ).model_dump(exclude_unset=True)
    assert lue["temps_travail_a_partir_du"] == date(2026, 10, 1)


def test_un_import_dsn_garde_la_liste_meme_sans_changement_de_duree():
    stockee = _fiche()["classification_conventionnelle"]
    with _enregistrement(duree_hebdomadaire=28.0, is_temps_partiel=True, classification_conventionnelle=stockee) as repo:
        commands.update_employee(
            "emp-1",
            {"classification_conventionnelle": {"pcs": "673c", "idcc": "3248"}, "duree_hebdomadaire": 28.0,
             "is_temps_partiel": True},
            depuis_import=True,
        )
    ecrite = repo.update.call_args[0][1]["classification_conventionnelle"]
    assert ecrite["idcc"] == "3248" and ecrite[CLE_DUREES] == stockee[CLE_DUREES]


def test_une_classification_vide_n_est_pas_reecrite_sans_changement():
    with _enregistrement(classification_conventionnelle=None) as repo:
        commands.update_employee("emp-1", {"duree_hebdomadaire": 35.0, "job_title": "Régleur"})
    assert "classification_conventionnelle" not in repo.update.call_args[0][1]


def test_une_classification_en_texte_se_lit():
    avant = {**_avant(), "classification_conventionnelle": '{"pcs": "673c", "idcc": "3248"}'}
    ecrite = noter_changement_de_duree(
        avant, avant["classification_conventionnelle"], duree_apres=28.0, temps_partiel_apres=True,
        a_partir_du=date(2026, 10, 1),
    )
    assert ecrite["idcc"] == "3248" and ecrite[CLE_DUREES][0]["duree_avant"] == 35.0


def test_corriger_un_avenant_antidate_avant_sa_dsn_garde_les_valeurs_d_origine():
    avant = {**_avant(), "classification_conventionnelle": {}}
    deposees = frozenset({"2026-10", "2026-11"})
    une = appliquer_changement_temps_travail(
        avant, {**avant, "duree_hebdomadaire": 28.0, "is_temps_partiel": True}, aujourd_hui=date(2026, 12, 26),
        depuis_import=False, periodes_declarees=deposees, debut_contrat="2020-01-01", date_effet=date(2026, 10, 1),
    )
    fiche_28 = {**avant, "duree_hebdomadaire": 28.0, "is_temps_partiel": True, "classification_conventionnelle": une}
    deux = appliquer_changement_temps_travail(
        fiche_28, {**fiche_28, "duree_hebdomadaire": 30.0}, aujourd_hui=date(2026, 12, 27),
        depuis_import=False, periodes_declarees=deposees, debut_contrat="2020-01-01", date_effet=date(2026, 10, 1),
    )
    assert deux[CLE]["anciens"] == une[CLE]["anciens"]


def test_la_note_jaune_ne_change_pas_l_empreinte():
    from app.modules.payroll.application.empreinte_entrees_service import _fiche as empreinte

    fiche = {"duree_hebdomadaire": 35.0, "specificites_paie": {"mutuelle": {"adhesion": True}}}
    avec = {**fiche, "specificites_paie": {**fiche["specificites_paie"], "choix_societe": [{"texte": "x"}]}}
    assert empreinte(fiche, 2026, 10) == empreinte(avec, 2026, 10)
