"""La retenue d'absence se fait au taux de base (retour du 08/12/2026).

Une société peut choisir l'horaire réel du mois (R-381 ; Cass. soc. 11/02/1982,
n° 80-40.359) : salaire du mois divisé par les heures de travail de ce mois-là.
"""

from datetime import date

import pytest

from app.modules.payroll.engine.calcul_brut import (
    calculer_salaire_brut,
    coefficient_horaire_reel,
)
from app.modules.payroll.engine.maintien_salaire_service import _base_des_jours

from .helpers import build_test_contexte

pytestmark = pytest.mark.unit

JUILLET = (date(2026, 7, 1), date(2026, 7, 31))  # 23 jours ouvrés
FEVRIER = (date(2026, 2, 1), date(2026, 2, 28))  # 20 jours ouvrés
JOURS_MOYENS = 151.67 / 7
SALAIRE = 2000.0


def _contexte(methode="horaire_reel", **kwargs):
    ctx = build_test_contexte(salaire_base=SALAIRE, duree_hebdo=kwargs.pop("duree_hebdo", 35.0), **kwargs)
    if methode:
        ctx.entreprise.setdefault("parametres_paie", {})["methode_retenue_absence"] = methode
    return ctx


def _absence(iso, type_ev="absence_non_remuneree", heures=7.0):
    return {"date_complete": iso, "type": type_ev, "heures": heures}


def _ligne(res, motif):
    return next(l for l in res["lignes_composants_brut"] if motif in str(l.get("libelle")))


def test_le_coefficient_suit_les_jours_ouvres_du_mois():
    ctx = _contexte()
    assert coefficient_horaire_reel(ctx, date(2026, 7, 7)) == pytest.approx(JOURS_MOYENS / 23)
    assert coefficient_horaire_reel(ctx, date(2026, 2, 3)) == pytest.approx(JOURS_MOYENS / 20)


def test_le_mois_long_retient_moins_que_le_taux_moyen():
    res = calculer_salaire_brut(_contexte(), [_absence("2026-07-07")], *JUILLET, [])
    taux_reel = SALAIRE / 151.67 * JOURS_MOYENS / 23
    assert _ligne(res, "Absence non rémunérée")["perte"] == pytest.approx(round(7 * taux_reel, 2), abs=0.01)


def test_le_mois_court_retient_plus_que_le_taux_moyen():
    res = calculer_salaire_brut(_contexte(), [_absence("2026-02-03")], *FEVRIER, [])
    taux_reel = SALAIRE / 151.67 * JOURS_MOYENS / 20
    assert _ligne(res, "Absence non rémunérée")["perte"] == pytest.approx(round(7 * taux_reel, 2), abs=0.01)


def test_tous_les_jours_du_mois_retiennent_le_salaire():
    jours = [date(2026, 7, j) for j in range(1, 32)]
    cal = [
        {**_absence(j.isoformat(), "arret_maladie"), "arret_type": "maladie_simple"}
        for j in jours
        if j.weekday() < 5
    ]
    res = calculer_salaire_brut(_contexte(), cal, *JUILLET, [])
    retenue = sum(float(l.get("perte") or 0) for l in res["lignes_composants_brut"] if l.get("is_arret_maladie"))
    assert retenue == pytest.approx(SALAIRE, abs=0.5)


@pytest.mark.parametrize("periode,jour", [(JUILLET, "2026-07-07"), (FEVRIER, "2026-02-03")])
def test_sans_reglage_l_absence_se_retient_au_taux_de_base(periode, jour):
    """Le taux imprimé de l'absence est celui du salaire de base, mois court ou long."""
    res = calculer_salaire_brut(_contexte(methode=None), [_absence(jour)], *periode, [])
    ligne, base = _ligne(res, "Absence non rémunérée"), _ligne(res, "Salaire de base")
    assert ligne["taux"] == base["taux"]
    assert ligne["perte"] == pytest.approx(round(7 * SALAIRE / 151.67, 2), abs=0.01)


def test_a_39_h_la_retenue_se_partage_comme_le_cabinet():
    """7,8 h : 7 h au taux de base, 0,8 h au taux des heures sup de l'horaire."""
    res = calculer_salaire_brut(
        _contexte(methode=None, duree_hebdo=39.0), [_absence("2026-07-07", heures=7.8)], *JUILLET, []
    )
    ligne, base = _ligne(res, "Absence non rémunérée"), _ligne(res, "Salaire de base")
    assert (ligne["quantite"], ligne["taux"]) == (7.0, base["taux"])


def _arrets(periode, sauf=()):
    debut, fin = periode
    jours = [date(debut.year, debut.month, j) for j in range(1, fin.day + 1)]
    return [
        {**_absence(j.isoformat(), "arret_maladie"), "arret_type": "maladie_simple"}
        for j in jours
        if j.weekday() < 5 and j.day not in sauf
    ]


@pytest.mark.parametrize("periode", [JUILLET, FEVRIER])
def test_sans_reglage_un_mois_entier_d_absence_retient_le_salaire(periode):
    res = calculer_salaire_brut(_contexte(methode=None), _arrets(periode), *periode, [], nb_jours_travail_planifies=0)
    assert res["salaire_brut_total"] == pytest.approx(0.0, abs=0.01)


def test_le_seul_jour_travaille_d_un_mois_long_est_paye():
    """Juillet, 22 jours d'absence sur 23 : au taux de base, le brut serait négatif."""
    res = calculer_salaire_brut(_contexte(methode=None), _arrets(JUILLET, sauf=(1,)), *JUILLET, [], nb_jours_travail_planifies=1)
    assert res["salaire_brut_total"] == pytest.approx(SALAIRE / 23, abs=0.5)


def test_jusqu_a_la_moitie_du_mois_le_taux_reste_celui_de_base():
    res = calculer_salaire_brut(_contexte(methode=None), _arrets(JUILLET, sauf=range(16, 32)), *JUILLET, [])
    arret = next(l for l in res["lignes_composants_brut"] if l.get("is_arret_maladie"))
    assert arret["taux"] == _ligne(res, "Salaire de base")["taux"]


def test_un_mi_temps_therapeutique_garde_l_horaire_reel():
    jour = {**_absence("2026-07-07", "arret_maladie"), "arret_type": "mi_temps_therapeutique"}
    assert coefficient_horaire_reel(_contexte(methode=None), date(2026, 7, 8), [jour]) == pytest.approx(JOURS_MOYENS / 23)


def test_le_mois_d_entree_garde_son_prorata():
    ctx = _contexte(date_entree="2026-07-10")
    res = calculer_salaire_brut(ctx, [_absence("2026-07-20")], *JUILLET, [])
    assert ctx.coefficient_horaire_reel == 1.0
    assert _ligne(res, "Absence non rémunérée")["taux"] == pytest.approx(SALAIRE / 151.67, abs=0.01)


def test_le_maintien_restitue_au_meme_taux():
    ctx = _contexte()
    calculer_salaire_brut(ctx, [_absence("2026-07-07", "arret_maladie")], *JUILLET, [])
    arret = {"date_debut": "2026-07-07", "date_fin": "2026-07-09", "maintien_base_ouvree": True}
    base = _base_des_jours(arret, ctx, *JUILLET)
    assert base.taux_horaire_base == pytest.approx(SALAIRE / 151.67 * JOURS_MOYENS / 23, abs=0.001)
