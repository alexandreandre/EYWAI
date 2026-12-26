"""Préparer une DSN pour l'environnement de test de net-entreprises.

Le compte de test a son propre SIRET, qui n'est celui d'aucune société de Martine.
Une DSN déposée avec ce compte porte donc ce SIRET à la place de celui de la
société, sinon le serveur refuse le déclarant pour ce SIRET. Seules les rubriques
d'identification changent : SIREN et NIC de l'émetteur, de l'entreprise et de
l'établissement, et toute rubrique dont la valeur est le SIRET entier de la société.
Le nombre de rubriques (S90) ne bouge pas.

Le fichier doit être un fichier d'essai (S10.G00.00.005 = 01) : sinon il est refusé.
"""

from __future__ import annotations

import re

# Même encodage que l'écriture du fichier (`dsn_export.domain.writer.DSN_ENCODING`) :
# relire et réécrire sans rien perdre.
ENCODAGE_DSN = "iso-8859-15"
RUBRIQUE_ESSAI = "S10.G00.00.005"
RUBRIQUES_SIREN = ("S10.G00.01.001", "S21.G00.06.001")
RUBRIQUES_NIC = ("S10.G00.01.002", "S21.G00.06.002", "S21.G00.11.001")

_LIGNE = re.compile(r"^(S\d{2}\.G\d{2}\.\d{2}\.\d{3}),'(.*)'\s*$")


class DsnPasDEssai(ValueError):
    """Le fichier n'est pas marqué « fichier d'essai »."""


def _siret_valide(siret: str) -> bool:
    return len(siret) == 14 and siret.isdigit()


def est_fichier_d_essai(contenu: bytes) -> bool:
    texte = contenu.decode(ENCODAGE_DSN, errors="replace")
    for ligne in texte.splitlines():
        trouve = _LIGNE.match(ligne.strip())
        if trouve and trouve.group(1) == RUBRIQUE_ESSAI:
            return trouve.group(2) == "01"
    return False


def sous_le_siret_de_test(
    contenu: bytes, siret_societe: str, siret_de_test: str
) -> tuple[bytes, int]:
    """Rend (fichier réécrit, nombre de rubriques changées).

    Refuse un fichier qui n'est pas d'essai. Sans SIRET de société lisible, ou si
    les deux SIRET sont égaux, le fichier ressort tel quel.
    """
    if not est_fichier_d_essai(contenu):
        raise DsnPasDEssai(
            "Ce fichier n'est pas un fichier d'essai (S10.G00.00.005 doit valoir 01) : "
            "il ne part pas, même vers l'environnement de test."
        )
    siret_societe = (siret_societe or "").replace(" ", "")
    siret_de_test = (siret_de_test or "").replace(" ", "")
    if not _siret_valide(siret_de_test):
        raise ValueError("SIRET du compte de test illisible.")
    if not _siret_valide(siret_societe) or siret_societe == siret_de_test:
        return contenu, 0

    siren_s, nic_s = siret_societe[:9], siret_societe[9:]
    siren_t, nic_t = siret_de_test[:9], siret_de_test[9:]
    texte = contenu.decode(ENCODAGE_DSN)
    fin = "\r\n" if "\r\n" in texte else "\n"
    lignes = texte.split(fin)
    changees = 0
    for i, ligne in enumerate(lignes):
        trouve = _LIGNE.match(ligne)
        if not trouve:
            continue
        rubrique, valeur = trouve.group(1), trouve.group(2)
        nouvelle = valeur
        if valeur == siret_societe:
            nouvelle = siret_de_test
        elif rubrique in RUBRIQUES_SIREN and valeur == siren_s:
            nouvelle = siren_t
        elif rubrique in RUBRIQUES_NIC and valeur == nic_s:
            nouvelle = nic_t
        if nouvelle != valeur:
            lignes[i] = f"{rubrique},'{nouvelle}'"
            changees += 1
    return fin.join(lignes).encode(ENCODAGE_DSN), changees
