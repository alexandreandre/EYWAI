"""Signalement d'amorçage des données variables (ADV, DSN nature 08), motifs 07 et 01.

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
au motif 07 (CCH-13, CCH-14).

Motif 01 : « Embauche effective de l'individu », émis « au moment de l'entrée
effective » (fiche 2117), avant la première DSN mensuelle. Il part aussi aux
organismes complémentaires : le contrat (40), les affiliations (70), les adhésions
qu'elles citent (15, CCH-13 de S20.G00.05.001), le lieu de travail (85) et
l'ancienneté au jour du signalement (86, obligatoire avec un bloc 15, CCH-12) s'y
ajoutent. Aucun montant. Il ne remplace pas la DPAE. Fonctions pures.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime

from app.modules.dsn_export.domain.contract_map import anciennete_entreprise
from app.modules.dsn_export.domain.evenements import dsn
from app.modules.dsn_export.domain.fctu import _blocs
from app.modules.dsn_export.domain.writer import ecrire_blocs, ecrire_envoi

NATURE_AMORCAGE = "08"
MOTIF_EMBAUCHE = "01"
MOTIF_CHANGEMENT_LOGICIEL = "07"

#: Rubriques permises au motif 07 : tableau des usages, colonne 08 (O, C ou F),
#: moins les blocs interdits par CCH-13 et CCH-14.
PERMISES_MOTIF_07 = frozenset(
    ["S10.G00.00.001", "S10.G00.00.002", "S10.G00.00.003", "S10.G00.00.004", "S10.G00.00.005", "S10.G00.00.006", "S10.G00.00.007", "S10.G00.00.008", "S10.G00.01.001", "S10.G00.01.002", "S10.G00.01.003", "S10.G00.01.004", "S10.G00.01.005", "S10.G00.01.006", "S10.G00.01.007", "S10.G00.01.008", "S10.G00.01.009", "S10.G00.01.010", "S10.G00.02.001", "S10.G00.02.002", "S10.G00.02.004", "S10.G00.02.005", "S10.G00.02.006", "S20.G00.05.001", "S20.G00.05.002", "S20.G00.05.003", "S20.G00.05.004", "S20.G00.05.006", "S20.G00.05.007", "S20.G00.05.009", "S20.G00.05.011", "S20.G00.05.012", "S20.G00.07.001", "S20.G00.07.002", "S20.G00.07.003", "S20.G00.07.004", "S21.G00.06.001", "S21.G00.06.002", "S21.G00.11.001", "S21.G00.11.002", "S21.G00.11.003", "S21.G00.11.004", "S21.G00.11.005", "S21.G00.11.006", "S21.G00.11.007", "S21.G00.30.001", "S21.G00.30.002", "S21.G00.30.003", "S21.G00.30.004", "S21.G00.30.005", "S21.G00.30.006", "S21.G00.30.007", "S21.G00.30.008", "S21.G00.30.009", "S21.G00.30.010", "S21.G00.30.011", "S21.G00.30.012", "S21.G00.30.013", "S21.G00.30.014", "S21.G00.30.015", "S21.G00.30.016", "S21.G00.30.017", "S21.G00.30.018", "S21.G00.30.019", "S21.G00.30.020", "S21.G00.30.022", "S21.G00.30.023", "S21.G00.30.024", "S21.G00.30.025", "S21.G00.30.029"]
)

_SIRET_D_AVANT = "S20.G00.05.012"


def _rubriques(bloc: str, *numeros: int) -> list[str]:
    return [f"S21.G00.{bloc}.{n:03d}" for n in numeros]


#: Rubriques permises au motif 01 : la même colonne 08, blocs du contrat compris.
#: Le SIRET d'avant (05.012) ne vaut que pour une mutation ou un changement de
#: logiciel (CCH-11).
PERMISES_MOTIF_01 = (PERMISES_MOTIF_07 - {_SIRET_D_AVANT}) | frozenset(
    _rubriques("15", 1, 2, 3, 5)
    + _rubriques("85", *range(1, 12))
    + _rubriques(
        "40", *range(1, 15), *range(16, 27), 35, 36, 37, 41, 42, 44, 45, 46,
        *range(52, 60), 66, 72, 73, 74, 77, 78, 80,
    )
    + _rubriques("70", 4, 5, 7, 8, 9, 10, 11, 13, 14, 15)
    + _rubriques("86", 1, 2, 3, 5)
)

#: Rubriques de l'individu et du contrat notées « O » en colonne 08 : sans l'une
#: d'elles, le signalement serait rejeté (CST-03).
OBLIGATOIRES_DE_L_INDIVIDU = tuple(_rubriques("30", 2, 4, 6, 13, 14, 15))
OBLIGATOIRES_DU_CONTRAT = tuple(
    _rubriques(
        "40", 1, 2, 3, 4, 6, 7, 8, 9, 11, 12, 13, 14, 16, 17, 18, 19, 20, 24, 26, 36, 37
    )
)

#: Département et pays de naissance : lus dans le numéro de sécurité sociale, la fiche
#: n'a pas de case pour eux.
_NAISSANCE = ("S21.G00.30.014", "S21.G00.30.015")

#: Ce qui se complète sur la fiche du salarié, en mots simples.
_EN_CLAIR = {
    "S21.G00.30.002": "nom",
    "S21.G00.30.004": "prénom",
    "S21.G00.30.006": "date de naissance",
    "S21.G00.40.001": "date de début du contrat",
    "S21.G00.40.004": "code PCS-ESE",
    "S21.G00.40.006": "emploi",
    "S21.G00.40.007": "type de contrat",
    "S21.G00.40.012": "durée du travail de l'entreprise",
    "S21.G00.40.013": "durée du travail du salarié",
    "S21.G00.40.017": "convention collective",
}


@dataclass(frozen=True)
class Amorcage:
    """Le signalement d'un salarié : qui, et ses blocs déjà filtrés."""

    nom: str
    prenom: str
    nir: str
    blocs: tuple


def _filtre(bloc: Mapping[str, str], permises: frozenset[str]) -> dict[str, str]:
    return {code: valeur for code, valeur in bloc.items() if code in permises}


def _numero_d_ordre(constitue_le: date, rang: int) -> str:
    """Un numéro par signalement (S20.G00.05.004) : deux signalements du même SIRET
    ne peuvent pas porter le même (cahier technique § 1.4.3.2)."""
    return f"{constitue_le:%y%m%d}{rang:04d}".lstrip("0")


def _numero_d_ordre_embauche(constitue_a: datetime, rang: int) -> str:
    """Quinze chiffres, le maximum, l'heure à la seconde comprise : des embauches se
    signalent au fil du mois, plusieurs fois le même jour, sans reprendre un numéro
    (ni ceux du motif 07, qui en ont dix)."""
    return f"{constitue_a:%y%m%d%H%M%S}{rang:03d}"


def _siret_lisible(siret: str) -> str:
    siret = (siret or "").replace(" ", "")
    if len(siret) != 14 or not siret.isdigit():
        raise ValueError("SIRET de l'établissement illisible : signalement impossible.")
    return siret


def _sans_contacts_en_trop(blocs: Iterable[dict[str, str]]) -> list[dict[str, str]]:
    """Un seul contact chez le déclaré (1,1 au signalement) : le premier déclaré."""
    gardes: list[dict[str, str]] = []
    contact_vu = False
    for bloc in blocs:
        if _tete(bloc) == "S20.G00.07":
            if contact_vu:
                continue
            contact_vu = True
        gardes.append(bloc)
    if not contact_vu:
        raise ValueError(
            "Aucun contact chez le déclaré (S20.G00.07) dans la DSN du mois : "
            "complétez les contacts des réglages DSN."
        )
    return gardes


def _tete(bloc: Mapping[str, str]) -> str:
    return next(iter(bloc))[:10]


def _amorcage(
    individu: Mapping[str, str], blocs: Iterable[Mapping[str, str]], permises: frozenset[str]
) -> Amorcage:
    filtres = [_filtre(bloc, permises) for bloc in blocs]
    return Amorcage(
        nom=individu.get("S21.G00.30.002", ""),
        prenom=individu.get("S21.G00.30.004", ""),
        nir=individu.get("S21.G00.30.001", ""),
        blocs=tuple(f for f in filtres if f),
    )


def _declaration(
    bloc: Mapping[str, str], motif: str, numero: str, constitue_le: date
) -> dict[str, str]:
    return {
        **bloc,
        "S20.G00.05.001": NATURE_AMORCAGE,
        "S20.G00.05.004": numero,
        "S20.G00.05.007": dsn(constitue_le),
        "S20.G00.05.011": motif,
    }


def amorcages_depuis_mensuelle(
    texte_mensuelle: str, *, siret: str, constitue_le: date
) -> list[Amorcage]:
    """Un signalement motif 07 par salarié de la DSN mensuelle."""
    siret = _siret_lisible(siret)
    communs: list[dict[str, str]] = []
    individus: list[dict[str, str]] = []
    for bloc in _blocs(texte_mensuelle):
        if _tete(bloc) == "S21.G00.30":
            individus.append(bloc)
        elif not individus:
            communs.append(bloc)
    if not individus:
        raise ValueError("Aucun salarié dans la DSN du mois : rien à signaler.")
    communs = _sans_contacts_en_trop(communs)
    sortie: list[Amorcage] = []
    for rang, individu in enumerate(individus, start=1):
        blocs = []
        for bloc in communs:
            if "S20.G00.05.001" in bloc:
                bloc = {
                    **_declaration(
                        bloc,
                        MOTIF_CHANGEMENT_LOGICIEL,
                        _numero_d_ordre(constitue_le, rang),
                        constitue_le,
                    ),
                    _SIRET_D_AVANT: siret,
                }
            blocs.append(bloc)
        sortie.append(_amorcage(individu, [*blocs, individu], PERMISES_MOTIF_07))
    return sortie


def amorcage_d_embauche(texte_mensuelle: str, *, constitue_a: datetime, rang: int) -> Amorcage:
    """Le signalement motif 01 du seul salarié de ce fichier au format mensuel."""
    blocs = [
        # Une affiliation qui ne cite aucune adhésion (70.013, « O ») serait refusée.
        b
        for b in _sans_contacts_en_trop(_blocs(texte_mensuelle))
        if _tete(b) != "S21.G00.70" or b.get("S21.G00.70.013")
    ]
    individus = [b for b in blocs if _tete(b) == "S21.G00.30"]
    contrats = [b for b in blocs if _tete(b) == "S21.G00.40"]
    if len(individus) != 1 or len(contrats) != 1:
        raise ValueError("Signalement d'embauche : un salarié et un contrat par signalement.")
    vides = [
        _EN_CLAIR.get(code, f"rubrique {code}")
        for bloc, codes in (
            (individus[0], OBLIGATOIRES_DE_L_INDIVIDU),
            (contrats[0], OBLIGATOIRES_DU_CONTRAT),
        )
        for code in codes
        if not bloc.get(code) and code not in _NAISSANCE
    ]
    raisons = [f"à compléter sur sa fiche : {', '.join(vides)}"] if vides else []
    if not all(individus[0].get(code) for code in _NAISSANCE):
        raisons.append(
            "son pays de naissance ne se lit pas dans son numéro de sécurité sociale : "
            "prévenez l'équipe Martine"
        )
    if raisons:
        raise ValueError(" ; ".join(raisons))
    constitue_le = constitue_a.date()
    adhesions = {b.get("S21.G00.70.013") for b in blocs if _tete(b) == "S21.G00.70"}
    if adhesions - {b.get("S21.G00.15.005") for b in blocs if _tete(b) == "S21.G00.15"}:
        # 70.013, CCH-11 : l'affiliation cite un contrat déclaré par l'établissement.
        raise ValueError(
            "son contrat de mutuelle ou de prévoyance n'est pas dans les réglages DSN de la société"
        )
    anciennete = anciennete_entreprise(contrats[0]["S21.G00.40.001"], dsn(constitue_le))
    if anciennete is None:
        raise ValueError("date de début du contrat illisible ou après le jour du signalement")
    gardes: list[dict[str, str]] = []
    for bloc in blocs:
        tete = _tete(bloc)
        if tete == "S21.G00.15" and bloc.get("S21.G00.15.005") not in adhesions:
            continue
        if tete == "S20.G00.05":
            bloc = _declaration(
                bloc, MOTIF_EMBAUCHE, _numero_d_ordre_embauche(constitue_a, rang), constitue_le
            )
        elif tete == "S21.G00.86":
            # La mensuelle la compte à la fin du mois ; ici, au jour du signalement.
            unite, valeur = anciennete
            bloc = {**bloc, "S21.G00.86.002": unite, "S21.G00.86.003": valeur}
        gardes.append(bloc)
    return _amorcage(individus[0], gardes, PERMISES_MOTIF_01)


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
