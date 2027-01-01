"""Traduction des cotisations du bulletin MARTINE en blocs DSN 78 / 81.

Un bulletin de paie et une DSN ne découpent pas les cotisations de la même
façon. Le bulletin porte une ligne par rubrique, avec sa part salariale et sa
part patronale côte à côte. La DSN porte une ligne par **code de cotisation**,
rattachée à une **base assujettie**, dont le montant est la somme des deux
parts et le taux leur cumul.

Trois écarts structurels en découlent, tous vérifiés sur les DSN réellement
déposées par le cabinet (`data/_dsn_conformance/*/*/reference.dsn`) :

1. **Une rubrique de bulletin peut donner deux codes DSN.** La maladie à 13 %
   (12,93 % en 2027) se déclare en `075` à 7 % (6,93 %) plus `907` à 6 % ; les allocations familiales à
   5,25 % en `074` à 3,45 % plus `102` à 1,80 % ; la réduction générale se
   ventile entre `018` (sécurité sociale et chômage) et `106` (retraite
   complémentaire).
2. **Deux rubriques peuvent donner un seul code.** La CSG déductible et la
   part CSG de la ligne « CSG/CRDS non déductible » se regroupent en `072` à
   9,20 % ; seule la CRDS reste à part, en `079` à 0,50 %.
3. **Le rattachement à la base compte autant que le code.** La vieillesse
   plafonnée va sur la base `02`, la déplafonnée sur la `03`, la CSG sur la
   `04`, le forfait social sur la `05`, le chômage sur la `07`, la prévoyance
   sur la `31`.

La nomenclature des codes est publique : voir `nomenclature_cotisation.py`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional, Tuple

from app.modules.dsn_export.domain.norme import NORME_P26, cet_patronale_sur_son_code
from app.modules.dsn_export.domain.rattachement import (
    bornes_du_mois,
    mois_entre,
    mois_passes,
    periode_d_une_cotisation,
    repartir,
)
from app.modules.dsn_import.domain.model import (
    BaseAssujettieBlock,
    CotisationIndividuelleBlock,
)
from app.modules.dsn_import.domain.rubriques import (
    BASE_ASSUJETTIE_BRUT_CODES,
    PSC_COTISATION_CODE,
    REDUCTION_GENERALE_COT_CODES,
)

# --------------------------------------------------------------------------
# Bases assujetties
# --------------------------------------------------------------------------

BASE_PLAFONNEE = "02"
BASE_BRUT_DEPLAFONNE = "03"
BASE_CSG = "04"
BASE_FORFAIT_SOCIAL = "05"
BASE_CHOMAGE = "07"
BASE_PREVOYANCE = "31"
BASE_VERSEMENT_MOBILITE = "57"
#: Retraite progressive, vieillesse sur un temps plein (fiche net-entreprises
#: « salarié à temps partiel cotisant […] sur la base d'une assiette temps
#: plein », v2.1) : différentiel entre le temps plein et le réel, non plafonné
#: (22) et plafonné (24, plafond entier moins la base 02).
BASE_BRUTE_SPECIFIQUE = "22"
BASE_PLAFONNEE_SPECIFIQUE = "24"

# Ordre d'émission des bases, celui du cabinet.
ORDRE_BASES = [
    BASE_PLAFONNEE,
    BASE_BRUT_DEPLAFONNE,
    BASE_BRUTE_SPECIFIQUE,
    BASE_PLAFONNEE_SPECIFIQUE,
    BASE_CSG,
    BASE_FORFAIT_SOCIAL,
    BASE_CHOMAGE,
    BASE_PREVOYANCE,
    BASE_VERSEMENT_MOBILITE,
]

# --------------------------------------------------------------------------
# Taux de référence servant à découper une rubrique en deux codes
# --------------------------------------------------------------------------

# Maladie : un taux plein (13 % ; 12,93 % en 2027) ou ce taux réduit de 6 points
# (CSS L241-2-1). La DSN déclare le taux réduit en `075` et loge les 6 points en
# `907`. Le socle se déduit du taux de la ligne : il suit l'année du bulletin,
# et une régularisation garde celui de son mois d'origine.
TAUX_MALADIE_BASE = 0.07
POINTS_COMPLEMENT_MALADIE = 0.06
# Allocations familiales : 3,45 % jusqu'à 3,5 SMIC, 5,25 % au-delà.
TAUX_AF_BASE = 0.0345
# Part de la réduction générale imputée sur la retraite complémentaire, en
# points de coefficient (décret n°2025-887). La fraction vaut 6,01 / T, T étant
# le coefficient maximal applicable à la société.
POINTS_RETRAITE_COMPLEMENTAIRE = 0.0601
# Coefficients maximaux 2026 (T = Tmin + Tdelta) : Tmin 2 %, Tdelta 37,81 % ou
# 38,21 % selon le FNAL — les valeurs de `payroll_config.reduction_generale`.
# 39,80 / 40,20 décalaient la ventilation 018 / 106 de deux centimes sur
# chaque salarié (rejeu de juin 2026 contre la DSN de l'ancien logiciel).
# 2027 : Tdelta 37,78 % ou 38,18 % (décret n° 2026-1364 du 30/12/2026).
# Année → (FNAL à 0,10 %, moins de 50 salariés ; FNAL à 0,50 %). Une année
# absente prend la dernière connue : à compléter chaque janvier.
TMAX_PAR_ANNEE: Dict[int, Tuple[float, float]] = {
    2026: (0.3981, 0.4021),
    2027: (0.3978, 0.4018),
}
# Le FNAL à 0,10 % est plafonné (base 02) et signale un effectif < 50.
TAUX_FNAL_MOINS_50 = 0.001

# CSG et CRDS : le bulletin sépare déductible / non déductible, la DSN sépare
# CSG (9,20 %) et CRDS (0,50 %).
TAUX_CSG_TOTAL = 0.092
TAUX_CRDS = 0.005
TAUX_CSG_DEDUCTIBLE = 0.068
# L'épargne salariale supporte CSG et CRDS d'un bloc, sans abattement.
TAUX_CSG_EPARGNE = 0.097

CODE_CSG = "072"
CODE_CRDS = "079"
CODE_CSG_EPARGNE_SALARIALE = "073"
CODE_MALADIE = "075"
CODE_MALADIE_COMPLEMENT = "907"
CODE_AF = "074"
CODE_AF_COMPLEMENT = "102"
CODE_REDUCTION_GENERALE = "018"
CODE_REDUCTION_RETRAITE_COMP = "106"
CODE_AGIRC_ARRCO = "131"
CODE_AGIRC_ARRCO_PAT_T1 = "142"
CODE_AGIRC_ARRCO_PAT_T2 = "146"
CODE_CET_PATRONALE = "148"
CODE_APEC = "132"
CODE_FORFAIT_SOCIAL = "071"


@dataclass(frozen=True)
class Regle:
    """Où va une rubrique de bulletin dans la DSN."""

    code: str
    base: str
    # Une rubrique dont les deux parts se déclarent séparément (part salariale
    # sur un code, part patronale sur un autre).
    code_patronal: Optional[str] = None


# coti_id du moteur → règle DSN. Le rattachement à la base fait partie de la
# règle : un même code sur deux bases n'est pas la même déclaration.
REGLES: Dict[str, Regle] = {
    # Base 02 — plafonnée
    "retraite_secu_plafond": Regle("076", BASE_PLAFONNEE),
    "vieillesse_plafonnee": Regle("076", BASE_PLAFONNEE),
    "retraite_comp_t1": Regle(CODE_AGIRC_ARRCO, BASE_PLAFONNEE, CODE_AGIRC_ARRCO_PAT_T1),
    "ceg_t1": Regle(CODE_AGIRC_ARRCO, BASE_PLAFONNEE, CODE_AGIRC_ARRCO_PAT_T1),
    # La tranche 2 dépasse le plafond : elle se rattache au brut déplafonné,
    # pas à la base plafonnée. L'Apec suit la tranche 2.
    "retraite_comp_t2": Regle(CODE_AGIRC_ARRCO, BASE_BRUT_DEPLAFONNE, CODE_AGIRC_ARRCO_PAT_T2),
    "ceg_t2": Regle(CODE_AGIRC_ARRCO, BASE_BRUT_DEPLAFONNE, CODE_AGIRC_ARRCO_PAT_T2),
    "cet": Regle(CODE_AGIRC_ARRCO, BASE_BRUT_DEPLAFONNE, CODE_AGIRC_ARRCO_PAT_T2),
    "apec": Regle(CODE_APEC, BASE_BRUT_DEPLAFONNE),
    # Base 03 — brut déplafonné
    "retraite_secu_deplafond": Regle("076", BASE_BRUT_DEPLAFONNE),
    "vieillesse_deplafonnee": Regle("076", BASE_BRUT_DEPLAFONNE),
    "assurance_vieillesse_salarial": Regle("076", BASE_BRUT_DEPLAFONNE),
    "assurance_vieillesse_patronal": Regle("076", BASE_BRUT_DEPLAFONNE),
    "at_mp": Regle("045", BASE_BRUT_DEPLAFONNE),
    "csa": Regle("068", BASE_BRUT_DEPLAFONNE),
    "dialogue_social": Regle("100", BASE_BRUT_DEPLAFONNE),
    "CFP": Regle("128", BASE_BRUT_DEPLAFONNE),
    "cfp": Regle("128", BASE_BRUT_DEPLAFONNE),
    # Contribution CPF des titulaires de CDD (art. L6331-6 du code du travail).
    "cpf_cdd": Regle("129", BASE_BRUT_DEPLAFONNE),
    "taxe_apprentissage": Regle("130", BASE_BRUT_DEPLAFONNE),
    # Le versement mobilité a sa propre base assujettie, la 57.
    "versement_mobilite": Regle("081", BASE_VERSEMENT_MOBILITE),
    "reduction_hs_salariale": Regle("114", BASE_BRUT_DEPLAFONNE),
    # Base 07 — chômage
    "assurance_chomage": Regle("040", BASE_CHOMAGE),
    "chomage": Regle("040", BASE_CHOMAGE),
    "ags": Regle("048", BASE_CHOMAGE),
    # Contribution patronale sur l'indemnité de rupture conventionnelle ou de
    # mise à la retraite (CSS L137-12, 40 %) : code 093 du cahier technique
    # 2026.1 (S21.G00.81.001), sur la base 03 avec sa propre assiette, la part
    # exclue des cotisations — comme les DSN de mars 2026 d'un cabinet.
    "contribution_indemnite_rupture": Regle("093", BASE_BRUT_DEPLAFONNE),
    # Base 05 — forfait social
    "forfait_social": Regle(CODE_FORFAIT_SOCIAL, BASE_FORFAIT_SOCIAL),
    # Base 31 — prévoyance, santé, retraite supplémentaire
    "mutuelle": Regle(PSC_COTISATION_CODE, BASE_PREVOYANCE),
    "complementaire_sante": Regle(PSC_COTISATION_CODE, BASE_PREVOYANCE),
    "prevoyance": Regle(PSC_COTISATION_CODE, BASE_PREVOYANCE),
    "prevoyance_cadre": Regle(PSC_COTISATION_CODE, BASE_PREVOYANCE),
    "prevoyance_non_cadre": Regle(PSC_COTISATION_CODE, BASE_PREVOYANCE),
    "retraite_sup": Regle(PSC_COTISATION_CODE, BASE_PREVOYANCE),
    # Bases 22 et 24 — surcotisation de la retraite progressive : vieillesse
    # (076, CTP 288 au bordereau) et Agirc-Arrco (131, montant seul).
    "surcotisation_vieillesse_plafonnee": Regle("076", BASE_PLAFONNEE_SPECIFIQUE),
    "surcotisation_vieillesse_deplafonnee": Regle("076", BASE_BRUTE_SPECIFIQUE),
    "surcotisation_retraite_comp_t1": Regle(CODE_AGIRC_ARRCO, BASE_PLAFONNEE_SPECIFIQUE),
    "surcotisation_ceg_t1": Regle(CODE_AGIRC_ARRCO, BASE_PLAFONNEE_SPECIFIQUE),
    "surcotisation_retraite_comp_t2": Regle(CODE_AGIRC_ARRCO, BASE_BRUTE_SPECIFIQUE),
    "surcotisation_ceg_t2": Regle(CODE_AGIRC_ARRCO, BASE_BRUTE_SPECIFIQUE),
    "surcotisation_cet": Regle(CODE_AGIRC_ARRCO, BASE_BRUTE_SPECIFIQUE),
    # « Montant de cotisation Agirc-Arrco, y compris Apec » (FAQ Agirc-Arrco).
    "surcotisation_apec": Regle(CODE_AGIRC_ARRCO, BASE_BRUTE_SPECIFIQUE),
}

#: Lignes de surcotisation de la retraite progressive (engine/retraite_progressive).
COTI_ID_SURCOTISATION = frozenset(c for c in REGLES if c.startswith("surcotisation_"))

# Rubriques traitées à part, parce qu'une règle « une ligne → un code » ne les
# décrit pas : elles se découpent, se regroupent, ou dépendent d'un taux.
COTI_ID_A_TRAITEMENT_PROPRE = {
    "securite_sociale_maladie",
    "maladie_alsace_moselle",
    "allocations_familiales",
    "fnal",
    "reduction_generale",
    "csg_deductible",
    "csg_non_deductible",
    "crds",
}

# Rubriques qui ne se déclarent pas au niveau du salarié. Le solde de la taxe
# d'apprentissage se verse annuellement et n'apparaît que dans les cotisations
# agrégées de l'établissement : le cabinet ne déclare que la part principale
# (0,59 %) en `130`. Les lister explicitement évite que le repli par mots-clés
# les rattrape et les fasse gonfler un code voisin.
COTI_ID_NON_INDIVIDUELS = {
    "taxe_apprentissage_solde",
}


#: Ligne du bulletin qui porte l'exonération salariale de l'apprenti : son
#: assiette est la part de rémunération exonérée (50 % du SMIC du mois).
COTI_ID_EXONERATION_APPRENTI = "exoneration_apprenti_salariale"
#: Code de cotisation de l'exonération apprenti par dispositif de politique
#: publique (S21.G00.40.008) : loi de 1979, de 1987, de 1992.
CODE_EXONERATION_APPRENTI_PAR_DISPOSITIF = {"64": "001", "65": "002", "81": "003"}
#: Exonération de cotisations salariales de retraite complémentaire de l'apprenti.
CODE_EXONERATION_RETRAITE_APPRENTI = "109"
#: Rubriques dont la part salariale de retraite complémentaire est exonérée.
COTI_ID_RETRAITE_COMP_EXONEREE = {"retraite_comp_t1", "ceg_t1"}


#: Ligne du bulletin qui porte l'exonération JEI (montant patronal négatif).
COTI_ID_EXONERATION_JEI = "exoneration_jei"
#: Code DSN de l'exonération des entreprises innovantes (cahier technique 2026.1).
CODE_EXONERATION_JEI = "014"
#: Rubriques dont la part patronale est exonérée au JEI (mêmes identifiants que
#: le moteur, alias des catalogues compris) : maladie, vieillesse, famille.
COTI_ID_EXONERES_JEI = {
    "securite_sociale_maladie",
    "allocations_familiales",
    "retraite_secu_plafond",
    "retraite_secu_deplafond",
    "vieillesse_plafonnee",
    "vieillesse_deplafonnee",
}


class CotisationMappingError(ValueError):
    """Rubrique de cotisation obligatoire non traduisible en code DSN."""


@dataclass
class LigneDsn:
    """Une ligne de cotisation individuelle, telle qu'elle sera écrite."""

    code: str
    base: str
    assiette: float = 0.0
    montant: float = 0.0
    taux: float = 0.0  # en fraction (0.07 = 7 %)
    ops_identifiant: str = ""
    affiliation_id: str = ""
    # Une ligne par affiliation ne se cumule pas avec une autre.
    distincte: bool = False
    # Ne se cumule qu'avec une ligne de même taux, en additionnant les
    # assiettes (forfait social : 8 % et 20 % restent deux lignes).
    par_taux: bool = False
    # Régularisation saisie à la main : se fond dans la ligne de même code en
    # ajoutant son montant et son assiette, jamais son taux.
    regularisation: bool = False
    # Apprenti : « exonere » pour la part de rémunération exonérée, « reste »
    # pour la part au-delà — le bordereau Urssaf les range sur des CTP
    # différents (726 et 423, ou 100 et 772).
    apprenti: str = ""
    # Montant de la base assujettie quand l'assiette de la ligne n'en est
    # qu'une part (la vieillesse scindée d'un apprenti).
    assiette_de_base: float = 0.0


# --------------------------------------------------------------------------
# Lecture d'une ligne de bulletin
# --------------------------------------------------------------------------


def _flottant(valeur: Any) -> float:
    try:
        return float(valeur or 0)
    except (TypeError, ValueError):
        return 0.0


def _parts(ligne: Dict[str, Any]) -> Tuple[float, float, float, float, float]:
    """(assiette, montant salarial, montant patronal, taux sal, taux pat)."""
    return (
        _flottant(ligne.get("base") if ligne.get("base") is not None else ligne.get("assiette")),
        _flottant(ligne.get("montant_salarial")),
        _flottant(ligne.get("montant_patronal")),
        _flottant(ligne.get("taux_salarial")),
        _flottant(ligne.get("taux_patronal")),
    )


def _est_epargne_salariale(libelle: str) -> bool:
    minuscule = (libelle or "").lower()
    return any(
        mot in minuscule
        for mot in ("participation", "intéressement", "interessement", "épargne", "epargne")
    )


# --------------------------------------------------------------------------
# Traductions particulières
# --------------------------------------------------------------------------


def _scinder_au_taux(
    assiette: float,
    montant: float,
    taux: float,
    *,
    taux_socle: float,
    code_socle: str,
    code_complement: str,
) -> List[LigneDsn]:
    """Sépare une cotisation à taux majoré en un socle et son complément.

    Les deux montants se recalculent depuis l'assiette, chacun arrondi pour son
    compte : c'est la méthode du cabinet. Déduire le complément par soustraction
    donnerait le même total mais décalerait chaque ligne d'un centime dès que le
    montant du bulletin n'est pas exactement l'assiette multipliée par le taux.
    """
    if taux <= taux_socle + 1e-9:
        return [LigneDsn(code_socle, BASE_BRUT_DEPLAFONNE, assiette, montant, taux)]
    taux_complement = round(taux - taux_socle, 6)
    return [
        LigneDsn(
            code_socle,
            BASE_BRUT_DEPLAFONNE,
            assiette,
            round(assiette * taux_socle, 2),
            taux_socle,
        ),
        LigneDsn(
            code_complement,
            BASE_BRUT_DEPLAFONNE,
            assiette,
            round(assiette * taux_complement, 2),
            taux_complement,
        ),
    ]


def _maladie(assiette: float, montant: float, taux: float) -> List[LigneDsn]:
    """Le taux réduit en `075`, les 6 points du taux plein en `907`."""
    reduit = round(taux - POINTS_COMPLEMENT_MALADIE, 6)
    return _scinder_au_taux(
        assiette,
        montant,
        taux,
        # Un taux plein (plus de 12 %) moins ses 6 points ; tout autre taux, un
        # taux corrigé à la main par exemple, garde l'ancien découpage.
        taux_socle=reduit if reduit > POINTS_COMPLEMENT_MALADIE else TAUX_MALADIE_BASE,
        code_socle=CODE_MALADIE,
        code_complement=CODE_MALADIE_COMPLEMENT,
    )


def _allocations_familiales(assiette: float, montant: float, taux: float) -> List[LigneDsn]:
    """3,45 % en `074`, le surplus éventuel en `102`."""
    return _scinder_au_taux(
        assiette,
        montant,
        taux,
        taux_socle=TAUX_AF_BASE,
        code_socle=CODE_AF,
        code_complement=CODE_AF_COMPLEMENT,
    )


def _deduction_heures_supplementaires(
    ligne: Dict[str, Any], assiette_heures_sup: float
) -> List[LigneDsn]:
    """Déduction forfaitaire patronale sur heures supplémentaires (`021`).

    Le bulletin raisonne en heures : l'assiette y est un nombre d'heures et le
    montant vaut ce nombre multiplié par la déduction unitaire (1,50 € en
    dessous de 20 salariés, 0,50 € de 20 à 249). La DSN, elle, attend la
    **rémunération** des heures supplémentaires en assiette, et loge la
    déduction unitaire dans le taux.
    """
    heures, sal, pat, _, _ = _parts(ligne)
    montant = round(sal + pat, 2)
    unitaire = round(abs(montant) / heures, 2) if heures else 0.0
    return [
        LigneDsn(
            "021",
            BASE_BRUT_DEPLAFONNE,
            round(assiette_heures_sup, 2),
            montant,
            # Le taux DSN s'écrit en pourcentage : la déduction unitaire en
            # euros s'y inscrit telle quelle (0,50 € → « 0.500 »).
            unitaire / 100.0,
        )
    ]


def _assiette_heures_supplementaires(lignes: List[Dict[str, Any]]) -> float:
    """Rémunération des heures supplémentaires, lue sur la réduction salariale."""
    for ligne in lignes:
        if str(ligne.get("coti_id") or "") == "reduction_hs_salariale":
            assiette, _, _, _, _ = _parts(ligne)
            return assiette
    return 0.0


def _fnal(assiette: float, montant: float, taux: float) -> List[LigneDsn]:
    """FNAL plafonné (0,10 %, < 50 salariés) sur la base 02, déplafonné sur la 03."""
    base = BASE_PLAFONNEE if taux <= TAUX_FNAL_MOINS_50 + 1e-9 else BASE_BRUT_DEPLAFONNE
    return [LigneDsn("049", base, assiette, montant, taux)]


def _part_retraite(montant: float, tmax: float) -> float:
    """Fraction 6,01 / T de la réduction, imputée sur la retraite complémentaire."""
    if tmax <= 0:
        return 0.0
    return round(montant * POINTS_RETRAITE_COMPLEMENTAIRE / tmax, 2)


def part_retraite_complementaire_de_la_reduction(
    montant: float, lignes: List[Dict[str, Any]], *, annee: Optional[int]
) -> float:
    """La part de la réduction générale d'un bulletin que la DSN déclare en
    `106` (retraite complémentaire), T lu sur le FNAL de ses lignes et l'année
    du bulletin. Une seule source du partage : la comptabilité ventile la
    réduction avec elle."""
    return _part_retraite(
        montant, _tmax_applicable([l for l in lignes if isinstance(l, dict)], annee)
    )


def _reduction_generale(assiette: float, montant: float, tmax: float) -> List[LigneDsn]:
    """Ventile la réduction entre sécurité sociale (`018`) et retraite (`106`).

    La fraction imputée sur la retraite complémentaire vaut 6,01 / T, au
    centime près sur les DSN de l'ancien logiciel (T = 39,81 % en 2026).
    L'assiette déclarée est la rémunération brute (CCH-16), jamais le montant
    de la réduction que les bulletins repris rangent dans la base de la ligne.
    """
    if tmax <= 0:
        return [LigneDsn(CODE_REDUCTION_GENERALE, BASE_BRUT_DEPLAFONNE, assiette, montant, 0.0)]
    part_retraite = _part_retraite(montant, tmax)
    return [
        LigneDsn(
            CODE_REDUCTION_GENERALE,
            BASE_BRUT_DEPLAFONNE,
            assiette,
            round(montant - part_retraite, 2),
            0.0,
        ),
        LigneDsn(
            CODE_REDUCTION_RETRAITE_COMP,
            BASE_BRUT_DEPLAFONNE,
            assiette,
            part_retraite,
            0.0,
        ),
    ]


def _tmax_applicable(lignes: List[Dict[str, Any]], annee: Optional[int]) -> float:
    """Coefficient maximal T de l'année, déduit du taux de FNAL du même bulletin."""
    connues = [a for a in TMAX_PAR_ANNEE if annee is not None and a <= annee]
    moins_50, cinquante_et_plus = TMAX_PAR_ANNEE[max(connues) if connues else min(TMAX_PAR_ANNEE)]
    for ligne in lignes:
        if str(ligne.get("coti_id") or "") == "fnal":
            _, _, _, _, taux_pat = _parts(ligne)
            if taux_pat <= TAUX_FNAL_MOINS_50 + 1e-9:
                return moins_50
            return cinquante_et_plus
    return moins_50


def _nature_csg(libelle_bas: str) -> str:
    """Ce qui reste du libellé sans les mots CSG, CRDS et déductible.

    « CSG déductible IJSS » et « CSG/CRDS IJSS non déductible » portent la même
    assiette ; « CSG/CRDS sur HS non déductible » en porte une autre.
    """
    reste = re.sub(r"csg|crds|non\s+d[ée]ductible|d[ée]ductible|[/—–-]", " ", libelle_bas)
    return " ".join(reste.split())


#: CSG non déductible de l'indemnité d'activité partielle : 2,40 points, à ajouter
#: au taux déductible que porte la ligne du bulletin (3,80 % jusqu'en 2026, soit
#: 6,20 % ; 6,80 % depuis 2027, soit le taux plein de 9,20 %).
TAUX_CSG_ACTIVITE_PARTIELLE = 0.062
TAUX_CSG_NON_DEDUCTIBLE = 0.024


def _csg_et_crds(lignes: List[Dict[str, Any]]) -> List[LigneDsn]:
    """Regroupe toutes les lignes de CSG/CRDS du bulletin en `072` + `079`.

    Le bulletin sépare déductible et non déductible, et multiplie les lignes
    (salaire, heures supplémentaires, épargne salariale). La DSN n'en garde
    qu'une assiette, celle de la base 04, et deux codes : la CSG à 9,20 % et la
    CRDS à 0,50 %.

    L'épargne salariale y est incluse. Le code dédié `073` existe et le cabinet
    s'en sert, mais rarement : sur les 157 salariés mesurés, 10 le portent et
    147 voient leur participation fondue dans l'assiette de la base 04. Séparer
    systématiquement dégrade la conformité (136 lignes en trop contre 10 en
    moins) ; on suit donc l'usage majoritaire, et ces 10 salariés restent un
    écart connu.

    Chaque composante s'arrondit une fois, sur l'assiette cumulée des lignes
    de même taux (salaire et participation ensemble) : CSG déductible 6,80 %,
    CSG non déductible (2,40 %, ou 9,20 % sur les heures supplémentaires) et
    CRDS 0,50 %, comme le cabinet. Le bulletin arrondit lui 2,90 % ligne à
    ligne : sur 251 salariés de mai et juin, ce calcul donne 205 CSG justes,
    contre 123 en reprenant les montants du bulletin.

    Un groupe dont les montants ne s'expliquent pas par assiette × taux (un
    bulletin repris de l'ancien logiciel, dont l'assiette affichée n'est pas
    celle du calcul) garde ses montants, moins sa CRDS.
    """
    # nature de la ligne → (assiettes non déductibles, assiettes déductibles)
    assiettes: Dict[str, Tuple[set, set]] = {}
    crds_isolee = 0.0
    deductibles: Dict[float, List[Tuple[float, float]]] = {}
    non_deductibles: Dict[float, List[Tuple[float, float]]] = {}

    # Indemnité d'activité partielle (revenu de remplacement) : comme le
    # cabinet (DSN LEWIS de juin 2026), son assiette rejoint la base 04, avec
    # sa propre ligne 072 à 6,20 % et sa CRDS dans la 079 du salaire. Au taux
    # plein (depuis 2027), elle se fond dans la ligne 072 du salaire : même code,
    # même base, même taux.
    assiette_ap = 0.0
    montant_ap = 0.0
    taux_ap = TAUX_CSG_ACTIVITE_PARTIELLE
    for ligne in lignes:
        if ligne.get("is_csg_activite_partielle"):
            assiette, sal, pat, taux_sal, _ = _parts(ligne)
            taux_ap = max(taux_ap, round(abs(taux_sal) + TAUX_CSG_NON_DEDUCTIBLE, 4))
            assiette_ap = max(assiette_ap, round(assiette, 2))
            montant_ap = round(montant_ap + sal + pat, 2)
    lignes = [l for l in lignes if not l.get("is_csg_activite_partielle")]

    for ligne in lignes:
        coti_id = str(ligne.get("coti_id") or "")
        libelle = str(ligne.get("libelle") or "")
        libelle_bas = libelle.lower()
        est_csg = coti_id in {"csg_deductible", "csg_non_deductible", "crds"} or (
            "csg" in libelle_bas or "crds" in libelle_bas
        )
        if not est_csg:
            continue
        assiette, sal, pat, taux_sal, _ = _parts(ligne)
        montant = round(sal + pat, 2)
        est_non_deductible = coti_id == "crds" or (
            coti_id == "csg_non_deductible"
            or "non déductible" in libelle_bas
            or "non deductible" in libelle_bas
            or abs(taux_sal) > TAUX_CSG_DEDUCTIBLE + 1e-9
        )
        if coti_id == "crds":
            crds_isolee += montant
        elif est_non_deductible:
            # Non déductible (2,90 % ou 9,70 %), participation comprise, qui
            # n'a pas d'identifiant : la CRDS y est incluse.
            non_deductibles.setdefault(round(abs(taux_sal), 4), []).append((assiette, montant))
        else:
            deductibles.setdefault(round(abs(taux_sal), 4), []).append((assiette, montant))
        if assiette > 0:
            cote = assiettes.setdefault(_nature_csg(libelle_bas), (set(), set()))
            cote[0 if est_non_deductible else 1].add(round(assiette, 2))

    # Une assiette par nature (salaire, heures sup, IJSS, prime…), lue sur la
    # ligne non déductible qui la porte entière. Comparer les valeurs doublait
    # l'assiette dès qu'une correction en écartait les deux lignes, et confondait
    # deux natures de même valeur.
    assiette_salaires = sum(sum(nd or ded) for nd, ded in assiettes.values())

    def coherent(groupe: List[Tuple[float, float]], taux: float) -> bool:
        return all(abs(_arrondi(a * taux) - m) < 0.005 for a, m in groupe)

    # Une ligne de CRDS isolée porte la CRDS : la CSG non déductible n'en a pas.
    part_crds = 0.0 if crds_isolee else TAUX_CRDS
    csg = 0.0
    crds = crds_isolee
    for taux, groupe in deductibles.items():
        assiette = sum(a for a, _ in groupe)
        csg += _arrondi(assiette * taux) if coherent(groupe, taux) else sum(m for _, m in groupe)
    for taux, groupe in non_deductibles.items():
        assiette = sum(a for a, _ in groupe)
        crds_groupe = _arrondi(assiette * part_crds)
        crds += crds_groupe
        if coherent(groupe, taux):
            csg += _arrondi(assiette * (taux - part_crds))
        else:
            csg += sum(m for _, m in groupe) - crds_groupe

    resultat: List[LigneDsn] = []
    if montant_ap > 0:
        # Un écrêtement au Smic retire d'abord la CRDS (précompte : CSG
        # déductible, CSG non déductible, puis CRDS).
        csg_ap = min(montant_ap, _arrondi(assiette_ap * taux_ap))
        crds += round(montant_ap - csg_ap, 2)
    if montant_ap > 0 and taux_ap >= TAUX_CSG_TOTAL - 1e-9:
        assiette_salaires += assiette_ap
        csg += csg_ap
        assiette_ap = montant_ap = 0.0
    if montant_ap > 0:
        resultat.append(
            LigneDsn(
                CODE_CSG,
                BASE_CSG,
                assiette_ap,
                round(csg_ap, 2),
                taux_ap,
                distincte=True,
            )
        )
    if assiette_salaires > 0:
        resultat.append(
            LigneDsn(
                CODE_CSG,
                BASE_CSG,
                round(assiette_salaires, 2),
                round(csg, 2),
                TAUX_CSG_TOTAL,
            )
        )
    if assiette_salaires > 0 or montant_ap > 0:
        resultat.append(
            LigneDsn(
                CODE_CRDS,
                BASE_CSG,
                round(assiette_salaires + assiette_ap, 2),
                round(crds, 2),
                TAUX_CRDS,
            )
        )
    return resultat


def _arrondi(valeur: float) -> float:
    """Arrondi commercial au centime (0,005 → 0,01), comme une paie."""
    return float(Decimal(str(round(valeur, 6))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


# --------------------------------------------------------------------------
# Traduction d'une ligne quelconque
# --------------------------------------------------------------------------


def resolve_dsn_cotisation_code(coti_id: Optional[str], libelle: str = "") -> Optional[str]:
    """Code DSN d'une rubrique, sans tenir compte de la base ni des découpages.

    Conservé pour les appelants qui n'ont besoin que du code. Les rubriques à
    traitement propre renvoient leur code principal.
    """
    identifiant = str(coti_id or "")
    regle = REGLES.get(identifiant)
    if regle is not None:
        return regle.code
    principaux = {
        "securite_sociale_maladie": CODE_MALADIE,
        "maladie_alsace_moselle": CODE_MALADIE,
        "allocations_familiales": CODE_AF,
        "fnal": "049",
        "reduction_generale": CODE_REDUCTION_GENERALE,
        "csg_deductible": CODE_CSG,
        "csg_non_deductible": CODE_CSG,
        "crds": CODE_CRDS,
        "deduction_hs_patronale": "021",
    }
    if identifiant in principaux:
        return principaux[identifiant]
    return _code_depuis_libelle(libelle)


_MOTS_CLES: List[Tuple[str, str]] = [
    ("réduction générale", CODE_REDUCTION_GENERALE),
    ("reduction generale", CODE_REDUCTION_GENERALE),
    ("déduction forfaitaire heures", "021"),
    ("deduction forfaitaire heures", "021"),
    ("réduction de cotisations sur heures", "114"),
    ("reduction de cotisations sur heures", "114"),
    ("accident", "045"),
    ("at/mp", "045"),
    ("ags", "048"),
    ("fnal", "049"),
    ("aide au logement", "049"),
    ("solidarité autonomie", "068"),
    ("solidarite autonomie", "068"),
    ("allocations familiales", CODE_AF),
    ("maladie", CODE_MALADIE),
    ("vieillesse", "076"),
    ("chômage", "040"),
    ("chomage", "040"),
    ("dialogue", "100"),
    ("formation", "128"),
    ("apprentissage", "130"),
    ("apec", CODE_APEC),
    ("agirc", CODE_AGIRC_ARRCO),
    ("arrco", CODE_AGIRC_ARRCO),
    ("retraite complémentaire", CODE_AGIRC_ARRCO),
    ("retraite complementaire", CODE_AGIRC_ARRCO),
    ("ceg", CODE_AGIRC_ARRCO),
    ("forfait social", CODE_FORFAIT_SOCIAL),
    ("crds", CODE_CRDS),
    ("csg", CODE_CSG),
    ("prévoyance", PSC_COTISATION_CODE),
    ("prevoyance", PSC_COTISATION_CODE),
    ("mutuelle", PSC_COTISATION_CODE),
    ("complémentaire santé", PSC_COTISATION_CODE),
]


def _code_depuis_libelle(libelle: str) -> Optional[str]:
    minuscule = (libelle or "").lower()
    for mot, code in _MOTS_CLES:
        if mot in minuscule:
            return code
    return None


def _traduire(
    ligne: Dict[str, Any],
    tmax: float,
    assiette_heures_sup: float,
    brut: float = 0.0,
    norme: str = NORME_P26,
) -> List[LigneDsn]:
    """Lignes DSN produites par une ligne de bulletin, hors CSG/CRDS."""
    coti_id = str(ligne.get("coti_id") or "")
    libelle = str(ligne.get("libelle") or "")
    if coti_id in COTI_ID_NON_INDIVIDUELS:
        return []
    assiette, sal, pat, taux_sal, taux_pat = _parts(ligne)
    montant = round(sal + pat, 2)

    if coti_id in {"securite_sociale_maladie", "maladie_alsace_moselle"}:
        return _maladie(assiette, montant, taux_pat or taux_sal)
    if coti_id == "allocations_familiales":
        return _allocations_familiales(assiette, montant, taux_pat or taux_sal)
    if coti_id == "fnal":
        return _fnal(assiette, montant, taux_pat or taux_sal)
    if coti_id == "reduction_generale":
        return _reduction_generale(round(brut, 2) if brut > 0 else assiette, montant, tmax)
    if coti_id == "deduction_hs_patronale":
        return _deduction_heures_supplementaires(ligne, assiette_heures_sup)

    regle = REGLES.get(coti_id)
    if coti_id == "cet" and regle is not None and cet_patronale_sur_son_code(norme):
        # Cahier 2027.1 : 146 devient « hors CET », 148 porte la CET patronale.
        regle = replace(regle, code_patronal=CODE_CET_PATRONALE)
    if regle is None:
        code = _code_depuis_libelle(libelle)
        if code is None:
            return []
        # Une cotisation de prévoyance ou de santé n'existe que sur sa base 31.
        base = BASE_PREVOYANCE if code == PSC_COTISATION_CODE else BASE_BRUT_DEPLAFONNE
        regle = Regle(code, base)

    # Codes Agirc-Arrco (CT 2026, 81.002 / 81.003 / 81.007) : ni OPS, ni
    # assiette, ni taux hors réduction — le montant seul, comme le 131.
    if regle.code in CODES_AGIRC_ARRCO_MONTANT_SEUL and not regle.code_patronal:
        return [LigneDsn(regle.code, regle.base, 0.0, montant, 0.0)] if montant else []

    # Forfait social : une ligne par taux (8 % prévoyance, 20 % retraite
    # supplémentaire…), chacune avec son assiette. La fusion donnait un 071 à
    # 28 % sur la plus grande des deux assiettes.
    if regle.base == BASE_FORFAIT_SOCIAL:
        if not montant and not assiette:
            return []
        return [
            LigneDsn(
                regle.code,
                regle.base,
                assiette,
                montant,
                abs(round(taux_sal + taux_pat, 6)),
                par_taux=True,
            )
        ]

    # Réduction salariale sur heures supplémentaires : le bulletin porte le
    # taux effectif (11,3093 %), la DSN le taux arrondi au centième (11,310).
    if regle.code == "114" and assiette:
        return [LigneDsn(regle.code, regle.base, assiette, montant, round(abs(montant) / assiette, 4))]

    # Agirc-Arrco : le code générique porte le **total** de la cotisation, et la
    # part patronale est redéclarée à part, par tranche. Vérifié salarié par
    # salarié : 131 = 142 + part salariale, au centime.
    if regle.code_patronal:
        lignes: List[LigneDsn] = []
        if montant:
            lignes.append(LigneDsn(regle.code, regle.base, 0.0, montant, 0.0))
        if pat:
            lignes.append(
                LigneDsn(regle.code_patronal, regle.base, 0.0, round(pat, 2), taux_pat)
            )
        return lignes

    if regle.base == BASE_PREVOYANCE:
        return [
            LigneDsn(
                regle.code,
                BASE_PREVOYANCE,
                0.0,
                montant,
                0.0,
                affiliation_id=str(ligne.get("identifiant_affiliation") or ""),
                distincte=True,
            )
        ]

    if not montant and not assiette:
        return []
    # Le taux DSN se déclare toujours positif, même sur une réduction : c'est le
    # montant qui porte le signe.
    return [
        LigneDsn(
            regle.code,
            regle.base,
            assiette,
            montant,
            abs(round(taux_sal + taux_pat, 6)),
        )
    ]


# --------------------------------------------------------------------------
# Construction des blocs
# --------------------------------------------------------------------------


def _declaree_ailleurs(ligne: Dict[str, Any]) -> bool:
    """La ligne a sa place dans la DSN, mais pas par la traduction ligne à ligne.

    L'exonération de l'apprenti se déclare par ses effets, la CSG et la CRDS en
    bloc, et ce qui n'est pas individuel au niveau de l'établissement.
    """
    coti_id = str(ligne.get("coti_id") or "")
    libelle = str(ligne.get("libelle") or "").lower()
    return (
        coti_id == COTI_ID_EXONERATION_APPRENTI
        or coti_id == COTI_ID_EXONERATION_JEI
        or coti_id in COTI_ID_NON_INDIVIDUELS
        or coti_id in {"csg_deductible", "csg_non_deductible", "crds"}
        or (not coti_id and ("csg" in libelle or "crds" in libelle))
    )


def _montant_a_declarer(ligne: Dict[str, Any]) -> float:
    """Le montant de la ligne, 0 si elle n'en porte aucun.

    Les deux parts sont regardées séparément : +10 € salarié et -10 € employeur
    s'annulent à la somme, mais restent deux montants à déclarer.
    """
    _, salarial, patronal, _, _ = _parts(ligne)
    if abs(salarial) < 0.005 and abs(patronal) < 0.005:
        return 0.0
    return round(salarial + patronal, 2) or round(abs(salarial), 2)


def message_cotisation_sans_code(intitule: str, montant: float) -> str:
    """Le refus dit à la gestionnaire ce qui arrive et quoi faire."""
    somme = f"{montant:.2f}".replace(".", ",")
    return (
        f"La cotisation « {intitule} » ({somme} €) n'a pas de code DSN : Martine ne "
        "saurait pas la déclarer, et elle manquerait aux organismes. La DSN n'est donc "
        "pas produite. Regardez cette ligne sur le bulletin : si elle n'a rien à y "
        "faire, corrigez-la à 0 ; sinon, signalez-la au support, qui lui donnera son code."
    )


def cotisations_sans_code_dsn(cotisation_lines: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Les cotisations d'un bulletin qui arrêteraient la DSN : `{libelle, montant}`.

    L'aperçu les montre avant que la gestionnaire ne demande le fichier. Une ligne
    sans montant n'y figure pas : elle n'a rien à déclarer (gratification de stage
    exonérée, rubrique à zéro).
    """
    sans_code: List[Dict[str, Any]] = []
    for ligne in cotisation_lines:
        if not isinstance(ligne, dict) or _declaree_ailleurs(ligne):
            continue
        montant = _montant_a_declarer(ligne)
        if montant and not _traduire(ligne, 0.0, 0.0):
            sans_code.append(
                {"libelle": str(ligne.get("libelle") or ligne.get("coti_id") or "?"), "montant": montant}
            )
    return sans_code


def _exoneration_jei_totale(lignes: List[Dict[str, Any]], avertissements: List[str]) -> bool:
    """Vrai si l'exonération JEI du bulletin couvre toute la part patronale.

    Seul ce cas se déclare en `014`, tel que le montrent les DSN de juillet à
    septembre 2026 de l'ancien logiciel. Une exonération partielle (rémunération
    au-delà de 4,5 SMIC, plafond annuel, taux réduit) n'a pas de modèle : les
    cotisations restent pleines et l'avertissement le dit.
    """
    exoneration = round(
        -sum(_parts(l)[2] for l in lignes if l.get("coti_id") == COTI_ID_EXONERATION_JEI), 2
    )
    if exoneration <= 0:
        return False
    part_patronale = round(
        sum(_parts(l)[2] for l in lignes if l.get("coti_id") in COTI_ID_EXONERES_JEI), 2
    )
    if abs(exoneration - part_patronale) <= 0.05:
        return True
    avertissements.append(
        f"Exonération JEI partielle ({exoneration:.2f} € sur {part_patronale:.2f} € de part "
        "patronale) : non déclarée en 014, cotisations déclarées pleines, à corriger à la main"
    )
    return False


def _exoneration_jei(ligne: Dict[str, Any]) -> List[LigneDsn]:
    """La vieillesse devient un `014` au taux salarial, maladie et famille disparaissent.

    Montant nul comme dans les DSN de référence : la part salariale restant due
    se paie au CTP 734, que le bordereau calcule depuis cette assiette et ce taux.
    """
    regle = REGLES.get(str(ligne.get("coti_id") or ""))
    if regle is None or regle.code != "076":
        return []
    assiette, _, _, taux_sal, _ = _parts(ligne)
    return [LigneDsn(CODE_EXONERATION_JEI, regle.base, assiette, 0.0, taux_sal)]


def _surcotisation(ligne: Dict[str, Any]) -> List[LigneDsn]:
    """Une ligne de surcotisation sous sa base 22 ou 24, qui en porte le montant.

    La vieillesse (076) garde assiette et taux, comme sur les bases 02 et 03 ;
    l'Agirc-Arrco (131) ne déclare que son montant, sans la part patronale à
    part (142, 146), qui ne sert qu'au contrôle de la réduction générale.
    """
    regle = REGLES[str(ligne.get("coti_id"))]
    assiette, sal, pat, taux_sal, taux_pat = _parts(ligne)
    montant = round(sal + pat, 2)
    if not montant:
        return []
    # Le moteur pose le montant de la base (22 : temps plein − réel ; 24 :
    # plafond − base 02) ; une ligne de tranche 2 n'en porte qu'une part.
    base = round(_flottant(ligne.get("assiette_base_dsn")) or abs(assiette), 2)
    if regle.code == CODE_AGIRC_ARRCO:
        return [LigneDsn(regle.code, regle.base, 0.0, montant, 0.0, assiette_de_base=base)]
    return [
        LigneDsn(
            regle.code,
            regle.base,
            round(assiette, 2),
            montant,
            abs(round(taux_sal + taux_pat, 6)),
            assiette_de_base=base,
        )
    ]


def _bases_specifiques(produites: List[LigneDsn], avertissements: List[str]) -> Dict[str, float]:
    """Montant des bases 22 et 24 : celui de la vieillesse (076) quand elle y est.

    Au forfait jours, la vieillesse de base (1,7 SMIC) et l'Agirc-Arrco (218 /
    jours du forfait) n'ont pas le même salaire temps plein ; une base ne porte
    qu'un montant : celui de la vieillesse, et l'aperçu le signale.
    """
    montants: Dict[str, float] = {}
    for code_base in (BASE_BRUTE_SPECIFIQUE, BASE_PLAFONNEE_SPECIFIQUE):
        vieillesse = [l.assiette_de_base for l in produites if l.base == code_base and l.code == "076"]
        complementaire = [l.assiette_de_base for l in produites if l.base == code_base and l.code == CODE_AGIRC_ARRCO]
        if vieillesse:
            montants[code_base] = max(vieillesse)
            if complementaire and abs(max(complementaire) - montants[code_base]) > 0.01:
                avertissements.append(
                    f"Retraite progressive : base {code_base} à {montants[code_base]:.2f} € pour la vieillesse, "
                    f"{max(complementaire):.2f} € pour l'Agirc-Arrco (salaires temps plein différents) : "
                    "seule la première est déclarée, à vérifier"
                )
        elif complementaire:
            montants[code_base] = max(complementaire)
    return montants


def _vieillesse_apprenti(ligne: Dict[str, Any], exoneree: float) -> Tuple[List[LigneDsn], float]:
    """La vieillesse d'un apprenti, scindée à l'assiette exonérée : le seul taux
    patronal sur la part exonérée, le taux plein au-delà (fiche net-entreprises
    n° 831). Rend aussi la part salariale exonérée de la ligne."""
    regle = REGLES[str(ligne.get("coti_id") or "")]
    assiette, sal, pat, taux_sal, taux_pat = _parts(ligne)
    part = min(exoneree, assiette)
    exoneration = round(part * taux_sal, 2)
    patronal = round(part * taux_pat, 2)
    reste = round(sal + pat - exoneration - patronal, 2)
    lignes: List[LigneDsn] = []
    if patronal:
        lignes.append(LigneDsn(regle.code, regle.base, round(part, 2), patronal, abs(taux_pat),
                               distincte=True, apprenti="exonere", assiette_de_base=assiette))
    if assiette - part > 0.005:
        lignes.append(LigneDsn(regle.code, regle.base, round(assiette - part, 2), reste,
                               abs(round(taux_sal + taux_pat, 6)), distincte=True, apprenti="reste",
                               assiette_de_base=assiette))
    return lignes, exoneration


def _taux_dsn(taux_fraction: float) -> str:
    """La DSN attend un taux en pourcentage, à trois décimales."""
    # Le taux s'écrit sans signe (CSL-00) : sur une régularisation, c'est le
    # montant qui porte le signe, jamais le taux.
    taux_fraction = abs(taux_fraction)
    if taux_fraction < 1e-12:
        return "0.000"
    pourcentage = taux_fraction * 100.0 if taux_fraction <= 1.0 else taux_fraction
    return f"{pourcentage:.3f}"


def _cumuler(lignes: List[LigneDsn]) -> List[LigneDsn]:
    """Fusionne les lignes de même code et même base, sauf celles marquées distinctes."""
    cumulees: Dict[Tuple[str, str, Optional[float]], LigneDsn] = {}
    ordre: List[LigneDsn] = []
    for ligne in lignes:
        if ligne.distincte:
            ordre.append(ligne)
            continue
        cle = (ligne.base, ligne.code, round(ligne.taux, 6) if ligne.par_taux else None)
        existante = cumulees.get(cle)
        if existante is None:
            cumulees[cle] = ligne
            ordre.append(ligne)
            continue
        if ligne.regularisation:
            existante.montant = round(existante.montant + ligne.montant, 2)
            existante.assiette = round(existante.assiette + ligne.assiette, 2)
            continue
        existante.montant = round(existante.montant + ligne.montant, 2)
        if ligne.par_taux:
            existante.assiette = round(existante.assiette + ligne.assiette, 2)
            continue
        existante.assiette = max(existante.assiette, ligne.assiette)
        existante.taux = round(existante.taux + ligne.taux, 6)
    return ordre


#: Codes que le cabinet déclare sans identifiant OPS (S21.G00.81.002) : la
#: cotisation individuelle Prévoyance (059) le refuse même — CCH-11 — et les
#: codes recouvrés par l'Agirc-Arrco (106, 131, 132 Apec) sont « non
#: concernés » par l'OPS au CT 2026. 142 et 146 sont, eux, des codes Urssaf.
CODES_SANS_OPS = {"059", "106", "109", "131", "132"}

#: Codes Agirc-Arrco déclarés par leur seul montant (assiette et taux « non
#: concernés » au CT 2026 hors réduction) — le 131 l'était déjà.
CODES_AGIRC_ARRCO_MONTANT_SEUL = {"132"}


def _exoneration_apprenti(
    produites: List[LigneDsn], lignes: List[Dict[str, Any]], exoneree: float, code: str
) -> float:
    """Le code d'exonération sur les bases 02 et 03, le 109, et le 131 net de
    la part salariale exonérée ; rend cette part (Quadra déclarait de même)."""
    for base in (BASE_PLAFONNEE, BASE_BRUT_DEPLAFONNE):
        produites.append(LigneDsn(code, base, round(exoneree, 2), 0.0, 0.0, distincte=True, apprenti="exonere"))
    produites.append(
        LigneDsn(CODE_EXONERATION_RETRAITE_APPRENTI, BASE_BRUT_DEPLAFONNE, round(exoneree, 2), 0.0, 0.0,
                 distincte=True)
    )
    retraite = 0.0
    for ligne in lignes:
        if str(ligne.get("coti_id") or "") in COTI_ID_RETRAITE_COMP_EXONEREE:
            assiette, _, _, taux_sal, _ = _parts(ligne)
            retraite += round(min(exoneree, assiette) * taux_sal, 2)
    agirc = next(
        (l for l in produites if l.code == CODE_AGIRC_ARRCO and l.base == BASE_PLAFONNEE), None
    )
    if agirc is not None and retraite:
        agirc.montant = round(agirc.montant - retraite, 2)
    return round(retraite, 2)


def _bloc_81(ligne: LigneDsn, default_ops: str, code_base: str) -> CotisationIndividuelleBlock:
    """Une cotisation individuelle (S21.G00.81) sous la base `code_base`."""
    rubriques = {"S21.G00.81.001": ligne.code}
    identifiant = ligne.ops_identifiant or default_ops
    if identifiant and ligne.code not in CODES_SANS_OPS:
        rubriques["S21.G00.81.002"] = identifiant
    if ligne.assiette:
        rubriques["S21.G00.81.003"] = f"{ligne.assiette:.2f}"
    rubriques["S21.G00.81.004"] = f"{ligne.montant:.2f}"
    rubriques["S21.G00.81.007"] = _taux_dsn(ligne.taux)
    if ligne.affiliation_id:
        rubriques["S21.G00.81.005"] = ligne.affiliation_id
    if ligne.apprenti:
        rubriques["_apprenti"] = ligne.apprenti
    return CotisationIndividuelleBlock(
        code=ligne.code,
        montant_assiette=ligne.assiette,
        montant_salarial=0.0,
        montant_patronal=ligne.montant,
        identifiant_affiliation=identifiant or ligne.affiliation_id,
        rubriques={**rubriques, "_base": code_base},
    )


#: Régularisations que Martine ne rattache pas à un mois passé : la réduction
#: générale exige, sous la même base 03, le SMIC retenu du mois (CCH-17 de
#: S21.G00.81), et la prévoyance une base 31 par affiliation (CCH-11 à 13).
#: Elles restent dans le mois déclaré, avec l'avis de l'aperçu.
COTI_ID_NON_RATTACHABLES = {"reduction_generale"}


def regularisation_rattachable(ligne: dict[str, Any]) -> bool:
    """La régularisation saisie avec une période peut-elle se déclarer à ses mois d'origine ?"""
    coti_id = str(ligne.get("coti_id") or "")
    if coti_id in COTI_ID_NON_RATTACHABLES or coti_id in COTI_ID_NON_INDIVIDUELS:
        return False
    if coti_id in {COTI_ID_EXONERATION_APPRENTI, COTI_ID_EXONERATION_JEI}:
        return False
    if _est_csg(ligne):
        return True
    traduites = _traduire(ligne, 0.0, 0.0)
    return bool(traduites) and all(t.base != BASE_PREVOYANCE for t in traduites)


def _est_csg(ligne: dict[str, Any]) -> bool:
    coti_id = str(ligne.get("coti_id") or "")
    libelle = str(ligne.get("libelle") or "").lower()
    return coti_id in {"csg_deductible", "csg_non_deductible", "crds"} or (
        not coti_id and ("csg" in libelle or "crds" in libelle)
    )


def _part_de_la_ligne(ligne: dict[str, Any], parts: int) -> list[dict[str, Any]]:
    """La régularisation coupée en `parts` mois : base, puis montants au centime,
    la dernière part portant le reste pour que la somme soit celle du bulletin."""
    assiette, sal, pat, taux_sal, taux_pat = _parts(ligne)
    par_base = ligne.get("base") is not None
    bases = repartir(assiette, parts)
    sortie: list[dict[str, Any]] = []
    for index, base in enumerate(bases):
        dernier = index == parts - 1
        if par_base:
            part_sal = round(sal - sum(round(b * taux_sal, 2) for b in bases[:-1]), 2) if dernier else round(base * taux_sal, 2)
            part_pat = round(pat - sum(round(b * taux_pat, 2) for b in bases[:-1]), 2) if dernier else round(base * taux_pat, 2)
        else:
            part_sal = repartir(sal, parts)[index]
            part_pat = repartir(pat, parts)[index]
        sortie.append(
            {
                **ligne,
                "base": base if par_base else ligne.get("base"),
                "montant_salarial": part_sal,
                "montant_patronal": part_pat,
            }
        )
    return sortie


def _separer_les_regularisations_rattachees(
    lignes: list[dict[str, Any]], periode: str, tmax: float, assiette_hs: float, norme: str
) -> tuple[list[dict[str, Any]], list[tuple[str, dict[str, Any]]]]:
    """(lignes du mois déclaré, [(mois d'origine, part de régularisation)])."""
    du_mois: list[dict[str, Any]] = []
    rattachees: list[tuple[str, dict[str, Any]]] = []
    for ligne in lignes:
        origine = periode_d_une_cotisation(ligne)
        if origine is None or not regularisation_rattachable(ligne):
            du_mois.append(ligne)
            continue
        passes, total = mois_passes(origine, periode)
        if not passes:
            du_mois.append(ligne)
            continue
        parts = _part_de_la_ligne(ligne, total)
        tous = mois_entre(*origine)
        for mois, part in zip(tous, parts):
            if mois in passes:
                rattachees.append((mois, part))
            else:
                du_mois.append(part)
    return du_mois, rattachees


def _csg_regularisee(lignes: list[dict[str, Any]]) -> list[LigneDsn]:
    """CSG et CRDS d'une régularisation d'un mois passé, sur la base 04.

    Comme `_csg_et_crds` : 072 au taux total, 079 pour la CRDS, que la ligne
    non déductible du bulletin comprend (0,50 % de son assiette).
    """
    assiette = csg = crds = 0.0
    for ligne in lignes:
        base, sal, pat, _, _ = _parts(ligne)
        montant = round(sal + pat, 2)
        coti_id = str(ligne.get("coti_id") or "")
        libelle = str(ligne.get("libelle") or "").lower()
        if coti_id == "crds":
            crds += montant
        elif coti_id == "csg_non_deductible" or "non déductible" in libelle or "non deductible" in libelle:
            part_crds = _arrondi(base * TAUX_CRDS)
            crds += part_crds
            csg += montant - part_crds
        else:
            csg += montant
        if abs(base) > abs(assiette):
            assiette = base
    return [
        LigneDsn(CODE_CSG, BASE_CSG, round(assiette, 2), round(csg, 2), TAUX_CSG_TOTAL, regularisation=True),
        LigneDsn(CODE_CRDS, BASE_CSG, round(assiette, 2), round(crds, 2), TAUX_CRDS, regularisation=True),
    ]


def _bases_rattachees(
    rattachees: list[tuple[str, dict[str, Any]]],
    tmax: float,
    assiette_hs: float,
    norme: str,
    default_ops: str,
    bases: list[BaseAssujettieBlock],
    cotisations: list[CotisationIndividuelleBlock],
) -> None:
    """Une base par mois d'origine et par code, ses cotisations dessous (CT § 2.2.2.5).

    La base porte l'écart d'assiette de la régularisation, signé ; ses dates sont
    celles du mois civil corrigé.
    """
    par_mois: dict[str, list[dict[str, Any]]] = {}
    for mois, ligne in rattachees:
        par_mois.setdefault(mois, []).append(ligne)
    for mois in sorted(par_mois):
        lignes = par_mois[mois]
        produites: list[LigneDsn] = []
        csg = [l for l in lignes if _est_csg(l)]
        if csg:
            produites.extend(_csg_regularisee(csg))
        for ligne in lignes:
            if _est_csg(ligne):
                continue
            for traduite in _traduire(ligne, tmax, assiette_hs, 0.0, norme):
                traduite.regularisation = True
                produites.append(traduite)
        produites = _cumuler(produites)
        debut, fin = bornes_du_mois(mois)
        codes = [c for c in ORDRE_BASES if any(l.base == c for l in produites)]
        codes += sorted({l.base for l in produites} - set(codes))
        for code in codes:
            lignes_base = [l for l in produites if l.base == code]
            assiette = max((l.assiette for l in lignes_base), key=abs, default=0.0)
            code_interne = f"{code}@{mois}"
            bases.append(
                BaseAssujettieBlock(
                    code=code_interne,
                    date_debut=debut,
                    date_fin=fin,
                    montant=round(assiette, 2),
                    rubriques={
                        "S21.G00.78.001": code,
                        "S21.G00.78.002": debut,
                        "S21.G00.78.003": fin,
                        "S21.G00.78.004": f"{assiette:.2f}",
                        "_rattachement": mois,
                    },
                )
            )
            cotisations.extend(_bloc_81(l, default_ops, code_interne) for l in lignes_base)


def _annee_declaree(periode: Optional[str], period_start: str) -> Optional[int]:
    """L'année du mois déclaré (« AAAA-MM »), sinon celle du début de la période,
    écrite « JJMMAAAA » en DSN."""
    for texte in (str(periode or "")[:4], str(period_start or "")[-4:], str(period_start or "")[:4]):
        if texte.isdigit() and 2000 <= int(texte) <= 2100:
            return int(texte)
    return None


def build_bases_and_cotisations(
    cotisation_lines: List[Dict[str, Any]],
    *,
    brut: float,
    period_start: str,
    period_end: str,
    require_codes: bool = False,
    default_ops: str = "",
    smic_retenu: Optional[float] = None,
    affiliation_ids: Optional[List[str]] = None,
    code_exoneration_apprenti: Optional[str] = None,
    norme: str = NORME_P26,
    periode: str | None = None,
) -> Tuple[List[BaseAssujettieBlock], List[CotisationIndividuelleBlock], List[str]]:
    """Bases assujetties et cotisations individuelles d'un bulletin.

    ``periode`` (« AAAA-MM ») : le mois principal déclaré. Une régularisation
    saisie avec une période antérieure s'y déclare rattachée, sous ses propres
    bases aux dates de chaque mois d'origine (``rattachement.py``). Sans lui,
    toute régularisation se fond dans le mois, comme avant le 10/11/2026.

    ``code_exoneration_apprenti`` (001, 002 ou 003, d'après le dispositif du
    contrat) : la part exonérée d'un apprenti se déclare comme le demande la
    fiche net-entreprises n° 831 — ce code sur les bases 02 et 03, la
    vieillesse scindée, le 109, le 131 net de l'exonération.

    ``smic_retenu`` alimente le composant S21.G00.79 type 01 sous la base 03 —
    le montant du SMIC pris pour la réduction générale, sans lequel déclarer le
    code 018 est refusé (CCH-17). ``affiliation_ids`` sont les identifiants
    techniques d'affiliation (S21.G00.70.012) du salarié, dans l'ordre : chaque
    cotisation 059 obtient sa propre base 31 qui référence le sien.
    """
    avertissements: List[str] = []
    lignes_valides = [l for l in cotisation_lines if isinstance(l, dict)]
    tmax = _tmax_applicable(lignes_valides, _annee_declaree(periode, period_start))
    assiette_hs = _assiette_heures_supplementaires(lignes_valides)
    lignes_exoneration = [l for l in lignes_valides if l.get("coti_id") == COTI_ID_EXONERATION_APPRENTI]
    exoneree = max((abs(_parts(l)[0]) for l in lignes_exoneration), default=0.0)
    exoneration_bulletin = round(abs(sum(_parts(l)[1] for l in lignes_exoneration)), 2)
    scinder = bool(code_exoneration_apprenti) and exoneree > 0
    exoneration_declaree = 0.0
    jei_totale = _exoneration_jei_totale(lignes_valides, avertissements)

    rattachees: list[tuple[str, dict[str, Any]]] = []
    if periode:
        lignes_valides, rattachees = _separer_les_regularisations_rattachees(
            lignes_valides, periode, tmax, assiette_hs, norme
        )

    produites: List[LigneDsn] = []
    for ligne in lignes_valides:
        coti_id = str(ligne.get("coti_id") or "")
        libelle = str(ligne.get("libelle") or "")
        if _declaree_ailleurs(ligne):
            continue
        if jei_totale and coti_id in COTI_ID_EXONERES_JEI:
            produites.extend(_exoneration_jei(ligne))
            continue
        if coti_id in COTI_ID_SURCOTISATION:
            produites.extend(_surcotisation(ligne))
            continue
        if scinder and REGLES.get(coti_id, Regle("", "")).code == "076":
            vieillesse, exoneration = _vieillesse_apprenti(ligne, exoneree)
            produites.extend(vieillesse)
            exoneration_declaree += exoneration
            continue
        est_regularisation = bool(ligne.get("regularisation"))
        # Une régularisation de la réduction générale ne redéclare pas le brut
        # en assiette : elle n'ajoute que son montant.
        traduites = _traduire(
            ligne, tmax, assiette_hs, 0.0 if est_regularisation else brut, norme
        )
        if est_regularisation:
            for traduite in traduites:
                traduite.regularisation = True
        if traduites:
            produites.extend(traduites)
            continue
        intitule = libelle or coti_id or "?"
        montant = _montant_a_declarer(ligne)
        if require_codes and montant:
            raise CotisationMappingError(message_cotisation_sans_code(intitule, montant))
        avertissements.append(f"Cotisation non traduite, ignorée : {intitule}")

    produites.extend(_csg_et_crds(lignes_valides))
    produites = _cumuler(produites)
    if exoneree > 0 and not scinder:
        avertissements.append(
            "Exonération salariale d'un apprenti sans dispositif de politique publique "
            "(S21.G00.40.008 : 64, 65 ou 81) : déclarée sans son code d'exonération"
        )
    if scinder:
        exoneration_declaree += _exoneration_apprenti(
            produites, lignes_valides, exoneree, str(code_exoneration_apprenti)
        )
        ecart = round(exoneration_bulletin - exoneration_declaree, 2)
        if abs(ecart) > 0.05:
            avertissements.append(
                f"Exonération salariale de l'apprenti : {ecart:.2f} € du bulletin non "
                "ventilés en DSN (vieillesse et retraite complémentaire seulement)"
            )

    # Montant de chaque base assujettie. La prévoyance (base 31) est traitée à
    # part : une base par cotisation 059, pas une base fourre-tout.
    lignes_prevoyance = [l for l in produites if l.base == BASE_PREVOYANCE]
    montants_base: Dict[str, float] = {}
    if brut > 0:
        montants_base[BASE_BRUT_DEPLAFONNE] = round(brut, 2)
    for ligne in produites:
        if ligne.base == BASE_PREVOYANCE:
            continue
        if ligne.base == BASE_BRUT_DEPLAFONNE and brut > 0:
            # L'assiette brute déplafonnée est le brut, jamais l'assiette d'une
            # ligne (une tranche A à 4 005 € la gonflait sur un brut de 3 750 €).
            continue
        if ligne.assiette_de_base:
            montants_base[ligne.base] = max(
                montants_base.get(ligne.base, 0.0), round(ligne.assiette_de_base, 2)
            )
        elif ligne.par_taux:
            # Base du forfait social : la somme des assiettes, une par taux.
            montants_base[ligne.base] = round(
                montants_base.get(ligne.base, 0.0) + ligne.assiette, 2
            )
        elif ligne.assiette:
            montants_base[ligne.base] = max(
                montants_base.get(ligne.base, 0.0), round(ligne.assiette, 2)
            )
        else:
            montants_base.setdefault(ligne.base, 0.0)

    montants_base.update(_bases_specifiques(produites, avertissements))

    bases: List[BaseAssujettieBlock] = []
    for code in ORDRE_BASES:
        if code not in montants_base:
            continue
        montant = montants_base[code]
        rubriques: Dict[str, Any] = {
            "S21.G00.78.001": code,
            "S21.G00.78.002": period_start,
            "S21.G00.78.003": period_end,
            "S21.G00.78.004": f"{montant:.2f}",
        }
        if code == BASE_BRUT_DEPLAFONNE and smic_retenu is not None:
            # Composant « 01 - montant du SMIC retenu pour la réduction
            # générale » : sa présence conditionne le droit de déclarer 018/106.
            rubriques["_composants_79"] = [
                {"type": "01", "montant": f"{float(smic_retenu):.2f}"}
            ]
        bases.append(
            BaseAssujettieBlock(
                code=code,
                date_debut=period_start,
                date_fin=period_end,
                montant=montant,
                rubriques=rubriques,
            )
        )

    cotisations: List[CotisationIndividuelleBlock] = []
    for base in bases:
        for ligne in produites:
            if ligne.base != base.code:
                continue
            cotisations.append(_bloc_81(ligne, default_ops, base.code))

    _bases_rattachees(rattachees, tmax, assiette_hs, norme, default_ops, bases, cotisations)

    # Une base 31 par cotisation 059, comme le cabinet : montant 0.00,
    # identifiant d'affiliation en 78.005, l'assiette réelle portée par un
    # composant 79 type 18, et la cotisation seule, sans identifiant OPS.
    #
    # Chaque identifiant d'affiliation déclaré au bloc 70 exige sa base 31
    # (CCH-13) : si le salarié a plus d'affiliations que le bulletin ne porte
    # de cotisations — typiquement une retraite supplémentaire que le moteur ne
    # calcule pas encore — les affiliations restantes reçoivent une base et une
    # cotisation 059 à zéro. C'est le manque du moteur rendu visible, pas
    # masqué : le montant juste remplacera le zéro, la structure ne bougera pas.
    lignes_31: List[Optional[LigneDsn]] = list(lignes_prevoyance)
    while affiliation_ids and len(lignes_31) < len(affiliation_ids):
        lignes_31.append(None)
    # Et jamais plus de bases 31 que d'affiliations déclarées : un identifiant
    # 78.005 sans bloc 70 correspondant est refusé (CCH-11/CCH-12). Quand le
    # bulletin porte plus de lignes 059 que le salarié n'a d'affiliations, le
    # surplus est replié sur la dernière — le rattachement fin ligne à ligne
    # relève du moteur, la structure suit les affiliations, comme le cabinet.
    if affiliation_ids and len(lignes_31) > len(affiliation_ids):
        garder = len(affiliation_ids) - 1
        surplus = [l for l in lignes_31[garder:] if l is not None]
        lignes_31 = lignes_31[:garder] + [
            LigneDsn(
                code="059",
                base=BASE_PREVOYANCE,
                montant=round(sum(l.montant for l in surplus), 2),
                assiette=surplus[0].assiette if surplus else 0.0,
                taux=0.0,
            )
        ]
    for index, ligne_ou_vide in enumerate(lignes_31):
        ligne = ligne_ou_vide or LigneDsn(
            code="059",
            base=BASE_PREVOYANCE,
            montant=0.0,
            assiette=0.0,
            taux=0.0,
        )
        if affiliation_ids and index < len(affiliation_ids):
            identifiant_affiliation = str(affiliation_ids[index])
        else:
            identifiant_affiliation = str(index + 1)
        code_interne = f"{BASE_PREVOYANCE}#{index}"
        bases.append(
            BaseAssujettieBlock(
                code=code_interne,
                date_debut=period_start,
                date_fin=period_end,
                montant=0.0,
                rubriques={
                    "S21.G00.78.001": BASE_PREVOYANCE,
                    "S21.G00.78.002": period_start,
                    "S21.G00.78.003": period_end,
                    "S21.G00.78.004": "0.00",
                    "S21.G00.78.005": identifiant_affiliation,
                    "_composants_79": [
                        {
                            "type": "18",
                            "montant": f"{(ligne.assiette or brut):.2f}",
                        }
                    ],
                },
            )
        )
        cotisations.append(
            CotisationIndividuelleBlock(
                code=ligne.code,
                montant_assiette=ligne.assiette,
                montant_salarial=0.0,
                montant_patronal=ligne.montant,
                identifiant_affiliation=identifiant_affiliation,
                rubriques={
                    "S21.G00.81.001": ligne.code,
                    "S21.G00.81.004": f"{ligne.montant:.2f}",
                    "S21.G00.81.007": _taux_dsn(ligne.taux),
                    "_base": code_interne,
                },
            )
        )

    return bases, cotisations, avertissements


def is_reduction_generale_code(code: str) -> bool:
    return (code or "").zfill(3) in REDUCTION_GENERALE_COT_CODES


def is_brut_base_code(code: str) -> bool:
    return (code or "").zfill(2) in BASE_ASSUJETTIE_BRUT_CODES
