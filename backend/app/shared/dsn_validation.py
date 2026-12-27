"""Validation NIR / SIRET partagée (export DSN et import DSN)."""

from __future__ import annotations

import re
from typing import Optional, Tuple


def _clean_digits(value: Optional[str]) -> str:
    if not value:
        return ""
    return value.replace(" ", "").replace("-", "").replace(".", "")


def _corse_en_chiffres(nir: str) -> str:
    """Le département 2A ou 2B d'un NIR, en chiffres comme dans le calcul de sa clé."""
    departement = {"2A": "19", "2B": "18"}.get(nir[5:7].upper())
    return f"{nir[:5]}{departement}{nir[7:]}" if departement else nir


def validate_nir(nir: Optional[str]) -> Tuple[bool, Optional[str]]:
    """Valide un NIR complet (15 chiffres avec clé).

    Clé officielle : ``97 - (int(NIR_13) % 97)``, 2A et 2B (Corse) comptés 19 et 18.
    """
    if not nir:
        return False, "NIR manquant"
    nir_clean = _corse_en_chiffres(_clean_digits(nir))
    if len(nir_clean) != 15:
        return (
            False,
            f"NIR invalide : doit contenir 15 chiffres (actuellement {len(nir_clean)})",
        )
    if not nir_clean.isdigit():
        return False, "NIR invalide : doit contenir uniquement des chiffres"
    try:
        body = nir_clean[:13]
        key = int(nir_clean[13:15])
        calculated_key = 97 - (int(body) % 97)
        if calculated_key != key:
            return False, "NIR invalide : clé de contrôle incorrecte"
        return True, None
    except (ValueError, IndexError):
        return False, "NIR invalide : format incorrect"


def validate_nir_dsn(nir: Optional[str]) -> Tuple[bool, Optional[str]]:
    """
    Valide un NIR tel que déclaré en DSN (13 chiffres sans clé, ou 15 avec clé).
    La DSN ne déclare en général que les 13 premiers chiffres (S21.G00.30.001).
    """
    if not nir:
        return False, "NIR manquant"
    nir_clean = _corse_en_chiffres(_clean_digits(nir))
    if not nir_clean.isdigit():
        return False, "NIR invalide : doit contenir uniquement des chiffres"
    if len(nir_clean) == 15:
        return validate_nir(nir_clean)
    if len(nir_clean) == 13:
        if nir_clean[0] not in ("1", "2"):
            return False, "NIR invalide : doit commencer par 1 ou 2"
        return True, None
    return (
        False,
        f"NIR invalide : attendu 13 ou 15 chiffres (actuellement {len(nir_clean)})",
    )


#: Les 13 caractères que la DSN déclare (S21.G00.30.001) : sexe, année, mois, département
#: (2A/2B compris), commune, rang. Même règle que l'avertissement de la fiche (lib/nir.ts).
_NIR_13 = re.compile(r"^[1-8][0-9]{4}(?:[0-9]{2}|2[AB])[0-9]{6}$")


def anomalie_nir_dsn(nir: str | None) -> str | None:
    """Ce qui empêche le NIR de la fiche de donner les 13 caractères de la DSN, sinon None.

    La DSN ne déclare que les 13 premiers caractères : une clé fausse ou absente ne la
    gêne pas (la fiche l'avertit, sans bloquer, depuis le 04/12/2026). Un NIR incomplet,
    lui, partirait tel quel dans S21.G00.30.001.
    """
    propre = _clean_digits(nir).upper()
    ou = "à corriger sur la fiche du salarié, champ NIR"
    if not propre:
        return "NIR manquant (S21.G00.30.001, rubrique obligatoire) : à saisir sur la fiche du salarié, champ NIR"
    if not 13 <= len(propre) <= 15 or not _NIR_13.match(propre[:13]):
        return (
            f"NIR incomplet ou non conforme ({len(propre)} caractères ; la DSN en déclare 13 : "
            f"chiffres, 2A ou 2B pour la Corse, puis la clé facultative) : {ou}"
        )
    return None


def normalize_nir_for_storage(nir: Optional[str]) -> str:
    """Normalise pour stockage (13 chiffres DSN conservés tels quels)."""
    return _clean_digits(nir)


def build_siret_from_siren_nic(siren: Optional[str], nic: Optional[str]) -> str:
    siren_clean = _clean_digits(siren)
    nic_clean = _clean_digits(nic)
    if len(siren_clean) == 9 and nic_clean:
        return siren_clean + nic_clean.zfill(5)[:5]
    return ""


def validate_siret(siret: Optional[str]) -> Tuple[bool, Optional[str]]:
    if not siret:
        return False, "SIRET manquant"
    siret_clean = siret.replace(" ", "").replace("-", "")
    if len(siret_clean) != 14:
        return (
            False,
            f"SIRET invalide : doit contenir 14 chiffres (actuellement {len(siret_clean)})",
        )
    if not siret_clean.isdigit():
        return False, "SIRET invalide : doit contenir uniquement des chiffres"

    def luhn_check(number: str) -> bool:
        digits = [int(d) for d in number]
        checksum = sum(
            d if i % 2 == 0 else (d * 2 if d < 5 else d * 2 - 9)
            for i, d in enumerate(reversed(digits))
        )
        return checksum % 10 == 0

    if not luhn_check(siret_clean):
        return False, "SIRET invalide : clé de contrôle incorrecte"
    return True, None


def validate_siren(siren: Optional[str]) -> Tuple[bool, Optional[str]]:
    if not siren:
        return False, "SIREN manquant"
    siren_clean = siren.replace(" ", "").replace("-", "")
    if len(siren_clean) != 9:
        return False, f"SIREN invalide : doit contenir 9 chiffres (actuellement {len(siren_clean)})"
    if not siren_clean.isdigit():
        return False, "SIREN invalide : doit contenir uniquement des chiffres"
    return True, None
