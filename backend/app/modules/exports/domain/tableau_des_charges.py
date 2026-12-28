"""Tableau des charges, au format de celui de Quadra.

Une ligne par cotisation et par taux (base, taux et montant : total, salarial, patronal),
un sous-total par caisse, l'impôt à la source par taux sous « DGFIP », le total général
et l'effectif payé (femmes, hommes). Demande d'Elsa du 03/11/2026 : l'export doit
ressembler, voire être identique, au « Tableau des charges » de Quadra.

Un bulletin copié de Quadra n'a pas toujours ses taux : le taux se retrouve alors sur
la ligne (montant / base). Deux lignes au même libellé mais à des taux différents
(maladie à 7 % et complément à 6 %) restent deux lignes, comme chez Quadra.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.modules.exports.domain.accounting_plan import (
    ORGANISME_IJSS,
    ORGANISME_INCONNU,
    ORGANISME_MUTUELLE,
    ORGANISME_PREVOYANCE,
    ORGANISME_RETRAITE,
    ORGANISME_RETRAITE_SUP,
    ORGANISME_URSSAF,
    ORGANISMES,
    resolve_organisme_from_coti_id,
)

ORGANISME_DGFIP = "DGFIP"
LIBELLE_DGFIP = "DGFIP — prélèvement à la source"
#: L'ordre des caisses du tableau de Quadra ; une caisse absente n'a pas de section.
ORDRE_DES_CAISSES = (
    ORGANISME_URSSAF,
    "URSSAF_SOLDE_TA",
    ORGANISME_RETRAITE,
    ORGANISME_DGFIP,
    ORGANISME_MUTUELLE,
    ORGANISME_PREVOYANCE,
    ORGANISME_RETRAITE_SUP,
    ORGANISME_IJSS,
    ORGANISME_INCONNU,
)


@dataclass
class LigneDeCharge:
    code: str
    libelle: str
    base: float = 0.0
    montant_salarial: float = 0.0
    montant_patronal: float = 0.0
    taux_salarial: Optional[float] = None
    taux_patronal: Optional[float] = None
    #: Salariés qui portent la ligne (format expert-comptable : « Nb salariés »).
    nb_salaries: int = 0
    coti_id: str = ""

    @property
    def montant_total(self) -> float:
        return round(self.montant_salarial + self.montant_patronal, 2)

    @property
    def taux_total(self) -> Optional[float]:
        if self.taux_salarial is None and self.taux_patronal is None:
            return None
        return round((self.taux_salarial or 0.0) + (self.taux_patronal or 0.0), 4)


@dataclass
class SectionDeCaisse:
    organisme: str
    libelle: str
    lignes: List[LigneDeCharge] = field(default_factory=list)

    @property
    def salarial(self) -> float:
        return round(sum(l.montant_salarial for l in self.lignes), 2)

    @property
    def patronal(self) -> float:
        return round(sum(l.montant_patronal for l in self.lignes), 2)

    @property
    def total(self) -> float:
        return round(self.salarial + self.patronal, 2)


@dataclass
class Effectif:
    """Des salariés comptés par sexe ; un sexe inconnu se dit, il ne disparaît pas."""

    total: int = 0
    femmes: int = 0
    hommes: int = 0

    @property
    def non_renseignes(self) -> int:
        return self.total - self.femmes - self.hommes


def compter_effectif(sexes: Iterable[Any]) -> Effectif:
    valeurs = [str(s or "").upper()[:1] for s in sexes]
    return Effectif(total=len(valeurs), femmes=valeurs.count("F"), hommes=valeurs.count("M"))


@dataclass
class TableauDesCharges:
    sections: List[SectionDeCaisse]
    payes: int
    femmes: int
    hommes: int
    #: Salariés sous contrat dans le mois, payés ou non (None : non compté).
    presents: Optional[Effectif] = None
    #: Total imprimé sur les bulletins moins total de leurs lignes : 0 en temps normal.
    #: Un écart se montre dans le tableau.
    ecart_salarial: float = 0.0
    ecart_patronal: float = 0.0

    @property
    def salarial(self) -> float:
        return round(sum(s.salarial for s in self.sections), 2)

    @property
    def patronal(self) -> float:
        return round(sum(s.patronal for s in self.sections), 2)

    @property
    def total(self) -> float:
        return round(self.salarial + self.patronal, 2)


def _nombre(valeur: Any) -> float:
    try:
        return float(valeur or 0.0)
    except (TypeError, ValueError):
        return 0.0


#: Réductions : Quadra imprime la base en positif et le taux à −100 %.
REDUCTIONS = frozenset({"reduction_generale", "reduction_generale_retraite"})
#: Lignes sans taux : forfait (mutuelle) ou base en heures (déduction patronale, 1,50 €/h).
SANS_TAUX = frozenset({"mutuelle", "deduction_hs_patronale", "exoneration_jei"})
#: Le solde de la taxe d'apprentissage se déclare et se paie en avril N+1 (DSN
#: de mars) : à part, pour que l'URSSAF du mois soit ce qui est dû ce mois-là
#: (Zone 404, 17/11).
ORGANISME_SOLDE_TA = "URSSAF_SOLDE_TA"
LIBELLE_SOLDE_TA = "Solde de la taxe d'apprentissage (déclaré et payé en avril N+1)"


def _taux_imprime(valeur: Any, *, en_fraction: bool = True) -> Optional[float]:
    """Un taux du bulletin, en pourcentage. Les cotisations le rangent en fraction
    (0,0315 pour 3,15 %) ; l'impôt à la source, déjà en pourcentage (4,5)."""
    if valeur is None or valeur == "":
        return None
    try:
        taux = float(valeur)
    except (TypeError, ValueError):
        return None
    return round(taux * 100.0 if en_fraction else taux, 4)


def _taux_retrouve(montant: float, base: float) -> Optional[float]:
    if not montant or not base:
        return None
    return montant / base * 100.0


def _taux_affiche(montant: float, base: float, nb_lignes: int) -> Optional[float]:
    """Le taux retrouvé d'une ligne agrégée : à 2 décimales s'il redonne le montant à un
    demi-centime près par bulletin (6 % et non 5,9999 %), sinon à 4 (0,016 %)."""
    retrouve = _taux_retrouve(montant, base)
    if retrouve is None:
        return None
    court = round(retrouve, 2)
    if abs(court * base / 100.0 - montant) <= 0.005 * max(nb_lignes, 1) + 1e-9:
        return court
    return round(retrouve, 4)


def _cle_de_taux(imprime: Optional[float], montant: float, base: float) -> Optional[float]:
    """Le taux qui distingue deux lignes : imprimé, sinon retrouvé (arrondi à 2 décimales,
    pour absorber l'arrondi au centime de chaque bulletin)."""
    if imprime is not None:
        return imprime
    retrouve = _taux_retrouve(montant, base)
    return None if retrouve is None else round(retrouve, 2)


def _meme_taux(reference: Optional[float], montant: float, base: float, nb_lignes: int) -> bool:
    """`reference` redonne-t-il le montant, à un centime d'arrondi près par bulletin ?"""
    return abs((reference or 0.0) * base / 100.0 - montant) <= 0.01 * max(nb_lignes, 1) + 1e-9


def _taux_de_reference(imprime: Optional[float], montant: float, base: float, nb_lignes: int) -> Optional[float]:
    """Le taux d'un groupe : à 2 décimales s'il redonne le montant, sinon celui du bulletin."""
    affiche = _taux_affiche(montant, base, nb_lignes)
    if affiche is None or affiche == round(affiche, 2):
        return affiche
    return imprime if imprime is not None else affiche


def _fusionner_les_arrondis(
    lignes: Dict[Tuple[Any, ...], LigneDeCharge],
    nombres: Dict[Tuple[Any, ...], int],
    salaries: Dict[Tuple[Any, ...], set],
    imprimes: Dict[Tuple[Any, ...], Tuple[bool, bool]],
) -> None:
    """Une seule ligne pour des taux qui ne diffèrent que par l'arrondi au centime.

    Le bulletin imprime le taux retrouvé du montant arrondi (réduction salariale sur heures
    sup : 11,3109 %, 11,3092 %…) : 43 lignes pour une même réduction en octobre 2026,
    quand Quadra n'en a qu'une à 11,31 %. Deux vrais taux (7 % et 6 %) restent deux lignes.
    """
    groupes: Dict[Tuple[Any, ...], List[Tuple[Any, ...]]] = {}
    for cle in lignes:
        if cle[0] != ORGANISME_DGFIP and (cle[3] is not None or cle[4] is not None):
            groupes.setdefault(cle[:3], []).append(cle)
    for cles in groupes.values():
        if len(cles) < 2:
            continue
        references: List[Tuple[Tuple[Any, ...], Optional[float], Optional[float]]] = []
        for cle in sorted(cles, key=lambda c: -abs(lignes[c].base)):
            ligne, nb = lignes[cle], nombres.get(cle, 1)
            cible = next(
                (r for r in references
                 if _meme_taux(r[1], ligne.montant_salarial, ligne.base, nb)
                 and _meme_taux(r[2], ligne.montant_patronal, ligne.base, nb)),
                None,
            )
            if cible is None:
                references.append((
                    cle,
                    _taux_de_reference(ligne.taux_salarial, ligne.montant_salarial, ligne.base, nb),
                    _taux_de_reference(ligne.taux_patronal, ligne.montant_patronal, ligne.base, nb),
                ))
                continue
            garde = lignes[cible[0]]
            garde.base += ligne.base
            garde.montant_salarial += ligne.montant_salarial
            garde.montant_patronal += ligne.montant_patronal
            nombres[cible[0]] = nombres.get(cible[0], 1) + nb
            # Le taux affiché est celui de la ligne entière, pas du plus gros bulletin.
            garde.taux_salarial = _taux_de_reference(cible[1], garde.montant_salarial, garde.base, nombres[cible[0]])
            garde.taux_patronal = _taux_de_reference(cible[2], garde.montant_patronal, garde.base, nombres[cible[0]])
            imprimes[cible[0]] = (True, True)
            salaries.setdefault(cible[0], set()).update(salaries.get(cle, set()))
            del lignes[cle]


def construire_tableau(bulletins: Iterable[Dict[str, Any]]) -> TableauDesCharges:
    """`bulletins` : {employee_id, cotisations_detail, pas: {base, taux, montant}, sexe} et,
    pour le contrôle, les totaux imprimés {cotisations_salariales, cotisations_patronales}."""
    lignes: Dict[Tuple[Any, ...], LigneDeCharge] = {}
    imprimes: Dict[Tuple[Any, ...], Tuple[bool, bool]] = {}
    nombres: Dict[Tuple[Any, ...], int] = {}
    salaries: Dict[Tuple[Any, ...], set] = {}
    sexes: Dict[str, Optional[str]] = {}
    ecarts = [0.0, 0.0]

    for bulletin in bulletins:
        for rang_part, (total, part) in enumerate((
            ("cotisations_salariales", "montant_salarial"), ("cotisations_patronales", "montant_patronal"),
        )):
            if bulletin.get(total) is not None:
                ecarts[rang_part] += _nombre(bulletin[total]) - sum(
                    _nombre(c.get(part)) for c in bulletin.get("cotisations_detail") or [] if isinstance(c, dict)
                )
        sexes[str(bulletin.get("employee_id"))] = bulletin.get("sexe")
        for coti in bulletin.get("cotisations_detail") or []:
            if not isinstance(coti, dict):
                continue
            sal, pat = _nombre(coti.get("montant_salarial")), _nombre(coti.get("montant_patronal"))
            if not sal and not pat:
                continue
            coti_id = str(coti.get("coti_id") or "")
            base = _nombre(coti.get("base"))
            if coti_id in REDUCTIONS:
                # La base de la ligne ventilée est son montant (la base imprimée est
                # celle de la réduction entière, en négatif sur un bulletin repris).
                base = -(sal + pat)
            libelle = str(coti.get("libelle") or "Cotisation")
            organisme = resolve_organisme_from_coti_id(coti.get("coti_id"), libelle)
            if coti_id == "taxe_apprentissage_solde":
                organisme = ORGANISME_SOLDE_TA
            ts, tp = _taux_imprime(coti.get("taux_salarial")), _taux_imprime(coti.get("taux_patronal"))
            if coti_id in SANS_TAUX or coti_id in REDUCTIONS:
                # Forfait, base en heures ou réduction (dont le « taux » imprimé est le
                # coefficient du salarié) : une seule ligne ; la réduction se relit à −100 %.
                ts = tp = None
                cle = (organisme, coti_id, libelle, None, None)
            elif ts is not None or tp is not None:
                # Un taux imprimé distingue seul la ligne : l'autre part, retrouvée,
                # porte l'arrondi au centime de chaque bulletin.
                cle = (organisme, coti_id, libelle, ts, tp)
            else:
                cle = (organisme, coti_id, libelle, _cle_de_taux(ts, sal, base), _cle_de_taux(tp, pat, base))
            ligne = lignes.setdefault(
                cle, LigneDeCharge(code=str(coti.get("code") or ""), libelle=libelle, coti_id=coti_id)
            )
            nombres[cle] = nombres.get(cle, 0) + 1
            salaries.setdefault(cle, set()).add(str(bulletin.get("employee_id")))
            ligne.base += base
            ligne.montant_salarial += sal
            ligne.montant_patronal += pat
            if ts is not None:
                ligne.taux_salarial = ts
            if tp is not None:
                ligne.taux_patronal = tp
            deja = imprimes.get(cle, (False, False))
            imprimes[cle] = (deja[0] or ts is not None, deja[1] or tp is not None)

        pas = bulletin.get("pas") or {}
        montant_pas = _nombre(pas.get("montant"))
        if montant_pas:
            taux = _taux_imprime(pas.get("taux"), en_fraction=False)
            cle = (ORGANISME_DGFIP, "pas", "Prélèvement à la source", taux, None)
            ligne = lignes.setdefault(cle, LigneDeCharge(code="", libelle="Prélèvement à la source", taux_salarial=taux))
            ligne.base += _nombre(pas.get("base"))
            ligne.montant_salarial += montant_pas
            salaries.setdefault(cle, set()).add(str(bulletin.get("employee_id")))
            imprimes[cle] = (True, False)

    _fusionner_les_arrondis(lignes, nombres, salaries, imprimes)

    sections: Dict[str, SectionDeCaisse] = {}
    for cle, ligne in lignes.items():
        organisme = cle[0]
        ligne.nb_salaries = len(salaries.get(cle, ()))
        ligne.base = round(ligne.base, 2)
        ligne.montant_salarial = round(ligne.montant_salarial, 2)
        ligne.montant_patronal = round(ligne.montant_patronal, 2)
        sal_imprime, pat_imprime = imprimes.get(cle, (False, False))
        sans_taux = cle[1] in SANS_TAUX
        if not sal_imprime:
            ligne.taux_salarial = None if sans_taux else _taux_affiche(ligne.montant_salarial, ligne.base, nombres.get(cle, 1))
        if not pat_imprime:
            ligne.taux_patronal = None if sans_taux else _taux_affiche(ligne.montant_patronal, ligne.base, nombres.get(cle, 1))
        libelle = (
            LIBELLE_DGFIP if organisme == ORGANISME_DGFIP
            else LIBELLE_SOLDE_TA if organisme == ORGANISME_SOLDE_TA
            else ORGANISMES.get(organisme, organisme)
        )
        sections.setdefault(organisme, SectionDeCaisse(organisme=organisme, libelle=libelle)).lignes.append(ligne)

    rang = {o: i for i, o in enumerate(ORDRE_DES_CAISSES)}
    ordonnees = sorted(sections.values(), key=lambda s: (rang.get(s.organisme, len(rang)), s.organisme))
    for section in ordonnees:
        if section.organisme == ORGANISME_DGFIP:
            section.lignes.sort(key=lambda l: l.taux_salarial or 0.0)
    payes = compter_effectif(sexes.values())
    return TableauDesCharges(
        sections=ordonnees, payes=payes.total, femmes=payes.femmes, hommes=payes.hommes,
        ecart_salarial=round(ecarts[0], 2) + 0.0, ecart_patronal=round(ecarts[1], 2) + 0.0,
    )
