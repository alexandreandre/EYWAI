"""Prolonger le CDD de la fiche, ou le passer en CDI : vérification, puis une écriture.

Règles : `domain/contrat_en_cours.py`. L'écriture passe par `update_employee`, le point
de passage de toutes les mises à jour de la fiche : il fusionne les spécificités et
pose la note DSN d'un changement de nature (bloc 41).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pydantic import BaseModel

from app.core.database import supabase
from app.modules.employees.application.commands import update_employee
from app.modules.employees.application.queries import get_employee_by_id
from app.modules.employees.domain.contrat_en_cours import (
    ecritures_passage_cdi,
    ecritures_prolongation,
    message_passage_cdi,
    message_prolongation,
    verifier_passage_cdi,
    verifier_prolongation,
)

COLONNES_FICHE = (
    "id, company_id, employment_status, hire_date, date_debut_execution, contract_type, "
    "contract_end_date, specificites_paie, classification_conventionnelle"
)


class GesteRefuse(ValueError):
    """La demande ne peut pas être enregistrée (→ 400). Rien n'est écrit."""


class ProlongationIn(BaseModel):
    nouvelle_fin: date
    date_avenant: date


class PassageCdiIn(BaseModel):
    date_effet: date


def _lire(employee_id: str, company_id: str) -> dict[str, Any]:
    fiches = (
        supabase.table("employees")
        .select(COLONNES_FICHE)
        .eq("id", employee_id)
        .eq("company_id", company_id)
        .limit(1)
        .execute()
        .data
    )
    if not fiches:
        raise GesteRefuse("Salarié introuvable dans cette société.")
    return dict(fiches[0])


def prolonger(
    employee_id: str, company_id: str, corps: ProlongationIn, *, aujourd_hui: date | None = None
) -> dict[str, Any]:
    fiche = _lire(employee_id, company_id)
    verdict = verifier_prolongation(fiche, corps.nouvelle_fin, corps.date_avenant)
    if verdict.refus:
        raise GesteRefuse(verdict.refus)
    update_employee(
        employee_id,
        ecritures_prolongation(
            fiche, corps.nouvelle_fin, corps.date_avenant, aujourd_hui=aujourd_hui or date.today()
        ),
    )
    return {
        "message": message_prolongation(corps.nouvelle_fin, verdict.rang),
        "avertissements": list(verdict.avertissements),
        "employee": get_employee_by_id(employee_id, company_id),
    }


def passer_en_cdi(
    employee_id: str, company_id: str, corps: PassageCdiIn, *, aujourd_hui: date | None = None
) -> dict[str, Any]:
    fiche = _lire(employee_id, company_id)
    verdict = verifier_passage_cdi(fiche, corps.date_effet)
    if verdict.refus:
        raise GesteRefuse(verdict.refus)
    update_employee(
        employee_id,
        ecritures_passage_cdi(fiche, corps.date_effet, aujourd_hui=aujourd_hui or date.today()),
    )
    return {
        "message": message_passage_cdi(corps.date_effet),
        "avertissements": list(verdict.avertissements),
        "employee": get_employee_by_id(employee_id, company_id),
    }
