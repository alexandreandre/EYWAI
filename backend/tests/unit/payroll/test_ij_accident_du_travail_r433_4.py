"""IJ d'accident du travail estimées comme la caisse (retour d'Elsa du 09/12/2026).

Règle (fiche service-public F175, vérifiée au 01/11/2026, copie dans
data/_sources/maintien/sp-F175.txt ; CSS L433-1 et R433-4) :
- salaire journalier de référence = brut perçu le mois précédant le début de
  l'arrêt ÷ 30,42 ;
- « le jour où se produit l'accident est intégralement payé par votre
  employeur » ; les IJ sont versées « à partir du 1er jour qui suit l'arrêt du
  travail », rechute comprise ;
- l'IJ ne dépasse pas le gain journalier net, salaire journalier moins 21 %.

Martine estimait sur le salaire de base du contrat et dès le jour de
l'accident : L.C. (Cartol, AT du 14 au 23/10/2026), maintien 237,64 € au lieu
de 224,07 €.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.payroll.engine.maintien_salaire_service import calculer_maintien

pytestmark = pytest.mark.unit

OCTOBRE = (date(2026, 10, 1), date(2026, 10, 31))


def _ctx(salaire_base: float) -> SimpleNamespace:
    return SimpleNamespace(
        salaire_base_mensuel=salaire_base,
        statut_salarie="Non-Cadre",
        baremes={
            "pss": {"annuel": 48060.0},
            "ij_plafonds": {"maladie": 42.97, "maternite_paternite": 104.02,
                            "at_mp": 240.49, "at_mp_majoree": 320.66},
        },
        contrat={"contrat": {"date_entree": "2020-01-06", "statut": "Non-Cadre"}},
    )


def _arret(debut: str, fin: str, **extra) -> dict:
    return {
        "arret_type": "accident_travail",
        "date_debut": debut,
        "date_fin": fin,
        "subrogation_active": False,
        "nombre_enfants": 0,
        "salaire_periode_reelle": 0.0,
        **extra,
    }


def _ij(arret: dict, salaire_base: float = 1867.06, periode=OCTOBRE) -> dict:
    return calculer_maintien(
        arret, _ctx(salaire_base), {"apply_legal_maintenance": True, "min_seniority_months": 12},
        *periode,
    )["ijss"]


def test_le_salaire_de_reference_est_le_brut_du_mois_d_avant():
    # Bruts de juillet, août, septembre : septembre (2 138,34) fait la base.
    ij = _ij(_arret("2026-10-14", "2026-10-23", salaires_bruts_reference=[1900.0, 2010.5, 2138.34]))
    assert ij["salaire_journalier_base"] == pytest.approx(2138.34 / 30.42, abs=0.0001)
    # IJ du 15 au 23/10 : 9 jours à 60 %, 42,18 € par jour.
    assert ij["nb_jours_indemnises"] == 9
    assert ij["ijss_journaliere"] == pytest.approx(42.18, abs=0.005)
    assert ij["ijss_theorique"] == pytest.approx(379.59, abs=0.01)


def test_sans_bulletin_le_mois_d_avant_le_salaire_de_base_reste_l_estimation():
    for bruts in (None, [1900.0, 2010.5, None], []):
        extra = {} if bruts is None else {"salaires_bruts_reference": bruts}
        ij = _ij(_arret("2026-10-14", "2026-10-23", **extra))
        assert ij["salaire_journalier_base"] == pytest.approx(1867.06 / 30.42, abs=0.0001)


def test_le_jour_de_l_accident_n_a_pas_d_ij():
    # Date de l'accident saisie, ou non saisie : l'arrêt part du jour de l'accident.
    for extra in ({"date_accident": "2026-10-14"}, {}):
        assert _ij(_arret("2026-10-14", "2026-10-23", **extra))["nb_jours_indemnises"] == 9


def test_un_arret_qui_commence_le_lendemain_de_l_accident_est_indemnise_des_son_debut():
    ij = _ij(_arret("2026-10-15", "2026-10-23", date_accident="2026-10-14"))
    assert ij["nb_jours_indemnises"] == 9


def test_une_prolongation_est_indemnisee_des_son_premier_jour():
    ij = _ij(_arret("2026-10-24", "2026-10-31", jours_deja_en_arret=10,
                    date_debut_chaine="2026-10-14"))
    assert ij["nb_jours_indemnises"] == 8


def test_au_29e_jour_l_ij_ne_depasse_pas_le_gain_journalier_net():
    # Accident le 01/09 : au 29e jour, 80 % du salaire journalier dépasse le gain
    # journalier net (79 %) ; octobre entier au-delà.
    ij = _ij(_arret("2026-09-01", "2026-10-31", salaires_bruts_reference=[2000.0, 2000.0, 2000.0]))
    assert ij["ijss_journaliere"] == pytest.approx(0.79 * 2000.0 / 30.42, abs=0.0001)


def test_la_maladie_n_est_pas_touchee():
    arret = {**_arret("2026-10-14", "2026-10-23"), "arret_type": "maladie_simple"}
    ij = _ij(arret)
    # Carence de 3 jours de la caisse : IJ du 17 au 23/10.
    assert ij["nb_jours_indemnises"] == 7


def test_la_tranche_affichee_dit_l_anciennete_quand_l_accident_ouvre_la_premiere():
    from app.modules.payroll.domain.baremes_maintien import METALLURGIE
    from app.modules.payroll.domain.paliers_affiches import detail_du_bareme

    premiere = METALLURGIE.non_cadres.tranches[0]
    sept_mois = SimpleNamespace(tranche=premiere, mois_anciennete=7)
    assert detail_du_bareme(METALLURGIE, False, sept_mois) == (
        "Métallurgie (IDCC 3248), non-cadres, 7 mois d'ancienneté : "
        "droits de la tranche 1 an à moins de 5 ans"
    )
    deux_ans = SimpleNamespace(tranche=premiere, mois_anciennete=24)
    assert detail_du_bareme(METALLURGIE, False, deux_ans) == (
        "Métallurgie (IDCC 3248), non-cadres, 1 an à moins de 5 ans"
    )
