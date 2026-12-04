"""Plus de taux d'impôt saisi à la main par la RH (PAS-MANUEL, retour d'Elsa du 03/12, M19).

Le taux vient de la DGFiP : import de la DSN ou du fichier CRM, sinon la grille.
Seul l'administrateur de la plateforme garde une porte, pour un cas d'urgence.
Les taux manuels déjà en base restent jusqu'au prochain retour de la DGFiP.
"""

from __future__ import annotations

from typing import Any

REFUS_TAUX_SAISI_A_LA_MAIN = (
    "Le taux d'impôt ne se saisit plus à la main : il vient de la DGFiP. Importez la "
    "DSN ou le fichier CRM (page « Taux PAS ») ; sans taux reçu, la grille s'applique. "
    "En cas d'urgence, l'administrateur de la plateforme peut le poser."
)


def _taux(valeur: Any) -> float | None:
    if isinstance(valeur, bool):
        return None
    try:
        return None if valeur in (None, "") else float(valeur)
    except (TypeError, ValueError):
        return None


def taux_personnalise_demande(specificites: Any) -> bool:
    """La création demande un taux personnalisé (case « Appliquer un taux personnalisé »)."""
    if not isinstance(specificites, dict):
        return False
    bloc = specificites.get("prelevement_a_la_source")
    return isinstance(bloc, dict) and bloc.get("is_personnalise") is True


def taux_change(specificites_courantes: Any, specificites_entrantes: Any) -> bool:
    """La fiche envoyée change le taux d'impôt (le même taux renvoyé ne change rien)."""
    if not isinstance(specificites_entrantes, dict):
        return False
    entrant = specificites_entrantes.get("prelevement_a_la_source")
    if not isinstance(entrant, dict) or "taux" not in entrant:
        return False
    courant = (
        specificites_courantes.get("prelevement_a_la_source")
        if isinstance(specificites_courantes, dict)
        else None
    )
    avant = _taux(courant.get("taux")) if isinstance(courant, dict) else None
    apres = _taux(entrant.get("taux"))
    if avant is None and apres is None:
        return False
    if avant is None or apres is None:
        return True
    return abs(avant - apres) >= 0.0005
