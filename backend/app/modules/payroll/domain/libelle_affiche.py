"""Ce qu'on montre au salarié et à la RH, quand la fiche porte un libellé de travail.

- Prévoyance reprise d'un import : « Prévoyance (import DSN) », « Prévoyance META TU1
  (import bulletin mai) ». L'origine de la ligne ne regarde que la reprise (retour du
  02/12/2026 : « apparaît tel quel sur le bulletin »). On l'ôte à l'affichage seulement :
  la fiche, les corrections et la DSN gardent le libellé d'origine.
- Mutuelle reprise d'une DSN : la formule ne porte que sa population (« Non-cadre »,
  « Non-cadre · 118.76 € / 51.48 € »). Le bulletin dit « Mutuelle non-cadre ».
- Classe de la métallurgie écrite par Silae : « Groupe,D,Classe,8, » (retour de
  l'expert-comptable, 04/12/2026). Un apprenti sans classe y est « Groupe,,Classe,, ».
"""

from __future__ import annotations

import re
from typing import Any

from app.modules.collective_agreements.domain.classification import lire_niveau_metallurgie

_ORIGINE_IMPORT = re.compile(r"\s*\((?:import (?:DSN|bulletin)[^)]*|Quadra)\)", re.IGNORECASE)
_MUTUELLE_SANS_NOM = re.compile(r"^\s*((?:non-)?cadre)(?:\s*·.*)?$", re.IGNORECASE)
_FORMAT_SILAE = re.compile(r"^\s*groupe\s*,.*,\s*classe\s*,", re.IGNORECASE)


def libelle_sans_origine(libelle: Any) -> str:
    """Le libellé d'une ligne, sans « (import DSN) », « (import bulletin …) » ni « (Quadra) »."""
    texte = _ORIGINE_IMPORT.sub("", str(libelle or ""))
    sans_nom = _MUTUELLE_SANS_NOM.match(texte)
    return f"Mutuelle {sans_nom.group(1).lower()}" if sans_nom else texte


def classification_lisible(valeur: Any) -> str:
    """« Groupe,D,Classe,8, » devient « Groupe D - Classe 8 » ; tout autre texte reste tel quel."""
    texte = str(valeur or "")
    if not _FORMAT_SILAE.match(texte):
        return texte
    lu = lire_niveau_metallurgie(texte)
    if lu is None:
        return ""
    classe, groupe = lu
    return f"Groupe {groupe} - Classe {classe}"


__all__ = ["classification_lisible", "libelle_sans_origine"]
