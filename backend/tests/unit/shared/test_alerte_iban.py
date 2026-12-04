"""IBAN à vérifier sur la fiche et au tableau de bord (retour du 04/12/2026).

« Je pouvais mettre FR avec n'importe quel numéro et ça passait » : un IBAN faux ne bloque
ni la fiche ni le bulletin, mais il se dit, y compris pour une fiche importée.
"""

from __future__ import annotations

import pytest

from app.modules.dashboard.domain.rules import count_iban_a_verifier
from app.shared.utils.iban import CODE_IBAN_A_VERIFIER, alerte_iban

pytestmark = pytest.mark.unit

BON = "FR7630006000011234567890189"
CLE_FAUSSE = "FR7630006000011234567890188"


def test_un_iban_a_cle_fausse_est_signale_masque():
    alerte = alerte_iban({"iban": CLE_FAUSSE})
    assert alerte["code"] == CODE_IBAN_A_VERIFIER
    assert "Clé de contrôle" in alerte["message"]
    assert "FR76 **** **** 0188" in alerte["message"]
    assert CLE_FAUSSE not in alerte["message"]


def test_rien_pour_un_iban_juste_vide_ou_paye_sans_virement():
    assert alerte_iban({"iban": BON}) is None
    assert alerte_iban({"iban": ""}) is None
    assert alerte_iban(None) is None
    assert alerte_iban({"iban": CLE_FAUSSE}, "chèque") is None


def test_le_tableau_de_bord_compte_les_salaries_presents():
    salaries = [
        {"employment_status": "actif", "coordonnees_bancaires": {"iban": CLE_FAUSSE}},
        {"employment_status": "actif", "coordonnees_bancaires": {"iban": "FR761234"}},
        {"employment_status": "actif", "coordonnees_bancaires": {"iban": BON}},
        {"employment_status": "parti", "coordonnees_bancaires": {"iban": CLE_FAUSSE}},
        {"employment_status": "actif", "coordonnees_bancaires": {"iban": CLE_FAUSSE}, "salary_payment_method": "especes"},
    ]
    assert count_iban_a_verifier(salaries) == 2
