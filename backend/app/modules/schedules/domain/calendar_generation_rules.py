"""
Règles pures de génération des calendriers prévisionnels — domaine, sans I/O.

Un « modèle horaire » est une semaine type : une liste de configurations jour
(`day_configs`) décrivant, pour chaque jour ISO (1 = lundi … 7 = dimanche) :
type, heures prévues paie, horaires indicatifs, pause et pause payée/non payée.

Un « cycle » est une liste ordonnée de modèles (semaine A, B, … N) permettant
l'alternance de semaines (ex. Lewis, salarié 296). Le modèle appliqué à une
semaine donnée dépend de la position de son lundi par rapport à une date
d'ancrage (`cycle_anchor`).

Ce module ne dépend d'aucune base : il est entièrement testable unitairement.
"""
from __future__ import annotations

import calendar as _cal
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence

from app.modules.schedules.domain.break_policy import enrich_day_config_breaks
from app.shared.domain.absence_calendar import is_absence_day

# Types de jour considérés comme travaillés (les autres → 0 h).
WORK_TYPES = {"work", "travail"}

# Types qu'un modèle de semaine pose lui-même. Tout autre type (activité partielle,
# école, congé, arrêt, absence à typer…) a été posé par quelqu'un.
TYPES_DU_MODELE = WORK_TYPES | {"repos", "weekend", "ferie"}

# Modes de génération face à un calendrier déjà présent.
OVERWRITE_ALL = "overwrite_all"          # écrase tout
PRESERVE_MANUAL = "preserve_manual"      # conserve les jours modifiés à la main
FILL_EMPTY = "fill_empty"                # ne remplit que les jours vides
OVERWRITE_MODES = {OVERWRITE_ALL, PRESERVE_MANUAL, FILL_EMPTY}

DAY_KEYS_ISO = {
    1: "monday",
    2: "tuesday",
    3: "wednesday",
    4: "thursday",
    5: "friday",
    6: "saturday",
    7: "sunday",
}


def hhmm(hours: int, minutes: int = 0) -> float:
    """Convertit une notation HHhMM (ex. Cartol « 7h50 » = 7 h 50 min) en heures décimales.

    Attention : « 7h50 » signifie 7 h 50 min, PAS 7,50 h. Utilisé uniquement pour
    construire les presets ; l'ambiguïté métier (ex. Lewis « 7,45 ») reste signalée
    par un flag RH, jamais figée ici.
    """
    return round(hours + minutes / 60.0, 4)


def _to_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def normalize_day_config(raw: Dict[str, Any]) -> Dict[str, Any]:
    """Complète une entrée `day_configs` avec les champs attendus (rétro-compatible).

    Les anciens modèles ne portent que {day, hours, type} : les champs indicatifs
    (horaires, pause, commentaire) sont simplement optionnels.
    """
    day_type = raw.get("type") or "travail"
    is_work = day_type in WORK_TYPES
    hours = _to_float(raw.get("hours"))
    if hours is None:
        hours = 0.0 if not is_work else 0.0
    base = {
        "day": int(raw.get("day") or 0),
        "type": day_type,
        "hours": round(float(hours), 4),
        "start": raw.get("start") or None,
        "end": raw.get("end") or None,
        "break_minutes": int(raw.get("break_minutes") or 0),
        "break_paid": bool(raw.get("break_paid", False)),
        "comment": raw.get("comment") or None,
    }
    if raw.get("breaks"):
        base["breaks"] = raw["breaks"]
    return enrich_day_config_breaks(base)


def week_weekly_hours(day_configs: Sequence[Dict[str, Any]]) -> float:
    """Total hebdomadaire recalculé depuis les jours (source de vérité)."""
    total = 0.0
    for cfg in day_configs:
        norm = normalize_day_config(cfg)
        if norm["type"] in WORK_TYPES:
            total += norm["hours"]
    return round(total, 2)


def day_config_map(day_configs: Sequence[Dict[str, Any]]) -> Dict[int, Dict[str, Any]]:
    """Indexe les jours d'un modèle par jour ISO (1-7)."""
    out: Dict[int, Dict[str, Any]] = {}
    for cfg in day_configs:
        norm = normalize_day_config(cfg)
        if 1 <= norm["day"] <= 7:
            out[norm["day"]] = norm
    return out


# Précédence de portée : le plus spécifique passe EN DERNIER pour écraser le plus
# large (ex. l'exception salarié Rina/Sihem écrase le modèle société MBC).
SCOPE_ORDER = {"company": 0, "team": 1, "service": 2, "employees": 3}


def plan_couvre(plan: Dict[str, Any], salarie: Dict[str, Any]) -> bool:
    """Le plan s'applique-t-il à ce salarié (société, équipe, service, liste) ?"""
    portee = plan.get("scope_type") or "company"
    ref = plan.get("scope_ref") or {}
    if portee == "company":
        return True
    if portee == "team":
        return bool(ref.get("team_id")) and str(ref.get("team_id")) == str(salarie.get("team_id") or "")
    if portee == "service":
        return bool(ref.get("service_id")) and str(ref.get("service_id")) == str(salarie.get("service_id") or "")
    if portee == "employees":
        return str(salarie.get("id")) in {str(x) for x in (ref.get("employee_ids") or [])}
    return False


def monday_of(d: date) -> date:
    return d - timedelta(days=d.weekday())


def resolve_cycle_week_index(
    cycle_len: int, cycle_anchor: date, monday: date
) -> int:
    """Position (0-based) de la semaine `monday` dans un cycle de `cycle_len` semaines.

    Un cycle d'une seule semaine renvoie toujours 0 (pas d'alternance).
    """
    if cycle_len <= 1:
        return 0
    delta_weeks = (monday_of(monday) - monday_of(cycle_anchor)).days // 7
    return delta_weeks % cycle_len


def is_empty_entry(entry: Optional[Dict[str, Any]]) -> bool:
    """Un jour est « vide » s'il n'existe pas, ou s'il est travaillé sans heure prévue.

    Un repos, une absence ou un férié sans heure n'est pas vide : le remplir en
    ferait un jour de travail.
    """
    if not entry:
        return True
    if entry.get("type") and entry.get("type") not in WORK_TYPES:
        return False
    return entry.get("heures_prevues") in (None, "")


def pose_par_quelqu_un(entry: Optional[Dict[str, Any]]) -> bool:
    """Vrai si une génération ne doit jamais effacer ce jour.

    Une absence validée, et tout jour dont aucun modèle n'est l'auteur : activité
    partielle (elle ne vit qu'au calendrier), école d'un apprenti, congé repris,
    week-end d'un arrêt (il porte la nature et les dates de l'arrêt).
    """
    if not entry:
        return False
    if is_absence_day(entry):
        return True
    type_jour = entry.get("type")
    if type_jour and type_jour not in TYPES_DU_MODELE:
        return True
    return type_jour not in WORK_TYPES and bool(entry.get("arret_type"))


def build_month_calendrier_prevu(
    year: int,
    month: int,
    resolve_week_day_map: Callable[[date], Dict[int, Dict[str, Any]]],
    *,
    holidays: Optional[set[int]] = None,
    is_forfait: bool = False,
    existing_entries: Optional[Sequence[Dict[str, Any]]] = None,
    overwrite_mode: str = OVERWRITE_ALL,
    template_id_for_week: Optional[Callable[[date], Optional[str]]] = None,
    day_in_range: Optional[Callable[[date], bool]] = None,
) -> List[Dict[str, Any]]:
    """Construit le `calendrier_prevu` d'un mois (liste d'entrées par jour).

    `resolve_week_day_map(monday)` renvoie la carte jour ISO → config pour la
    semaine du lundi donné (gère l'alternance en amont). Les jours fériés observés
    (`holidays`, numéros de jour du mois) deviennent des jours `ferie` à 0 h. En
    forfait jour, un jour travaillé vaut 1, sinon 0.
    """
    if overwrite_mode not in OVERWRITE_MODES:
        overwrite_mode = OVERWRITE_ALL
    holidays = holidays or set()
    existing_by_day: Dict[int, Dict[str, Any]] = {}
    for e in existing_entries or []:
        try:
            existing_by_day[int(e.get("jour"))] = e
        except (TypeError, ValueError):
            continue

    num_days = _cal.monthrange(year, month)[1]
    out: List[Dict[str, Any]] = []
    for day in range(1, num_days + 1):
        current = date(year, month, day)
        iso = current.isoweekday()
        existing = existing_by_day.get(day)

        # Hors de la période du plan : on ne régénère pas (on préserve l'existant,
        # sinon jour repos neutre pour ne pas écraser d'autres plans).
        if day_in_range is not None and not day_in_range(current):
            if existing:
                out.append(dict(existing))
            elif overwrite_mode != FILL_EMPTY:
                # En remplissage des vides, le jour reste vide : un autre plan,
                # ou un contrat prolongé, le posera.
                out.append(_make_entry(day, "repos", 0.0, None, is_forfait=False))
            continue

        # Un jour posé par quelqu'un (absence, activité partielle, école) n'est
        # jamais balayé par une régénération : l'écraser l'annulerait en silence.
        # Un `origine` mal posé ne peut pas geler un jour travaillé : seul le
        # type du jour compte alors.
        if pose_par_quelqu_un(existing):
            out.append(dict(existing))
            continue

        # Modes de préservation : on garde l'entrée existante sans régénérer.
        if overwrite_mode == PRESERVE_MANUAL and existing and existing.get("manuel"):
            out.append(dict(existing))
            continue
        if overwrite_mode == FILL_EMPTY and not is_empty_entry(existing):
            out.append(dict(existing))
            continue

        monday = monday_of(current)
        day_map = resolve_week_day_map(monday)
        cfg = day_map.get(iso)

        if day in holidays:
            entry = _make_entry(day, "ferie", 0.0, None, is_forfait=False)
        elif cfg is None or cfg["type"] not in WORK_TYPES:
            day_type = cfg["type"] if cfg else "repos"
            entry = _make_entry(day, day_type, 0.0, cfg, is_forfait=False)
        else:
            entry = _make_entry(day, cfg["type"], cfg["hours"], cfg, is_forfait=is_forfait)

        if template_id_for_week is not None:
            entry["source_template_id"] = template_id_for_week(monday)
        entry["manuel"] = False
        out.append(entry)
    return out


def _make_entry(
    day: int,
    day_type: str,
    hours: float,
    cfg: Optional[Dict[str, Any]],
    *,
    is_forfait: bool,
) -> Dict[str, Any]:
    is_work = day_type in WORK_TYPES
    if is_forfait:
        heures_prevues: float = 1.0 if is_work else 0.0
    else:
        heures_prevues = round(float(hours), 4) if is_work else 0.0
    entry: Dict[str, Any] = {
        "jour": day,
        "type": day_type,
        "heures_prevues": heures_prevues,
    }
    if cfg:
        if cfg.get("start"):
            entry["start"] = cfg["start"]
        if cfg.get("end"):
            entry["end"] = cfg["end"]
        unpaid = int(cfg.get("unpaid_break_minutes") or 0)
        paid = int(cfg.get("paid_break_minutes") or 0)
        if unpaid > 0:
            entry["unpaid_break_minutes"] = unpaid
            entry["pause_min"] = unpaid
            entry["pause_payee"] = False
        elif cfg.get("break_minutes"):
            entry["pause_min"] = cfg["break_minutes"]
            entry["pause_payee"] = bool(cfg.get("break_paid", False))
        if paid > 0:
            entry["paid_break_minutes"] = paid
        breaks = cfg.get("breaks")
        if isinstance(breaks, list) and breaks:
            entry["breaks"] = breaks
        if cfg.get("comment"):
            entry["commentaire"] = cfg["comment"]
    return entry


def weekly_totals_from_entries(
    entries: Sequence[Dict[str, Any]], year: int, month: int
) -> Dict[str, float]:
    """Totaux par semaine ISO (clé « YYYY-WW ») — pour aperçu RH et tests."""
    totals: Dict[str, float] = {}
    for e in entries:
        try:
            day = int(e.get("jour"))
        except (TypeError, ValueError):
            continue
        iso_year, iso_week, _ = date(year, month, day).isocalendar()
        key = f"{iso_year}-W{iso_week:02d}"
        totals[key] = round(totals.get(key, 0.0) + float(e.get("heures_prevues") or 0.0), 2)
    return totals


__all__ = [
    "WORK_TYPES",
    "pose_par_quelqu_un",
    "OVERWRITE_ALL",
    "PRESERVE_MANUAL",
    "FILL_EMPTY",
    "OVERWRITE_MODES",
    "hhmm",
    "normalize_day_config",
    "week_weekly_hours",
    "day_config_map",
    "monday_of",
    "resolve_cycle_week_index",
    "is_empty_entry",
    "build_month_calendrier_prevu",
    "weekly_totals_from_entries",
]
