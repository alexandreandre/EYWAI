"""
Règles métier pures — migrées depuis api/routers/absences.py.

Aucun accès DB : toutes les données passent en paramètres.
"""

from __future__ import annotations

import calendar
import dataclasses
import math
import re
import unicodedata
from datetime import date, timedelta
from typing import Any

from app.modules.absences.domain.cp_absences_non_assimilees import (
    jours_non_assimiles_des_demandes,
    mois_perdus_par_absences,
)
from app.modules.absences.domain.cp_arret_maladie import (
    PERTE_PAR_MOIS_D_ARRET,
    annees_revolues,
    jours_d_arret_maladie_ordinaire,
    mois_d_arret_a_taux_reduit,
)
from app.modules.absences.domain.cp_seniority import (
    CpSenioritySettings,
    EmployeeCpSeniorityContext,
    compute_cp_seniority_grant,
)
from app.modules.absences.domain.leave_policy import (
    DEFAULT_LEAVE_POLICY,
    EmployeeLeaveAdjustment,
    LeavePolicySettings,
    RTT_ANNUAL_DAYS_DEFAULT,
)
from app.modules.absences.domain.repos_seniors import solde_repos_seniors
from app.shared.domain.pluriel import accord


def get_cp_reference_period(
    ref_date: date, *, start_month: int = 6
) -> tuple[date, date]:
    """
    Période de référence CP en cours à la date donnée (1er juin N → 31 mai N+1 par défaut).
    """
    if ref_date.month >= start_month:
        period_start = date(ref_date.year, start_month, 1)
        end_year = ref_date.year + 1
    else:
        period_start = date(ref_date.year - 1, start_month, 1)
        end_year = ref_date.year
    end_month = start_month - 1
    if end_month < 1:
        end_month = 12
        end_year -= 1
    _, last_day = calendar.monthrange(end_year, end_month)
    return period_start, date(end_year, end_month, last_day)


def get_cp_previous_reference_period(
    ref_date: date, *, start_month: int = 6
) -> tuple[date, date]:
    """Période de référence CP immédiatement précédente."""
    current_start, _ = get_cp_reference_period(ref_date, start_month=start_month)
    prev_start = date(current_start.year - 1, start_month, 1)
    end_month = start_month - 1
    end_year = current_start.year
    if end_month < 1:
        end_month = 12
        end_year = current_start.year - 1
    _, last_day = calendar.monthrange(end_year, end_month)
    return prev_start, date(end_year, end_month, last_day)


def _months_worked_in_period(
    hire_date: date, period_start: date, acquisition_end: date
) -> int:
    if hire_date > acquisition_end:
        return 0
    start_of_calculation = max(hire_date, period_start)
    return (
        (acquisition_end.year - start_of_calculation.year) * 12
        + (acquisition_end.month - start_of_calculation.month)
        + 1
    )


def _acquired_cp_from_months(
    months_worked: float,
    days_per_month: float = 2.5,
    *,
    arrondi_superieur: bool = True,
) -> float:
    """Jours acquis pour `months_worked` mois.

    `arrondi_superieur` : entier supérieur (règle légale de clôture, et
    comportement historique en jours ouvrables). Sinon le cumul est tronqué
    au centième, comme l'affichent les cabinets en cours de période
    (2 × 2,083 = 4,16 et non 4,17).
    """
    if months_worked <= 0:
        return 0.0
    brut = round(months_worked * days_per_month, 6)
    if arrondi_superieur:
        return float(math.ceil(brut))
    return math.floor(brut * 100 + 1e-6) / 100


def _fraction_du_mois_de_sortie(
    debut: date, sortie: date, policy: LeavePolicySettings
) -> float:
    """Part du mois de sortie qui ouvre droit à congés.

    Un mois de travail effectif vaut quatre semaines (C. trav. L3141-3 et
    L3141-4) : 24 jours ouvrables, ou 20 jours ouvrés quand la société décompte
    en ouvrés. En deçà, au prorata des jours du début du mois (ou de l'embauche)
    à la sortie ; au-delà, le mois compte entier.
    """
    premier = max(debut, sortie.replace(day=1))
    en_ouvres = policy.cp_counting_unit == "ouvre"
    dernier_jour_ouvrant = 4 if en_ouvres else 5
    jours = sum(
        1
        for n in range((sortie - premier).days + 1)
        if (premier + timedelta(days=n)).weekday() <= dernier_jour_ouvrant
    )
    return min(1.0, jours / (20 if en_ouvres else 24))


def _fraction_du_mois_d_entree(entree: date) -> float:
    """Part du mois d'entrée qui ouvre droit à congés, comme Quadra : les jours
    calendaires de l'entrée à la fin du mois, sur 30 (entrée le 14/09 : 17/30)."""
    if entree.day == 1:
        return 1.0
    dernier = calendar.monthrange(entree.year, entree.month)[1]
    return min(1.0, (dernier - entree.day + 1) / 30)


def _prorata_du_mois_d_entree(
    hire_date: date, adjustment: EmployeeLeaveAdjustment
) -> bool:
    """Vrai si le mois d'entrée s'acquiert au prorata.

    Une reprise de soldes datée après l'entrée a déjà calé le compteur sur
    l'ancien logiciel : changer l'acquis d'avant la reprise changerait le solde
    repris. Sans date, un écart d'ouverture vaut calage aussi.
    """
    reference = adjustment.cp_opening_reference_date
    if reference is not None:
        return hire_date > reference
    return not (adjustment.cp_n_opening_balance or adjustment.cp_n1_opening_balance)


def _moins_les_arrets_maladie(
    months_worked: float, mois_d_arret_maladie: float
) -> float:
    """Un mois d'arrêt maladie ordinaire n'acquiert que 2 jours sur 2,5."""
    if months_worked <= 0 or mois_d_arret_maladie <= 0:
        return months_worked
    return max(0.0, months_worked - PERTE_PAR_MOIS_D_ARRET * mois_d_arret_maladie)


def _date_de_reprise_des_arrets(
    adjustment: EmployeeLeaveAdjustment | None, reprise_au: date | None = None
) -> date | None:
    """Jusqu'à quelle date les arrêts sont dans un solde repris du cabinet.

    La date de la reprise de soldes ; pour une reprise « fidèle au bulletin »
    sans date, la fin du mois du bulletin repris ; `reprise_au` quand l'appelant
    calcule l'écart d'une reprise en train de se faire. La plus récente gagne."""
    dates: list[date] = []
    if adjustment is not None:
        if adjustment.cp_opening_reference_date is not None:
            dates.append(adjustment.cp_opening_reference_date)
        elif _is_bulletin_cp_import(adjustment):
            match = _BULLETIN_MONTH_RE.search(adjustment.note or "")
            mois = (
                _BULLETIN_MONTH_NUM.get(_normalize_month_name(match.group(1)))
                if match
                else None
            )
            if match and mois:
                annee = int(match.group(2))
                dates.append(date(annee, mois, calendar.monthrange(annee, mois)[1]))
    if reprise_au is not None:
        dates.append(reprise_au)
    return max(dates) if dates else None


def _mois_d_arret_maladie(
    hire_date: date,
    validated_requests: list[dict],
    period_start: date,
    acquisition_end: date,
    *,
    policy: LeavePolicySettings,
    employee_ctx: EmployeeCpSeniorityContext | None,
    reprise_des_arrets: date | None,
    date_de_sortie: date | None = None,
) -> float:
    """Mois d'arrêt maladie ordinaire de la période acquis à 2 jours sur 2,5.

    Les arrêts antérieurs à une reprise de soldes sont dans le solde du cabinet
    et ne retirent rien. Une convention plus favorable (`policy.
    cp_maladie_assimilation`) compte d'abord ses mois assimilés, selon
    l'ancienneté à l'ouverture de la période et le groupe d'emplois."""
    jours = jours_d_arret_maladie_ordinaire(validated_requests)
    if date_de_sortie is not None:
        jours = frozenset(j for j in jours if j <= date_de_sortie)
    debut = max(hire_date, period_start)
    if not jours or debut > acquisition_end:
        return 0.0
    mois_assimiles = 0.0
    regle = policy.cp_maladie_assimilation
    if regle is not None:
        origine = hire_date
        groupe = None
        if employee_ctx is not None:
            origine = (
                employee_ctx.seniority_reference_date
                or employee_ctx.hire_date
                or hire_date
            )
            groupe = employee_ctx.groupe_emploi
        mois_assimiles = regle.mois_assimiles(
            anciennete_annees=annees_revolues(origine, period_start), groupe=groupe
        )
    return mois_d_arret_a_taux_reduit(
        jours,
        debut=debut,
        fin=acquisition_end,
        reprise_au=reprise_des_arrets,
        mois_assimiles=mois_assimiles,
    )


def calculate_acquired_cp(
    hire_date: date,
    ref_date: date,
    *,
    policy: LeavePolicySettings | None = None,
    date_de_sortie: date | None = None,
    prorata_mois_d_entree: bool = False,
    mois_d_arret_maladie: float = 0.0,
    jours_non_assimiles: frozenset[date] = frozenset(),
    reprise_des_absences: date | None = None,
) -> float:
    """Acquis de la période en cours à `ref_date`.

    `mois_d_arret_maladie` : mois d'arrêt maladie ordinaire acquis à 2 jours
    sur 2,5 (C. trav. L3141-5-1), cf. `_mois_d_arret_maladie`.

    `jours_non_assimiles` : absences injustifiées et congés sans solde, qui
    n'acquièrent rien (C. trav. L3141-3 à L3141-5), cf.
    `cp_absences_non_assimilees` ; ceux d'avant `reprise_des_absences` sont
    dans le solde repris."""
    policy = policy or DEFAULT_LEAVE_POLICY
    period_start, period_end = get_cp_reference_period(
        ref_date, start_month=policy.cp_reference_period_start_month
    )
    acquisition_end = min(ref_date, period_end)
    months_worked: float = _months_worked_in_period(
        hire_date, period_start, acquisition_end
    )
    sortie_ce_mois = (
        date_de_sortie is not None and acquisition_end == date_de_sortie and months_worked > 0
    )
    # Le mois d'entrée n'acquiert que sa part (décision du 12/10/2026, comme
    # Quadra) ; entré et sorti le même mois, le prorata de sortie, qui part de
    # l'entrée, suffit.
    fraction_du_mois: dict[tuple[int, int], float] = {}
    if (
        prorata_mois_d_entree
        and months_worked > 0
        and period_start <= hire_date
        and not (sortie_ce_mois and (hire_date.year, hire_date.month) == (date_de_sortie.year, date_de_sortie.month))
    ):
        fraction_entree = _fraction_du_mois_d_entree(hire_date)
        fraction_du_mois[(hire_date.year, hire_date.month)] = fraction_entree
        months_worked = months_worked - 1 + fraction_entree
    # Le mois de sortie n'acquiert que sa part travaillée : une fin de CDD le
    # 15/09 comptait tout septembre dans l'indemnité de congés.
    if sortie_ce_mois:
        fraction_sortie = _fraction_du_mois_de_sortie(
            max(hire_date, period_start), date_de_sortie, policy
        )
        fraction_du_mois[(date_de_sortie.year, date_de_sortie.month)] = fraction_sortie
        months_worked = months_worked - 1 + fraction_sortie
    if months_worked > 0 and jours_non_assimiles:
        months_worked = max(
            0.0,
            months_worked
            - mois_perdus_par_absences(
                jours_non_assimiles,
                debut=max(hire_date, period_start),
                fin=acquisition_end,
                reprise_au=reprise_des_absences,
                fraction_du_mois=fraction_du_mois,
            ),
        )
    months_worked = _moins_les_arrets_maladie(months_worked, mois_d_arret_maladie)
    periode_close = acquisition_end >= period_end
    return _acquired_cp_from_months(
        months_worked,
        policy.cp_acquisition_rate_internal,
        arrondi_superieur=policy.cp_arrondi_mensuel_superieur or periode_close,
    )


def calculate_acquired_cp_for_period(
    hire_date: date,
    period_start: date,
    period_end: date,
    *,
    policy: LeavePolicySettings | None = None,
    periode_close: bool = True,
    prorata_mois_d_entree: bool = False,
    mois_d_arret_maladie: float = 0.0,
    jours_non_assimiles: frozenset[date] = frozenset(),
    reprise_des_absences: date | None = None,
) -> float:
    """Acquis sur une période complète — close par défaut, donc arrondie à
    l'entier supérieur quelle que soit l'unité."""
    policy = policy or DEFAULT_LEAVE_POLICY
    months_worked = _months_worked_in_period(hire_date, period_start, period_end)
    fraction_du_mois: dict[tuple[int, int], float] = {}
    if prorata_mois_d_entree and months_worked > 0 and period_start <= hire_date:
        fraction_entree = _fraction_du_mois_d_entree(hire_date)
        fraction_du_mois[(hire_date.year, hire_date.month)] = fraction_entree
        months_worked = months_worked - 1 + fraction_entree
    if months_worked > 0 and jours_non_assimiles:
        months_worked = max(
            0.0,
            months_worked
            - mois_perdus_par_absences(
                jours_non_assimiles,
                debut=max(hire_date, period_start),
                fin=period_end,
                reprise_au=reprise_des_absences,
                fraction_du_mois=fraction_du_mois,
            ),
        )
    months_worked = _moins_les_arrets_maladie(months_worked, mois_d_arret_maladie)
    return _acquired_cp_from_months(
        months_worked,
        policy.cp_acquisition_rate_internal,
        arrondi_superieur=policy.cp_arrondi_mensuel_superieur or periode_close,
    )


def count_weekdays_in_year(year: int) -> int:
    total = 0
    d = date(year, 1, 1)
    end = date(year, 12, 31)
    while d <= end:
        if d.weekday() < 5:
            total += 1
        d += timedelta(days=1)
    return total


def calculate_rtt_annual_calendar(year: int) -> float:
    """
    RTT forfait-jours : ~10 j/an, +1 jour les années bissextiles (jours dans l'année).
    """
    if calendar.isleap(year):
        return 11.0
    return 10.0


#: Sous 90 % du forfait plein, le forfait est réduit (temps partiel).
FORFAIT_REDUIT_SOUS = 0.9


def resolve_rtt_annual_base(
    year: int,
    policy: LeavePolicySettings | None = None,
    *,
    observed_holiday_ids: list[str] | None = None,
    forfait_days_override: int | float | None = None,
) -> float:
    policy = policy or DEFAULT_LEAVE_POLICY
    if policy.rtt_annual_days is not None:
        return float(policy.rtt_annual_days)
    if policy.rtt_use_forfait_jours_formula:
        from app.modules.absences.domain.rtt_forfait import (
            calculate_rtt_annual_forfait_jours,
        )

        plein = int(policy.rtt_forfait_annual_days)
        forfait_days = (
            int(forfait_days_override)
            if forfait_days_override is not None
            else plein
        )
        if 0 < forfait_days < FORFAIT_REDUIT_SOUS * plein:
            # Forfait réduit (171 jours au lieu de 216, temps partiel) : les
            # jours non travaillés par le contrat ne sont pas des repos. Les
            # repos du forfait plein suivent le temps de travail (décision de
            # Vanessa du 13/11 pour un forfait de 43 jours ; Cartol, 19/11 :
            # 59 jours de RTT au lieu de 7 chez Quadra). Un forfait presque
            # plein (214 jours) garde la formule légale.
            repos_plein = calculate_rtt_annual_forfait_jours(
                year,
                forfait_days=plein,
                cp_ouvres_deduction=policy.rtt_forfait_cp_ouvres_deduction,
                observed_holiday_ids=observed_holiday_ids,
            )
            return round(repos_plein * forfait_days / plein, 2)
        return calculate_rtt_annual_forfait_jours(
            year,
            forfait_days=forfait_days,
            cp_ouvres_deduction=policy.rtt_forfait_cp_ouvres_deduction,
            observed_holiday_ids=observed_holiday_ids,
        )
    if policy.rtt_use_calendar_formula:
        return calculate_rtt_annual_calendar(year)
    return RTT_ANNUAL_DAYS_DEFAULT


def _rtt_eligible_for_employee(
    policy: LeavePolicySettings,
    employee_ctx: EmployeeCpSeniorityContext | None,
) -> bool:
    if not policy.rtt_use_forfait_jours_formula:
        return True
    if not policy.rtt_forfait_cadres_only:
        return True
    return bool(employee_ctx and employee_ctx.is_forfait)


def _rtt_period_bounds(year: int, policy: LeavePolicySettings) -> tuple[date, date]:
    start = date(year, policy.rtt_period_start_month, 1)
    _, last_day = calendar.monthrange(year, policy.rtt_period_end_month)
    end = date(year, policy.rtt_period_end_month, last_day)
    return start, end


def calculate_acquired_rtt(
    hire_date: date,
    today: date,
    rtt_annual_base: float | None = None,
    *,
    policy: LeavePolicySettings | None = None,
) -> float:
    """RTT de l'année civile, donnés d'un coup : le 1er janvier, ou à l'embauche
    au prorata des mois jusqu'au 31/12. Quadra faisait ainsi (11 jours dès
    janvier, 3 pour une embauche en septembre) ; compter mois par mois laissait
    monter le solde repris du cabinet de 2 à 3 jours d'ici la fin de l'année."""
    policy = policy or DEFAULT_LEAVE_POLICY
    base = (
        rtt_annual_base
        if rtt_annual_base is not None
        else resolve_rtt_annual_base(today.year, policy)
    )
    period_start, period_end = _rtt_period_bounds(today.year, policy)
    if hire_date > min(period_end, today):
        return 0.0
    if hire_date <= period_start:
        return base
    mois = period_end.month - hire_date.month + 1
    return round(min(base / 12 * mois, base), 2)


def _parse_absence_day(value: object) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def quotite_demi_journees(
    selected_days: list[date], demi_journees: Any
) -> float:
    """Quotité totale en jours : 0,5 pour un jour listé dans demi_journees, 1 sinon.

    `demi_journees` vient soit de la base ({"2026-09-14": "matin"}), soit du
    schéma Pydantic (clés `date`) — les deux formes de clés sont acceptées.
    """
    demi = demi_journees or {}
    demi_iso = {k if isinstance(k, str) else k.isoformat() for k in demi}
    total = 0.0
    for day in selected_days:
        iso = day.isoformat() if hasattr(day, "isoformat") else str(day)[:10]
        total += 0.5 if iso in demi_iso else 1.0
    return total


def message_solde_rtt_insuffisant(available: float, requested: float) -> str | None:
    """Phrase de refus/avertissement si le solde RTT ne couvre pas la demande, sinon None."""
    available = max(0.0, float(available))
    if requested <= available:
        return None

    def _jours(valeur: float) -> str:
        nombre = str(int(valeur)) if valeur == int(valeur) else f"{valeur:.1f}".replace(".", ",")
        return f"{nombre} {accord(valeur, 'jour')}"

    if available <= 0:
        return "Solde RTT insuffisant : 0 jour"
    return (
        f"Solde RTT insuffisant : {_jours(available)} disponible"
        f"{'s' if available > 1 else ''} pour {_jours(requested)} "
        f"{accord(requested, 'demandé')}"
    )


def message_solde_cp_insuffisant(available: float, requested: float) -> str | None:
    """Avertissement de la saisie RH quand le solde de congés payés ne couvre
    pas la pose, sinon None. La pose est faite (décision du 12/10/2026 : le
    congé est payé en entier, le solde passe en négatif) ; l'écran le dit."""
    available = max(0.0, float(available))
    if requested <= available:
        return None

    def _jours(valeur: float) -> str:
        nombre = str(int(valeur)) if valeur == int(valeur) else f"{valeur:.1f}".replace(".", ",")
        return f"{nombre} {accord(valeur, 'jour')}"

    return (
        f"Solde de congés payés insuffisant : {_jours(available)} "
        f"{accord(available, 'disponible')} pour {_jours(requested)} "
        f"{accord(requested, 'demandé')} ; le solde passe en négatif"
    )


def heures_repos_prises(
    requests: list[dict],
    ref_date: date,
    *,
    hours_per_rest_day: float,
    period_start: date | None = None,
    period_end: date | None = None,
) -> float:
    """Heures de repos compensateur prises : `heures_par_jour` si présent,
    sinon journée entière convertie via le réglage société."""
    effective_end = ref_date
    if period_end is not None:
        effective_end = min(ref_date, period_end)
    total = 0.0
    for req in requests:
        if req.get("type") != "repos_compensateur":
            continue
        heures_map = req.get("heures_par_jour") or {}
        for day in req.get("selected_days") or []:
            parsed = _parse_absence_day(day)
            if parsed is None or parsed > effective_end:
                continue
            if period_start is not None and parsed < period_start:
                continue
            heures = heures_map.get(parsed.isoformat())
            try:
                total += float(heures) if heures else float(hours_per_rest_day)
            except (TypeError, ValueError):
                total += float(hours_per_rest_day)
    return round(total, 2)


def count_absence_days_taken(
    requests: list[dict],
    absence_type: str,
    ref_date: date,
    *,
    period_start: date | None = None,
    period_end: date | None = None,
) -> float:
    effective_end = ref_date
    if period_end is not None:
        effective_end = min(ref_date, period_end)

    total = 0.0
    for req in requests:
        if req.get("type") != absence_type:
            continue
        days_in_range = []
        for day in req.get("selected_days") or []:
            parsed = _parse_absence_day(day)
            if parsed is None:
                continue
            if parsed > effective_end:
                continue
            if period_start is not None and parsed < period_start:
                continue
            days_in_range.append(parsed)

        # Un jour posé en demi-journée pèse 0,5 (CP uniquement à la saisie ;
        # neutre pour les autres types, qui n'ont jamais de demi_journees).
        quotite = quotite_demi_journees(days_in_range, req.get("demi_journees"))
        if absence_type == "conge_paye" and req.get("jours_payes") is not None:
            total += min(quotite, float(req["jours_payes"]))
        else:
            total += quotite
    return total


def _balance(
    acquis: float, pris: float, *, solde: float | None = None
) -> dict[str, float]:
    """Acquis/pris = droits officiels ; solde peut intégrer une reprise (ajustement d'ouverture)."""
    resolved = round(acquis - pris, 2) if solde is None else round(solde, 2)
    return {
        "acquis": round(acquis, 2),
        "pris": round(pris, 2),
        "solde": resolved,
    }


def _apply_cp_carryover_cap(n1_solde: float, policy: LeavePolicySettings) -> float:
    if policy.cp_carryover_max_days is None:
        return n1_solde
    return min(n1_solde, float(policy.cp_carryover_max_days))


def _supplemental_cp_for_period_end(
    period_end: date,
    *,
    cp_seniority: CpSenioritySettings | None,
    employee_ctx: EmployeeCpSeniorityContext | None,
    policy: LeavePolicySettings,
) -> float:
    if not cp_seniority or not cp_seniority.is_active or not employee_ctx:
        return 0.0
    grant = compute_cp_seniority_grant(
        cp_seniority, employee_ctx, period_end, policy=policy
    )
    return grant.days_granted


_BULLETIN_MONTH_RE = re.compile(
    r"(janvier|f[eé]vrier|mars|avril|mai|juin|juillet|ao[uû]t|septembre|octobre|novembre|d[eé]cembre)\s+(\d{4})",
    re.IGNORECASE,
)
_BULLETIN_MONTH_NUM = {
    "janvier": 1,
    "fevrier": 2,
    "février": 2,
    "mars": 3,
    "avril": 4,
    "mai": 5,
    "juin": 6,
    "juillet": 7,
    "aout": 8,
    "août": 8,
    "septembre": 9,
    "octobre": 10,
    "novembre": 11,
    "decembre": 12,
    "décembre": 12,
}


def _normalize_month_name(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.strip().lower()


def _is_bulletin_cp_import(adjustment: EmployeeLeaveAdjustment) -> bool:
    return bool(adjustment.note and "Import CP bulletin" in adjustment.note)


def _bulletin_import_reference_date(
    adjustment: EmployeeLeaveAdjustment, fallback_year: int
) -> date | None:
    """Date de référence du bulletin (fin de mois paie) extraite de la note d'import."""
    if not _is_bulletin_cp_import(adjustment):
        return None
    match = _BULLETIN_MONTH_RE.search(adjustment.note or "")
    if match:
        month = _BULLETIN_MONTH_NUM.get(_normalize_month_name(match.group(1)))
        ref_year = int(match.group(2))
        if month:
            _, last_day = calendar.monthrange(ref_year, month)
            return min(date(ref_year, month, last_day), date.today())
    if fallback_year < date.today().year:
        return date(fallback_year, 12, 31)
    return min(date.today(), date(fallback_year, 12, 31))


def _bulletin_faithful_cp_solde(
    hire_date: date,
    validated_requests: list[dict],
    ref_date: date,
    adjustment: EmployeeLeaveAdjustment,
    *,
    policy: LeavePolicySettings,
    cp_seniority: CpSenioritySettings | None = None,
    employee_ctx: EmployeeCpSeniorityContext | None = None,
) -> dict[str, float] | None:
    """
    Solde CP = bulletin importé − pris depuis le bulletin (pas d'acquisition théorique en plus).
    """
    import_ref = _bulletin_import_reference_date(adjustment, ref_date.year)
    if import_ref is None or ref_date < import_ref:
        return None

    at_import = compute_cp_period_balances(
        hire_date,
        validated_requests,
        import_ref,
        policy=policy,
        adjustment=adjustment,
        cp_seniority=cp_seniority,
        employee_ctx=employee_ctx,
        _skip_adjustment_roll=True,
    )
    baseline = round(
        max(0.0, float(at_import["n1_remaining"]))
        + max(0.0, float(at_import["n_remaining"])),
        2,
    )
    pris_since = count_absence_days_taken(
        validated_requests,
        "conge_paye",
        ref_date,
        period_start=import_ref + timedelta(days=1),
        period_end=ref_date,
    )
    solde = max(0.0, round(baseline - pris_since, 2))
    return {
        "acquis": baseline,
        "pris": round(pris_since, 2),
        "solde": solde,
        "n1_remaining": max(0.0, float(at_import["n1_remaining"])),
        "n_remaining": solde,
    }


def _bulletin_faithful_rtt_balance(
    hire_date: date,
    validated_requests: list[dict],
    ref_date: date,
    adjustment: EmployeeLeaveAdjustment,
    *,
    policy: LeavePolicySettings,
    rtt_annual_base: float | None = None,
    employee_ctx: EmployeeCpSeniorityContext | None = None,
) -> dict[str, float] | None:
    import_ref = _bulletin_import_reference_date(adjustment, ref_date.year)
    if import_ref is None or ref_date < import_ref:
        return None

    at_import = compute_rtt_balance(
        hire_date,
        validated_requests,
        import_ref,
        policy=policy,
        adjustment=adjustment,
        rtt_annual_base=rtt_annual_base,
        employee_ctx=employee_ctx,
    )
    baseline = max(0.0, float(at_import["solde"]))
    period_start, period_end = _rtt_period_bounds(ref_date.year, policy)
    pris_since = count_absence_days_taken(
        validated_requests,
        "rtt",
        ref_date,
        period_start=max(period_start, import_ref + timedelta(days=1)),
        period_end=period_end,
    )
    forfeited = float(adjustment.rtt_forfeited_days or 0) if ref_date >= import_ref else 0.0
    pris = round(pris_since + forfeited, 2)
    solde = max(0.0, round(baseline - pris_since - forfeited, 2))
    return _balance(0.0, pris, solde=solde)


def _resolve_cp_adjustment_for_ref_date(
    ref_date: date,
    hire_date: date,
    validated_requests: list[dict],
    adjustment: EmployeeLeaveAdjustment,
    policy: LeavePolicySettings,
    *,
    cp_seniority: CpSenioritySettings | None = None,
    employee_ctx: EmployeeCpSeniorityContext | None = None,
    reprise_au: date | None = None,
    jours_non_assimiles: frozenset[date] = frozenset(),
) -> EmployeeLeaveAdjustment:
    """
    Après le 1er jour d'une nouvelle période CP (ex. 1er juin), le solde N importé
    au bulletin précédent devient le stock N-1 — on recale l'ajustement d'ouverture.

    Une reprise datée calibre les deux périodes en cours à sa date de référence :
    dans la même période, ses écarts valent tels quels ; à la période suivante, on
    roule ; deux périodes plus tard, elle ne dit plus rien. Sans date, on ne peut
    que deviner : écart N non nul et bulletin après le 1er juin → reprise calibrée
    avant juin, on roule (ancien comportement).
    """
    start_month = policy.cp_reference_period_start_month
    reference = adjustment.cp_opening_reference_date
    if reference is not None:
        periode_ref = get_cp_reference_period(ref_date, start_month=start_month)
        if get_cp_reference_period(reference, start_month=start_month) == periode_ref:
            return adjustment
        periode_prec = get_cp_previous_reference_period(ref_date, start_month=start_month)
        if get_cp_reference_period(reference, start_month=start_month) != periode_prec:
            return dataclasses.replace(
                adjustment, cp_n1_opening_balance=0.0, cp_n_opening_balance=0.0
            )
        period_opening = periode_ref[0]
    else:
        if adjustment.cp_n_opening_balance == 0:
            return adjustment
        # Reprise bulletin calibrée sur la période N en cours à l'import (souvent
        # fin mai). Au 1er jour de la nouvelle période CP, le solde N devient N-1.
        if ref_date.month < start_month:
            return adjustment
        period_opening = date(ref_date.year, start_month, 1)
        if ref_date < period_opening:
            return adjustment

    prev_period_last = period_opening - timedelta(days=1)

    prev_periods = compute_cp_period_balances(
        hire_date,
        validated_requests,
        prev_period_last,
        policy=policy,
        adjustment=adjustment,
        cp_seniority=cp_seniority,
        employee_ctx=employee_ctx,
        _skip_adjustment_roll=True,
        reprise_au=reprise_au,
        jours_non_assimiles=jours_non_assimiles,
    )
    closing_prev_n = float(prev_periods["n_remaining"])

    prev_start, prev_end = get_cp_previous_reference_period(
        ref_date, start_month=start_month
    )
    # Le même acquis que celui qui a fermé la période : sans ses arrêts
    # maladie, l'écart roulé les retirerait une seconde fois. De même pour
    # ses absences non assimilées.
    prev_acquis = calculate_acquired_cp_for_period(
        hire_date,
        prev_start,
        prev_end,
        policy=policy,
        prorata_mois_d_entree=_prorata_du_mois_d_entree(hire_date, adjustment),
        jours_non_assimiles=frozenset(jours_non_assimiles)
        | jours_non_assimiles_des_demandes(validated_requests),
        reprise_des_absences=_date_de_reprise_des_arrets(adjustment, reprise_au),
        mois_d_arret_maladie=_mois_d_arret_maladie(
            hire_date,
            validated_requests,
            prev_start,
            prev_end,
            policy=policy,
            employee_ctx=employee_ctx,
            reprise_des_arrets=_date_de_reprise_des_arrets(adjustment, reprise_au),
        ),
    )
    prev_pris = count_absence_days_taken(
        validated_requests,
        "conge_paye",
        ref_date,
        period_start=prev_start,
        period_end=prev_end,
    )
    # Sans les jours d'ancienneté de la période : ils naissent à sa clôture et
    # s'ajoutent au N-1, en plus du solde qui se reporte.
    rolled_n1_opening = round(closing_prev_n - (prev_acquis - prev_pris), 2)

    return dataclasses.replace(
        adjustment, cp_n1_opening_balance=rolled_n1_opening, cp_n_opening_balance=0.0
    )


def _droits_arrondis_a_la_cloture(droits: float) -> float:
    """Le droit d'une période close, à l'entier supérieur (C. trav. L3141-7).

    Quadra fait de même au 1er juin : 24,96 devient 25, 10,19 devient 11. Un
    solde repris mêle le droit et les jours pris chez l'ancien logiciel, parfois
    une demi-journée : à moins de 0,05 d'un demi-jour, on s'y arrête (22,46
    vient de 24,96 moins 2,5 et vaut 22,5)."""
    if droits <= 0:
        return round(droits, 2)
    demi = round(droits * 2) / 2
    if abs(demi - droits) < 0.055:
        return demi
    return float(math.ceil(droits))


def _jours_de_fractionnement(
    adjustment: EmployeeLeaveAdjustment, debut: date, fin: date
) -> float:
    """Jours de fractionnement validés, ajoutés entre ces deux dates ; ceux d'avant
    la reprise des soldes y sont déjà."""
    reprise = adjustment.cp_opening_reference_date
    return sum(
        jours
        for le, jours in adjustment.cp_fractionnement
        if debut <= le <= fin and (reprise is None or le > reprise)
    )


def debut_du_deroule_cp(
    hire_date: date,
    adjustment: EmployeeLeaveAdjustment | None,
    policy: LeavePolicySettings | None,
) -> date | None:
    """Ouverture de la période d'où Martine connaît tous les congés du salarié.

    La période de sa reprise de soldes ; sans reprise, celle de son entrée quand
    il est arrivé après le début du suivi de la société. None pour un ancien
    sans solde repris : ses congés d'avant sont inconnus, et sans report : rien
    ne passe d'une période à l'autre."""
    policy = policy or DEFAULT_LEAVE_POLICY
    adjustment = adjustment or EmployeeLeaveAdjustment.empty()
    if not policy.cp_carryover_enabled:
        return None
    origine = adjustment.cp_opening_reference_date
    if origine is None:
        repris = adjustment.cp_n1_opening_balance or adjustment.cp_n_opening_balance
        suivi = policy.cp_suivi_depuis
        if repris or suivi is None or hire_date <= suivi:
            return None
        origine = hire_date
    return get_cp_reference_period(
        origine, start_month=policy.cp_reference_period_start_month
    )[0]


def compute_cp_period_balances(
    hire_date: date,
    validated_requests: list[dict],
    ref_date: date,
    *,
    policy: LeavePolicySettings | None = None,
    adjustment: EmployeeLeaveAdjustment | None = None,
    cp_seniority: CpSenioritySettings | None = None,
    employee_ctx: EmployeeCpSeniorityContext | None = None,
    _skip_adjustment_roll: bool = False,
    date_de_sortie: date | None = None,
    reprise_au: date | None = None,
    jours_non_assimiles: frozenset[date] = frozenset(),
) -> dict[str, dict[str, float]]:
    """Soldes CP période N-1 et N avec report optionnel.

    Depuis la reprise des soldes (ou l'entrée, cf. `debut_du_deroule_cp`), chaque
    période s'ouvre sur la clôture de la précédente : ce qui reste du N-1 et du N
    devient le N-1, un congé pris d'avance reste dû sur le N. Repartir d'un
    acquis théorique effaçait le N-1 non pris au 1er juin 2027 et comptait deux
    fois les jours pris au 1er juin 2028.

    `date_de_sortie` : le salarié part ce jour-là (`ref_date`) ; le dernier mois
    n'acquiert que sa part travaillée.

    `reprise_au` : l'appelant calcule l'écart d'une reprise de soldes à cette
    date ; les arrêts maladie jusqu'à elle sont dans le solde repris.

    `jours_non_assimiles` : jours d'absence non assimilée lus au planning
    (« Absence non rémunérée ») ; les congés sans solde validés des demandes
    s'y ajoutent ici. Ils n'acquièrent rien (C. trav. L3141-3 à L3141-5)."""
    policy = policy or DEFAULT_LEAVE_POLICY
    adjustment = adjustment or EmployeeLeaveAdjustment.empty()
    # Décidé sur l'ajustement saisi, avant le roulement de période qui le remet
    # à zéro : sinon un compteur repris serait proratisé l'année suivante.
    prorata_entree = _prorata_du_mois_d_entree(hire_date, adjustment)
    reprise_des_arrets = _date_de_reprise_des_arrets(adjustment, reprise_au)
    start_month = policy.cp_reference_period_start_month
    current_start, current_end = get_cp_reference_period(
        ref_date, start_month=start_month
    )
    prev_start, prev_end = get_cp_previous_reference_period(
        ref_date, start_month=start_month
    )
    cloture: dict | None = None
    if not _skip_adjustment_roll:
        debut_du_deroule = debut_du_deroule_cp(hire_date, adjustment, policy)
        if debut_du_deroule is not None and debut_du_deroule < current_start:
            cloture = compute_cp_period_balances(
                hire_date,
                validated_requests,
                prev_end,
                policy=policy,
                adjustment=adjustment,
                cp_seniority=cp_seniority,
                employee_ctx=employee_ctx,
                reprise_au=reprise_au,
                jours_non_assimiles=jours_non_assimiles,
            )
        else:
            adjustment = _resolve_cp_adjustment_for_ref_date(
                ref_date,
                hire_date,
                validated_requests,
                adjustment,
                policy,
                cp_seniority=cp_seniority,
                employee_ctx=employee_ctx,
                reprise_au=reprise_au,
                jours_non_assimiles=jours_non_assimiles,
            )
    absences_non_assimilees = frozenset(
        jours_non_assimiles
    ) | jours_non_assimiles_des_demandes(validated_requests)
    if date_de_sortie is not None:
        absences_non_assimilees = frozenset(
            j for j in absences_non_assimilees if j <= date_de_sortie
        )

    def acquis_de_la_periode_precedente(periode_close: bool) -> float:
        return calculate_acquired_cp_for_period(
            hire_date,
            prev_start,
            prev_end,
            policy=policy,
            periode_close=periode_close,
            prorata_mois_d_entree=prorata_entree,
            mois_d_arret_maladie=_mois_d_arret_maladie(
                hire_date,
                validated_requests,
                prev_start,
                prev_end,
                policy=policy,
                employee_ctx=employee_ctx,
                reprise_des_arrets=reprise_des_arrets,
            ),
            jours_non_assimiles=absences_non_assimilees,
            reprise_des_absences=reprise_des_arrets,
        )

    prev_fractionnement = _jours_de_fractionnement(adjustment, prev_start, prev_end)
    prev_acquis = acquis_de_la_periode_precedente(True) + prev_fractionnement
    # Jours d'ancienneté : le droit s'apprécie « à la date d'expiration de la
    # période de référence » (convention de la métallurgie, art. 89, texte
    # consolidé du GIM, 10/06/2024) ; ils s'ajoutent au N-1 le 1er juin. Un solde
    # repris de l'ancien logiciel après cette date les comprend déjà : les
    # rajouter les comptait deux fois dès que la société allumait le réglage.
    anciennete_en_vigueur = _supplemental_cp_for_period_end(
        prev_end,
        cp_seniority=cp_seniority,
        employee_ctx=employee_ctx,
        policy=policy,
    )
    reprise = adjustment.cp_opening_reference_date or reprise_au
    prev_supp = 0.0 if reprise is not None and reprise >= current_start else anciennete_en_vigueur
    prev_acquis += prev_supp
    prev_pris = count_absence_days_taken(
        validated_requests,
        "conge_paye",
        ref_date,
        period_start=prev_start,
        period_end=prev_end,
    )
    n1_raw = prev_acquis - prev_pris + adjustment.cp_n1_opening_balance
    n_ouverture = adjustment.cp_n_opening_balance
    report_anterieur = 0.0
    if cloture is not None:
        # Les jours pris sur les droits de la période close ; ceux imputés au
        # report d'avant ne se retirent pas une seconde fois.
        prev_pris = float(cloture["periode_courante"]["pris"])
        acquis_clos = float(cloture["periode_courante"]["acquis"])
        droits_clos = float(cloture["n_remaining_brut"]) + prev_pris
        ecart = droits_clos - acquis_clos
        jours_pris_avant = round(ecart * 2) / 2
        if jours_pris_avant <= 0 and abs(ecart - jours_pris_avant) < 0.055:
            # Des jours pris chez l'ancien logiciel, à la demi-journée : ils se
            # retirent du droit arrondi. Arrondir après eux donnait ou retirait
            # une demi-journée à qui avait eu un arrêt (24,58 - 2,5 = 22,08
            # devenait 23 ; 25 - 2,5 = 22,5).
            droits_clos = acquis_clos + jours_pris_avant
        else:
            # Un écart de reprise se mesure sur l'acquis non arrondi du mois
            # repris ; l'arrondi légal vient ensuite, sur le droit entier.
            if adjustment.cp_opening_reference_date != prev_end:
                droits_clos += (
                    acquis_de_la_periode_precedente(False)
                    + prev_fractionnement
                    - acquis_clos
                )
            droits_clos = _droits_arrondis_a_la_cloture(droits_clos)
        report_anterieur = float(cloture["n1_remaining"])
        n1_raw = round(report_anterieur + droits_clos - prev_pris + prev_supp, 2)
        # Congés pris d'avance : dus sur les droits de la période qui s'ouvre.
        n_ouverture = min(0.0, n1_raw)
    n1_available = _apply_cp_carryover_cap(max(0.0, n1_raw), policy)

    current_acquis = calculate_acquired_cp(
        hire_date,
        ref_date,
        policy=policy,
        date_de_sortie=date_de_sortie,
        prorata_mois_d_entree=prorata_entree,
        mois_d_arret_maladie=_mois_d_arret_maladie(
            hire_date,
            validated_requests,
            current_start,
            min(ref_date, current_end),
            policy=policy,
            employee_ctx=employee_ctx,
            reprise_des_arrets=reprise_des_arrets,
            date_de_sortie=date_de_sortie,
        ),
        jours_non_assimiles=absences_non_assimilees,
        reprise_des_absences=reprise_des_arrets,
    )
    fractionnement = _jours_de_fractionnement(
        adjustment, current_start, min(ref_date, current_end)
    )
    current_acquis += fractionnement
    days_taken_current = count_absence_days_taken(
        validated_requests,
        "conge_paye",
        ref_date,
        period_start=current_start,
        period_end=current_end,
    )

    if policy.cp_carryover_enabled:
        taken_from_n1 = min(days_taken_current, n1_available)
        taken_from_n = days_taken_current - taken_from_n1
        n1_remaining = round(n1_available - taken_from_n1, 2)
        n_remaining = round(
            current_acquis + n_ouverture - taken_from_n, 2
        )
    else:
        taken_from_n1 = 0.0
        n1_remaining = round(n1_available, 2) if n1_available > 0 else 0.0
        taken_from_n = days_taken_current
        n_remaining = round(
            current_acquis + n_ouverture - taken_from_n, 2
        )

    n1_pris = round(prev_pris + taken_from_n1, 2)
    n_remaining_capped = max(0.0, n_remaining)

    return {
        "periode_precedente": _balance(
            prev_acquis, n1_pris, solde=n1_remaining
        ),
        "periode_courante": _balance(
            current_acquis, taken_from_n, solde=n_remaining_capped
        ),
        "n1_remaining": n1_remaining,
        "n_remaining": n_remaining_capped,
        # Le même solde sans plancher : un solde repris négatif (congés pris par
        # anticipation) se convertit en ouverture à partir de lui, pas de zéro.
        "n_remaining_brut": n_remaining,
        "total_remaining": max(
            0.0, round(n1_remaining + n_remaining_capped, 2)
        ),
        "cp_seniority_n1": prev_supp,
        "cp_seniority_n": 0.0,
        "cp_seniority_en_vigueur": anciennete_en_vigueur,
        "cp_fractionnement_n1": prev_fractionnement,
        "cp_fractionnement_n": fractionnement,
        # Jours d'avant la période précédente, reportés au 1er juin.
        "report_anterieur": report_anterieur,
    }


def compute_cp_balances_for_bulletin(
    hire_date: date,
    validated_requests: list[dict],
    ref_date: date,
    *,
    policy: LeavePolicySettings | None = None,
    adjustment: EmployeeLeaveAdjustment | None = None,
    cp_seniority: CpSenioritySettings | None = None,
    employee_ctx: EmployeeCpSeniorityContext | None = None,
    date_de_sortie: date | None = None,
    jours_non_assimiles: frozenset[date] = frozenset(),
) -> dict[str, dict[str, float | str]]:
    policy = policy or DEFAULT_LEAVE_POLICY
    start_month = policy.cp_reference_period_start_month
    current_start, current_end = get_cp_reference_period(
        ref_date, start_month=start_month
    )
    prev_start, prev_end = get_cp_previous_reference_period(
        ref_date, start_month=start_month
    )

    periods = compute_cp_period_balances(
        hire_date,
        validated_requests,
        ref_date,
        policy=policy,
        adjustment=adjustment,
        cp_seniority=cp_seniority,
        employee_ctx=employee_ctx,
        date_de_sortie=date_de_sortie,
        jours_non_assimiles=jours_non_assimiles,
    )

    current = dict(periods["periode_courante"])
    current["periode"] = (
        f"{current_start.strftime('%d/%m/%Y')} – {current_end.strftime('%d/%m/%Y')}"
    )
    # Congés pris au-delà des droits : payés en entier, le solde imprimé reste
    # à 0 et le bulletin garde de combien il est passé en négatif (alerte).
    depassement = round(-float(periods["n_remaining_brut"]), 2)
    if depassement > 0:
        current["depassement"] = depassement
    previous = dict(periods["periode_precedente"])
    previous["periode"] = (
        f"{prev_start.strftime('%d/%m/%Y')} – {prev_end.strftime('%d/%m/%Y')}"
    )

    return {
        "periode_courante": current,
        "periode_precedente": previous,
    }


def poser_les_ajustements_des_compteurs(balances: dict) -> dict:
    """Pose, sur les compteurs CP du bulletin, l'écart entre le solde et
    « acquis − pris » quand une reprise ou un recalage l'a créé (décision du
    12/10/2026). Aucun solde ne change ; le dépassement d'un congé posé
    au-delà du solde a sa propre alerte et n'est pas un ajustement."""
    for cle in ("conges_payes", "conges_payes_periode_precedente"):
        compteur = balances.get(cle)
        if not isinstance(compteur, dict):
            continue
        ecart = round(
            float(compteur.get("solde") or 0.0)
            - float(compteur.get("acquis") or 0.0)
            + float(compteur.get("pris") or 0.0)
            - float(compteur.get("depassement") or 0.0),
            2,
        )
        if abs(ecart) >= 0.01:
            balances[cle] = {**compteur, "ajustement": ecart}
    return balances


def compute_rtt_balance(
    hire_date: date,
    validated_requests: list[dict],
    ref_date: date,
    *,
    policy: LeavePolicySettings | None = None,
    adjustment: EmployeeLeaveAdjustment | None = None,
    rtt_annual_base: float | None = None,
    employee_ctx: EmployeeCpSeniorityContext | None = None,
    observed_holiday_ids: list[str] | None = None,
    forfait_days_override: int | float | None = None,
) -> dict[str, float]:
    policy = policy or DEFAULT_LEAVE_POLICY
    adjustment = adjustment or EmployeeLeaveAdjustment.empty()

    if not _rtt_eligible_for_employee(policy, employee_ctx):
        return _balance(0.0, 0.0)

    rtt_base = (
        rtt_annual_base
        if rtt_annual_base is not None
        else resolve_rtt_annual_base(
            ref_date.year,
            policy,
            observed_holiday_ids=observed_holiday_ids,
            forfait_days_override=forfait_days_override,
        )
    )
    period_start, period_end = _rtt_period_bounds(ref_date.year, policy)

    rtt_acquis = calculate_acquired_rtt(
        hire_date, ref_date, rtt_base, policy=policy
    )
    rtt_pris = count_absence_days_taken(
        validated_requests,
        "rtt",
        ref_date,
        period_start=period_start,
        period_end=period_end,
    )
    forfeited = float(adjustment.rtt_forfeited_days or 0)
    effective_pris = rtt_pris + forfeited
    rtt_solde = round(
        rtt_acquis + adjustment.rtt_opening_balance - effective_pris, 2
    )
    soldes = _balance(rtt_acquis, effective_pris, solde=max(0.0, rtt_solde))
    if rtt_solde < 0:
        # RTT posés au-delà du solde : payés, le bulletin le signale.
        soldes["depassement"] = round(-rtt_solde, 2)
    return soldes


def compute_jtc_balance(
    validated_requests: list[dict],
    ref_date: date,
    *,
    policy: LeavePolicySettings | None = None,
    adjustment: EmployeeLeaveAdjustment | None = None,
) -> dict[str, float]:
    """
    Solde JTC de l'année civile en cours.

    Le droit n'est pas recalculé ici : il a été figé en janvier sur les données
    de l'année précédente et vit dans `jtc_opening_balance`. Le solde n'est
    donc que ce droit diminué des jours effectivement posés sur l'année.
    """
    policy = policy or DEFAULT_LEAVE_POLICY
    adjustment = adjustment or EmployeeLeaveAdjustment.empty()

    if not policy.jtc_enabled:
        return _balance(0.0, 0.0)

    acquis = float(adjustment.jtc_opening_balance or 0)
    pris = count_absence_days_taken(
        validated_requests,
        "jtc",
        ref_date,
        period_start=date(ref_date.year, 1, 1),
        period_end=date(ref_date.year, 12, 31),
    )
    return _balance(acquis, pris, solde=max(0.0, round(acquis - pris, 2)))


def compute_absence_balances(
    hire_date: date,
    validated_requests: list[dict],
    ref_date: date,
    *,
    repos_acquis: float = 0.0,
    rtt_annual_base: float | None = None,
    policy: LeavePolicySettings | None = None,
    adjustment: EmployeeLeaveAdjustment | None = None,
    cp_seniority: CpSenioritySettings | None = None,
    employee_ctx: EmployeeCpSeniorityContext | None = None,
    hours_per_rest_day: float = 7.0,
    jours_non_assimiles: frozenset[date] = frozenset(),
) -> dict[str, dict[str, float]]:
    policy = policy or DEFAULT_LEAVE_POLICY
    adjustment = adjustment or EmployeeLeaveAdjustment.empty()

    cp_periods = compute_cp_period_balances(
        hire_date,
        validated_requests,
        ref_date,
        policy=policy,
        adjustment=adjustment,
        cp_seniority=cp_seniority,
        employee_ctx=employee_ctx,
        jours_non_assimiles=jours_non_assimiles,
    )
    seniority_n = float(cp_periods.get("cp_seniority_en_vigueur") or 0)

    if policy.cp_carryover_enabled:
        cp = {
            "acquis": round(
                cp_periods["periode_precedente"]["acquis"]
                + cp_periods["periode_courante"]["acquis"],
                2,
            ),
            "pris": round(
                cp_periods["periode_precedente"]["pris"]
                + cp_periods["periode_courante"]["pris"],
                2,
            ),
            "solde": cp_periods["total_remaining"],
            "n1_remaining": cp_periods["n1_remaining"],
            "n_remaining": cp_periods["n_remaining"],
        }
    else:
        n1 = cp_periods["periode_precedente"]
        current = cp_periods["periode_courante"]
        cp = {
            "acquis": round(n1["acquis"] + current["acquis"], 2),
            "pris": round(n1["pris"] + current["pris"], 2),
            "solde": cp_periods["total_remaining"],
            "n1_remaining": cp_periods["n1_remaining"],
            "n_remaining": cp_periods["n_remaining"],
        }

    if _is_bulletin_cp_import(adjustment):
        faithful_cp = _bulletin_faithful_cp_solde(
            hire_date,
            validated_requests,
            ref_date,
            adjustment,
            policy=policy,
            cp_seniority=cp_seniority,
            employee_ctx=employee_ctx,
        )
        if faithful_cp:
            cp = faithful_cp

    rtt = compute_rtt_balance(
        hire_date,
        validated_requests,
        ref_date,
        policy=policy,
        adjustment=adjustment,
        rtt_annual_base=rtt_annual_base,
        employee_ctx=employee_ctx,
    )
    if _is_bulletin_cp_import(adjustment):
        faithful_rtt = _bulletin_faithful_rtt_balance(
            hire_date,
            validated_requests,
            ref_date,
            adjustment,
            policy=policy,
            rtt_annual_base=rtt_annual_base,
            employee_ctx=employee_ctx,
        )
        if faithful_rtt:
            rtt = faithful_rtt

    jtc = compute_jtc_balance(
        validated_requests, ref_date, policy=policy, adjustment=adjustment
    )
    repos_seniors = solde_repos_seniors(
        validated_requests,
        ref_date,
        enabled=policy.repos_seniors_enabled,
        date_naissance=employee_ctx.birth_date if employee_ctx else None,
        date_embauche=hire_date,
    )

    # Repos compensateur : compteur en HEURES des deux côtés (le crédit COR
    # est nativement en heures ; une prise « journée » vaut hours_per_rest_day).
    repos_pris = heures_repos_prises(
        validated_requests,
        ref_date,
        hours_per_rest_day=hours_per_rest_day,
        period_start=date(ref_date.year, 1, 1),
        period_end=date(ref_date.year, 12, 31),
    )

    cp_seniority_balance = _balance(seniority_n, 0.0)

    return {
        "conges_payes": cp,
        "conges_payes_n1": cp_periods["periode_precedente"],
        "conges_payes_n": cp_periods["periode_courante"],
        "conges_payes_anciennete": cp_seniority_balance,
        "cp_seniority_days": seniority_n,
        "cp_legal_days": round(max(0.0, cp.get("acquis", 0) - seniority_n), 2),
        "rtt": rtt,
        "jtc": jtc,
        "repos_seniors": repos_seniors,
        "repos_compensateur": _balance(repos_acquis, repos_pris),
    }


def _count_cp_days_in_requests(
    requests: list[dict],
    ref_date: date,
    *,
    policy: LeavePolicySettings,
    statuses: tuple[str, ...],
) -> float:
    current_start, current_end = get_cp_reference_period(
        ref_date, start_month=policy.cp_reference_period_start_month
    )
    filtered = [r for r in requests if r.get("status") in statuses]
    return count_absence_days_taken(
        filtered,
        "conge_paye",
        current_end,
        period_start=current_start,
        period_end=current_end,
    )


def count_conge_paye_days_committed(
    requests: list[dict],
    ref_date: date,
    *,
    policy: LeavePolicySettings | None = None,
    hire_date: date | None = None,
    adjustment: EmployeeLeaveAdjustment | None = None,
) -> float:
    policy = policy or DEFAULT_LEAVE_POLICY
    adjustment = adjustment or EmployeeLeaveAdjustment.empty()
    validated = [
        r
        for r in requests
        if r.get("type") == "conge_paye" and r.get("status") == "validated"
    ]
    pending = [
        r
        for r in requests
        if r.get("type") == "conge_paye" and r.get("status") == "pending"
    ]
    taken = _count_cp_days_in_requests(
        validated, ref_date, policy=policy, statuses=("validated",)
    )
    reserved = _count_cp_days_in_requests(
        pending, ref_date, policy=policy, statuses=("pending",)
    )
    return taken + reserved


def get_available_conge_paye_days(
    hire_date: date,
    requests: list[dict],
    ref_date: date,
    *,
    policy: LeavePolicySettings | None = None,
    adjustment: EmployeeLeaveAdjustment | None = None,
    extra_committed_days: float = 0.0,
    cp_seniority: CpSenioritySettings | None = None,
    employee_ctx: EmployeeCpSeniorityContext | None = None,
) -> float:
    policy = policy or DEFAULT_LEAVE_POLICY
    adjustment = adjustment or EmployeeLeaveAdjustment.empty()
    extra = max(0.0, float(extra_committed_days))

    if _is_bulletin_cp_import(adjustment):
        faithful = _bulletin_faithful_cp_solde(
            hire_date,
            [r for r in requests if r.get("status") == "validated"],
            ref_date,
            adjustment,
            policy=policy,
            cp_seniority=cp_seniority,
            employee_ctx=employee_ctx,
        )
        if faithful is not None:
            pending_days = _count_cp_days_in_requests(
                requests, ref_date, policy=policy, statuses=("pending",)
            )
            return max(
                0.0, round(faithful["solde"] - pending_days - extra, 2)
            )

    validated = [r for r in requests if r.get("status") == "validated"]

    cp_periods = compute_cp_period_balances(
        hire_date,
        validated,
        ref_date,
        policy=policy,
        adjustment=adjustment,
        cp_seniority=cp_seniority,
        employee_ctx=employee_ctx,
    )
    pending_days = _count_cp_days_in_requests(
        requests, ref_date, policy=policy, statuses=("pending",)
    )
    return max(
        0.0, round(cp_periods["total_remaining"] - pending_days - extra, 2)
    )


def validate_conge_paye_request_days(
    hire_date: date,
    requests: list[dict],
    selected_days: list[date],
    ref_date: date | None = None,
    *,
    policy: LeavePolicySettings | None = None,
    adjustment: EmployeeLeaveAdjustment | None = None,
    extra_committed_days: float = 0.0,
    cp_seniority: CpSenioritySettings | None = None,
    employee_ctx: EmployeeCpSeniorityContext | None = None,
    demi_journees: Any = None,
) -> None:
    ref = ref_date or date.today()
    available = get_available_conge_paye_days(
        hire_date,
        requests,
        ref,
        policy=policy,
        adjustment=adjustment,
        extra_committed_days=extra_committed_days,
        cp_seniority=cp_seniority,
        employee_ctx=employee_ctx,
    )
    requested = quotite_demi_journees(selected_days, demi_journees)
    if requested <= available:
        return
    if available <= 0:
        raise ValueError(
            "Solde de congés payés insuffisant. Rapprochez-vous de votre direction "
            "pour toute demande hors droits acquis."
        )
    avail_label = (
        str(int(available)) if available == int(available) else f"{available:.1f}"
    )
    requested_label = (
        str(int(requested)) if requested == int(requested) else f"{requested:.1f}"
    )
    raise ValueError(
        f"Solde de congés payés insuffisant : il vous reste {avail_label} {accord(available, 'jour')} "
        f"{accord(available, 'disponible')} pour {requested_label} {accord(requested, 'jour')} "
        f"{accord(requested, 'demandé')}. "
        "Rapprochez-vous de votre direction pour une demande hors solde."
    )


def get_rtt_year_end_status(
    hire_date: date,
    validated_requests: list[dict],
    year: int,
    *,
    policy: LeavePolicySettings | None = None,
    adjustment: EmployeeLeaveAdjustment | None = None,
    employee_ctx: EmployeeCpSeniorityContext | None = None,
    rtt_annual_base: float | None = None,
) -> dict[str, float | bool]:
    """État RTT en fin d'année pour clôture RH."""
    policy = policy or DEFAULT_LEAVE_POLICY
    adjustment = adjustment or EmployeeLeaveAdjustment.empty()
    ref = date(year, 12, 31)
    rtt = compute_rtt_balance(
        hire_date,
        validated_requests,
        ref,
        policy=policy,
        adjustment=adjustment,
        employee_ctx=employee_ctx,
        rtt_annual_base=rtt_annual_base,
    )
    remaining = max(0.0, float(rtt["solde"]))
    already_closed = adjustment.rtt_forfeited_at is not None
    return {
        "remaining": remaining,
        "pris": round(float(rtt["pris"]) - float(adjustment.rtt_forfeited_days or 0), 2),
        "forfeited": float(adjustment.rtt_forfeited_days or 0),
        "closure_required": remaining > 0 and not already_closed,
        "already_closed": already_closed,
    }


def should_show_rtt_year_end_reminder(
    ref_date: date, policy: LeavePolicySettings | None = None
) -> bool:
    policy = policy or DEFAULT_LEAVE_POLICY
    if not policy.rtt_year_end_reminder_enabled:
        return False
    days_before = policy.rtt_year_end_reminder_days_before
    reminder_start = date(ref_date.year, 12, 31) - timedelta(days=days_before)
    return ref_date >= reminder_start and ref_date.month == 12
