"""
Service de génération des calendriers prévisionnels.

Prend un plan (ou une spécification inline), résout les modèles du cycle, les
salariés de la portée, les jours fériés et le statut forfait, puis remplit
`employee_schedules.planned_calendar.calendrier_prevu` mois par mois. Supporte
l'alternance de semaines, les modes overwrite / preserve_manual / fill_empty, un
mode dry-run (aperçu sans écriture) et un recalcul paie optionnel.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from app.core.calendar_write_context import relancer_si_calendrier_reserve
from app.core.logging import get_logger
from app.modules.schedules.domain.calendar_generation_rules import (
    FILL_EMPTY,
    OVERWRITE_ALL,
    OVERWRITE_MODES,
    PRESERVE_MANUAL,
    SCOPE_ORDER,
    build_month_calendrier_prevu,
    day_config_map,
    is_empty_entry,
    plan_couvre,
    resolve_cycle_week_index,
    weekly_totals_from_entries,
)
from app.modules.schedules.infrastructure import schedule_plans_repository as plans_repo
from app.modules.schedules.infrastructure.mappers import (
    extract_calendrier_prevu_from_planned_calendar,
)
from app.modules.schedules.infrastructure.repository import schedule_repository
from app.shared.public_holidays import day_numbers_observed_holidays
from app.shared.domain.employment_rules import est_au_forfait_jours
from app.shared.domain.pluriel import accord

logger = get_logger("modules.schedules.application.calendar_generation")


@dataclass
class GenerationSpec:
    """Spécification résolue d'une génération (issue d'un plan ou inline)."""

    company_id: str
    template_cycle: List[str]
    start_date: date
    end_date: date
    cycle_anchor: date
    overwrite_mode: str = OVERWRITE_ALL
    plan_id: Optional[str] = None
    employee_ids: Optional[List[str]] = None       # override explicite
    scope_type: str = "company"
    scope_ref: Dict[str, Any] = field(default_factory=dict)
    #: Rien n'est écrit avant l'entrée ni après la fin du contrat.
    dans_le_contrat: bool = False
    #: (salarié, année, mois) à laisser tels quels : bulletin déjà validé.
    mois_a_garder: frozenset[tuple[str, int, int]] = frozenset()


def _parse_date(value: Any, default: date) -> date:
    if value is None or value == "":
        return default
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])


def _months_in_range(start: date, end: date) -> List[tuple[int, int]]:
    out: List[tuple[int, int]] = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


def _bornes_du_contrat(salarie: Dict[str, Any]) -> tuple[date, date]:
    return (
        _parse_date(salarie.get("hire_date"), date.min),
        _parse_date(salarie.get("contract_end_date"), date.max),
    )


def est_permanent(plan: Dict[str, Any]) -> bool:
    """Un plan sans date de fin vaut jusqu'à nouvel ordre."""
    return not plan.get("end_date")


def horizon_permanent(aujourd_hui: Optional[date] = None) -> date:
    """Jusqu'où un plan permanent est écrit : la fin de l'année suivante.

    La suite s'écrit toute seule (`prolonger_le_planning_permanent`) : un salarié
    a toujours au moins un an de planning devant lui.
    """
    return date((aujourd_hui or date.today()).year + 1, 12, 31)


def spec_from_plan(
    plan: Dict[str, Any],
    *,
    year: Optional[int] = None,
    overwrite_mode: Optional[str] = None,
    depuis: Optional[date] = None,
) -> GenerationSpec:
    start = _parse_date(plan.get("start_date"), date(year or date.today().year, 1, 1))
    end = _parse_date(plan.get("end_date"), max(horizon_permanent(), date(start.year, 12, 31)))
    # L'alternance se compte depuis le début du plan, jamais depuis la date de
    # reprise : sinon les semaines A et B s'inversent d'une génération à l'autre.
    anchor = _parse_date(plan.get("cycle_anchor"), start)
    if year is not None:
        # Restreint la génération à l'année demandée.
        start = max(start, date(year, 1, 1))
        end = min(end, date(year, 12, 31))
    if depuis is not None:
        start = max(start, depuis)
    mode = overwrite_mode or plan.get("overwrite_mode") or OVERWRITE_ALL
    if mode not in OVERWRITE_MODES:
        mode = OVERWRITE_ALL
    return GenerationSpec(
        company_id=str(plan["company_id"]),
        template_cycle=[str(t) for t in (plan.get("template_cycle") or [])],
        start_date=start,
        end_date=end,
        cycle_anchor=anchor,
        overwrite_mode=mode,
        plan_id=str(plan.get("id")) if plan.get("id") else None,
        scope_type=plan.get("scope_type") or "company",
        scope_ref=plan.get("scope_ref") or {},
        # Un plan sans fin dépasse la fin d'un CDD : il s'arrête avec le contrat.
        dans_le_contrat=est_permanent(plan),
    )


def generate(
    spec: GenerationSpec,
    *,
    dry_run: bool = False,
    recalculate_payroll: bool = False,
) -> Dict[str, Any]:
    """Exécute la génération et renvoie un résumé (ou un aperçu si dry_run).

    Si une RH enregistre l'un des mois pendant l'écriture (PT409), la génération est
    rejouée ENTIÈRE, relecture des calendriers comprise : le mode de conservation des
    jours existants s'applique alors à ce que la RH vient d'enregistrer. Au-delà du
    délai, `CalendrierReserve`.
    """
    if dry_run:
        return _generate(spec, dry_run=True, recalculate_payroll=recalculate_payroll)
    return relancer_si_calendrier_reserve(
        lambda: _generate(spec, dry_run=False, recalculate_payroll=recalculate_payroll)
    )


def _generate(
    spec: GenerationSpec,
    *,
    dry_run: bool,
    recalculate_payroll: bool,
) -> Dict[str, Any]:
    if not spec.template_cycle:
        return {
            "status": "skipped",
            "reason": "Aucun modèle dans le cycle (plan informatif / forfaitaire).",
            "employees": [],
        }
    if spec.end_date < spec.start_date:
        return {
            "status": "skipped",
            "reason": "Le plan ne couvre pas cette période : vérifiez ses dates.",
            "employees": [],
        }

    templates = plans_repo.get_templates_by_ids(spec.company_id, spec.template_cycle)
    missing = [tid for tid in spec.template_cycle if tid not in templates]
    if missing:
        raise ValueError(f"{accord(len(missing), 'Modèle')} {accord(len(missing), 'introuvable')} : {missing}")

    # Cartes jour ISO → config, dans l'ordre du cycle.
    cycle_maps = [day_config_map(templates[tid].get("day_configs") or []) for tid in spec.template_cycle]
    cycle_ids = list(spec.template_cycle)
    cycle_len = len(cycle_ids)

    def resolve_week_day_map(monday: date) -> Dict[int, Dict[str, Any]]:
        idx = resolve_cycle_week_index(cycle_len, spec.cycle_anchor, monday)
        return cycle_maps[idx]

    def template_id_for_week(monday: date) -> str:
        idx = resolve_cycle_week_index(cycle_len, spec.cycle_anchor, monday)
        return cycle_ids[idx]

    # Résolution des salariés.
    if spec.employee_ids is not None:
        employees = plans_repo.resolve_scope_employees(
            spec.company_id, "employees", {"employee_ids": spec.employee_ids}
        )
    else:
        employees = plans_repo.resolve_scope_employees(
            spec.company_id, spec.scope_type, spec.scope_ref
        )

    months = _months_in_range(spec.start_date, spec.end_date)
    generated_at = datetime.now(timezone.utc).isoformat()
    emp_summaries: List[Dict[str, Any]] = []

    # Jours fériés observés : calculés une fois par mois (partagés entre salariés).
    holidays_cache: Dict[tuple[int, int], set[int]] = {}
    for (year, month) in months:
        holidays_cache[(year, month)] = day_numbers_observed_holidays(
            year, month, spec.company_id
        )

    # Écritures accumulées puis envoyées en lot (bien plus rapide que 1 appel/mois).
    write_payloads: List[Dict[str, Any]] = []
    recalc_targets: List[tuple[str, int, int]] = []

    for emp in employees:
        employee_id = str(emp["id"])
        # La case `is_forfait_jour` d'abord, le libellé en repli : comme le
        # générateur du bulletin forfait. Le libellé seul ne le dit jamais en base.
        is_forfait = est_au_forfait_jours(emp)
        months_summary: List[Dict[str, Any]] = []

        # Une seule lecture des calendriers existants pour toute la plage.
        existing_map: Dict[tuple[int, int], List[Dict[str, Any]]] = {}
        for row in schedule_repository.get_schedules_for_months(employee_id, months):
            key = (row.get("year"), row.get("month"))
            existing_map[key] = extract_calendrier_prevu_from_planned_calendar(
                row.get("planned_calendar")
            )

        entree, sortie = _bornes_du_contrat(emp) if spec.dans_le_contrat else (date.min, date.max)
        debut, fin = max(spec.start_date, entree), min(spec.end_date, sortie)

        def day_in_range(d: date, debut: date = debut, fin: date = fin) -> bool:
            return debut <= d <= fin

        for (year, month) in months:
            if (employee_id, year, month) in spec.mois_a_garder:
                continue
            if spec.dans_le_contrat and not (
                (entree.year, entree.month) <= (year, month) <= (sortie.year, sortie.month)
            ):
                continue
            existing_entries = existing_map.get((year, month), [])
            entries = build_month_calendrier_prevu(
                year,
                month,
                resolve_week_day_map,
                holidays=holidays_cache.get((year, month), set()),
                is_forfait=is_forfait,
                existing_entries=existing_entries,
                overwrite_mode=spec.overwrite_mode,
                template_id_for_week=template_id_for_week,
                day_in_range=day_in_range,
            )
            if spec.dans_le_contrat:
                # Avant l'entrée et après la fin du contrat : rien, pas un « repos »
                # qui resterait si le contrat est prolongé.
                poses = {e.get("jour") for e in existing_entries}
                entries = [
                    e for e in entries
                    if e["jour"] in poses or entree <= date(year, month, e["jour"]) <= sortie
                ]
            if spec.overwrite_mode == FILL_EMPTY and entries == existing_entries:
                continue

            planned_calendar_json = {
                "periode": {"mois": month, "annee": year},
                "source": {
                    "plan_id": spec.plan_id,
                    "template_ids": cycle_ids,
                    "applied_mode": spec.overwrite_mode,
                    "generated_at": generated_at,
                },
                "calendrier_prevu": entries,
            }

            if not dry_run:
                write_payloads.append(
                    {
                        "employee_id": employee_id,
                        "company_id": spec.company_id,
                        "year": year,
                        "month": month,
                        "planned_calendar": planned_calendar_json,
                    }
                )
                if recalculate_payroll:
                    recalc_targets.append((employee_id, year, month))

            months_summary.append(
                {
                    "year": year,
                    "month": month,
                    "weekly_totals": weekly_totals_from_entries(entries, year, month),
                    "days": len(entries),
                }
            )

        emp_summaries.append(
            {
                "employee_id": employee_id,
                "name": f"{emp.get('first_name') or ''} {emp.get('last_name') or ''}".strip(),
                "is_forfait": is_forfait,
                "months": months_summary,
            }
        )

    if not dry_run and write_payloads:
        schedule_repository.bulk_upsert_schedules(write_payloads)
        for (employee_id, year, month) in recalc_targets:
            _safe_recalculate_payroll(employee_id, year, month)

    return {
        "status": "preview" if dry_run else "applied",
        "dry_run": dry_run,
        "plan_id": spec.plan_id,
        "overwrite_mode": spec.overwrite_mode,
        "start_date": spec.start_date.isoformat(),
        "end_date": spec.end_date.isoformat(),
        "employee_count": len(employees),
        "employees": emp_summaries,
    }


def generate_from_plan(
    company_id: str,
    plan_id: str,
    *,
    year: Optional[int] = None,
    overwrite_mode: Optional[str] = None,
    depuis: Optional[date] = None,
    dry_run: bool = False,
    recalculate_payroll: bool = False,
) -> Dict[str, Any]:
    plan = plans_repo.get_plan(company_id, plan_id)
    if not plan:
        raise ValueError(f"Plan {plan_id} introuvable")
    spec = spec_from_plan(plan, year=year, overwrite_mode=overwrite_mode, depuis=depuis)
    result = generate(spec, dry_run=dry_run, recalculate_payroll=recalculate_payroll)
    if not dry_run and result.get("status") == "applied":
        plans_repo.update_plan(company_id, plan_id, {"status": "applied"})
    return result


# Précédence de portée : le plus spécifique passe EN DERNIER (domaine).
_SCOPE_ORDER = SCOPE_ORDER


def generate_all_active_plans(
    company_id: str,
    *,
    year: Optional[int] = None,
    depuis: Optional[date] = None,
    dry_run: bool = False,
    recalculate_payroll: bool = False,
    on_plan_done: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Génère (ou prévisualise) tous les plans actifs d'une société, dans l'ordre
    de précédence pour que les exceptions salarié priment sur les modèles société.

    `on_plan_done` est appelé après chaque plan (progression / streaming CLI).
    """
    plans = plans_repo.list_plans(company_id, active_only=True)
    plans_sorted = sorted(plans, key=_ordre)
    plan_results: List[Dict[str, Any]] = []
    total_employees = 0
    for plan in plans_sorted:
        spec = spec_from_plan(plan, year=year, depuis=depuis)
        result = generate(spec, dry_run=dry_run, recalculate_payroll=recalculate_payroll)
        if not dry_run and result.get("status") == "applied":
            plans_repo.update_plan(company_id, str(plan["id"]), {"status": "applied"})
        total_employees += result.get("employee_count") or 0
        summary = {
            "plan_id": str(plan.get("id")),
            "plan_name": plan.get("name"),
            "scope_type": plan.get("scope_type"),
            "status": result.get("status"),
            "employee_count": result.get("employee_count", 0),
            "reason": result.get("reason"),
        }
        plan_results.append(summary)
        if on_plan_done is not None:
            on_plan_done(summary)
    return {
        "status": "preview" if dry_run else "applied",
        "company_id": company_id,
        "plans_processed": len(plan_results),
        "employee_writes": total_employees,
        "plans": plan_results,
    }


def _safe_recalculate_payroll(employee_id: str, year: int, month: int) -> None:
    """Recalcul paie best-effort — ne bloque jamais la génération."""
    try:
        from app.modules.schedules.application.commands import calculate_payroll_events

        calculate_payroll_events(employee_id, year, month)
    except Exception as e:  # pragma: no cover - défensif
        logger.warning("Recalcul paie ignoré (%s/%s) : %s", month, year, e)


__all__ = [
    "GenerationSpec",
    "generate",
    "generate_from_plan",
    "generate_all_active_plans",
    "poser_un_modele_permanent",
    "prolonger_le_planning_permanent",
    "spec_from_plan",
]


_plan_couvre = plan_couvre


def _ordre(plan: Dict[str, Any]) -> tuple[int, str]:
    """Du plus large au plus précis ; à portée égale, le plan qui commence le plus tard prime."""
    return (_SCOPE_ORDER.get(plan.get("scope_type") or "company", 0), str(plan.get("start_date") or ""))


def _mois_suivant(jour: date) -> date:
    return date(jour.year + jour.month // 12, jour.month % 12 + 1, 1)


def appliquer_les_plans_a_un_salarie(
    company_id: str,
    employee_id: str,
    depuis: date,
    *,
    jusqu_au: Optional[date] = None,
    seulement_les_vides: bool = False,
) -> Dict[str, Any]:
    """Pose le planning d'un nouveau salarié depuis sa date d'embauche.

    Les plans actifs de la société qui le couvrent sont générés pour lui seul, dans
    l'ordre de précédence (société, équipe, service, salarié), à partir de
    `depuis` : le calendrier des autres salariés n'est pas touché. Sans cela, un
    nouvel entrant restait sans planning jusqu'à ce qu'on relance le plan, et la
    génération de son bulletin s'arrêtait sur « calendrier incomplet ».

    `seulement_les_vides` : aucun jour déjà posé ne change. Les plans passent alors du
    plus précis au plus large : le premier qui remplit un jour est celui qui prime.

    Rend `{"mois": ["AAAA-MM", …], "plans": [noms]}` ; vide si aucun plan ne le couvre.
    """
    salaries = plans_repo.resolve_scope_employees(
        company_id, "employees", {"employee_ids": [employee_id]}
    )
    if not salaries:
        return {"mois": [], "plans": []}
    salarie = salaries[0]
    plans = [
        p
        for p in plans_repo.list_plans(company_id, active_only=True)
        if p.get("template_cycle") and _plan_couvre(p, salarie)
    ]
    plans.sort(key=_ordre, reverse=seulement_les_vides)
    mois: set[str] = set()
    noms: List[str] = []
    for plan in plans:
        spec = spec_from_plan(plan, overwrite_mode=FILL_EMPTY if seulement_les_vides else None)
        spec.start_date = max(spec.start_date, depuis)
        if jusqu_au is not None:
            spec.end_date = min(spec.end_date, jusqu_au)
        if spec.start_date > spec.end_date:
            continue
        spec.employee_ids = [str(employee_id)]
        resultat = generate(spec)
        for emp in resultat.get("employees") or []:
            for m in emp.get("months") or []:
                mois.add(f"{int(m['year']):04d}-{int(m['month']):02d}")
        noms.append(str(plan.get("name") or "Plan"))
    return {"mois": sorted(mois), "plans": noms}


def _mois_a_completer(employee_id: str, debut: date, fin: date) -> List[tuple[int, int]]:
    """Les mois de la plage où un jour de semaine n'a ni type ni heures prévues."""
    mois = _months_in_range(debut, fin)
    lus = {
        (int(r.get("year") or 0), int(r.get("month") or 0)): extract_calendrier_prevu_from_planned_calendar(
            r.get("planned_calendar")
        )
        for r in schedule_repository.get_schedules_for_months(employee_id, mois)
    }
    trous: List[tuple[int, int]] = []
    for annee, m in mois:
        poses = {int(e.get("jour") or 0): e for e in lus.get((annee, m)) or []}
        premier = max(debut, date(annee, m, 1))
        dernier = min(fin, _mois_suivant(premier) - timedelta(days=1))
        jours = (premier + timedelta(days=n) for n in range((dernier - premier).days + 1))
        if any(j.weekday() < 5 and is_empty_entry(poses.get(j.day)) for j in jours):
            trous.append((annee, m))
    return trous


def prolonger_le_planning_permanent(
    company_id: str,
    employee_id: str,
    *,
    mois_du_bulletin: Optional[tuple[int, int]] = None,
    aujourd_hui: Optional[date] = None,
) -> Dict[str, Any]:
    """Complète le planning d'un salarié couvert par un plan permanent.

    Elsa, 03/12/2026 : « les modèles de planning dès lors qu'ils sont assignés à
    une personne, tous les mois pas être obligés de le réassigner ». Seuls les
    jours vides sont remplis, dans les bornes du contrat : un jour déjà posé ne
    bouge pas, où qu'il soit. Le mois du bulletin n'est complété que s'il n'a aucun
    planning (paie de janvier faite avant toute autre) ; la suite va du mois en
    cours, ou du mois qui suit le bulletin, jusqu'à la fin de l'année suivante.
    Rend `{"mois": [...], "plans": [...]}`, vide s'il n'y a rien à faire.
    """
    rien: Dict[str, Any] = {"mois": [], "plans": []}
    permanents = [
        p for p in plans_repo.list_plans(company_id, active_only=True) if p.get("template_cycle") and est_permanent(p)
    ]
    if not permanents:
        return rien
    salaries = plans_repo.resolve_scope_employees(company_id, "employees", {"employee_ids": [employee_id]})
    permanents = [p for p in permanents if salaries and _plan_couvre(p, salaries[0])]
    if not permanents:
        return rien
    jour = aujourd_hui or date.today()
    entree, sortie = _bornes_du_contrat(salaries[0])
    depart = min(_parse_date(p.get("start_date"), date(jour.year, 1, 1)) for p in permanents)
    fin = min(horizon_permanent(jour), sortie)
    courant = jour.replace(day=1)
    bulletin = date(*mois_du_bulletin, 1) if mois_du_bulletin else courant
    debut = max(_mois_suivant(bulletin), courant, entree, depart)
    trous = _mois_a_completer(employee_id, debut, fin) if debut <= fin else []
    # Le mois du bulletin lui-même : seulement s'il n'a aucun planning.
    fin_du_bulletin = _mois_suivant(bulletin) - timedelta(days=1)
    if mois_du_bulletin and max(entree, depart) <= fin_du_bulletin and bulletin <= sortie:
        deja = schedule_repository.get_schedules_for_months(employee_id, [mois_du_bulletin])
        if not any(extract_calendrier_prevu_from_planned_calendar(r.get("planned_calendar")) for r in deja):
            trous.insert(0, tuple(mois_du_bulletin))
    if not trous:
        return rien
    premier, dernier = date(*trous[0], 1), _mois_suivant(date(*trous[-1], 1)) - timedelta(days=1)
    return appliquer_les_plans_a_un_salarie(
        company_id, employee_id, max(premier, entree), jusqu_au=dernier, seulement_les_vides=True
    )


def poser_un_modele_permanent(
    company_id: str,
    employee_ids: List[str],
    template_id: str,
    depuis: date,
    *,
    aujourd_hui: Optional[date] = None,
) -> Dict[str, Any]:
    """Assigne un modèle de semaine à des salariés, à partir d'un mois et sans fin.

    `depuis` est le premier jour du mois affiché : l'écran enregistre ce mois-là
    lui-même, le serveur écrit les suivants. Le plan « salariés » est créé, ou
    complété s'il existe déjà pour ce modèle et cette date. Un autre plan permanent
    de ces salariés qui commencerait le même jour ou après leur est retiré : le
    dernier modèle choisi est celui qui vaut. Un plan daté qui vient après (horaire
    d'été) garde sa période, comme avec « Générer ».

    Les jours posés par quelqu'un (absence, activité partielle, école) restent, les
    heures saisies des mois suivants sont remplacées ; un mois déjà passé, ou dont
    le bulletin est validé, ne change pas.
    """
    modele = plans_repo.get_templates_by_ids(company_id, [template_id]).get(template_id)
    if not modele:
        raise ValueError("Ce modèle de semaine n'existe plus : rechargez la page.")
    salaries = plans_repo.resolve_scope_employees(company_id, "employees", {"employee_ids": employee_ids})
    ids = [str(s["id"]) for s in salaries]
    if not ids or set(ids) != {str(e) for e in employee_ids}:
        raise ValueError("Un salarié choisi n'est pas dans cette société : rechargez la page.")

    garde: Optional[Dict[str, Any]] = None
    dates_apres: List[Dict[str, Any]] = []
    for plan in plans_repo.list_plans(company_id, active_only=True):
        if plan.get("scope_type") != "employees":
            continue
        debut_du_plan = _parse_date(plan.get("start_date"), depuis)
        deja = [str(x) for x in (plan.get("scope_ref") or {}).get("employee_ids") or []]
        if not est_permanent(plan):
            if plan.get("template_cycle") and debut_du_plan >= depuis and set(deja) & set(ids):
                dates_apres.append(plan)
            continue
        if [str(t) for t in plan.get("template_cycle") or []] == [template_id] and debut_du_plan == depuis:
            garde = plan
            continue
        restants = [e for e in deja if e not in ids]
        if debut_du_plan >= depuis and len(restants) != len(deja):
            plans_repo.update_plan(
                company_id,
                str(plan["id"]),
                {"scope_ref": {"employee_ids": restants}, "is_active": bool(restants)},
            )
    if garde:
        tous = [str(x) for x in (garde.get("scope_ref") or {}).get("employee_ids") or []]
        plan = plans_repo.update_plan(
            company_id,
            str(garde["id"]),
            {"scope_ref": {"employee_ids": tous + [e for e in ids if e not in tous]}},
        )
    else:
        plan = plans_repo.create_plan(
            company_id,
            {
                "name": f"{modele.get('name') or 'Modèle'} — permanent depuis le {depuis:%d/%m/%Y}",
                "scope_type": "employees",
                "scope_ref": {"employee_ids": ids},
                "template_cycle": [template_id],
                "cycle_anchor": None,
                "start_date": depuis.isoformat(),
                "end_date": None,
                "overwrite_mode": PRESERVE_MANUAL,
                "needs_confirmation": False,
                "notes": "Posé depuis le planning des salariés (« Ce mois et tous les suivants »).",
                "is_active": True,
            },
        )
    ecrire_depuis = max(_mois_suivant(depuis), (aujourd_hui or date.today()).replace(day=1))
    figes = frozenset(plans_repo.mois_des_bulletins_figes(ids, ecrire_depuis.year))
    spec = spec_from_plan(plan, overwrite_mode=OVERWRITE_ALL, depuis=ecrire_depuis)
    spec.employee_ids = ids
    spec.mois_a_garder = figes
    resultat = generate(spec)
    for date_apres in sorted(dates_apres, key=_ordre):
        suite = spec_from_plan(date_apres, overwrite_mode=OVERWRITE_ALL, depuis=ecrire_depuis)
        suite.employee_ids = [
            e for e in ids if e in {str(x) for x in (date_apres.get("scope_ref") or {}).get("employee_ids") or []}
        ]
        suite.mois_a_garder = figes
        generate(suite)
    plans_repo.update_plan(company_id, str(plan["id"]), {"status": "applied"})
    return {
        "plan_id": str(plan["id"]),
        "plan_name": plan.get("name"),
        "employee_count": resultat.get("employee_count", 0),
        "start_date": resultat.get("start_date"),
        "end_date": resultat.get("end_date"),
        "plans_dates_gardes": [str(p.get("name") or "Plan") for p in dates_apres],
    }
