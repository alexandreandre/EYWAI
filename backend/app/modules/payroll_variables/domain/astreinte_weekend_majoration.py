"""Majorations astreinte week-end — 1 h forfait samedi/dimanche (domaine pur).

Les semaines d'astreinte se lisent au planning (postes « astreinte ») ou, pour
une société qui saisit la prime à la main (Cartol, grille de sa RH du 04/12/2026),
dans les primes du mois : une « Prime d'astreinte » datée (« du 23/11/2026 au
29/11/2026 », « du 28/11/2026 », ou le lundi d'une prime générée) vaut pour
ses semaines, rattachées à la période des variables qui les contient ; sans
date, pour toute la période (`semaines_d_astreinte_de_la_periode`).
"""

from __future__ import annotations

import calendar
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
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
#: Une date d'un libellé : JJ/MM/AAAA, JJ/MM/AA ou JJ/MM (séparateurs / . -).
_DATE = r"(?<!\d)(\d{1,2})[/.\-](\d{1,2})(?:[/.\-](\d{4}|\d{2}))?(?!\d)"
#: Période ajoutée au libellé par l'écran des saisies (`libelleAvecPeriode`),
#: ou tapée à la main : « du 23/11/2026 au 29/11/2026 », « Du 23/11 au 29/11 »,
#: « 23/11/2026 - 29/11/2026 », « du 28/11/2026 ».
_PERIODE_DU_LIBELLE = re.compile(
    rf"{_DATE}(?:\s*(?:au|a|à|-|–|—)\s*{_DATE})?", re.IGNORECASE
)
#: Lundi ajouté au libellé d'une prime générée par la règle hebdomadaire.
_LUNDI_GENERE = re.compile(r"—\s*(\d{4}-\d{2}-\d{2})\s*$")
MENTION_MOIS_ENTIER = "Prime d'astreinte saisie sans dates : tout le mois compte"
#: Écart au-delà duquel l'année d'une date tapée est tenue pour une faute de frappe.
_ECART_MAX_JOURS = 183


def _cle(texte: Any) -> str:
    """Minuscules, sans accents ni apostrophes, sans articles, au singulier :
    « Primes d’Astreinte », « Prime astreinte », « PRIME D'ASTREINTE » se lisent
    « prime astreinte »."""
    t = re.sub(r"[\u2018\u2019\u02bc\u00b4`'\u00a0\u202f]", " ", str(texte or ""))
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    mots = re.split(r"[^a-z0-9]+", t.lower())
    garde = []
    for mot in mots:
        if not mot or mot in ("d", "de", "du", "des", "l", "la", "le", "les"):
            continue
        garde.append(mot[:-1] if len(mot) > 3 and mot.endswith("s") else mot)
    return " ".join(garde)


def est_une_prime_d_astreinte(nom: Any, libelle: str = LIBELLE_PRIME_ASTREINTE) -> bool:
    """Une saisie dont le libellé commence par celui de la prime d'astreinte."""
    cle = _cle(libelle)
    return bool(cle) and _cle(nom).startswith(cle)


def lundis_entre(debut: date, fin: date) -> set[date]:
    """Lundis des semaines qui touchent la période du `debut` à la `fin`."""
    lundis: set[date] = set()
    lundi = _week_monday(debut)
    while lundi <= fin:
        lundis.add(lundi)
        lundi += timedelta(days=7)
    return lundis


def lundis_du_mois(year: int, month: int) -> set[date]:
    """Lundis des semaines qui touchent le mois."""
    return lundis_entre(date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1]))


@dataclass(frozen=True)
class PrimeDatee:
    """Une prime d'astreinte saisie dont le libellé dit la période."""

    libelle: str
    debut: date
    fin: date


def _date_la_plus_proche(jour: int, mois: int, annee: str | None, reference: date) -> date:
    """La date du libellé : l'année tapée, sinon (absente, ou à plus de six mois
    de la référence : faute de frappe) celle qui la met au plus près."""
    if annee:
        a = int(annee)
        tapee = date(a + 2000 if a < 100 else a, mois, jour)
        if abs((tapee - reference).days) <= _ECART_MAX_JOURS:
            return tapee
    candidates = []
    for a in (reference.year - 1, reference.year, reference.year + 1):
        try:
            candidates.append(date(a, mois, jour))
        except ValueError:
            continue
    if not candidates:
        raise ValueError(f"{jour}/{mois}")
    plus_proche = min(candidates, key=lambda d: abs((d - reference).days))
    if annee and abs((plus_proche - reference).days) > _ECART_MAX_JOURS:
        return tapee
    return plus_proche


def periode_d_une_prime(nom: Any, reference: date) -> tuple[date, date] | None:
    """La période d'une prime d'astreinte, lue dans son libellé ; None sans dates.

    Tolérante : « Du » en majuscule, année absente ou fausse (la plus proche de
    la `reference`, le milieu de la période des variables), période inversée,
    fin en janvier tapée avec l'année de début. Une prime générée vaut pour la
    semaine de son lundi. Une date impossible (31/02) se lit comme sans dates.
    """
    texte = str(nom or "")
    genere = _LUNDI_GENERE.search(texte)
    if genere:
        try:
            lundi = _week_monday(date.fromisoformat(genere.group(1)))
            return lundi, lundi + timedelta(days=6)
        except ValueError:
            pass
    periode = _PERIODE_DU_LIBELLE.search(texte)
    if not periode:
        return None
    j1, m1, a1, j2, m2, a2 = periode.groups()
    try:
        debut = _date_la_plus_proche(int(j1), int(m1), a1, reference)
        if not j2:
            return debut, debut
        fin = _date_la_plus_proche(int(j2), int(m2), a2, debut)
    except ValueError:
        return None
    if fin < debut:
        # « du 28/12/2026 au 03/01/2026 » : la fin tombe l'année d'après ;
        # sinon la période est tapée à l'envers.
        try:
            suivante = fin.replace(year=fin.year + 1)
        except ValueError:
            suivante = None
        if suivante is not None and 0 <= (suivante - debut).days <= 31:
            fin = suivante
        else:
            debut, fin = fin, debut
    return debut, fin


def lire_les_primes_d_astreinte(
    noms: list[Any],
    reference: date,
    libelle: str = LIBELLE_PRIME_ASTREINTE,
) -> tuple[list[PrimeDatee], list[str]]:
    """(primes datées, libellés des primes sans dates) parmi les saisies.

    Une prime datée vaut pour les semaines de sa période ; sans date (une ligne
    pour le mois, ou un nombre de semaines en quantité), on ne sait pas quelles
    semaines : toute la période compte, et la proposition le dit
    (`MENTION_MOIS_ENTIER`) — mieux vaut une majoration à retirer qu'une
    majoration due oubliée.
    """
    datees: list[PrimeDatee] = []
    sans_dates: list[str] = []
    for nom in noms:
        if not est_une_prime_d_astreinte(nom, libelle):
            continue
        periode = periode_d_une_prime(nom, reference)
        if periode is None:
            sans_dates.append(str(nom))
        else:
            datees.append(PrimeDatee(str(nom), *periode))
    return datees, sans_dates


def semaines_des_primes_d_astreinte(
    noms: list[Any],
    year: int,
    month: int,
    libelle: str = LIBELLE_PRIME_ASTREINTE,
) -> tuple[set[date], bool]:
    """(lundis des semaines des primes datées, une prime est sans dates) du mois."""
    milieu = date(year, month, 15)
    datees, sans_dates = lire_les_primes_d_astreinte(noms, milieu, libelle)
    lundis: set[date] = set()
    for prime in datees:
        lundis |= lundis_entre(prime.debut, prime.fin)
    return lundis, bool(sans_dates)


def _jj_mm_aaaa(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def alerte_prime_hors_periode(prime: PrimeDatee, debut: date, fin: date) -> str:
    """La phrase d'une prime dont des semaines tombent avant la période."""
    return (
        f"Prime d'astreinte du {_jj_mm_aaaa(prime.debut)} au {_jj_mm_aaaa(prime.fin)} : "
        f"semaines hors de la période du {_jj_mm_aaaa(debut)} au {_jj_mm_aaaa(fin)}, "
        "majorations à vérifier"
    )


def semaines_d_astreinte_de_la_periode(
    *,
    debut: date,
    fin: date,
    dates_planning: list[date],
    primes_du_mois: list[Any],
    primes_voisines: Iterable[Any] = (),
    libelle: str = LIBELLE_PRIME_ASTREINTE,
) -> tuple[set[date], set[date], list[str]]:
    """(lundis connus, lundis à compter, alertes) de la période des variables.

    - Postes « astreinte » du planning : leurs semaines.
    - Primes datées saisies au mois (`primes_du_mois`) ou aux mois voisins
      (`primes_voisines`, mois d'avant et d'après) : leurs semaines. Une semaine
      se rattache à la période qui la contient : la prime de la semaine du 23 au
      29/11 saisie en novembre compte en décembre quand novembre s'arrête le
      22/11 (Cartol).
    - Prime sans dates saisie au mois : toutes les semaines de la période
      (lundis à compter, hors lundis connus : la ligne porte la mention).
    - Alerte : une prime du mois dont des jours tombent avant la période (payée
      en retard, ou à cheval) — ses majorations ne se comptent pas ici.
    """
    reference = debut + (fin - debut) / 2
    datees, sans_dates = lire_les_primes_d_astreinte(list(primes_du_mois), reference, libelle)
    voisines, _ = lire_les_primes_d_astreinte(list(primes_voisines), reference, libelle)
    connus = {_week_monday(d) for d in dates_planning}
    alertes: list[str] = []
    for prime in [*datees, *voisines]:
        connus |= lundis_entre(prime.debut, prime.fin)
    for prime in datees:
        if prime.debut < debut:
            alertes.append(alerte_prime_hors_periode(prime, debut, fin))
    a_compter = connus | (lundis_entre(debut, fin) if sans_dates else set())
    return connus, a_compter, alertes


def evaluate_astreinte_weekend_majoration(
    rule: dict[str, Any],
    *,
    year: int,
    month: int,
    calendrier_reel: list[dict[str, Any]],
    astreinte_shift_dates: list[date],
    hourly_rate: float,
    jours_reels: Mapping[date, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Retourne une ligne par jour week-end éligible.

    `jours_reels` (date → entrée du calendrier réel) remplace le calendrier du
    mois quand la période des variables n'est pas le mois civil (Cartol : du
    26/10 au 22/11 pour novembre) : l'appelant le borne à la période.
    """
    conditions = rule.get("conditions") or {}
    cfg = _default_conditions(conditions)
    if hourly_rate <= 0:
        return []

    astreinte_mondays = astreinte_week_mondays(astreinte_shift_dates)
    if jours_reels is not None:
        weekend_days = [
            (jour, entree)
            for jour, entree in sorted(jours_reels.items())
            if isinstance(entree, Mapping) and jour.weekday() in set(cfg["weekend_weekday_numbers"])
        ]
    else:
        weekend_days = [
            (date(year, month, int(entree["jour"])), entree)
            for entree in weekend_work_days(
                calendrier_reel,
                year,
                month,
                cfg["weekend_weekday_numbers"],
            )
        ]

    weekday_labels = {5: "samedi", 6: "dimanche"}
    results: list[dict[str, Any]] = []

    for work_date, entry in weekend_days:
        try:
            heures = float(entry.get("heures_faites") or 0)
        except (TypeError, ValueError):
            continue
        if heures <= 0 or heures < cfg["min_hours"]:
            continue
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
