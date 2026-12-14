"""Plafonds d'IJ des arrêts de 2027 : déduits de la loi, sans palier posé en base.

La synchro des taux garde les paliers du barème `ij_plafonds` sans en créer. En
janvier 2027, le dernier (01/11/2026) plafonnait donc un accident du travail de
2027 à 65,17 €, sur le plafond annuel de 2026.

- AT/MP : 0,226 % du plafond annuel de l'année de l'accident (R433-2, décret
  n° 2026-909), à 60 % puis 80 % (R433-1, R433-3). Le décret ne fixe ni montant ni
  arrondi (texte rouvert le 14/12/2026 : JORFTEXT000054930447).
- Maladie : la moitié de 1,4 Smic du mois d'avant (R323-4). Ameli, ouvert le
  14/12/2026 : « 43,67 € bruts pour les arrêts de travail prescrits à compter de
  janvier 2027 », « 42,97 € […] en décembre 2026 ».
- Maternité, paternité, adoption : le plafond mensuel du mois d'avant (R331-5).
"""

from __future__ import annotations

import calendar
from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.payroll.engine.maintien_salaire_service import (
    calculer_maintien,
    plafonds_ij_deduits,
)

pytestmark = pytest.mark.unit

#: Les barèmes actifs en base au 14/12/2026 : rien de 2027.
PSS = {"annuel": 48060, "mensuel": 4005}
SMIC = {
    "annee": 2026,
    "historique": [
        {"date_debut": "2026-01-01", "cas_general": 12.02},
        {"date_debut": "2026-06-01", "cas_general": 12.31},
        {"date_debut": "2026-12-01", "cas_general": 12.51},
    ],
    "cas_general": 12.51,
    "smic_horaire_brut": 12.51,
}
AVANT_DECRET = {"maladie": 42.97, "maternite_paternite": 104.02, "at_mp": 240.49, "at_mp_majoree": 320.66}
DECRET = {"maladie": 42.97, "maternite_paternite": 104.02, "at_mp": 65.17, "at_mp_majoree": 86.89}
IJ = {
    **AVANT_DECRET,
    "historique": [
        {"date_debut": "2026-01-01", **AVANT_DECRET},
        {"date_debut": "2026-11-01", **DECRET},
    ],
}


def _ctx(*, salaire=5000.0, pss=PSS, smic=SMIC) -> SimpleNamespace:
    return SimpleNamespace(
        salaire_base_mensuel=salaire,
        statut_salarie="Non-Cadre",
        baremes={"pss": pss, "smic": smic, "ij_plafonds": IJ},
        contrat={"contrat": {"date_entree": "2020-01-06", "statut": "Non-Cadre"}},
    )


def _ijss(arret_type: str, debut: str, fin: str, mois: tuple[int, int], ctx=None, **extra) -> dict:
    annee, m = mois
    return calculer_maintien(
        {
            "arret_type": arret_type, "date_debut": debut, "date_fin": fin,
            "subrogation_active": False, "nombre_enfants": 0, "salaire_periode_reelle": 0.0,
            **extra,
        },
        ctx or _ctx(),
        {"apply_legal_maintenance": True, "min_seniority_months": 12},
        date(annee, m, 1),
        date(annee, m, calendar.monthrange(annee, m)[1]),
    )["ijss"]


# --- La même déduction redonne les montants publiés ----------------------------------------


def test_la_deduction_redonne_les_montants_publies_de_2026():
    # Ameli, « Montants maximum des IJ […] à compter du 1er novembre 2026 ».
    assert plafonds_ij_deduits(_ctx(), date(2026, 11, 15)) == DECRET
    assert plafonds_ij_deduits(_ctx(), date(2026, 10, 15)) == AVANT_DECRET


def test_les_montants_de_janvier_2027():
    deduits = plafonds_ij_deduits(_ctx(), date(2027, 1, 4))
    assert deduits["maladie"] == 43.67  # publié
    assert deduits["at_mp"] == round(48900 * 0.00226 * 0.6, 2) == 66.31
    assert deduits["at_mp_majoree"] == round(48900 * 0.00226 * 0.8, 2) == 88.41
    # Plafond mensuel en vigueur le 31/12/2026 : encore celui de 2026 (R331-5).
    assert deduits["maternite_paternite"] == 104.02
    assert plafonds_ij_deduits(_ctx(), date(2027, 2, 1))["maternite_paternite"] == 105.84


def test_une_donnee_absente_ne_donne_pas_de_montant():
    assert "maladie" not in plafonds_ij_deduits(_ctx(smic={}), date(2027, 1, 4))
    inconnue = plafonds_ij_deduits(_ctx(pss={}, smic={}), date(2030, 5, 4))
    assert inconnue == {}


# --- Au bulletin -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "pss", [PSS, {"annuel": 48900, "mensuel": 4075}], ids=["base_2026", "base_2027"]
)
def test_un_accident_de_2027_suit_le_plafond_annuel_de_2027(pss):
    janvier = _ijss("accident_travail", "2027-01-04", "2027-02-28", (2027, 1), _ctx(pss=pss))
    assert janvier["base_plafonnee"] == pytest.approx(48900 * 0.00226, abs=0.0001)
    assert round(janvier["ijss_journaliere"], 2) == 66.31
    mars = _ijss("accident_travail", "2027-01-04", "2027-03-31", (2027, 3), _ctx(pss=pss))
    assert round(mars["ijss_journaliere"], 2) == 88.41


@pytest.mark.parametrize(
    "pss", [PSS, {"annuel": 48900, "mensuel": 4075}], ids=["base_2026", "base_2027"]
)
def test_un_accident_de_decembre_2026_garde_son_plafond_en_janvier(pss):
    ijss = _ijss("accident_travail", "2026-12-28", "2027-01-20", (2027, 1), _ctx(pss=pss))
    assert ijss["base_plafonnee"] == pytest.approx(48060 * 0.00226, abs=0.0001)
    assert round(ijss["ijss_journaliere"], 2) == 65.17
    # Arrêt prescrit en janvier, accident de décembre saisi : la date de l'accident.
    ijss = _ijss(
        "accident_travail", "2027-01-04", "2027-01-20", (2027, 1), _ctx(pss=pss),
        date_accident="2026-12-30",
    )
    assert round(ijss["ijss_journaliere"], 2) == 65.17


def test_un_accident_d_octobre_2026_garde_l_ancien_taux_en_2027():
    ctx = _ctx(salaire=14000.0, pss={"annuel": 48900, "mensuel": 4075})
    ijss = _ijss("accident_travail", "2026-10-20", "2027-01-31", (2027, 1), ctx)
    assert ijss["base_plafonnee"] == pytest.approx(48060 * 0.00834, abs=0.0001)
    assert round(ijss["ijss_journaliere"], 2) == 320.66


def test_la_maladie_suit_le_montant_publie():
    assert round(
        _ijss("maladie_simple", "2026-12-10", "2026-12-31", (2026, 12))["ijss_journaliere"], 2
    ) == 42.97
    # Arrêt de décembre qui se poursuit : il garde le montant de décembre.
    assert round(
        _ijss("maladie_simple", "2026-12-10", "2027-01-31", (2027, 1))["ijss_journaliere"], 2
    ) == 42.97
    janvier = _ijss("maladie_simple", "2027-01-04", "2027-01-31", (2027, 1))
    assert janvier["base_plafonnee"] == pytest.approx(2656.29 * 3 / 91.25, abs=0.0001)
    # 43,665 € par jour avant arrondi : le montant publié, au demi-centime.
    assert janvier["ijss_journaliere"] == pytest.approx(43.67, abs=0.006)


def test_une_hausse_du_smic_en_2027_suit_sans_palier_d_ij():
    smic = {**SMIC, "historique": [*SMIC["historique"], {"date_debut": "2027-06-01", "cas_general": 13.0}]}
    ctx = _ctx(smic=smic)
    attendu = round(1.4 * 13.0 * 35 * 52 / 12 * 3 / 91.25 * 0.5, 2)
    assert round(
        _ijss("maladie_simple", "2027-07-05", "2027-07-31", (2027, 7), ctx)["ijss_journaliere"], 2
    ) == attendu


def test_sans_bareme_du_smic_la_maladie_garde_le_palier_de_la_base():
    ijss = _ijss("maladie_simple", "2027-01-04", "2027-01-31", (2027, 1), _ctx(smic={}))
    assert round(ijss["ijss_journaliere"], 2) == 42.97


def test_la_maternite_suit_le_plafond_du_mois_d_avant():
    bruts = {"salaires_bruts_reference": [5000.0, 5000.0, 5000.0]}
    janvier = _ijss("maternite", "2027-01-04", "2027-04-30", (2027, 1), **bruts)
    assert round(janvier["ijss_journaliere"], 2) == 104.02
    fevrier = _ijss("maternite", "2027-02-01", "2027-05-30", (2027, 2), **bruts)
    assert round(fevrier["ijss_journaliere"], 2) == 105.84
