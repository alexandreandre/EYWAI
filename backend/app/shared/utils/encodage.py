"""Décoder un fichier importé : l'UTF-8 d'abord, l'encodage d'origine seulement s'il échoue.

Le 04/12/2026, la DSN de Silae (UTF-8) importée dans la copie de test de Murillon a donné
« MatÃ©o » et « OpÃ©rateur Polyvalent » : l'import essayait l'ISO-8859-15 en premier, qui
accepte tous les octets (corrigé dans `decode_dsn_bytes`, parser DSN, 04a3a5796). Les autres
imports avaient le défaut inverse : un CSV d'Excel en Windows-1252, lu en UTF-8 avec
remplacement, perdait ses accents (« Op�rateur »).

Règle : l'UTF-8 (avec ou sans BOM) est essayé strictement ; s'il échoue, le texte est
lu une seule fois dans l'encodage de repli. Un fichier UTF-8 valide n'est jamais relu
en Latin-1 (pas de double décodage), et un fichier Latin-1 accentué n'est presque jamais
un UTF-8 valide (« é » seul = 0xE9, qui annonce une suite que l'octet ASCII suivant
n'est pas).

`reparer_double_encodage` sert à réparer les valeurs déjà enregistrées.
"""

from __future__ import annotations

#: Repli des fichiers bureautiques français (CSV d'Excel sous Windows).
REPLI_BUREAUTIQUE = "cp1252"


def decoder_texte(contenu: bytes, repli: str = REPLI_BUREAUTIQUE) -> str:
    """Le texte d'un fichier : UTF-8 si possible, sinon `repli` (un seul décodage)."""
    try:
        return contenu.decode("utf-8-sig")
    except UnicodeDecodeError:
        return contenu.decode(repli, errors="replace")


def reparer_double_encodage(texte: str) -> str | None:
    """Le texte réparé s'il porte la trace d'un UTF-8 lu en Latin-1 (« MatÃ©o » → « Matéo »),
    sinon None. Ne répare que si la réparation est exacte : ré-encoder puis décoder en UTF-8
    strict doit réussir. Latin-1 d'abord ; ISO-8859-15 ensuite, l'encodage qu'employait
    l'import DSN fautif : il diffère du Latin-1 sur 8 octets, dont 0xA8, second octet de
    « è » (« Ã¨ » en Latin-1, « Ãš » en ISO-8859-15, vu dans une adresse le 04/12/2026)."""
    if not texte or ("Ã" not in texte and "Â" not in texte):
        return None
    for encodage in ("latin-1", "iso-8859-15"):
        try:
            repare = texte.encode(encodage).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
        return repare if repare != texte else None
    return None
