"""Le SMIC d'un jour donné : le seul lecteur du barème `smic`.

Le barème `payroll_config` « smic » porte une valeur de tête (`cas_general`,
`smic_horaire_brut`) et un `historique` de paliers datés de leur entrée en
vigueur (`date_debut`, `cas_general`). Un bulletin, une simulation ou un
contrôle d'un mois donné lit le palier le plus récent qui précède le jour
demandé (en pratique la fin de la période du bulletin) : poser le palier du
1ᵉʳ décembre 2026 (12,51 €, décret n° 2026-1082 du 25/11/2026) ne change rien
aux mois d'avant.

Sans historique, ou pour un jour antérieur au premier palier connu, la valeur
de tête s'applique — comportement d'avant, aucun bulletin existant ne bouge.

Les SMIC « jeunes » (`jeune_17_ans`, `jeune_moins_17_ans`) et le minimum
garanti ne sont lus par aucun calcul de Martine : ils ne sont pas servis ici.
"""

from __future__ import annotations

import calendar
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.modules.payroll.engine import legal_constants as lc

#: Heures mensuelles d'un temps plein à 35 h : 35 × 52 / 12 = 151,67 h.
HEURES_MENSUELLES_TEMPS_PLEIN = lc.DUREE_LEGALE_HEBDO * 52 / 12


def _bareme_smic(baremes_ou_smic: Any) -> dict[str, Any]:
    """Le barème `smic`, qu'on reçoive tous les barèmes ou le seul bloc `smic`."""
    if not isinstance(baremes_ou_smic, dict):
        return {}
    if "smic" in baremes_ou_smic and isinstance(baremes_ou_smic.get("smic"), dict):
        return baremes_ou_smic["smic"]
    if "smic" in baremes_ou_smic:
        return {}
    return baremes_ou_smic


def _date(valeur: Any) -> date | None:
    try:
        return date.fromisoformat(str(valeur)[:10])
    except (TypeError, ValueError):
        return None


def _montant(valeur: Any) -> float | None:
    try:
        montant = float(valeur)
    except (TypeError, ValueError):
        return None
    return montant if montant > 0 else None


def paliers_du_smic(baremes_ou_smic: Any) -> list[tuple[date, float]]:
    """Les paliers lisibles de l'historique, triés : (date d'effet, SMIC horaire)."""
    smic = _bareme_smic(baremes_ou_smic)
    paliers: list[tuple[date, float]] = []
    for palier in smic.get("historique") or []:
        if not isinstance(palier, dict):
            continue
        debut = _date(palier.get("date_debut"))
        montant = _montant(palier.get("cas_general"))
        if debut is not None and montant is not None:
            paliers.append((debut, montant))
    return sorted(paliers)


def palier_horaire_au(baremes_ou_smic: Any, jour: date) -> float | None:
    """Le SMIC horaire du palier en vigueur le `jour`, None si aucun ne le précède."""
    applicable = [montant for debut, montant in paliers_du_smic(baremes_ou_smic) if debut <= jour]
    return applicable[-1] if applicable else None


def smic_horaire_courant(baremes_ou_smic: Any) -> float:
    """La valeur de tête du barème (sans date), 0 si absente."""
    smic = _bareme_smic(baremes_ou_smic)
    return _montant(smic.get("cas_general")) or _montant(smic.get("smic_horaire_brut")) or 0.0


def smic_horaire_au(baremes_ou_smic: Any, jour: date | None) -> float:
    """SMIC horaire brut (cas général) en vigueur le `jour`.

    Le palier le plus récent qui précède le jour ; sans jour, sans historique
    ou avant le premier palier, la valeur de tête. 0 si le barème est vide.
    """
    if jour is not None:
        palier = palier_horaire_au(baremes_ou_smic, jour)
        if palier is not None:
            return palier
    return smic_horaire_courant(baremes_ou_smic)


def smic_mensuel_au(baremes_ou_smic: Any, jour: date | None) -> float:
    """SMIC mensuel brut temps plein (35 h × 52 / 12) en vigueur le `jour`."""
    return smic_horaire_au(baremes_ou_smic, jour) * HEURES_MENSUELLES_TEMPS_PLEIN


def fin_du_mois(annee: int, mois: int) -> date:
    """Le dernier jour du mois : le jour où se lit le SMIC d'un bulletin mensuel."""
    return date(annee, mois, calendar.monthrange(annee, mois)[1])


def smic_horaire_du_mois(baremes_ou_smic: Any, annee: int, mois: int) -> float:
    """SMIC horaire du bulletin de `mois`/`annee` (palier en vigueur à la fin du mois)."""
    return smic_horaire_au(baremes_ou_smic, fin_du_mois(annee, mois))


def _smic_mensuel_au_centime(baremes_ou_smic: Any, annee: int, mois: int) -> Decimal:
    return Decimal(str(round(smic_mensuel_au(baremes_ou_smic, fin_du_mois(annee, mois)), 2)))


def smic_annuel_connu_au_mois(baremes_ou_smic: Any, annee: int, mois: int) -> float:
    """Montant annuel du SMIC tel qu'il est connu au bulletin de `mois`/`annee`.

    Somme des SMIC mensuels bruts des mois 1 à `mois` (au centime), plus le SMIC
    du mois × (12 − `mois`) pour les mois à venir, arrondie à l'euro le plus
    proche (BOI-RSA-CHAMP-20-50-50 § 400, remarque 2). Chaque mois lit le palier
    en vigueur à sa fin : un palier posé plus tard (1ᵉʳ décembre) ne change pas
    un mois d'avant recalculé. En décembre, la somme des douze mois (22 215 €
    pour 2026). 0 si le barème est vide.
    """
    mois = min(12, max(1, int(mois)))
    passes = sum(
        (_smic_mensuel_au_centime(baremes_ou_smic, annee, m) for m in range(1, mois + 1)),
        Decimal(0),
    )
    a_venir = _smic_mensuel_au_centime(baremes_ou_smic, annee, mois) * (12 - mois)
    return float((passes + a_venir).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def smic_annuel_brut(baremes_ou_smic: Any, annee: int) -> float:
    """Montant annuel du SMIC de l'année : somme des SMIC mensuels bruts de chaque
    mois (au centime), arrondie à l'euro le plus proche (BOI-RSA-CHAMP-20-50-50
    § 400, remarque 2). 0 si le barème est vide.
    """
    return smic_annuel_connu_au_mois(baremes_ou_smic, annee, 12)
