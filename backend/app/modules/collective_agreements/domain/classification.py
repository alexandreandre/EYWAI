"""Normalisation des classifications conventionnelles issues de la DSN."""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

from app.modules.collective_agreements.rules.constants import SMH_NATIONAL_IDCC

# Niveau DSN métallurgie (S21.G00.40.041), trois écritures selon le logiciel :
# - Quadra : "<classe 1-18> <groupe A-I>", ex. "2 A", "11 F", ou classe seule "7" ;
# - Silae : "Groupe,<groupe>,Classe,<classe>,", ex. "Groupe,D,Classe,8," (mail de
#   l'expert-comptable du 03/12/2026 : non lu jusque-là, pas de prime d'ancienneté) ;
# - la désignation de la convention (art. 62.1) : la lettre puis le numéro, "D8".
# Un coefficient de position (3 chiffres, ex. "710") ne doit PAS être lu comme une classe.
_METALLURGIE_NIVEAU_RE = re.compile(
    r"^\s*(?:"
    r"(?P<classe>\d{1,2})(?:\s+(?P<groupe>[A-I]))?"
    r"|groupe\s*,\s*(?P<groupe_silae>[A-I])\s*,\s*classe\s*,\s*(?P<classe_silae>\d{1,2})\s*,?"
    r"|(?P<groupe_cc>[A-I])\s*(?P<classe_cc>\d{1,2})"
    r")\s*$",
    re.IGNORECASE,
)

#: Les groupes d'emplois, deux classes chacun (CCN du 07/02/2022, art. 62.1) : A = 1-2 … I = 17-18.
GROUPES_METALLURGIE = "ABCDEFGHI"


def groupe_de_la_classe(classe: int) -> str:
    """La lettre du groupe d'une classe d'emplois de la métallurgie (art. 62.1), ou « »."""
    return GROUPES_METALLURGIE[(classe - 1) // 2] if 1 <= classe <= 18 else ""


def lire_niveau_metallurgie(niveau: Any) -> tuple[int, str] | None:
    """(classe 1-18, groupe ou « ») du niveau DSN de la métallurgie, ou None s'il n'est pas lisible.

    Le groupe est celui écrit dans le niveau, tel quel : la classe seule (« 7 ») n'en a pas.
    """
    match = _METALLURGIE_NIVEAU_RE.match(str(niveau or ""))
    if not match:
        return None
    classe_txt = match.group("classe") or match.group("classe_silae") or match.group("classe_cc")
    classe = int(classe_txt)
    if not 1 <= classe <= 18:
        return None
    groupe = match.group("groupe") or match.group("groupe_silae") or match.group("groupe_cc") or ""
    return classe, groupe.upper()


def _is_plasturgie(idcc: Any) -> bool:
    value = str(idcc or "").strip()
    return value.zfill(4) == "0292"


def _is_smh_national(idcc: Any) -> bool:
    value = str(idcc or "").strip()
    if not value:
        return False
    if value in SMH_NATIONAL_IDCC:
        return True
    stripped = value.lstrip("0") or "0"
    return stripped in {x.lstrip("0") for x in SMH_NATIONAL_IDCC}


def _normalize_metallurgie(classification: dict[str, Any]) -> dict[str, Any]:
    """Expose la classe d'emploi (1-18) à partir du niveau DSN (« 8 D » ou « Groupe,D,Classe,8, »).

    La grille SMH métallurgie est indexée par classe d'emploi, pas par le
    coefficient de position. Sans `classe_emploi`, le contrôle du minimum
    conventionnel ne peut pas résoudre la ligne de grille.
    """
    lu = lire_niveau_metallurgie(classification.get("niveau_dsn"))
    if lu is None:
        return classification
    classe, groupe = lu
    classification.setdefault("classe_emploi", classe)
    classification.setdefault("classe", classe)
    if groupe:
        classification.setdefault("groupe", groupe)
    return classification


def normalize_classification_for_payroll(value: Any) -> dict[str, Any]:
    """Enrichit la classification DSN pour le contrôle des minima conventionnels.

    - Plasturgie (0292) : le niveau DSN numérique EST le coefficient officiel.
    - Métallurgie (SMH national, 3248) : le niveau DSN "classe groupe" fournit la
      classe d'emploi (1-18) indexant la grille SMH.
    """
    if not isinstance(value, dict):
        return {}
    classification = deepcopy(value)

    if _is_smh_national(classification.get("idcc")):
        return _normalize_metallurgie(classification)

    if not _is_plasturgie(classification.get("idcc")):
        return classification

    niveau_dsn = classification.get("niveau_dsn")
    try:
        coefficient = float(niveau_dsn)
    except (TypeError, ValueError):
        return classification
    if coefficient <= 0:
        return classification

    classification["coefficient"] = (
        int(coefficient) if coefficient.is_integer() else coefficient
    )
    return classification


__all__ = [
    "groupe_de_la_classe",
    "lire_niveau_metallurgie",
    "normalize_classification_for_payroll",
]
