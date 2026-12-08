"""Événement familial au bulletin, avec sa période (retour d'Elsa du 08/12).

« Même si les événements familiaux sont payés, il faut qu'ils apparaissent sur le
bulletin avec la période. » Aux heures, un événement posé par « Nouveau congé »
(0 h au planning) n'apparaissait pas. Le bulletin imprime désormais une ligne par
période, en jours, suivie du maintien : le brut ne change pas.

Deux profils : un salarié aux heures (35 h, puis 39 h) et un salarié au forfait jours.
"""
from __future__ import annotations

from datetime import date

import pytest

from app.modules.payroll.application.analyzer import analyser_horaires_du_mois
from app.modules.payroll.documents.bulletin_view import construire_lignes
from app.modules.payroll.engine.calcul_brut import calculer_salaire_brut
from app.modules.payroll.engine.calcul_brut_forfait import calculer_salaire_brut_forfait
from app.modules.dsn_export.domain.evenements import suspensions_du_bulletin
from tests.unit.payroll.helpers import _weekday_calendrier, build_test_contexte

pytestmark = pytest.mark.unit

MAINTIEN = "Maintien de salaire (événement familial)"


def _absence(jour: int, quantite: float = 7.0, perte: float = 100.0, **cles) -> dict:
    return {
        "libelle": f"Absence événement familial du {jour:02d}/11/26",
        "quantite": quantite, "taux": perte / quantite, "gain": None, "perte": perte, **cles,
    }


def _bulletin(absences: list[dict], *, forfait: bool = False, suite: tuple = ()) -> dict:
    total = round(sum(a["perte"] for a in absences), 2)
    return {
        "salaire_brut": 2400.0,
        **({"forfait_jours_annuel": 216} if forfait else {}),
        "calcul_du_brut": [
            {"libelle": "Salaire de base", "quantite": 151.67, "taux": 15.8, "gain": 2400.0, "perte": None},
            *suite,
            {"libelle": MAINTIEN, "quantite": None, "taux": None, "gain": total, "perte": None},
        ],
        "details_absences": absences,
    }


def _imprimees(bulletin: dict) -> list[tuple]:
    lignes = construire_lignes(bulletin)
    fin = next(i for i, l in enumerate(lignes) if l["libelle"] == "SALAIRE BRUT")
    return [(l["libelle"], l["base"], l["montant_salarial"]) for l in lignes[:fin]]


# --------------------------------------------------------------- impression


@pytest.mark.parametrize("forfait, quantite", [(False, 7.0), (True, 1.0)])
def test_une_ligne_par_periode_en_jours_puis_le_maintien(forfait, quantite):
    bulletin = _bulletin([_absence(16, quantite), _absence(17, quantite)], forfait=forfait)
    assert _imprimees(bulletin) == [
        ("Salaire de base", 151.67, 2400.0),
        ("Absence événement familial du 16/11/26 au 17/11/26", 2.0, -200.0),
        (MAINTIEN, None, 200.0),
    ]


def test_un_seul_jour_et_deux_periodes():
    """Le week-end des 21 et 22 ne coupe pas ; le 18 travaillé, si."""
    bulletin = _bulletin([_absence(j) for j in (17, 20, 23)])
    assert [l for l, _, _ in _imprimees(bulletin)][1:] == [
        "Absence événement familial du 17/11/26",
        "Absence événement familial du 20/11/26 au 23/11/26",
        MAINTIEN,
    ]


def test_les_heures_sup_du_contrat_restent_avec_leur_absence():
    hs = {
        "libelle": "Heures sup. du contrat non faites (événement familial)",
        "quantite": 1.6, "taux": 19.75, "gain": None, "perte": 31.6,
    }
    autre = {"libelle": "Absence injustifiée du 05/11/26 (base)", "quantite": 7.0, "taux": 15.8, "gain": None, "perte": 110.6}
    bulletin = _bulletin([_absence(16), autre, _absence(17)], suite=(hs,))
    assert [l for l, _, _ in _imprimees(bulletin)][1:] == [
        "Absence injustifiée du 05/11/26 (base)",
        "Absence événement familial du 16/11/26 au 17/11/26",
        hs["libelle"],
        MAINTIEN,
    ]


def test_une_ligne_corrigee_a_la_main_garde_la_sienne():
    bulletin = _bulletin([_absence(16), _absence(17, perte=80.0, correction={"motif": "essai"})])
    lignes = [(l, m) for l, _, m in _imprimees(bulletin)]
    assert ("Absence événement familial du 16/11/26", -100.0) in lignes
    assert any(l.startswith("Absence événement familial du 17/11/26") and m == -80.0 for l, m in lignes)


def test_le_bulletin_enregistre_ne_change_pas():
    """Corrections et DSN lisent les lignes du calcul : elles restent une par jour."""
    bulletin = _bulletin([_absence(16), _absence(17)])
    construire_lignes(bulletin)
    assert [a["libelle"] for a in bulletin["details_absences"]] == [
        "Absence événement familial du 16/11/26", "Absence événement familial du 17/11/26",
    ]
    assert len(bulletin["calcul_du_brut"]) == 2
    assert len(suspensions_du_bulletin(bulletin)) == 2


# ------------------------------------------------------------------- heures


def _semaine(heures_prevues) -> list[dict]:
    prevu = [
        {"annee": 2026, "mois": 11, "jour": j, "type": "travail", "heures_prevues": 7.0}
        for j in range(16, 21)
    ]
    for j in prevu[1:3]:
        j.update(type="evenement_familial", heures_prevues=heures_prevues, origine="absence")
    return prevu


@pytest.mark.parametrize("heures_prevues", [0, 7.0])
def test_aux_heures_le_jour_pose_par_nouveau_conge_atteint_le_bulletin(heures_prevues):
    reel = [{"annee": 2026, "mois": 11, "jour": j, "heures_faites": 7.0} for j in (16, 19, 20)]
    evenements = analyser_horaires_du_mois(_semaine(heures_prevues), reel, 35.0, 2026, 11, "test")
    assert [e["jour"] for e in evenements if e["type"] == "evenement_familial"] == [17, 18]


@pytest.mark.parametrize(("duree", "salaire"), [(24.0, 1290.0), (35.0, 2400.0), (39.0, 2650.0)])
def test_aux_heures_le_brut_ne_change_pas(duree, salaire):
    def brut(jours_familiaux):
        ctx = build_test_contexte(salaire_base=salaire, duree_hebdo=duree)
        ctx.year = 2026
        calendrier = [
            {**j, "type": "travail_base"}
            for j in _weekday_calendrier(2026, 11, heures=duree / 5)
            if j["date_complete"] not in jours_familiaux
        ]
        calendrier += [{"date_complete": j, "type": "evenement_familial", "heures": 0.0} for j in jours_familiaux]
        return calculer_salaire_brut(ctx, calendrier, date(2026, 11, 1), date(2026, 11, 30))

    avec, sans = brut({"2026-11-17", "2026-11-18"}), brut(set())
    assert avec["salaire_brut_total"] == sans["salaire_brut_total"]
    libelles = [l["libelle"] for l in avec["lignes_composants_brut"]]
    assert sum(l.startswith("Absence événement familial du") for l in libelles) == 2
    assert MAINTIEN in libelles


# ------------------------------------------------------------------- forfait


@pytest.mark.parametrize("heures", [0.0, 1.0])
def test_au_forfait_le_jour_garde_sa_ligne_meme_present_au_calendrier(heures):
    ctx = build_test_contexte(statut="Cadre", salaire_base=4166.66)
    ctx.year = 2026
    jour = {"date_complete": "2026-11-16", "type": "evenement_familial"}
    resultat = calculer_salaire_brut_forfait(
        ctx,
        calendrier_saisie=[{**jour, "heures": heures}],
        date_debut_periode=date(2026, 11, 1),
        date_fin_periode=date(2026, 11, 30),
        primes_saisies=[],
        jours_payes_presentes=[jour],
    )
    libelles = [l["libelle"] for l in resultat["lignes_composants_brut"]]
    assert libelles.count("Absence événement familial du 16/11/26") == 1
    assert MAINTIEN in libelles
    assert resultat["salaire_brut_total"] == pytest.approx(4166.66)
