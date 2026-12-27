"""Repository modulation."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from app.core.database import supabase
from app.modules.modulation.domain.entities import (
    ModulationSettings,
    WeekScheduleTemplate,
)

logger = logging.getLogger(__name__)


def _row_to_settings(row: dict[str, Any]) -> ModulationSettings:
    cycle_start = row.get("cycle_start_week_iso")
    if isinstance(cycle_start, str):
        from datetime import date

        cycle_start = date.fromisoformat(cycle_start[:10])
    theoretical = row.get("theoretical_annual_hours")
    franchise = row.get("hs_franchise_hours_per_period")
    max_bal = row.get("max_account_balance_hours")
    franchise_period = row.get("hs_franchise_period") or "month"
    credit_source = row.get("account_credit_source") or "overtime_only"
    debit_timing = row.get("recovery_debit_timing") or "on_validation"
    if franchise_period not in ("month", "pay_period"):
        franchise_period = "month"
    if credit_source not in ("overtime_only", "surplus_over_modulated"):
        credit_source = "overtime_only"
    if debit_timing not in ("on_validation", "on_payroll"):
        debit_timing = "on_validation"
    hs_policy = row.get("hs_routing_policy") or "franchise"
    if hs_policy not in ("pay_all", "account_all", "franchise", "manual"):
        hs_policy = "franchise"
    return ModulationSettings(
        enabled=bool(row.get("enabled")),
        reference_period_months=int(row.get("reference_period_months") or 12),
        average_weekly_hours=float(row.get("average_weekly_hours") or 35),
        weekly_high_hours=float(row.get("weekly_high_hours") or 37),
        weekly_low_hours=float(row.get("weekly_low_hours") or 32),
        high_weeks_per_cycle=int(row.get("high_weeks_per_cycle") or 1),
        low_weeks_per_cycle=int(row.get("low_weeks_per_cycle") or 1),
        cycle_start_week_iso=cycle_start,
        pay_smoothed=bool(row.get("pay_smoothed", True)),
        weekly_cap_hours=float(row.get("weekly_cap_hours") or 44),
        theoretical_annual_hours=(
            float(theoretical) if theoretical is not None else None
        ),
        hour_account_enabled=bool(row.get("hour_account_enabled", False)),
        hs_franchise_hours_per_period=(
            float(franchise) if franchise is not None else None
        ),
        hs_franchise_period=franchise_period,
        max_account_balance_hours=float(max_bal) if max_bal is not None else None,
        account_credit_source=credit_source,
        recovery_absence_enabled=bool(row.get("recovery_absence_enabled", True)),
        recovery_debit_timing=debit_timing,
        hs_routing_policy=hs_policy,
    )


def get_modulation_settings_row(company_id: str) -> dict[str, Any] | None:
    resp = (
        supabase.table("company_modulation_settings")
        .select("*")
        .eq("company_id", company_id)
        .limit(1)
        .execute()
    )
    rows = resp.data or []
    return rows[0] if rows else None


def get_modulation_settings(company_id: str) -> ModulationSettings:
    row = get_modulation_settings_row(company_id)
    if not row:
        return ModulationSettings()
    return _row_to_settings(row)


#: Les règles qu'un salarié peut suivre à la place de celle de la société
#: (`employees.hs_routing_override`) ; null : la règle de la société.
REGLES_DU_SALARIE = ("pay_all", "account_all")


def _regle_lue(valeur: Any) -> str | None:
    return valeur if valeur in REGLES_DU_SALARIE else None


class RegleHeuresSupIndisponible(RuntimeError):
    """La colonne `employees.hs_routing_override` n'existe pas encore en base."""


def _colonne_absente(exc: Exception) -> bool:
    """Colonne inconnue de Postgres (42703) ou du cache de PostgREST (PGRST204) :
    le code est déployé avant la migration. Toute autre erreur doit remonter."""
    return str(getattr(exc, "code", "") or "") in ("42703", "PGRST204")


def get_hs_routing_override(employee_id: str) -> str | None:
    """La règle des heures sup propre au salarié (« toujours payées » ou
    « toujours au compteur ») ; None : il suit la règle de la société.

    Colonne pas encore créée (code déployé avant la migration) : la règle de
    la société, comme avant le réglage, et le journal le dit. Toute autre
    erreur remonte : un bulletin ne se calcule pas sur une règle devinée."""
    try:
        resp = (
            supabase.table("employees")
            .select("hs_routing_override")
            .eq("id", employee_id)
            .limit(1)
            .execute()
        )
    except Exception as exc:
        if not _colonne_absente(exc):
            raise
        logger.warning(
            "Règle des heures sup du salarié : colonne absente (%s), règle de la société",
            employee_id,
        )
        return None
    rows = resp.data or []
    return _regle_lue(rows[0].get("hs_routing_override")) if rows else None


def list_hs_routing_overrides(company_id: str, *, sans_partis: bool = False) -> dict[str, str]:
    """Les salariés de la société qui suivent leur propre règle d'heures sup
    (`sans_partis` : ceux qui n'ont pas quitté la société)."""
    try:
        requete = (
            supabase.table("employees")
            .select("id, hs_routing_override")
            .eq("company_id", company_id)
        )
        if sans_partis:
            requete = requete.neq("employment_status", "parti")
        resp = requete.execute()
    except Exception as exc:
        if not _colonne_absente(exc):
            raise
        logger.warning(
            "Règles des heures sup des salariés : colonne absente (%s), règle de la société",
            company_id,
        )
        return {}
    out: dict[str, str] = {}
    for row in resp.data or []:
        regle = _regle_lue(row.get("hs_routing_override"))
        if regle:
            out[str(row["id"])] = regle
    return out


def set_hs_routing_override(company_id: str, employee_id: str, regle: str | None) -> bool:
    """Pose (ou retire, avec None) la règle propre au salarié ; False si aucun
    salarié de cette société ne porte cet identifiant."""
    if regle is not None and regle not in REGLES_DU_SALARIE:
        raise ValueError(f"Règle inconnue : {regle}")
    try:
        resp = (
            supabase.table("employees")
            .update({"hs_routing_override": regle})
            .eq("id", employee_id)
            .eq("company_id", company_id)
            .execute()
        )
    except Exception as exc:
        if _colonne_absente(exc):
            raise RegleHeuresSupIndisponible() from exc
        raise
    return bool(resp.data or [])


def upsert_modulation_settings(
    company_id: str, data: dict[str, Any]
) -> ModulationSettings:
    now = datetime.now(timezone.utc).isoformat()
    row = {"company_id": company_id, **data, "updated_at": now}
    existing = get_modulation_settings_row(company_id)
    if existing:
        supabase.table("company_modulation_settings").update(row).eq(
            "company_id", company_id
        ).execute()
    else:
        row["created_at"] = now
        supabase.table("company_modulation_settings").insert(row).execute()
    return get_modulation_settings(company_id)


def list_week_templates(company_id: str) -> list[WeekScheduleTemplate]:
    resp = (
        supabase.table("company_week_schedule_templates")
        .select("*")
        .eq("company_id", company_id)
        .eq("is_active", True)
        .order("name")
        .execute()
    )
    out: list[WeekScheduleTemplate] = []
    for row in resp.data or []:
        tier = row.get("modulation_tier") or "neutral"
        if tier not in ("high", "low", "neutral"):
            tier = "neutral"
        out.append(
            WeekScheduleTemplate(
                id=str(row["id"]),
                company_id=str(row["company_id"]),
                name=row.get("name") or "",
                weekly_hours=float(row.get("weekly_hours") or 35),
                day_configs=row.get("day_configs") or [],
                modulation_tier=tier,
                is_active=bool(row.get("is_active", True)),
                team_id=str(row["team_id"]) if row.get("team_id") else None,
                description=row.get("description"),
            )
        )
    return out


def upsert_week_template(
    company_id: str, payload: dict[str, Any], template_id: str | None = None
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    row = {**payload, "company_id": company_id, "updated_at": now}
    if template_id:
        supabase.table("company_week_schedule_templates").update(row).eq(
            "id", template_id
        ).execute()
        resp = (
            supabase.table("company_week_schedule_templates")
            .select("*")
            .eq("id", template_id)
            .limit(1)
            .execute()
        )
        return (resp.data or [{}])[0]
    row["created_at"] = now
    resp = (
        supabase.table("company_week_schedule_templates").insert(row).execute()
    )
    return (resp.data or [{}])[0]


def delete_week_template(company_id: str, template_id: str) -> None:
    supabase.table("company_week_schedule_templates").update(
        {"is_active": False, "updated_at": datetime.now(timezone.utc).isoformat()}
    ).eq("company_id", company_id).eq("id", template_id).execute()


def upsert_employee_counter(
    company_id: str,
    employee_id: str,
    year: int,
    theoretical: float,
    actual: float,
    balance: float,
    *,
    account_balance_hours: float | None = None,
    period_credited_hours: float | None = None,
    period_paid_hours: float | None = None,
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    row: dict[str, Any] = {
        "company_id": company_id,
        "employee_id": employee_id,
        "year": year,
        "theoretical_hours": theoretical,
        "actual_hours": actual,
        "balance_hours": balance,
        "updated_at": now,
    }
    if account_balance_hours is not None:
        row["account_balance_hours"] = account_balance_hours
    if period_credited_hours is not None:
        row["period_credited_hours"] = period_credited_hours
    if period_paid_hours is not None:
        row["period_paid_hours"] = period_paid_hours
    resp = (
        supabase.table("employee_modulation_counters")
        .select("id")
        .eq("employee_id", employee_id)
        .eq("year", year)
        .limit(1)
        .execute()
    )
    if resp.data:
        supabase.table("employee_modulation_counters").update(row).eq(
            "employee_id", employee_id
        ).eq("year", year).execute()
    else:
        supabase.table("employee_modulation_counters").insert(row).execute()


def list_employee_counters(company_id: str, year: int) -> list[dict[str, Any]]:
    resp = (
        supabase.table("employee_modulation_counters")
        .select("*, employees(first_name, last_name)")
        .eq("company_id", company_id)
        .eq("year", year)
        .execute()
    )
    return resp.data or []


def insert_movement(row: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    payload = {**row, "created_at": now, "updated_at": now}
    resp = supabase.table("employee_modulation_movements").insert(payload).execute()
    return (resp.data or [{}])[0]


def list_movements(
    employee_id: str,
    year: int | None = None,
    *,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    query = (
        supabase.table("employee_modulation_movements")
        .select("*")
        .eq("employee_id", employee_id)
        .order("created_at", desc=True)
        .range(offset, offset + max(0, limit - 1))
    )
    if year is not None:
        query = query.eq("year", year)
    resp = query.execute()
    return resp.data or []


def list_movements_for_employee(employee_id: str) -> list[dict[str, Any]]:
    """Tous les mouvements du salarié, toutes années : le solde se reporte."""
    resp = (
        supabase.table("employee_modulation_movements")
        .select("*")
        .eq("employee_id", employee_id)
        .execute()
    )
    return resp.data or []


def list_compteurs_des_bulletins(employee_id: str) -> list[tuple[tuple[int, int], dict[str, Any]]]:
    """Le compteur de modulation que chaque bulletin du salarié garde : ((année,
    mois), détail). Le bulletin du contrat rangé d'un mois partagé n'en a pas."""
    resp = (
        supabase.table("payslips")
        .select("year, month, compteur:payslip_data->modulation_account->compteur_reporte")
        .eq("employee_id", employee_id)
        .is_("contract_period_id", "null")
        .execute()
    )
    return [
        ((int(ligne["year"]), int(ligne["month"])), ligne["compteur"])
        for ligne in resp.data or []
        if isinstance(ligne.get("compteur"), dict)
    ]


def list_movements_for_employees(employee_ids: list[str]) -> list[dict[str, Any]]:
    """Tous les mouvements de plusieurs salariés, en une lecture paginée."""
    if not employee_ids:
        return []
    lignes: list[dict[str, Any]] = []
    debut = 0
    pas = 1000
    while True:
        resp = (
            supabase.table("employee_modulation_movements")
            .select("*")
            .in_("employee_id", employee_ids)
            .order("id")
            .range(debut, debut + pas - 1)
            .execute()
        )
        page = resp.data or []
        lignes.extend(page)
        if len(page) < pas:
            return lignes
        debut += pas


def get_franchise_consumed_in_period(
    employee_id: str,
    year: int,
    month: int,
) -> float:
    resp = (
        supabase.table("employee_modulation_movements")
        .select("hours")
        .eq("employee_id", employee_id)
        .eq("year", year)
        .eq("month", month)
        .eq("movement_type", "credit_hs")
        .in_("status", ["validated", "applied_payroll"])
        .execute()
    )
    return round(
        sum(float(r.get("hours") or 0) for r in (resp.data or [])),
        2,
    )


def supprimer_credits_de_paie(employee_id: str, year: int, month: int) -> list[dict[str, Any]]:
    """Retire les heures sup que la paie du mois a créditées au compte.

    Seule la paie crée des mouvements `payroll_auto` (crédit d'heures sup, ou
    variation du compteur de modulation reporté) : ceux saisis à la main par
    les RH (`manual_rh`) et les récupérations (`absence`) restent.
    """
    resp = (
        supabase.table("employee_modulation_movements")
        .delete()
        .eq("employee_id", employee_id)
        .eq("year", year)
        .eq("month", month)
        .in_("movement_type", ["credit_hs", "adjustment"])
        .eq("source", "payroll_auto")
        .execute()
    )
    return resp.data or []


def insert_movements(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Plusieurs mouvements en un seul appel : tous ou aucun."""
    now = datetime.now(timezone.utc).isoformat()
    payload = [{**row, "created_at": now, "updated_at": now} for row in rows]
    resp = supabase.table("employee_modulation_movements").insert(payload).execute()
    return resp.data or []


def annees_de_compteur(employee_id: str) -> list[int]:
    """Les années pour lesquelles le salarié a une ligne de compteur."""
    resp = (
        supabase.table("employee_modulation_counters")
        .select("year")
        .eq("employee_id", employee_id)
        .execute()
    )
    return sorted({int(r["year"]) for r in (resp.data or [])})


def est_au_forfait_jours(employee_id: str) -> bool:
    resp = (
        supabase.table("employees")
        .select("is_forfait_jour")
        .eq("id", employee_id)
        .limit(1)
        .execute()
    )
    rows = resp.data or []
    return bool(rows and rows[0].get("is_forfait_jour"))


def annuler_mouvements_de_reference(
    reference_id: str, movement_type: str
) -> list[dict[str, Any]]:
    """Passe à « cancelled » les mouvements actifs liés à une demande."""
    now = datetime.now(timezone.utc).isoformat()
    resp = (
        supabase.table("employee_modulation_movements")
        .update({"status": "cancelled", "updated_at": now})
        .eq("reference_id", reference_id)
        .eq("movement_type", movement_type)
        .in_("status", ["pending", "validated", "applied_payroll"])
        .execute()
    )
    return resp.data or []


def marquer_remplaces(movement_ids: list[str], remplace_par: str) -> list[dict[str, Any]]:
    """Passe « remplacés » (« cancelled ») les mouvements d'un solde repris, en
    un seul appel : tous ou aucun. Ils restent, hors du solde, pour la trace ;
    leur métadonnée d'avant est copiée dans le mouvement qui les remplace."""
    if not movement_ids:
        return []
    now = datetime.now(timezone.utc).isoformat()
    resp = (
        supabase.table("employee_modulation_movements")
        .update(
            {
                "status": "cancelled",
                "metadata": {"remplace_par": remplace_par, "remplace_le": now},
                "updated_at": now,
            }
        )
        .in_("id", movement_ids)
        .in_("status", ["validated", "applied_payroll"])
        .execute()
    )
    return resp.data or []


def mouvements_par_ids(movement_ids: list[str]) -> list[dict[str, Any]]:
    """Les lignes demandées (id, statut, métadonnée), relues en base : l'état
    réel après une écriture dont la réponse s'est perdue."""
    if not movement_ids:
        return []
    resp = (
        supabase.table("employee_modulation_movements")
        .select("id, status, metadata")
        .in_("id", movement_ids)
        .execute()
    )
    return resp.data or []


def annuler_mouvement(movement_id: str, metadata: dict[str, Any]) -> list[dict[str, Any]]:
    """Un mouvement qui n'a pas pu prendre effet : annulé, gardé pour la trace.
    Rend la ligne annulée (vide si rien n'a été annulé)."""
    now = datetime.now(timezone.utc).isoformat()
    resp = (
        supabase.table("employee_modulation_movements")
        .update({"status": "cancelled", "metadata": metadata, "updated_at": now})
        .eq("id", movement_id)
        .in_("status", ["validated", "applied_payroll"])
        .execute()
    )
    return resp.data or []


def remettre_mouvements(lignes: list[dict[str, Any]]) -> int:
    """Remet des mouvements passés « remplacés » dans leur état d'avant (statut
    et métadonnée lus avant le remplacement). Rend le nombre remis."""
    now = datetime.now(timezone.utc).isoformat()
    remis = 0
    for ligne in lignes:
        resp = (
            supabase.table("employee_modulation_movements")
            .update(
                {
                    "status": ligne.get("status") or "validated",
                    "metadata": ligne.get("metadata") or {},
                    "updated_at": now,
                }
            )
            .eq("id", str(ligne["id"]))
            .eq("status", "cancelled")
            .execute()
        )
        remis += len(resp.data or [])
    return remis


def annuler_paiements_du_mois(
    employee_id: str, year: int, month: int
) -> list[dict[str, Any]]:
    """Passe à « cancelled » les paiements de solde du mois."""
    now = datetime.now(timezone.utc).isoformat()
    resp = (
        supabase.table("employee_modulation_movements")
        .update({"status": "cancelled", "updated_at": now})
        .eq("employee_id", employee_id)
        .eq("year", year)
        .eq("month", month)
        .eq("movement_type", "debit_payout")
        .in_("status", ["pending", "validated", "applied_payroll"])
        .execute()
    )
    return resp.data or []


def mark_movements_applied_payroll(movement_ids: list[str]) -> None:
    if not movement_ids:
        return
    now = datetime.now(timezone.utc).isoformat()
    supabase.table("employee_modulation_movements").update(
        {"status": "applied_payroll", "updated_at": now}
    ).in_("id", movement_ids).execute()


def count_pending_movements(company_id: str) -> int:
    resp = (
        supabase.table("employee_modulation_movements")
        .select("id", count="exact")
        .eq("company_id", company_id)
        .eq("status", "pending")
        .execute()
    )
    return int(resp.count or 0)


def count_employees_over_balance_cap(company_id: str, year: int) -> int:
    """Salariés dont le solde compte dépasse le plafond entreprise (si configuré)."""
    settings = get_modulation_settings(company_id)
    if not settings.hour_account_enabled or settings.max_account_balance_hours is None:
        return 0
    cap = float(settings.max_account_balance_hours)
    counters = list_employee_counters(company_id, year)
    return sum(
        1
        for row in counters
        if float(row.get("account_balance_hours") or 0) > cap
    )
