"""Le jour qu'une absence annulée rend au planning.

Séance du 04/12 : « quand on annule il faut quand même revenir sur les
jours ». Un congé posé sur un mois dont le prévu n'était pas rempli gardait
la photo d'un jour « travail » sans heures : l'annulation rendait un jour
vide, à ressaisir à la main.

Ordre retenu, du plus sûr au plus général :
1. la photo prise à la pose du congé, si elle dit quelque chose (un type non
   travaillé, ou des heures) : c'est ce qui était prévu ;
2. les heures habituelles du même jour de la semaine dans le mois (autres
   jours travaillés, hors période annulée) : le rythme réel du salarié,
   temps partiel compris ;
3. le samedi et le dimanche, sans rien de mieux : non travaillés ;
4. un jour au forfait jours, si le mois n'est pas tenu en heures ;
5. la durée du contrat seulement quand elle est sûre : un temps plein de
   35 h sur 5 jours (7 h).

Sinon le jour revient « à saisir » (travail, sans heures prévues), et l'écran
le dit : inventer la durée hebdomadaire / 5 donnait 4,8 h aux jours de repos
d'un temps partiel dont le mois avait été vidé, et « ne remplir que les
vides » ne les corrigeait plus (relecture du 04/12).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date
from typing import Any

TYPES_TRAVAIL = frozenset({"travail", "work"})

#: Le seul contrat dont la journée est sûre sans planning : 35 h sur 5 jours.
DUREE_TEMPS_PLEIN = 35.0


def heures_connues(valeur: Any) -> float | None:
    """Des heures prévues utilisables (un nombre > 0), sinon None."""
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        return None
    return float(valeur) if valeur > 0 else None


def heures_jour_temps_plein(duree_hebdomadaire: Any, temps_partiel: Any) -> float | None:
    """7 h pour un temps plein de 35 h ; None quand la journée n'est pas sûre
    (temps partiel, autre durée, durée inconnue)."""
    if temps_partiel is True:
        return None
    try:
        duree = float(duree_hebdomadaire)
    except (TypeError, ValueError):
        return None
    if abs(duree - DUREE_TEMPS_PLEIN) > 0.01:
        return None
    return round(DUREE_TEMPS_PLEIN / 5.0, 2)


def jour_rendu_au_planning(
    *,
    photo: Mapping[str, Any] | None,
    jour_semaine: int,
    heures_meme_jour: float | None,
    heures_jour_contrat: float | None,
    forfait_jours: bool = False,
    mois_en_heures: bool = False,
) -> tuple[str, Any]:
    """(type, heures prévues) du jour rendu. `jour_semaine` : 0 = lundi.

    `heures_jour_contrat` : la journée sûre du contrat (temps plein de 35 h),
    None sinon. `mois_en_heures` : au forfait jours, le mois porte des heures
    (et non 0/1) ; « 1 » y serait faux. Heures None : jour à saisir.
    """
    if isinstance(photo, Mapping) and photo.get("type"):
        type_photo = str(photo["type"])
        if type_photo not in TYPES_TRAVAIL:
            return type_photo, photo.get("heures_prevues")
        heures_photo = heures_connues(photo.get("heures_prevues"))
        if heures_photo is not None:
            return type_photo, photo.get("heures_prevues")
    if heures_meme_jour is not None:
        return "travail", heures_meme_jour
    if jour_semaine >= 5:
        return "weekend", 0
    if forfait_jours:
        return ("travail", None) if mois_en_heures else ("travail", 1)
    return "travail", heures_jour_contrat


def phrase_jours_a_saisir(jours: Iterable[date]) -> str | None:
    """Ce que l'écran dit des jours rendus sans heures prévues."""
    tries = sorted(set(jours))
    if not tries:
        return None
    dates = ", ".join(f"{j:%d/%m/%Y}" for j in tries)
    if len(tries) == 1:
        return (
            f"Le {dates} revient au planning sans heures prévues : ni le planning "
            "d'avant le congé ni le même jour de la semaine ne les donnent. "
            "Saisissez-les dans le calendrier."
        )
    return (
        f"Ces jours reviennent au planning sans heures prévues : {dates}. Ni le "
        "planning d'avant le congé ni le même jour de la semaine ne les donnent : "
        "saisissez-les dans le calendrier."
    )
