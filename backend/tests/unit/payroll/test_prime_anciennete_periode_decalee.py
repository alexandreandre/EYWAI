"""Prime d'ancienneté de la métallurgie, période de saisie décalée et activité partielle au mois civil.

LEWIS, Cartol, Colorplast, Mont Blanc et Comitech saisissent leurs variables sur une période
décalée (pour octobre 2026 : du 21/09 au 25/10). Depuis le 02/12, le bulletin paie l'activité
partielle du mois civil (R5122-14, `bornes_du_bulletin`) : du 01 au 31/10. La prime de la
métallurgie « varie avec l'horaire de travail » (CCN 3248, art. 142) et suit le temps payé du
mois (`temps_travail_mois`).

Défaut (retour du 04/12, LEWIS, G.D.B., forfait jours, octobre 2026, activité partielle les 02,
09, 23 et 30/10) : au forfait, les 4 jours chômés du mois civil étaient rapportés aux 25 jours
ouvrés de la période (21/09-25/10), soit 0,84, alors que le salaire retient ces 4 jours sur le
mois civil (22 jours ouvrés). Attendu : 18/22 = 0,8182, comme le salaire.

Règle : chaque temps non payé se rapporte à la période qui le paie. L'activité partielle au
mois civil, les absences et les arrêts à la période du salaire (période de paie au forfait,
fenêtre des variables ou mois civil aux heures, selon le type). Aux heures, la référence est la
durée mensuelle du contrat (151,67 h), qui ne dépend d'aucune période : rien n'y change. Sans
décalage (période = mois civil), rien ne change non plus.

Salarié fictif (comme `test_prime_anciennete_temps_paye`) : classe 8 (2,9 %), point des
Deux-Sèvres 2026 (5,80 €), 5 ans d'ancienneté : 84,10 € aux heures, 109,33 € au forfait.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.payroll.engine.calcul_brut import calculer_salaire_brut
from app.modules.payroll.engine.calcul_brut_forfait import calculer_salaire_brut_forfait
from tests.unit.payroll.test_prime_anciennete_temps_paye import (
    LIBELLE_AP,
    PLEIN_FORFAIT,
    PLEIN_HEURES,
    _calendrier_forfait,
    _calendrier_heures,
    _contexte,
    _prime,
)

pytestmark = pytest.mark.unit

#: Période de saisie de LEWIS pour octobre 2026 : 25 jours ouvrés, aucun férié.
PERIODE_OCTOBRE = (date(2026, 9, 21), date(2026, 10, 25))
OCTOBRE = (date(2026, 10, 1), date(2026, 10, 31))
#: Jours chômés d'octobre (mois civil) : 02, 09, 23 et 30/10 ; le 25/09, chômé aussi, est payé
#: en septembre. Le 30/10 est hors de la période de saisie, le 25/09 dedans.
JOURS_AP_OCTOBRE = ("2026-10-02", "2026-10-09", "2026-10-23", "2026-10-30")
JOURS_AP_DANS_LA_PERIODE = ("2026-09-25", "2026-10-02", "2026-10-09", "2026-10-23")


def _ap(heures: float, montant: float = -400.0) -> list[dict]:
    """La retenue d'activité partielle du bulletin, telle que le calendrier la pose (mois civil)."""
    return [{"prime_id": "heures_chomees", "libelle": LIBELLE_AP, "montant": montant, "quantite": heures}]


def _ctx_octobre(*, forfait: bool):
    ctx = _contexte(forfait=forfait)
    # Posés par les deux générateurs (`payslip_run_heures`, `payslip_run_forfait`).
    ctx.year, ctx.month = 2026, 10
    return ctx


def _forfait_sans_les_jours_chomes(debut: date, fin: date, autres: dict | None = None) -> list[dict]:
    """Le calendrier du forfait : les jours chômés n'y sont pas (`analyser_jours_forfait`)."""
    return [
        j
        for j in _calendrier_forfait(debut, fin, autres)
        if j["date_complete"] not in JOURS_AP_DANS_LA_PERIODE + JOURS_AP_OCTOBRE
    ]


def _forfait(cal, periode, primes, ctx=None):
    return _prime(
        calculer_salaire_brut_forfait(
            ctx or _ctx_octobre(forfait=True), cal, *periode, primes, jours_maintien=set()
        )
    )


# 1) Forfait jours, période décalée : 4 jours chômés du mois civil sur 22, pas sur 25.
def test_forfait_periode_decalee_activite_partielle_au_mois_civil():
    cal = _forfait_sans_les_jours_chomes(*PERIODE_OCTOBRE)
    prime = _forfait(cal, PERIODE_OCTOBRE, _ap(28.0))
    assert prime == round(PLEIN_FORFAIT * round(18 / 22, 6), 2) == 89.45
    # Avant : 4 jours sur les 25 de la période (0,84), 91,84 €.
    assert prime != round(PLEIN_FORFAIT * 0.84, 2)


def test_forfait_periode_decalee_absence_de_la_periode_et_activite_partielle_du_mois_civil():
    """Une absence non rémunérée le 24/09 : dans la période, retenue par le salaire d'octobre
    (1 jour sur les 25 de la période) ; l'activité partielle reste au mois civil (4 sur 22)."""
    cal = _forfait_sans_les_jours_chomes(
        *PERIODE_OCTOBRE, {24: {"type": "absence_non_remuneree", "heures": 1.0}}
    )
    # Le 24 du calendrier tombe en septembre (24/09) et en octobre (24/10, un samedi : rien).
    cal = [
        j
        for j in cal
        if not (j["date_complete"] == "2026-10-24" and j["type"] == "absence_non_remuneree")
    ]
    resultat = calculer_salaire_brut_forfait(
        _ctx_octobre(forfait=True), cal, *PERIODE_OCTOBRE, _ap(28.0), jours_maintien=set()
    )
    retenues = [
        l for l in resultat["lignes_composants_brut"] if str(l.get("libelle")).startswith("Absence non rémunérée")
    ]
    assert [l["libelle"] for l in retenues] == ["Absence non rémunérée du 24/09/26 (1 jour)"]
    assert _prime(resultat) == round(PLEIN_FORFAIT * round(1 - 1 / 25 - 4 / 22, 6), 2)


# 2) Témoin au forfait : période = mois civil, aucun changement (4 jours sur 22).
def test_forfait_mois_civil_temoin_inchange():
    cal = _forfait_sans_les_jours_chomes(*OCTOBRE)
    assert _forfait(cal, OCTOBRE, _ap(28.0)) == round(PLEIN_FORFAIT * round(18 / 22, 6), 2)


def test_forfait_sans_mois_du_bulletin_inchange():
    """Un appelant qui ne pose pas le mois du bulletin (simulation) garde la période seule."""
    ctx = _contexte(forfait=True)
    cal = _forfait_sans_les_jours_chomes(*PERIODE_OCTOBRE)
    assert _forfait(cal, PERIODE_OCTOBRE, _ap(28.0), ctx=ctx) == round(PLEIN_FORFAIT * 0.84, 2)


# 3) Générateur des heures, fenêtre décalée : 28 h chômées du mois civil sur 151,67 h, comme
#    le salaire ; une absence de la fenêtre (24/09) se retient avec elles.
def _heures(cal, primes, *, variables=PERIODE_OCTOBRE):
    return calculer_salaire_brut(
        _ctx_octobre(forfait=False),
        cal,
        *OCTOBRE,
        primes,
        jours_maintien=set(),
        date_debut_variables=variables[0],
        date_fin_variables=variables[1],
    )


def test_heures_fenetre_decalee_activite_partielle_au_mois_civil():
    cal = [
        j
        for j in _calendrier_heures(*PERIODE_OCTOBRE)
        if j["date_complete"] not in JOURS_AP_DANS_LA_PERIODE + JOURS_AP_OCTOBRE
    ]
    resultat = _heures(cal, _ap(28.0))
    assert _prime(resultat) == round(PLEIN_HEURES * round((151.67 - 28) / 151.67, 6), 2) == 68.57


def test_heures_fenetre_decalee_absence_de_la_fenetre_et_activite_partielle_du_mois_civil():
    cal = [
        j
        for j in _calendrier_heures(*PERIODE_OCTOBRE, {24: {"type": "absence_non_remuneree", "heures": 7.0}})
        if j["date_complete"] not in JOURS_AP_DANS_LA_PERIODE + JOURS_AP_OCTOBRE
        and j["date_complete"] != "2026-10-24"
    ]
    resultat = _heures(cal, _ap(28.0))
    retenues = [
        l for l in resultat["lignes_composants_brut"] if "non rémunérée" in str(l.get("libelle")).lower()
    ]
    assert retenues, "le salaire retient l'absence du 24/09, dans la fenêtre des variables"
    assert _prime(resultat) == round(PLEIN_HEURES * round((151.67 - 28 - 7) / 151.67, 6), 2)


# 4) Témoin aux heures : fenêtre = mois civil, aucun changement.
def test_heures_mois_civil_temoin_inchange():
    cal = [j for j in _calendrier_heures(*OCTOBRE) if j["date_complete"] not in JOURS_AP_OCTOBRE]
    resultat = _heures(cal, _ap(28.0), variables=OCTOBRE)
    assert _prime(resultat) == round(PLEIN_HEURES * round((151.67 - 28) / 151.67, 6), 2)


def test_forfait_periode_decalee_ferie_du_mois_civil_hors_de_la_periode():
    """Décembre 2026, période du 23/11 au 20/12 : le 25/12, férié, n'est pas dans le calendrier
    du forfait (il n'a que la période) ; la liste légale le retire du mois civil : 22 jours
    ouvrés, pas 23. Un jour chômé, le 28/12 : 21/22."""
    periode = (date(2026, 11, 23), date(2026, 12, 20))
    ctx = _contexte(forfait=True)
    ctx.year, ctx.month = 2026, 12
    cal = _calendrier_forfait(*periode)
    plein = _forfait(cal, periode, [], ctx=ctx)
    assert _forfait(cal, periode, _ap(7.0, -100.0), ctx=ctx) == round(plein * round(21 / 22, 6), 2)
