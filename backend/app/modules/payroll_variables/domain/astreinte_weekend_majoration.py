"""Majorations astreinte week-end — 1 h forfait samedi/dimanche (domaine pur).

Les semaines d'astreinte se lisent au planning (postes « astreinte ») ou, pour
une société qui saisit la prime à la main (Cartol, grille de sa RH du 04/12/2026),
dans les primes du mois : une « Prime d'astreinte » datée (« du 23/11/2026 au
29/11/2026 », « du 28/11/2026 », ou le lundi d'une prime générée) vaut pour
ses semaines ; sans date, pour tout le mois (`semaines_des_primes_d_astreinte`).
"""

from __future__ import annotations

import calendar
import re
import unicodedata
from datetime import date, timedelta
from typing import Any

from app.modules.payroll_variables.domain.astreinte_km import (
    astreinte_week_mondays,
    weekend_work_days,
)


def _default_conditions(conditions: dict[str, Any] | None) -> dict[str, Any]:
    c = dict(conditions or {})
    raw_rates = c.get("weekday_rates") or {"5": 0.25, "6": 1.0}
    weekday_rates: dict[int, float] = {}
    if isinstance(raw_rates, dict):
        for key, val in raw_rates.items():
            try:
                weekday_rates[int(key)] = float(val)
            except (TypeError, ValueError):
                continue
    if not weekday_rates:
        weekday_rates = {5: 0.25, 6: 1.0}
    return {
        "weekday_rates": weekday_rates,
        "min_hours": float(c.get("min_hours") or 1.0),
        "flat_hours": float(c.get("flat_hours") or 1.0),
        "requires_astreinte_same_iso_week": bool(
            c.get("requires_astreinte_same_iso_week", True)
        ),
        "weekend_weekday_numbers": list(c.get("weekend_weekday_numbers") or [5, 6]),
    }


def _week_monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


#: Le libellé de la prime hebdomadaire du modèle « astreinte équipes ».
LIBELLE_PRIME_ASTREINTE = "Prime d'astreinte"
#: Période ajoutée au libellé par l'écran des saisies (`libelleAvecPeriode`).
_PERIODE_DU_LIBELLE = re.compile(r"\bdu (\d{2})/(\d{2})/(\d{4})(?: au (\d{2})/(\d{2})/(\d{4}))?")
#: Lundi ajouté au libellé d'une prime générée par la règle hebdomadaire.
_LUNDI_GENERE = re.compile(r"—\s*(\d{4}-\d{2}-\d{2})\s*$")
MENTION_MOIS_ENTIER = "Prime d'astreinte saisie sans dates : tout le mois compte"


def _normaliser(texte: Any) -> str:
    """Minuscules, sans accents, apostrophe droite, espaces simples."""
    t = str(texte or "").replace("\u2019", "'")
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    return " ".join(t.lower().split())


def est_une_prime_d_astreinte(nom: Any, libelle: str = LIBELLE_PRIME_ASTREINTE) -> bool:
    """Une saisie dont le libellé commence par celui de la prime d'astreinte."""
    return _normaliser(nom).startswith(_normaliser(libelle))


def _lundis_entre(debut: date, fin: date) -> set[date]:
    lundis: set[date] = set()
    lundi = _week_monday(debut)
    while lundi <= fin:
        lundis.add(lundi)
        lundi += timedelta(days=7)
    return lundis


def lundis_du_mois(year: int, month: int) -> set[date]:
    """Lundis des semaines qui touchent le mois."""
    return _lundis_entre(date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]))


def semaines_des_primes_d_astreinte(
    noms: list[Any],
    year: int,
    month: int,
    libelle: str = LIBELLE_PRIME_ASTREINTE,
) -> tuple[set[date], bool]:
    """(lundis des semaines des primes datées, une prime est sans dates) du mois.

    Une prime datée vaut pour les semaines de sa période ; une prime générée,
    pour la semaine de son lundi. Sans date (une ligne pour le mois, ou un
    nombre de semaines en quantité), on ne sait pas quelles semaines : tout le
    mois compte (`lundis_du_mois`), et la proposition le dit
    (`MENTION_MOIS_ENTIER`) — mieux vaut une majoration à retirer qu'une
    majoration due oubliée.
    """
    lundis: set[date] = set()
    mois_entier = False
    for nom in noms:
        if not est_une_prime_d_astreinte(nom, libelle):
            continue
        texte = str(nom)
        periode = _PERIODE_DU_LIBELLE.search(texte)
        if periode:
            j1, m1, a1, j2, m2, a2 = periode.groups()
            try:
                debut = date(int(a1), int(m1), int(j1))
                fin = date(int(a2), int(m2), int(j2)) if j2 else debut
            except ValueError:
                mois_entier = True
                continue
            lundis |= _lundis_entre(debut, max(debut, fin))
            continue
        genere = _LUNDI_GENERE.search(texte)
        if genere:
            try:
                lundis.add(_week_monday(date.fromisoformat(genere.group(1))))
                continue
            except ValueError:
                pass
        mois_entier = True
    return lundis, mois_entier


def evaluate_astreinte_weekend_majoration(
    rule: dict[str, Any],
    *,
    year: int,
    month: int,
    calendrier_reel: list[dict[str, Any]],
    astreinte_shift_dates: list[date],
    hourly_rate: float,
) -> list[dict[str, Any]]:
    """Retourne une ligne par jour week-end éligible."""
    conditions = rule.get("conditions") or {}
    cfg = _default_conditions(conditions)
    if hourly_rate <= 0:
        return []

    astreinte_mondays = astreinte_week_mondays(astreinte_shift_dates)
    weekend_days = weekend_work_days(
        calendrier_reel,
        year,
        month,
        cfg["weekend_weekday_numbers"],
    )

    weekday_labels = {5: "samedi", 6: "dimanche"}
    results: list[dict[str, Any]] = []

    for entry in weekend_days:
        heures = float(entry.get("heures_faites") or 0)
        if heures < cfg["min_hours"]:
            continue
        jour = int(entry["jour"])
        work_date = date(year, month, jour)
        weekday = work_date.weekday()
        rate = cfg["weekday_rates"].get(weekday)
        if rate is None or rate <= 0:
            continue

        if cfg["requires_astreinte_same_iso_week"]:
            if _week_monday(work_date) not in astreinte_mondays:
                continue

        amount = round(hourly_rate * cfg["flat_hours"] * rate, 2)
        if amount <= 0:
            continue

        label_day = weekday_labels.get(weekday, f"jour_{weekday}")
        results.append(
            {
                "amount": amount,
                "quantity": cfg["flat_hours"],
                "label": f"Majoration astreinte {label_day}",
                "work_date": work_date.isoformat(),
                "weekday": weekday,
                "majoration_rate": rate,
                "hourly_rate": hourly_rate,
                "rule_code": rule.get("code"),
                "details": {
                    "heures_faites": heures,
                    "min_hours": cfg["min_hours"],
                    "flat_hours": cfg["flat_hours"],
                    "majoration_rate": rate,
                    "work_date": work_date.isoformat(),
                },
            }
        )

    return results
