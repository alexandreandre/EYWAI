"""Le brouillon du mois régénéré juste après le geste sur une avance (S1b).

Retour d'Elsa du 03/12 (L1) : « ni modification, ni annulation, ni suppression
ne recalcule le bulletin ». Après la création d'une avance déjà versée, sa
modification, son annulation, l'enregistrement ou la suppression d'un
versement, chaque brouillon marqué « recalcul en attente » est régénéré tout
de suite par `generate_payslip`, qui choisit le générateur (heures ou forfait
jours) selon le statut du salarié : les deux profils sont éprouvés ici.

Jamais un bulletin validé. Si la génération échoue, le brouillon garde sa
marque et la réponse dit lequel et pourquoi. Données fictives.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.payslips.domain.coherence import raisons_de_ne_pas_valider
from app.modules.saisies_avances.application import commands, regeneration, service
from app.modules.saisies_avances.application.annulation import (
    defaire_remboursements_du_bulletin,
)
from app.modules.saisies_avances.application.dto import UserContext
from app.modules.saisies_avances.domain import rules
from tests.unit.base_en_memoire import BaseEnMemoire

pytestmark = pytest.mark.unit

SAL, SOC, RH = "salarie-1", "societe-1", "rh-1"


def _bulletin(mois: int, statut: str = "brouillon") -> dict:
    return {
        "id": f"bulletin-{mois}",
        "employee_id": SAL,
        "company_id": SOC,
        "year": 2026,
        "month": mois,
        "status": statut,
        "contract_period_id": None,
        "payslip_data": {"net_a_payer": 2000.0},
    }


@pytest.fixture
def base(monkeypatch):
    memoire = BaseEnMemoire(
        {
            "employees": [{"id": SAL, "company_id": SOC, "first_name": "Prenom", "last_name": "Fictif"}],
            "payslips": [_bulletin(10)],
            "salary_advances": [],
            "salary_advance_payments": [],
            "salary_advance_repayments": [],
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


class _Generation:
    """`generate_payslip` doublé : réécrit le bulletin (ce qui efface la marque),
    ou échoue ; note le générateur que le statut du salarié choisirait."""

    def __init__(self, base: BaseEnMemoire, statut: str = "Non-Cadre", erreur: Exception | None = None):
        self.base, self.statut, self.erreur = base, statut, erreur
        self.appels: list = []

    def __call__(self, bulletin, demande_par):
        self.appels.append(
            (bulletin["year"], bulletin["month"], "forfait" if self.statut == "Cadre forfait jour" else "heures", demande_par)
        )
        if self.erreur is not None:
            raise self.erreur
        # Comme la paie : défaire, retenir, réécrire le bulletin en entier.
        defaire_remboursements_du_bulletin(bulletin["id"])
        donnees = service.enrich_payslip(
            {"net_a_payer": 2000.0}, SAL, bulletin["year"], bulletin["month"], payslip_id=bulletin["id"]
        )
        self.base.ligne("payslips", id=bulletin["id"])["payslip_data"] = donnees
        return True, ""


def _creer_deja_versee():
    return commands.create_salary_advance(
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


def _marque(base: BaseEnMemoire) -> str:
    return " ".join(raisons_de_ne_pas_valider(base.ligne("payslips", id="bulletin-10")["payslip_data"]))


@pytest.mark.parametrize("statut", ["Non-Cadre", "Cadre forfait jour"])
def test_creation_regenere_le_brouillon_d_octobre(base, monkeypatch, statut):
    generation = _Generation(base, statut)
    monkeypatch.setattr(regeneration, "_generer", generation)

    reponse = _creer_deja_versee()

    assert [a[:2] for a in generation.appels] == [(2026, 10)]
    assert generation.appels[0][3] == RH
    assert reponse["bulletins_recalcules"] == "Bulletin d'octobre 2026 (brouillon) recalculé avec ce changement."
    assert reponse["a_regenerer"] is None
    assert regeneration.CLE_BROUILLONS_MARQUES not in reponse
    assert _marque(base) == ""


def test_echec_le_brouillon_garde_sa_marque_et_l_ecran_le_dit(base, monkeypatch):
    generation = _Generation(base, erreur=RuntimeError("le calendrier d'octobre est incomplet"))
    monkeypatch.setattr(regeneration, "_generer", generation)

    reponse = _creer_deja_versee()

    assert reponse["bulletins_recalcules"] is None
    assert reponse["a_regenerer"] == (
        "Le bulletin d'octobre 2026 (brouillon) n'a pas pu être recalculé tout seul "
        "(le calendrier d'octobre est incomplet) : régénérez-le, il ne se valide pas avant."
    )
    assert "Régénérez-le avant de le valider" in _marque(base)


def test_jamais_un_bulletin_valide(base, monkeypatch):
    generation = _Generation(base)
    monkeypatch.setattr(regeneration, "_generer", generation)
    base.ligne("payslips", id="bulletin-10")["status"] = "valide"

    recalcules, echecs = regeneration.regenerer_les_brouillons(["bulletin-10"], RH)

    assert (recalcules, echecs, generation.appels) == ([], [], [])


@pytest.mark.parametrize("geste", ["modification", "annulation", "versement", "suppression du versement"])
def test_chaque_geste_regenere(base, monkeypatch, geste):
    generation = _Generation(base)
    monkeypatch.setattr(regeneration, "_generer", generation)
    monkeypatch.setattr(service, "_au_dela_du_plafond_a_la_correction", lambda *_a, **_k: None)
    creee = _creer_deja_versee()
    generation.appels.clear()

    if geste == "modification":
        reponse = commands.update_salary_advance(
            creee["id"], SimpleNamespace(requested_amount=Decimal("350"), date_de_versement=None), RH
        )
    elif geste == "annulation":
        reponse = commands.cancel_salary_advance(creee["id"], "Saisie en double", RH)
    elif geste == "versement":
        base.ligne("salary_advances", id=creee["id"]).update({"requested_amount": 500.0, "approved_amount": 500.0})
        reponse = commands.create_advance_payment(
            SimpleNamespace(
                advance_id=creee["id"],
                payment_amount=Decimal("200"),
                payment_date=date(2026, 10, 20),
                payment_method="virement",
                proof_file_path=None,
                proof_file_name=None,
                proof_file_type=None,
                notes=None,
            ),
            RH,
        )
    else:
        versement = base.lignes("salary_advance_payments")[0]
        reponse = commands.delete_advance_payment(str(versement["id"]), RH)

    assert [a[:2] for a in generation.appels] == [(2026, 10)], geste
    # Régénéré au nom de l'auteur du geste, jamais sans auteur.
    assert generation.appels[0][3] == RH, geste
    assert reponse["bulletins_recalcules"].startswith("Bulletin d'octobre 2026"), geste
    assert reponse["a_regenerer"] is None


def test_phrases():
    assert rules.phrase_bulletins_recalcules([]) is None
    assert rules.phrase_recalcul_echoue([]) is None
    assert rules.phrase_bulletins_recalcules([(2026, 11), (2026, 10)]) == (
        "Bulletins d'octobre 2026 et de novembre 2026 (brouillons) recalculés avec ce changement."
    )
