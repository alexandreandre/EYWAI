"""Signalement d'amorçage des données variables (ADV, DSN nature 08), motif 07.

Motif 07 : « Changement de tiers déclarant ou changement de logiciel
déclaratif ». Le jour où Martine prend la suite du logiciel d'avant, un
signalement par salarié rend son dernier taux PAS (compte rendu DGFiP de type 94,
« J+5 au maximum ») et les références de son dernier contrat déclaré (type 114),
pour chaîner les DSN suivantes. Il ne part pas aux organismes complémentaires.

Sources : fiche net-entreprises 2117 ; cahier technique DSN 2026.1,
S20.G00.05.011 (CCH-11 à 14), S20.G00.05.012 (CCH-11), S20.G00.05.001 (CCH-11,
CST-11) et tableau des usages, colonne 08. Vérifié le 03/11/2026
(`data/_sources/net-entreprises/sadv-pas-verifie-2026-11-03.md`), relu le 26/12.

Contenu : les données identifiantes de la DSN mensuelle du mois (comme le FCTU,
sinon le signalement n'aboutit pas), limitées aux rubriques permises du motif :
envoi, déclaration, contact, entreprise, établissement, individu. Contrat (40),
ancienneté (86), adhésion prévoyance (15) et lieu de travail (85) sont interdits
au motif 07 (CCH-13, CCH-14). Fonctions pures.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from app.modules.dsn_export.domain.evenements import dsn
from app.modules.dsn_export.domain.fctu import _blocs
from app.modules.dsn_export.domain.writer import ecrire_blocs, ecrire_envoi

NATURE_AMORCAGE = "08"
MOTIF_CHANGEMENT_LOGICIEL = "07"

#: Rubriques permises au motif 07 : tableau des usages, colonne 08 (O, C ou F),
#: moins les blocs interdits par CCH-13 et CCH-14.
PERMISES_MOTIF_07 = frozenset(
    ["S10.G00.00.001", "S10.G00.00.002", "S10.G00.00.003", "S10.G00.00.004", "S10.G00.00.005", "S10.G00.00.006", "S10.G00.00.007", "S10.G00.00.008", "S10.G00.01.001", "S10.G00.01.002", "S10.G00.01.003", "S10.G00.01.004", "S10.G00.01.005", "S10.G00.01.006", "S10.G00.01.007", "S10.G00.01.008", "S10.G00.01.009", "S10.G00.01.010", "S10.G00.02.001", "S10.G00.02.002", "S10.G00.02.004", "S10.G00.02.005", "S10.G00.02.006", "S20.G00.05.001", "S20.G00.05.002", "S20.G00.05.003", "S20.G00.05.004", "S20.G00.05.006", "S20.G00.05.007", "S20.G00.05.009", "S20.G00.05.011", "S20.G00.05.012", "S20.G00.07.001", "S20.G00.07.002", "S20.G00.07.003", "S20.G00.07.004", "S21.G00.06.001", "S21.G00.06.002", "S21.G00.11.001", "S21.G00.11.002", "S21.G00.11.003", "S21.G00.11.004", "S21.G00.11.005", "S21.G00.11.006", "S21.G00.11.007", "S21.G00.30.001", "S21.G00.30.002", "S21.G00.30.003", "S21.G00.30.004", "S21.G00.30.005", "S21.G00.30.006", "S21.G00.30.007", "S21.G00.30.008", "S21.G00.30.009", "S21.G00.30.010", "S21.G00.30.011", "S21.G00.30.012", "S21.G00.30.013", "S21.G00.30.014", "S21.G00.30.015", "S21.G00.30.016", "S21.G00.30.017", "S21.G00.30.018", "S21.G00.30.019", "S21.G00.30.020", "S21.G00.30.022", "S21.G00.30.023", "S21.G00.30.024", "S21.G00.30.025", "S21.G00.30.029"]
)

_BLOCS_GARDES = ("S10.G00.00", "S10.G00.01", "S10.G00.02", "S20.G00.05", "S20.G00.07",
                 "S21.G00.06", "S21.G00.11", "S21.G00.30")


@dataclass(frozen=True)
class Amorcage:
    """Le signalement d'un salarié : qui, et ses blocs déjà filtrés."""

    nom: str
    prenom: str
    nir: str
    blocs: tuple


def _filtre(bloc: Mapping[str, str]) -> dict[str, str]:
    return {code: valeur for code, valeur in bloc.items() if code in PERMISES_MOTIF_07}


def _numero_d_ordre(constitue_le: date, rang: int) -> str:
    """Un numéro par signalement (S20.G00.05.004) : deux signalements du même SIRET
    ne peuvent pas porter le même (cahier technique § 1.4.3.2)."""
    return f"{constitue_le:%y%m%d}{rang:04d}".lstrip("0")


def amorcages_depuis_mensuelle(
    texte_mensuelle: str, *, siret: str, constitue_le: date
) -> list[Amorcage]:
    """Un signalement motif 07 par salarié de la DSN mensuelle."""
    siret = (siret or "").replace(" ", "")
    if len(siret) != 14 or not siret.isdigit():
        raise ValueError("SIRET de l'établissement illisible : signalement impossible.")
    communs: list[dict[str, str]] = []
    contact_vu = False
    individus: list[dict[str, str]] = []
    for bloc in _blocs(texte_mensuelle):
        tete = next(iter(bloc))[:10]
        if tete == "S21.G00.30":
            individus.append(bloc)
            continue
        if individus or tete not in _BLOCS_GARDES:
            continue
        if tete == "S20.G00.07":
            # Un seul contact suffit (1,1 au signalement ; le premier déclaré).
            if contact_vu:
                continue
            contact_vu = True
        communs.append(bloc)
    if not individus:
        raise ValueError("Aucun salarié dans la DSN du mois : rien à signaler.")
    if not contact_vu:
        raise ValueError(
            "Aucun contact chez le déclaré (S20.G00.07) dans la DSN du mois : "
            "complétez les contacts des réglages DSN."
        )
    sortie: list[Amorcage] = []
    for rang, individu in enumerate(individus, start=1):
        blocs: list[dict[str, str]] = []
        for bloc in communs:
            if "S20.G00.05.001" in bloc:
                bloc = {
                    **bloc,
                    "S20.G00.05.001": NATURE_AMORCAGE,
                    "S20.G00.05.004": _numero_d_ordre(constitue_le, rang),
                    "S20.G00.05.007": dsn(constitue_le),
                    "S20.G00.05.011": MOTIF_CHANGEMENT_LOGICIEL,
                    "S20.G00.05.012": siret,
                }
            filtre = _filtre(bloc)
            if filtre:
                blocs.append(filtre)
        blocs.append(_filtre(individu))
        sortie.append(
            Amorcage(
                nom=individu.get("S21.G00.30.002", ""),
                prenom=individu.get("S21.G00.30.004", ""),
                nir=individu.get("S21.G00.30.001", ""),
                blocs=tuple(blocs),
            )
        )
    return sortie


def fichier_d_un_salarie(amorcage: Amorcage) -> str:
    """Un envoi, une déclaration : la forme du dépôt par l'API."""
    return ecrire_blocs(list(amorcage.blocs))


def fichier_de_tous(amorcages: list[Amorcage]) -> str:
    """Un envoi qui porte tous les signalements : la forme du dépôt de fichier."""
    if not amorcages:
        raise ValueError("Aucun signalement à écrire.")
    envoi = [b for b in amorcages[0].blocs if next(iter(b)).startswith("S10")]
    declarations = [
        [b for b in a.blocs if not next(iter(b)).startswith("S10")] for a in amorcages
    ]
    return ecrire_envoi(envoi, declarations)
