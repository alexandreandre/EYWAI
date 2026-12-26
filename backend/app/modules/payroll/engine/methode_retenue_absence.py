"""Retenue d'une absence (maladie, sans solde, absence injustifiée) : lissée ou réelle.

Réglage de société `companies.settings.methode_retenue_absence` (D4, confirmé par
Elsa le 26/12/2026 : « ça dépend de la gestionnaire de paie ») :
- « taux_de_base » (défaut, clé absente) : lissée. Aux heures, le salaire ÷
  151,67 h ; au forfait jours, ÷ 21,67 j (ou le diviseur réglé de la société).
- « horaire_reel » : réelle. Aux heures, le salaire du mois ÷ les heures de ce
  mois-là (jours ouvrés, fériés compris : Cass. soc. 11/02/1982, 80-40.359) ;
  au forfait jours, ÷ les jours ouvrés du mois.

Le moteur lit la clé dans `parametres_paie` ; elle n'y est posée qu'en « réelle »,
pour que les autres bulletins gardent la même empreinte.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

CLE_METHODE_RETENUE = "methode_retenue_absence"
METHODE_RETENUE_TAUX_DE_BASE = "taux_de_base"
METHODE_RETENUE_HORAIRE_REEL = "horaire_reel"
VALEURS_METHODE_RETENUE = (METHODE_RETENUE_TAUX_DE_BASE, METHODE_RETENUE_HORAIRE_REEL)


def methode_des_parametres(parametres_paie: Mapping[str, Any] | None) -> str:
    """Le réglage lu dans `parametres_paie` (moteur) ; toute autre valeur vaut le défaut."""
    valeur = parametres_paie.get(CLE_METHODE_RETENUE) if isinstance(parametres_paie, Mapping) else None
    return METHODE_RETENUE_HORAIRE_REEL if valeur == METHODE_RETENUE_HORAIRE_REEL else METHODE_RETENUE_TAUX_DE_BASE


def parametres_de_retenue(company: Mapping[str, Any] | None) -> dict[str, str]:
    """La clé de `parametres_paie`, posée seulement en « réelle »."""
    reglages = (company or {}).get("settings") if isinstance(company, Mapping) else None
    if methode_des_parametres(reglages if isinstance(reglages, Mapping) else None) == METHODE_RETENUE_HORAIRE_REEL:
        return {CLE_METHODE_RETENUE: METHODE_RETENUE_HORAIRE_REEL}
    return {}


def valider_methode_retenue_absence(valeur: Any) -> str | None:
    """None retire la clé (défaut : lissée)."""
    if valeur is None:
        return None
    if valeur not in VALEURS_METHODE_RETENUE:
        raise ValueError(
            "La retenue d'une absence est « Lissée » (taux_de_base) ou « Réelle » (horaire_reel)."
        )
    return str(valeur)
