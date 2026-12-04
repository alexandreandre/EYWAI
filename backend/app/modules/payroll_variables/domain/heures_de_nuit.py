"""Heures de nuit lues sur les pointages (règle « Heures de nuit » réglée
« depuis les pointages », sans planning d'équipe).

Un jour réel porte son arrivée (`debut`), parfois son départ (`fin`), et ses
heures faites (`heures_faites`). On compte les minutes du poste tombées dans la
plage de nuit (22 h-6 h par défaut, 20 h-4 h chez LEWIS) :

- **pause retirée** : quand l'amplitude du poste (départ moins arrivée) dépasse
  les heures faites, l'écart est une pause non travaillée. Sa place n'est pas
  connue : elle est d'abord prise sur la part de jour du poste, et seul ce qui
  dépasse est retiré de la nuit (la nuit ne dépasse jamais les heures faites).
  Un poste entièrement de nuit compte donc ses heures faites (LEWIS, 03/12 :
  20 h-3 h 15 avec un quart d'heure de pause = 7 h, pas 7 h 15) ; un poste de
  5 h-13 h 15 garde son heure de nuit (Cartol) ;
- **départ absent** : le poste court de l'arrivée sur les heures faites du jour
  (la RH ne saisit que l'arrivée au calendrier, comme pour les paniers) ;
- **arrivée absente**, ou badge illisible (arrivée et départ à la même
  minute) : un jour prévu travaillé prend l'arrivée de sa semaine,
  comme les paniers (`jours_travailles`), quand au moins deux autres jours
  badgés de la semaine sont tous des postes de nuit ; l'arrivée reprise est la
  plus fréquente de la semaine. Sinon le jour ne compte pas et il est rendu à
  part, pour le dire à la RH.

Le forfait jours n'est pas concerné : il n'a pas d'heures, la règle l'exclut
(`exclure_forfait_jours`) et son bulletin ne lit pas de pointages.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from datetime import date, timedelta
from typing import Any

from app.modules.payroll_variables.domain.jours_travailles import (
    BADGES_MIN_PAR_SEMAINE,
    jour_prevu_travaille,
)
from app.modules.schedules.domain.horaires_pointes import (
    en_hhmm,
    en_minutes,
    minutes_dans_la_nuit,
)


def _heures(valeur: Any) -> float | None:
    if valeur is None or valeur == "":
        return None
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def minutes_de_nuit_du_poste(
    debut: object,
    fin: object,
    heures_faites: object,
    nuit_de: object = "22:00",
    nuit_a: object = "06:00",
) -> float:
    """Minutes travaillées de nuit d'un poste, pause retirée (voir le module)."""
    d = en_minutes(debut)
    if d is None:
        return 0.0
    heures = _heures(heures_faites)
    if heures is not None and heures <= 0:
        return 0.0
    if en_minutes(fin) is None or en_minutes(fin) == d:
        if not heures:
            return 0.0
        f = round(d + heures * 60) % (24 * 60)
        fin = f"{f // 60:02d}:{f % 60:02d}"
        return float(minutes_dans_la_nuit(debut, fin, nuit_de, nuit_a))
    f = en_minutes(fin)
    amplitude = f - d if f > d else f + 24 * 60 - d
    nuit = float(minutes_dans_la_nuit(debut, fin, nuit_de, nuit_a))
    if heures is None or amplitude <= 0:
        return nuit
    # La pause (amplitude moins heures faites) est d'abord prise sur la part de
    # jour du poste ; seul ce qui dépasse est retiré de la nuit.
    return min(nuit, heures * 60)


def _arrivee_lisible(r: Mapping[str, Any]) -> bool:
    """Une arrivée, et pas un badge dont l'arrivée et le départ sont la même
    minute (LEWIS, 23/09 : 15:45-15:45 pour une journée de 7 h, qui aurait
    compté 7 h de nuit)."""
    d = en_minutes(r.get("debut"))
    return d is not None and en_minutes(r.get("fin")) != d


def heures_de_nuit_des_pointages(
    prevu: Mapping[date, Mapping[str, Any]],
    reel: Mapping[date, Mapping[str, Any]],
    debut: date,
    fin: date,
    nuit_de: object = "22:00",
    nuit_a: object = "06:00",
) -> dict[str, Any]:
    """`{heures, jours, repris_de_la_semaine, dates_sans_heure_d_arrivee}` sur
    la fenêtre [debut, fin] : les heures de nuit (arrondies au centième), les
    jours qui en ont, ceux dont l'arrivée vient de la semaine, et les jours
    prévus travaillés sans arrivée que la semaine ne tranche pas."""
    nuit_de = nuit_de or "22:00"
    nuit_a = nuit_a or "06:00"

    def minutes(entree: Mapping[str, Any], arrivee: object = None) -> float:
        return minutes_de_nuit_du_poste(
            arrivee or entree.get("debut"),
            None if arrivee else entree.get("fin"),
            entree.get("heures_faites"),
            nuit_de,
            nuit_a,
        )

    # Postes badgés de chaque semaine : arrivée, et poste de nuit ou non.
    semaines: dict[tuple[int, int], list[tuple[str, bool]]] = {}
    for jour, r in reel.items():
        if not isinstance(jour, date) or not (debut <= jour <= fin) or not _arrivee_lisible(r or {}):
            continue
        heures = _heures(r.get("heures_faites"))
        if heures is not None and heures <= 0:
            continue
        semaines.setdefault(jour.isocalendar()[:2], []).append(
            (en_hhmm(r.get("debut")) or str(r.get("debut")), minutes(r) > 0)
        )

    total = 0.0
    jours: list[str] = []
    repris: list[str] = []
    sans_arrivee: list[str] = []
    jour = debut
    while jour <= fin:
        r = reel.get(jour) or {}
        heures = _heures(r.get("heures_faites"))
        if _arrivee_lisible(r):
            m = minutes(r)
        elif heures and heures > 0 and jour_prevu_travaille(prevu.get(jour)):
            postes = semaines.get(jour.isocalendar()[:2]) or []
            if len(postes) >= BADGES_MIN_PAR_SEMAINE and all(de_nuit for _a, de_nuit in postes):
                frequences = Counter(a for a, _n in postes)
                arrivee = min(frequences, key=lambda a: (-frequences[a], a))
                m = minutes(r, arrivee)
                repris.append(jour.isoformat())
            else:
                m = 0.0
                if any(de_nuit for _a, de_nuit in postes):
                    sans_arrivee.append(jour.isoformat())
        else:
            m = 0.0
        if m > 0:
            total += m
            jours.append(jour.isoformat())
        jour += timedelta(days=1)
    return {
        "heures": round(total / 60.0, 2),
        "jours": jours,
        "repris_de_la_semaine": repris,
        "dates_sans_heure_d_arrivee": sans_arrivee,
    }
