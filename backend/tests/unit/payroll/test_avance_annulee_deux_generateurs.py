"""Une avance annulée n'est retenue ni au bulletin aux heures ni au forfait jours.

Les deux générateurs (`payslip_generator`, `payslip_generator_forfait`) ne
retiennent pas les avances dans le moteur : après l'enregistrement, tous deux
passent par `enrich_payslip_after_upsert`, qui appelle `enrich_payslip`, qui lit
`get_advances_to_repay` (approuvées et versées seulement). Ici, chaque
générateur calcule un bulletin au bac à sable, puis la vraie retenue des
avances lui est appliquée sur la base en mémoire, sans rien écrire : avant
l'annulation, les deux acomptes sont retenus ; après, seul celui qui reste.
Lot AV1, 02/12/2026. Données fictives.
"""

from __future__ import annotations

import pytest

from app.modules.saisies_avances.application import service as saisies
from tests.unit.payroll.profils_salaries import ANNEE, DEUX_GENERATEURS, MOIS, SOCIETE, banc  # noqa: F401

pytestmark = pytest.mark.unit


def _acompte(id_: str, salarie: str, montant: float) -> dict:
    return {
        "id": id_,
        "employee_id": salarie,
        "company_id": SOCIETE,
        "status": "paid",
        "advance_type": "acompte_salaire",
        "accounting_account": "4251",
        "requested_amount": montant,
        "approved_amount": montant,
        "remaining_amount": montant,
        "repayment_mode": "single",
        "repayment_months": 1,
        "requested_date": f"{ANNEE}-{MOIS:02d}-14",
        "payment_date": f"{ANNEE}-{MOIS:02d}-14",
    }


def _versement(id_: str, avance: str, montant: float) -> dict:
    return {
        "id": id_,
        "advance_id": avance,
        "company_id": SOCIETE,
        "payment_amount": montant,
        "payment_date": f"{ANNEE}-{MOIS:02d}-14",
        "proof_file_path": None,
    }


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_avance_annulee_jamais_retenue_aux_deux_generateurs(banc, profil):  # noqa: F811
    salarie = f"salarie-{profil}"
    banc.base.tables.update(
        {
            "salary_advances": [
                _acompte("acompte-juste", salarie, 100.0),
                _acompte("acompte-errone", salarie, 1027.44),
            ],
            "salary_advance_payments": [
                _versement("versement-1", "acompte-juste", 100.0),
                _versement("versement-2", "acompte-errone", 1027.44),
            ],
            "salary_advance_repayments": [],
            "salary_seizures": [],
            "salary_seizure_deductions": [],
        }
    )
    donnees = banc.generer(profil)
    net_du_moteur = float(donnees["net_a_payer"])
    assert net_du_moteur > 1127.44

    avant = saisies.enrich_payslip(dict(donnees), salarie, ANNEE, MOIS)
    assert avant["remboursements_avances"]["total_rembourse"] == pytest.approx(1127.44)

    saisies.cancel_salary_advance("acompte-errone", "Saisi par erreur")

    apres = saisies.enrich_payslip(dict(donnees), salarie, ANNEE, MOIS)
    assert [a["montant"] for a in apres["remboursements_avances"]["avances"]] == [100.0]
    assert apres["net_a_payer"] == pytest.approx(net_du_moteur - 100.0)


def test_les_deux_generateurs_retiennent_par_le_meme_chemin():
    """Le chemin de la retenue est le même aux deux : une avance retenue à
    l'un l'est à l'autre, une avance annulée n'est retenue par aucun."""
    import inspect

    from app.modules.payroll.documents import payslip_generator, payslip_generator_forfait

    for module in (payslip_generator, payslip_generator_forfait):
        source = inspect.getsource(module)
        assert "enrich_payslip_after_upsert(" in source, module.__name__
        assert "get_advances_to_repay(" not in source, module.__name__
