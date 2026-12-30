"""Échéances de l'article L. 6315-1 : un an puis quatre ans, état des lieux à huit ans."""

from datetime import date

import pytest

from app.modules.legal_obligations.infrastructure.repository import (
    _compute_status_for_employee,
)

pytestmark = pytest.mark.unit

JOUR = date(2026, 12, 30)


def _statut(embauche, *entretiens, criteres=None, jour=JOUR):
    return _compute_status_for_employee(
        {"id": "e", "first_name": "Camille", "last_name": "EXEMPLE", "hire_date": embauche},
        [
            {"employee_id": "e", "interview_type": t, "status": s, "completed_date": d}
            for t, s, d in entretiens
        ],
        criteres,
        jour,
    )


@pytest.mark.parametrize(
    "embauche, echeance, statut",
    [
        ("2026-06-01", date(2027, 6, 1), "up_to_date"),
        ("2026-02-01", date(2027, 2, 1), "due_soon"),
        # Embauché sous l'ancienne règle : deux ans pour le premier.
        ("2025-09-01", date(2027, 9, 1), "up_to_date"),
        ("2020-01-06", date(2022, 1, 6), "overdue"),
    ],
)
def test_premier_entretien(embauche, echeance, statut):
    ligne = _statut(embauche)
    assert ligne["professional_interview_next_due"] == echeance
    assert ligne["professional_interview_status"] == statut


@pytest.mark.parametrize("nature", ["professional_2ans", "competency_6ans", "return_absence"])
def test_quatre_ans_apres_tout_entretien_de_parcours(nature):
    ligne = _statut("2015-01-05", (nature, "cloture", "2024-03-10"))
    assert ligne["professional_interview_next_due"] == date(2028, 3, 10)
    assert ligne["professional_interview_status"] == "up_to_date"


def test_un_entretien_annuel_ou_pas_encore_tenu_ne_compte_pas():
    ligne = _statut(
        "2020-01-06",
        ("annual_performance", "cloture", "2026-03-10"),
        ("professional_2ans", "planifie", "2026-12-01"),
    )
    assert ligne["professional_interview_status"] == "overdue"


def test_etat_des_lieux_huit_ans_apres_l_embauche_ou_le_precedent():
    assert _statut("2020-01-06")["six_year_next_due"] == date(2028, 1, 6)
    assert _statut("2020-01-06")["six_year_review_status"] == "in_progress"
    assert _statut("2015-01-05")["six_year_review_status"] == "not_validated"
    fait = _statut("2015-01-05", ("competency_6ans", "cloture", "2023-01-05"))
    assert fait["six_year_next_due"] == date(2031, 1, 5)
    assert fait["six_year_review_status"] == "validated"
    # Un état des lieux tenu ne prouve pas qu'une formation a été suivie.
    assert fait["criteria_training_completed"] is False


def test_etat_des_lieux_tenu_hors_de_martine():
    ligne = _statut("2015-01-05", criteres={"criteria_training_completed": True})
    assert ligne["six_year_review_status"] == "validated"


def test_ne_un_29_fevrier():
    ligne = _statut("2028-02-29", jour=date(2028, 3, 1))
    assert ligne["professional_interview_next_due"] == date(2029, 2, 28)
