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


def _bloc(specificites: Any) -> dict | None:
    if not isinstance(specificites, dict):
        return None
    bloc = specificites.get("prelevement_a_la_source")
    return bloc if isinstance(bloc, dict) else None


def taux_fourni_a_la_creation(specificites: Any) -> bool:
    """La création apporte un taux : case « personnalisé » cochée, ou un taux tout court.

    À la création, aucun taux ne vient de la DGFiP : un taux fourni, même à 0 %
    ou daté (« periode »), serait lu comme un taux reçu. Seul un bloc vide ou
    « non personnalisé, sans taux » passe (relecture du 04/12).
    """
    bloc = _bloc(specificites)
    if bloc is None:
        return False
    if bloc.get("is_personnalise") is True:
        return True
    return any(bloc.get(cle) not in (None, "") for cle in ("taux", "periode", "type_taux"))


def _egaux(cle: str, avant: Any, apres: Any) -> bool:
    if cle == "taux":
        a, b = _taux(avant), _taux(apres)
        if a is None or b is None:
            return a is None and b is None
        return abs(a - b) < 0.0005
    if cle == "is_personnalise":
        return (avant is True) == (apres is True)
    return avant == apres


def bloc_pas_change(specificites_courantes: Any, specificites_entrantes: Any) -> bool:
    """La fiche envoyée change le bloc du prélèvement à la source.

    Toute clé envoyée doit redire la valeur de la fiche : le taux (au millième),
    la case « personnalisé » (passer à « oui » sans changer le taux, c'est déjà
    imposer ce taux : 0 % compris), la période ou le type. Le même bloc
    renvoyé ne change rien (relecture du 04/12).
    """
    entrant = _bloc(specificites_entrantes)
    if entrant is None:
        return False
    courant = _bloc(specificites_courantes) or {}
    return any(not _egaux(cle, courant.get(cle), valeur) for cle, valeur in entrant.items())
