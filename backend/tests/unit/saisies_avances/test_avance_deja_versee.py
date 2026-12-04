"""L'argent d'un mois passé (S1a, retours d'Elsa du 03/12, L1).

Le 02/12 et le 03/12, l'équipe a saisi les acomptes d'octobre de LEWIS (versés
le 14/10) : aucun n'était retenu sur le bulletin d'octobre. Le versement était
proposé à la date du jour, une avance saisie sans versement n'était jamais
retenue, la création et le versement ne marquaient aucun brouillon, un
acompte d'octobre apparaissait aussi en décembre, une avance versée en partie
était retenue en entier (AV5) et « Modifier » la faisait repasser « À verser ».

Contrat :
- « Déjà versé le … » à la création : l'avance « Versée » et son versement à
  cette date ; le brouillon de ce mois est marqué « recalcul en attente » ;
  régénéré, il la retient ;
- enregistrer ou supprimer un versement marque les brouillons qu'il change ;
- une avance se retient sur le brouillon du mois de son versement, pas aussi
  sur un mois plus récent tant que ce brouillon ne l'a pas retenue ;
- une avance « À verser » versée en partie ne se retient que de ce qui a été
  versé, et la retenue ne change pas son statut ;
- « Modifier » ne fait jamais repasser une avance « Versée » à « À verser » ;
- le disponible d'un acompte d'un mois passé se calcule sur le mois entier.

La retenue se fait dans `enrich_payslip`, appelé par les deux générateurs
(heures et forfait jours) après l'enregistrement du bulletin : les deux profils
sont éprouvés ici. Base en mémoire, données fictives.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.database import supabase
from app.modules.payslips.domain.coherence import raisons_de_ne_pas_valider
from app.modules.saisies_avances.application import service
from app.modules.saisies_avances.application.annulation import (
    defaire_remboursements_du_bulletin,
)
from app.modules.saisies_avances.application.dto import UserContext
from app.modules.saisies_avances.domain import rules
from app.modules.saisies_avances.infrastructure import queries
from tests.unit.base_en_memoire import BaseEnMemoire

pytestmark = pytest.mark.unit

SAL, SOC, RH = "salarie-1", "societe-1", "rh-1"
AN = 2026
NET = 2000.0

#: Ce que chaque générateur remet à l'enrichissement : les clés qu'il lit.
PROFILS = {
    "heures": {"net_a_payer": NET, "salaire_brut": 2600.0},
    "forfait jours": {"net_a_payer": NET, "salaire_brut": 2600.0, "forfait_jours": True},
}


def _bulletin(mois: int, statut: str = "brouillon") -> dict:
    return {
        "id": f"bulletin-{mois}",
        "employee_id": SAL,
        "company_id": SOC,
        "year": AN,
        "month": mois,
        "status": statut,
        "payslip_data": {},
    }


def _avance(**champs) -> dict:
    ligne = {
        "id": "avance-1",
        "employee_id": SAL,
        "company_id": SOC,
        "status": "approved",
        "advance_type": "acompte_salaire",
        "accounting_account": "4251",
        "requested_amount": 1000.0,
        "approved_amount": 1000.0,
        "remaining_amount": 1000.0,
        "repayment_mode": "single",
        "repayment_months": 1,
        "requested_date": "2026-10-14",
        "payment_date": None,
        "payment_method": None,
        "plafond_net_override": False,
        "plafond_net_override_reason": None,
        "prime_reconciled_at": None,
        "created_at": "2026-12-03T09:26:31+00:00",
        "updated_at": "2026-12-03T09:26:31+00:00",
    }
    ligne.update(champs)
    return ligne


def _versement(id_: str, montant: float, jour: str) -> dict:
    return {
        "id": id_,
        "advance_id": "avance-1",
        "company_id": SOC,
        "payment_amount": montant,
        "payment_date": jour,
        "proof_file_path": None,
    }


@pytest.fixture
def base(monkeypatch):
    memoire = BaseEnMemoire(
        {
            "employees": [{"id": SAL, "company_id": SOC, "first_name": "Prenom", "last_name": "Fictif"}],
            "payslips": [_bulletin(10), _bulletin(12)],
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


def _calculer(mois: int, profil: str = "heures") -> dict:
    """Génération ou recalcul du bulletin du mois, comme la paie : défaire, retenir, réécrire."""
    payslip_id = f"bulletin-{mois}"
    defaire_remboursements_du_bulletin(payslip_id)
    donnees = service.enrich_payslip(dict(PROFILS[profil]), SAL, AN, mois, payslip_id=payslip_id)
    supabase.table("payslips").update({"payslip_data": donnees}).eq("id", payslip_id).execute()
    return donnees


def _retenu(donnees: dict) -> float:
    return donnees["remboursements_avances"]["total_rembourse"]


def _a_regenerer(base: BaseEnMemoire, mois: int) -> str:
    return " ".join(raisons_de_ne_pas_valider(base.ligne("payslips", id=f"bulletin-{mois}")["payslip_data"]))


def _creer(**champs):
    donnees = SimpleNamespace(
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
        deja_verse_le=None,
        mode_de_versement=None,
    )
    for cle, valeur in champs.items():
        setattr(donnees, cle, valeur)
    return service.create_salary_advance(donnees, UserContext(user_id=RH, role="rh", active_company_id=SOC))


# --- « Déjà versé le … » à la création ---


@pytest.mark.parametrize("profil", PROFILS)
def test_acompte_d_octobre_deja_verse_retenu_sur_octobre(base, profil):
    """L'acompte d'octobre saisi le 03/12, « déjà versé le 14/10 » : versé à
    cette date, octobre (déjà calculé) ne se valide plus ; régénéré, il le
    retient, une fois. Décembre ne le retient pas."""
    assert _retenu(_calculer(10, profil)) == 0.0

    reponse = _creer(deja_verse_le=date(2026, 10, 14))

    avance = base.lignes("salary_advances")[0]
    assert (avance["status"], avance["payment_date"], avance["payment_method"]) == ("paid", "2026-10-14", "virement")
    versements = base.lignes("salary_advance_payments")
    assert [(v["payment_amount"], v["payment_date"], v["created_by"]) for v in versements] == [
        (300.0, "2026-10-14", RH)
    ]
    assert reponse["a_regenerer"].startswith("Régénérez le bulletin d'octobre 2026 (brouillon)")
    assert str(reponse["date_de_versement"]) == "2026-10-14"
    assert "(Acompte sur salaire de 300,00 € : saisie)" in _a_regenerer(base, 10)
    assert _a_regenerer(base, 12) == ""

    assert _retenu(_calculer(12, profil)) == 0.0
    assert _retenu(_calculer(10, profil)) == 300.0
    assert _a_regenerer(base, 10) == ""
    assert _retenu(_calculer(10, profil)) == 300.0
    assert [l["month"] for l in base.lignes("salary_advance_repayments")] == [10]
    assert _retenu(_calculer(12, profil)) == 0.0


def test_sans_la_case_rien_n_est_verse_ni_marque(base):
    reponse = _creer()
    avance = base.lignes("salary_advances")[0]
    assert avance["status"] == "approved"
    assert base.lignes("salary_advance_payments") == []
    assert _a_regenerer(base, 10) == ""
    assert reponse.get("a_regenerer") is None


def test_un_salarie_ne_declare_pas_un_versement(base):
    with pytest.raises(service.ForbiddenError):
        service.create_salary_advance(
            SimpleNamespace(
                employee_id=SAL,
                requested_amount=Decimal("300"),
                requested_date=date(2026, 10, 14),
                advance_type="acompte_salaire",
                deja_verse_le=date(2026, 10, 14),
            ),
            UserContext(user_id="u", role="collaborateur", active_company_id=SOC),
        )
    assert base.lignes("salary_advances") == []


def test_versement_refuse_l_avance_est_retiree(base, monkeypatch):
    """Pas d'avance « Versée » sans versement : si le versement ne s'écrit pas,
    l'avance créée part aussi."""

    def refuse(_donnees):
        raise RuntimeError("écriture refusée")

    monkeypatch.setattr(service.advance_payment_repository, "create", refuse)
    with pytest.raises(RuntimeError):
        _creer(deja_verse_le=date(2026, 10, 14))
    assert base.lignes("salary_advances") == []


# --- Versements enregistrés ou supprimés ---


def test_enregistrer_puis_supprimer_un_versement_marque_octobre(base):
    base.tables["salary_advances"] = [_avance()]
    _calculer(10)

    paiement = service.create_advance_payment(
        SimpleNamespace(
            advance_id="avance-1",
            payment_amount=Decimal("1000"),
            payment_date=date(2026, 10, 14),
            payment_method="virement",
            proof_file_path=None,
            proof_file_name=None,
            proof_file_type=None,
            notes=None,
        ),
        RH,
    )
    assert paiement["a_regenerer"].startswith("Régénérez le bulletin d'octobre 2026")
    assert "1 000,00 € : versement enregistré)" in _a_regenerer(base, 10)
    assert base.ligne("salary_advances", id="avance-1")["status"] == "paid"
    assert _retenu(_calculer(10)) == 1000.0

    reponse = service.delete_advance_payment(paiement["id"])
    assert reponse["a_regenerer"].startswith("Régénérez le bulletin d'octobre 2026")
    assert "1 000,00 € : versement supprimé)" in _a_regenerer(base, 10)
    assert base.ligne("salary_advances", id="avance-1")["status"] == "approved"
    assert _retenu(_calculer(10)) == 0.0


# --- Le seul mois du versement (L1) ---


def test_decembre_laisse_l_acompte_au_brouillon_d_octobre(base):
    base.tables["salary_advances"] = [_avance(status="paid", payment_date="2026-10-14")]
    base.tables["salary_advance_payments"] = [_versement("v1", 1000.0, "2026-10-14")]

    assert _retenu(_calculer(12)) == 0.0
    assert _retenu(_calculer(10)) == 1000.0


def test_octobre_valide_sans_lui_decembre_le_retient(base):
    base.tables["salary_advances"] = [_avance(status="paid", payment_date="2026-10-14")]
    base.tables["salary_advance_payments"] = [_versement("v1", 1000.0, "2026-10-14")]
    base.ligne("payslips", id="bulletin-10")["status"] = "valide"

    assert _retenu(_calculer(12)) == 1000.0


def test_le_reste_apres_le_dixieme_va_au_mois_suivant():
    """Octobre en a retenu une partie (dixième) : décembre retient le reste."""
    brouillons = [{"id": "b10", "year": 2026, "month": 10}]
    versement = date(2026, 10, 14)
    assert rules.attendue_sur_un_brouillon_anterieur(versement, 2026, 12, brouillons, set())
    assert not rules.attendue_sur_un_brouillon_anterieur(versement, 2026, 12, brouillons, {"b10"})
    assert not rules.attendue_sur_un_brouillon_anterieur(versement, 2026, 10, brouillons, set())
    assert not rules.attendue_sur_un_brouillon_anterieur(versement, 2026, 12, brouillons, set(), "multiple")


# --- AV5 : versée en partie ---


@pytest.mark.parametrize("profil", PROFILS)
def test_versee_en_partie_seul_le_verse_est_retenu(base, profil):
    """1 000 € accordés, 300 € versés : le bulletin retient 300 €, l'avance
    reste « À verser » ; les 700 € versés ensuite se retiennent ensuite."""
    base.tables["salary_advances"] = [_avance(payment_date="2026-10-14")]
    base.tables["salary_advance_payments"] = [_versement("v1", 300.0, "2026-10-14")]

    donnees = _calculer(10, profil)
    assert _retenu(donnees) == 300.0
    assert donnees["net_a_payer"] == pytest.approx(NET - 300.0)
    avance = base.ligne("salary_advances", id="avance-1")
    assert (avance["status"], avance["remaining_amount"]) == ("approved", 700.0)

    assert _retenu(_calculer(10, profil)) == 300.0  # recalcul : une fois


def test_plafond_de_retenue():
    assert rules.plafond_de_retenue(
        {"status": "approved", "approved_amount": 1000, "remaining_amount": 700, "total_verse": 1000}
    ) == Decimal("700")
    assert rules.plafond_de_retenue(
        {"status": "approved", "approved_amount": 1000, "remaining_amount": 700, "total_verse": 300}
    ) == Decimal("0")
    # « Versée » (reprise sans versement enregistré) : tout le reste dû.
    assert rules.plafond_de_retenue(
        {"status": "paid", "approved_amount": 1000, "remaining_amount": 1000, "total_verse": 0}
    ) == Decimal("1000")
    # Versements non lus : rien ne change.
    assert rules.plafond_de_retenue({"status": "approved", "remaining_amount": 50}) == Decimal("50")


# --- « Modifier » garde « Versée » ---


def test_modifier_ne_fait_pas_repasser_a_verser(base):
    """Versée en deux fois (500 + 500), corrigée à 1 200 € : elle reste « Versée »."""
    base.tables["salary_advances"] = [_avance(status="paid", payment_date="2026-10-14")]
    base.tables["salary_advance_payments"] = [
        _versement("v1", 500.0, "2026-10-14"),
        _versement("v2", 500.0, "2026-10-20"),
    ]
    monkey = service._au_dela_du_plafond_a_la_correction
    try:
        service._au_dela_du_plafond_a_la_correction = lambda *_a, **_k: None
        service.update_salary_advance(
            "avance-1", SimpleNamespace(requested_amount=Decimal("1200"), date_de_versement=None)
        )
    finally:
        service._au_dela_du_plafond_a_la_correction = monkey
    assert base.ligne("salary_advances", id="avance-1")["status"] == "paid"


def test_statut_apres_modification():
    assert rules.statut_apres_modification("paid", Decimal("500"), Decimal("1200")) == "paid"
    assert rules.statut_apres_modification("approved", Decimal("300"), Decimal("300")) == "paid"
    assert rules.statut_apres_modification("approved", Decimal("300"), Decimal("1000")) == "approved"


# --- Disponible d'un mois passé ---


def test_disponible_d_un_mois_passe_sur_le_mois_entier(monkeypatch):
    monkeypatch.setattr(
        queries,
        "get_reference_net_salary_context",
        lambda _e: {"reference_net_salary": Decimal("917.40")},
    )
    monkeypatch.setattr(queries, "get_outstanding_advances_sum", lambda _e: Decimal("100"))
    aujourd_hui = date.today()
    passe = (aujourd_hui.year - 1, aujourd_hui.month)
    data = queries.build_advance_available("e1", *passe, advance_type="acompte_salaire")
    assert data["mois_complet"] is True
    assert data["days_worked"] == Decimal("30")
    assert data["available_amount"] == Decimal("817.40")
    # Le mois en cours reste au jour du mois.
    courant = queries.build_advance_available(
        "e1", aujourd_hui.year, aujourd_hui.month, advance_type="acompte_salaire"
    )
    assert courant["mois_complet"] is False
    assert courant["days_worked"] == Decimal(str(aujourd_hui.day))
    # Une avance (pas un acompte) garde son plafond de la moitié du net.
    avance = queries.build_advance_available("e1", *passe, advance_type="avance_salaire")
    assert avance["mois_complet"] is False


# --- Les deux générateurs passent par la même retenue ---


def test_les_deux_generateurs_retiennent_par_l_enrichissement():
    racine = Path(__file__).resolve().parents[3] / "app" / "modules" / "payroll" / "documents"
    for nom in ("payslip_generator.py", "payslip_generator_forfait.py"):
        assert "enrich_payslip_after_upsert(" in (racine / nom).read_text(encoding="utf-8"), nom
