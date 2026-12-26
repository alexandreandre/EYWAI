"""Bloc « Aménagement du temps de travail » (S21.G00.75), en P27V01 seulement.

Cahier technique DSN 2027.1.3, p. 297-298 : le bloc se déclare « dans chaque DSN
mensuelle dont le mois principal déclaré présente une période commune avec
l'aménagement ». La date de début « doit rester la même […] sur toutes les DSN
mensuelles », sans précéder celle du contrat (CCH-11) ni dépasser sa fin (CCH-12) ;
la date de fin se donne « si elle est connue ».

Un aménagement commencé avant 2027 se déclare depuis le 1er janvier 2027 ; fini
avant, il ne se déclare pas (fiche consigne net-entreprises n° 3394, 02/09/2026).

Seul motif produit : 645 « Retraite progressive », lu dans le réglage de la fiche
(`specificites_paie.retraite_progressive`), aux heures comme au forfait jours. Il
porte sur le temps de travail : il se déclare même sans surcotisation.
"""

from __future__ import annotations

import calendar
from datetime import date
from typing import Any, Dict, Optional, Tuple

from app.modules.dsn_export.domain.evenements import dsn
from app.modules.payroll.engine.retraite_progressive import lire_reglage

MOTIF_RETRAITE_PROGRESSIVE = "645"

#: Premier jour que le bloc peut porter : avant, l'aménagement relevait de la P26V01.
PREMIER_JOUR = date(2027, 1, 1)


def bloc_retraite_progressive(
    specificites_paie: Any,
    *,
    annee: int,
    mois: int,
    debut_contrat: Optional[date],
    fin_contrat: Optional[date],
) -> Tuple[Optional[Dict[str, str]], Optional[str]]:
    """Le bloc 75 du mois pour ce contrat, et ce qui empêche de le déclarer.

    ``fin_contrat`` : le dernier jour du contrat s'il tombe dans le mois.
    """
    try:
        reglage = lire_reglage(specificites_paie)
    except ValueError:
        return None, None  # déjà dit avec la rubrique 40.044 / 40.085
    if reglage is None or not reglage.couvre(annee, mois):
        return None, None
    if reglage.date_debut is None:
        return None, (
            "retraite progressive sans date de début sur la fiche : elle est obligatoire dans "
            "la DSN en 2027 (bloc S21.G00.75), bloc non déclaré. Saisissez-la sur la fiche"
        )
    debut = max(reglage.date_debut, PREMIER_JOUR, debut_contrat or PREMIER_JOUR)
    dernier_jour = fin_contrat or date(annee, mois, calendar.monthrange(annee, mois)[1])
    if debut > dernier_jour or (reglage.date_fin and reglage.date_fin < debut):
        return None, None
    bloc = {"S21.G00.75.001": MOTIF_RETRAITE_PROGRESSIVE, "S21.G00.75.002": dsn(debut)}
    if reglage.date_fin:
        bloc["S21.G00.75.003"] = dsn(reglage.date_fin)
    return bloc, None
