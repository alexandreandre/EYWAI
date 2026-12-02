"""Corriger ou annuler une avance (lot AV1, 02/12/2026).

Le 02/12, l'équipe a saisi d'un coup les acomptes d'octobre, dont un de
1 027,44 € au lieu de 300 €, et une avance de reprise déjà remboursée chez
l'ancien logiciel restait retenue en octobre. Rien ne se modifiait ; « Rejeter »
n'apparaissait que pour une demande en attente, et un rejet passé par l'API
revivait au recalcul du bulletin.

Contrat :
- « Modifier » corrige le montant et la date de versement tant qu'aucun
  bulletin validé n'a retenu l'avance ; une retenue de brouillon est refaite au
  prochain calcul, la réponse dit quel brouillon régénérer ;
- « Annuler l'avance » vaut pour tout statut : l'avance passe « rejected »
  (contrainte de la colonne), ses retenues de brouillon et ses versements
  partent ; refusé si un bulletin validé l'a retenue ;
- une avance annulée n'est plus jamais retenue : ni un recalcul ni la
  suppression d'un versement ne la font revivre.

Tout passe par une base en mémoire et par le vrai code : enrichissement du
bulletin (la retenue), défaire avant recalcul, service. Données fictives.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.modules.saisies_avances.application import service
from app.modules.saisies_avances.application.annulation import (
    defaire_remboursements_du_bulletin,
)
from app.modules.saisies_avances.application.dto import NotFoundError, ValidationError
from app.modules.saisies_avances.infrastructure.queries import (
    list_advances_with_employee_and_remaining_to_pay,
)
from tests.unit.base_en_memoire import BaseEnMemoire

pytestmark = pytest.mark.unit

SAL, SOC = "salarie-1", "societe-1"
AN = 2026
NET = 2000.0


def _avance(**champs) -> dict:
    ligne = {
        "id": "avance-1",
        "employee_id": SAL,
        "company_id": SOC,
        "status": "paid",
        "advance_type": "acompte_salaire",
        "accounting_account": "4251",
        "requested_amount": 1027.44,
        "approved_amount": 1027.44,
        "remaining_amount": 1027.44,
        "repayment_mode": "single",
        "repayment_months": 1,
        "requested_date": "2026-10-14",
        "payment_date": "2026-10-14",
        "payment_method": "virement",
        "plafond_net_override": False,
        "plafond_net_override_reason": None,
        "prime_reconciled_at": None,
        "created_at": "2026-12-02T14:55:15+00:00",
        "updated_at": "2026-12-02T14:55:15+00:00",
    }
    ligne.update(champs)
    return ligne


def _versement(id_: str = "versement-1", montant: float = 1027.44, jour: str = "2026-10-14") -> dict:
    return {
        "id": id_,
        "advance_id": "avance-1",
        "company_id": SOC,
        "payment_amount": montant,
        "payment_date": jour,
        "proof_file_path": None,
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


@pytest.fixture
def base(monkeypatch):
    memoire = BaseEnMemoire(
        {
            "employees": [{"id": SAL, "company_id": SOC, "first_name": "Prenom", "last_name": "Fictif"}],
            "payslips": [_bulletin(10), _bulletin(11)],
            "salary_advances": [_avance()],
            "salary_advance_payments": [_versement()],
            "salary_advance_repayments": [],
            "salary_seizures": [],
            "salary_seizure_deductions": [],
            "monthly_inputs": [],
        }
    )
    memoire.brancher(monkeypatch)
    # Le plafond habituel ne se lit qu'à la correction du montant : neutre ici,
    # éprouvé à part.
    monkeypatch.setattr(service, "_au_dela_du_plafond_a_la_correction", lambda *_a, **_k: None)
    return memoire


def _calculer(mois: int) -> dict:
    """Génération ou recalcul du bulletin du mois, comme la paie : défaire ce
    que le bulletin avait retenu, puis retenir."""
    payslip_id = f"bulletin-{mois}"
    defaire_remboursements_du_bulletin(payslip_id)
    return service.enrich_payslip({"net_a_payer": NET}, SAL, AN, mois, payslip_id=payslip_id)


def _retenu(donnees: dict) -> float:
    return donnees["remboursements_avances"]["total_rembourse"]


def _avance_en_base(base: BaseEnMemoire) -> dict:
    return base.ligne("salary_advances", id="avance-1")


def _modifier(**champs):
    return service.update_salary_advance(
        "avance-1",
        SimpleNamespace(requested_amount=champs.get("montant"), date_de_versement=champs.get("date")),
    )


# --- Modifier ---


def test_corriger_le_montant_d_un_acompte_verse_en_une_fois(base):
    """1 027,44 € saisis au lieu de 300 € : la demande, l'accord, le reste dû et
    le versement unique suivent ; octobre retient 300 €."""
    reponse = _modifier(montant=300)

    avance = _avance_en_base(base)
    assert (avance["requested_amount"], avance["approved_amount"], avance["remaining_amount"]) == (
        300.0,
        300.0,
        300.0,
    )
    assert avance["status"] == "paid"
    assert base.ligne("salary_advance_payments", id="versement-1")["payment_amount"] == 300.0
    assert reponse["a_regenerer"] is None
    assert reponse["motif_non_modifiable"] is None

    donnees = _calculer(10)
    assert _retenu(donnees) == 300.0
    assert donnees["net_a_payer"] == pytest.approx(NET - 300.0)


def test_retenue_de_brouillon_refaite_au_recalcul_et_dite(base):
    """Octobre (brouillon) a déjà retenu 1 027,44 € : la correction passe, la
    réponse dit de régénérer octobre, et le recalcul retient 300 €, une fois."""
    assert _retenu(_calculer(10)) == pytest.approx(1027.44)

    reponse = _modifier(montant=300)

    assert "octobre 2026" in reponse["a_regenerer"]
    assert "régénérez" in reponse["a_regenerer"]
    assert reponse["retenues_brouillon"] == [{"year": 2026, "month": 10, "montant": Decimal("1027.44")}]

    donnees = _calculer(10)
    assert _retenu(donnees) == 300.0
    avance = _avance_en_base(base)
    assert avance["remaining_amount"] == 0.0
    assert [l["repayment_amount"] for l in base.lignes("salary_advance_repayments")] == [300.0]

    # Novembre n'a plus rien à retenir.
    assert _retenu(_calculer(11)) == 0.0


def test_modifier_refuse_si_un_bulletin_valide_a_retenu_l_avance(base):
    _calculer(10)
    base.ligne("payslips", id="bulletin-10")["status"] = "valide"

    with pytest.raises(ValidationError) as refus:
        _modifier(montant=300)

    assert "bulletin validé d'octobre 2026" in refus.value.message
    assert "mois suivant" in refus.value.message
    assert _avance_en_base(base)["requested_amount"] == 1027.44


def test_corriger_la_date_deplace_le_premier_bulletin_qui_retient(base):
    """Versée le 05/11 et non le 14/10 : octobre ne la retient plus, novembre oui."""
    _modifier(date=date(2026, 11, 5))

    avance = _avance_en_base(base)
    assert (avance["requested_date"], avance["payment_date"]) == ("2026-11-05", "2026-11-05")
    assert base.ligne("salary_advance_payments", id="versement-1")["payment_date"] == "2026-11-05"
    assert _retenu(_calculer(10)) == 0.0
    assert _retenu(_calculer(11)) == pytest.approx(1027.44)


def test_date_refusee_quand_l_avance_est_versee_en_plusieurs_fois(base):
    base.tables["salary_advance_payments"] = [
        _versement("versement-1", 500.0, "2026-10-14"),
        _versement("versement-2", 527.44, "2026-10-20"),
    ]
    with pytest.raises(ValidationError) as refus:
        _modifier(date=date(2026, 11, 5))
    assert "plusieurs fois" in refus.value.message


def test_montant_sous_les_versements_refuse(base):
    base.tables["salary_advance_payments"] = [
        _versement("versement-1", 500.0, "2026-10-14"),
        _versement("versement-2", 527.44, "2026-10-20"),
    ]
    with pytest.raises(ValidationError) as refus:
        _modifier(montant=300)
    assert "dépassent le nouveau montant" in refus.value.message
    assert _avance_en_base(base)["requested_amount"] == 1027.44


def test_rien_a_modifier(base):
    with pytest.raises(ValidationError) as refus:
        _modifier(montant=1027.44)
    assert "Rien à modifier" in refus.value.message


def test_la_trace_du_plafond_suit_le_montant_corrige(base, monkeypatch):
    """Saisi au-delà du plafond habituel (trace posée), corrigé en dessous : la
    trace part. Le versement de l'avance compte dans l'encours : on le retire."""
    base.ligne("salary_advances", id="avance-1").update(
        {"plafond_net_override": True, "plafond_net_override_reason": service.MOTIF_AU_DELA_PAR_LA_RH}
    )
    monkeypatch.undo()
    base.brancher(monkeypatch)
    vus = []

    def disponible(employee_id, annee, mois, advance_type):
        vus.append((employee_id, annee, mois, advance_type))
        # Encours : l'avance elle-même (1 027,44 €) ; reste 0 € de disponible.
        return {"available_amount": 0}

    monkeypatch.setattr(service, "build_advance_available", disponible)

    _modifier(montant=300)
    avance = _avance_en_base(base)
    assert (avance["plafond_net_override"], avance["plafond_net_override_reason"]) == (False, None)
    assert vus == [(SAL, 2026, 10, "acompte_salaire")]

    _modifier(montant=1027.44 + 500)
    assert _avance_en_base(base)["plafond_net_override"] is True


# --- Annuler ---


def test_annuler_un_acompte_verse(base):
    reponse = service.cancel_salary_advance("avance-1", "Saisi deux fois")

    avance = _avance_en_base(base)
    assert (avance["status"], avance["remaining_amount"], avance["rejection_reason"]) == (
        "rejected",
        0,
        "Saisi deux fois",
    )
    assert base.lignes("salary_advance_payments") == []
    assert reponse["a_regenerer"] is None
    assert reponse["motif_non_annulable"] == "Avance déjà annulée."
    assert reponse["motif_non_modifiable"] == "Avance annulée : elle ne se modifie plus."
    assert _retenu(_calculer(10)) == 0.0
    assert _retenu(_calculer(11)) == 0.0


def test_annuler_retire_la_retenue_de_brouillon_et_ne_revit_pas_au_recalcul(base):
    assert _retenu(_calculer(10)) == pytest.approx(1027.44)

    reponse = service.cancel_salary_advance("avance-1")

    assert "octobre 2026" in reponse["a_regenerer"]
    assert base.lignes("salary_advance_repayments") == []
    assert _avance_en_base(base)["rejection_reason"] == "Annulée par la RH"

    for _ in range(2):  # recalculer deux fois laisse tout au même point
        assert _retenu(_calculer(10)) == 0.0
        avance = _avance_en_base(base)
        assert (avance["status"], avance["remaining_amount"]) == ("rejected", 0)


def test_annuler_refuse_si_un_bulletin_valide_a_retenu_l_avance(base):
    _calculer(10)
    base.ligne("payslips", id="bulletin-10")["status"] = "valide"

    with pytest.raises(ValidationError) as refus:
        service.cancel_salary_advance("avance-1")

    assert "bulletin validé d'octobre 2026 (1 027,44 €)" in refus.value.message
    avance = _avance_en_base(base)
    assert avance["status"] == "paid"
    assert len(base.lignes("salary_advance_payments")) == 1
    assert len(base.lignes("salary_advance_repayments")) == 1


@pytest.mark.parametrize("statut", ["pending", "approved"])
def test_annuler_quel_que_soit_le_statut(base, statut):
    base.ligne("salary_advances", id="avance-1")["status"] = statut
    if statut == "pending":
        base.tables["salary_advance_payments"] = []

    service.cancel_salary_advance("avance-1")

    assert _avance_en_base(base)["status"] == "rejected"
    assert _retenu(_calculer(10)) == 0.0


def test_annuler_deux_fois_est_refuse(base):
    service.cancel_salary_advance("avance-1")
    with pytest.raises(ValidationError) as refus:
        service.cancel_salary_advance("avance-1")
    assert refus.value.message == "Avance déjà annulée."


def test_avance_inconnue(base):
    with pytest.raises(NotFoundError):
        service.cancel_salary_advance("avance-x")
    with pytest.raises(NotFoundError):
        service.update_salary_advance("avance-x", SimpleNamespace(requested_amount=1, date_de_versement=None))


def test_avance_de_reprise_deja_remboursee_s_annule(base):
    """Avance de reprise du 01/01 (versée, sans versement ni accord écrits),
    remboursée chez l'ancien logiciel : retenue à tort en octobre. L'annuler,
    motif à l'appui, la retire d'octobre pour de bon."""
    base.tables["salary_advances"] = [
        _avance(
            advance_type="avance_salaire",
            requested_amount=90.90,
            approved_amount=None,
            remaining_amount=90.90,
            requested_date="2026-01-01",
            payment_date=None,
            payment_method=None,
        )
    ]
    base.tables["salary_advance_payments"] = []
    assert _retenu(_calculer(10)) == pytest.approx(90.90)

    reponse = service.cancel_salary_advance("avance-1", "Remboursée chez l'ancien logiciel")

    assert "octobre 2026" in reponse["a_regenerer"]
    assert _retenu(_calculer(10)) == 0.0
    avance = _avance_en_base(base)
    assert (avance["status"], avance["rejection_reason"]) == (
        "rejected",
        "Remboursée chez l'ancien logiciel",
    )


# --- Non-résurrection par les autres chemins ---


def test_un_ancien_rejet_ne_revit_pas_au_recalcul(base):
    """Rejet passé par l'API avant le 02/12 sur une avance déjà retenue en
    brouillon : le recalcul rendait le reste dû et la repassait « versée »."""
    _calculer(10)
    base.ligne("salary_advances", id="avance-1")["status"] = "rejected"

    assert _retenu(_calculer(10)) == 0.0
    avance = _avance_en_base(base)
    assert (avance["status"], float(avance["remaining_amount"])) == ("rejected", 0.0)
    assert base.lignes("salary_advance_repayments") == []


def test_supprimer_le_versement_d_une_avance_annulee_ne_la_fait_pas_revivre(base):
    base.ligne("salary_advances", id="avance-1").update({"status": "rejected", "remaining_amount": 0})

    with patch.object(service, "get_payment_with_advance") as lire:
        lire.return_value = {**_versement(), "advance": dict(_avance_en_base(base))}
        service.delete_advance_payment("versement-1")

    assert _avance_en_base(base)["status"] == "rejected"
    assert base.lignes("salary_advance_payments") == []
    assert _retenu(_calculer(10)) == 0.0


def test_la_jointure_du_versement_lit_le_statut_de_l_avance(base):
    """Sans le statut dans la jointure, la garde ci-dessus ne voyait rien."""
    from app.modules.saisies_avances.infrastructure import queries

    selections = []
    vraie_table = base.table

    def table(nom):
        requete = vraie_table(nom)
        vrai_select = requete.select

        def select(*colonnes, **k):
            selections.append(" ".join(colonnes))
            return vrai_select(*colonnes, **k)

        requete.select = select
        return requete

    with patch.object(queries.supabase, "table", table):
        queries.get_payment_with_advance("versement-1")
    assert any("status" in s.split("advance:")[-1] for s in selections)


# --- La liste de l'écran ---


def test_la_liste_dit_la_date_de_versement_et_ce_qui_est_possible(base):
    base.tables["salary_advances"].append(
        _avance(id="avance-2", status="rejected", remaining_amount=0, requested_date="2026-09-01")
    )
    _calculer(10)

    lignes = {a["id"]: a for a in list_advances_with_employee_and_remaining_to_pay()}

    une = lignes["avance-1"]
    assert str(une["date_de_versement"]) == "2026-10-14"
    assert une["nb_versements"] == 1
    assert une["retenues_brouillon"] == [{"year": 2026, "month": 10, "montant": Decimal("1027.44")}]
    assert une["motif_non_modifiable"] is None and une["motif_non_annulable"] is None

    annulee = lignes["avance-2"]
    assert annulee["motif_non_annulable"] == "Avance déjà annulée."

    base.ligne("payslips", id="bulletin-10")["status"] = "valide"
    une = {a["id"]: a for a in list_advances_with_employee_and_remaining_to_pay()}["avance-1"]
    assert "bulletin validé d'octobre 2026" in une["motif_non_modifiable"]
    assert une["motif_non_annulable"] == une["motif_non_modifiable"]
    assert une["retenues_brouillon"] == []


# --- Règles pures ---


def test_phrase_des_brouillons_a_regenerer():
    from app.modules.saisies_avances.domain.rules import phrase_bulletins_a_regenerer

    assert phrase_bulletins_a_regenerer([], "cette avance") is None
    deux = phrase_bulletins_a_regenerer(
        [{"year": 2026, "month": 11}, {"year": 2026, "month": 10}, {"year": 2026, "month": 10}],
        "cette avance",
    )
    assert deux == (
        "Les bulletins d'octobre 2026 et de novembre 2026 (brouillons) retiennent encore "
        "cette avance : régénérez-les pour que la retenue suive."
    )


def test_corriger_une_demande_en_attente(base):
    base.ligne("salary_advances", id="avance-1").update(
        {"status": "pending", "approved_amount": None, "remaining_amount": 0}
    )
    base.tables["salary_advance_payments"] = []

    _modifier(montant=300, date=date(2026, 10, 20))

    avance = _avance_en_base(base)
    assert (avance["status"], avance["requested_amount"], avance["approved_amount"]) == ("pending", 300.0, None)
    assert (avance["remaining_amount"], avance["requested_date"]) == (0, "2026-10-20")


def test_acompte_sur_prime_solde_ne_se_modifie_plus(base):
    base.ligne("salary_advances", id="avance-1").update(
        {"advance_type": "acompte_prime", "prime_reconciled_at": "2026-11-30T10:00:00+00:00"}
    )
    with pytest.raises(ValidationError) as refus:
        _modifier(montant=300)
    assert "soldé avec la prime" in refus.value.message


def test_reste_du_d_une_reprise_partiellement_remboursee(base):
    """Ce qui a été retenu avant Martine reste retenu : 1 000 € dont 600 € déjà
    remboursés, corrigés à 900 € → 300 € restent dus."""
    base.ligne("salary_advances", id="avance-1").update(
        {"requested_amount": 1000.0, "approved_amount": 1000.0, "remaining_amount": 400.0}
    )
    base.tables["salary_advance_payments"] = []

    _modifier(montant=900)

    assert _avance_en_base(base)["remaining_amount"] == 300.0
