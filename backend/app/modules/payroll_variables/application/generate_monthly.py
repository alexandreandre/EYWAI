"""Génération mensuelle variables paie."""

from __future__ import annotations

import calendar
import re
from collections.abc import Collection
from datetime import date, timedelta
from typing import Any

from app.core.database import supabase
from app.modules.payroll.application.periode_variables_service import (
    resoudre_fenetre_variables,
)
from app.modules.payroll.engine.baremes_loader import (
    assembler_baremes,
    charger_db_baremes,
)
from app.shared.domain.employment_rules import est_au_forfait_jours
from app.modules.payroll_variables.domain.assiduite import (
    evaluer_assiduite_des_semaines,
    evaluer_assiduite_du_mois,
)
from app.modules.payroll_variables.domain.astreinte_km import (
    evaluate_astreinte_weekend_km,
    read_deplacement_astreinte,
)
from app.modules.payroll_variables.domain.astreinte_week import (
    evaluate_astreinte_week_tiered,
)
from app.modules.payroll_variables.domain.astreinte_weekend_majoration import (
    LIBELLE_PRIME_ASTREINTE,
    MENTION_MOIS_ENTIER,
    evaluate_astreinte_weekend_majoration,
    semaines_d_astreinte_de_la_periode,
)
from app.modules.payroll_variables.domain.heures_de_nuit import (
    heures_de_nuit_des_pointages,
)
from app.modules.payroll_variables.domain.hourly_rate import resolve_hourly_rate
from app.modules.payroll_variables.domain.jours_travailles import (
    detail_jours_travailles,
    index_calendrier,
)
from app.modules.payroll_variables.domain.presence_week import evaluate_presence_weeks
from app.modules.payroll_variables.domain.rules import (
    compute_rule_amount,
    employee_matches_conditions,
)
from app.modules.payroll_variables.domain.transport_allowance import (
    est_absent_tout_le_mois,
    montant_transport_mensuel,
)
from app.modules.payroll_variables.infrastructure import repository as repo
from app.modules.payroll_variables.infrastructure.absence_queries import (
    list_locked_shift_dates_for_employee,
    list_validated_absences_for_employees_in_range,
)


def _month_bounds(year: int, month: int) -> tuple[date, date]:
    _, last = calendar.monthrange(year, month)
    return date(year, month, 1), date(year, month, last)


def _bornes_variables(company_id: str, year: int, month: int) -> tuple[date, date]:
    """Fenêtre sur laquelle les règles de variables comptent.

    Les primes de présence, d'astreinte ou de poste portent sur les mêmes
    semaines que les heures sup et les paniers, pas sur le mois civil.

    Repli sur le mois si la résolution échoue : une prime calculée sur la
    mauvaise fenêtre vaut mieux qu'une génération qui tombe.
    """
    try:
        fenetre = resoudre_fenetre_variables(str(company_id), year, month)
        return fenetre.debut, fenetre.fin
    except Exception:  # noqa: BLE001 — repli volontaire, cf. docstring
        return _month_bounds(year, month)


def _bornes_du_contrat(emp: dict[str, Any], start: date, end: date) -> tuple[date, date]:
    """La fenêtre des variables, à partir du début du contrat de la fiche.

    Vide (début après la fin) si le contrat commence après la fenêtre : les
    règles qui comptent des jours ne comptent rien, une prime fixe du mois reste.

    Un mois où un contrat finit et un autre commence a deux bulletins [D3] : le
    planning du mois porte les jours des deux contrats, ceux de l'ancien ne
    sont pas payés au nouveau. La fin de contrat de la fiche n'est pas lue :
    des fiches actives en portent une dépassée (renouvellement non reporté), et
    le bulletin de l'ancien contrat ne relance jamais ses variables.
    """
    debut = _parse_date_iso(emp.get("date_debut_execution") or emp.get("hire_date"))
    return (max(start, debut) if debut else start), end


def _dans_le_contrat(
    calendrier: list[dict[str, Any]], year: int, month: int, debut: date, fin: date
) -> list[dict[str, Any]]:
    """Les jours du calendrier du mois qui tombent dans le contrat."""
    garde = []
    for entree in calendrier:
        try:
            jour = date(year, month, int(entree.get("jour")))
        except (TypeError, ValueError):
            continue
        if debut <= jour <= fin:
            garde.append(entree)
    return garde


def _slug_prime_id(label: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")
    return slug or "prime"


def _count_astreinte_weeks(employee_id: str, start: date, end: date) -> int:
    dates = _astreinte_shift_dates(employee_id, start, end)
    weeks: set[str] = set()
    for d in dates:
        monday = d - timedelta(days=d.weekday())
        weeks.add(monday.isoformat())
    return len(weeks)


def _astreinte_shift_dates(employee_id: str, start: date, end: date) -> list[date]:
    resp = (
        supabase.table("shifts")
        .select("shift_date")
        .eq("employee_id", employee_id)
        .in_("transverse_category", ["astreinte", "on_call"])
        .gte("shift_date", start.isoformat())
        .lte("shift_date", end.isoformat())
        .execute()
    )
    dates: list[date] = []
    for row in resp.data or []:
        d_raw = row.get("shift_date")
        if not d_raw:
            continue
        dates.append(date.fromisoformat(str(d_raw)[:10]))
    return dates


def _parse_date_iso(valeur: Any) -> date | None:
    """Parse une date ISO issue de la base ; None si absente ou invalide."""
    if not valeur:
        return None
    if isinstance(valeur, date):
        return valeur
    try:
        return date.fromisoformat(str(valeur)[:10])
    except ValueError:
        return None


def _jours_absence(rows: list[dict[str, Any]], start: date, end: date) -> set[date]:
    """Jours couverts par les absences validées, bornés au mois.

    Les absences sont stockées comme une liste de jours explicites
    (`absence_requests.selected_days`), pas comme un intervalle début/fin.
    """
    jours: set[date] = set()
    for row in rows:
        for raw in row.get("selected_days") or []:
            jour = _parse_date_iso(raw)
            if jour and start <= jour <= end:
                jours.add(jour)
    return jours


def _load_calendrier_reel(employee_id: str, year: int, month: int) -> list[dict[str, Any]]:
    resp = (
        supabase.table("employee_schedules")
        .select("actual_hours")
        .eq("employee_id", employee_id)
        .eq("year", year)
        .eq("month", month)
        .limit(1)
        .execute()
    )
    rows = resp.data or []
    if not rows:
        return []
    actual = rows[0].get("actual_hours") or {}
    if not isinstance(actual, dict):
        return []
    cal = actual.get("calendrier_reel") or []
    return cal if isinstance(cal, list) else []


def _calendriers_de_la_fenetre(
    employee_id: str, debut: date, fin: date
) -> tuple[dict[date, Any], dict[date, Any]]:
    """Calendriers prévu et réel du salarié sur les mois couverts par la fenêtre."""
    mois: list[tuple[int, int]] = []
    curseur = date(debut.year, debut.month, 1)
    while curseur <= fin:
        mois.append((curseur.year, curseur.month))
        curseur = date(curseur.year + (curseur.month == 12), curseur.month % 12 + 1, 1)
    prevu: dict[date, Any] = {}
    reel: dict[date, Any] = {}
    for annee, m in mois:
        resp = (
            supabase.table("employee_schedules")
            .select("planned_calendar, actual_hours")
            .eq("employee_id", employee_id)
            .eq("year", annee)
            .eq("month", m)
            .limit(1)
            .execute()
        )
        row = (resp.data or [{}])[0] if resp.data else {}
        planned = row.get("planned_calendar") or {}
        actual = row.get("actual_hours") or {}
        if isinstance(planned, dict):
            prevu.update(index_calendrier(annee, m, planned.get("calendrier_prevu")))
        if isinstance(actual, dict):
            reel.update(index_calendrier(annee, m, actual.get("calendrier_reel")))
    return prevu, reel


def _noms_des_saisies_du_mois(employee_id: str, year: int, month: int) -> list[str]:
    """Libellés des saisies positives du mois du salarié (primes saisies à la main)."""
    resp = (
        supabase.table("monthly_inputs")
        .select("name, amount")
        .eq("employee_id", employee_id)
        .eq("year", year)
        .eq("month", month)
        .execute()
    )
    return [
        str(r.get("name") or "")
        for r in resp.data or []
        if float(r.get("amount") or 0) > 0
    ]


def _mois_voisins(year: int, month: int) -> list[tuple[int, int]]:
    """Le mois d'avant et le mois d'après."""
    avant = (year - 1, 12) if month == 1 else (year, month - 1)
    apres = (year + 1, 1) if month == 12 else (year, month + 1)
    return [avant, apres]


def _load_manual_trips(
    employee_id: str, year: int, month: int, input_name: str | None
) -> float:
    if not input_name:
        return 0.0
    resp = (
        supabase.table("monthly_inputs")
        .select("amount")
        .eq("employee_id", employee_id)
        .eq("year", year)
        .eq("month", month)
        .eq("name", input_name)
        .limit(1)
        .execute()
    )
    rows = resp.data or []
    if not rows:
        return 0.0
    return float(rows[0].get("amount") or 0)


def _fetch_baremes_km() -> dict[str, Any]:
    db = charger_db_baremes(supabase)
    assembled = assembler_baremes(db)
    km = assembled.get("baremes_km") or {}
    return km if isinstance(km, dict) else {}


def _shift_payroll_summary(employee_id: str, year: int, month: int) -> dict[str, Any]:
    resp = (
        supabase.table("employee_schedules")
        .select("payroll_events")
        .eq("employee_id", employee_id)
        .eq("year", year)
        .eq("month", month)
        .limit(1)
        .execute()
    )
    rows = resp.data or []
    if not rows:
        return {}
    events = rows[0].get("payroll_events") or {}
    if not isinstance(events, dict):
        return {}
    summary = events.get("shift_payroll_summary") or {}
    return summary if isinstance(summary, dict) else {}


def _modulation_balance_hours(
    employee_id: str, company_id: str, year: int
) -> float:
    resp = (
        supabase.table("employee_modulation_counters")
        .select("balance_hours")
        .eq("employee_id", employee_id)
        .eq("company_id", company_id)
        .eq("year", year)
        .limit(1)
        .execute()
    )
    rows = resp.data or []
    if rows:
        return float(rows[0].get("balance_hours") or 0)
    return 0.0


def _count_planning_shift_entries(
    employee_id: str,
    year: int,
    month: int,
    shift_type_codes: list[str] | None,
) -> float:
    resp = (
        supabase.table("employee_schedules")
        .select("payroll_events")
        .eq("employee_id", employee_id)
        .eq("year", year)
        .eq("month", month)
        .limit(1)
        .execute()
    )
    rows = resp.data or []
    if not rows:
        return 0.0
    events = rows[0].get("payroll_events") or {}
    if not isinstance(events, dict):
        return 0.0
    planning_hours = events.get("planning_hours") or []
    if not isinstance(planning_hours, list):
        return 0.0
    codes = {c.lower() for c in (shift_type_codes or [])}
    count = 0.0
    for entry in planning_hours:
        if not isinstance(entry, dict):
            continue
        code = str(entry.get("shift_type_code") or "").lower()
        if not codes or code in codes:
            count += 1.0
    return count


def _count_shift_type_occurrences(
    employee_id: str,
    company_id: str,
    year: int,
    month: int,
    shift_type_codes: list[str] | None,
    bornes: tuple[date, date] | None = None,
) -> float:
    fenetre = _bornes_variables(company_id, year, month)
    start, end = bornes or fenetre
    resp = (
        supabase.table("shifts")
        .select("shift_date, shift_types(code)")
        .eq("employee_id", employee_id)
        .eq("is_locked", True)
        .is_("transverse_category", "null")
        .gte("shift_date", start.isoformat())
        .lte("shift_date", end.isoformat())
        .execute()
    )
    count = 0.0
    codes = {c.lower() for c in (shift_type_codes or [])}
    for row in resp.data or []:
        st = row.get("shift_types") if isinstance(row.get("shift_types"), dict) else {}
        code = str(st.get("code") or "").lower()
        if not codes or code in codes:
            count += 1.0
    if count > 0:
        return count
    # Le résumé du planning compte tout le mois : il ne sert pas à un contrat
    # qui commence ou finit dans la fenêtre [D3].
    if (start, end) != tuple(fenetre):
        return 0.0
    return _count_planning_shift_entries(employee_id, year, month, shift_type_codes)


def heures_de_nuit_du_calendrier(
    employee_id: str, debut: date, fin: date, conditions: dict[str, Any]
) -> float:
    """Heures de nuit des jours réels pointés de la fenêtre (plage de nuit,
    22 h-6 h par défaut), pause retirée, départ et arrivée manquants complétés
    comme le dit `domain.heures_de_nuit`."""
    prevu, reel = _calendriers_de_la_fenetre(employee_id, debut, fin)
    return heures_de_nuit_des_pointages(
        prevu,
        reel,
        debut,
        fin,
        conditions.get("nuit_de") or "22:00",
        conditions.get("nuit_a") or "06:00",
    )["heures"]


def _resolve_quantity(
    rule: dict[str, Any],
    employee_id: str,
    company_id: str,
    year: int,
    month: int,
    bornes: tuple[date, date] | None = None,
) -> float:
    """`bornes` : la fenêtre des variables bornée au contrat de la fiche [D3]."""
    rule_type = rule.get("rule_type") or ""
    fenetre = _bornes_variables(company_id, year, month)
    start, end = bornes or fenetre
    resume_du_mois = (start, end) == tuple(fenetre)
    if rule_type == "per_astreinte_week":
        return float(_count_astreinte_weeks(employee_id, start, end))
    if rule_type == "per_modulation_payout":
        return max(0.0, _modulation_balance_hours(employee_id, company_id, year))
    if rule_type == "per_night_hour":
        summary = _shift_payroll_summary(employee_id, year, month) if resume_du_mois else {}
        night = float(summary.get("night_hours") or 0)
        if night > 0:
            return night
        from app.modules.planning.application.shift_payroll_aggregation import (
            aggregate_shift_payroll_metrics,
        )

        live = aggregate_shift_payroll_metrics(
            employee_id, year, month, company_id=company_id, start=start, end=end
        )
        if float(live.get("night_hours") or 0) > 0 or not (rule.get("conditions") or {}).get(
            "depuis_les_pointages"
        ):
            return float(live.get("night_hours") or 0)
        # Règle réglée « depuis les pointages » (Cartol, 17/11) : sans planning,
        # heures de nuit lues sur l'heure de début et de fin des jours pointés.
        return heures_de_nuit_du_calendrier(
            employee_id, start, end, rule.get("conditions") or {}
        )
    if rule_type == "per_shift_type":
        shift_codes = (rule.get("conditions") or {}).get("shift_type_codes")
        codes = [str(c) for c in shift_codes] if isinstance(shift_codes, list) else None
        return _count_shift_type_occurrences(
            employee_id, company_id, year, month, codes, bornes=(start, end)
        )
    if rule_type == "per_week_without_absence":
        return 0.0
    return 1.0


def _bonus_type_meta(
    rule: dict[str, Any],
) -> tuple[str, bool, bool, str | None, str | None, str | None]:
    """Retourne label, is_socially_taxed, is_taxable, catalog_prime_id,
    export_code, situation_repas."""
    conditions = rule.get("conditions") or {}
    catalog_from_rule = conditions.get("catalog_prime_id")
    catalog_id = str(catalog_from_rule) if catalog_from_rule else None
    export_code: str | None = None
    cond_export = conditions.get("export_code")
    if cond_export:
        export_code = str(cond_export)
    situation_repas: str | None = None

    if rule.get("bonus_type_id"):
        resp = (
            supabase.table("company_bonus_types")
            .select(
                "libelle, soumise_a_cotisations, soumise_a_impot, export_code, "
                "situation_repas"
            )
            .eq("id", rule["bonus_type_id"])
            .limit(1)
            .execute()
        )
        rows = resp.data or []
        if rows:
            row = rows[0]
            libelle = str(row.get("libelle") or rule.get("label") or rule.get("code"))
            social = bool(row.get("soumise_a_cotisations", True))
            taxable = bool(row.get("soumise_a_impot", True))
            raw_export = row.get("export_code")
            export_code = str(raw_export) if raw_export else None
            raw_situation = row.get("situation_repas") or conditions.get("situation_repas")
            situation_repas = str(raw_situation) if raw_situation else None
            if not catalog_id:
                low = libelle.lower()
                if "panier" in low or "repas" in low:
                    catalog_id = "indemnite_panier_repas"
            return libelle, social, taxable, catalog_id, export_code, situation_repas

    label = str(rule.get("label") or rule.get("code") or "Variable paie")
    if not catalog_id:
        low = label.lower()
        if "panier" in low or "repas" in low:
            catalog_id = "indemnite_panier_repas"
    if conditions.get("situation_repas"):
        situation_repas = str(conditions["situation_repas"])
    if catalog_id == "indemnite_panier_repas":
        # Un panier est un frais : non soumis, exonéré par panier jusqu'au
        # plafond Urssaf, l'excédent réintégré par le bulletin. Soumis, il
        # serait payé comme une prime ordinaire (tout cotisé).
        return label, False, False, catalog_id, export_code, situation_repas
    return label, True, True, catalog_id, export_code, situation_repas


def _append_generated_input(
    *,
    company_id: str,
    preview: list[dict[str, Any]],
    written: int,
    dry_run: bool,
    rule: dict[str, Any],
    emp: dict[str, Any],
    eid: str,
    year: int,
    month: int,
    amount: float,
    quantity: float,
    name_suffix: str,
    details: dict[str, Any] | None = None,
    retirer_si_zero: bool = False,
) -> int:
    if amount <= 0:
        if retirer_si_zero and not dry_run and rule.get("generation_mode") == "auto":
            # La règle retombe à 0 (prime perdue, aucun poste retenu) : la
            # saisie écrite par une génération précédente ne doit pas rester.
            label = _bonus_type_meta(rule)[0]
            repo.retirer_saisie_generee(
                eid, year, month, f"{label} — {name_suffix}" if name_suffix else label
            )
        return written
    label, social, taxable, catalog_id, export_code, situation_repas = _bonus_type_meta(rule)
    input_name = f"{label} — {name_suffix}" if name_suffix else label
    entry: dict[str, Any] = {
        "employee_id": eid,
        "first_name": emp.get("first_name"),
        "last_name": emp.get("last_name"),
        "rule_code": rule.get("code"),
        "rule_label": rule.get("label"),
        "amount": amount,
        "quantity": quantity,
    }
    if details:
        entry["details"] = details
    preview.append(entry)
    if not dry_run and rule.get("generation_mode") == "auto":
        payload: dict[str, Any] = {
            # monthly_inputs.company_id est NOT NULL : sans elle, l'insertion
            # échouait toujours et la prime manquait au bulletin (24/11).
            "company_id": company_id,
            "employee_id": eid,
            "year": year,
            "month": month,
            "name": input_name,
            "description": f"Auto: {rule.get('code')}",
            "amount": amount,
            "is_socially_taxed": social,
            "is_taxable": taxable,
            "payroll_quantity": quantity,
        }
        if rule.get("bonus_type_id"):
            payload["bonus_type_id"] = rule["bonus_type_id"]
        if catalog_id:
            payload["catalog_prime_id"] = catalog_id
        if export_code:
            payload["export_code"] = export_code
        if situation_repas:
            payload["situation_repas"] = situation_repas
        repo.upsert_monthly_input(payload)
        return written + 1
    return written


def generate_monthly_variables(
    company_id: str,
    year: int,
    month: int,
    *,
    dry_run: bool = False,
    employee_id: str | None = None,
    types_de_regle: Collection[str] | None = None,
) -> dict[str, Any]:
    """Variables automatiques du mois, pour les salariés actifs de la société.

    Avec `employee_id`, pour ce seul salarié : la génération de son bulletin ne
    doit pas réécrire les variables du mois des autres [J8]. Avec
    `types_de_regle`, seulement les règles de ces types (lecture des jours sans
    heure d'arrivée, `alertes_paniers`).
    """
    rules = [
        r
        for r in repo.list_rules(company_id)
        if r.get("enabled") and (types_de_regle is None or r.get("rule_type") in types_de_regle)
    ]
    requete = (
        supabase.table("employees")
        .select(
            "id, first_name, last_name, statut, specificites_paie, "
            "salaire_de_base, duree_hebdomadaire, hire_date, contract_end_date, "
            "date_debut_execution, is_forfait_jour, contract_type"
        )
        .eq("company_id", company_id)
        .in_("employment_status", ["actif", "active"])
    )
    if employee_id:
        requete = requete.eq("id", str(employee_id))
    emp_resp = requete.execute()
    employees = emp_resp.data or []
    # Le taux horaire des règles (heures de nuit, pause payée, astreinte) au
    # salaire que le bulletin du mois paie, pas à celui de la fiche ce jour :
    # octobre relu après le SMIC du 01/12/2026 était majoré au SMIC de décembre
    # (F6 du 05/12/2026).
    from app.modules.employees.application.salaire_du_mois import (
        fiches_au_salaire_du_mois,
    )

    employees = fiches_au_salaire_du_mois(supabase, company_id, employees, year, month)
    preview: list[dict[str, Any]] = []
    written = 0
    start, end = _bornes_variables(company_id, year, month)
    employee_ids = [str(e["id"]) for e in employees]
    # Six jours de plus avant : la semaine d'assiduité payée ce mois-ci peut
    # commencer le mois d'avant. Chaque règle borne ensuite ses jours.
    all_absences = list_validated_absences_for_employees_in_range(
        employee_ids, start - timedelta(days=6), end
    )
    absences_by_employee: dict[str, list[dict[str, Any]]] = {}
    for row in all_absences:
        eid_key = str(row.get("employee_id") or "")
        if eid_key:
            absences_by_employee.setdefault(eid_key, []).append(row)
    special_days = repo.list_special_days(company_id, year, month)
    needs_km_bareme = any(
        r.get("rule_type") == "per_astreinte_weekend_km" for r in rules
    )
    baremes_km = _fetch_baremes_km() if needs_km_bareme else {}
    # Lectures de l'astreinte d'un salarié, communes aux règles samedi et dimanche.
    cache_astreinte: dict[str, dict[str, Any]] = {}
    # Lignes écrites (règle en automatique) que la RH doit vérifier : dites sur
    # le bulletin quand la génération précède le bulletin.
    a_verifier: list[dict[str, Any]] = []

    for rule in rules:
        conditions = rule.get("conditions") or {}
        rule_type = rule.get("rule_type") or ""
        for emp in employees:
            if not employee_matches_conditions(emp, conditions):
                continue
            eid = str(emp["id"])
            # Les jours du contrat de la fiche seulement [D3].
            bornes = _bornes_du_contrat(emp, start, end)
            debut_c, fin_c = bornes

            if rule_type == "transport_domicile_travail":
                # Le montant vient de la fiche salarié (avenant signé), pas de la
                # règle : une seule règle par entreprise sert tous les
                # bénéficiaires, chacun avec le sien.
                spec = emp.get("specificites_paie") or {}
                transport = (
                    (spec.get("transport") or {}) if isinstance(spec, dict) else {}
                )
                try:
                    contractuel = float(transport.get("indemnite_mensuelle_nette") or 0)
                except (TypeError, ValueError):
                    contractuel = 0.0
                if contractuel <= 0:
                    continue
                amount = montant_transport_mensuel(
                    contractuel,
                    debut_mois=start,
                    fin_mois=end,
                    date_entree=_parse_date_iso(emp.get("hire_date")),
                    date_sortie=_parse_date_iso(emp.get("contract_end_date")),
                    date_effet=_parse_date_iso(transport.get("indemnite_date_effet")),
                    absent_tout_le_mois=est_absent_tout_le_mois(
                        _jours_absence(absences_by_employee.get(eid, []), start, end),
                        start,
                        end,
                    ),
                )
                written = _append_generated_input(
                    company_id=company_id,
                    preview=preview,
                    written=written,
                    dry_run=dry_run,
                    rule=rule,
                    emp=emp,
                    eid=eid,
                    year=year,
                    month=month,
                    amount=amount,
                    quantity=1.0,
                    name_suffix="",
                )
                continue

            if rule_type == "per_astreinte_weekend_km":
                manual_name = conditions.get("manual_trips_input_name")
                manual_trips = _load_manual_trips(
                    eid, year, month, str(manual_name) if manual_name else None
                )
                km_result = evaluate_astreinte_weekend_km(
                    rule,
                    emp,
                    year=year,
                    month=month,
                    calendrier_reel=_dans_le_contrat(
                        _load_calendrier_reel(eid, year, month), year, month, debut_c, fin_c
                    ),
                    astreinte_shift_dates=_astreinte_shift_dates(eid, debut_c, fin_c),
                    baremes_km=baremes_km,
                    manual_trips=manual_trips,
                )
                amount = float(km_result.get("amount") or 0)
                qty = float(km_result.get("quantity") or 0)
                details = km_result.get("details") or {}
                show_skipped = dry_run and read_deplacement_astreinte(emp) is not None
                if amount <= 0 and not show_skipped:
                    continue
                label, social, taxable, catalog_id, export_code, situation_repas = _bonus_type_meta(rule)
                entry: dict[str, Any] = {
                    "employee_id": eid,
                    "first_name": emp.get("first_name"),
                    "last_name": emp.get("last_name"),
                    "rule_code": rule.get("code"),
                    "rule_label": rule.get("label"),
                    "amount": amount,
                    "quantity": qty,
                    "details": details,
                }
                preview.append(entry)
                if amount > 0 and not dry_run and rule.get("generation_mode") == "auto":
                    payload: dict[str, Any] = {
                        # monthly_inputs.company_id est NOT NULL (RG9) : comme
                        # `_append_generated_input`, sans quoi l'insertion échoue.
                        "company_id": company_id,
                        "employee_id": eid,
                        "year": year,
                        "month": month,
                        "name": label,
                        "description": f"Auto: {rule.get('code')}",
                        "amount": amount,
                        "is_socially_taxed": social,
                        "is_taxable": taxable,
                        "payroll_quantity": qty,
                    }
                    if rule.get("bonus_type_id"):
                        payload["bonus_type_id"] = rule["bonus_type_id"]
                    if catalog_id:
                        payload["catalog_prime_id"] = catalog_id
                    if export_code:
                        payload["export_code"] = export_code
                    if situation_repas:
                        payload["situation_repas"] = situation_repas
                    repo.upsert_monthly_input(payload)
                    written += 1
                continue

            if rule_type == "per_astreinte_week_tiered":
                payouts = evaluate_astreinte_week_tiered(
                    rule,
                    year=year,
                    month=month,
                    shift_dates=_astreinte_shift_dates(eid, debut_c, fin_c),
                    special_days=special_days,
                )
                for payout in payouts:
                    suffix = str(payout.get("monday") or payout.get("kind") or "")
                    written = _append_generated_input(
                        company_id=company_id,
                        preview=preview,
                        written=written,
                        dry_run=dry_run,
                        rule=rule,
                        emp=emp,
                        eid=eid,
                        year=year,
                        month=month,
                        amount=float(payout.get("amount") or 0),
                        quantity=float(payout.get("quantity") or 1),
                        name_suffix=suffix,
                        details=payout.get("details"),
                    )
                continue

            if rule_type == "per_astreinte_weekend_majoration":
                if debut_c > fin_c:
                    continue  # contrat commencé après la période : aucun week-end
                hourly = resolve_hourly_rate(emp)
                lecture = cache_astreinte.get(eid)
                if lecture is None:
                    # Semaines d'astreinte : postes « astreinte » du planning (la
                    # semaine ISO entière autour de la période), et « Prime
                    # d'astreinte » saisie à la main (Cartol : aucune astreinte
                    # au planning, 04/12/2026) au mois et aux mois voisins.
                    lundi_debut = debut_c - timedelta(days=debut_c.weekday())
                    dimanche_fin = fin_c + timedelta(days=6 - fin_c.weekday())
                    _prevu, reel = _calendriers_de_la_fenetre(eid, debut_c, fin_c)
                    lecture = {
                        "planning": _astreinte_shift_dates(eid, lundi_debut, dimanche_fin),
                        "du_mois": _noms_des_saisies_du_mois(eid, year, month),
                        "voisines": [
                            nom
                            for a, m in _mois_voisins(year, month)
                            for nom in _noms_des_saisies_du_mois(eid, a, m)
                        ],
                        # Les jours de toute la période, même hors du mois civil
                        # (novembre de Cartol : du 26/10 au 22/11).
                        "reel": {j: e for j, e in reel.items() if debut_c <= j <= fin_c},
                    }
                    cache_astreinte[eid] = lecture
                lundis_connus, lundis, alertes_primes = semaines_d_astreinte_de_la_periode(
                    debut=debut_c,
                    fin=fin_c,
                    dates_planning=lecture["planning"],
                    primes_du_mois=lecture["du_mois"],
                    primes_voisines=lecture["voisines"],
                    libelle=str(conditions.get("libelle_prime_astreinte") or LIBELLE_PRIME_ASTREINTE),
                )
                majorations = evaluate_astreinte_weekend_majoration(
                    rule,
                    year=year,
                    month=month,
                    calendrier_reel=[],
                    astreinte_shift_dates=sorted(lundis),
                    hourly_rate=hourly,
                    jours_reels=lecture["reel"],
                )
                ecrites: list[str] = []
                for maj in majorations:
                    jour = date.fromisoformat(str(maj.get("work_date")))
                    if jour - timedelta(days=jour.weekday()) not in lundis_connus:
                        # Visible par la RH dans la proposition (« À vérifier »)
                        # et, la règle en automatique, sur le bulletin.
                        maj["details"] = {
                            **(maj.get("details") or {}),
                            "astreinte": MENTION_MOIS_ENTIER,
                            "a_verifier": MENTION_MOIS_ENTIER,
                        }
                    suffix = str(maj.get("work_date") or "")
                    ecrites.append(suffix)
                    written = _append_generated_input(
                        company_id=company_id,
                        preview=preview,
                        written=written,
                        dry_run=dry_run,
                        rule=rule,
                        emp=emp,
                        eid=eid,
                        year=year,
                        month=month,
                        amount=float(maj.get("amount") or 0),
                        quantity=float(maj.get("quantity") or 1),
                        name_suffix=suffix,
                        details=maj.get("details"),
                    )
                    if (maj.get("details") or {}).get("a_verifier") and rule.get("generation_mode") == "auto":
                        a_verifier.append(
                            {"employee_id": eid, "rule_code": rule.get("code"), "message": MENTION_MOIS_ENTIER}
                        )
                if not dry_run and rule.get("generation_mode") == "auto":
                    # Une ligne écrite avant (prime sans dates, datée depuis ;
                    # jour dont les heures ont changé) et que la règle ne donne
                    # plus est retirée ; une ligne corrigée à la main reste.
                    label = _bonus_type_meta(rule)[0]
                    repo.retirer_saisies_generees_sauf(
                        eid,
                        year,
                        month,
                        description=f"Auto: {rule.get('code')}",
                        noms_gardes={f"{label} — {s}" for s in ecrites},
                    )
                for message in alertes_primes:
                    if any(
                        p.get("employee_id") == eid
                        and (p.get("details") or {}).get("a_verifier") == message
                        for p in preview
                    ):
                        continue
                    preview.append(
                        {
                            "employee_id": eid,
                            "first_name": emp.get("first_name"),
                            "last_name": emp.get("last_name"),
                            "rule_code": rule.get("code"),
                            "rule_label": rule.get("label"),
                            "amount": 0.0,
                            "quantity": 0.0,
                            "details": {"a_verifier": message},
                        }
                    )
                    if rule.get("generation_mode") == "auto":
                        a_verifier.append({"employee_id": eid, "rule_code": rule.get("code"), "message": message})
                continue

            if rule_type == "per_week_without_absence" and conditions.get(
                "periode_assiduite"
            ) in ("mois", "semaine"):
                # Prime d'assiduité lue au calendrier (17/11) : les absences des
                # usines y sont, pas dans les demandes d'absence.
                hebdo = conditions.get("periode_assiduite") == "semaine"
                # La semaine se paie dans le mois de son dimanche : son lundi
                # peut tomber la fenêtre d'avant, il faut la voir en entier.
                lecture_du = debut_c - timedelta(days=6) if hebdo else debut_c
                prevu, reel = _calendriers_de_la_fenetre(eid, lecture_du, fin_c)
                types = conditions.get("types_qui_font_perdre") or None
                absences_emp = absences_by_employee.get(eid, [])
                types_demandes = {str(t).lower() for t in (conditions.get("absence_types") or [])}
                jours_demandes = _jours_absence(
                    [a for a in absences_emp if str(a.get("type") or "").lower() in types_demandes],
                    lecture_du,
                    fin_c,
                )
                jours_valides = _jours_absence(absences_emp, lecture_du, fin_c)
                if not hebdo:
                    resultat = evaluer_assiduite_du_mois(
                        prevu,
                        reel,
                        jours_valides,
                        debut_c,
                        fin_c,
                        montant=float(rule.get("amount") or 0),
                        duree_hebdomadaire=emp.get("duree_hebdomadaire"),
                        proratiser_temps_partiel=conditions.get("proratiser_temps_partiel", True) is not False,
                        types=types,
                        jours_demandes_qui_font_perdre=jours_demandes,
                        retard_fait_perdre=conditions.get("retard_fait_perdre") is True,
                        signaler_heures_manquantes=conditions.get("signaler_heures_manquantes") is True,
                        au_forfait=est_au_forfait_jours(emp),
                    )
                else:
                    resultat = evaluer_assiduite_des_semaines(
                        prevu,
                        reel,
                        jours_valides,
                        debut_c,
                        fin_c,
                        montant_par_semaine=float(
                            conditions.get("amount_per_week") or rule.get("amount") or 0
                        ),
                        types=types,
                        jours_demandes_qui_font_perdre=jours_demandes,
                        debut_contrat=debut_c if debut_c > start else None,
                        retard_fait_perdre=conditions.get("retard_fait_perdre") is True,
                    )
                if dry_run and resultat["amount"] <= 0:
                    preview.append(
                        {
                            "employee_id": eid,
                            "first_name": emp.get("first_name"),
                            "last_name": emp.get("last_name"),
                            "rule_code": rule.get("code"),
                            "rule_label": rule.get("label"),
                            "amount": 0.0,
                            "quantity": 0.0,
                            "details": resultat["details"],
                        }
                    )
                    continue
                written = _append_generated_input(
                    company_id=company_id,
                    preview=preview,
                    written=written,
                    dry_run=dry_run,
                    rule=rule,
                    emp=emp,
                    eid=eid,
                    year=year,
                    month=month,
                    amount=float(resultat["amount"]),
                    quantity=float(resultat["quantity"]),
                    name_suffix="",
                    details=resultat["details"],
                    retirer_si_zero=True,
                )
                message = (resultat["details"] or {}).get("a_verifier")
                if message and rule.get("generation_mode") == "auto":
                    a_verifier.append({"employee_id": eid, "rule_code": rule.get("code"), "message": message})
                continue

            if rule_type == "per_week_without_absence":
                emp_absences = absences_by_employee.get(eid, [])
                shift_dates = list_locked_shift_dates_for_employee(
                    eid, debut_c, fin_c, company_id=company_id
                )
                presence = evaluate_presence_weeks(
                    year=year,
                    month=month,
                    absence_requests=emp_absences,
                    conditions=conditions,
                    locked_shift_dates=shift_dates,
                )
                qty = float(presence.get("quantity") or 0)
                amount = compute_rule_amount(
                    rule_type,
                    float(rule["amount"]) if rule.get("amount") is not None else None,
                    None,
                    qty,
                    conditions=conditions,
                )
                if qty <= 0 and not dry_run:
                    continue
                written = _append_generated_input(
                    company_id=company_id,
                    preview=preview,
                    written=written,
                    dry_run=dry_run,
                    rule=rule,
                    emp=emp,
                    eid=eid,
                    year=year,
                    month=month,
                    amount=amount,
                    quantity=qty,
                    name_suffix="",
                    details=presence.get("details"),
                )
                continue

            if rule_type == "per_worked_day":
                prevu, reel = _calendriers_de_la_fenetre(eid, debut_c, fin_c)
                detail = detail_jours_travailles(
                    prevu,
                    reel,
                    _jours_absence(absences_by_employee.get(eid, []), debut_c, fin_c),
                    debut_c,
                    fin_c,
                    min_heures=conditions.get("min_heures"),
                    plages_debut=conditions.get("plages_debut") or None,
                    retard_fait_perdre=conditions.get("retard_fait_perdre") is True,
                )
                jours = detail["jours"]
                unitaire = float(rule["amount"]) if rule.get("amount") is not None else None
                heures_par_jour = conditions.get("heures_par_jour")
                if heures_par_jour:
                    # Pause payée de N h par poste, au taux horaire de base
                    # (Cartol, 17/11).
                    unitaire = round(float(heures_par_jour) * resolve_hourly_rate(emp), 4)
                amount = compute_rule_amount(rule_type, unitaire, None, float(jours))
                infos: dict[str, Any] = {
                    "jours_travailles": jours,
                    "du": debut_c.isoformat(),
                    "au": fin_c.isoformat(),
                }
                if conditions.get("plages_debut"):
                    infos["jours_sans_heure_de_debut"] = detail["sans_heure_de_debut"]
                    if detail.get("dates_sans_heure_de_debut"):
                        infos["dates_sans_heure_de_debut"] = detail["dates_sans_heure_de_debut"]
                    if detail.get("aucun_badge"):
                        infos["aucun_badge"] = True
                    if detail.get("repris_de_la_semaine"):
                        infos["jours_repris_de_la_semaine"] = len(detail["repris_de_la_semaine"])
                if detail["dates_en_retard"]:
                    infos["dates_en_retard"] = detail["dates_en_retard"]
                if heures_par_jour:
                    infos["heures_par_jour"] = float(heures_par_jour)
                    if not unitaire:
                        infos["skip_reason"] = "taux_horaire_inconnu"
                if dry_run and amount <= 0 and (
                    detail["sans_heure_de_debut"] or detail["dates_en_retard"] or infos.get("skip_reason")
                ):
                    # Rien de calculé (heure de début absente, retard) : le dire à la RH.
                    preview.append(
                        {
                            "employee_id": eid,
                            "first_name": emp.get("first_name"),
                            "last_name": emp.get("last_name"),
                            "rule_code": rule.get("code"),
                            "rule_label": rule.get("label"),
                            "amount": 0.0,
                            "quantity": 0.0,
                            "details": infos,
                        }
                    )
                    continue
                written = _append_generated_input(
                    company_id=company_id,
                    preview=preview,
                    written=written,
                    dry_run=dry_run,
                    rule=rule,
                    emp=emp,
                    eid=eid,
                    year=year,
                    month=month,
                    amount=amount,
                    quantity=float(jours),
                    name_suffix="",
                    details=infos,
                    retirer_si_zero=bool(
                        conditions.get("plages_debut")
                        or heures_par_jour
                        or conditions.get("retard_fait_perdre") is True
                    ),
                )
                continue

            qty = _resolve_quantity(rule, eid, company_id, year, month, bornes=bornes)
            taux = float(rule["rate"]) if rule.get("rate") is not None else None
            if rule_type == "per_night_hour" and conditions.get("majoration_pct"):
                # Heure de nuit majorée de X % du taux horaire (Cartol : 50 %).
                taux = round(resolve_hourly_rate(emp) * float(conditions["majoration_pct"]) / 100, 4)
            amount = compute_rule_amount(
                rule_type,
                float(rule["amount"]) if rule.get("amount") is not None else None,
                taux,
                qty,
                conditions=conditions,
            )
            depuis_les_pointages = rule_type == "per_night_hour" and bool(
                conditions.get("depuis_les_pointages")
            )
            if amount <= 0 and not depuis_les_pointages:
                continue
            written = _append_generated_input(
                company_id=company_id,
                preview=preview,
                written=written,
                dry_run=dry_run,
                rule=rule,
                emp=emp,
                eid=eid,
                year=year,
                month=month,
                amount=amount,
                quantity=qty,
                name_suffix="",
                retirer_si_zero=depuis_les_pointages,
            )

    return {
        "company_id": company_id,
        "year": year,
        "month": month,
        "dry_run": dry_run,
        "preview": preview,
        "written_count": written,
        "a_verifier": a_verifier,
    }
