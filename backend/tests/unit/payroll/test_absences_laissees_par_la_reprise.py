"""Premier mois calculé après une reprise : l'absence non payée que l'ancien logiciel
n'a pas retenue passe sur le bulletin de Martine.

Quadra arrêtait lui aussi ses absences vers le 20 : celle du 29/09/2026 est sur son
bulletin d'octobre (LEWIS, « Abs. Abs injustifiée 290926 », 7 h, 105,00 €). Martine
l'écartait, comme toute absence datée jusqu'à la bascule.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.payroll.application.arrets_reportes import jours_d_absence_du_bulletin_repris
from app.modules.payroll.documents.payslip_run_forfait import absences_hors_reprise
from app.modules.payroll.engine.calcul_brut import (
    _jours_repousses_non_retenus,
    calculer_salaire_brut,
)
from app.shared.domain.absences_de_la_reprise import absence_laissee_par_la_reprise
from app.shared.domain.conge_parental import CLE_MOTIF_ABSENCE, SOUS_TYPE_CONGE_PARENTAL

from .helpers import build_test_contexte

pytestmark = pytest.mark.unit

FIN = date(2026, 9, 30)


def _ev(jour, mois, type_ev, heures=7.0):
    return {"annee": 2026, "mois": mois, "jour": jour, "date_complete": f"2026-{mois:02d}-{jour:02d}",
            "type": type_ev, "heures": heures}


def _repris(*lignes):
    return {"existe": True, "fin_variables": None, "mois_entier": False,
            "jours_retenus": jours_d_absence_du_bulletin_repris(
                [{"libelle": l, "perte": 100.0} for l in lignes], 2026, 9)}


def _absences(bulletin_precedent, calendrier):
    ctx = build_test_contexte(duree_hebdo=35.0)
    ctx.fin_de_la_reprise = FIN
    ctx.bulletin_precedent = bulletin_precedent
    resultat = calculer_salaire_brut(
        ctx, calendrier, date(2026, 10, 1), date(2026, 10, 31), [],
        date_debut_variables=date(2026, 9, 21), date_fin_variables=date(2026, 10, 25),
    )
    return [l for l in resultat["lignes_composants_brut"] if str(l.get("libelle")).startswith("Absence")]


def test_l_absence_non_payee_laissee_par_quadra_est_retenue():
    lignes = _absences(_repris("Act. partiel. 250926", "Abs. Abs aut nonpayé 150926"),
                       [_ev(29, 9, "absence_non_remuneree")])
    assert [l["libelle"] for l in lignes] == ["Absence non rémunérée du 29/09/26"]
    assert lignes[0]["quantite"] == pytest.approx(7.0)


@pytest.mark.parametrize("libelle", ["Abs. Abs injusti 240926-300926", "Abs. Congés s.so 010926-300926",
                                     "Abs. Abs injustifiée 290926"])
def test_celle_que_le_bulletin_repris_retient_ne_revient_pas(libelle):
    assert _absences(_repris(libelle), [_ev(29, 9, "absence_non_remuneree")]) == []


def test_bulletin_repris_absent_ou_illisible_rien_n_est_repris():
    jour = [_ev(29, 9, "absence_non_remuneree")]
    assert _absences(None, jour) == []
    assert _absences({"existe": False, "fin_variables": None, "mois_entier": False}, jour) == []
    assert jours_d_absence_du_bulletin_repris([{"libelle": "Abs. Abs injustifiée", "perte": 50.0}], 2026, 9) is None
    assert _absences(_repris("Abs. Abs injustifiée"), jour) == []


@pytest.mark.parametrize("type_ev", ["absence_injustifiee_base", "conges_payes", "evenement_familial"])
def test_ecart_de_pointage_et_conge_restent_a_l_ancien_logiciel(type_ev):
    assert not absence_laissee_par_la_reprise(_ev(29, 9, type_ev), date(2026, 9, 29), _repris())


def test_le_conge_parental_suit_le_mois_civil():
    jour = {**_ev(29, 9, "absence_non_remuneree"), CLE_MOTIF_ABSENCE: SOUS_TYPE_CONGE_PARENTAL}
    assert not absence_laissee_par_la_reprise(jour, date(2026, 9, 29), _repris())


def test_mois_entierement_absent_les_jours_laisses_ne_sont_pas_dits_retenus():
    assert _jours_repousses_non_retenus(_repris(), [date(2026, 9, 29)], [], date(2026, 10, 1))
    assert not _jours_repousses_non_retenus(
        _repris("Abs. Abs injustifiée 290926"), [date(2026, 9, 29)], [], date(2026, 10, 1))


def test_au_forfait_jours_meme_regle():
    periode = [_ev(22, 9, "absence_non_remuneree", 1), _ev(23, 9, "conges_payes", 1), _ev(2, 10, "travail_base", 1)]
    garde = [e["date_complete"] for e in absences_hors_reprise(periode, FIN, _repris())]
    assert garde == ["2026-09-22", "2026-10-02"]
    assert [e["date_complete"] for e in absences_hors_reprise(periode, FIN)] == ["2026-10-02"]
    assert [e["date_complete"] for e in absences_hors_reprise(
        periode, FIN, _repris("Abs. Abs injustifiée 220926"))] == ["2026-10-02"]
