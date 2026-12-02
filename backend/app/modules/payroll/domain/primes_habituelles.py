"""Les primes que l'ancien logiciel versait chaque mois.

Martine ne calcule pas ces primes (présence, assiduité, poste…) : la RH les saisit,
sauf quand une règle automatique de la société les prépare à chaque bulletin. Après la
bascule, rien ne dit que la saisie est à faire : Martine rappelle celles versées les
deux derniers mois repris. Module pur.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

_PRIME = re.compile(r"\bprime\b|\bgratification\b|\bbonus\b|\bastreinte\b", re.IGNORECASE)
_CALCULEE_PAR_MARTINE = re.compile(r"anciennet", re.IGNORECASE)
_MOTS_VIDES = frozenset(
    {"prime", "primes", "de", "du", "des", "la", "le", "les", "d", "l", "soumises"}
    # « Prime à la pièce » et « Indemnité à la journée » n'ont rien en commun.
    | {"a", "au", "aux", "en", "et", "sur", "par", "pour"}
)

#: Une même prime, deux noms d'un logiciel à l'autre. Courte et explicite : chaque paire
#: vient d'un cas vu en base. LEWIS : « Prime de présence » dans l'ancien logiciel,
#: « Prime d'assiduité » dans Martine (26 rappels à tort en octobre 2026).
SYNONYMES: tuple[tuple[str, str], ...] = (("presence", "assiduite"),)


@dataclass(frozen=True)
class PrimeHabituelle:
    libelle: str
    montant: float


def _sans_accent(texte: str) -> str:
    return unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()


def _mots(libelle: str) -> frozenset[str]:
    return frozenset(m for m in re.findall(r"[a-z0-9]+", _sans_accent(libelle)) if m not in _MOTS_VIDES)


def _gain(ligne: Mapping[str, Any]) -> float:
    try:
        return float(ligne.get("gain") or 0)
    except (TypeError, ValueError):
        return 0.0


def _lignes(payslip_data: Mapping[str, Any] | None) -> Iterable[Mapping[str, Any]]:
    valeur = (payslip_data or {}).get("calcul_du_brut")
    return [l for l in valeur if isinstance(l, Mapping)] if isinstance(valeur, list) else []


def _primes(payslip_data: Mapping[str, Any] | None) -> dict[frozenset[str], PrimeHabituelle]:
    primes: dict[frozenset[str], PrimeHabituelle] = {}
    for ligne in _lignes(payslip_data):
        libelle = str(ligne.get("libelle") or "").strip()
        if _gain(ligne) > 0 and _PRIME.search(libelle) and not _CALCULEE_PAR_MARTINE.search(libelle):
            primes[_mots(libelle)] = PrimeHabituelle(libelle, _gain(ligne))
    return primes


def primes_habituelles(
    dernier: Mapping[str, Any] | None, avant_dernier: Mapping[str, Any] | None
) -> list[PrimeHabituelle]:
    """Les primes du dernier bulletin repris déjà présentes le mois d'avant."""
    d_avant = _primes(avant_dernier)
    return [prime for mots, prime in _primes(dernier).items() if mots in d_avant]


def synonymes_surs(
    noms_anciens: Iterable[str], noms_martine: Iterable[str]
) -> dict[str, frozenset[str]]:
    """Les synonymes qui valent pour une société : mot de l'ancien logiciel -> mots de Martine.

    Jamais quand la société a les deux primes. Mont Blanc verse une prime de présence ET
    une prime d'assiduité, dans l'ancien logiciel comme dans ses règles : saisir l'une ne
    dit rien de l'autre. Un synonyme ne vaut donc que si l'ancien logiciel n'emploie pas
    déjà le mot de Martine, ni Martine celui de l'ancien logiciel. Dans les deux sens.

    `noms_anciens` : les lignes des bulletins repris ; `noms_martine` : les règles de la
    société. Jamais les saisies du mois : une « Régul. prime de présence » tapée pour un
    salarié ne dit pas que la société a deux primes.
    """
    anciens = frozenset().union(*map(_mots, noms_anciens))
    martine = frozenset().union(*map(_mots, noms_martine))
    surs: dict[str, frozenset[str]] = {}
    for a, b in SYNONYMES:
        for ancien, nouveau in ((a, b), (b, a)):
            if nouveau not in anciens and ancien not in martine:
                surs[ancien] = surs.get(ancien, frozenset()) | {nouveau}
    return surs


def deja_saisie(
    libelle: str,
    saisies: Iterable[str],
    synonymes: Mapping[str, frozenset[str]] | None = None,
) -> bool:
    """Une variable du mois, ou une règle automatique, porte déjà cette prime (mêmes
    mots, sans « prime de »).

    `synonymes` : ceux de `synonymes_surs` pour la société ; sans eux, mots communs seuls.
    """
    mots = _mots(libelle)
    mots = mots.union(*((synonymes or {}).get(m, frozenset()) for m in mots))
    return any(mots & _mots(nom) for nom in saisies)


def message_regle_a_verifier(
    prime: PrimeHabituelle, libelle_mois: str, regle: str, restriction: str
) -> str:
    """Une règle automatique porte cette prime mais ne paie que certains postes ou
    jours : rien ne dit qu'elle couvre ce salarié comme l'ancien logiciel."""
    montant = f"{prime.montant:.2f}".replace(".", ",")
    return (
        f"L'ancien logiciel versait « {prime.libelle} » chaque mois ({montant} € en "
        f"{libelle_mois}) ; la règle automatique « {regle} » de Martine {restriction} : "
        "vérifiez qu'elle couvre ce salarié."
    )


def message_prime(prime: PrimeHabituelle, libelle_mois: str) -> str:
    montant = f"{prime.montant:.2f}".replace(".", ",")
    return (
        f"« {prime.libelle} » versée chaque mois par l'ancien logiciel "
        f"({montant} € en {libelle_mois}) et rien de saisi ce mois-ci. "
        "Saisissez-la dans Primes si elle continue : Martine ne la calcule pas."
    )
