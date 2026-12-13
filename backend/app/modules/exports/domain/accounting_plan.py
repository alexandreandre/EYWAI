"""Référentiel comptable paie — rattachement des cotisations aux organismes.

Le rattachement se fait sur `coti_id`, identifiant stable porté par chaque ligne
de cotisation du bulletin. Le libellé n'est utilisé qu'en dernier recours, pour
les rares lignes qui n'en portent pas (CSG sur participation).

Les comptes définis ici sont des défauts au plan comptable général. Chaque
société les surcharge en base (`accounting_mappings`) avec les comptes de son
cabinet — souvent à 8 chiffres et ventilés par organisme nommé.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

ORGANISME_URSSAF = "URSSAF"
ORGANISME_RETRAITE = "RETRAITE"
ORGANISME_RETRAITE_SUP = "RETRAITE_SUP"
ORGANISME_MUTUELLE = "MUTUELLE"
ORGANISME_PREVOYANCE = "PREVOYANCE"
# CSG/CRDS sur IJSS subrogées : la caisse verse les IJSS nettes de cette CSG,
# qui ne se paie donc pas à l'URSSAF ; elle réduit la somme à recevoir.
ORGANISME_IJSS = "IJSS"
ORGANISME_INCONNU = "INCONNU"

ORGANISMES: Dict[str, str] = {
    ORGANISME_URSSAF: "URSSAF",
    ORGANISME_RETRAITE: "Retraite complémentaire",
    ORGANISME_RETRAITE_SUP: "Retraite supplémentaire",
    ORGANISME_MUTUELLE: "Mutuelle",
    ORGANISME_PREVOYANCE: "Prévoyance",
    ORGANISME_IJSS: "IJSS subrogées",
    ORGANISME_INCONNU: "Organisme non rattaché",
}


@dataclass(frozen=True)
class AccountPair:
    """Couple de comptes d'un organisme : charge patronale et dette."""

    compte_charge: str
    compte_tiers: str


# coti_id → organisme. Recensé sur les bulletins de production de juin 2026.
COTI_TO_ORGANISME: Dict[str, str] = {
    # --- Recouvré par l'URSSAF ---
    "securite_sociale_maladie": ORGANISME_URSSAF,
    "allocations_familiales": ORGANISME_URSSAF,
    "assurance_chomage": ORGANISME_URSSAF,
    "ags": ORGANISME_URSSAF,
    "at_mp": ORGANISME_URSSAF,
    "retraite_secu_plafond": ORGANISME_URSSAF,
    "retraite_secu_deplafond": ORGANISME_URSSAF,
    "csg_deductible": ORGANISME_URSSAF,
    "csg_non_deductible": ORGANISME_URSSAF,
    "csa": ORGANISME_URSSAF,
    "fnal": ORGANISME_URSSAF,
    "dialogue_social": ORGANISME_URSSAF,
    "versement_mobilite": ORGANISME_URSSAF,
    "CFP": ORGANISME_URSSAF,
    "taxe_apprentissage": ORGANISME_URSSAF,
    "taxe_apprentissage_solde": ORGANISME_URSSAF,
    "forfait_social": ORGANISME_URSSAF,
    # Contribution 1 % CPF des titulaires de CDD, recouvrée par l'URSSAF.
    "cpf_cdd": ORGANISME_URSSAF,
    # Bulletins repris de l'ancien logiciel (Comitech, janvier à août 2026) :
    # « Sécu.Soc Plafonnée / Déplafonnée » et « Autres contrib. dues par empl. »
    # (FNAL, CSA, formation, taxe d'apprentissage… agrégés, tous recouvrés par
    # l'URSSAF).
    "vieillesse_plafonnee": ORGANISME_URSSAF,
    "vieillesse_deplafonnee": ORGANISME_URSSAF,
    # Retraite progressive : supplément de vieillesse sur un temps plein (CTP 288).
    "surcotisation_vieillesse_plafonnee": ORGANISME_URSSAF,
    "surcotisation_vieillesse_deplafonnee": ORGANISME_URSSAF,
    "autres_contributions": ORGANISME_URSSAF,
    # Allègements et exonérations : même organisme, montant négatif
    "reduction_generale": ORGANISME_URSSAF,
    # Part de la réduction générale que la DSN déclare en 106 (6,01 / T),
    # ventilée par l'OD (décision du 12/10/2026).
    "reduction_generale_retraite": ORGANISME_RETRAITE,
    "deduction_hs_patronale": ORGANISME_URSSAF,
    "reduction_hs_salariale": ORGANISME_URSSAF,
    "exoneration_apprenti_salariale": ORGANISME_URSSAF,
    # Jeune entreprise innovante : l'exonération des cotisations patronales
    # réduit ce qui est dû à l'URSSAF (Zone 404, 17/11 : l'URSSAF du tableau
    # par caisse gardait les cotisations pleines).
    "exoneration_jei": ORGANISME_URSSAF,
    # --- Retraite complémentaire (AGIRC-ARRCO) ---
    "retraite_comp_t1": ORGANISME_RETRAITE,
    "retraite_comp_t2": ORGANISME_RETRAITE,
    "ceg_t1": ORGANISME_RETRAITE,
    "ceg_t2": ORGANISME_RETRAITE,
    "cet": ORGANISME_RETRAITE,
    "apec": ORGANISME_RETRAITE,
    # Retraite progressive : complémentaire sur un temps plein (ANI, art. 75).
    "surcotisation_retraite_comp_t1": ORGANISME_RETRAITE,
    "surcotisation_retraite_comp_t2": ORGANISME_RETRAITE,
    "surcotisation_ceg_t1": ORGANISME_RETRAITE,
    "surcotisation_ceg_t2": ORGANISME_RETRAITE,
    "surcotisation_cet": ORGANISME_RETRAITE,
    "surcotisation_apec": ORGANISME_RETRAITE,
    # --- Retraite supplémentaire ---
    "retraite_sup": ORGANISME_RETRAITE_SUP,
    "retraite_supplementaire": ORGANISME_RETRAITE_SUP,
    # --- Santé et prévoyance ---
    "mutuelle": ORGANISME_MUTUELLE,
    "prevoyance_cadre": ORGANISME_PREVOYANCE,
    "prevoyance_non_cadre": ORGANISME_PREVOYANCE,
    "prevoyance": ORGANISME_PREVOYANCE,
}

# Comptes par défaut au PCG. Surchargés par société en base.
DEFAULT_ACCOUNTS: Dict[str, AccountPair] = {
    ORGANISME_URSSAF: AccountPair(compte_charge="645100", compte_tiers="431000"),
    ORGANISME_RETRAITE: AccountPair(compte_charge="645300", compte_tiers="437200"),
    ORGANISME_RETRAITE_SUP: AccountPair(compte_charge="645301", compte_tiers="437800"),
    ORGANISME_MUTUELLE: AccountPair(compte_charge="645242", compte_tiers="437020"),
    ORGANISME_PREVOYANCE: AccountPair(compte_charge="645241", compte_tiers="437400"),
    # Jamais de part patronale : seul le compte de tiers sert (voir FAMILLE_IJSS).
    ORGANISME_IJSS: AccountPair(compte_charge="438700", compte_tiers="438700"),
}

# Éléments du bulletin qui ne sont pas des cotisations.
# Un compte vide signifie que l'élément n'a pas de compte de ce côté.
ELEMENT_ACCOUNTS: Dict[str, AccountPair] = {
    "salaire_brut": AccountPair(compte_charge="641000", compte_tiers=""),
    "prime_soumise": AccountPair(compte_charge="641100", compte_tiers=""),
    # 421 « Personnel — rémunérations dues », et non 425 « avances et acomptes »
    "net_a_payer": AccountPair(compte_charge="", compte_tiers="421000"),
    "pas": AccountPair(compte_charge="", compte_tiers="442000"),
    "saisie_opposition": AccountPair(compte_charge="", compte_tiers="427000"),
    "acompte": AccountPair(compte_charge="", compte_tiers="425000"),
    "avance": AccountPair(compte_charge="", compte_tiers="425200"),
    "pret_employeur": AccountPair(compte_charge="", compte_tiers="274000"),
    "note_de_frais": AccountPair(compte_charge="", compte_tiers="428625"),
    "indemnite_transport": AccountPair(compte_charge="648000", compte_tiers=""),
    "indemnite_de_transport": AccountPair(compte_charge="648000", compte_tiers=""),
}

# --- Familles d'éléments hors cotisations -----------------------------------
#
# Les éléments hors brut (primes non soumises, retenues) n'ont pas d'identifiant
# stable : `prime_id` est fabriqué depuis le libellé libre saisi par la RH, si
# bien qu'on trouve en base « indemnité_de_transport » et « indemnite_de_transport »
# pour la même chose, et un identifiant par salarié pour les prêts
# (« contrat_de_pret_<nom> »).
#
# Le rattachement passe donc par une famille : une clé stable, sans nom propre,
# vers laquelle on normalise le libellé. C'est cette famille qui porte les
# comptes, jamais le libellé.
#
# Une famille sans compte par défaut est volontaire : le compte dépend du plan
# du cabinet et sera paramétré par société. L'export refusera de sortir tant
# qu'il manque, plutôt que d'inventer une imputation.

FAMILLE_TRANSPORT = "indemnite_transport"
FAMILLE_PANIER = "panier"
FAMILLE_CANTINE = "cantine"
FAMILLE_PRET = "pret_employeur"
FAMILLE_AVANCE_PARTICIPATION = "avance_participation"
FAMILLE_NOTE_DE_FRAIS = "note_de_frais"
FAMILLE_IJSS = "ijss"
FAMILLE_PARTICIPATION = "participation"
FAMILLE_PARTICIPATION_PEE = "participation_pee"
FAMILLE_ACOMPTE_VERSE = "acompte_verse"
FAMILLE_SAISIE = "saisie_opposition"
FAMILLE_ACTIVITE_PARTIELLE = "activite_partielle"
FAMILLE_PPV = "prime_partage_valeur"
FAMILLE_INDEMNITE_RUPTURE = "indemnite_rupture"
# Report d'un net négatif, trop-perçu repris : la somme retenue éteint ce que
# le salarié devait déjà sur son compte de rémunérations — le compte du net.
FAMILLE_REGULARISATION_NET = "regularisation_net"
# Retenues du module Avances et du module Prêts : posées depuis le bulletin,
# jamais devinées depuis un libellé.
FAMILLE_AVANCE = "avance_salaire"
FAMILLE_INTERETS_PRET = "interets_pret_employeur"
# L'avantage entre au brut et sort du net sans être versé. Sa contrepartie dépend
# du plan de chaque société : aucun compte par défaut, l'export le réclame.
FAMILLE_AVANTAGE_EN_NATURE = "avantage_en_nature"
# Part non soumise de l'indemnité complémentaire de prévoyance (Quadra : NPRV,
# compte 64900000 à LEWIS et Mont Blanc). Pas de compte par défaut : il dépend
# du plan de chaque société, l'OD le réclame tant qu'il n'est pas posé.
FAMILLE_INDEMNITE_PREVOYANCE = "indemnite_prevoyance"
FAMILLE_INCONNUE = "INCONNUE"

# Familles déjà portées par un autre champ du bulletin : ne pas les reprendre
# depuis les saisies mensuelles, sous peine de double comptage.
# `synthese_net.acompte_verse` agrège les acomptes, les saisies sur salaire et
# les régularisations du net ; les notes de frais remboursées sont dans les
# éléments non soumis du bulletin.
FAMILLES_DEJA_COUVERTES = frozenset(
    {
        FAMILLE_ACOMPTE_VERSE,
        FAMILLE_SAISIE,
        FAMILLE_PRET,
        FAMILLE_NOTE_DE_FRAIS,
        FAMILLE_REGULARISATION_NET,
    }
)

# Préfixes normalisés (minuscules, sans accents) → famille.
# L'ordre compte : le premier préfixe qui correspond gagne.
_FAMILLE_PREFIXES = (
    ("avance participation", FAMILLE_AVANCE_PARTICIPATION),
    ("acompte sur participation", FAMILLE_AVANCE_PARTICIPATION),
    ("acompte participation", FAMILLE_AVANCE_PARTICIPATION),
    ("contrat de pret", FAMILLE_PRET),
    ("remboursement pret", FAMILLE_PRET),
    ("indemnite de transport", FAMILLE_TRANSPORT),
    ("remboursement transport", FAMILLE_TRANSPORT),
    ("remboursement frais de transport", FAMILLE_TRANSPORT),
    ("prime de transport", FAMILLE_TRANSPORT),
    ("indemnite de panier", FAMILLE_PANIER),
    ("paniers jours", FAMILLE_PANIER),
    ("paniers repas", FAMILLE_PANIER),
    ("panier", FAMILLE_PANIER),
    ("remise cantine", FAMILLE_CANTINE),
    ("cantine", FAMILLE_CANTINE),
    ("remboursement de notes de frais", FAMILLE_NOTE_DE_FRAIS),
    ("remboursement note de frais", FAMILLE_NOTE_DE_FRAIS),
    ("rbst note de frais", FAMILLE_NOTE_DE_FRAIS),
    ("rbst notes de frais", FAMILLE_NOTE_DE_FRAIS),
    # Note de frais validée, versée avec la paie : « remb_<type>_<date> ».
    ("remb ", FAMILLE_NOTE_DE_FRAIS),
    ("ijss", FAMILLE_IJSS),
    # Libellés Quadra (« Ind.Comple.prévoyance patronal ») et libellés en clair.
    ("ind.comple.prevoyance", FAMILLE_INDEMNITE_PREVOYANCE),
    ("ind.complem.prevoyance", FAMILLE_INDEMNITE_PREVOYANCE),
    ("indemnite complementaire de prevoyance", FAMILLE_INDEMNITE_PREVOYANCE),
    ("indemnite complementaire prevoyance", FAMILLE_INDEMNITE_PREVOYANCE),
    ("indemnite de prevoyance", FAMILLE_INDEMNITE_PREVOYANCE),
    ("complement prevoyance", FAMILLE_INDEMNITE_PREVOYANCE),
    ("indemnite activite partielle", FAMILLE_ACTIVITE_PARTIELLE),
    ("prime de partage de la valeur", FAMILLE_PPV),
    ("prime partage de la valeur", FAMILLE_PPV),
    ("prime partage valeur", FAMILLE_PPV),
    ("ppv", FAMILLE_PPV),
    ("indemnite legale de licenciement", FAMILLE_INDEMNITE_RUPTURE),
    ("indemnite de licenciement", FAMILLE_INDEMNITE_RUPTURE),
    ("indemnite conventionnelle de licenciement", FAMILLE_INDEMNITE_RUPTURE),
    ("indemnite de rupture", FAMILLE_INDEMNITE_RUPTURE),
    ("report nap", FAMILLE_REGULARISATION_NET),
    ("trop-percu", FAMILLE_REGULARISATION_NET),
    ("trop percu", FAMILLE_REGULARISATION_NET),
    # Toute saisie, quel que soit le créancier nommé à la suite.
    ("saisie", FAMILLE_SAISIE),
    # Après les avances et acomptes de participation, qui sont autre chose.
    ("participation", FAMILLE_PARTICIPATION),
    ("acompte", FAMILLE_ACOMPTE_VERSE),
)

# Comptes par défaut des familles. Une famille absente doit être paramétrée par
# société avant que l'OD puisse sortir — on ne devine pas une imputation.
FAMILY_ACCOUNTS: Dict[str, AccountPair] = {
    FAMILLE_TRANSPORT: AccountPair(compte_charge="648000", compte_tiers=""),
    FAMILLE_PRET: AccountPair(compte_charge="", compte_tiers="274000"),
    FAMILLE_NOTE_DE_FRAIS: AccountPair(compte_charge="", compte_tiers="428625"),
    # La participation de l'exercice précédent a été provisionnée à sa clôture :
    # son versement éteint la dette 424, il ne crée pas de charge.
    FAMILLE_PARTICIPATION: AccountPair(compte_charge="", compte_tiers="424000"),
    # Compte provisoire pour la part placée sur un plan d'épargne : à confirmer
    # avec le cabinet, l'OD de référence n'en comporte aucune.
    FAMILLE_PARTICIPATION_PEE: AccountPair(compte_charge="", compte_tiers="424600"),
    FAMILLE_AVANCE_PARTICIPATION: AccountPair(compte_charge="", compte_tiers="425300"),
    FAMILLE_ACOMPTE_VERSE: AccountPair(compte_charge="", compte_tiers="425100"),
    FAMILLE_SAISIE: AccountPair(compte_charge="", compte_tiers="427000"),
    # L'indemnité d'activité partielle est un complément de rémunération : 6414
    # « Indemnités et avantages divers ». À confirmer avec le cabinet, aucune OD
    # de référence n'en comporte.
    FAMILLE_ACTIVITE_PARTIELLE: AccountPair(compte_charge="641400", compte_tiers=""),
    # Comptes du PCG, à confirmer avec chaque comptable : aucune OD de référence
    # n'en comporte. Une société les surcharge par une ligne de mapping portant
    # le nom de la famille.
    FAMILLE_PPV: AccountPair(compte_charge="641300", compte_tiers=""),
    FAMILLE_INDEMNITE_RUPTURE: AccountPair(compte_charge="641400", compte_tiers=""),
    FAMILLE_INTERETS_PRET: AccountPair(compte_charge="762400", compte_tiers=""),
    FAMILLE_IJSS: AccountPair(compte_charge="", compte_tiers="438700"),
    FAMILLE_AVANCE: AccountPair(compte_charge="", compte_tiers="425200"),
    FAMILLE_REGULARISATION_NET: AccountPair(compte_charge="", compte_tiers="421000"),
}

# Famille → rubrique de mapping, quand le paramétrage la nomme autrement.
FAMILY_MAPPING_ALIASES: Dict[str, str] = {
    FAMILLE_ACOMPTE_VERSE: "acompte_salaire",
    FAMILLE_REGULARISATION_NET: "net_a_payer",
}


def _normalize_libelle(libelle: str) -> str:
    """Minuscules, sans accents, espaces réduits — pour comparer des libellés
    saisis à la main, qui varient en casse et en accentuation."""
    import unicodedata

    sans_accents = "".join(
        c
        for c in unicodedata.normalize("NFD", libelle or "")
        if unicodedata.category(c) != "Mn"
    )
    return " ".join(sans_accents.lower().replace("_", " ").split())


def resolve_element_family(libelle: str, prime_id: Optional[str] = None) -> str:
    """Rattache un élément hors brut à sa famille comptable.

    Le libellé et l'identifiant sont tous deux du texte libre : on les normalise
    et on cherche un préfixe connu. Retourne `INCONNUE` si rien ne correspond —
    l'appelant doit le signaler, pas choisir un compte au hasard.
    """
    for candidat in (libelle, prime_id or ""):
        normalise = _normalize_libelle(candidat)
        if not normalise:
            continue
        for prefixe, famille in _FAMILLE_PREFIXES:
            if normalise.startswith(prefixe):
                return famille
    return FAMILLE_INCONNUE


def default_accounts_for_family(famille: str) -> Optional[AccountPair]:
    """Comptes par défaut d'une famille, ou None si elle doit être paramétrée."""
    return FAMILY_ACCOUNTS.get(famille)


# Repli par libellé, pour les lignes sans coti_id.
_LIBELLE_FALLBACK = (
    # Avant « CSG » : la CSG sur IJSS n'est pas due à l'URSSAF.
    ("IJSS", ORGANISME_IJSS),
    # Avant « PREV » et « RETRAITE » : « CSG/CRDS SUR PREV PATRONALE »,
    # « FORFAIT SOCIAL 8% PREV CADRE », « Retraite Sécurité sociale
    # plafonnée » sont dus à l'URSSAF.
    ("CSG", ORGANISME_URSSAF),
    ("CRDS", ORGANISME_URSSAF),
    ("URSSAF", ORGANISME_URSSAF),
    ("FORFAIT SOCIAL", ORGANISME_URSSAF),
    ("SECURITE SOCIALE", ORGANISME_URSSAF),
    ("SÉCURITÉ SOCIALE", ORGANISME_URSSAF),
    ("SECU", ORGANISME_URSSAF),
    ("SÉCU", ORGANISME_URSSAF),
    # Lignes des bulletins repris de Quadra (code « autre »).
    ("JEI", ORGANISME_URSSAF),
    ("REDUCTION HS", ORGANISME_URSSAF),
    ("RÉDUCTION HS", ORGANISME_URSSAF),
    ("TAXE D'APPRENTISSAGE", ORGANISME_URSSAF),
    ("AGIRC", ORGANISME_RETRAITE),
    ("ARRCO", ORGANISME_RETRAITE),
    ("RETRAITE SUPP", ORGANISME_RETRAITE_SUP),
    ("RETRAITE", ORGANISME_RETRAITE),
    ("PREVOYANCE", ORGANISME_PREVOYANCE),
    ("PRÉVOYANCE", ORGANISME_PREVOYANCE),
    ("PREV ", ORGANISME_PREVOYANCE),
    ("MUTUELLE", ORGANISME_MUTUELLE),
)


#: Identifiants qui ne disent rien de la caisse (lignes reprises de l'ancien
#: logiciel) : le libellé décide.
CODES_GENERIQUES = frozenset({"autre"})


def resolve_organisme_from_coti_id(
    coti_id: Optional[str], libelle: str = ""
) -> str:
    """Rattache une ligne de cotisation à son organisme.

    `coti_id` prime toujours. Le libellé n'est consulté que si l'identifiant est
    absent — cas de la CSG sur participation, observé en production — ou
    générique (« autre », lignes reprises de Quadra).
    Retourne `INCONNU` si rien ne correspond : l'appelant doit le signaler, pas
    l'absorber.
    """
    if coti_id and coti_id not in CODES_GENERIQUES:
        return COTI_TO_ORGANISME.get(coti_id, ORGANISME_INCONNU)

    upper = (libelle or "").upper()
    for marqueur, organisme in _LIBELLE_FALLBACK:
        if marqueur in upper:
            return organisme
    return ORGANISME_INCONNU


def default_accounts_for(organisme: str) -> Optional[AccountPair]:
    """Comptes par défaut d'un organisme, ou None s'il n'est pas rattaché."""
    return DEFAULT_ACCOUNTS.get(organisme)
