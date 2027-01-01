"""Les congés se déroulent période par période depuis la reprise.

Au 1er juin, Martine repartait d'un calcul théorique : les congés N-1 non pris
disparaissaient (01/06/2027), et un an plus tard les jours pris étaient comptés
deux fois (01/06/2028). Chaque période s'ouvre maintenant sur le solde de
clôture de la précédente. Aucun solde de la période de la reprise ne change.
"""

from __future__ import annotations

import dataclasses
from datetime import date, timedelta

import pytest

from app.modules.absences.domain.leave_policy import (
    EmployeeLeaveAdjustment,
    LeavePolicySettings,
)
from app.modules.absences.domain.rules import (
    compute_absence_balances,
    compute_cp_balances_for_bulletin,
    compute_cp_period_balances,
    get_available_conge_paye_days,
    poser_les_ajustements_des_compteurs,
)

pytestmark = pytest.mark.unit

POLITIQUE = LeavePolicySettings(
    cp_acquisition_days_per_month=2.083, cp_counting_unit="ouvre", cp_carryover_enabled=True
)
ENTREE = date(2015, 3, 2)
REPRISE_LE = date(2026, 9, 30)


def _jours(debut: date, nombre: int) -> list[str]:
    jours, j = [], debut
    while len(jours) < nombre:
        if j.weekday() < 5:
            jours.append(j.isoformat())
        j += timedelta(days=1)
    return jours


def _conge(debut: date, nombre: int) -> dict:
    return {
        "type": "conge_paye",
        "status": "validated",
        "selected_days": _jours(debut, nombre),
        "jours_payes": float(nombre),
    }


def _reprise(n1: float, n: float, *, politique=POLITIQUE, entree=ENTREE) -> EmployeeLeaveAdjustment:
    """L'écart qui donne `n1` et `n` au 30/09/2026, comme l'import d'un bulletin."""
    vide = EmployeeLeaveAdjustment(cp_opening_reference_date=REPRISE_LE)
    theorique = compute_cp_period_balances(entree, [], REPRISE_LE, policy=politique, adjustment=vide, reprise_au=REPRISE_LE)
    return dataclasses.replace(
        vide,
        cp_n1_opening_balance=round(n1 - theorique["n1_remaining"], 2),
        cp_n_opening_balance=round(n - theorique["n_remaining_brut"], 2),
    )


def _soldes(ref: date, demandes: list[dict], reprise, politique=POLITIQUE, entree=ENTREE, **kw) -> dict:
    return compute_cp_period_balances(entree, demandes, ref, policy=politique, adjustment=reprise, **kw)


def test_au_1er_juin_2027_le_n_1_non_pris_est_reporte():
    """19,5 jours de N-1 au 30/09/2026, aucun congé posé : au 1er juin 2027 ils
    s'ajoutent aux 25 jours de la période close."""
    reprise = _reprise(19.5, 8.33)

    mai = _soldes(date(2027, 5, 31), [], reprise)
    juin = _soldes(date(2027, 6, 1), [], reprise)

    assert (mai["n1_remaining"], mai["n_remaining"]) == (19.5, 25.0)
    assert juin["n1_remaining"] == 44.5
    assert juin["n1_remaining"] == mai["total_remaining"]


def test_au_1er_juin_2028_les_jours_pris_ne_comptent_qu_une_fois():
    """25 jours pris sur le N-1 en août 2027 : le N de 2027-28 reste entier."""
    reprise = _reprise(0.0, 8.33)
    demandes = [_conge(date(2027, 8, 2), 25)]

    mai = _soldes(date(2028, 5, 31), demandes, reprise)
    juin = _soldes(date(2028, 6, 30), demandes, reprise)

    assert (mai["n1_remaining"], mai["n_remaining"]) == (0.0, 25.0)
    assert juin["n1_remaining"] == 25.0


def test_dix_ans_plus_tard_le_compteur_est_la_somme_des_mouvements():
    reprise = _reprise(10.0, 8.33)
    demandes = [_conge(date(annee, 8, 2), 20) for annee in range(2027, 2036)]

    juin_2036 = _soldes(date(2036, 6, 1), demandes, reprise)

    # 10 repris + 25 par période close (2026-27 à 2035-36) − 20 par été.
    assert juin_2036["n1_remaining"] == 10.0 + 10 * 25.0 - 9 * 20.0


def test_la_periode_de_la_reprise_ne_change_pas():
    reprise = _reprise(12.0, 6.25)
    demandes = [_conge(date(2026, 12, 21), 8), _conge(date(2027, 4, 12), 6)]

    decembre = _soldes(date(2026, 12, 31), demandes, reprise)
    mai = _soldes(date(2027, 5, 31), demandes, reprise)

    assert decembre["n1_remaining"] == 4.0
    # 14 jours pris : 12 sur le N-1, 2 sur le N (25 acquis − 2,08 d'écart repris).
    assert mai["n1_remaining"] == 0.0
    assert mai["n_remaining"] == 20.92


@pytest.mark.parametrize(
    "solde_repris, attendu",
    [
        (8.32, 25.0),  # 4 × 2,08 chez Quadra : 24,99 au 31 mai, 25 au 1er juin
        (5.82, 22.5),  # 2,5 jours pris chez Quadra avant la reprise
        (5.33, 22.0),  # entré en cours de mois : 21,99
        (4.60, 22.0),  # 21,26 : l'entier supérieur
    ],
)
def test_le_droit_de_la_periode_close_s_arrondit_comme_chez_quadra(solde_repris, attendu):
    reprise = _reprise(0.0, solde_repris)

    assert _soldes(date(2027, 6, 1), [], reprise)["n1_remaining"] == attendu


@pytest.mark.parametrize("fin_de_l_arret", [date(2026, 11, 6), date(2026, 12, 31)])
def test_un_arret_n_arrondit_pas_les_jours_pris_avant_la_reprise(fin_de_l_arret):
    """Le droit s'arrondit, puis les 2,5 jours déjà pris chez Quadra se retirent :
    une demi-journée reste une demi-journée, arrêt court ou long."""
    arret = {
        "type": "arret_maladie",
        "status": "validated",
        "selected_days": [
            (date(2026, 11, 2) + timedelta(days=i)).isoformat()
            for i in range((fin_de_l_arret - date(2026, 11, 2)).days + 1)
        ],
    }
    reprise = _reprise(0.0, 5.83)
    mai = _soldes(date(2027, 5, 31), [arret], reprise)
    juin = _soldes(date(2027, 6, 1), [arret], reprise)
    assert juin["n1_remaining"] == mai["n_remaining"]
    assert juin["n1_remaining"] % 1 == 0.5


def test_les_soldes_quadra_de_mai_2026_redonnent_ceux_de_juin():
    """Trois bulletins Quadra de mai et juin 2026 (N-1 et N restants en mai,
    N-1 restant fin juin), reprise au 31/05/2026."""
    fin_mai = date(2026, 5, 31)
    vide = EmployeeLeaveAdjustment(cp_opening_reference_date=fin_mai)
    theorique = compute_cp_period_balances(ENTREE, [], fin_mai, policy=POLITIQUE, adjustment=vide, reprise_au=fin_mai)
    for n1, n, pris_en_juin, attendu in ((15.0, 24.96, 0, 40.0), (0.0, 13.96, 1, 13.0), (0.0, 12.46, 0, 12.5)):
        reprise = dataclasses.replace(
            vide,
            cp_n1_opening_balance=round(n1 - theorique["n1_remaining"], 2),
            cp_n_opening_balance=round(n - theorique["n_remaining_brut"], 2),
        )
        demandes = [_conge(date(2026, 6, 1), pris_en_juin)] if pris_en_juin else []

        assert _soldes(date(2026, 6, 30), demandes, reprise)["n1_remaining"] == attendu


def test_un_conge_pris_d_avance_reste_du_a_la_periode_suivante():
    """Trois jours pris au-delà des droits : ils se retirent de l'acquis suivant
    au lieu d'être oubliés au 1er juin."""
    reprise = _reprise(0.0, 8.33)
    demandes = [_conge(date(2027, 4, 1), 28)]

    mai = _soldes(date(2027, 5, 31), demandes, reprise)
    juillet = _soldes(date(2027, 7, 31), demandes, reprise)
    aout = _soldes(date(2027, 8, 31), demandes, reprise)

    assert mai["n_remaining_brut"] == -3.0
    assert juillet["n1_remaining"] == 0.0
    assert juillet["n_remaining_brut"] == pytest.approx(4.16 - 3.0, abs=0.01)
    assert aout["n_remaining"] == pytest.approx(6.25 - 3.0, abs=0.01)


def test_un_embauche_apres_la_reprise_se_deroule_depuis_son_entree():
    """Embauché en octobre 2026, sans solde à reprendre : tout est dans Martine."""
    politique = dataclasses.replace(POLITIQUE, cp_suivi_depuis=REPRISE_LE)
    entree = date(2026, 10, 1)
    vide = EmployeeLeaveAdjustment.empty()
    demandes = [_conge(date(2027, 8, 2), 17)]

    def soldes(ref):
        return _soldes(ref, demandes, vide, politique, entree)

    # 8 mois : 17 jours à la clôture (arrondi à l'entier supérieur).
    assert soldes(date(2027, 6, 1))["n1_remaining"] == 17.0
    assert soldes(date(2028, 5, 31))["total_remaining"] == 25.0
    assert soldes(date(2028, 6, 1))["n1_remaining"] == 25.0


def test_un_ancien_sans_reprise_garde_les_deux_dernieres_periodes():
    """Entré avant le suivi et sans solde repris : Martine ne sait rien de ses
    congés passés, elle n'additionne pas vingt ans d'acquis."""
    politique = dataclasses.replace(POLITIQUE, cp_suivi_depuis=REPRISE_LE)

    soldes = _soldes(date(2027, 6, 30), [], EmployeeLeaveAdjustment.empty(), politique)

    assert soldes["n1_remaining"] == 25.0


def test_une_nouvelle_reprise_repart_de_son_solde():
    """Un recalage en octobre 2027 remplace la reprise de 2026 : son solde fait
    foi, puis se reporte à son tour."""
    recalage = EmployeeLeaveAdjustment(
        cp_n1_opening_balance=-20.0, cp_opening_reference_date=date(2027, 10, 31)
    )

    assert _soldes(date(2027, 10, 31), [], recalage)["n1_remaining"] == 5.0
    assert _soldes(date(2028, 6, 1), [], recalage)["n1_remaining"] == 30.0


def test_le_report_desactive_ne_reporte_rien():
    politique = dataclasses.replace(POLITIQUE, cp_carryover_enabled=False)
    reprise = _reprise(19.5, 8.33, politique=politique)

    assert _soldes(date(2027, 6, 1), [], reprise, politique)["n1_remaining"] == 25.0


def test_le_plafond_de_report_s_applique_au_1er_juin():
    politique = dataclasses.replace(POLITIQUE, cp_carryover_max_days=30.0)
    reprise = _reprise(19.5, 8.33)

    assert _soldes(date(2027, 6, 1), [], reprise, politique)["n1_remaining"] == 30.0


def test_le_bulletin_imprime_des_colonnes_qui_bouclent():
    """Acquis − pris = solde, le report des périodes d'avant à part (ajustement)."""
    reprise = _reprise(19.5, 8.33)
    demandes = [_conge(date(2027, 4, 1), 21), _conge(date(2027, 8, 2), 10)]

    lignes = compute_cp_balances_for_bulletin(
        ENTREE, demandes, date(2027, 8, 31), policy=POLITIQUE, adjustment=reprise
    )
    n1 = lignes["periode_precedente"]

    # 19,5 soldés en avril et 1,5 pris sur 2026-27 ; puis 10 en août.
    assert (n1["acquis"], n1["pris"], n1["solde"]) == (25.0, 11.5, 13.5)
    compteurs = poser_les_ajustements_des_compteurs({"conges_payes_periode_precedente": n1})
    assert "ajustement" not in compteurs["conges_payes_periode_precedente"]


def test_l_ecran_et_le_controle_d_une_demande_lisent_le_meme_solde():
    reprise = _reprise(19.5, 8.33)
    ref = date(2027, 6, 30)

    ecran = compute_absence_balances(ENTREE, [], ref, policy=POLITIQUE, adjustment=reprise)
    disponible = get_available_conge_paye_days(ENTREE, [], ref, policy=POLITIQUE, adjustment=reprise)

    assert ecran["conges_payes"]["solde"] == disponible == pytest.approx(44.5 + 2.08, abs=0.01)


# --- Jours de fractionnement ------------------------------------------------------


def _avec_fractionnement(reprise, jours=2.0, annee=2026):
    return dataclasses.replace(reprise, cp_fractionnement=((date(annee, 11, 1), jours),))


def test_les_jours_de_fractionnement_restent_apres_novembre():
    """Ajoutés au seul bulletin de novembre, ils disparaissaient en décembre."""
    sans = _reprise(0.0, 8.33)
    avec = _avec_fractionnement(sans)

    ecarts = [
        round(_soldes(ref, [], avec)["total_remaining"] - _soldes(ref, [], sans)["total_remaining"], 2)
        for ref in (date(2026, 10, 31), date(2026, 11, 30), date(2026, 12, 31), date(2027, 5, 31), date(2027, 6, 30))
    ]

    assert ecarts == [0.0, 2.0, 2.0, 2.0, 2.0]


def test_les_jours_de_fractionnement_sont_des_jours_acquis():
    novembre = _soldes(date(2026, 11, 30), [], _avec_fractionnement(_reprise(0.0, 8.33)))

    assert novembre["periode_courante"]["acquis"] == pytest.approx(12.49 + 2.0)
    assert novembre["cp_fractionnement_n"] == 2.0


def test_une_reprise_posterieure_comprend_deja_le_fractionnement():
    reprise = EmployeeLeaveAdjustment(cp_opening_reference_date=date(2026, 12, 31))

    sans = _soldes(date(2027, 1, 31), [], reprise)
    avec = _soldes(date(2027, 1, 31), [], _avec_fractionnement(reprise))

    assert avec["total_remaining"] == sans["total_remaining"]


def test_le_report_d_avant_est_connu_au_1er_juin():
    reprise = _reprise(19.5, 8.33)

    assert _soldes(date(2026, 10, 31), [], reprise)["report_anterieur"] == 0.0
    assert _soldes(date(2027, 10, 31), [], reprise)["report_anterieur"] == 19.5
