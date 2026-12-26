"""Premier mois calculé après une reprise : les absences que l'ancien logiciel a laissées."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Any

from app.shared.domain.conge_parental import est_jour_de_conge_parental


def absence_laissee_par_la_reprise(
    evenement: Mapping[str, Any], jour: date, bulletin_precedent: Any
) -> bool:
    """Au premier mois calculé, ce jour d'absence du mois repris est-il à retenir ici ?

    L'ancien logiciel arrêtait lui aussi ses absences à une date : celles d'après
    sont sur son bulletin suivant (Quadra, octobre 2026 : « Abs injustifiée
    290926 », 7 h, chez LEWIS ; « 290926 », 6 h, chez Cartol ; les bulletins de
    septembre de Mont Blanc s'arrêtent au 20/09). Ce bulletin-là, c'est Martine
    qui le fait.

    Vrai seulement pour une absence non rémunérée posée au planning, que le
    dernier bulletin repris ne retient pas à sa date (« Abs injusti
    240926-300926 » la retient : elle ne revient pas). Un écart de pointage, un
    congé ou un arrêt n'en sont pas ; le congé parental suit le mois civil.
    Bulletin repris absent ou illisible : rien n'est repris.
    """
    if evenement.get("type") != "absence_non_remuneree":
        return False
    if est_jour_de_conge_parental(evenement):
        return False
    if not isinstance(bulletin_precedent, Mapping) or bulletin_precedent.get("mois_entier"):
        return False
    retenus = bulletin_precedent.get("jours_retenus")
    return isinstance(retenus, (list, set, tuple)) and jour.isoformat() not in retenus
