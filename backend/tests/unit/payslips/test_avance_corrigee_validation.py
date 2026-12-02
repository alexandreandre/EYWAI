"""Après « Annuler l'avance » ou « Modifier », le brouillon ne se valide plus tel quel.

Cas du 02/12/2026 : une avance de reprise de 90,90 € était retenue sur le
brouillon d'octobre ; annulée, puis octobre validé sans régénérer, les 90,90 €
restaient retenus sur un bulletin figé, sans ligne d'historique. Le brouillon
concerné porte désormais la marque « recalcul en attente » : la validation le
refuse, la régénération l'efface.

Par le vrai chemin : génération (`commands.generate_payslip`, qui défait les
effets du bulletin avant de recalculer : `defaire_remboursements_du_bulletin`),
retenue par `enrich_payslip_after_upsert` avec l'identifiant du bulletin, puis
la vraie validation (`validate_payslip_for_user`) jusqu'à l'écriture. Seul le
moteur de calcul est réduit (net de 3 000 €), comme dans
`test_effets_du_bulletin.py`. Données fictives.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.modules.payslips.application import comparison_service as svc
from app.modules.payslips.application.dto import PayslipBadRequestError
from app.modules.saisies_avances.application import service as avances
from tests.unit.payslips.test_effets_du_bulletin import (  # noqa: F401
    NET_DU_MOTEUR,
    _bulletin_id,
    _generer,
    base,
)

pytestmark = [pytest.mark.unit, pytest.mark.effets_en_base]

ECHEANCE_PRET = 225.0


def _valider(memoire, payslip_id: str) -> MagicMock:
    """La vraie validation jusqu'à l'écriture : raisons de refus, contrôles
    (sans alerte), puis la marque « validé » (doublée)."""
    bulletin = dict(memoire.ligne("payslips", id=payslip_id))
    comparaison = MagicMock()
    comparaison.alerts = []
    with (
        patch.object(svc, "payslip_meta_reader"),
        patch.object(svc, "_ensure_edit_meta"),
        patch.object(svc, "get_payslip_details", return_value=bulletin),
        patch.object(svc, "_etat_actuel_du_bulletin", return_value=None),
        patch.object(svc, "signal_a_regenerer", return_value=None),
        patch.object(svc, "fetch_previous_validated_payslip", return_value=None),
        patch.object(svc, "fetch_employee_statut", return_value="Non-Cadre"),
        patch.object(svc, "fetch_recent_nets_asc_for_r10", return_value=[]),
        patch.object(svc, "_contexte_mois_repris", return_value={}),
        patch.object(svc, "_entre_en_cours_de_mois", return_value=False),
        patch.object(svc, "compute_comparison", return_value=comparaison),
        patch.object(svc, "jour_de_la_societe", return_value=1),
        patch.object(svc, "_notify_payslip_available", return_value=False),
        patch.object(svc, "mark_payslip_validated", return_value={"payslip_data": {}}) as marquer,
    ):
        svc.validate_payslip_for_user(payslip_id, MagicMock())
    return marquer


def _donnees(memoire) -> dict:
    return memoire.ligne("payslips", id=_bulletin_id(memoire))["payslip_data"]


@pytest.fixture(autouse=True)
def _plafond_neutre(monkeypatch):
    monkeypatch.setattr(avances, "_au_dela_du_plafond_a_la_correction", lambda *_a, **_k: None)


def test_annuler_puis_valider_est_refuse_puis_regenerer_permet_de_valider(base):  # noqa: F811
    _generer()
    assert _donnees(base)["remboursements_avances"]["total_rembourse"] == 800.0

    reponse = avances.cancel_salary_advance("avance-1", "Déjà remboursée chez l'ancien logiciel")
    assert "septembre 2026" in reponse["a_regenerer"]
    assert base.lignes("salary_advance_repayments") == []

    with pytest.raises(PayslipBadRequestError) as refus:
        _valider(base, _bulletin_id(base))
    assert "Acompte sur salaire de 800,00 € : annulation" in str(refus.value)
    assert "Régénérez-le avant de le valider" in str(refus.value)

    _generer()  # régénérer : défaire, recalculer, retenir

    donnees = _donnees(base)
    assert "recalcul_en_attente" not in donnees
    assert donnees["remboursements_avances"]["total_rembourse"] == 0.0
    assert donnees["net_a_payer"] == pytest.approx(NET_DU_MOTEUR - ECHEANCE_PRET)
    assert base.ligne("salary_advances", id="avance-1")["status"] == "rejected"
    _valider(base, _bulletin_id(base)).assert_called_once()


def test_modifier_puis_valider_est_refuse_puis_regenerer_retient_le_nouveau_montant(base):  # noqa: F811
    _generer()

    avances.update_salary_advance(
        "avance-1", SimpleNamespace(requested_amount=300, date_de_versement=None)
    )
    avance = base.ligne("salary_advances", id="avance-1")
    assert (avance["approved_amount"], avance["remaining_amount"]) == (300.0, 300.0)

    with pytest.raises(PayslipBadRequestError) as refus:
        _valider(base, _bulletin_id(base))
    assert "Acompte sur salaire de 800,00 € : modification" in str(refus.value)

    _generer()

    donnees = _donnees(base)
    assert "recalcul_en_attente" not in donnees
    assert donnees["remboursements_avances"]["total_rembourse"] == 300.0
    assert donnees["net_a_payer"] == pytest.approx(NET_DU_MOTEUR - 300.0 - ECHEANCE_PRET)
    assert sorted(l["repayment_amount"] for l in base.lignes("salary_advance_repayments")) == [300.0]
    _valider(base, _bulletin_id(base)).assert_called_once()

    # Régénérer encore laisse tout au même point.
    _generer()
    assert _donnees(base)["remboursements_avances"]["total_rembourse"] == 300.0
    assert base.ligne("salary_advances", id="avance-1")["remaining_amount"] == 0.0
