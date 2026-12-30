"""Retour du 28/12/2026 : chaque jour d'absence payé (RTT, récupération, repos, JTC) est au
bulletin, avec sa date et sa nature, sans rien changer au brut ni au net."""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.payroll.documents.absences_payees import (
    CLE_ABSENCES_PAYEES,
    absences_payees_du_mois,
    libelle_de_l_absence,
    lire_absences_payees,
)
from app.modules.payroll.documents.bulletin_view import construire_vue_bulletin
from tests.unit.payroll.profils_salaries import DEUX_GENERATEURS, banc, fiche  # noqa: F401

pytestmark = pytest.mark.unit


def _jour(jour, type_jour, mois=10, **plus):
    return {"annee": 2026, "mois": mois, "jour": jour, "type": type_jour, **plus}


def _libelles(prevus, demandes=()):
    return [libelle_de_l_absence(a) for a in absences_payees_du_mois(prevus, demandes, 2026, 10)]


def test_un_jour_par_ligne_avec_sa_date_et_sa_nature():
    assert _libelles([
        _jour(27, "rtt", demi_journee="matin", quotite_absence=0.5),
        _jour(26, "rtt"),
        _jour(28, "travail"),
        _jour(2, "rtt", mois=11),
    ]) == ["RTT 26/10", "RTT 27/10 (matin, 0,5 jour)"]


def test_les_absences_qui_ont_deja_leurs_lignes_ne_sont_pas_redites():
    assert _libelles([
        _jour(5, "conges_payes", source_absence="conge_paye"),
        _jour(6, "conges_payes"),
        _jour(7, "arret_maladie"),
        _jour(8, "absence_non_remuneree"),
        _jour(9, "evenement_familial"),
        _jour(12, "ferie"),
    ]) == []


def test_recuperation_repos_conge_et_demandes_hors_calendrier():
    demandes = [
        {"type": "repos_compensateur", "selected_days": ["2026-10-13"]},
        {"type": "jtc", "selected_days": ["2026-10-15", "2026-11-02"], "demi_journees": {"2026-10-15": "apres_midi"}},
        {"type": "repos_senior", "selected_days": ["2026-10-16"]},
        {"type": "recuperation_modulation", "selected_days": ["2026-10-28"], "heures_par_jour": {"2026-10-28": 2.5}},
    ]
    assert _libelles([
        _jour(12, "conges_payes", source_absence="recuperation_modulation"),
        _jour(13, "conge"),
        _jour(14, "conge"),
        _jour(28, "travail"),
    ], demandes) == [
        "Récupération 12/10",
        "Repos compensateur 13/10",
        "Congé 14/10",
        "JTC 15/10 (après-midi, 0,5 jour)",
        "Repos senior 16/10",
        "Récupération 28/10 (2,5 h)",
    ]


def test_un_jour_hors_du_contrat_n_est_pas_dit():
    """Entrée le 6, sortie le 26 : le RTT du 5 et celui du 27 ne sont pas payés par ce contrat."""
    prevus = [_jour(j, "rtt") for j in (5, 6, 26, 27)]
    lues = lire_absences_payees(
        None, "e1", prevus, [], 2026, 10, contrat=(date(2026, 10, 6), date(2026, 10, 26))
    )
    assert [a["date"] for a in lues] == ["2026-10-06", "2026-10-26"]
    assert len(lire_absences_payees(None, "e1", prevus, [], 2026, 10)) == 4


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_un_jtc_d_apres_la_sortie_n_est_pas_au_bulletin(banc, profil):  # noqa: F811
    absences = [{
        "id": "jtc-1", "employee_id": fiche(profil)["id"], "type": "jtc", "status": "validated",
        "selected_days": ["2026-10-27"],
    }]
    assert CLE_ABSENCES_PAYEES not in banc.generer(
        profil, absences=absences, fiche_en_plus={"contract_end_date": "2026-10-15"}
    )


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_au_bulletin_des_deux_generateurs_sans_changer_les_montants(banc, profil):  # noqa: F811
    sans = banc.generer(profil)
    avec = banc.generer(profil, absences=[{
        "id": "jtc-1", "employee_id": fiche(profil)["id"], "type": "jtc", "status": "validated",
        "selected_days": ["2026-10-27"], "demi_journees": {"2026-10-27": "matin"},
    }])
    assert CLE_ABSENCES_PAYEES not in sans
    assert avec[CLE_ABSENCES_PAYEES] == [
        {"date": "2026-10-27", "nature": "JTC", "jours": 0.5, "demi_journee": "matin"}
    ]
    for cle in ("salaire_brut", "net_a_payer", "calcul_du_brut", "details_absences"):
        assert avec.get(cle) == sans.get(cle)
    lignes = [l["libelle"] for l in construire_vue_bulletin(avec)["lignes"]]
    assert lignes.index("JTC 27/10 (matin, 0,5 jour)") < lignes.index("SALAIRE BRUT")


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_un_rtt_du_planning_est_dit_au_bulletin(banc, profil):  # noqa: F811
    donnees = banc.generer(profil, jours={26: "rtt"})
    lignes = [l["libelle"] for l in construire_vue_bulletin(donnees)["lignes"]]
    assert "RTT 26/10" in lignes
    assert donnees["salaire_brut"] == banc.generer(profil)["salaire_brut"]
