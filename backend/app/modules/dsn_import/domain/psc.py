"""
Extraction mutuelle / prévoyance depuis une DSN (blocs affiliation + cotisations PSC).

Références norme DSN :
- S21.G00.15 : contrats collectifs mutuelle / prévoyance (établissement)
- S21.G00.70 : affiliation salarié (code option = pack, code population = catégorie)
- S21.G00.78 / S21.G00.81 : cotisations individuelles (code 059 = PSC)

Le contrat d'une affiliation se lit par ses liens (norme, 08/11) : 70.013 renvoie au 15.005 de
l'adhésion (organisme), 78.005 d'une base 31 renvoie au 70.012 de l'affiliation, et cette base porte
ses composants (79) et sa cotisation 059 (81). Une base sur le salaire (79.001 = 10 à 17, 19, 24 :
salaire brut, tranches, base spécifique) est une prévoyance ; une base forfaitaire seule (18, 20,
21) est la complémentaire santé. Les codes population (70.005) sont propres à chaque contrat
d'organisme : Cartol déclare « 841 » sur sa prévoyance et « ENSP » sur sa mutuelle, l'inverse des
listes fixes ; ils ne servent plus qu'en dernier repli, faute de lien.
"""

from __future__ import annotations

import math

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.modules.dsn_import.application.cumuls import extract_monthly_totals
from app.modules.dsn_import.domain.model import (
    AffiliationBlock,
    ContratBlock,
    IndividuBlock,
    OrganismePscBlock,
)
from app.modules.dsn_import.domain.normalize import map_statut_cadre
from app.modules.payroll.engine.legal_constants import PSS_MENSUEL_PAR_ANNEE

PSC_COTISATION_CODES = {"059", "031", "032", "033"}
MUTUELLE_ORGANISME_RE = re.compile(r"^(?:\d{9}|E\d)", re.IGNORECASE)
PREVOYANCE_ORGANISME_RE = re.compile(r"^P(?:I)?\d", re.IGNORECASE)

#: Dernier repli, faute de lien. « 841 » et « ENSP » retirés le 08/11 : ajoutés le 22/06 depuis la DSN
#: de Cartol lue à l'envers (841 y est la population de la prévoyance Groupama, ENSP celle de la mutuelle).
MUTUELLE_POPULATION_CODES = {"01", "MUT", "MUTUELLE"}
PREVOYANCE_POPULATION_CODES = {"056", "02", "PREV", "PREVOYANCE"}


@dataclass
class PscCotisationAmounts:
    montant_salarial: float = 0.0
    montant_patronal: float = 0.0
    base: float = 0.0
    code: str = "059"
    identifiant_affiliation: str = ""


@dataclass
class EmployeePscData:
    """Données PSC extraites pour un contrat salarié."""

    mutuelle_adhesion: bool = False
    prevoyance_adhesion: bool = False
    pack_couverture: Optional[str] = None
    code_option_dsn: Optional[str] = None
    code_population_dsn: Optional[str] = None
    reference_contrat_dsn: Optional[str] = None
    code_organisme_dsn: Optional[str] = None
    code_delegataire_dsn: Optional[str] = None
    mutuelle_amounts: Optional[PscCotisationAmounts] = None
    prevoyance_amounts: Optional[PscCotisationAmounts] = None
    prevoyance_lignes: List[Dict[str, Any]] = field(default_factory=list)
    mutuelle_lignes: List[Dict[str, Any]] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    #: Ce que la DSN déclare de la part employeur (voir `parts_declarees`), pour la
    #: répartition faite société par société (`mapping.repartir_selon_la_dsn`).
    parts_dsn: Dict[str, Any] = field(default_factory=dict)


#: S21.G00.81.001 « 071 - Contribution forfait social », sur la base S21.G00.78 « 05 -
#: Assiette du forfait social » (dsnpower, ouvert le 02/12/2026).
CODE_FORFAIT_SOCIAL = "071"
#: CSS L137-16 (Légifrance, ouvert le 02/12/2026) : « ce taux est fixé à 8 % pour les
#: contributions des employeurs destinées au financement des prestations complémentaires
#: de prévoyance » ; la santé en fait partie (mesure ci-dessous).
TAUX_FORFAIT_SOCIAL_PREVOYANCE = 0.08
#: S21.G00.79.001 de la base brute : « 04 - Contributions patronales destinées au
#: financement des prestations de prévoyance complémentaire », « 05 - ... de retraite
#: supplémentaire » (dsnpower, ouvert le 02/12/2026).
COMPOSANT_PREVOYANCE_PATRONALE = "04"
COMPOSANT_RETRAITE_SUPPLEMENTAIRE = "05"

PREVOYANCE_DEDUITE_A_VERIFIER = (
    "Prévoyance : part employeur déduite de la part de mutuelle, elle-même estimée (moitié de "
    "la formule de base) ; à vérifier sur les contrats de l'organisme"
)

PREVOYANCE_TRANCHES_A_VERIFIER = (
    "Prévoyance au-delà du plafond : un seul taux, tiré du montant du mois, juste pour ce "
    "salaire ; vérifier les taux par tranche (A et B) sur le contrat de l'organisme"
)

RETRAITE_SUPPLEMENTAIRE_ECARTEE = (
    "Retraite supplémentaire déclarée à part de la mutuelle et de la prévoyance : "
    "{total:.2f} € dont {employeur:.2f} € à la charge de l'employeur ; non reprise, "
    "à saisir sur la fiche si elle est due"
)


def _forfait_social_a_8(contrat: ContratBlock) -> Optional[float]:
    """L'assiette du forfait social à 8 % du contrat, ou None s'il n'y en a pas.

    Mesure du 02/12/2026 sur les DSN de janvier à septembre des six sociétés : elle égale
    la part employeur de la mutuelle et de la prévoyance des fiches tenues d'après les
    bulletins pour 226 salariés sur 237 (les autres : mois d'absence ou de régularisation)."""
    total, vu = 0.0, False
    for ver in contrat.versements:
        for ci in ver.cotisations_individuelles:
            if (ci.code or "").strip() != CODE_FORFAIT_SOCIAL or not ci.montant_assiette:
                continue
            montant = float(ci.montant_salarial or 0) + float(ci.montant_patronal or 0)
            if abs(montant / ci.montant_assiette - TAUX_FORFAIT_SOCIAL_PREVOYANCE) <= 0.005:
                total += float(ci.montant_assiette)
                vu = True
    return round(total, 2) if vu else None


def _composant_de_la_base_brute(contrat: ContratBlock, code: str) -> float:
    return round(
        sum(
            float(cb.montant or 0)
            for ver in contrat.versements
            for cb in ver.composants_base
            if (cb.code or "").strip() == code and not (cb.identifiant_affiliation or "").strip()
        ),
        2,
    )


#: 79.001 d'une base 31 : la tranche A (11), les tranches au-delà (B, C, D, 2).
COMPOSANT_TRANCHE_A = "11"


def _tranches_de_la_prevoyance(
    contrat: ContratBlock,
    prev_affs: List[AffiliationBlock],
    organismes_psc: Optional[List[OrganismePscBlock]],
) -> Dict[str, Any]:
    """Les tranches A et au-delà déclarées pour la prévoyance (composants 79 de sa base 31)
    et le contrat qui les porte (référence de l'adhésion, sinon option et population) : les
    salariés d'un même contrat ont les mêmes taux par tranche."""
    idents = {(a.identifiant_affiliation or "").strip() for a in prev_affs} - {""}
    tranche_a = tranche_b = 0.0
    for ver in contrat.versements:
        for cb in ver.composants_base:
            if (cb.identifiant_affiliation or "").strip() not in idents:
                continue
            code = (cb.code or "").strip()
            if code == COMPOSANT_TRANCHE_A:
                tranche_a += float(cb.montant or 0)
            elif code in COMPOSANTS_TRANCHES_HAUTES:
                tranche_b += float(cb.montant or 0)
    cle = None
    if prev_affs:
        # Une même adhésion couvre parfois plusieurs populations (cadres, non-cadres) aux
        # taux différents : la population (70.005) fait partie du contrat.
        aff = prev_affs[0]
        adhesion = _adhesion_de(aff, organismes_psc)
        reference = (adhesion.reference_contrat if adhesion and adhesion.reference_contrat else "") or (
            aff.code_option or "").strip()
        cle = f"{reference}|{(aff.code_population or '').strip()}"
    return {"tranche_a": round(tranche_a, 2), "tranche_b": round(tranche_b, 2), "contrat_prevoyance": cle}


def _retraite_supplementaire(
    amounts: List[PscCotisationAmounts], part_employeur: float
) -> Optional[PscCotisationAmounts]:
    """La cotisation 059 d'un contrat de retraite supplémentaire, reconnue à sa part employeur
    déclarée (composant 05) : le total vaut cette part (employeur seul) ou le double (parts
    égales). Comitech, cadres : 200,26 € pour 100,13 € ; Colorplast : 197,12 € pour 98,56 €.
    Le contrat déclare la tranche A comme une santé au pourcentage du plafond : il allait à la
    mutuelle (356,85 € au lieu de 156,59 €) ou à la prévoyance."""
    if part_employeur <= 0:
        return None
    candidats = [
        a for a in _nonzero_amounts(amounts)
        if any(abs(round(a.montant_salarial + a.montant_patronal, 2) - k * part_employeur) <= 0.02 for k in (1, 2))
    ]
    return candidats[0] if len(candidats) == 1 else None


def infer_pack_from_code_option(code_option: str, nb_enfants: int = 0, nb_adultes: int = 0) -> Optional[str]:
    """Infère isole / famille / duo depuis le code option DSN ou les ayants-droit."""
    code = (code_option or "").strip().upper()
    if not code and (nb_enfants > 0 or nb_adultes > 1):
        return "famille"
    if not code:
        return None

    if any(k in code for k in ("FAM", "FAMILLE", "UNIV", "UNIVERSEL")):
        return "famille"
    if any(k in code for k in ("ISO", "ISOL", "IND", "INDIV", "SALAR")):
        return "isole"
    if "DUO" in code or "COUPLE" in code:
        return "duo"
    if code in {"01", "1", "I"}:
        return "isole"
    if code in {"02", "2", "F"}:
        return "famille"
    if nb_enfants > 0 or nb_adultes > 1:
        return "famille"
    return "autre"


def _statut_from_population(code_population: str, contrat_statut: str) -> str:
    pop = (code_population or "").strip().upper()
    if pop in {"01", "CAD", "CADRE", "03", "04"}:
        return "Cadre"
    if pop in {"02", "NC", "NON", "ETAM", "05"}:
        return "Non-Cadre"
    return map_statut_cadre(contrat_statut)


def _is_prevoyance_organisme(code: str) -> bool:
    return bool(PREVOYANCE_ORGANISME_RE.match((code or "").strip()))


def _is_mutuelle_organisme(code: str) -> bool:
    clean = (code or "").strip()
    return bool(MUTUELLE_ORGANISME_RE.match(clean)) and not _is_prevoyance_organisme(clean)


#: 79.001 d'une base 31 : sur le salaire (prévoyance) ou forfaitaire (santé).
COMPOSANTS_SUR_SALAIRE = {"10", "11", "12", "13", "14", "15", "16", "17", "19", "24"}
COMPOSANTS_FORFAITAIRES = {"18", "20", "21"}
#: Tranches au-delà de la tranche A (B, C, D, D1, tranche 2) : seulement en prévoyance.
COMPOSANTS_TRANCHES_HAUTES = {"12", "13", "14", "15", "16", "24"}
#: Un forfait de santé reste sous ce montant (Cartol 29,64 à 158,25 ; Colorplast 29,24, 98,12).
SEUIL_BASE_DE_SALAIRE = 400.0
CODE_MUTUELLE_RE = re.compile(r"^\d{9}$")
CODE_INSTITUTION_PREVOYANCE_RE = re.compile(r"^P\d{4}$", re.IGNORECASE)


def _plafonds_du_contrat(contrat: ContratBlock) -> tuple[float, ...]:
    """Les plafonds mensuels qu'une DSN peut porter : celui de son année et celui de
    l'année d'avant (base de santé pas encore relevée). Celui d'une année à venir se
    prendrait pour un salaire du même montant. Sans période lisible, tous."""
    try:
        annee = int(str(contrat.periode_dsn or "")[:4])
    except ValueError:
        return tuple(PSS_MENSUEL_PAR_ANNEE.values())
    return tuple(
        PSS_MENSUEL_PAR_ANNEE[a] for a in (annee, annee - 1) if a in PSS_MENSUEL_PAR_ANNEE
    )


def _kind_par_composants(aff: AffiliationBlock, contrat: Optional[ContratBlock]) -> Optional[str]:
    """Le contrat d'une affiliation d'après les composants (79) de sa base 31, comparés au brut.

    Vu sur les DSN de 2026 (Cegid Quadra) : la santé se déclare en forfait (Cartol 79.001 = 20 à
    29,64 ; Colorplast 18 à 29,24) ou en pourcentage du plafond (Mont Blanc 18, Zone 404 11, à
    4 005,00 quel que soit le salaire) ; la prévoyance sur le salaire (11 = brut ou tranche A,
    13 = tranche B ; Colorplast déclare même son brut en 18). Donc : une tranche au-delà de A →
    prévoyance ; un forfait (18, 20, 21) → santé, sauf s'il porte une base de salaire (le brut, ou
    400 € et plus sans être le plafond) ; une base de salaire
    (10, 11, 17, 19) → prévoyance, sauf si c'est le plafond et pas le brut."""
    ident = (aff.identifiant_affiliation or "").strip()
    if not ident or contrat is None:
        return None
    composants = [
        cb
        for ver in contrat.versements
        for cb in ver.composants_base
        if (cb.identifiant_affiliation or "").strip() == ident
    ]
    montants = [(str(cb.code or "").strip(), abs(float(cb.montant or 0.0))) for cb in composants]
    if any(code in COMPOSANTS_TRANCHES_HAUTES and m > 0 for code, m in montants):
        return "prevoyance"
    utiles = [(code, m) for code, m in montants if m > 0 and code in COMPOSANTS_SUR_SALAIRE | COMPOSANTS_FORFAITAIRES]
    if not utiles:
        return None
    brut = _brut_from_contrat(contrat)
    code, principal = max(utiles, key=lambda x: x[1])
    egal_au_brut = brut > 0 and abs(principal - brut) <= max(1.0, 0.01 * brut)
    egal_au_plafond = any(abs(principal - pss) < 1.0 for pss in _plafonds_du_contrat(contrat))
    if code in COMPOSANTS_FORFAITAIRES:
        # Forfait : santé (petit forfait, pourcentage du plafond) ; une base de l'ordre d'un salaire
        # qui n'est pas le plafond est une prévoyance (Colorplast y déclare sa base de prévoyance).
        # Le plafond d'abord : Mont Blanc, 4 005,00 pour un brut de 3 984,00.
        if egal_au_plafond:
            return "mutuelle"
        if egal_au_brut or principal >= SEUIL_BASE_DE_SALAIRE:
            return "prevoyance"
        return "mutuelle"
    # Base de salaire (10, 11, 17, 19) : santé seulement si c'est le plafond et pas le brut (Zone 404).
    return "mutuelle" if egal_au_plafond and not egal_au_brut else "prevoyance"


def _adhesion_de(aff: AffiliationBlock, organismes_psc: Optional[List[OrganismePscBlock]]) -> Optional[OrganismePscBlock]:
    ident = (aff.identifiant_adhesion or "").strip()
    if not ident or not organismes_psc:
        return None
    return next((o for o in organismes_psc if (o.rang or "").strip() == ident), None)


def _kind_par_organisme(code: str) -> Optional[str]:
    """Code organisme du 15.002 : mutuelle sur 9 chiffres, institution de prévoyance « Pnnnn » ;
    société d'assurances et organisme non fédéré : les deux, rien n'en est déduit."""
    code = (code or "").strip()
    if CODE_MUTUELLE_RE.match(code):
        return "mutuelle"
    if CODE_INSTITUTION_PREVOYANCE_RE.match(code):
        return "prevoyance"
    return None


def _affiliation_kind(
    aff: AffiliationBlock,
    contrat: Optional[ContratBlock] = None,
    organismes_psc: Optional[List[OrganismePscBlock]] = None,
) -> str:
    kind = _kind_par_composants(aff, contrat)
    if kind:
        return kind
    adhesion = _adhesion_de(aff, organismes_psc)
    if adhesion is not None:
        kind = _kind_par_organisme(adhesion.code_organisme)
        if kind:
            return kind
    pop = (aff.code_population or "").strip().upper()
    if pop in PREVOYANCE_POPULATION_CODES:
        return "prevoyance"
    if pop in MUTUELLE_POPULATION_CODES:
        return "mutuelle"
    org = (aff.code_organisme or aff.reference_contrat or "").strip()
    if _is_prevoyance_organisme(org):
        return "prevoyance"
    if _is_mutuelle_organisme(org):
        return "mutuelle"
    return "unknown"


def _organisme_kind(org: OrganismePscBlock) -> str:
    # 15.004 (`code_nature`) dit si du personnel est couvert (01 oui, 02 non), pas la nature du
    # contrat : il classait « mutuelle » toute adhésion couvrant quelqu'un.
    kind = _kind_par_organisme(org.code_organisme)
    if kind:
        return kind
    ref = (org.reference_contrat or "").strip()
    if _is_prevoyance_organisme(ref):
        return "prevoyance"
    if _is_mutuelle_organisme(ref):
        return "mutuelle"
    return "unknown"


def _collect_psc_cotisations(contrat: ContratBlock) -> List[PscCotisationAmounts]:
    amounts: List[PscCotisationAmounts] = []
    for ver in contrat.versements:
        for cot in ver.cotisations:
            code = (cot.code or "").strip()
            if code in PSC_COTISATION_CODES or code.endswith("059"):
                if cot.montant_salarial or cot.montant_patronal:
                    amounts.append(
                        PscCotisationAmounts(
                            montant_salarial=cot.montant_salarial,
                            montant_patronal=cot.montant_patronal,
                            base=cot.base,
                            code=code,
                        )
                    )
        for ci in ver.cotisations_individuelles:
            code = (ci.code or "").strip()
            if code in PSC_COTISATION_CODES or code.endswith("059"):
                if ci.montant_salarial or ci.montant_patronal:
                    amounts.append(
                        PscCotisationAmounts(
                            montant_salarial=ci.montant_salarial,
                            montant_patronal=ci.montant_patronal,
                            base=ci.montant_assiette,
                            code=code,
                            identifiant_affiliation=(ci.identifiant_affiliation or "").strip(),
                        )
                    )
    return amounts


def _nonzero_amounts(amounts: List[PscCotisationAmounts]) -> List[PscCotisationAmounts]:
    return [a for a in amounts if a.montant_salarial or a.montant_patronal]


def _brut_from_contrat(contrat: ContratBlock) -> float:
    stub = IndividuBlock(contrats=[contrat])
    return float(extract_monthly_totals(stub).get("brut", 0.0) or 0.0)


def a_des_cotisations_psc(contrat: ContratBlock) -> bool:
    """Le mois porte des cotisations de mutuelle ou de prévoyance positives (pas une
    régularisation) et une base soumise."""
    montants = _nonzero_amounts(_collect_psc_cotisations(contrat))
    total = sum(a.montant_salarial + a.montant_patronal for a in montants)
    return bool(montants) and all(a.montant_salarial + a.montant_patronal > 0 for a in montants) and total > 0 and _base_de_cotisation(contrat) > 0


def _base_de_cotisation(contrat: ContratBlock) -> float:
    """La base brute Sécurité sociale déclarée (bloc S21.G00.78, code 03), sinon le brut
    du mois : le brut du mois compte l'indemnité d'activité partielle, qui n'est pas
    une base de cotisation (LEWIS, septembre : 2 350,55 € contre 1 916,60 € soumis ;
    le taux de prévoyance en sortait à 1,19 % au lieu de 1,46 %)."""
    base_03 = 0.0
    for ver in contrat.versements:
        bases = ver.rubriques.get("bases")
        if isinstance(bases, dict):
            try:
                base_03 += float(bases.get("03") or 0)
            except (TypeError, ValueError):
                pass
    return base_03 if base_03 > 0 else _brut_from_contrat(contrat)


def _classify_amounts_legacy(
    amounts: List[PscCotisationAmounts],
    affiliation: Optional[AffiliationBlock],
    statut: str,
) -> tuple[Optional[PscCotisationAmounts], Optional[PscCotisationAmounts]]:
    """Repli heuristique lorsque les affiliations ne suffisent pas."""
    if not amounts:
        return None, None

    org = affiliation.code_organisme if affiliation else ""
    if _is_mutuelle_organisme(org):
        return amounts[0], amounts[1] if len(amounts) > 1 else None
    if _is_prevoyance_organisme(org):
        return None, amounts[0]

    mutuelle: Optional[PscCotisationAmounts] = None
    prevoyance: Optional[PscCotisationAmounts] = None
    for amt in amounts:
        is_percent_like = (
            amt.base > 100
            and amt.montant_patronal > 0
            and amt.montant_patronal / amt.base < 0.15
        )
        if is_percent_like or (statut == "Cadre" and amt.base > 100 and not mutuelle):
            prevoyance = prevoyance or amt
        else:
            mutuelle = mutuelle or amt
    if mutuelle is None and prevoyance is None and amounts:
        mutuelle = amounts[0]
    return mutuelle, prevoyance


def _somme(amounts: List[PscCotisationAmounts]) -> Optional[PscCotisationAmounts]:
    if not amounts:
        return None
    return PscCotisationAmounts(
        montant_salarial=round(sum(a.montant_salarial for a in amounts), 2),
        montant_patronal=round(sum(a.montant_patronal for a in amounts), 2),
        base=max(a.base for a in amounts),
        code=amounts[0].code,
        identifiant_affiliation=amounts[0].identifiant_affiliation,
    )


def _split_amounts_by_affiliations(
    amounts: List[PscCotisationAmounts],
    mut_affs: List[AffiliationBlock],
    prev_affs: List[AffiliationBlock],
    statut: str,
    affiliation: Optional[AffiliationBlock],
) -> tuple[Optional[PscCotisationAmounts], Optional[PscCotisationAmounts]]:
    nonzero = _nonzero_amounts(amounts)
    # Chaque cotisation liée à son affiliation (78.005) va au contrat de cette affiliation.
    ids_mut = {(a.identifiant_affiliation or "").strip() for a in mut_affs} - {""}
    ids_prev = {(a.identifiant_affiliation or "").strip() for a in prev_affs} - {""}
    lies = [a for a in nonzero if a.identifiant_affiliation and a.identifiant_affiliation in ids_mut | ids_prev]
    if lies and len(lies) == len(nonzero):
        return (_somme([a for a in lies if a.identifiant_affiliation in ids_mut]),
                _somme([a for a in lies if a.identifiant_affiliation in ids_prev]))
    if mut_affs and prev_affs:
        if len(nonzero) >= 2:
            return nonzero[0], nonzero[1]
        if len(nonzero) == 1:
            return nonzero[0], None
        return None, None
    if mut_affs and not prev_affs:
        return (nonzero[0] if nonzero else None), None
    if prev_affs and not mut_affs:
        return None, (nonzero[0] if nonzero else None)
    return _classify_amounts_legacy(amounts, affiliation, statut)


def _enrich_organisme_from_etablissement(
    result: EmployeePscData,
    organismes_psc: Optional[List[OrganismePscBlock]],
    mut_affs: List[AffiliationBlock],
    prev_affs: List[AffiliationBlock],
) -> None:
    if not organismes_psc:
        return
    mut_orgs = [o for o in organismes_psc if _organisme_kind(o) == "mutuelle"]
    prev_orgs = [o for o in organismes_psc if _organisme_kind(o) == "prevoyance"]
    if mut_affs and mut_orgs and not result.code_organisme_dsn:
        org = mut_orgs[0]
        result.reference_contrat_dsn = result.reference_contrat_dsn or org.reference_contrat or None
        result.code_organisme_dsn = org.code_organisme or org.reference_contrat or None
    if prev_affs and prev_orgs and result.prevoyance_adhesion:
        org = prev_orgs[0]
        if not result.reference_contrat_dsn:
            result.reference_contrat_dsn = org.reference_contrat or None


PREVOYANCE_PLUSIEURS_CONTRATS = (
    "Plusieurs contrats de prévoyance (ou une retraite supplémentaire) déclarés : taux non "
    "repris, à saisir sur la fiche d'après les contrats des organismes"
)


def _montants_lies(
    amounts: List[PscCotisationAmounts], affs: List[AffiliationBlock]
) -> List[PscCotisationAmounts]:
    """Les cotisations non nulles rattachées (78.005) aux affiliations données."""
    ids = {(a.identifiant_affiliation or "").strip() for a in affs} - {""}
    return [a for a in _nonzero_amounts(amounts) if (a.identifiant_affiliation or "").strip() in ids]


def _repartition_mutuelle(
    total: PscCotisationAmounts, formules: List[PscCotisationAmounts]
) -> tuple[float, float, bool]:
    """(part salariale, part patronale, estimée ?) de la mutuelle (02/12/2026).

    La DSN ne déclare que le total de chaque formule (bloc S21.G00.81, code 059).
    « L'employeur assure au minimum la moitié du financement de la couverture
    collective à adhésion obligatoire » (CSS L911-7, III) : la moitié de la formule de
    base (la moins chère) à l'employeur, le reste (options famille) au salarié.
    Comitech et Colorplast, bulletins réels : isolé 58,47 € partagé, famille 98,12 €
    au salarié, redonnés au centime ; tout le total allait au salarié."""
    sal = round(float(total.montant_salarial or 0), 2)
    pat = round(float(total.montant_patronal or 0), 2)
    if pat > 0:
        return sal, pat, False
    montant_total = round(sal + pat, 2)
    base = min((round(a.montant_salarial + a.montant_patronal, 2) for a in formules), default=montant_total)
    base = min(base, montant_total) if base > 0 else montant_total
    employeur = math.ceil(round(base * 100) / 2) / 100
    return round(montant_total - employeur, 2), employeur, True


#: Avertissement : la DSN ne donne que le total de la cotisation de prévoyance.
PREVOYANCE_TOTAL_PARTAGE = (
    "Prévoyance : la DSN ne donne que le total ; taux partagé à parts égales entre "
    "salarié et employeur, à vérifier sur le contrat de l'organisme"
)


def _base_du_taux(prev_amounts: Optional[PscCotisationAmounts], brut: float) -> float:
    """La base sur laquelle le taux de prévoyance est tiré du montant déclaré."""
    if prev_amounts is not None and prev_amounts.base > 100:
        return round(prev_amounts.base, 2)
    return round(brut, 2)


def _build_prevoyance_lignes(
    prev_amounts: PscCotisationAmounts,
    statut: str,
    brut: float,
) -> List[Dict[str, Any]]:
    """Le taux de prévoyance du contrat, tiré du montant déclaré du mois (02/12/2026).

    Essai du premier bulletin sur une copie de LEWIS : les non-cadres (40 sur 41)
    n'avaient aucun taux (la paie prenait un taux par défaut, 0,465 % contre 0,73 %
    de chaque côté) ; le cadre avait tout le total en part salariale, calculé sur le
    brut mais appliqué au brut plafonné, et 1,5 % patronal en plus (contrat payé deux
    fois). Le taux est désormais montant ÷ brut du mois, sur le brut (il redonne le
    montant déclaré) ; un total seul est partagé à parts égales, à vérifier."""
    del statut  # même règle pour tous : la DSN donne le montant, pas le contrat
    base = _base_du_taux(prev_amounts, brut)
    if base <= 0:
        return []
    sal = float(prev_amounts.montant_salarial or 0)
    pat = float(prev_amounts.montant_patronal or 0)
    if sal <= 0 and pat <= 0:
        return []
    if pat <= 0:
        # Le parseur range le total déclaré (bloc S21.G00.81, code 059) en part salariale.
        sal = pat = sal / 2
    return [
        {
            "id": "prevoyance_dsn",
            "libelle": "Prévoyance (import DSN)",
            "salarial": round(sal / base, 6),
            "patronal": round(pat / base, 6),
            "forfait_social": 0.08,
            "base": "brut",
        }
    ]


def extract_psc_from_contrat(
    contrat: ContratBlock,
    organismes_psc: Optional[List[OrganismePscBlock]] = None,
) -> EmployeePscData:
    """Extrait mutuelle / prévoyance depuis affiliations et cotisations PSC du contrat."""
    result = EmployeePscData()
    amounts = _collect_psc_cotisations(contrat)
    retraite_employeur = _composant_de_la_base_brute(contrat, COMPOSANT_RETRAITE_SUPPLEMENTAIRE)
    retraite = _retraite_supplementaire(amounts, retraite_employeur)
    affiliations = list(contrat.affiliations)
    if retraite is not None:
        amounts = [a for a in amounts if a is not retraite]
        ident = (retraite.identifiant_affiliation or "").strip()
        if ident:
            affiliations = [a for a in affiliations if (a.identifiant_affiliation or "").strip() != ident]
        result.warnings.append(RETRAITE_SUPPLEMENTAIRE_ECARTEE.format(
            total=round(retraite.montant_salarial + retraite.montant_patronal, 2), employeur=retraite_employeur))
    kinds = [(_affiliation_kind(a, contrat, organismes_psc), a) for a in affiliations]
    mut_affs = [a for k, a in kinds if k == "mutuelle"]
    prev_affs = [a for k, a in kinds if k == "prevoyance"]
    affiliation = mut_affs[0] if mut_affs else (prev_affs[0] if prev_affs else (affiliations[0] if affiliations else None))

    if affiliation:
        adhesion = _adhesion_de(affiliation, organismes_psc)
        result.code_option_dsn = affiliation.code_option or None
        result.code_population_dsn = affiliation.code_population or None
        result.reference_contrat_dsn = affiliation.reference_contrat or (
            adhesion.reference_contrat if adhesion else None) or None
        result.code_organisme_dsn = affiliation.code_organisme or (
            adhesion.code_organisme if adhesion else None) or None
        result.code_delegataire_dsn = affiliation.code_delegataire or None
        result.pack_couverture = infer_pack_from_code_option(
            affiliation.code_option,
            affiliation.nb_enfants,
            affiliation.nb_adultes,
        )

    statut = map_statut_cadre(contrat.statut)
    mut_amt, prev_amt = _split_amounts_by_affiliations(
        amounts, mut_affs, prev_affs, statut, affiliation
    )
    brut = _base_de_cotisation(contrat)

    if mut_affs or mut_amt:
        if mut_amt and (mut_amt.montant_salarial or mut_amt.montant_patronal):
            result.mutuelle_adhesion = True
            result.mutuelle_amounts = mut_amt
            sal, pat, estimee = _repartition_mutuelle(mut_amt, _montants_lies(amounts, mut_affs))
            result.mutuelle_lignes = [
                {
                    "id": "mutuelle_dsn",
                    "libelle": "Mutuelle (import DSN)",
                    "montant_salarial": sal,
                    "montant_patronal": pat,
                    "part_patronale_soumise_a_csg": True,
                    **({"repartition_estimee": True} if estimee else {}),
                }
            ]
        elif mut_affs:
            result.mutuelle_adhesion = True
            result.warnings.append("Affiliation mutuelle sans montant DSN — formule à compléter")

    if prev_affs or prev_amt:
        if prev_amt and (prev_amt.montant_salarial or prev_amt.montant_patronal):
            result.prevoyance_adhesion = True
            result.prevoyance_amounts = prev_amt
            plusieurs = len(_montants_lies(amounts, prev_affs)) > 1
            result.prevoyance_lignes = [] if plusieurs else _build_prevoyance_lignes(prev_amt, statut, brut)
            if plusieurs:
                # Comitech, relecture du 02/12 : une retraite supplémentaire (5 % du brut)
                # additionnée à la prévoyance faisait retenir 155 € de trop au salarié.
                result.warnings.append(PREVOYANCE_PLUSIEURS_CONTRATS)
            elif not result.prevoyance_lignes:
                result.warnings.append(
                    "Prévoyance détectée — taux non dérivables (brut DSN absent), compléter la fiche"
                )
            elif not prev_amt.montant_patronal:
                result.warnings.append(PREVOYANCE_TOTAL_PARTAGE)
        elif prev_affs:
            result.prevoyance_adhesion = True
            result.warnings.append("Affiliation prévoyance sans montant DSN — taux à compléter")

    if affiliation and not result.mutuelle_adhesion and not result.prevoyance_adhesion:
        org = affiliation.code_organisme or affiliation.reference_contrat
        if _is_mutuelle_organisme(org):
            result.mutuelle_adhesion = True
            result.warnings.append("Affiliation mutuelle sans montant DSN — formule à compléter")
        elif _is_prevoyance_organisme(org):
            result.prevoyance_adhesion = True
            result.warnings.append("Affiliation prévoyance sans montant DSN — taux à compléter")

    _enrich_organisme_from_etablissement(result, organismes_psc, mut_affs, prev_affs)

    def _total(montants: Optional[PscCotisationAmounts]) -> float:
        return round(montants.montant_salarial + montants.montant_patronal, 2) if montants else 0.0

    result.parts_dsn = {
        "total_mutuelle": _total(result.mutuelle_amounts) if result.mutuelle_lignes else 0.0,
        "total_prevoyance": _total(result.prevoyance_amounts) if result.prevoyance_lignes else 0.0,
        "base_prevoyance": _base_du_taux(result.prevoyance_amounts, brut) if result.prevoyance_lignes else None,
        "employeur_8": _forfait_social_a_8(contrat),
        "composant_04": _composant_de_la_base_brute(contrat, COMPOSANT_PREVOYANCE_PATRONALE),
        "affiliee_prevoyance": bool(prev_affs),
        **_tranches_de_la_prevoyance(contrat, prev_affs, organismes_psc),
    }
    return result


def build_specificites_paie_psc(
    contrat: ContratBlock,
    organismes_psc: Optional[List[OrganismePscBlock]] = None,
) -> Dict[str, Any]:
    """Construit specificites_paie.mutuelle / prevoyance depuis la DSN."""
    psc = extract_psc_from_contrat(contrat, organismes_psc=organismes_psc)
    mutuelle: Dict[str, Any] = {"adhesion": psc.mutuelle_adhesion}
    prevoyance: Dict[str, Any] = {"adhesion": psc.prevoyance_adhesion}

    if psc.pack_couverture:
        mutuelle["pack_couverture"] = psc.pack_couverture
    if psc.mutuelle_lignes:
        mutuelle["lignes_specifiques"] = psc.mutuelle_lignes
    if psc.code_option_dsn or psc.code_organisme_dsn:
        mutuelle["dsn"] = {
            k: v
            for k, v in {
                "code_option": psc.code_option_dsn,
                "code_population": psc.code_population_dsn,
                "reference_contrat": psc.reference_contrat_dsn,
                "code_organisme": psc.code_organisme_dsn,
                "code_delegataire": psc.code_delegataire_dsn,
            }.items()
            if v
        }
    if psc.prevoyance_lignes:
        prevoyance["lignes_specifiques"] = psc.prevoyance_lignes
    if psc.prevoyance_adhesion and psc.reference_contrat_dsn:
        prevoyance["dsn"] = {
            "reference_contrat": psc.reference_contrat_dsn,
            "code_organisme": psc.code_organisme_dsn,
        }

    return {
        "mutuelle": mutuelle,
        "prevoyance": prevoyance,
        "_psc_meta": {
            "pack_couverture": psc.pack_couverture,
            "statut_categoriel": (
                "cadre" if map_statut_cadre(contrat.statut) == "Cadre" else "non_cadre"
            ),
            "warnings": psc.warnings,
            "parts_dsn": psc.parts_dsn,
        },
    }
