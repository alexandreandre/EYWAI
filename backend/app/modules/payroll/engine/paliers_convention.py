"""Plan conventionnel des jours d'arrêt : quel jour est maintenu, à quel taux.

Pur, sans base. Les arrêts connus du salarié (lus aux calendriers, de l'année
d'avant jusqu'au mois du bulletin) sont rejoués dans l'ordre, avec le barème de
la société (conception du 24/10/2026) :

- un arrêt est une chaîne de demandes de même nature séparées de 2 jours de
  reprise au plus (`prolongation_arret`) : une prolongation n'est jamais un
  nouvel arrêt ;
- l'ancienneté se lit en mois complets au début de l'arrêt ;
- carence (non-cadres, maladie hors ALD) : 3 jours calendaires, levée pour le
  premier arrêt de l'année civile qui ouvre droit ; si celui-ci a duré moins de
  3 jours, la carence du suivant vaut sa durée ;
- chaque jour indemnisé prend un rang dans l'arrêt ; le rang fixe le palier
  (lecture A : les paliers repartent à chaque arrêt) ;
- un jour n'est indemnisé que si l'arrêt et l'année civile du jour comptent
  moins de jours indemnisés que la limite de la tranche.

Métallurgie, art. 91.1.3 (Légifrance, relu le 03/11/2026, version en vigueur) :
- le crédit se compte par année civile : « au cours de l'année civile, de telle
  sorte que si plusieurs absences […] séparées par une reprise effective du
  travail, ont été indemnisées au cours de ces douze mois » ; « ces douze mois »
  renvoient à l'année civile que la phrase vient de nommer, et les alinéas
  suivants raisonnent tous en années civiles N et N + 1 ;
- un crédit neuf suppose une « reprise effective du travail » : sans reprise, un
  arrêt pour une autre cause qui commence le lendemain continue le même rang ;
- relu le 06/12/2026 (version modifiée par l'avenant du 10/06/2024, en vigueur
  depuis le 27/06/2024) : « en cas de nouvel arrêt de travail postérieur à
  l'arrêt de travail à cheval sur deux années civiles et séparé du précédent par
  une reprise effective du travail, le salarié bénéficie du crédit total » ; le
  changement d'année « ne peut avoir pour effet d'allonger, pour un même arrêt
  de travail, les périodes d'indemnisation ». Un écart sans aucun jour
  travaillé n'est pas une reprise : l'arrêt qui suit porte `reprise_avant=False`
  (lu aux plannings et aux bulletins, `infrastructure/arrets_connus.py`) et
  continue le même rang (Cartol, J.N.B., juin 2026 : bulletin à 0 € et 0 h).
  Portée du texte : seulement après un arrêt (sa chaîne) à cheval sur un
  1er janvier ; sinon, la règle d'avant.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterable, Mapping, Optional

from app.modules.payroll.domain.baremes_maintien import (
    FAMILLE_MALADIE,
    FAMILLE_PARENTALITE,
    Bareme,
    Categorie,
    Tranche,
    famille_du_type,
    mois_complets,
    tranche_pour,
)

from .prolongation_arret import ECART_MAX_PROLONGATION_JOURS, famille_d_arret

#: Pourquoi un arrêt a (ou n'a pas) de carence.
RAISON_CADRE = "cadre"
RAISON_ACCIDENT = "accident"
RAISON_ALD = "ald"
RAISON_PREMIER_ARRET = "premier_arret"
RAISON_RELIQUAT = "reliquat"
RAISON_CARENCE = "carence"


@dataclass(frozen=True)
class ArretDuPlan:
    debut: date
    fin: date
    type_arret: str
    #: Un jour travaillé depuis l'arrêt précédent ? False : aucun (pas de crédit
    #: neuf, comme un arrêt du lendemain) ; None : Martine ne sait pas, la règle
    #: d'avant (seul l'arrêt du lendemain continue le rang).
    reprise_avant: Optional[bool] = None
    #: La reprise n'a pas pu être lue (bulletins illisibles ou non lus) : la
    #: règle d'avant, et le bulletin le dit si la règle aurait joué.
    reprise_non_lue: bool = False


@dataclass
class ArretRejoue:
    debut: date
    fin: date
    type_arret: str
    famille: str
    mois_anciennete: int
    tranche: Optional[Tranche]
    carence_jours: int = 0
    raison_carence: str = RAISON_CARENCE
    jours_de_carence: tuple[date, ...] = ()
    #: (premier jour, taux) de chaque palier atteint, dans l'ordre.
    bascules: list[tuple[date, float]] = field(default_factory=list)
    #: Dernier jour indemnisé quand la limite (de l'arrêt ou de l'année) coupe
    #: le maintien alors que l'arrêt continue.
    limite_atteinte: Optional[date] = None
    jours: tuple[date, ...] = ()
    #: Fin de l'arrêt précédent quand l'écart n'a aucun jour travaillé
    #: (`reprise_avant=False`) : le rang continue, le bulletin le dit.
    sans_reprise_depuis: Optional[date] = None
    #: Fin de l'arrêt précédent quand la reprise n'a pas pu être lue alors que
    #: la règle aurait joué (métallurgie, série à cheval sur un 1er janvier).
    reprise_non_lue_depuis: Optional[date] = None

    def contient(self, jour: date) -> bool:
        return self.debut <= jour <= self.fin


@dataclass
class PlanConventionnel:
    taux_par_jour: dict[date, float]
    arrets: list[ArretRejoue]

    def arret_du_jour(self, jour: date) -> Optional[ArretRejoue]:
        for arret in self.arrets:
            if arret.contient(jour):
                return arret
        return None

    @property
    def reprise_non_lue(self) -> bool:
        """Une reprise non lue a pu ouvrir un crédit neuf à tort (le bulletin le dit)."""
        return any(a.reprise_non_lue_depuis is not None for a in self.arrets)


def _date(valeur: Any) -> Optional[date]:
    if isinstance(valeur, date):
        return valeur
    try:
        return date.fromisoformat(str(valeur)[:10])
    except (TypeError, ValueError):
        return None


def _jours(debut: date, fin: date) -> Iterable[date]:
    jour = debut
    while jour <= fin:
        yield jour
        jour += timedelta(days=1)


def arrets_pour_le_plan(
    arrets_connus: Iterable[Mapping[str, Any]] | None,
    debut: date,
    fin: date,
    type_arret: str,
) -> list[ArretDuPlan]:
    """Les arrêts connus, et l'arrêt calculé s'il n'y est pas encore."""
    arrets: list[ArretDuPlan] = []
    for autre in arrets_connus or []:
        d = _date((autre or {}).get("debut"))
        f = _date((autre or {}).get("fin")) or d
        if d is None or f is None:
            continue
        reprise = autre.get("reprise_avant")
        arrets.append(
            ArretDuPlan(
                d,
                f,
                str(autre.get("type") or "maladie_simple"),
                reprise_avant=reprise if isinstance(reprise, bool) else None,
                reprise_non_lue=autre.get("reprise_non_lue") is True,
            )
        )
    if not any(a.debut <= fin and debut <= a.fin for a in arrets):
        arrets.append(ArretDuPlan(debut, fin, type_arret))
    return arrets


def _chaines(arrets: Iterable[ArretDuPlan]) -> list[list[ArretDuPlan]]:
    tries = sorted(
        {a for a in arrets if a.fin >= a.debut and famille_du_type(a.type_arret) != FAMILLE_PARENTALITE},
        key=lambda a: (a.debut, a.fin),
    )
    chaines: list[list[ArretDuPlan]] = []
    for arret in tries:
        if chaines:
            derniere = chaines[-1]
            fin = max(a.fin for a in derniere)
            if (
                famille_d_arret(derniere[0].type_arret) == famille_d_arret(arret.type_arret)
                and (arret.debut - fin).days <= ECART_MAX_PROLONGATION_JOURS
            ):
                derniere.append(arret)
                continue
        chaines.append([arret])
    return chaines


def ecarts_entre_chaines(arrets: Iterable[ArretDuPlan]) -> list[tuple[ArretDuPlan, date]]:
    """(premier arrêt d'une chaîne, fin de la chaîne d'avant), comme le plan les rejoue.

    Lu par `infrastructure/arrets_connus.py` : la reprise se juge sur l'écart
    même que le plan voit (fin de la dernière chaîne, pas la plus tardive).
    """
    ecarts: list[tuple[ArretDuPlan, date]] = []
    fin_precedente: Optional[date] = None
    for chaine in _chaines(arrets):
        if fin_precedente is not None:
            ecarts.append((chaine[0], fin_precedente))
        fin_precedente = max(a.fin for a in chaine)
    return ecarts


def _carence(
    categorie: Categorie,
    famille: str,
    type_arret: str,
    annee: int,
    duree: int,
    premiers: set[int],
    reliquats: dict[int, int],
) -> tuple[int, str]:
    if categorie.carence_jours <= 0:
        return 0, RAISON_CADRE
    if famille != FAMILLE_MALADIE:
        return 0, RAISON_ACCIDENT
    if str(type_arret or "").strip().lower() == "ald":
        return 0, RAISON_ALD
    if annee not in premiers:
        premiers.add(annee)
        if duree < categorie.carence_jours:
            reliquats[annee] = duree
        return 0, RAISON_PREMIER_ARRET
    if annee in reliquats:
        return reliquats.pop(annee), RAISON_RELIQUAT
    return categorie.carence_jours, RAISON_CARENCE


def plan_conventionnel(
    arrets: Iterable[ArretDuPlan],
    *,
    bareme: Bareme,
    est_cadre: bool,
    date_anciennete: Optional[date],
) -> PlanConventionnel:
    """Rejoue les arrêts : le taux de chaque jour indemnisé, et chaque arrêt."""
    categorie = bareme.categorie(est_cadre)
    par_annee = bareme.anciennete_et_paliers_par_annee
    taux_par_jour: dict[date, float] = {}
    rejoues: list[ArretRejoue] = []
    premiers: set[int] = set()
    reliquats: dict[int, int] = {}
    indemnises_par_an: dict[int, int] = {}
    dernier_par_an: dict[int, date] = {}

    def _tranche_au(jour: date, famille: str) -> Optional[Tranche]:
        mois = mois_complets(date_anciennete, jour) if date_anciennete else 0
        return tranche_pour(bareme, est_cadre=est_cadre, mois_anciennete=mois, famille=famille)

    fin_precedente: Optional[date] = None
    #: Premier jour de la série en cours : arrêts sans reprise effective entre eux.
    debut_de_la_serie: Optional[date] = None
    rang_precedent = 0

    for chaine in _chaines(arrets):
        debut = chaine[0].debut
        # Métallurgie : sans reprise du travail entre deux arrêts, pas de crédit
        # neuf (art. 91.1.3) : arrêt du lendemain, ou écart sans jour travaillé
        # dans une série ouverte par un arrêt à cheval sur un 1er janvier (la
        # portée du texte). La condition se lit sur la série, pas sur la seule
        # chaîne d'avant : tant qu'aucune reprise effective n'a eu lieu depuis
        # l'arrêt à cheval, chaque arrêt suivant y reste, sans crédit neuf
        # (relecture du 06/12/2026).
        regle_applicable = (
            par_annee
            and fin_precedente is not None
            and debut_de_la_serie is not None
            and (debut - fin_precedente).days > 1
            and debut_de_la_serie.year < fin_precedente.year
        )
        ecart_sans_travail = bool(regle_applicable) and chaine[0].reprise_avant is False
        # La reprise n'a pas pu être lue là où la règle aurait joué : le crédit
        # neuf de la règle d'avant est peut-être faux. Ailleurs (plasturgie,
        # série sans arrêt à cheval), le doute ne change rien : rien à dire.
        reprise_non_lue = bool(regle_applicable) and chaine[0].reprise_non_lue
        sans_reprise = (
            par_annee
            and fin_precedente is not None
            and ((debut - fin_precedente).days == 1 or ecart_sans_travail)
        )
        rang_de_depart = rang_precedent if sans_reprise else 0
        type_arret = chaine[0].type_arret
        famille = famille_du_type(type_arret)
        mois = mois_complets(date_anciennete, debut) if date_anciennete else 0
        jours = tuple(sorted({j for a in chaine for j in _jours(a.debut, a.fin)}))
        if par_annee:
            # Ancienneté lue chaque jour : la tranche d'affichage est la plus
            # haute atteinte sur l'arrêt (None si le droit ne s'ouvre jamais).
            tranche = None
            for j in jours:
                t = _tranche_au(j, famille)
                if t is not None and (tranche is None or t.limite > tranche.limite):
                    tranche = t
        else:
            tranche = tranche_pour(bareme, est_cadre=est_cadre, mois_anciennete=mois, famille=famille)
        rejoue = ArretRejoue(
            debut=debut, fin=jours[-1], type_arret=type_arret, famille=famille,
            mois_anciennete=mois, tranche=tranche, jours=jours,
            sans_reprise_depuis=fin_precedente if sans_reprise and ecart_sans_travail else None,
            reprise_non_lue_depuis=fin_precedente if reprise_non_lue and not ecart_sans_travail else None,
        )
        rejoues.append(rejoue)
        fin_precedente = jours[-1]
        if not sans_reprise:
            debut_de_la_serie = debut
        rang_precedent = rang_de_depart
        if tranche is None:
            continue
        carence, raison = _carence(
            categorie, famille, type_arret, debut.year, len(jours), premiers, reliquats
        )
        rejoue.carence_jours = carence
        rejoue.raison_carence = raison
        rejoue.jours_de_carence = jours[:carence]
        rang = rang_de_depart
        taux_precedent: Optional[float] = None
        refus: Optional[date] = None
        for jour in jours[carence:]:
            tranche_j = _tranche_au(jour, famille) if par_annee else tranche
            if tranche_j is None:
                continue  # pas encore l'ancienneté requise (acquise en cours d'arrêt)
            annee_count = indemnises_par_an.get(jour.year, 0)
            # Le rang d'un jour est le plus grand des jours déjà indemnisés pour
            # l'arrêt et dans l'année (métallurgie) ; pour la plasturgie, le rang
            # de l'arrêt (l'année n'étant alors qu'un plafond : même bloc).
            if max(rang, annee_count) >= tranche_j.limite:
                refus = refus or jour
                if rang >= tranche_j.limite:
                    break
                continue
            rang += 1
            indemnises_par_an[jour.year] = annee_count + 1
            dernier_par_an[jour.year] = jour
            rang_taux = max(rang, annee_count + 1) if par_annee else rang
            taux = tranche_j.taux_du_rang(rang_taux)
            taux_par_jour[jour] = taux
            if taux != taux_precedent:
                rejoue.bascules.append((jour, taux))
                taux_precedent = taux
        rang_precedent = rang
        if refus is not None:
            avant = [j for j in jours if j < refus and j in taux_par_jour]
            rejoue.limite_atteinte = avant[-1] if avant else dernier_par_an.get(refus.year)
    return PlanConventionnel(taux_par_jour=taux_par_jour, arrets=rejoues)


__all__ = [
    "ArretDuPlan",
    "ArretRejoue",
    "PlanConventionnel",
    "RAISON_ACCIDENT",
    "RAISON_ALD",
    "RAISON_CADRE",
    "RAISON_CARENCE",
    "RAISON_PREMIER_ARRET",
    "RAISON_RELIQUAT",
    "arrets_pour_le_plan",
    "ecarts_entre_chaines",
    "plan_conventionnel",
]
