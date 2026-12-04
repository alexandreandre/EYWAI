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
4. sinon la durée du contrat : un jour au forfait jours, la durée
   hebdomadaire / 5 aux heures.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

TYPES_TRAVAIL = frozenset({"travail", "work"})


def heures_connues(valeur: Any) -> float | None:
    """Des heures prévues utilisables (un nombre > 0), sinon None."""
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        return None
    return float(valeur) if valeur > 0 else None


def jour_rendu_au_planning(
    *,
    photo: Mapping[str, Any] | None,
    jour_semaine: int,
    heures_meme_jour: float | None,
    heures_jour_contrat: float,
    forfait_jours: bool = False,
) -> tuple[str, Any]:
    """(type, heures prévues) du jour rendu. `jour_semaine` : 0 = lundi."""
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
        return "travail", 1
    return "travail", heures_jour_contrat
