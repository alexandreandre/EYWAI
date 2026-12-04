"""Compteur de modulation reporté (MODUL-CARTOL, 03/12/2026).

Sources : note de Gaëlle du 03/12 (modulation de Cartol) et méthode de la RH de
Cartol, feuille « 3-Heures supplémentaires » de 05/2025, dont les six jeux
d'essai (salariés sous initiales) sont repris ici au centième.
"""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import patch

import pytest

from app.modules.modulation.application.payroll_hook import (
    REGLE_COMPTEUR_REPORTE,
    apply_modulation_hour_account_to_calendar,
    bilan_du_compteur_reporte,
    etat_recuperation_du_bulletin,
)
from app.modules.modulation.domain.compteur_reporte import (
    bilan_des_semaines,
    compteur_du_mois,
    ecarts_des_semaines,
    est_compteur_reporte,
    horaire_contractuel_par_jour,
    repartir_la_semaine,
)
from app.modules.modulation.domain.entities import ModulationSettings
from app.modules.modulation.domain.hour_account_rules import (
    mouvements_hors_paie_du_mois,
)
from app.modules.payroll.documents.bulletin_view import construire_compteurs

pytestmark = pytest.mark.unit

HOOK = "app.modules.modulation.application.payroll_hook"

#: Le réglage de Cartol, sans migration (valeurs déjà permises en base).
CARTOL = ModulationSettings(
    hour_account_enabled=True,
    hs_routing_policy="account_all",
    account_credit_source="surplus_over_modulated",
    max_account_balance_hours=14.0,
    hs_franchise_hours_per_period=14.0,
)


# --- Les six jeux d'essai de la RH de Cartol (semaines S17 à S20 de 05/2025) ---

JEUX_D_ESSAI = [
    # initiales, semaines, solde d'avant, payé 25 %, payé 50 %, solde après
    ("S.SE", (7.28, 8.31, 2.92, 7.18), 14.0, 25.38, 0.31, 14.0),
    ("F.KO", (6.75, 9.19, 1.78, 5.40), 14.0, 21.93, 1.19, 14.0),
    ("A.KU", (4.08, 4.16, 8.16, 9.16), 14.0, 24.24, 1.32, 14.0),
    ("M.GU", (4.08, 8.16, -4.50, 0.08), 14.0, 7.66, 0.16, 14.0),
    ("M.SE", (0.25, 8.16, -1.67, -3.67), 0.16, 0.0, 0.0, 3.23),
    ("E.BR", (8.16, 3.00, -19.33, -1.17), 14.0, 0.0, 0.0, 4.66),
]


@pytest.mark.parametrize(
    "initiales,semaines,avant,p25,p50,apres", JEUX_D_ESSAI, ids=[j[0] for j in JEUX_D_ESSAI]
)
def test_les_jeux_d_essai_de_la_rh_au_centieme(initiales, semaines, avant, p25, p50, apres):
    lundis = [date(2025, 4, 21) + timedelta(weeks=k) for k in range(len(semaines))]
    bilan = bilan_des_semaines(dict(zip(lundis, semaines)), 35.0)
    compteur = compteur_du_mois(avant, bilan.heures_25, bilan.heures_50, 14.0)
    assert (compteur.paye_25, compteur.paye_50, compteur.solde_apres) == (p25, p50, apres)


def test_une_semaine_negative_compte_en_negatif_a_25_pour_cent():
    assert repartir_la_semaine(8.31, 35.0) == (8.0, 0.31)
    assert repartir_la_semaine(-19.33, 35.0) == (-19.33, 0.0)
    # Contrat de 39 h : 25 % jusqu'à 43 h, soit 4 h.
    assert repartir_la_semaine(5.0, 39.0) == (4.0, 1.0)


def test_le_50_pour_cent_du_mois_est_paye_d_abord_plafonne_au_paye():
    # Solde sous le plafond, plus d'heures à 50 % que d'heures payées.
    compteur = compteur_du_mois(10.0, 2.0, 3.0, 14.0)
    assert (compteur.paye_25, compteur.paye_50, compteur.solde_apres) == (0.0, 1.0, 14.0)


def test_des_heures_saisies_a_la_main_sont_payees_et_le_reste_reporte():
    compteur = compteur_du_mois(14.0, 18.40, 0.0, 14.0, paye_impose=(10.0, 0.0))
    assert (compteur.paye_25, compteur.paye_50, compteur.solde_apres) == (10.0, 0.0, 22.4)
    assert compteur.mouvement == 8.4


# --- L'horaire contractuel et les écarts des semaines ---

def _jour(d: date, type_: str, heures: float, **extra) -> dict:
    return {"annee": d.year, "mois": d.month, "jour": d.day, "type": type_, "heures_prevues": heures, **extra}


def _reel(d: date, heures: float) -> dict:
    return {"annee": d.year, "mois": d.month, "jour": d.day, "type": "travail", "heures_faites": heures}


def _semaine_type(lundi: date) -> list[dict]:
    """Le planning de Cartol : 7 h 50 du lundi au jeudi, 3 h 45 le vendredi."""
    jours = [_jour(lundi + timedelta(days=k), "travail", 7.8333) for k in range(4)]
    jours.append(_jour(lundi + timedelta(days=4), "travail", 3.75))
    jours += [_jour(lundi + timedelta(days=k), "repos", 0.0) for k in (5, 6)]
    return jours


LUNDI = date(2026, 9, 21)


def test_l_horaire_contractuel_ne_depasse_pas_le_contrat():
    horaire = horaire_contractuel_par_jour(_semaine_type(LUNDI), 35.0)
    assert [horaire[LUNDI + timedelta(days=k)] for k in range(5)] == [7.83, 7.83, 7.83, 7.83, 3.67]


def test_les_ecarts_d_une_semaine_comme_la_rh():
    """S.BE, semaine du 21/09/2026 : 8,83 h du lundi au jeudi, 4,75 h le vendredi."""
    reel = [_reel(LUNDI + timedelta(days=k), 8.83) for k in range(4)] + [
        _reel(LUNDI + timedelta(days=4), 4.75)
    ]
    ecarts = ecarts_des_semaines(_semaine_type(LUNDI), reel, (LUNDI, LUNDI + timedelta(days=6)), 35.0)
    assert ecarts == {LUNDI: 5.08}


def test_repos_de_modulation_conge_arret_et_samedi_travaille():
    planning = _semaine_type(LUNDI)
    # Lundi : repos de modulation (demande de récupération) ; mardi : congé payé ;
    # mercredi : arrêt ; jeudi et vendredi travaillés à l'horaire ; samedi : 2 h.
    planning[0] = _jour(LUNDI, "conges_payes", 0, source_absence="recuperation_modulation",
                        entree_avant_absence={"type": "travail", "heures_prevues": 7.8333})
    planning[1] = _jour(LUNDI + timedelta(days=1), "conges_payes", 0, source_absence="conge_paye",
                        entree_avant_absence={"type": "travail", "heures_prevues": 7.8333})
    planning[2] = _jour(LUNDI + timedelta(days=2), "arret_maladie", 0,
                        entree_avant_absence={"type": "travail", "heures_prevues": 7.8333})
    reel = [_reel(LUNDI + timedelta(days=3), 7.83), _reel(LUNDI + timedelta(days=4), 3.67),
            _reel(LUNDI + timedelta(days=5), 2.0)]
    ecarts = ecarts_des_semaines(planning, reel, (LUNDI, LUNDI + timedelta(days=6)), 35.0)
    # Repos pris : −7,83 ; congé et arrêt : neutres ; samedi : + 2.
    assert ecarts == {LUNDI: round(-7.83 + 2.0, 2)}


def test_un_jour_prevu_sans_pointage_ou_un_repli_reste_neutre():
    reel = [{**_reel(LUNDI, 7.8333), "source_repli_planning": True}]
    assert ecarts_des_semaines(_semaine_type(LUNDI), reel, (LUNDI, LUNDI + timedelta(days=6)), 35.0) == {}


def test_seules_les_semaines_dont_le_lundi_est_dans_la_fenetre():
    reel = [_reel(LUNDI + timedelta(days=4), 4.75), _reel(LUNDI + timedelta(days=11), 4.75)]
    planning = _semaine_type(LUNDI) + _semaine_type(LUNDI + timedelta(days=7))
    ecarts = ecarts_des_semaines(planning, reel, (LUNDI, LUNDI + timedelta(days=6)), 35.0)
    assert list(ecarts) == [LUNDI]


# --- Le réglage : seul le triple réglé ouvre le mode ---

@pytest.mark.parametrize(
    "reglages,attendu",
    [
        (CARTOL, True),
        # LEWIS : tout au compteur, crédit des heures sup seules.
        (ModulationSettings(hour_account_enabled=True, hs_routing_policy="account_all"), False),
        # Cartol avant le réglage : franchise de 14 h.
        (ModulationSettings(hour_account_enabled=True, hs_franchise_hours_per_period=14.0), False),
        (ModulationSettings(hour_account_enabled=True, hs_routing_policy="pay_all"), False),
        (ModulationSettings(hour_account_enabled=True, hs_routing_policy="account_all",
                            account_credit_source="surplus_over_modulated"), False),
        (ModulationSettings(hour_account_enabled=False, hs_routing_policy="account_all",
                            account_credit_source="surplus_over_modulated",
                            max_account_balance_hours=14.0), False),
    ],
)
def test_le_mode_ne_s_ouvre_que_sur_son_reglage(reglages, attendu):
    assert est_compteur_reporte(reglages) is attendu


# --- Le crochet de paie ---

def _calendrier_d_octobre() -> list[dict]:
    return [
        {"type": "travail_hs25", "heures": 5.07, "date_complete": "2026-09-25"},
        {"type": "travail_hs25", "heures": 4.07, "date_complete": "2026-10-02"},
        {"type": "absence_injustifiee_base", "heures": 1.0, "date_complete": "2026-10-14"},
        {"type": "conges_payes", "heures": 7.0, "date_complete": "2026-10-15"},
        # Hors fenêtre : ni du compteur ni de ce bulletin.
        {"type": "travail_hs25", "heures": 2.0, "date_complete": "2026-10-28"},
    ]


BILAN = {
    "semaines": [{"lundi": "2026-09-21", "ecart": 5.08, "h25": 5.08, "h50": 0.0}],
    "heures_25": 18.40,
    "heures_50": 0.0,
}
FENETRE = (date(2026, 9, 21), date(2026, 10, 25))
#: Reprise au 30/09 (ajustement de septembre) et deux repos pris en octobre.
MOUVEMENTS = [
    {"movement_type": "opening_balance", "hours": 3.0, "year": 2026, "month": 9,
     "status": "validated", "source": "manual_rh"},
    {"movement_type": "adjustment", "hours": 11.0, "year": 2026, "month": 9,
     "status": "validated", "source": "manual_rh", "note": "Reprise Quadra"},
    {"movement_type": "debit_recovery", "hours": 7.0, "year": 2026, "month": 10,
     "status": "validated", "source": "absence"},
    # Crédit d'une génération précédente du mois : refait, jamais compté deux fois.
    {"movement_type": "credit_hs", "hours": 17.51, "year": 2026, "month": 10,
     "status": "applied_payroll", "source": "payroll_auto"},
]


@pytest.fixture
def cartol():
    with (
        patch(f"{HOOK}.repo.get_modulation_settings", return_value=CARTOL),
        patch(f"{HOOK}.repo.get_hs_routing_override", return_value=None),
        patch(f"{HOOK}.repo.list_movements_for_employee", return_value=list(MOUVEMENTS)),
        patch(f"{HOOK}.repo.insert_movement", return_value={"id": "mvt-1"}) as insertion,
        patch(f"{HOOK}.sync_account_balance_cache"),
        patch(f"{HOOK}.sync_employee_modulation_counter"),
    ):
        yield insertion


def test_le_crochet_paie_l_excedent_et_garde_14_h(cartol):
    calendrier, ids, resultat = apply_modulation_hour_account_to_calendar(
        "cartol", "s-be", 2026, 10, _calendrier_d_octobre(),
        bornes_variables=FENETRE, bilan_des_semaines=BILAN,
    )
    # Solde d'avant 14 h (le repos pris n'est pas débité), + 18,40 h : 18,40 h payées.
    assert resultat.declaration_restante == (18.4, 0.0)
    assert resultat.compteur_reporte["solde_avant"] == 14.0
    assert resultat.compteur_reporte["solde_apres"] == 14.0
    assert resultat.regle == REGLE_COMPTEUR_REPORTE
    assert resultat.hs_credited == 0.0
    # Les heures sup et le manque de la fenêtre sortent ; le reste ne bouge pas.
    assert [e["date_complete"] for e in calendrier] == ["2026-10-15", "2026-10-28"]
    # Variation nulle : aucun mouvement.
    assert ids == [] and not cartol.called


def test_le_crochet_pose_la_variation_du_mois(cartol):
    bilan = {**BILAN, "heures_25": -9.5, "heures_50": 0.16}
    _, ids, resultat = apply_modulation_hour_account_to_calendar(
        "cartol", "e-br", 2026, 10, [], bornes_variables=FENETRE, bilan_des_semaines=bilan,
    )
    assert resultat.declaration_restante == (0.0, 0.0)
    assert resultat.compteur_reporte["solde_apres"] == 4.66
    assert ids == ["mvt-1"]
    ligne = cartol.call_args.args[0]
    assert (ligne["movement_type"], ligne["hours"], ligne["source"]) == ("adjustment", -9.34, "payroll_auto")


def test_le_crochet_au_bac_a_sable_n_ecrit_rien(cartol):
    bilan = {**BILAN, "heures_25": -2.0}
    _, ids, resultat = apply_modulation_hour_account_to_calendar(
        "cartol", "x", 2026, 10, [], persister=False, bornes_variables=FENETRE,
        bilan_des_semaines=bilan,
    )
    assert resultat.compteur_reporte["solde_apres"] == 12.0
    assert resultat.repos_credite == -2.0 and ids == [] and not cartol.called


def test_au_depart_tout_le_solde_positif_est_paye(cartol):
    bilan = {**BILAN, "heures_25": 6.72, "sortie": "2026-10-30"}
    _, _, resultat = apply_modulation_hour_account_to_calendar(
        "cartol", "s-pe", 2026, 10, [], persister=False, bornes_variables=FENETRE,
        bilan_des_semaines=bilan,
    )
    # 14 h d'avant + 6,72 h du mois : tout est payé, le compteur revient à 0.
    assert resultat.declaration_restante == (20.72, 0.0)
    assert resultat.compteur_reporte["solde_apres"] == 0.0


def test_un_salarie_toujours_au_compteur_garde_tout_sans_plafond(cartol):
    bilan = {**BILAN, "heures_25": 20.43, "heures_50": 0.5}
    with patch(f"{HOOK}.repo.get_hs_routing_override", return_value="account_all"):
        _, _, resultat = apply_modulation_hour_account_to_calendar(
            "cartol", "l-ha", 2026, 10, [], persister=False, bornes_variables=FENETRE,
            bilan_des_semaines=bilan,
        )
    # 14 h d'avant + 20,93 h : rien de payé, tout au compteur.
    assert resultat.declaration_restante == (0.0, 0.0)
    assert resultat.compteur_reporte["solde_apres"] == 34.93
    assert resultat.compteur_reporte["plafond"] is None


def test_le_bilan_marque_le_dernier_bulletin_du_contrat():
    from app.modules.modulation.application import payroll_hook

    with (
        patch(f"{HOOK}.reglages_du_salarie", return_value=CARTOL),
        patch(
            "app.modules.payroll.application.compensation_semaines.s_applique_au_contrat",
            return_value=True,
        ),
    ):
        dans_le_mois = payroll_hook.bilan_du_compteur_reporte(
            "cartol", "s-pe", [], [], FENETRE, 35.0, contrat=(None, date(2026, 10, 30))
        )
        plus_tard = payroll_hook.bilan_du_compteur_reporte(
            "cartol", "s-pe", [], [], FENETRE, 35.0, contrat=(None, date(2026, 11, 30))
        )
    assert dans_le_mois["sortie"] == "2026-10-30"
    assert "sortie" not in plus_tard


def test_un_temps_partiel_n_a_pas_de_compteur(cartol):
    calendrier = _calendrier_d_octobre()
    sortie, ids, resultat = apply_modulation_hour_account_to_calendar(
        "cartol", "x", 2026, 10, calendrier, bornes_variables=FENETRE, bilan_des_semaines=None,
    )
    assert sortie == calendrier and ids == [] and resultat.declaration_restante is None
    with patch(f"{HOOK}.reglages_du_salarie", return_value=CARTOL):
        assert bilan_du_compteur_reporte("cartol", "x", [], [], FENETRE, 24.0) is None
        assert bilan_du_compteur_reporte("cartol", "x", [], [], FENETRE, 35.0) is not None


def test_les_autres_societes_ne_bougent_pas():
    """Franchise (Cartol avant le réglage) : un bilan passé par erreur est ignoré."""
    franchise = ModulationSettings(hour_account_enabled=True, hs_franchise_hours_per_period=14.0)
    with (
        patch(f"{HOOK}.repo.get_modulation_settings", return_value=franchise),
        patch(f"{HOOK}.repo.get_hs_routing_override", return_value=None),
        patch(f"{HOOK}.repo.list_movements_for_employee", return_value=[]),
        patch(f"{HOOK}._decision_du_mois", return_value=None),
        patch(f"{HOOK}.repo.insert_movement", return_value={"id": "m"}),
        patch(f"{HOOK}.sync_account_balance_cache"),
        patch(f"{HOOK}.sync_employee_modulation_counter"),
    ):
        avec = apply_modulation_hour_account_to_calendar(
            "lewis", "x", 2026, 10, _calendrier_d_octobre(), bornes_variables=FENETRE,
            bilan_des_semaines=BILAN,
        )
        sans = apply_modulation_hour_account_to_calendar(
            "lewis", "x", 2026, 10, _calendrier_d_octobre(), bornes_variables=FENETRE,
        )
        assert avec == sans
        assert avec[2].compteur_reporte is None
        assert bilan_du_compteur_reporte("lewis", "x", [], [], FENETRE, 35.0) is None


def test_un_recalcul_refait_la_variation_du_mois():
    poses = [
        {"movement_type": "adjustment", "hours": -9.34, "year": 2026, "month": 10,
         "status": "validated", "source": "payroll_auto"},
        {"movement_type": "adjustment", "hours": 11.0, "year": 2026, "month": 10,
         "status": "validated", "source": "manual_rh"},
    ]
    assert mouvements_hors_paie_du_mois(poses, 2026, 10) == [poses[1]]


# --- Le pied du bulletin ---

def test_le_pied_dit_modulation_sans_delai_de_deux_mois(cartol):
    etat = etat_recuperation_du_bulletin("cartol", "s-be", 2026, 10, credit_du_calcul=2.0)
    assert etat["modulation"] is True
    # 3 + 11 (reprise) + 2 (le mois) ; le repos pris n'est pas débité une seconde fois.
    assert etat["solde"] == 16.0
    bulletin = {"pied_de_page": {"solde_conges": {"conges_payes": {"acquis": 2.08, "pris": 0, "solde": 2.08},
                                                   "recuperation": etat}}}
    compteurs = construire_compteurs(bulletin)
    assert [c["titre"] for c in compteurs["colonnes"]][-1] == "Modul. (h)"
    assert not any("deux mois" in n for n in compteurs.get("notes") or [])


def test_hors_mode_la_mention_des_deux_mois_reste():
    recup = {"acquis": 8.0, "pris": 0.0, "paye": 0.0, "solde": 8.0, "prises": []}
    bulletin = {"pied_de_page": {"solde_conges": {"conges_payes": {"acquis": 2.08, "pris": 0, "solde": 2.08},
                                                   "recuperation": recup}}}
    compteurs = construire_compteurs(bulletin)
    assert [c["titre"] for c in compteurs["colonnes"]][-1] == "Récup. (h)"
    assert any("deux mois" in n for n in compteurs.get("notes") or [])


# --- Le repos de modulation validé ne se débite plus à part ---

def test_un_repos_valide_ne_cree_aucun_debit_au_compteur_reporte():
    from dataclasses import replace

    from app.modules.absences.application import commands

    data = {"company_id": "cartol", "employee_id": "x", "selected_days": ["2026-10-01"]}
    cible = "app.modules.modulation.application.hour_account_commands.create_debit_recovery_movements"
    with patch(cible) as debit:
        commands._apply_modulation_recovery_on_validation(
            data, "r", precheck=(7.83, CARTOL, {"2026-10-01": 7.83})
        )
        assert not debit.called
        # Hors de ce mode (Cartol avant le réglage), le débit est posé comme avant.
        franchise = replace(CARTOL, hs_routing_policy="franchise")
        commands._apply_modulation_recovery_on_validation(
            data, "r", precheck=(7.83, franchise, {"2026-10-01": 7.83})
        )
        debit.assert_called_once()


def test_un_bilan_non_lu_ne_calcule_pas_un_bulletin_faux(cartol):
    from app.modules.payroll.engine.lectures import LectureIndispensable

    with pytest.raises(LectureIndispensable):
        apply_modulation_hour_account_to_calendar(
            "cartol", "x", 2026, 10, [], bornes_variables=FENETRE, bilan_des_semaines={"non_lu": True},
        )


def test_un_jour_de_travail_passe_en_repos_est_un_repos_de_modulation():
    """Cartol : le vendredi du modèle passé en « repos », son horaire de 3,75 h gardé."""
    planning = _semaine_type(LUNDI)
    planning[4] = _jour(LUNDI + timedelta(days=4), "repos", 3.75)
    reel = [_reel(LUNDI + timedelta(days=k), 8.83) for k in range(4)] + [
        {**_reel(LUNDI + timedelta(days=4), 0.0), "type": "repos"}
    ]
    ecarts = ecarts_des_semaines(planning, reel, (LUNDI, LUNDI + timedelta(days=6)), 35.0)
    # + 1 h du lundi au jeudi, − 3,67 h le vendredi (horaire contractuel).
    assert ecarts == {LUNDI: 0.33}
