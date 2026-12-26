"""Les indemnités complémentaires de prévoyance rendent le SMIC d'un mois d'arrêt.

Le SMIC d'un mois d'arrêt est corrigé du rapport entre la rémunération due au
titre du mois et celle d'un mois de présence (CSS D241-7, IV, 5e alinéa). Dès que
l'employeur finance la prévoyance, ses indemnités complémentaires entrent dans la
première, même versées par l'organisme (BOSS, allègements généraux, mise à jour du
1er juillet 2024). Quadra les compte (Cartol, janvier à avril 2026 : 28,09 h de
SMIC retenues pour 391,82 € de prévoyance). Martine ne les comptait pas : en
octobre 2026, une salariée en arrêt tout le mois, payée 1 390,04 € de prévoyance
(part soumise), remboursait les 107,52 € de réduction de l'année au lieu d'en
recevoir 389,08 €. L'expert-comptable relevait 492 € d'écart patronal.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.modules.payroll.documents.payslip_run_forfait import heures_reduction_du_mois
from app.modules.payroll.engine.calcul_reduction_generale import (
    CODE_ALERTE_IJ_PREVOYANCE_PRIME_LIBRE,
    PRIME_IJ_PREVOYANCE,
    calculer_coefficient_rgdu,
    ij_complementaires_de_prevoyance,
    signaler_ij_prevoyance_en_prime_libre,
)
from app.modules.payroll.engine.heures_reduction_generale import (
    heures_remunerees_pour_la_reduction,
)

pytestmark = pytest.mark.unit

SALAIRE_MOIS_COMPLET = 2099.77
HEURES_MOIS = 151.67
IJ_OCTOBRE = 1390.04


def _ij(montant: float) -> dict:
    return {
        "prime_id": PRIME_IJ_PREVOYANCE,
        "libelle": "Indemnités complémentaires de prévoyance (part soumise)",
        "montant": montant,
    }


def _heures_du_mois_arrete_en_entier(maintien_verse: float) -> float:
    return heures_remunerees_pour_la_reduction(
        heures_base_mois=HEURES_MOIS,
        heures_activite_partielle=0.0,
        heures_absence_non_payees=0.0,
        heures_arret=HEURES_MOIS,
        retenue_arret_base=SALAIRE_MOIS_COMPLET,
        retenue_arret_heures_sup=0.0,
        maintien_verse=maintien_verse,
        total_heures_supp=0.0,
        heures_sup_conjoncturelles=0.0,
        heures_complementaires=0.0,
        heures_normales_regularisees=0.0,
        heures_retablies_par_rappels=0.0,
        salaire_retenu_en_entier=True,
        salaire_du_mois_complet=SALAIRE_MOIS_COMPLET,
    )


def test_seule_la_prime_du_catalogue_compte():
    primes = [
        _ij(1000.0),
        _ij(390.04),
        {"prime_id": "prime_exceptionnelle", "libelle": "Prévoyance", "montant": 500.0},
    ]
    assert ij_complementaires_de_prevoyance(primes) == 1390.04
    assert ij_complementaires_de_prevoyance(None) == 0.0


def test_un_mois_d_arret_paye_par_la_prevoyance_garde_sa_part_de_smic():
    ij = ij_complementaires_de_prevoyance([_ij(IJ_OCTOBRE)])
    # 151,67 h × 1 390,04 / 2 099,77 : la part du mois que la prévoyance paie.
    assert round(_heures_du_mois_arrete_en_entier(ij), 2) == 100.40
    assert _heures_du_mois_arrete_en_entier(0.0) == 0.0


def test_la_reduction_d_octobre_n_est_plus_remboursee():
    # Ouverture reprise de Quadra : 391,82 € de brut, 28,09 h de SMIC, 107,52 € de réduction.
    brut_cumule = round(391.82 + IJ_OCTOBRE, 2)
    reduction_deja = 107.52
    smic_janvier = 12.02
    parametres = {"tmin": 0.02, "tdelta": 0.3821, "p": 1.75}

    heures_avant = 28.09 + _heures_du_mois_arrete_en_entier(0.0)
    coefficient_avant, _ = calculer_coefficient_rgdu(
        brut_cumule, round(smic_janvier * heures_avant, 2), **parametres
    )
    assert coefficient_avant == 0.0
    assert round(-(round(brut_cumule * coefficient_avant, 2) - reduction_deja), 2) == 107.52

    heures = 28.09 + _heures_du_mois_arrete_en_entier(IJ_OCTOBRE)
    smic_cumule = round(smic_janvier * heures, 2)
    assert smic_cumule == 1544.51
    coefficient, _ = calculer_coefficient_rgdu(brut_cumule, smic_cumule, **parametres)
    assert coefficient == 0.2787
    reduction_due = round(brut_cumule * coefficient, 2)
    assert reduction_due == 496.60
    assert round(-(reduction_due - reduction_deja), 2) == -389.08


def test_au_forfait_jours_les_ij_comptent_dans_le_rapport_des_salaires():
    resultat_brut = {"salaire_forfait_mois": 4000.0, "retenues_absence_mois": 4000.0}
    sans = heures_reduction_du_mois(resultat_brut, None, 218.0)
    avec = heures_reduction_du_mois(resultat_brut, None, 218.0, ij_prevoyance=1000.0)
    assert sans == 0.0
    assert round(avec, 2) == round(HEURES_MOIS * 0.25, 2)


def test_une_prime_libre_de_prevoyance_est_signalee():
    contexte = SimpleNamespace(alertes_baremes=[])
    primes = [{"prime_id": "remboursement_prevoyance", "libelle": "Remboursement prévoyance", "montant": 1390.04}]
    signaler_ij_prevoyance_en_prime_libre(contexte, primes)
    signaler_ij_prevoyance_en_prime_libre(contexte, primes)
    codes = [a["code"] for a in contexte.alertes_baremes]
    assert codes == [CODE_ALERTE_IJ_PREVOYANCE_PRIME_LIBRE]


def test_la_prime_du_catalogue_n_est_pas_signalee():
    contexte = SimpleNamespace(alertes_baremes=[])
    signaler_ij_prevoyance_en_prime_libre(contexte, [_ij(IJ_OCTOBRE)])
    assert contexte.alertes_baremes == []
