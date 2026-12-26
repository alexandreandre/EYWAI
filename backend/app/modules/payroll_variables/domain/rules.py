"""Règles calcul variables paie — domaine pur."""

from __future__ import annotations

from typing import Any, Literal

from app.shared.domain.employment_rules import est_au_forfait_jours, is_cadre

RuleType = Literal[
    "fixed_monthly",
    "per_astreinte_week",
    "per_shift_type",
    "per_worked_day",
    "per_modulation_payout",
    "per_night_hour",
    "per_astreinte_weekend_km",
    "per_astreinte_week_tiered",
    "per_astreinte_weekend_majoration",
    "per_week_without_absence",
    "transport_domicile_travail",
]


def compute_rule_amount(
    rule_type: str,
    amount: float | None,
    rate: float | None,
    quantity: float,
    *,
    conditions: dict[str, Any] | None = None,
) -> float:
    conditions = conditions or {}
    if rule_type == "fixed_monthly":
        return round(float(amount or 0), 2)
    if rule_type == "per_astreinte_week":
        return round(float(amount or 0) * quantity, 2)
    if rule_type in ("per_shift_type", "per_worked_day"):
        return round(float(amount or 0) * quantity, 2)
    if rule_type == "per_night_hour":
        unit = float(rate if rate is not None else amount or 0)
        return round(unit * quantity, 2)
    if rule_type == "per_modulation_payout":
        min_balance = float(conditions.get("min_balance_hours") or 0)
        if quantity < min_balance:
            return 0.0
        return round(float(amount or 0) * quantity, 2)
    if rule_type == "per_week_without_absence":
        per_week = float(conditions.get("amount_per_week") or amount or 0)
        return round(per_week * quantity, 2)
    return 0.0


def _est_alternant(employee: dict[str, Any]) -> bool:
    """Contrat d'apprentissage ou de professionnalisation."""
    contrat = str(employee.get("contract_type") or "").lower()
    return "apprentissage" in contrat or "professionnalisation" in contrat or "alternan" in contrat


def employee_matches_conditions(
    employee: dict[str, Any],
    conditions: dict[str, Any] | None,
) -> bool:
    if not conditions:
        return True
    employee_ids = conditions.get("employee_ids")
    if isinstance(employee_ids, list):
        # Liste vide = règle ciblée mais sans destinataire : ne cible personne.
        cibles = {str(x) for x in employee_ids}
        if str(employee.get("id") or "") not in cibles:
            return False
    statuts = conditions.get("statuts")
    if statuts and isinstance(statuts, list):
        emp_statut = (employee.get("statut") or "").lower()
        if not any(s.lower() in emp_statut for s in statuts):
            return False
    exclude_statuts = conditions.get("exclude_statuts")
    if exclude_statuts and isinstance(exclude_statuts, list):
        emp_statut = (employee.get("statut") or "").lower()
        if any(s.lower() in emp_statut for s in exclude_statuts):
            return False
    # Périmètre des primes de pointage (17/11 : « que la population qui
    # pointe, hors forfait jours, cadres et alternants »). La fiche doit être
    # lue avec `is_forfait_jour` et `contract_type`.
    if conditions.get("exclure_forfait_jours") and est_au_forfait_jours(employee):
        return False
    if conditions.get("exclure_cadres") and is_cadre(employee.get("statut")):
        return False
    if conditions.get("exclure_alternants") and _est_alternant(employee):
        return False
    min_productivity = conditions.get("min_productivity_amount")
    if min_productivity is not None:
        pass
    return True


#: Conditions propres à chaque type de règle. Toute autre clé (salariés visés,
#: situation du repas, code d'export, prime du catalogue, statuts) vaut pour
#: tous les types et reste.
CONDITIONS_PROPRES: dict[str, frozenset[str]] = {
    "per_astreinte_weekend_km": frozenset(
        {
            "km_free_threshold_one_way",
            "round_trip_multiplier",
            "requires_astreinte",
            "requires_weekend_work",
            "astreinte_link_mode",
            "quantity_mode",
            "rate_mode",
            "vehicle_type_default",
            "manual_trips_input_name",
            "weekend_weekday_numbers",
        }
    ),
    "per_astreinte_week_tiered": frozenset(
        {
            "amount_normal",
            "amount_christmas",
            "amount_bridge",
            "christmas_mode",
            "bridge_mode",
            "christmas_detection",
            "bridge_requires_astreinte_on_day",
        }
    ),
    "per_astreinte_weekend_majoration": frozenset(
        {
            "weekday_rates",
            "min_hours",
            "flat_hours",
            "requires_astreinte_same_iso_week",
            "weekend_weekday_numbers",
        }
    ),
    "per_week_without_absence": frozenset(
        {
            "absence_types",
            "amount_per_week",
            "min_locked_shifts_per_week",
            "workflow_steps",
            "periode_assiduite",
            "types_qui_font_perdre",
            "proratiser_temps_partiel",
            "retard_fait_perdre",
            "signaler_heures_manquantes",
        }
    ),
    "per_shift_type": frozenset({"shift_type_codes"}),
    "per_worked_day": frozenset({"min_heures", "plages_debut", "heures_par_jour", "retard_fait_perdre"}),
    "per_night_hour": frozenset({"nuit_de", "nuit_a", "majoration_pct", "depuis_les_pointages"}),
    "per_modulation_payout": frozenset({"min_balance_hours"}),
}


def conditions_du_type(rule_type: str, conditions: dict[str, Any] | None) -> dict[str, Any]:
    """Les conditions qu'une règle de ce type peut porter (Lyon, 17/11/2026 :
    une « indemnité transport » en montant fixe gardait des conditions
    d'astreinte d'un type choisi puis abandonné). Les clés propres aux autres
    types sont retirées ; le choix des salariés est toujours gardé."""
    propres = CONDITIONS_PROPRES.get(rule_type, frozenset())
    d_autres_types = frozenset().union(*CONDITIONS_PROPRES.values()) - propres
    return {k: v for k, v in (conditions or {}).items() if k not in d_autres_types}


#: Types qui ne paient que sur un événement du mois (poste d'un type, heure de nuit,
#: astreinte, montant de la fiche, solde de modulation) : jamais « chaque mois ».
_TYPES_QUI_CHOISISSENT: dict[str, str] = {
    "per_shift_type": "ne paie que certains types de poste",
    "per_night_hour": "ne paie que les heures de nuit",
    "per_astreinte_week": "ne paie que les semaines d'astreinte",
    "per_astreinte_week_tiered": "ne paie que les semaines d'astreinte",
    "per_astreinte_weekend_km": "ne paie que les déplacements d'astreinte du week-end",
    "per_astreinte_weekend_majoration": "ne paie que le travail d'astreinte du week-end",
    "transport_domicile_travail": "prend son montant sur la fiche du salarié",
    "per_modulation_payout": "ne paie que le solde de modulation",
}


def _heure(valeur: Any) -> str:
    return str(valeur or "").strip().removesuffix(":00")


def _nombre(valeur: Any) -> str:
    return f"{float(valeur):g}".replace(".", ",")


def ce_que_la_regle_choisit(rule: dict[str, Any]) -> str | None:
    """Ce qui limite ce qu'une règle paie, en mots ; None si elle paie sans choisir.

    Sans choix : montant fixe (`fixed_monthly`), chaque jour travaillé
    (`per_worked_day` sans plage d'heure de début ni seuil d'heures ; `heures_par_jour`
    est la quantité payée par jour), chaque semaine ou mois sans absence lu au
    calendrier (`per_week_without_absence` avec `periode_assiduite`). Ses autres
    conditions (`absence_types`, `types_qui_font_perdre`, `proratiser_temps_partiel`,
    `amount_per_week`, `workflow_steps`) disent comment la prime se perd sur absence :
    c'est la prime elle-même, pas un choix de postes.

    Choix : plages d'heure de début (`plages_debut`), seuil d'heures (`min_heures`),
    seuil de postes verrouillés (`min_locked_shifts_per_week`), assiduité sans
    période (lue sur les postes verrouillés et les demandes d'absence), et tous les
    types de `_TYPES_QUI_CHOISISSENT`. Un type inconnu choisit. Les clés d'un autre
    type sont ignorées, comme à la génération (`conditions_du_type`).
    """
    rule_type = str(rule.get("rule_type") or "")
    conditions = conditions_du_type(rule_type, rule.get("conditions"))
    if rule_type in _TYPES_QUI_CHOISISSENT:
        phrase = _TYPES_QUI_CHOISISSENT[rule_type]
        codes = conditions.get("shift_type_codes") if rule_type == "per_shift_type" else None
        return f"{phrase} ({', '.join(str(c) for c in codes)})" if codes else phrase
    if rule_type == "fixed_monthly":
        return None
    if rule_type == "per_worked_day":
        choix = []
        plages = conditions.get("plages_debut") or []
        if plages:
            choix.append(
                "début " + " ou ".join(f"{_heure(p.get('de'))}-{_heure(p.get('a'))} h" for p in plages)
            )
        if conditions.get("min_heures"):
            choix.append(f"d'au moins {_nombre(conditions['min_heures'])} h")
        return f"ne paie que certains postes ({', '.join(choix)})" if choix else None
    if rule_type == "per_week_without_absence":
        if conditions.get("min_locked_shifts_per_week"):
            return (
                "ne paie que les semaines d'au moins "
                f"{_nombre(conditions['min_locked_shifts_per_week'])} postes"
            )
        if conditions.get("periode_assiduite") in ("mois", "semaine"):
            return None
        return "ne paie que les semaines sans absence d'un type choisi, sur les postes verrouillés"
    return "ne paie que dans certains cas"
