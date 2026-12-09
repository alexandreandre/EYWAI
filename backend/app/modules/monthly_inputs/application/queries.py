"""
Requêtes (cas d'usage lecture) du module monthly_inputs.

Délégation à l'infrastructure (repository, provider catalogue). Pas de DB ni parsing ici.
Comportement identique à api/routers/monthly_inputs.py.
"""

from __future__ import annotations

from app.modules.monthly_inputs.application.dto import ListMonthlyInputsResultDto
from app.modules.monthly_inputs.infrastructure.queries import (
    fiche_pour_le_rachat,
    primes_catalogue_provider,
)
from app.modules.monthly_inputs.infrastructure.repository import (
    monthly_inputs_repository,
)


def _sans_corrections(items: list) -> list:
    """Les régularisations saisies depuis le bulletin se gèrent depuis le bulletin."""
    return [i for i in items if not (isinstance(i, dict) and i.get("correction_ligne"))]


def list_monthly_inputs_by_period(
    year: int, month: int, company_id: str
) -> ListMonthlyInputsResultDto:
    """Saisies du mois pour LA SOCIÉTÉ de l'appelant. Ordre created_at desc."""
    items = _sans_corrections(monthly_inputs_repository.list_by_period(year, month, company_id))
    return ListMonthlyInputsResultDto(items=items)


def list_monthly_inputs_by_employee_period(
    employee_id: str, year: int, month: int, company_id: str
) -> ListMonthlyInputsResultDto:
    """Saisies d'un salarié pour un mois, dans la société de l'appelant."""
    items = _sans_corrections(
        monthly_inputs_repository.list_by_employee_period(employee_id, year, month, company_id)
    )
    return ListMonthlyInputsResultDto(items=items)


def get_primes_catalogue() -> list:
    """Le catalogue de primes (payroll_config, config_key=primes), et le rachat de jours de
    repos du forfait jours, que le moteur connaît sans passer par la base."""
    from app.modules.payroll.engine.rachat_jours_forfait import PRIME_DU_CATALOGUE

    primes = list(primes_catalogue_provider.get_primes_catalogue() or [])
    if not any(isinstance(p, dict) and p.get("id") == PRIME_DU_CATALOGUE["id"] for p in primes):
        primes.append(dict(PRIME_DU_CATALOGUE))
    return primes


def valeur_du_jour_rachete(employee_id: str, company_id: str) -> dict | None:
    """Le prix d'un jour avant majoration, proposé à l'écran : le salaire du mois divisé par
    les jours ouvrés du mois (réglage de la société, comme une absence au bulletin)."""
    from app.modules.payroll.engine.calcul_brut_forfait import JOURS_OUVRES_MOYENS_MOIS
    from app.modules.payroll.engine.rachat_jours_forfait import MAJORATION_MINIMALE
    from app.shared.domain.employment_rules import est_au_forfait_jours

    fiche = fiche_pour_le_rachat(employee_id, company_id)
    if fiche is None:
        return None
    try:
        salaire = float((fiche.get("salaire_de_base") or {}).get("valeur") or 0.0)
        diviseur = float(fiche.get("forfait_jours_ouvres_mois") or 0.0)
    except (AttributeError, TypeError, ValueError):
        salaire = diviseur = 0.0
    if diviseur <= 0:
        diviseur = JOURS_OUVRES_MOYENS_MOIS
    au_forfait = est_au_forfait_jours(fiche)
    return {
        "au_forfait_jours": au_forfait,
        "valeur_jour": round(salaire / diviseur, 2) if au_forfait and salaire > 0 else None,
        "majoration_minimale": round(MAJORATION_MINIMALE * 100, 2),
    }


def bulletins_a_recalculer(
    company_id: str, cibles: list[tuple[str, int, int]]
) -> list[dict]:
    """Parmi (salarié, année, mois), ceux dont le bulletin existe déjà : une saisie
    qui change les rend « À recalculer ». Liste vide si aucun bulletin."""
    par_mois: dict[tuple[int, int], list[str]] = {}
    for employee_id, year, month in cibles:
        ids = par_mois.setdefault((int(year), int(month)), [])
        if str(employee_id) not in ids:
            ids.append(str(employee_id))
    trouves: list[dict] = []
    for (year, month), ids in par_mois.items():
        for employee_id in monthly_inputs_repository.employes_avec_bulletin(
            company_id, year, month, ids
        ):
            trouves.append({"employee_id": employee_id, "year": year, "month": month})
    return trouves


def cible_de_la_saisie(input_id: str, company_id: str) -> tuple[str, int, int] | None:
    """(salarié, année, mois) d'une saisie de la société, None si elle n'existe pas."""
    ligne = monthly_inputs_repository.get_by_id(input_id, company_id)
    if not ligne:
        return None
    return (str(ligne["employee_id"]), int(ligne["year"]), int(ligne["month"]))
