"""Les avertissements de la construction de la DSN, pour l'aperçu.

La construction parle par NIR, une phrase par salarié. L'aperçu se lit : le nom
à la place du NIR, et une seule ligne quand la même phrase vaut pour plusieurs
salariés. Fonctions pures.
"""

from __future__ import annotations

import re
from typing import Dict, Iterable, List, Mapping

#: Début des phrases que le contrôle de la fiche dit déjà, salarié par salarié.
DEJA_DIT_PAR_LA_FICHE = (
    "Taux PAS de type 01 sans identifiant",
    "Salarié exclu de la DSN (brut ≤ 0)",
    "Niveau de diplôme préparé (S21.G00.30.025) manquant",
    "Code PCS-ESE (S21.G00.40.004) manquant",
)

_NIR = re.compile(r"(?P<avant>\b(?:pour le|du|par le|le) )?NIR[ =](?P<nir>[0-9][0-9AB]{5,14})")
_PLACE = "\x00"
_PREPOSITIONS = {"pour le ": "pour ", "du ": "de ", "par le ": "par le numéro de sécurité sociale de ", "le ": ""}


def avis_lisibles(avis: Iterable[str], noms: Mapping[str, str]) -> List[str]:
    """Une ligne par sujet, avec les noms ; l'ordre d'apparition est gardé.

    ``noms`` : NIR sur 13 caractères → « Prénom Nom ». Un NIR inconnu reste écrit.
    """
    concernes: Dict[str, List[str]] = {}
    for texte in avis:
        if texte.startswith(DEJA_DIT_PAR_LA_FICHE):
            continue
        trouve = _NIR.search(texte)
        if not trouve:
            concernes.setdefault(texte, [])
            continue
        nir = trouve.group("nir")
        nom = noms.get(nir[:13])
        avant = trouve.group("avant") or ""
        if nom is None:
            modele, nom = texte[: trouve.start("nir")] + _PLACE + texte[trouve.end() :], nir
        else:
            modele = texte[: trouve.start()] + _PREPOSITIONS.get(avant, "") + _PLACE + texte[trouve.end() :]
        salaries = concernes.setdefault(modele, [])
        if nom not in salaries:
            salaries.append(nom)
    return [modele.replace(_PLACE, ", ".join(salaries)) for modele, salaries in concernes.items()]
