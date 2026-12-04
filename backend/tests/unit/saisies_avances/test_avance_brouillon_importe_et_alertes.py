"""Relecture neuve du 04/12 sur l'argent d'un mois passé (S1a, S1b).

1. Un bulletin repris de l'ancien logiciel (`origine = 'importe'`), même en
   brouillon, n'est ni marqué « recalcul en attente », ni régénéré, et ne
   « garde » jamais une avance : le mois calculé par Martine qui suit la
   retient.
2. Une avance ne disparaît plus sans un mot : le bulletin du mois de son
   versement qui ne la retient pas en entier, faute de net, le dit ; un mois
   plus récent qui la laisse à ce brouillon le dit aussi.
3. Le mois du versement validé sans la retenir : le premier brouillon suivant
   calculé par Martine qui ne la retient pas est marqué « recalcul en
   attente » (jamais un bulletin importé ni validé).

La retenue se fait dans `enrich_payslip`, appelé par les deux générateurs
(heures et forfait jours) : les deux profils sont éprouvés. Base en mémoire,
données fictives.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.core.database import supabase
from app.modules.payslips.application import comparison_service as validation
from app.modules.payslips.domain.coherence import raisons_de_ne_pas_valider
from app.modules.saisies_avances.application import regeneration, service
from app.modules.saisies_avances.application.annulation import (
    defaire_remboursements_du_bulletin,
)
from app.modules.saisies_avances.application.dto import UserContext
from app.modules.saisies_avances.domain import rules
from tests.unit.base_en_memoire import BaseEnMemoire

pytestmark = pytest.mark.unit

SAL, SOC, RH = "salarie-1", "societe-1", "rh-1"
AN = 2026

#: Ce que chaque générateur remet à l'enrichissement : les clés qu'il lit.
PROFILS = {
    "heures": {"salaire_brut": 2600.0},
    "forfait jours": {"salaire_brut": 2600.0, "forfait_jours": True},
}

ATTENDUE = "avance_attendue_sur_un_autre_brouillon"
FAUTE_DE_NET = "avance_retenue_faute_de_net"


def _bulletin(mois: int, origine: str = "calcule") -> dict:
    return {
        "id": f"bulletin-{mois}",
        "employee_id": SAL,
        "company_id": SOC,
        "year": AN,
        "month": mois,
        "status": "brouillon",
        "origine": origine,
        "contract_period_id": None,
        "payslip_data": {},
    }


def _acompte_verse_le_14_10(montant: float = 1000.0) -> tuple[dict, dict]:
    avance = {
        "id": "avance-1",
        "employee_id": SAL,
        "company_id": SOC,
        "status": "paid",
        "advance_type": "acompte_salaire",
        "accounting_account": "4251",
        "requested_amount": montant,
        "approved_amount": montant,
        "remaining_amount": montant,
        "repayment_mode": "single",
        "repayment_months": 1,
        "requested_date": "2026-10-14",
        "payment_date": "2026-10-14",
        "payment_method": "virement",
        "plafond_net_override": False,
        "plafond_net_override_reason": None,
        "prime_reconciled_at": None,
        "created_at": "2026-12-03T09:26:31+00:00",
        "updated_at": "2026-12-03T09:26:31+00:00",
    }
    versement = {
        "id": "v1",
        "advance_id": "avance-1",
        "company_id": SOC,
        "payment_amount": montant,
        "payment_date": "2026-10-14",
        "proof_file_path": None,
    }
    return avance, versement


def _base(monkeypatch, bulletins: list[dict]) -> BaseEnMemoire:
    memoire = BaseEnMemoire(
        {
            "employees": [{"id": SAL, "company_id": SOC, "first_name": "Prenom", "last_name": "Fictif"}],
            "payslips": bulletins,
            "salary_advances": [],
            "salary_advance_payments": [],
            "salary_advance_repayments": [],
            "salary_seizures": [],
            "salary_seizure_deductions": [],
            "monthly_inputs": [],
        }
    )
    memoire.brancher(monkeypatch)
    monkeypatch.setattr(service, "employee_company_provider", SimpleNamespace(get_company_id=lambda _e: SOC))
    monkeypatch.setattr(service, "get_accounting_account", lambda *_a: "4251")
    monkeypatch.setattr(
        service,
        "build_advance_available",
        lambda *_a, **_k: {"available_amount": Decimal("5000"), "reference_net_salary": Decimal("2000")},
    )
    return memoire


def _calculer(mois: int, profil: str = "heures", net: float = 2000.0) -> dict:
    """Génération ou recalcul du bulletin du mois, comme la paie : défaire, retenir, réécrire."""
    payslip_id = f"bulletin-{mois}"
    defaire_remboursements_du_bulletin(payslip_id)
    donnees = service.enrich_payslip(
        {**PROFILS[profil], "net_a_payer": net}, SAL, AN, mois, payslip_id=payslip_id
    )
    supabase.table("payslips").update({"payslip_data": donnees}).eq("id", payslip_id).execute()
    return donnees


def _retenu(donnees: dict) -> float:
    return donnees["remboursements_avances"]["total_rembourse"]


def _alertes(donnees: dict, code: str) -> list[str]:
    return [a["message"] for a in donnees.get("alertes_baremes") or [] if a.get("code") == code]


# --- 1. Bulletins repris de l'ancien logiciel ---


@pytest.mark.parametrize("profil", PROFILS)
def test_un_brouillon_importe_ne_garde_pas_l_avance(monkeypatch, profil):
    """Octobre repris de l'ancien logiciel, encore en brouillon : la saisie
    « déjà versé le 14/10 » ne le marque pas ; décembre, calculé par Martine,
    est marqué et retient l'acompte, sans dire qu'il attend octobre."""
    base = _base(monkeypatch, [_bulletin(10, origine="importe"), _bulletin(12)])
    assert _retenu(_calculer(12, profil)) == 0.0

    reponse = service.create_salary_advance(
        SimpleNamespace(
            employee_id=SAL,
            requested_amount=Decimal("300"),
            requested_date=date(2026, 10, 14),
            advance_type="acompte_salaire",
            repayment_mode="single",
            repayment_months=1,
            request_comment=None,
            prime_label=None,
            prime_id=None,
            prime_expected_amount=None,
            plafond_net_override=False,
            plafond_net_override_reason=None,
            deja_verse_le=date(2026, 10, 14),
            mode_de_versement=None,
        ),
        UserContext(user_id=RH, role="rh", active_company_id=SOC),
    )

    assert base.ligne("payslips", id="bulletin-10")["payslip_data"] == {}
    assert "décembre 2026" in reponse["a_regenerer"]
    assert "octobre" not in reponse["a_regenerer"]
    assert raisons_de_ne_pas_valider(base.ligne("payslips", id="bulletin-12")["payslip_data"])

    decembre = _calculer(12, profil)
    assert _retenu(decembre) == 300.0
    assert _alertes(decembre, ATTENDUE) == []


def test_un_brouillon_importe_n_est_jamais_regenere(monkeypatch):
    _base(monkeypatch, [_bulletin(10, origine="importe")])
    appels: list = []
    monkeypatch.setattr(regeneration, "_generer", lambda b, d: (appels.append(b["id"]), (True, ""))[1])

    assert regeneration.regenerer_les_brouillons(["bulletin-10"], RH) == ([], [])
    assert appels == []


def test_la_regle_du_mois_de_versement_ignore_les_bulletins_importes():
    versement = date(2026, 10, 14)
    importe = [{"id": "b10", "year": 2026, "month": 10, "origine": "importe"}]
    calcule = [{"id": "b10", "year": 2026, "month": 10, "origine": "calcule"}]
    assert rules.brouillon_qui_l_attend(versement, 2026, 12, importe, set()) is None
    assert rules.brouillon_qui_l_attend(versement, 2026, 12, calcule, set()) == (2026, 10)
    assert rules.brouillons_calcules(importe + calcule) == calcule


# --- 2. Une avance ne disparaît pas sans un mot ---


@pytest.mark.parametrize("profil", PROFILS)
def test_decembre_dit_qu_il_laisse_l_acompte_a_octobre(monkeypatch, profil):
    base = _base(monkeypatch, [_bulletin(10), _bulletin(12)])
    avance, versement = _acompte_verse_le_14_10()
    base.tables["salary_advances"] = [avance]
    base.tables["salary_advance_payments"] = [versement]

    decembre = _calculer(12, profil)
    assert _retenu(decembre) == 0.0
    assert _alertes(decembre, ATTENDUE) == [
        "Acompte sur salaire de 1 000,00 € (versement du 14/10/2026) : à retenir sur le bulletin "
        "d'octobre 2026, encore en brouillon, qui n'en retient rien aujourd'hui. À vérifier : "
        "régénérez ce bulletin, ou vérifiez son net ; s'il est validé ainsi, la retenue se fera "
        "sur le prochain bulletin calculé après sa validation."
    ]
    # Avertir, pas bloquer.
    assert all(not a.get("critique") for a in decembre["alertes_baremes"])

    assert _retenu(_calculer(10, profil)) == 1000.0
    decembre = _calculer(12, profil)
    assert (_retenu(decembre), _alertes(decembre, ATTENDUE)) == (0.0, [])


@pytest.mark.parametrize("profil", PROFILS)
def test_octobre_sans_assez_de_net_le_dit_et_decembre_retient_le_reste(monkeypatch, profil):
    base = _base(monkeypatch, [_bulletin(10), _bulletin(12)])
    avance, versement = _acompte_verse_le_14_10()
    base.tables["salary_advances"] = [avance]
    base.tables["salary_advance_payments"] = [versement]

    octobre = _calculer(10, profil, net=400.0)
    assert _retenu(octobre) == 400.0
    assert _alertes(octobre, FAUTE_DE_NET) == [
        "Acompte sur salaire de 1 000,00 € (versement du 14/10/2026) : 400,00 € seulement "
        "retenus ce mois-ci, faute de net ; le reste (600,00 €) sera retenu sur le bulletin suivant."
    ]

    decembre = _calculer(12, profil)
    assert _retenu(decembre) == 600.0
    assert (_alertes(decembre, FAUTE_DE_NET), _alertes(decembre, ATTENDUE)) == ([], [])


@pytest.mark.parametrize("profil", PROFILS)
def test_octobre_sans_net_le_dit_et_decembre_aussi(monkeypatch, profil):
    base = _base(monkeypatch, [_bulletin(10), _bulletin(12)])
    avance, versement = _acompte_verse_le_14_10()
    base.tables["salary_advances"] = [avance]
    base.tables["salary_advance_payments"] = [versement]

    octobre = _calculer(10, profil, net=0.0)
    assert _retenu(octobre) == 0.0
    assert _alertes(octobre, FAUTE_DE_NET) == [
        "Acompte sur salaire de 1 000,00 € (versement du 14/10/2026) : rien n'est retenu ce "
        "mois-ci, faute de net. Les mois suivants n'en retiennent rien tant que ce bulletin reste "
        "en brouillon : vérifiez son net ; s'il est validé ainsi, la retenue se fera sur le "
        "prochain bulletin calculé après sa validation."
    ]

    decembre = _calculer(12, profil)
    assert _retenu(decembre) == 0.0
    assert len(_alertes(decembre, ATTENDUE)) == 1

    # Octobre validé ainsi : décembre la retient, sans plus rien dire.
    base.ligne("payslips", id="bulletin-10")["status"] = "valide"
    decembre = _calculer(12, profil)
    assert (_retenu(decembre), _alertes(decembre, ATTENDUE)) == (1000.0, [])


def test_en_plusieurs_fois_rien_ne_reste_bloque():
    message = rules.message_avance_faute_de_net(
        {"advance_type": "avance_salaire", "repayment_mode": "multiple"},
        date(2026, 10, 14),
        Decimal("0"),
        Decimal("250"),
    )
    assert message.endswith("rien n'est retenu ce mois-ci, faute de net ; la retenue se fera sur les bulletins suivants.")


# --- 3. Le mois du versement validé sans la retenir ---


def _valider(base: BaseEnMemoire, mois: int) -> None:
    """La vraie validation (`validate_payslip_for_user`) ; contrôles et
    notification réduits, l'écriture « validé » faite dans la base en mémoire."""
    payslip_id = f"bulletin-{mois}"
    comparaison = MagicMock()
    comparaison.alerts = []

    def marquer_valide(pid, *_a, **_k):
        base.ligne("payslips", id=pid)["status"] = "valide"
        return {"payslip_data": {}}

    with (
        patch.object(validation, "payslip_meta_reader"),
        patch.object(validation, "_ensure_edit_meta"),
        patch.object(validation, "get_payslip_details", return_value=dict(base.ligne("payslips", id=payslip_id))),
        patch.object(validation, "_etat_actuel_du_bulletin", return_value=None),
        patch.object(validation, "signal_a_regenerer", return_value=None),
        patch.object(validation, "fetch_previous_validated_payslip", return_value=None),
        patch.object(validation, "fetch_employee_statut", return_value="Non-Cadre"),
        patch.object(validation, "fetch_recent_nets_asc_for_r10", return_value=[]),
        patch.object(validation, "_contexte_mois_repris", return_value={}),
        patch.object(validation, "_entre_en_cours_de_mois", return_value=False),
        patch.object(validation, "compute_comparison", return_value=comparaison),
        patch.object(validation, "jour_de_la_societe", return_value=1),
        patch.object(validation, "_notify_payslip_available", return_value=False),
        patch.object(validation, "mark_payslip_validated", side_effect=marquer_valide),
    ):
        validation.validate_payslip_for_user(payslip_id, MagicMock())


def _marque(base: BaseEnMemoire, mois: int) -> str:
    return " ".join(raisons_de_ne_pas_valider(base.ligne("payslips", id=f"bulletin-{mois}")["payslip_data"]))


@pytest.mark.parametrize("profil", PROFILS)
def test_octobre_valide_sans_la_retenue_decembre_est_marque_puis_la_retient(monkeypatch, profil):
    base = _base(monkeypatch, [_bulletin(10), _bulletin(12)])
    avance, versement = _acompte_verse_le_14_10()
    base.tables["salary_advances"] = [avance]
    base.tables["salary_advance_payments"] = [versement]
    _calculer(10, profil, net=0.0)
    assert _retenu(_calculer(12, profil)) == 0.0
    assert _marque(base, 12) == ""

    _valider(base, 10)

    assert "bulletin d'octobre 2026 validé sans cette retenue" in _marque(base, 12)
    assert "Régénérez-le avant de le valider" in _marque(base, 12)
    decembre = _calculer(12, profil)
    assert (_retenu(decembre), _alertes(decembre, ATTENDUE), _marque(base, 12)) == (1000.0, [], "")


def test_octobre_valide_avec_une_partie_de_la_retenue_rien_n_est_marque(monkeypatch):
    base = _base(monkeypatch, [_bulletin(10), _bulletin(12)])
    avance, versement = _acompte_verse_le_14_10()
    base.tables["salary_advances"] = [avance]
    base.tables["salary_advance_payments"] = [versement]
    assert _retenu(_calculer(10, net=400.0)) == 400.0
    assert _retenu(_calculer(12)) == 600.0

    _valider(base, 10)

    assert _marque(base, 12) == ""


@pytest.mark.parametrize("decembre", ["importe", "valide"])
def test_jamais_un_bulletin_importe_ni_valide(monkeypatch, decembre):
    bulletin_12 = _bulletin(12, origine="importe" if decembre == "importe" else "calcule")
    if decembre == "valide":
        bulletin_12["status"] = "valide"
    base = _base(monkeypatch, [_bulletin(10), bulletin_12])
    avance, versement = _acompte_verse_le_14_10()
    base.tables["salary_advances"] = [avance]
    base.tables["salary_advance_payments"] = [versement]

    _valider(base, 10)

    assert base.ligne("payslips", id="bulletin-12")["payslip_data"] == {}


def test_un_echec_du_marquage_ne_defait_pas_la_validation(monkeypatch):
    base = _base(monkeypatch, [_bulletin(10), _bulletin(12)])

    def en_panne(*_a, **_k):
        raise RuntimeError("base injoignable")

    monkeypatch.setattr(service, "marquer_les_brouillons_apres_validation", en_panne)
    _valider(base, 10)
    assert base.ligne("payslips", id="bulletin-10")["status"] == "valide"


def test_le_mois_suivant_de_decembre_est_janvier():
    assert rules.mois_suivant(2026, 12) == (2027, 1)
    assert rules.mois_suivant(2026, 10) == (2026, 11)
