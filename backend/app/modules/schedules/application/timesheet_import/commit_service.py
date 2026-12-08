"""Commit async batch import pointages (pattern DSN)."""

from __future__ import annotations

import calendar as cal_mod
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

from app.modules.schedules.application.exceptions import ScheduleAppError
from app.modules.schedules.application.persist_timesheet import (
    _merge_days,
    jours_a_heures_negatives,
)
from app.modules.schedules.application.schedule_import_audit import (
    record_schedule_import_run,
)
from app.modules.schedules.application.service import get_employee_company_and_statut
from app.modules.schedules.application.punch_accounting_service import (
    enregistrer_heures_en_plus_a_valider,
)
from app.modules.schedules.domain.arrondi_pointages import ReglageArrondi, reglage_arrondi
from app.modules.schedules.domain.punch_accounting_entities import (
    PunchAccountingSettings,
)
from app.modules.schedules.domain.punch_accounting_rules import (
    heures_du_releve_dans_la_tolerance,
)
from app.modules.schedules.domain.rules import coerce_jour
from app.modules.admin_import.infrastructure import repository as admin_repo
from app.modules.schedules.infrastructure.arrets_valides import arrets_valides_reader
from app.modules.schedules.infrastructure.repository import schedule_repository
from app.modules.schedules.application.timesheet_import.arrondi_du_lot import (
    ArrondiDuLot,
    lot_avec_horaires,
)
from app.modules.schedules.application.timesheet_import.reimport_service import (
    GardesDesFichiers,
)
from app.modules.schedules.infrastructure.timesheet_import_repository import (
    timesheet_import_repository,
)
from app.modules.schedules.schemas.ai import AiCalendarProposalResponse, AiDayEntry
from app.modules.schedules.schemas.persist import (
    PersistTimesheetEmployee,
    PersistTimesheetRequest,
)
from app.modules.schedules.schemas.timesheet_import import TimesheetImportCommitRequest
from app.shared.domain.employment_rules import est_au_forfait_jours, is_forfait_jour
from app.shared.domain.pluriel import accord, pluriel

logger = logging.getLogger(__name__)


class CommitCancelled(Exception):
    """Levée quand l'utilisateur a demandé l'annulation du commit en cours."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _default_type_for_day(year: int, month: int, jour: int) -> str:
    from datetime import date

    wd = date(year, month, jour).weekday()
    return "weekend" if wd >= 5 else "travail"


def _jours_importes_en_conflit(
    year: int,
    month: int,
    calendrier_prevu: list,
    reel_days: List[AiDayEntry],
    arrets_valides: List[Dict[str, Any]] | None = None,
) -> List[Dict[str, Any]]:
    """Les jours de CET import qui portent des heures un jour d'arrêt ou d'absence
    non travaillée au prévu (après fusion), week-ends d'arrêt validé compris :
    signalés, pas refusés."""
    from app.modules.schedules.domain.conflits_arret import jours_en_conflit

    conflits = jours_en_conflit(
        [
            {**e, "annee": year, "mois": month}
            for e in calendrier_prevu or []
            if isinstance(e, dict)
        ],
        [
            {"annee": year, "mois": month, "jour": d.jour, "heures_faites": d.heures}
            for d in reel_days
        ],
        arrets_valides,
    )
    return [
        {"annee": year, "mois": month, "jour": c.jour, "heures": c.heures_saisies}
        for c in conflits
    ]


def _arrets_des_mois(
    employee_ids: List[str], mois: List[tuple[int, int]]
) -> Dict[str, List[Dict[str, Any]]]:
    """Les arrêts validés des salariés sur les mois écrits, en une lecture.

    Illisibles : l'import continue sans eux (avertissement) ; il ne signale
    alors que ce que le type prévu suffit à voir. La génération, elle, refusera.
    """
    from datetime import date

    if not employee_ids or not mois:
        return {}
    premier, dernier = min(mois), max(mois)
    try:
        return arrets_valides_reader.par_salarie(
            employee_ids,
            date(premier[0], premier[1], 1),
            date(dernier[0], dernier[1], cal_mod.monthrange(dernier[0], dernier[1])[1]),
        )
    except Exception as exc:  # noqa: BLE001 — signalement seulement
        logger.warning(
            "Import : arrêts validés illisibles, signalement sans les week-ends d'arrêt — %s",
            exc,
        )
        return {}


def _par_salarie(
    conflits: List[tuple[str, List[Dict[str, Any]]]],
) -> List[Dict[str, Any]]:
    """`[{employee_id, jours: [{annee, mois, jour, heures}]}]`, un salarié une fois,
    ses jours de tous les mois triés par date."""
    jours_par_salarie: Dict[str, List[Dict[str, Any]]] = {}
    for employee_id, jours in conflits:
        if jours:
            jours_par_salarie.setdefault(employee_id, []).extend(jours)
    return [
        {
            "employee_id": employee_id,
            "jours": sorted(jours, key=lambda j: (j["annee"], j["mois"], j["jour"])),
        }
        for employee_id, jours in jours_par_salarie.items()
    ]


def begin_commit_batch(
    batch_id: str,
    *,
    company_id: str,
    request: TimesheetImportCommitRequest,
) -> bool:
    batch = timesheet_import_repository.get_batch(batch_id, company_id=company_id)
    if not batch:
        raise ScheduleAppError("validation", "Batch introuvable.", status_code=404)
    status = batch.get("status")
    if status == "committed":
        raise ScheduleAppError("validation", "Ce batch a déjà été validé.", status_code=409)
    if status == "committing":
        return False

    file_hash = batch.get("file_hash")
    if file_hash:
        timesheet_import_repository.release_committed_file_hash_lock(
            company_id,
            str(file_hash),
            keep_batch_id=batch_id,
        )

    summary = batch.get("summary_json") or {}
    timesheet_import_repository.update_batch(
        batch_id,
        {
            "status": "committing",
            "summary_json": {
                **summary,
                "commit_request": request.model_dump(),
                "commit_progress": {"phase": "starting", "employees_done": 0},
            },
        },
    )
    return True


def _employees_from_batch(
    batch: Dict[str, Any],
    *,
    filter_ids: Optional[List[str]] = None,
) -> List[PersistTimesheetEmployee]:
    preview = batch.get("preview_json") or {}
    proposal = AiCalendarProposalResponse.model_validate(preview)
    allowed: Optional[Set[str]] = set(filter_ids) if filter_ids else None
    # Un même employé peut apparaître dans plusieurs entrées de la proposition
    # (ex: import multi-fichiers où il figure sur plusieurs relevés). On fusionne
    # ses jours par employee_id, sinon l'upsert Supabase reçoit deux fois la même
    # clé (employee_id, year, month) dans la même commande et échoue.
    by_employee_id: Dict[str, List[AiDayEntry]] = {}
    for emp in proposal.employees:
        if not emp.employee_id or not emp.days:
            continue
        if emp.review_status == "error":
            continue
        if allowed is not None and emp.employee_id not in allowed:
            continue
        # Le jour entier : ses notes (heures en plus à valider) servent après
        # l'écriture ; le planning, lui, n'en garde que type et heures.
        by_employee_id.setdefault(emp.employee_id, []).extend(
            d.model_copy() for d in emp.days
        )
    return [
        PersistTimesheetEmployee(employee_id=employee_id, days=days)
        for employee_id, days in by_employee_id.items()
    ]


def _marques_absent_doublees(
    prevu_days: List[Any], reel_days: List[Any], refuses: List[Dict[str, Any]]
) -> int:
    """Jours cochés « absent » écrits au prévu ET au réel : un seul jour écrit."""
    from app.modules.schedules.domain.absent_a_typer import TYPE_ABSENT_A_TYPER

    jours_reel = {d.jour for d in reel_days}
    jours_refuses = {w.get("jour") for w in refuses}
    return sum(
        1
        for d in prevu_days
        if d.type == TYPE_ABSENT_A_TYPER and d.jour in jours_reel and d.jour not in jours_refuses
    )


def _en_jours_si_forfait(
    days: List[AiDayEntry],
    forfait: bool,
    prevu: Optional[List[Dict[str, Any]]] = None,
) -> List[AiDayEntry]:
    """Au forfait jours, un jour importé vaut 1 (prévu ou travaillé), jamais des heures.

    Le moteur du forfait lit 1 = jour prévu / travaillé : un réel à 7 h face à un
    prévu à 1 devenait une absence injustifiée. Comme `update_actual_hours` à
    l'écran ; un 0 reste 0, un jour sans valeur reste sans valeur.

    Avec `prevu` (le planning du mois), un réel tombant sur un jour prévu autre
    que travaillé (arrêt, congé, chômé) garde ses heures : à 1, le moteur y
    verrait un jour travaillé et l'arrêt disparaîtrait du bulletin ; l'import le
    signale déjà en conflit.
    """
    if not forfait:
        return days
    types_prevus: Dict[int, str] = {}
    for entree in prevu or []:
        try:
            types_prevus[int(entree.get("jour"))] = str(entree.get("type") or "travail")
        except (TypeError, ValueError):
            continue
    return [
        d.model_copy(update={"heures": 1.0})
        if isinstance(d.heures, (int, float))
        and d.heures > 0
        and types_prevus.get(int(d.jour), "travail") == "travail"
        else d
        for d in days
    ]


def _au_forfait_par_statut(employee_ids: List[str]) -> Set[str]:
    """Salariés au forfait jours, sur le statut effectif (case comprise)."""
    return {
        e for e in dict.fromkeys(employee_ids)
        if is_forfait_jour(get_employee_company_and_statut(e)[1])
    }


def _planning_par_defaut(year: int, month: int) -> List[Dict[str, Any]]:
    return [
        {
            "jour": j,
            "type": _default_type_for_day(year, month, j),
            "heures_prevues": None,
        }
        for j in range(1, cal_mod.monthrange(year, month)[1] + 1)
    ]


def _reglage_de_pointage(company_id: str) -> PunchAccountingSettings:
    """Le réglage de pointage de la société, lu une fois par enregistrement."""
    from app.modules.schedules.infrastructure import punch_accounting_repository

    return punch_accounting_repository.get_settings(company_id)


def _reglage_d_arrondi(company_id: str) -> ReglageArrondi | None:
    """L'arrondi des arrivées et des départs de la société, ou None (rien ne change)."""
    from app.modules.companies.infrastructure.repository import company_repository
    from app.modules.schedules.infrastructure import punch_accounting_repository

    settings = company_repository.get_settings(company_id)
    if reglage_arrondi(settings) is None:
        return None
    return reglage_arrondi(
        settings, [s.entry_minutes for s in punch_accounting_repository.list_slots(company_id)]
    )


def _arrondi_du_lot(
    company_id: str, employees: Iterable[PersistTimesheetEmployee]
) -> ArrondiDuLot | None:
    """L'arrondi à appliquer au lot, réglage lu une fois par enregistrement ; un lot
    sans aucune arrivée ni départ n'en a pas besoin."""
    if not lot_avec_horaires(employees):
        return None
    reglage = _reglage_d_arrondi(company_id)
    return ArrondiDuLot(reglage) if reglage is not None else None


def _dans_la_tolerance(
    reel_days: List[AiDayEntry],
    planned: List[Dict[str, Any]],
    reglage: PunchAccountingSettings | None,
) -> List[AiDayEntry]:
    """Les jours travaillés du relevé, à la tolérance de la société
    (`heures_du_releve_dans_la_tolerance`) : même règle que les badges. Le
    théorique est la journée prévue au planning. Un jour aux heures retenues
    par le fichier (le client a tranché, L16) ou sans journée de travail
    prévue reste tel quel (F13, 05/12/2026)."""
    if reglage is None:
        return reel_days
    prevus: Dict[int, Dict[str, Any]] = {}
    for entree in planned or []:
        if isinstance(entree, dict) and coerce_jour(entree.get("jour")) is not None:
            prevus[coerce_jour(entree.get("jour"))] = entree
    resultat: List[AiDayEntry] = []
    for day in reel_days:
        prevu = prevus.get(coerce_jour(day.jour))
        if (
            day.type != "travail"
            or day.heures_fixees_par_fichier
            or not prevu
            or str(prevu.get("type") or "travail") != "travail"
        ):
            resultat.append(day)
            continue
        heures = heures_du_releve_dans_la_tolerance(day.heures, prevu.get("heures_prevues"), reglage)
        resultat.append(day if heures == day.heures else day.model_copy(update={"heures": heures}))
    return resultat


def _upsert_employees_for_month(
    *,
    company_id: str,
    year: int,
    month: int,
    employees: List[PersistTimesheetEmployee],
    existing_rows: Dict[str, Dict[str, Any]],
    arrets_valides: Dict[str, List[Dict[str, Any]]] | None = None,
    reglage_pointage: PunchAccountingSettings | None = None,
    arrondi: ArrondiDuLot | None = None,
) -> tuple[
    List[Dict[str, Any]],
    int,
    List[Dict[str, str]],
    List[Dict[str, Any]],
    List[tuple[str, List[Dict[str, Any]]]],
]:
    upsert_payloads: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, Any]] = []
    conflits: List[tuple[str, List[Dict[str, Any]]]] = []
    total_days = 0

    for emp in employees:
        try:
            company_id_emp, statut_emp = get_employee_company_and_statut(emp.employee_id)
            # Statut effectif : la case `is_forfait_jour` y est déjà comprise.
            forfait = is_forfait_jour(statut_emp)
            if company_id_emp != company_id:
                errors.append(
                    {
                        "employee_id": emp.employee_id,
                        "message": "Employé hors entreprise active.",
                    }
                )
                continue

            row = existing_rows.get(emp.employee_id, {})
            prevu_days = _en_jours_si_forfait(
                [d for d in emp.days if d.nature == "prevu"], forfait
            )
            reel_days = [d for d in emp.days if d.nature == "reel"]

            planned_existing: list = []
            actual_existing: list = []
            if row:
                pc = row.get("planned_calendar") or {}
                ah = row.get("actual_hours") or {}
                planned_existing = pc.get("calendrier_prevu") or []
                actual_existing = ah.get("calendrier_reel") or []

            if not row and reel_days:
                # Mois sans ligne : un planning par défaut sert de base, même
                # quand l'import porte aussi des jours prévus (case « absent ») ;
                # sinon le reste du mois resterait sans planning.
                planned_existing = _planning_par_defaut(year, month)
            merged_planned = planned_existing
            merged_actual = actual_existing
            days_written = 0

            if prevu_days:
                avertissements: List[Dict[str, Any]] = []
                merged_planned = _merge_days(
                    planned_existing, prevu_days, "prevu", warnings=avertissements
                )
                warnings.extend(
                    {"employee_id": emp.employee_id, **w} for w in avertissements
                )
                # Les jours refusés (absence validée préservée) ne comptent pas,
                # ni la marque « absent » d'un jour qui part aussi au réel.
                days_written += (
                    len(prevu_days)
                    - len(avertissements)
                    - _marques_absent_doublees(prevu_days, reel_days, avertissements)
                )
            if reel_days:
                reel_days = _en_jours_si_forfait(reel_days, forfait, prevu=merged_planned)
                # L'arrondi dit les heures du jour ; la tolérance passe ensuite.
                notes: Dict[int, Dict[str, Any]] = {}
                if not forfait and arrondi is not None:
                    reel_days, notes = arrondi.arrondir(year, month, reel_days, merged_planned)
                if not forfait:
                    reel_days = _dans_la_tolerance(reel_days, merged_planned, reglage_pointage)
                merged_actual = _merge_days(actual_existing, reel_days, "reel")
                if arrondi is not None:
                    merged_actual = arrondi.poser(
                        emp.employee_id, year, month, merged_actual, notes
                    )
                days_written += len(reel_days)
                conflits.append(
                    (
                        emp.employee_id,
                        _jours_importes_en_conflit(
                            year,
                            month,
                            merged_planned,
                            reel_days,
                            (arrets_valides or {}).get(emp.employee_id),
                        ),
                    )
                )

            payload: Dict[str, Any] = {
                "employee_id": emp.employee_id,
                "company_id": company_id_emp,
                "year": year,
                "month": month,
            }
            if prevu_days:
                payload["planned_calendar"] = {
                    "periode": {"mois": month, "annee": year},
                    "calendrier_prevu": merged_planned,
                }
            if reel_days:
                payload["actual_hours"] = {
                    "periode": {"mois": month, "annee": year},
                    "calendrier_reel": merged_actual,
                }
            if not row and not prevu_days and reel_days:
                payload["planned_calendar"] = {
                    "periode": {"mois": month, "annee": year},
                    "calendrier_prevu": merged_planned,
                }

            upsert_payloads.append(payload)
            total_days += days_written
        except Exception as exc:
            errors.append({"employee_id": emp.employee_id, "message": str(exc)})

    return upsert_payloads, total_days, errors, warnings, conflits


def _upsert_employees_for_month_fast(
    *,
    company_id: str,
    year: int,
    month: int,
    employees: List[PersistTimesheetEmployee],
    existing_rows: Dict[str, Dict[str, Any]],
    employee_company_ids: Dict[str, str],
    arrets_valides: Dict[str, List[Dict[str, Any]]] | None = None,
    au_forfait: Set[str] | None = None,
    reglage_pointage: PunchAccountingSettings | None = None,
    arrondi: ArrondiDuLot | None = None,
) -> tuple[
    List[Dict[str, Any]],
    int,
    List[Dict[str, str]],
    List[Dict[str, Any]],
    List[tuple[str, List[Dict[str, Any]]]],
]:
    upsert_payloads: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, Any]] = []
    conflits: List[tuple[str, List[Dict[str, Any]]]] = []
    total_days = 0

    for emp in employees:
        try:
            company_id_emp = employee_company_ids.get(emp.employee_id)
            forfait = emp.employee_id in (au_forfait or set())
            if company_id_emp != company_id:
                errors.append(
                    {
                        "employee_id": emp.employee_id,
                        "message": "Employé hors entreprise active.",
                    }
                )
                continue

            row = existing_rows.get(emp.employee_id, {})
            prevu_days = _en_jours_si_forfait(
                [d for d in emp.days if d.nature == "prevu"], forfait
            )
            reel_days = [d for d in emp.days if d.nature == "reel"]

            planned_existing: list = []
            actual_existing: list = []
            if row:
                pc = row.get("planned_calendar") or {}
                ah = row.get("actual_hours") or {}
                planned_existing = pc.get("calendrier_prevu") or []
                actual_existing = ah.get("calendrier_reel") or []

            if not row and reel_days:
                # Mois sans ligne : un planning par défaut sert de base, même
                # quand l'import porte aussi des jours prévus (case « absent ») ;
                # sinon le reste du mois resterait sans planning.
                planned_existing = _planning_par_defaut(year, month)
            merged_planned = planned_existing
            merged_actual = actual_existing
            days_written = 0

            if prevu_days:
                avertissements: List[Dict[str, Any]] = []
                merged_planned = _merge_days(
                    planned_existing, prevu_days, "prevu", warnings=avertissements
                )
                warnings.extend(
                    {"employee_id": emp.employee_id, **w} for w in avertissements
                )
                # Les jours refusés (absence validée préservée) ne comptent pas,
                # ni la marque « absent » d'un jour qui part aussi au réel.
                days_written += (
                    len(prevu_days)
                    - len(avertissements)
                    - _marques_absent_doublees(prevu_days, reel_days, avertissements)
                )
            if reel_days:
                reel_days = _en_jours_si_forfait(reel_days, forfait, prevu=merged_planned)
                # L'arrondi dit les heures du jour ; la tolérance passe ensuite.
                notes: Dict[int, Dict[str, Any]] = {}
                if not forfait and arrondi is not None:
                    reel_days, notes = arrondi.arrondir(year, month, reel_days, merged_planned)
                if not forfait:
                    reel_days = _dans_la_tolerance(reel_days, merged_planned, reglage_pointage)
                merged_actual = _merge_days(actual_existing, reel_days, "reel")
                if arrondi is not None:
                    merged_actual = arrondi.poser(
                        emp.employee_id, year, month, merged_actual, notes
                    )
                days_written += len(reel_days)
                conflits.append(
                    (
                        emp.employee_id,
                        _jours_importes_en_conflit(
                            year,
                            month,
                            merged_planned,
                            reel_days,
                            (arrets_valides or {}).get(emp.employee_id),
                        ),
                    )
                )

            payload: Dict[str, Any] = {
                "employee_id": emp.employee_id,
                "company_id": company_id_emp,
                "year": year,
                "month": month,
            }
            if prevu_days:
                payload["planned_calendar"] = {
                    "periode": {"mois": month, "annee": year},
                    "calendrier_prevu": merged_planned,
                }
            if reel_days:
                payload["actual_hours"] = {
                    "periode": {"mois": month, "annee": year},
                    "calendrier_reel": merged_actual,
                }
            if not row and not prevu_days and reel_days:
                payload["planned_calendar"] = {
                    "periode": {"mois": month, "annee": year},
                    "calendrier_prevu": merged_planned,
                }

            upsert_payloads.append(payload)
            total_days += days_written
        except Exception as exc:
            errors.append({"employee_id": emp.employee_id, "message": str(exc)})

    return upsert_payloads, total_days, errors, warnings, conflits


def _employees_from_month_group(group: Dict[str, Any]) -> List[PersistTimesheetEmployee]:
    employees: List[PersistTimesheetEmployee] = []
    for emp in group.get("employees") or []:
        if not emp.get("employee_id"):
            continue
        if emp.get("review_status") == "error":
            continue
        days = emp.get("days") or []
        if not days:
            continue
        employees.append(
            PersistTimesheetEmployee(
                employee_id=str(emp["employee_id"]),
                days=[AiDayEntry(**day) for day in days],
            )
        )
    return employees


def _build_planning_employee_commit_plan(
    month_groups: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    by_id: Dict[str, Dict[str, Any]] = {}
    for group in month_groups:
        year, month = int(group["year"]), int(group["month"])
        for emp in group.get("employees") or []:
            employee_id = emp.get("employee_id")
            if not employee_id or emp.get("review_status") == "error":
                continue
            days = emp.get("days") or []
            if not days:
                continue
            label = str(emp.get("matched_name") or emp.get("raw_name") or employee_id).strip()
            row = by_id.get(str(employee_id))
            if not row:
                by_id[str(employee_id)] = {
                    "employee_id": str(employee_id),
                    "label": label,
                    "months": [(year, month, days)],
                }
                continue
            # Deux groupes différents (ex: semaines distinctes) peuvent porter sur le
            # même (year, month) pour cet employé : on fusionne plutôt que de dupliquer,
            # sinon l'upsert Supabase échoue (même clé employee_id/year/month deux fois
            # dans la même commande ON CONFLICT).
            existing_months = row["months"]
            for idx, (existing_year, existing_month, existing_days) in enumerate(existing_months):
                if existing_year == year and existing_month == month:
                    existing_months[idx] = (existing_year, existing_month, existing_days + days)
                    break
            else:
                existing_months.append((year, month, days))
            if label and (not row.get("label") or len(label) > len(str(row.get("label") or ""))):
                row["label"] = label
    return sorted(by_id.values(), key=lambda item: str(item["label"]).lower())


def _commit_failure_message(exc: Exception) -> str:
    raw = str(exc)
    if "schedule_import_batches_company_hash_committed_idx" in raw or (
        "23505" in raw and "file_hash" in raw
    ):
        return (
            "Ce fichier a déjà été enregistré pour cette entreprise. "
            "Réanalysez le fichier puis relancez l'enregistrement."
        )
    return raw or "Erreur commit import."


def _finalize_batch_as_committed(
    batch_id: str,
    *,
    company_id: str,
    file_hash: str | None,
    summary: Dict[str, Any],
    extra_summary_fields: Dict[str, Any],
) -> None:
    if file_hash:
        timesheet_import_repository.release_committed_file_hash_lock(
            company_id,
            file_hash,
            keep_batch_id=batch_id,
        )
    timesheet_import_repository.update_batch(
        batch_id,
        {
            "status": "committed",
            "completed_at": _now_iso(),
            "error_message": None,
            "summary_json": {**summary, **extra_summary_fields},
        },
    )


def _valider_les_lots_fusionnes(
    batch_id: str,
    summary: Dict[str, Any],
    *,
    company_id: str,
    request: TimesheetImportCommitRequest,
) -> None:
    """Les lots des autres fichiers d'un import groupé sont validés avec le
    principal : le refus « déjà importé » reconnaît chacun de ces fichiers."""
    for autre_id in summary.get("lots_fusionnes") or []:
        lot = timesheet_import_repository.get_batch(autre_id, company_id=company_id)
        if not lot or lot.get("status") == "committed":
            continue
        apercu = lot.get("preview_json") or {}
        jours = sum(
            1
            for e in apercu.get("employees") or []
            if e.get("employee_id")
            for d in e.get("days") or []
            if (d.get("nature") or "reel") == "reel"
        )
        _finalize_batch_as_committed(
            autre_id,
            company_id=company_id,
            file_hash=lot.get("file_hash"),
            summary=lot.get("summary_json") or {},
            extra_summary_fields={
                "fusionne_dans": batch_id,
                "committed_days": jours,
                "commit_request": request.model_dump(),
            },
        )


def _emit_planning_commit_progress(
    batch_id: str,
    summary: Dict[str, Any],
    *,
    done: int,
    total: int,
    label: str,
    phase: str = "employee",
    employee_id: str | None = None,
    employees_queue: List[str] | None = None,
    completed_labels: List[str] | None = None,
) -> Dict[str, Any]:
    percent = 100 if total == 0 else min(100, round(done / total * 100))
    progress: Dict[str, Any] = {
        "done": done,
        "total": total,
        "percent": percent,
        "phase": phase,
        "phase_label": "Enregistrement des calendriers prévus",
        "label": label,
        "employee_id": employee_id,
        "completed_labels": completed_labels or [],
    }
    if employees_queue is not None:
        progress["employees_queue"] = employees_queue
    summary = {**summary, "commit_progress": progress}
    timesheet_import_repository.update_batch(batch_id, {"summary_json": summary})
    return summary


def _commit_multi_month_batch(
    batch: Dict[str, Any],
    *,
    company_id: str,
    request: TimesheetImportCommitRequest,
    user_id: str | None = None,
) -> Dict[str, Any]:
    summary = batch.get("summary_json") or {}
    month_groups = summary.get("month_groups") or []
    batch_id = str(batch["id"])
    preview = batch.get("preview_json") or {}
    proposal = AiCalendarProposalResponse.model_validate(preview)

    unmatched = [
        emp.get("raw_name") or "?"
        for group in month_groups
        for emp in group.get("employees") or []
        if not emp.get("employee_id") and emp.get("review_status") not in ("empty",)
    ]
    if unmatched and not request.allow_partial:
        raise ScheduleAppError(
            "validation",
            f"{pluriel(len(unmatched), 'salarié')} {accord(len(unmatched), 'non rapproché')} — corrigez ou activez allow_partial.",
            status_code=422,
        )

    upsert_payloads: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, Any]] = []
    conflits: List[tuple[str, List[Dict[str, Any]]]] = []
    total_days = 0
    recalc_targets: List[tuple[str, int, int]] = []

    employees_plan = _build_planning_employee_commit_plan(month_groups)
    if not employees_plan:
        raise ScheduleAppError(
            "validation",
            "Aucun salarié prêt à enregistrer dans ce batch.",
            status_code=400,
        )

    employee_meta = {
        str(emp["id"]): emp
        for emp in admin_repo.list_company_employees(company_id)
        if emp.get("id")
    }

    by_month: Dict[tuple[int, int], List[PersistTimesheetEmployee]] = {}
    rejected_unknown: List[str] = []

    for plan in employees_plan:
        employee_id = str(plan["employee_id"])
        if employee_id not in employee_meta:
            rejected_unknown.append(employee_id)
            errors.append(
                {
                    "employee_id": employee_id,
                    "message": "Employé hors entreprise active.",
                }
            )
            continue
        for year, month, days in plan["months"]:
            by_month.setdefault((int(year), int(month)), []).append(
                PersistTimesheetEmployee(
                    employee_id=employee_id,
                    days=[AiDayEntry(**day) for day in days],
                )
            )

    month_keys = sorted(by_month)
    month_queue = [f"{month:02d}/{year}" for year, month in month_keys]
    arrets_valides = _arrets_des_mois(
        sorted({e.employee_id for emps in by_month.values() for e in emps}), month_keys
    )
    garde = GardesDesFichiers.du_lot(batch, company_id=company_id)
    # La case `is_forfait_jour` d'abord, le libellé en repli.
    au_forfait = {
        emp_id for emp_id, meta in employee_meta.items() if est_au_forfait_jours(meta)
    }
    summary = _emit_planning_commit_progress(
        batch_id,
        summary,
        done=0,
        total=len(month_queue),
        label="Préparation de l'enregistrement…",
        phase="starting",
        employees_queue=month_queue,
        completed_labels=[],
    )

    processed_employee_ids: Set[str] = set()
    # La tolérance de pointage de la société, comme pour les badges (F13).
    reglage_pointage = _reglage_de_pointage(company_id)
    arrondi = _arrondi_du_lot(company_id, [e for emps in by_month.values() for e in emps])
    for month_index, (year, month) in enumerate(month_keys):
        if timesheet_import_repository.is_cancel_requested(batch_id):
            raise CommitCancelled(
                f"Annulation après {month_index} mois {accord(month_index, 'traité')} sur {len(month_keys)}."
            )
        month_employees = by_month[(year, month)]
        employee_ids = [emp.employee_id for emp in month_employees]
        label = f"{month:02d}/{year}"
        summary = _emit_planning_commit_progress(
            batch_id,
            summary,
            done=month_index,
            total=len(month_queue),
            label=label,
            phase="employee",
            employees_queue=month_queue,
            completed_labels=month_queue[:month_index],
        )
        existing_rows = schedule_repository.list_schedules_for_employees(
            employee_ids, year, month
        )
        if garde is not None:
            # Relecture : les jours corrigés à la main restent tels quels.
            month_employees = garde.filtrer(
                month_employees, year, month, existing_rows, au_forfait=au_forfait
            )
        (
            payloads,
            days_written,
            group_errors,
            group_warnings,
            group_conflits,
        ) = _upsert_employees_for_month_fast(
            company_id=company_id,
            year=year,
            month=month,
            employees=month_employees,
            existing_rows=existing_rows,
            employee_company_ids={
                emp_id: str(meta.get("company_id") or "")
                for emp_id, meta in employee_meta.items()
            },
            arrets_valides=arrets_valides,
            au_forfait=au_forfait,
            reglage_pointage=reglage_pointage,
            arrondi=arrondi,
        )
        errors.extend(group_errors)
        warnings.extend(group_warnings)
        if payloads:
            conflits.extend(group_conflits)
            schedule_repository.bulk_upsert_schedules(payloads)
            _revues_des_jours_ecrits(company_id, year, month, month_employees, payloads)
            upsert_payloads.extend(payloads)
            recalc_targets.extend(
                (str(payload["employee_id"]), year, month) for payload in payloads
            )
            total_days += days_written
            for payload in payloads:
                processed_employee_ids.add(str(payload["employee_id"]))

        summary = _emit_planning_commit_progress(
            batch_id,
            summary,
            done=month_index + 1,
            total=len(month_queue),
            label=label,
            phase="employee",
            employees_queue=month_queue,
            completed_labels=month_queue[: month_index + 1],
        )

    # Une relecture dont tous les jours sont des corrections gardées n'écrit
    # rien, et c'est un succès : le récapitulatif les nomme.
    if not upsert_payloads and not (garde is not None and garde.gardees):
        plan_count = len(employees_plan)
        unknown_count = len(rejected_unknown)
        upsert_error_count = len(errors) - unknown_count
        logger.error(
            "Batch %s: aucun upsert produit — plan=%s, hors_entreprise=%s, erreurs_upsert=%s, "
            "company_id=%s, employee_meta_size=%s, sample_unknown=%s, sample_meta_ids=%s",
            batch_id,
            plan_count,
            unknown_count,
            upsert_error_count,
            company_id,
            len(employee_meta),
            rejected_unknown[:5],
            list(employee_meta.keys())[:5],
        )
        if plan_count and unknown_count == plan_count:
            raise ScheduleAppError(
                "validation",
                (
                    f"Aucun des {pluriel(plan_count, 'salarié')} du batch n'appartient à l'entreprise "
                    f"active ({company_id}). Vérifiez que l'entreprise sélectionnée correspond "
                    "bien à l'import."
                ),
                status_code=400,
            )
        raise ScheduleAppError(
            "validation",
            (
                f"Aucun salarié prêt à enregistrer (plan={plan_count}, "
                f"hors entreprise={unknown_count}, erreurs upsert={upsert_error_count})."
            ),
            status_code=400,
        )

    jours_en_conflit = _par_salarie(conflits)

    if request.recalculate_payroll:
        from app.modules.schedules.application.commands import calculate_payroll_events

        for employee_id, year, month in recalc_targets:
            try:
                calculate_payroll_events(employee_id, year, month)
            except Exception as exc:
                logger.warning("Recalc paie %s: %s", employee_id, exc)

    _finalize_batch_as_committed(
        batch_id,
        company_id=company_id,
        file_hash=batch.get("file_hash"),
        summary=summary,
        extra_summary_fields={
            "committed_days": total_days,
            "employees_processed": len({p["employee_id"] for p in upsert_payloads}),
            "months_committed": len(month_groups),
            "commit_errors": errors,
            "commit_warnings": warnings,
            "commit_jours_en_conflit": jours_en_conflit,
            "commit_progress": {
                "phase": "completed",
                "employees_done": len({p["employee_id"] for p in upsert_payloads}),
            },
            **(garde.resume() if garde is not None else {}),
            **(arrondi.resume() if arrondi is not None else {}),
        },
    )
    _valider_les_lots_fusionnes(batch_id, summary, company_id=company_id, request=request)

    try:
        record_schedule_import_run(
            company_id=company_id,
            user_id=user_id,
            filename=batch.get("filename") or "",
            proposal=proposal,
            import_job_id=batch.get("import_job_id"),
            batch_id=batch_id,
            extraction_mode=batch.get("parser_key"),
            days_written=total_days,
        )
    except Exception:
        logger.exception("Audit import run post-commit")

    return {
        "batch_id": batch_id,
        "status": "committed",
        "employees_processed": len({p["employee_id"] for p in upsert_payloads}),
        "total_days_written": total_days,
        "errors": errors,
        "warnings": warnings,
        "jours_en_conflit": jours_en_conflit,
        **(garde.resume() if garde is not None else {}),
        **(arrondi.resume() if arrondi is not None else {}),
    }


def _revues_des_jours_ecrits(
    company_id: str,
    year: int,
    month: int,
    employees: List[PersistTimesheetEmployee],
    payloads: List[Dict[str, Any]],
) -> None:
    """Heures en plus à valider : la revue « en attente » naît une fois le jour
    écrit au planning, jamais à l'aperçu."""
    ecrits = {str(p.get("employee_id")) for p in payloads if p.get("actual_hours")}
    concernes = [e for e in employees if e.employee_id in ecrits]
    if concernes:
        enregistrer_heures_en_plus_a_valider(company_id, year, month, concernes)


# Notes du serveur sur un jour (badges, horaire retenu, heures en plus à
# valider) : l'écran ne les renvoie pas, la relecture les garde.
_NOTES_DU_SERVEUR = (
    "punch_entry_raw",
    "punch_exit_raw",
    "heure_debut",
    "heure_fin",
    "heure_dernier_badge",
    "shift_code",
    "punch_break_minutes",
    "planned_paid_break_minutes",
    "heures_en_plus_a_valider",
    "motif_heures_en_plus",
    "creneau_applique_id",
)
_NOTES_DU_JOUR_TRAVAILLE = (
    "heures_en_plus_a_valider",
    "motif_heures_en_plus",
    "creneau_applique_id",
    "heure_debut",
    "heure_fin",
    "heure_dernier_badge",
)


def _heures_changees(relu: Any, du_lot: Any) -> bool:
    if relu is None or du_lot is None:
        return relu is not du_lot
    return abs(float(relu) - float(du_lot)) > 0.01


def _avec_notes_du_serveur(relu: Dict[str, Any], du_lot: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Le jour relu avec les notes du jour lu ; `heures_corrigees` dit si la
    gestionnaire en a changé (ou ajouté) les heures, ce que l'écran ne décide pas."""
    cle = (relu.get("jour"), relu.get("nature"), relu.get("year"), relu.get("month"))
    for jour in du_lot:
        if (jour.get("jour"), jour.get("nature"), jour.get("year"), jour.get("month")) != cle:
            continue
        out = dict(relu)
        for champ in _NOTES_DU_SERVEUR:
            if out.get(champ) is None and jour.get(champ) is not None:
                if champ in _NOTES_DU_JOUR_TRAVAILLE and relu.get("type") != "travail":
                    continue
                out[champ] = jour[champ]
        out["heures_corrigees"] = bool(jour.get("heures_corrigees")) or _heures_changees(
            relu.get("heures"), jour.get("heures")
        )
        return out
    return {**relu, "heures_corrigees": True}


def _reporter_revue_dans_les_groupes(
    groupes: List[Dict[str, Any]],
    relus: Dict[str, PersistTimesheetEmployee],
    *,
    annee: int,
    mois: int,
) -> None:
    """Les jours relus remplacent ceux de leur mois dans `month_groups`.

    Un lot sur plusieurs mois s'enregistre depuis `month_groups`, pas depuis
    l'aperçu. Un jour sans mois est un jour du mois affiché par l'aperçu. Un
    mois sans aucun jour relu garde les siens.
    """
    jours_relus: Dict[tuple[str, int, int], List[AiDayEntry]] = {}
    for eid, relu in relus.items():
        for jour in relu.days:
            jours_relus.setdefault((eid, jour.year or annee, jour.month or mois), []).append(jour)

    lignes: Dict[tuple[str, int, int], List[Dict[str, Any]]] = {}
    for groupe in groupes:
        for ligne in groupe["employees"]:
            cle = (str(ligne.get("employee_id") or ""), int(groupe["year"]), int(groupe["month"]))
            lignes.setdefault(cle, []).append(ligne)

    hors_lot = sorted(cle for cle in jours_relus if cle not in lignes)
    if hors_lot:
        mois_refuses = ", ".join(sorted({f"{m:02d}/{a}" for _, a, m in hors_lot}))
        raise ScheduleAppError(
            "validation",
            f"Des jours relus portent sur un mois absent de ce lot pour ce salarié ({mois_refuses}) : rien n'a été enregistré.",
            status_code=400,
        )

    for cle, jours in jours_relus.items():
        premiere, *autres = lignes[cle]
        du_lot = [dict(d) for ligne in lignes[cle] for d in ligne.get("days") or []]
        premiere["days"] = [
            _avec_notes_du_serveur(jour.model_copy(update={"year": None, "month": None}).model_dump(mode="json"), du_lot)
            for jour in jours
        ]
        # Même mois sur plusieurs lignes : le commit fusionne par salarié.
        for autre in autres:
            autre["days"] = []


Mois = tuple  # (année, mois)


def _jours_au_mois_de(
    jours: List[Dict[str, Any]], mois_du_lot: Mois, mois_cible: Mois
) -> List[Dict[str, Any]]:
    """Les jours d'un lot, datés dans le repère d'un autre : sans année ni mois
    quand ils sont du mois de ce repère, avec sinon."""
    out: List[Dict[str, Any]] = []
    for jour in jours or []:
        d = dict(jour)
        date = (int(d.get("year") or mois_du_lot[0]), int(d.get("month") or mois_du_lot[1]))
        d["year"], d["month"] = (None, None) if date == tuple(mois_cible) else date
        out.append(d)
    return out


def _cle_datee(jour: Dict[str, Any], mois_ref: Mois) -> tuple:
    return (
        int(jour.get("year") or mois_ref[0]),
        int(jour.get("month") or mois_ref[1]),
        int(jour.get("jour") or 0),
        jour.get("nature") or "reel",
    )


_AVERTISSEMENT_DU_JOUR = re.compile(r"^(\s*Jour )(\d{1,2}) : (.+)$")


def _avertissements_dates(warnings: List[str], mois_du_lot: Mois, mois_cible: Mois) -> List[str]:
    """« Jour 21 : … » d'un lot d'un autre mois porte sa date complète."""
    if tuple(mois_du_lot) == tuple(mois_cible):
        return list(warnings)
    out = []
    for w in warnings:
        m = _AVERTISSEMENT_DU_JOUR.match(w)
        out.append(
            f"{m.group(1)}{int(m.group(2)):02d}/{mois_du_lot[1]:02d}/{mois_du_lot[0]} : {m.group(3)}"
            if m
            else w
        )
    return out


def _nom_du_salarie(
    employee_id: str, relus: List[PersistTimesheetEmployee], lignes: List[Dict[str, Any]]
) -> str:
    """Prénom et nom pour un message d'erreur, jamais l'identifiant technique."""
    for ligne in lignes:
        if str(ligne.get("employee_id") or "") == employee_id and ligne.get("matched_name"):
            return str(ligne["matched_name"])
    for e in relus:
        if e.employee_id == employee_id and (e.raw_name or "").strip():
            return e.raw_name.strip()
    return "salarié sans nom"


def _verifier_lot_ouvert(lot: Dict[str, Any], user_id: Optional[str]) -> None:
    """Avant toute écriture : un lot déjà validé ou en cours d'enregistrement,
    ou importé par un autre utilisateur, ne se relit pas ici."""
    nom = f"« {lot.get('filename')} »" if lot.get("filename") else "de ce lot"
    if lot.get("status") == "committed":
        raise ScheduleAppError(
            "validation",
            f"Le relevé {nom} est déjà enregistré : relancez l'import pour le relire. "
            "Rien n'a été enregistré.",
            status_code=409,
        )
    if lot.get("status") == "committing":
        raise ScheduleAppError(
            "validation",
            f"Le relevé {nom} est en cours d'enregistrement : attendez la fin avant "
            "d'enregistrer à nouveau. Rien n'a été enregistré.",
            status_code=409,
        )
    if user_id and lot.get("user_id") and str(lot["user_id"]) != str(user_id):
        raise ScheduleAppError(
            "forbidden",
            f"Le relevé {nom} a été importé par un autre utilisateur : importez-le "
            "vous-même pour l'enregistrer. Rien n'a été enregistré.",
            status_code=403,
        )


def appliquer_revue_au_lot(
    batch_id: str,
    *,
    company_id: str,
    employees: List[PersistTimesheetEmployee],
    autres_lots: Sequence[str] = (),
    user_id: Optional[str] = None,
) -> None:
    """Les jours relus à l'écran remplacent ceux du modèle dans l'aperçu du lot.

    `persist-timesheet` avec un `batch_id` commitait l'aperçu tel quel : une
    case corrigée à la relecture était perdue (constat du 21/09/2026). Chaque
    salarié relu voit ses jours remplacés dans sa première entrée ; ses autres
    entrées (même salarié sur plusieurs fichiers) sont vidées, le commit
    fusionnant par salarié. Les salariés non relus ne bougent pas.

    `autres_lots` (27/11) : relevés importés ensemble, un lot par fichier, le
    lot principal étant celui du dernier. Chaque jour reprend ses notes
    (badges, heures en plus) du lot d'où il vient ; un salarié présent dans un
    fichier antérieur seulement rejoint le lot principal ; chaque autre lot
    garde les jours relus de son fichier et sera validé avec le principal.
    """
    relus: Dict[str, PersistTimesheetEmployee] = {}
    lignes_relues: Dict[str, int] = {}
    for e in employees:
        if not e.employee_id:
            continue
        lignes_relues[e.employee_id] = lignes_relues.get(e.employee_id, 0) + 1
        # Un salarié sur plusieurs lignes (un mois par ligne) : toutes comptent.
        deja_relu = relus.get(e.employee_id)
        relus[e.employee_id] = (
            deja_relu.model_copy(update={"days": deja_relu.days + e.days}) if deja_relu else e
        )
    if not relus:
        return
    batch = timesheet_import_repository.get_batch(batch_id, company_id=company_id)
    if not batch:
        raise ScheduleAppError("validation", "Batch introuvable.", status_code=404)
    _verifier_lot_ouvert(batch, user_id)
    preview = dict(batch.get("preview_json") or {})
    mois_lot: Mois = (int(preview.get("year") or 0), int(preview.get("month") or 0))
    entrees = [dict(e) for e in preview.get("employees") or []]

    autres: List[tuple] = []
    for autre_id in dict.fromkeys(str(b) for b in autres_lots if b and str(b) != batch_id):
        lot = timesheet_import_repository.get_batch(autre_id, company_id=company_id)
        if not lot:
            raise ScheduleAppError(
                "validation",
                "Le lot d'un des fichiers importés est introuvable : relancez l'import, "
                "rien n'a été enregistré.",
                status_code=404,
            )
        _verifier_lot_ouvert(lot, user_id)
        apercu = dict(lot.get("preview_json") or {})
        autres.append((
            autre_id,
            apercu,
            (int(apercu.get("year") or 0), int(apercu.get("month") or 0)),
            [dict(e) for e in apercu.get("employees") or []],
        ))
    lignes_des_autres = [ligne for _, _, _, lignes in autres for ligne in lignes]

    presents = {
        str(e.get("employee_id")) for e in entrees + lignes_des_autres if e.get("employee_id")
    }
    summary = dict(batch.get("summary_json") or {})
    groupes = [
        {**g, "employees": [dict(e) for e in g.get("employees") or []]}
        for g in summary.get("month_groups") or []
    ]
    # « Associer… » : la ligne non reconnue du lot prend le salarié choisi à l'écran.
    associes = {
        (e.raw_name or "").strip(): e.employee_id
        for e in employees
        if e.employee_id and e.employee_id not in presents and (e.raw_name or "").strip()
    }
    for ligne in entrees + [e for g in groupes for e in g["employees"]] + lignes_des_autres:
        nom = str(ligne.get("raw_name") or "").strip()
        if not ligne.get("employee_id") and nom in associes:
            ligne["employee_id"] = associes[nom]
            ligne["review_status"] = "ok"
            presents.add(associes[nom])
    inconnus = sorted(set(relus) - presents)
    if inconnus:
        noms = sorted(
            _nom_du_salarie(eid, employees, entrees + lignes_des_autres) for eid in inconnus
        )
        raise ScheduleAppError(
            "validation",
            f"{accord(len(inconnus), 'Salarié relu absent', 'Salariés relus absents')} "
            f"des relevés importés : {', '.join(noms)}. Rien n'a été enregistré.",
            status_code=400,
        )

    # Notes de chaque jour, dans le repère du lot principal : ce lot d'abord
    # (dernier fichier, il l'emporte), puis les autres du plus récent au plus ancien.
    notes: Dict[str, List[Dict[str, Any]]] = {}
    avertissements: Dict[str, List[str]] = {}
    sources = [(mois_lot, entrees)] + [(m, lignes) for _, _, m, lignes in reversed(autres)]
    for mois_source, lignes in sources:
        for ligne in lignes:
            eid = str(ligne.get("employee_id") or "")
            if eid not in relus:
                continue
            notes.setdefault(eid, []).extend(
                _jours_au_mois_de(ligne.get("days") or [], mois_source, mois_lot)
            )
            avertissements.setdefault(eid, []).extend(
                _avertissements_dates(list(ligne.get("warnings") or []), mois_source, mois_lot)
            )

    # Salarié d'un fichier antérieur seulement : sa ligne rejoint le lot principal.
    principaux = {str(e.get("employee_id")) for e in entrees if e.get("employee_id")}
    for _, _, _, lignes in reversed(autres):
        for ligne in lignes:
            eid = str(ligne.get("employee_id") or "")
            if eid in relus and eid not in principaux:
                entrees.append(dict(ligne))
                principaux.add(eid)

    if groupes:
        ambigus = sorted(
            eid
            for eid, relu in relus.items()
            if lignes_relues[eid] > 1 and any(d.year is None or d.month is None for d in relu.days)
        )
        if ambigus:
            # Aperçu préparé avant que chaque jour porte son mois : le mois d'une
            # ligne ne se devine pas, une correction irait dans le mauvais.
            raise ScheduleAppError(
                "validation",
                "Cet aperçu ne dit pas à quel mois appartiennent les jours relus : "
                "relancez l'import pour le relire, rien n'a été enregistré.",
                status_code=409,
            )
        _reporter_revue_dans_les_groupes(
            groupes,
            relus,
            annee=int(preview.get("year") or 0),
            mois=int(preview.get("month") or 0),
        )
    deja: Set[str] = set()
    for entree in entrees:
        eid = str(entree.get("employee_id") or "")
        if eid not in relus:
            continue
        if eid in deja:
            entree["days"] = []
            continue
        entree["days"] = [
            _avec_notes_du_serveur(d.model_dump(mode="json"), notes.get(eid, []))
            for d in relus[eid].days
        ]
        if autres:
            entree["warnings"] = list(dict.fromkeys(avertissements.get(eid, [])))
        deja.add(eid)
    preview["employees"] = entrees
    modifications: Dict[str, Any] = {"preview_json": preview}
    if groupes:
        summary["month_groups"] = groupes
        modifications["summary_json"] = summary
    if autres:
        summary["lots_fusionnes"] = [autre_id for autre_id, _, _, _ in autres]
        modifications["summary_json"] = summary
    timesheet_import_repository.update_batch(batch_id, modifications)

    # Chaque autre lot garde les jours relus de son fichier (un jour présent
    # dans un fichier plus récent appartient à celui-ci).
    plus_recents: Set[tuple] = {
        (str(e.get("employee_id") or ""), *_cle_datee(d, mois_lot))
        for e in [dict(x) for x in (batch.get("preview_json") or {}).get("employees") or []]
        for d in e.get("days") or []
    }
    for autre_id, apercu, mois_autre, lignes in reversed(autres):
        siens = {
            (str(e.get("employee_id") or ""), *_cle_datee(d, mois_autre))
            for e in lignes
            for d in e.get("days") or []
        }
        for ligne in lignes:
            eid = str(ligne.get("employee_id") or "")
            if eid not in relus:
                continue
            ligne["days"] = [
                _avec_notes_du_serveur(jour, ligne.get("days") or [])
                for jour in _jours_au_mois_de(
                    [d.model_dump(mode="json") for d in relus[eid].days], mois_lot, mois_autre
                )
                if (eid, *_cle_datee(jour, mois_autre)) in siens
                and (eid, *_cle_datee(jour, mois_autre)) not in plus_recents
            ]
        plus_recents |= siens
        timesheet_import_repository.update_batch(
            autre_id, {"preview_json": {**apercu, "employees": lignes}}
        )


def _employes_par_mois(
    employees: List[PersistTimesheetEmployee],
    year: int,
    month: int,
) -> Dict[tuple[int, int], List[PersistTimesheetEmployee]]:
    """Répartit les jours de chaque salarié par (année, mois) réel.

    Une semaine à cheval sur deux mois (S27 : 29/06 → 05/07) porte des jours
    d'un autre mois que celui de la proposition ; écrits sous leur seul numéro
    dans le mois cible, ils écraseraient les 29 et 30 juillet.
    """
    par_mois: Dict[tuple[int, int], List[PersistTimesheetEmployee]] = {}
    for emp in employees:
        jours_par_mois: Dict[tuple[int, int], List[AiDayEntry]] = {}
        for day in emp.days:
            cle = (day.year or year, day.month or month)
            jours_par_mois.setdefault(cle, []).append(day)
        for cle, jours in jours_par_mois.items():
            par_mois.setdefault(cle, []).append(
                PersistTimesheetEmployee(employee_id=emp.employee_id, days=jours)
            )
    return par_mois


def commit_batch_bulk(
    batch_id: str,
    *,
    company_id: str,
    request: TimesheetImportCommitRequest,
    user_id: str | None = None,
) -> Dict[str, Any]:
    batch = timesheet_import_repository.get_batch(batch_id, company_id=company_id)
    if not batch:
        raise ScheduleAppError("validation", "Batch introuvable.", status_code=404)

    summary = batch.get("summary_json") or {}
    if summary.get("multi_month") and summary.get("month_groups"):
        return _commit_multi_month_batch(
            batch,
            company_id=company_id,
            request=request,
            user_id=user_id,
        )

    preview = batch.get("preview_json") or {}
    proposal = AiCalendarProposalResponse.model_validate(preview)
    year, month = proposal.year, proposal.month
    employees = _employees_from_batch(batch, filter_ids=request.employee_ids)

    if not employees:
        raise ScheduleAppError(
            "validation",
            "Aucun salarié prêt à enregistrer dans ce batch.",
            status_code=400,
        )

    unmatched = [
        e.raw_name
        for e in proposal.employees
        if not e.employee_id and e.review_status not in ("empty",)
    ]
    if unmatched and not request.allow_partial:
        raise ScheduleAppError(
            "validation",
            f"{pluriel(len(unmatched), 'salarié')} {accord(len(unmatched), 'non rapproché')} — corrigez ou activez allow_partial.",
            status_code=422,
        )

    libelles = {
        e.employee_id: str(e.matched_name or e.raw_name or e.employee_id)
        for e in proposal.employees
        if e.employee_id
    }
    negatifs = jours_a_heures_negatives(employees, year, month, libelles=libelles)
    if negatifs:
        raise ScheduleAppError(
            "validation",
            "Heures négatives dans le relevé, à corriger avant d'enregistrer : "
            + " ; ".join(negatifs),
            status_code=422,
        )

    upsert_payloads: List[Dict[str, Any]] = []
    total_days = 0
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, Any]] = []
    conflits: List[tuple[str, List[Dict[str, Any]]]] = []
    par_mois = _employes_par_mois(employees, year, month)
    arrets_valides = _arrets_des_mois(
        sorted({e.employee_id for e in employees}), sorted(par_mois)
    )
    garde = GardesDesFichiers.du_lot(batch, company_id=company_id)
    # La tolérance de pointage de la société, comme pour les badges (F13).
    reglage_pointage = _reglage_de_pointage(company_id)
    arrondi = _arrondi_du_lot(company_id, employees)
    for (annee, mois), employes_du_mois in sorted(par_mois.items()):
        existing_rows = schedule_repository.list_schedules_for_employees(
            [e.employee_id for e in employes_du_mois], annee, mois
        )
        if garde is not None:
            # Relecture : les jours corrigés à la main depuis le premier
            # import ne sont pas réécrits, la valeur du calendrier reste.
            employes_du_mois = garde.filtrer(
                employes_du_mois,
                annee,
                mois,
                existing_rows,
                au_forfait=_au_forfait_par_statut([e.employee_id for e in employes_du_mois]),
            )
            if not employes_du_mois:
                continue
        (
            payloads,
            jours_ecrits,
            erreurs,
            avertissements,
            conflits_du_mois,
        ) = _upsert_employees_for_month(
            company_id=company_id,
            year=annee,
            month=mois,
            employees=employes_du_mois,
            existing_rows=existing_rows,
            arrets_valides=arrets_valides,
            reglage_pointage=reglage_pointage,
            arrondi=arrondi,
        )
        if payloads:
            schedule_repository.bulk_upsert_schedules(payloads)
            _revues_des_jours_ecrits(company_id, annee, mois, employes_du_mois, payloads)
        upsert_payloads.extend(payloads)
        total_days += jours_ecrits
        errors.extend(erreurs)
        warnings.extend(avertissements)
        conflits.extend(conflits_du_mois)
    jours_en_conflit = _par_salarie(conflits)

    if request.recalculate_payroll:
        from app.modules.schedules.application.commands import calculate_payroll_events

        for payload in upsert_payloads:
            try:
                calculate_payroll_events(
                    payload["employee_id"], payload["year"], payload["month"]
                )
            except Exception as exc:
                logger.warning("Recalc paie %s: %s", payload["employee_id"], exc)

    summary = batch.get("summary_json") or {}
    _finalize_batch_as_committed(
        batch_id,
        company_id=company_id,
        file_hash=batch.get("file_hash"),
        summary=summary,
        extra_summary_fields={
            "committed_days": total_days,
            "employees_processed": len({p["employee_id"] for p in upsert_payloads}),
            "commit_errors": errors,
            "commit_warnings": warnings,
            "commit_jours_en_conflit": jours_en_conflit,
            "commit_progress": {
                "phase": "completed",
                "employees_done": len(upsert_payloads),
            },
            **(garde.resume() if garde is not None else {}),
            **(arrondi.resume() if arrondi is not None else {}),
        },
    )
    _valider_les_lots_fusionnes(batch_id, summary, company_id=company_id, request=request)

    try:
        record_schedule_import_run(
            company_id=company_id,
            user_id=user_id,
            filename=batch.get("filename") or "",
            proposal=proposal,
            import_job_id=batch.get("import_job_id"),
            batch_id=batch_id,
            extraction_mode=batch.get("parser_key"),
            days_written=total_days,
        )
    except Exception:
        logger.exception("Audit import run post-commit")

    return {
        "batch_id": batch_id,
        "status": "committed",
        "employees_processed": len({p["employee_id"] for p in upsert_payloads}),
        "total_days_written": total_days,
        "errors": errors,
        "warnings": warnings,
        "jours_en_conflit": jours_en_conflit,
        **(garde.resume() if garde is not None else {}),
        **(arrondi.resume() if arrondi is not None else {}),
    }


def run_commit_batch(
    batch_id: str,
    *,
    company_id: str,
    request: TimesheetImportCommitRequest,
    user_id: str | None = None,
) -> None:
    try:
        commit_batch_bulk(
            batch_id,
            company_id=company_id,
            request=request,
            user_id=user_id,
        )
    except CommitCancelled as exc:
        logger.info("Commit batch %s annulé par l'utilisateur: %s", batch_id, exc)
        try:
            batch = timesheet_import_repository.get_batch(batch_id) or {}
            summary = batch.get("summary_json") or {}
            previous_progress = summary.get("commit_progress") or {}
            summary.pop("cancel_requested", None)
            timesheet_import_repository.update_batch(
                batch_id,
                {
                    "status": "cancelled",
                    "completed_at": _now_iso(),
                    "error_message": "Import annulé par l'utilisateur.",
                    "summary_json": {
                        **summary,
                        "commit_progress": {
                            **previous_progress,
                            "phase": "cancelled",
                            "phase_label": "Import annulé",
                            "label": str(exc) or "Annulé",
                        },
                    },
                },
            )
        except Exception:
            logger.exception(
                "Echec persistance statut 'cancelled' pour batch %s", batch_id
            )
    except Exception as exc:
        logger.exception("Commit batch %s échoué", batch_id)
        try:
            batch = timesheet_import_repository.get_batch(batch_id) or {}
            summary = batch.get("summary_json") or {}
            timesheet_import_repository.update_batch(
                batch_id,
                {
                    "status": "failed",
                    "error_message": _commit_failure_message(exc),
                    "completed_at": _now_iso(),
                    "summary_json": {
                        **summary,
                        "commit_progress": {
                            "phase": "failed",
                            "error": _commit_failure_message(exc),
                        },
                    },
                },
            )
        except Exception:
            logger.exception(
                "Echec persistance statut 'failed' pour batch %s", batch_id
            )


def _month_groups_from_persist_payload(
    payload: PersistTimesheetRequest,
) -> List[Dict[str, Any]] | None:
    """Regroupe les jours du payload par (year, month) réel quand certains
    jours portent un mois différent de celui de la requête (semaine
    hebdomadaire à cheval sur deux mois, ancrée via `week_anchor_date` à
    l'extraction). Retourne None si tous les jours sont dans le mois de la
    requête, pour laisser le chemin mono-mois existant inchangé.
    """
    has_override = any(
        (d.year is not None and d.year != payload.year)
        or (d.month is not None and d.month != payload.month)
        for e in payload.employees
        for d in e.days
    )
    if not has_override:
        return None

    groups: Dict[tuple[int, int], Dict[str, Any]] = {}
    for emp in payload.employees:
        by_month: Dict[tuple[int, int], List[Dict[str, Any]]] = {}
        for d in emp.days:
            key = (d.year or payload.year, d.month or payload.month)
            by_month.setdefault(key, []).append(
                {
                    "jour": d.jour,
                    "heures": d.heures,
                    "type": d.type,
                    "nature": d.nature,
                }
            )
        for key, days in by_month.items():
            group = groups.setdefault(
                key, {"year": key[0], "month": key[1], "employees": []}
            )
            group["employees"].append(
                {
                    "employee_id": emp.employee_id,
                    "raw_name": emp.employee_id,
                    "days": days,
                }
            )
    return [groups[k] for k in sorted(groups)]


def commit_from_persist_request(
    payload: PersistTimesheetRequest,
    *,
    company_id: str,
    user_id: str | None,
    batch_id: str | None = None,
    recalculate_payroll: bool = False,
) -> Dict[str, Any]:
    """Chemin legacy persist-timesheet : crée batch éphémère ou commit direct."""
    if batch_id:
        return commit_batch_bulk(
            batch_id,
            company_id=company_id,
            request=TimesheetImportCommitRequest(
                recalculate_payroll=recalculate_payroll,
                employee_ids=[e.employee_id for e in payload.employees],
            ),
            user_id=user_id,
        )

    from app.modules.schedules.application.timesheet_import.batch_service import (
        create_batch_from_proposal,
    )
    from app.modules.schedules.schemas.ai import AiEmployeeProposal

    employees = [
        AiEmployeeProposal(
            raw_name=e.employee_id,
            employee_id=e.employee_id,
            days=e.days,
            review_status="ok",
            match_confidence="high",
            match_method="matricule",
        )
        for e in payload.employees
    ]
    proposal = AiCalendarProposalResponse(
        year=payload.year,
        month=payload.month,
        source="persist-direct",
        employees=employees,
    )
    month_groups = _month_groups_from_persist_payload(payload)
    extra_summary = (
        {
            "multi_month": True,
            "month_groups": month_groups,
            "months_count": len(month_groups),
        }
        if month_groups
        else None
    )
    batch = create_batch_from_proposal(
        company_id=company_id,
        user_id=user_id,
        proposal=proposal,
        source_type="nl_text",
        parser_key="manual",
        extra_summary=extra_summary,
    )
    return commit_batch_bulk(
        str(batch["id"]),
        company_id=company_id,
        request=TimesheetImportCommitRequest(recalculate_payroll=recalculate_payroll),
        user_id=user_id,
    )


__all__ = [
    "begin_commit_batch",
    "commit_batch_bulk",
    "commit_from_persist_request",
    "run_commit_batch",
]
