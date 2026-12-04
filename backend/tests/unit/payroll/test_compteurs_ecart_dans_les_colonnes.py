"""CP-TAB (M7, retour d'Elsa du 03/12) : le tableau des compteurs du bulletin se lit.

Les jours pris chez l'ancien logiciel avant la reprise sont rangés dans un ajustement
d'ouverture négatif : le tableau imprimait « pris 0 » avec un solde juste (MAJI, octobre :
CP N-1 acquis 25, pris 0, solde 0). Désormais l'ajustement négatif s'imprime dans « pris »,
le positif dans « acquis », pour que acquis − pris = solde, comme chez Quadra ; même chose pour
la colonne « Récup. (h) », dont le solde repris s'imprimait seul. Aucun solde ne change, la
mention « dont ajustement » reste retirée.

Le tableau est commun aux deux générateurs (`payslip_run_heures` et `payslip_run_forfait`
rendent tous deux `construire_vue_bulletin`) : un profil aux heures et un au forfait jours.
"""

from __future__ import annotations

import pytest

from app.modules.absences.domain.rules import poser_les_ajustements_des_compteurs
from app.modules.payroll.documents.bulletin_view import (
    construire_compteurs,
    construire_vue_bulletin,
)

pytestmark = pytest.mark.unit


def _colonnes(solde_conges: dict, en_tete: dict | None = None) -> dict[str, tuple[float, float, float]]:
    vue = construire_compteurs({"en_tete": en_tete or {}, "pied_de_page": {"solde_conges": solde_conges}})
    return {c["titre"]: (c["acquis"], c["pris"], c["solde"]) for c in vue["colonnes"]}


def test_heures_jours_pris_avant_la_reprise_dans_pris_et_solde_repris_de_recup_dans_acquis():
    """Profil aux heures (comme D.BO en novembre) : CP N-1 25 / 0 / 0 avec un ajustement de − 25,
    et 1 h de récupération reprise de l'ancien logiciel, sans mouvement de l'année."""
    soldes = poser_les_ajustements_des_compteurs(
        {
            "conges_payes_periode_precedente": {"acquis": 25.0, "pris": 0.0, "solde": 0.0},
            "conges_payes": {"acquis": 4.16, "pris": 1.0, "solde": 3.16},
            "recuperation": {"acquis": 0.0, "pris": 0.0, "solde": 1.0, "acquis_annee": 0.0, "pris_annee": 0.0},
        }
    )
    colonnes = _colonnes(soldes)

    assert colonnes["CP N-1"] == (25.0, 25.0, 0.0)
    assert colonnes["CP N"] == (4.16, 1.0, 3.16)
    assert colonnes["Récup. (h)"] == (1.0, 0.0, 1.0)


def test_forfait_jours_ajustement_positif_dans_acquis():
    """Profil au forfait jours (cadre de MAJI) : un recalage qui ajoute 15 j au solde N-1."""
    soldes = poser_les_ajustements_des_compteurs(
        {
            "conges_payes_periode_precedente": {"acquis": 25.0, "pris": 12.0, "solde": 28.0},
            "conges_payes": {"acquis": 20.0, "pris": 1.0, "solde": 19.5},
        }
    )
    colonnes = _colonnes(soldes, en_tete={"salarie": {"statut": "Cadre", "forfait_jours": True}})

    assert colonnes["CP N-1"] == (40.0, 12.0, 28.0)
    # 20 − 1 = 19 pour un solde de 19,5 : 0,5 j d'écart, imprimé en acquis.
    assert colonnes["CP N"] == (20.5, 1.0, 19.5)
    for acquis, pris, solde in colonnes.values():
        assert round(acquis - pris, 2) == solde


def test_un_depassement_n_est_pas_range_dans_pris():
    """Congé posé au-delà du solde : solde imprimé 0, le dépassement a sa propre alerte."""
    soldes = poser_les_ajustements_des_compteurs(
        {"conges_payes": {"acquis": 5.0, "pris": 7.0, "solde": 0.0, "depassement": 2.0}}
    )
    assert _colonnes(soldes)["CP N"] == (5.0, 7.0, 0.0)


def test_recuperation_de_l_annee_avec_report_negatif():
    """Récupération : 6 h acquises, 2 h prises cette année, solde 1 h (3 h dues d'avant reprises
    en moins) : l'écart de − 3 h passe dans « pris »."""
    colonnes = _colonnes(
        {"recuperation": {"acquis_annee": 6.0, "pris_annee": 2.0, "solde": 1.0, "acquis": 0.0, "pris": 0.0}}
    )
    assert colonnes["Récup. (h)"] == (6.0, 5.0, 1.0)


def test_aucun_solde_ne_change_et_pas_de_mention():
    solde_conges = {
        "conges_payes_periode_precedente": {"acquis": 11.0, "pris": 0.0, "solde": 0.0, "ajustement": -11.0},
        "conges_payes": {"acquis": 2.08, "pris": 0.0, "solde": 2.08},
    }
    vue = construire_vue_bulletin({"en_tete": {}, "pied_de_page": {"solde_conges": solde_conges}})
    compteurs = vue["compteurs"]
    assert [c["solde"] for c in compteurs["colonnes"]] == [0.0, 2.08]
    assert compteurs["colonnes"][0]["pris"] == 11.0
    assert not any("ajustement" in note for note in compteurs["notes"])
    # Les données du bulletin ne bougent pas : seul l'imprimé range l'écart.
    assert solde_conges["conges_payes_periode_precedente"] == {
        "acquis": 11.0, "pris": 0.0, "solde": 0.0, "ajustement": -11.0
    }


def test_un_ecart_d_arrondi_reste_dans_acquis():
    """12,41 acquis pour un solde de 12,40 (arrondi de l'acquisition) : jamais « 0,01 pris »."""
    soldes = poser_les_ajustements_des_compteurs(
        {"conges_payes": {"acquis": 12.41, "pris": 0.0, "solde": 12.4}}
    )
    assert _colonnes(soldes)["CP N"] == (12.4, 0.0, 12.4)
