"""
Requêtes de lecture — employees, employee_schedules, repos_compensateur_credits.

Pas de logique métier : uniquement lecture Supabase. Comportement identique à l'ancien routeur.
"""

import calendar
from datetime import date
from typing import Any, Dict, List, Optional

from app.core.database import supabase



def get_employee_hire_date(employee_id: str) -> Optional[str]:
    """Retourne hire_date (iso) pour un employé."""
    r = (
        supabase.table("employees")
        .select("hire_date")
        .eq("id", employee_id)
        .maybe_single()
        .execute()
    )
    return r.data.get("hire_date") if r and r.data else None


def get_employee_statut(employee_id: str) -> Optional[str]:
    """Retourne le statut contractuel (ex. « Cadre au forfait jour »)."""
    r = (
        supabase.table("employees")
        .select("statut")
        .eq("id", employee_id)
        .maybe_single()
        .execute()
    )
    return r.data.get("statut") if r and r.data else None


def get_employee_company_id(employee_id: str) -> Optional[str]:
    r = (
        supabase.table("employees")
        .select("company_id")
        .eq("id", employee_id)
        .maybe_single()
        .execute()
    )
    if r and r.data and r.data.get("company_id"):
        return str(r.data["company_id"])
    return None


def get_employees_hire_dates_batch(
    employee_ids: List[str],
) -> Dict[str, date]:
    """Retourne un mapping employee_id -> hire_date (date) pour une liste d'employés."""
    if not employee_ids:
        return {}
    r = (
        supabase.table("employees")
        .select("id", "hire_date")
        .in_("id", employee_ids)
        .execute()
    )
    result = {}
    for row in (r.data or []) if r else []:
        if row.get("hire_date"):
            h = row["hire_date"]
            result[row["id"]] = date.fromisoformat(h) if isinstance(h, str) else h
    return result


def get_repos_credits_by_employee_year(
    employee_ids: List[str], year: int
) -> Dict[str, float]:
    """Somme des HEURES repos_compensateur_credits par employee_id pour l'année.

    Le crédit COR est nativement en heures ; la colonne `jours` n'en est
    qu'une conversion d'affichage. Le compteur « Repos compensateur » est en
    heures de bout en bout (le pris convertit les journées via le réglage
    société hours_per_rest_day)."""
    if not employee_ids:
        return {}
    credits_resp = (
        supabase.table("repos_compensateur_credits")
        .select("employee_id", "heures")
        .in_("employee_id", employee_ids)
        .eq("year", year)
        .execute()
    )
    result: Dict[str, float] = {}
    for c in (credits_resp.data or []) if credits_resp else []:
        eid = c.get("employee_id")
        result[eid] = result.get(eid, 0.0) + float(c.get("heures", 0) or 0)
    return result


def get_planned_calendar(
    employee_id: str, year: int, month: int
) -> List[Dict[str, Any]]:
    """Retourne planned_calendar.calendrier_prevu pour un mois."""
    response = (
        supabase.table("employee_schedules")
        .select("planned_calendar")
        .match({"employee_id": employee_id, "year": year, "month": month})
        .maybe_single()
        .execute()
    )
    if response and response.data and response.data.get("planned_calendar"):
        return response.data["planned_calendar"].get("calendrier_prevu", [])
    return []


def list_absence_requests_validated_for_cp(
    employee_id: str, exclude_request_id: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Demandes validées de type conge_paye pour un employé (pour calcul jours_payes)."""
    query = (
        supabase.table("absence_requests")
        .select("selected_days", "jours_payes")
        .eq("employee_id", employee_id)
        .eq("type", "conge_paye")
        .eq("status", "validated")
    )
    if exclude_request_id:
        query = query.neq("id", exclude_request_id)
    result = query.execute()
    return (result.data or []) if result else []


def dernier_bulletin_repris(employee_id: str) -> Optional[tuple[date, Dict[str, Any]]]:
    """Le dernier bulletin repris de l'ancien logiciel : la fin de son mois et ses
    compteurs de congés ; None s'il n'y en a pas."""
    r = (
        supabase.table("payslips")
        .select("year, month, soldes:payslip_data->pied_de_page->solde_conges")
        .eq("employee_id", employee_id)
        .eq("origine", "importe")
        .order("year", desc=True)
        .order("month", desc=True)
        .limit(1)
        .execute()
    )
    ligne = r.data[0] if r and r.data else None
    if not isinstance(ligne, dict) or not isinstance(ligne.get("soldes"), dict):
        return None
    annee, mois = int(ligne["year"]), int(ligne["month"])
    return date(annee, mois, calendar.monthrange(annee, mois)[1]), ligne["soldes"]
