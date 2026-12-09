"""FJ-LIGNES + CP-JOURS (retours d'Elsa du 03/12, M5 et M22) : les congés au bulletin, en jours.

M5 (P0) : au forfait jours, ni ligne de congés payés ni ligne d'événement familial ; le salaire
restait entier. Or « les dates de congé et le montant de l'indemnité de congés payés, lorsqu'une
période de congé annuel est comprise dans la période de paie » sont une mention obligatoire
(service-public F559). Le planning du forfait pose ces jours à 0 : ils n'arrivaient jamais au
calcul. Ils s'impriment désormais en jours, retenue et indemnité égales : le brut ne change pas.

M22 : aux heures, « Absence congés payés (1 jour : 12/11) 6,20 » et « Indemnité de congés payés
(partie base) 6,20 × 18,6109 » se lisaient mal : quantité en jours (1,00), une seule indemnité
(la partie base et la partie heures sup du contrat fondues), sans « (partie base) ». Montants
inchangés.

Deux profils : un salarié aux heures (35 h, puis 39 h avec heures sup du contrat) et un salarié
au forfait jours.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.payroll.engine import calcul_brut, calcul_brut_forfait
from app.modules.payroll.engine.analyser_jours_forfait import (
    jours_payes_a_presenter_au_forfait,
)
from app.modules.payroll.engine.bulletin import creer_bulletin_final
from app.modules.payroll.engine.calcul_brut import calculer_salaire_brut
from app.modules.payroll.engine.calcul_conges import calculer_indemnite_conges
from app.modules.payroll.engine.codes_des_lignes import code_de_ligne_de_gain
from tests.unit.payroll.helpers import _weekday_calendrier, build_test_contexte

pytestmark = pytest.mark.unit

NETS = {"net_imposable": 1500.0, "net_a_payer": 1200.0, "montant_impot_pas": 0.0}


def _imprime(ligne: dict) -> float:
    """Le PDF : quantité à deux décimales, taux à quatre ; le produit doit redonner le montant."""
    return round(round(ligne["quantite"], 2) * round(ligne["taux"], 4), 2)


def _lignes_conges(resultat: dict) -> list[dict]:
    return [
        l
        for l in resultat["lignes_composants_brut"]
        if "congés payés" in str(l.get("libelle") or "")
    ]


# --------------------------------------------------------------------- heures


def _heures(duree_hebdo: float, salaire: float):
    ctx = build_test_contexte(salaire_base=salaire, duree_hebdo=duree_hebdo)
    ctx.year = 2026
    calendrier = [
        j for j in _weekday_calendrier(2026, 11, heures=duree_hebdo / 5) if j["date_complete"] != "2026-11-12"
    ]
    for j in calendrier:
        j["type"] = "travail_base"
    calendrier.append({"date_complete": "2026-11-12", "type": "conges_payes", "heures": duree_hebdo / 5})
    return ctx, calendrier


@pytest.mark.parametrize(("duree", "salaire"), [(35.0, 2400.0), (39.0, 2650.0)])
def test_heures_un_jour_de_conge_en_jours_et_une_seule_indemnite(monkeypatch, duree, salaire):
    ctx, calendrier = _heures(duree, salaire)
    calculs: list[dict] = []

    def _espion(*args, **kwargs):
        calculs.append(calculer_indemnite_conges(*args, **kwargs))
        return calculs[-1]

    monkeypatch.setattr(calcul_brut, "calculer_indemnite_conges", _espion)

    resultat = calculer_salaire_brut(ctx, calendrier, date(2026, 11, 1), date(2026, 11, 30))
    (attendu,) = calculs
    absence, indemnite = _lignes_conges(resultat)

    assert absence["libelle"] == "Absence congés payés (1 jour : 12/11)"
    assert absence["quantite"] == 1.0
    assert _imprime(absence) == absence["perte"]
    assert indemnite["libelle"] == "Indemnité de congés payés"
    assert indemnite["quantite"] == 1.0
    assert _imprime(indemnite) == indemnite["gain"]
    assert not any("partie" in str(l.get("libelle")) for l in resultat["lignes_composants_brut"])
    # Montants : ceux d'avant, la partie heures sup du contrat fondue dans l'indemnité.
    assert absence["perte"] == attendu["montant_retenue"]
    hs = attendu["indemnite_maintien_hs"] if attendu["indemnite_maintien_hs"] > 0 else 0.0
    assert indemnite["gain"] == round(attendu["indemnite_maintien_base"] + hs, 2)
    if duree == 39.0:
        assert attendu["indemnite_maintien_hs"] > 0


def test_le_code_de_l_indemnite_reste_reconnu():
    """Une correction faite à la main vise la ligne par son code : nouveau libellé, même famille."""
    nouveau = {"libelle": "Indemnité de congés payés", "quantite": 1.0, "taux": 115.39, "gain": 115.39}
    ancien = {"libelle": "Indemnité de congés payés (partie base)", "quantite": 6.2, "taux": 18.6109, "gain": 115.39}
    assert code_de_ligne_de_gain(nouveau) == "brut:indemnite_conges_payes"
    assert code_de_ligne_de_gain(ancien) == "brut:indemnite_conges_payes:partie-base"


# --------------------------------------------------------------- forfait jours


def _forfait(salaire: float = 3551.41):
    ctx = build_test_contexte(statut="Cadre", salaire_base=salaire)
    ctx.year = 2026
    calendrier = _weekday_calendrier(2026, 11, heures=1.0)
    for j in calendrier:
        j["type"] = "travail_base"
    return ctx, [j for j in calendrier if j["date_complete"] not in {"2026-11-23", "2026-11-24", "2026-11-25"}]


def _brut_forfait(jours_payes, calendrier_en_plus=()):
    ctx, calendrier = _forfait()
    return calcul_brut_forfait.calculer_salaire_brut_forfait(
        ctx,
        calendrier_saisie=[*calendrier, *calendrier_en_plus],
        date_debut_periode=date(2026, 11, 1),
        date_fin_periode=date(2026, 11, 30),
        jours_payes_presentes=jours_payes,
    )


def test_forfait_conges_et_evenement_familial_imprimes_en_jours_brut_inchange():
    jours = [
        {"type": "conges_payes", "date_complete": "2026-11-23"},
        {"type": "conges_payes", "date_complete": "2026-11-24", "quotite_absence": 0.5},
        {"type": "evenement_familial", "date_complete": "2026-11-25"},
    ]
    sans = _brut_forfait([])
    avec = _brut_forfait(jours)

    assert avec["salaire_brut_total"] == sans["salaire_brut_total"] == 3551.41
    lignes = {l["libelle"]: l for l in avec["lignes_composants_brut"]}
    absence = lignes["Absence congés payés (1,5 jours : 23/11, 24/11 (½))"]
    indemnite = lignes["Indemnité de congés payés"]
    # Valeur d'un jour de congé au forfait : salaire ÷ 21,67.
    assert absence["quantite"] == indemnite["quantite"] == 1.5
    assert absence["perte"] == indemnite["gain"] == round(1.5 * 3551.41 / 21.67, 2)
    assert _imprime(absence) == absence["perte"] and _imprime(indemnite) == indemnite["gain"]
    familial = lignes["Absence événement familial du 25/11/26"]
    maintien = lignes["Maintien de salaire (événement familial)"]
    assert familial["quantite"] == maintien["quantite"] == 1.0
    assert familial["perte"] == maintien["gain"]
    assert _imprime(familial) == familial["perte"]


def test_forfait_les_lignes_imprimees_n_entrent_pas_dans_le_plafond_des_retenues():
    """Mois presque entièrement absent : le plafond des retenues joue pareil, avec ou sans congés."""
    absences = [
        {"date_complete": f"2026-11-{j:02d}", "type": "absence_injustifiee_base", "heures": 1.0}
        for j in (2, 3, 4, 5, 6, 9, 10, 12, 13, 16, 17, 18, 19, 20, 26, 27, 30)
    ]
    jours = [{"type": "conges_payes", "date_complete": "2026-11-23"}]
    sans = _brut_forfait([], absences)
    avec = _brut_forfait(jours, absences)
    assert avec["salaire_brut_total"] == sans["salaire_brut_total"]
    assert avec["retenues_absence_mois"] == sans["retenues_absence_mois"]


def test_forfait_un_jour_qui_a_deja_son_evenement_ou_hors_periode_n_imprime_rien():
    jours = [
        {"type": "conges_payes", "date_complete": "2026-11-23"},
        {"type": "conges_payes", "date_complete": "2026-12-01"},
        {"type": "conges_payes", "date_complete": "2026-11-28"},  # samedi
    ]
    arret = [{"date_complete": "2026-11-23", "type": "arret_maladie", "heures": 0}]
    resultat = _brut_forfait(jours, arret)
    assert _lignes_conges(resultat) == []


def _reference(base: float, droits: float = 25.0, restants: float = 25.0) -> dict:
    return {
        "coefficient_jours_evenements": 1.0,
        "periode_precedente": {"base": base, "droits": droits, "restants": restants},
    }


def test_forfait_le_dixieme_l_emporte_quand_il_est_plus_favorable():
    """L3141-24 vaut au forfait jours : le plus avantageux, comme aux heures.

    3 551,41 € par mois, 50 000 € sur la période d'acquisition (primes) : un
    jour au dixième vaut 50 000 × 10 % ÷ 25 = 200 €, au maintien 163,89 €.
    """
    ctx, calendrier = _forfait()
    ctx.cumuls["reference_dixieme_conges"] = _reference(50000.0)
    resultat = calcul_brut_forfait.calculer_salaire_brut_forfait(
        ctx,
        calendrier_saisie=calendrier,
        date_debut_periode=date(2026, 11, 1),
        date_fin_periode=date(2026, 11, 30),
        jours_payes_presentes=[{"type": "conges_payes", "date_complete": "2026-11-23"}],
    )
    absence, indemnite = _lignes_conges(resultat)
    assert absence["perte"] == round(3551.41 / 21.67, 2) == 163.89
    assert indemnite["libelle"] == "Indemnité de congés payés (règle du 1/10ème)"
    assert indemnite["gain"] == 200.0
    assert resultat["salaire_brut_total"] == round(3551.41 + 200.0 - 163.89, 2)
    bulletin = creer_bulletin_final(ctx, resultat["salaire_brut_total"], resultat["lignes_composants_brut"], [], NETS, [], 2026, 11)
    assert "règle du 1/10ème (soit 200,00 €)" in bulletin["arbitrage_conges"]


def test_forfait_le_maintien_reste_quand_il_est_plus_favorable():
    ctx, calendrier = _forfait()
    ctx.cumuls["reference_dixieme_conges"] = _reference(36000.0)
    resultat = calcul_brut_forfait.calculer_salaire_brut_forfait(
        ctx,
        calendrier_saisie=calendrier,
        date_debut_periode=date(2026, 11, 1),
        date_fin_periode=date(2026, 11, 30),
        jours_payes_presentes=[{"type": "conges_payes", "date_complete": "2026-11-23"}],
    )
    absence, indemnite = _lignes_conges(resultat)
    assert indemnite["libelle"] == "Indemnité de congés payés"
    assert absence["perte"] == indemnite["gain"] == 163.89
    assert resultat["salaire_brut_total"] == 3551.41


def test_forfait_sans_salaires_de_reference_le_bulletin_dit_le_maintien_seul():
    ctx = build_test_contexte(statut="Cadre", salaire_base=3551.41)
    ctx.year = 2026
    lignes = calcul_brut_forfait.lignes_des_jours_payes_au_forfait(
        ctx,
        [{"type": "conges_payes", "date_complete": "2026-11-23"}],
        deja_au_calendrier=set(),
        exclus=set(),
        fin_de_la_reprise=None,
        date_debut_periode=date(2026, 11, 1),
        date_fin_periode=date(2026, 11, 30),
        valeur_jour_conges=163.89,
        valeur_jour_absence=163.89,
    )
    bulletin = creer_bulletin_final(ctx, 3551.41, lignes, [], NETS, [], 2026, 11)
    assert bulletin["arbitrage_conges"] == (
        "L'indemnité de congés payés a été calculée selon le maintien de salaire (163,89 €). "
        "Dixième non comparable : rémunération de la période d'acquisition inconnue."
    )
    assert [l["libelle"] for l in bulletin["details_conges"]] == [
        "Absence congés payés (1 jour : 23/11)",
        "Indemnité de congés payés",
    ]


def test_forfait_jours_payes_lus_au_planning_sauf_un_jour_travaille():
    prevu = [
        {"annee": 2026, "mois": 11, "jour": 23, "type": "conges_payes", "heures_prevues": 0},
        {"annee": 2026, "mois": 11, "jour": 24, "type": "conges_payes", "heures_prevues": 0, "quotite_absence": 0.5},
        {"annee": 2026, "mois": 11, "jour": 25, "type": "evenement_familial", "heures_prevues": 0},
        {"annee": 2026, "mois": 11, "jour": 26, "type": "conges_payes", "heures_prevues": 0},
        {"annee": 2026, "mois": 11, "jour": 27, "type": "travail", "heures_prevues": 1},
        {"annee": 2026, "mois": 10, "jour": 30, "type": "conges_payes", "heures_prevues": 0},
    ]
    reel = [{"annee": 2026, "mois": 11, "jour": 26, "type": "travail", "heures_faites": 1}]

    jours = jours_payes_a_presenter_au_forfait(prevu, reel, date(2026, 11, 1), date(2026, 11, 30))

    assert [(j["date_complete"], j["type"]) for j in jours] == [
        ("2026-11-23", "conges_payes"),
        ("2026-11-24", "conges_payes"),
        ("2026-11-25", "evenement_familial"),
    ]
    assert jours[1]["quotite_absence"] == 0.5
