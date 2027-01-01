"""CSG et CRDS des revenus de remplacement versés avec la paie, par année.

Jusqu'en 2026 : CSG de 6,20 %, dont 3,80 % déductibles de l'impôt.
Depuis le 01/01/2027 (loi n° 2026-1331 du 30/12/2026 de financement de la
Sécurité sociale, art. 20 ; service-public F2971, ouverts le 01/01/2027) : les
indemnités journalières de maladie et d'accident du travail, et l'indemnité
d'activité partielle, passent à 9,20 %, dont 6,80 % déductibles. Les IJ de
maternité, de paternité et d'adoption gardent 6,20 %. Partout, la part non
déductible reste de 2,40 %, et la CRDS de 0,50 %.

Le critère est la date de versement : l'année du bulletin. Un arrêt de décembre
repris sur la paie de janvier prend donc le taux de janvier.

Ces taux sont ici, et non dans `payroll_config.maladie.csg_ijss`, qui n'a ni
date d'effet ni nature d'arrêt : le barème ne sert que jusqu'aux bulletins de
2026, dont les taux se relisent ainsi sans bouger.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

ANNEE_DU_TAUX_PLEIN = 2027

TAUX_DEDUCTIBLE_REDUIT = 0.038
TAUX_DEDUCTIBLE_PLEIN = 0.068
#: CSG non déductible (2,40 %) et CRDS (0,50 %).
TAUX_NON_DEDUCTIBLE_ET_CRDS = 0.029


def _au_taux_plein(annee: int | None) -> bool:
    return annee is not None and int(annee) >= ANNEE_DU_TAUX_PLEIN


def taux_csg_des_ij(
    baremes_maladie: Mapping[str, Any] | None,
    annee: int | None,
    *,
    maternite: bool = False,
) -> tuple[float, float]:
    """(part déductible, part non déductible et CRDS) des IJ versées dans l'année.

    `maternite` : congé de maternité, de paternité ou d'adoption.
    """
    if _au_taux_plein(annee):
        deductible = TAUX_DEDUCTIBLE_REDUIT if maternite else TAUX_DEDUCTIBLE_PLEIN
        return deductible, TAUX_NON_DEDUCTIBLE_ET_CRDS
    config = (baremes_maladie or {}).get("csg_ijss") or {}
    return (
        float(config.get("taux_deductible", TAUX_DEDUCTIBLE_REDUIT)),
        float(config.get("taux_non_deductible", TAUX_NON_DEDUCTIBLE_ET_CRDS)),
    )


def taux_csg_de_l_activite_partielle(annee: int | None) -> tuple[float, float]:
    """(part déductible, part non déductible et CRDS) de l'indemnité d'activité partielle."""
    deductible = TAUX_DEDUCTIBLE_PLEIN if _au_taux_plein(annee) else TAUX_DEDUCTIBLE_REDUIT
    return deductible, TAUX_NON_DEDUCTIBLE_ET_CRDS
