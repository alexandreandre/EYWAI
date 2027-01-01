"""L'écart du net (R03, R04) se juge hors remboursements de frais.

MAJI, novembre 2026 : quatre bulletins justes, bloqués par leurs notes de frais.
"""
from __future__ import annotations

from app.modules.payslips.domain.comparison_engine import compute_comparison
from app.modules.payslips.infrastructure.payslip_list_meta import payslip_list_meta
from tests.unit.payslips.test_comparaison_messages import _bulletin, _ctx


def _avec_frais(net_hors_frais: float, *frais: float) -> dict:
    return {
        **_bulletin(3000.0, round(net_hors_frais + sum(frais), 2), 600.0),
        "primes_non_soumises": [
            {"libelle": "Note de frais", "montant": f, "frais_professionnels": True} for f in frais
        ],
    }


def _alertes(n: dict, n1: dict) -> dict[str, object]:
    return {a.rule_id: a for a in compute_comparison(n, n1, _ctx()).alerts}


def test_des_notes_de_frais_seules_ne_bloquent_plus():
    alertes = _alertes(_avec_frais(2400.0, 400.0, 180.0), _avec_frais(2400.0))
    assert "R03" not in alertes and "R04" not in alertes


def test_un_net_qui_bouge_sous_des_frais_se_voit():
    # Net versé identique (2 400), net hors frais en baisse de 20 %.
    alerte = _alertes(_avec_frais(1920.0, 480.0), _avec_frais(2400.0))["R03"]
    assert alerte.level == "CRITIQUE"
    assert alerte.message.startswith("Le net à payer hors frais professionnels a varié de 20,0 %")
    assert (alerte.value_n, alerte.value_n1) == (1920.0, 2400.0)


def test_sans_frais_rien_ne_change():
    alerte = _alertes(_bulletin(3000.0, 2700.0, 600.0), _bulletin(3000.0, 2400.0, 600.0))["R03"]
    assert alerte.message.startswith("Le net à payer a varié de 12,5 %")


def test_une_prime_non_soumise_qui_n_est_pas_un_frais_compte():
    n = {**_bulletin(3000.0, 2900.0, 600.0), "primes_non_soumises": [{"libelle": "PPV", "montant": 500.0}]}
    assert "R03" in _alertes(n, _bulletin(3000.0, 2400.0, 600.0))


def test_la_liste_des_bulletins_porte_les_frais():
    assert payslip_list_meta(_avec_frais(2400.0, 400.0, 180.0))["frais_professionnels"] == 580.0
    assert payslip_list_meta(_bulletin(3000.0, 2400.0, 600.0))["frais_professionnels"] == 0.0
