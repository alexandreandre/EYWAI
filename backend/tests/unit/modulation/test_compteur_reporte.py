"""Compteur de modulation reporté (MODUL-CARTOL, 03/12/2026).

Sources : note de Gaëlle du 03/12 (modulation de Cartol) et méthode de la RH de
Cartol, feuille « 3-Heures supplémentaires » de 05/2025, dont les six jeux
d'essai (salariés sous initiales) sont repris ici au centième.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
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


def _semaine_sans_solde_le_lundi():
    """Lundi en sans solde (7,83 h), 10 h faites du mardi au vendredi."""
    planning = _semaine_type(LUNDI)
    planning[0] = _jour(LUNDI, "absence_non_remuneree", 7.83)
    reel = [_reel(LUNDI + timedelta(days=k), 10.0) for k in range(1, 5)]
    return planning, reel


def _heures_par_type(evenements: list[dict]) -> dict[str, float]:
    totaux: dict[str, float] = {}
    for ev in evenements:
        totaux[ev["type"]] = round(totaux.get(ev["type"], 0.0) + float(ev.get("heures") or 0.0), 2)
    return totaux


def test_un_sans_solde_n_est_pas_paye_deux_fois():
    """Relecture du 04/12 : l'analyse réduisait la retenue du sans solde des
    heures faites en plus (0,08 h retenue) et le compteur les créditait aussi
    (+12,76 h) : 7,75 h payées deux fois. Au compteur reporté, la retenue est
    entière et les heures en plus vont au compteur, une seule fois."""
    from app.modules.payroll.application.analyzer import analyser_horaires_du_mois

    planning, reel = _semaine_sans_solde_le_lundi()
    ailleurs = analyser_horaires_du_mois(planning, reel, 35.0, 2026, 9, "x")
    au_compteur = analyser_horaires_du_mois(
        planning, reel, 35.0, 2026, 9, "x", rattraper_les_sans_solde=False
    )
    assert _heures_par_type(ailleurs)["absence_non_remuneree"] == 0.08
    assert _heures_par_type(au_compteur)["absence_non_remuneree"] == 7.83
    ecarts = ecarts_des_semaines(planning, reel, (LUNDI, LUNDI + timedelta(days=6)), 35.0)
    assert ecarts == {LUNDI: 12.76}


def test_le_generateur_ne_rattrape_pas_le_sans_solde_au_compteur_reporte():
    from app.modules.payroll.documents import payslip_generator

    source = Path(payslip_generator.__file__).read_text(encoding="utf-8")
    assert source.count("rattraper_les_sans_solde=not au_compteur_reporte") == 2


def test_une_periode_qui_ne_finit_pas_un_dimanche_est_signalee():
    from app.modules.modulation.domain.compteur_reporte import (
        alerte_periode_en_semaines,
    )

    assert alerte_periode_en_semaines(date(2026, 10, 25)) is None  # dimanche
    alerte = alerte_periode_en_semaines(date(2026, 10, 23))  # vendredi
    assert alerte["severity"] == "warning" and not alerte["critique"]
    assert "vendredi 23/10" in alerte["message"] and "semaines entières" in alerte["message"]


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


def test_sans_bilan_rien_ne_change(cartol):
    calendrier = _calendrier_d_octobre()
    sortie, ids, resultat = apply_modulation_hour_account_to_calendar(
        "cartol", "x", 2026, 10, calendrier, bornes_variables=FENETRE, bilan_des_semaines=None,
    )
    assert sortie == calendrier and ids == [] and resultat.declaration_restante is None


def test_le_temps_partiel_a_son_compteur_comme_chez_la_rh():
    """La RH de Cartol met ses temps partiels en modulation (feuille de 05/2025,
    bulletins Quadra de 2026 : un 28 h et un 20 h avec « SOLDE MODUL. ») ; celui
    qui n'en a pas porte « toujours payées » sur sa fiche."""
    with patch(f"{HOOK}.reglages_du_salarie", return_value=CARTOL):
        assert bilan_du_compteur_reporte("cartol", "x", [], [], FENETRE, 28.0) is not None
        assert bilan_du_compteur_reporte("cartol", "x", [], [], FENETRE, 20.0) is not None
        assert bilan_du_compteur_reporte("cartol", "x", [], [], FENETRE, 35.0) is not None
        # Forfait (pas de durée en heures) : pas de compteur d'heures.
        assert bilan_du_compteur_reporte("cartol", "x", [], [], FENETRE, 0.0) is None
    from dataclasses import replace

    with patch(f"{HOOK}.reglages_du_salarie", return_value=replace(CARTOL, hs_routing_policy="pay_all")):
        assert bilan_du_compteur_reporte("cartol", "x", [], [], FENETRE, 28.0) is None


def test_les_heures_complementaires_vont_au_compteur_pas_payees_deux_fois(cartol):
    """Temps partiel au compteur : ses heures complémentaires de la fenêtre sortent
    du calendrier comme les heures sup ; l'excédent au-delà de 14 h est payé une
    seule fois, par le compteur (Quadra : 0,61 h à 25 % pour un 28 h)."""
    calendrier = [
        {"type": "travail_hc10", "heures": 2.0, "date_complete": "2026-09-25"},
        {"type": "travail_hc25", "heures": 0.5, "date_complete": "2026-10-02"},
        {"type": "conges_payes", "heures": 5.6, "date_complete": "2026-10-15"},
        # Hors fenêtre : ni du compteur ni de ce bulletin.
        {"type": "travail_hc10", "heures": 1.0, "date_complete": "2026-10-28"},
    ]
    bilan = {"semaines": [], "heures_25": 2.5, "heures_50": 0.0}
    with patch(f"{HOOK}.repo.list_movements_for_employee", return_value=[
        {"movement_type": "adjustment", "hours": 12.11, "year": 2026, "month": 9,
         "status": "validated", "source": "manual_rh"},
    ]):
        sortie, _, resultat = apply_modulation_hour_account_to_calendar(
            "cartol", "m-en", 2026, 10, calendrier, bornes_variables=FENETRE, bilan_des_semaines=bilan,
        )
    assert [e["type"] for e in sortie] == ["conges_payes", "travail_hc10"]
    assert resultat.declaration_restante == (0.61, 0.0)
    assert resultat.compteur_reporte["solde_apres"] == 14.0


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
    regle = "app.modules.modulation.infrastructure.repository.get_hs_routing_override"
    with patch(cible) as debit, patch(regle, return_value=None):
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


def _verifier_le_repos(regle: str | None):
    """La vérification d'avant l'écriture du statut, la règle du salarié lue."""
    from app.modules.absences.application import commands

    data = {"company_id": "cartol", "employee_id": "apprenti", "selected_days": ["2026-10-01"]}
    solde = type("Solde", (), {"account_balance_hours": 14.0})()
    with (
        patch("app.modules.modulation.infrastructure.repository.get_modulation_settings",
              return_value=CARTOL),
        patch("app.modules.modulation.infrastructure.repository.get_hs_routing_override",
              return_value=regle) as lue,
        patch.object(commands, "_heures_par_jour_de_recuperation", return_value={"2026-10-01": 7.83}),
        patch("app.modules.modulation.application.hour_account_queries.get_employee_account_balance",
              return_value=solde),
    ):
        precheck = commands._verifier_modulation_recovery(data)
    assert lue.called
    return data, precheck


def test_le_repos_d_un_salarie_toujours_paye_se_debite_comme_avant():
    """La règle propre du salarié est lue AVANT d'écrire le statut : une erreur
    de lecture refuse la validation au lieu de laisser un repos validé sans
    débit."""
    from app.modules.absences.application import commands

    cible = "app.modules.modulation.application.hour_account_commands.create_debit_recovery_movements"
    data, precheck = _verifier_le_repos("pay_all")
    assert precheck[1].hs_routing_policy == "pay_all"
    with patch(cible) as debit:
        commands._apply_modulation_recovery_on_validation(data, "r", precheck=precheck)
    debit.assert_called_once()
    # « Toujours au compteur » reste au compteur reporté : aucun débit.
    data, precheck = _verifier_le_repos("account_all")
    with patch(cible) as debit:
        commands._apply_modulation_recovery_on_validation(data, "r", precheck=precheck)
    assert not debit.called


def test_la_regle_illisible_refuse_la_validation_du_repos():
    from app.modules.absences.application import commands

    data = {"company_id": "cartol", "employee_id": "x", "selected_days": ["2026-10-01"]}
    with (
        patch("app.modules.modulation.infrastructure.repository.get_modulation_settings",
              return_value=CARTOL),
        patch("app.modules.modulation.infrastructure.repository.get_hs_routing_override",
              side_effect=RuntimeError("base injoignable")),
        pytest.raises(RuntimeError),
    ):
        commands._verifier_modulation_recovery(data)


@pytest.mark.parametrize(
    "duree,contrat,attendu",
    [(35.0, None, True), (24.0, None, True), (0.0, None, False), (35.0, "second-contrat", False)],
)
def test_le_rattrapage_du_sans_solde_n_est_coupe_que_si_le_compteur_s_applique(duree, contrat, attendu):
    """Temps partiel (24 h) au compteur, comme un temps plein : ses heures en
    plus de la semaine y vont, le sans solde est retenu en entier. Sans durée
    en heures (forfait), pas de compteur. Bulletin du second contrat d'un mois
    partagé : le crochet ne s'y applique pas."""
    from app.modules.modulation.application.payroll_hook import est_au_compteur_reporte

    with (
        patch(f"{HOOK}.repo.get_modulation_settings", return_value=CARTOL),
        patch(f"{HOOK}.repo.get_hs_routing_override", return_value=None),
    ):
        assert est_au_compteur_reporte("cartol", "x", duree, contract_period_id=contrat) is attendu


@pytest.mark.parametrize(
    "regle,attendu", [(None, True), ("account_all", True), ("pay_all", False)]
)
def test_la_regle_du_salarie_d_abord(regle, attendu):
    from app.modules.modulation.domain.compteur_reporte import (
        au_compteur_reporte_avec_sa_regle,
    )

    assert au_compteur_reporte_avec_sa_regle(CARTOL, regle) is attendu


def test_l_export_lit_la_regle_du_salarie():
    from app.modules.exports.infrastructure import export_provision_cp as export

    repos = {"movement_type": "debit_recovery", "hours": 7.0, "year": 2026, "month": 10,
             "status": "validated", "source": "absence"}
    reprise = {"movement_type": "adjustment", "hours": 14.0, "year": 2026, "month": 9,
               "status": "validated", "source": "manual_rh"}
    mouvements = [{**reprise, "employee_id": "a"}, {**repos, "employee_id": "a"},
                  {**reprise, "employee_id": "p"}, {**repos, "employee_id": "p"}]
    base = "app.modules.modulation.infrastructure.repository"
    with (
        patch(f"{base}.get_modulation_settings", return_value=CARTOL),
        patch(f"{base}.list_movements_for_employees", return_value=mouvements),
        patch(f"{base}.list_hs_routing_overrides", return_value={"p": "pay_all"}),
    ):
        soldes = export._soldes_recuperation("cartol", ["a", "p"], 2026, 10)
    # Au compteur reporté : le repos n'est pas débité ; « toujours payées » : il l'est.
    assert soldes == {"a": 14.0, "p": 7.0}


def test_pas_d_alerte_de_periode_au_jour_de_la_sortie():
    from app.modules.modulation.domain.compteur_reporte import (
        alerte_periode_en_semaines,
    )

    assert alerte_periode_en_semaines(date(2026, 10, 30), sortie=date(2026, 10, 30)) is None
    assert alerte_periode_en_semaines(date(2026, 10, 30)) is not None


def test_l_ecran_et_le_cache_comptent_comme_le_bulletin():
    from app.modules.modulation.application import hour_account_queries as q

    mouvements = [
        {"movement_type": "adjustment", "hours": 14.0, "year": 2026, "month": 9,
         "status": "validated", "source": "manual_rh"},
        {"movement_type": "debit_recovery", "hours": 7.0, "year": 2026, "month": 10,
         "status": "validated", "source": "absence"},
    ]
    with (
        patch(f"{HOOK}.repo.get_modulation_settings", return_value=CARTOL),
        patch(f"{HOOK}.repo.get_hs_routing_override", return_value=None),
        patch.object(q.repo, "list_movements_for_employee", return_value=list(mouvements)),
        patch.object(q, "_poser_le_solde_en_cache") as cache,
        patch.object(q.repo, "annees_de_compteur", return_value=[]),
    ):
        assert q.get_employee_account_balance("cartol", "x", 2026).account_balance_hours == 14.0
        assert q.sync_account_balance_cache("cartol", "x", 2026) == 14.0
        cache.assert_called_once_with("cartol", "x", 2026, 14.0)
    # Hors de ce mode, le repos se débite comme avant.
    from dataclasses import replace

    with (
        patch(f"{HOOK}.repo.get_modulation_settings", return_value=replace(CARTOL, hs_routing_policy="franchise")),
        patch(f"{HOOK}.repo.get_hs_routing_override", return_value=None),
        patch.object(q.repo, "list_movements_for_employee", return_value=list(mouvements)),
    ):
        assert q.get_employee_account_balance("cartol", "x", 2026).account_balance_hours == 7.0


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


def test_un_conge_pose_sans_son_horaire_garde_le_vendredi_a_3_67():
    """Congé du lundi posé sans `entree_avant_absence` (avant la photo du
    planning) : le vendredi reste à 3,67 h comme chez la RH, pas 3,75 h
    (−0,08 h au compteur sur trois bulletins d'octobre 2026)."""
    def jour(j, type_, heures, **k):
        return {"annee": 2026, "mois": 9, "jour": j, "type": type_, "heures_prevues": heures, **k}

    semaine_type = [jour(j, "travail", 7.8333) for j in (14, 15, 16, 17)] + [jour(18, "travail", 3.75)]
    semaine = [jour(21, "conges_payes", 0.0)] + [jour(j, "travail", 7.8333) for j in (22, 23, 24)] + [
        jour(25, "travail", 3.75)
    ]
    horaire = horaire_contractuel_par_jour(semaine_type + semaine, 35.0)
    assert horaire[date(2026, 9, 25)] == 3.67
    assert horaire[date(2026, 9, 21)] == 7.83
    # Le congé reste neutre au compteur ; le vendredi travaillé 4,75 h fait +1,08.
    reel = [{"annee": 2026, "mois": 9, "jour": j, "heures_faites": 7.83} for j in (22, 23, 24)] + [
        {"annee": 2026, "mois": 9, "jour": 25, "heures_faites": 4.75}
    ]
    ecarts = ecarts_des_semaines(semaine_type + semaine, reel, (date(2026, 9, 21), date(2026, 9, 27)), 35.0)
    assert ecarts == {date(2026, 9, 21): 1.08}
