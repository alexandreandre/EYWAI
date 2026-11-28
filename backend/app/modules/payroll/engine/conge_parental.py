"""Retenue du congé parental d'éducation : une ligne par période, pas par jour.

Le congé parental d'éducation à temps plein suspend le contrat sans salaire
(C. trav. L1225-47 ; service-public.fr F2280 : « le salarié n'est pas rémunéré
par son employeur »). Il se retient exactement comme un congé sans solde : même
journée, même taux, même arrondi au jour. Seul le libellé change, et les jours
d'un même congé se regroupent sur une ligne « Absence congé parental du … au … »
bornée au mois, comme le cabinet déclare la suspension (DSN 65 de l'ancien
logiciel : une période par mois, du premier au dernier jour du mois couvert).

Le montant d'une ligne est la somme des retenues du jour déjà arrondies : le
bulletin d'un congé parental est, au centime, celui d'un congé sans solde.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Mapping, Optional

from app.shared.domain.suspension_non_indemnisee import bornes as bornes_de_la_periode
from app.shared.domain.suspension_non_indemnisee import feries_des_annees
from app.shared.domain.conge_parental import (
    MOTIF_DSN_CONGE_PARENTAL,
    bornes_du_jour,
    est_jour_de_conge_parental,
)

PREFIXE_LIBELLE = "Absence congé parental"

#: Clé de la ligne qui porte la suspension à déclarer en DSN (motif, bornes).
CLE_SUSPENSION_DSN = "suspension_dsn"


@dataclass
class _Periode:
    bornes: Optional[tuple[date, date]]
    jours: List[date] = field(default_factory=list)
    quantite: float = 0.0
    perte: float = 0.0
    taux: Optional[float] = None


@dataclass
class RetenuesDuCongeParental:
    """Les jours de congé parental retenus pendant le calcul, puis leurs lignes."""

    periodes: Dict[tuple, _Periode] = field(default_factory=dict)

    def retient(self, evenement: Mapping[str, Any]) -> bool:
        """Vrai si ce jour d'absence non rémunérée va sur une ligne de période.

        Une régularisation d'un mois antérieur aussi : sur sa propre ligne,
        datée de son mois (elle ne se mêle pas aux jours du mois courant)."""
        return est_jour_de_conge_parental(evenement)

    def ajouter(
        self, evenement: Mapping[str, Any], *, quantite: float, taux: float, perte: float
    ) -> None:
        jour = date.fromisoformat(str(evenement["date_complete"])[:10])
        bornes = bornes_du_jour(evenement)
        cle = (bornes, jour.year, jour.month, bool(evenement.get("is_regularisation_anterieure")))
        periode = self.periodes.setdefault(cle, _Periode(bornes=bornes))
        periode.jours.append(jour)
        periode.quantite += float(quantite)
        periode.perte += float(perte)
        if periode.taux is None:
            periode.taux = taux

    def lignes(
        self,
        debut_periode: date,
        fin_periode: date,
        *,
        suffixe: Callable[[float], str] | None = None,
    ) -> List[Dict[str, Any]]:
        """Une ligne par congé et par mois, bornée au mois et à la période de paie."""
        lignes: List[Dict[str, Any]] = []
        for periode in sorted(self.periodes.values(), key=lambda p: min(p.jours)):
            premier, dernier = min(periode.jours), max(periode.jours)
            debut, fin = libelle_bornes(periode.bornes, premier, dernier, debut_periode, fin_periode)
            quantite = round(periode.quantite, 2)
            libelle = libelle_conge_parental(debut, fin)
            if suffixe is not None:
                libelle = f"{libelle} ({suffixe(quantite)})"
            ligne: Dict[str, Any] = {
                "libelle": libelle,
                "quantite": quantite,
                "taux": round(float(periode.taux or 0.0), 4),
                "gain": None,
                "perte": round(periode.perte, 2),
            }
            if periode.bornes is not None:
                # La DSN déclare la suspension entière (cahier technique 2026,
                # S21.G00.65.002 « premier jour de la suspension », 65.003
                # « date de fin prévisionnelle »), pas la part du mois.
                ligne[CLE_SUSPENSION_DSN] = {
                    "motif": MOTIF_DSN_CONGE_PARENTAL,
                    "debut": periode.bornes[0].isoformat(),
                    "fin": periode.bornes[1].isoformat(),
                }
            lignes.append(ligne)
        return lignes


def libelle_bornes(
    bornes: Optional[tuple[date, date]],
    premier: date,
    dernier: date,
    debut_periode: date,
    fin_periode: date,
) -> tuple[date, date]:
    """Les dates de la ligne : le congé, borné au mois du jour et à la période
    de paie ; jamais plus court que les jours retenus."""
    debut_mois = premier.replace(day=1)
    fin_mois = premier.replace(day=calendar.monthrange(premier.year, premier.month)[1])
    if bornes is None:
        return premier, dernier
    debut = max(bornes[0], debut_mois, debut_periode)
    fin = min(bornes[1], fin_mois, fin_periode)
    return min(debut, premier), max(fin, dernier)


def libelle_conge_parental(debut: date, fin: date) -> str:
    if debut == fin:
        return f"{PREFIXE_LIBELLE} du {debut:%d/%m/%y}"
    return f"{PREFIXE_LIBELLE} du {debut:%d/%m/%y} au {fin:%d/%m/%y}"


# ---------------------------------------------------------------------------
# Mutuelle (frais de santé) pendant une suspension non indemnisée (L22)
# ---------------------------------------------------------------------------

IDCC_METALLURGIE = "3248"

#: Attribut du contexte : les bornes de la suspension qui supprime la mutuelle
#: du mois (métallurgie), ou None. Lu par `calcul_cotisations`.
ATTRIBUT_MUTUELLE_SUSPENDUE = "mutuelle_suspendue_conge_parental"

CODE_MUTUELLE_SUSPENDUE = "mutuelle_suspension_non_indemnisee"
CODE_MUTUELLE_DU_MOIS_DE_DEBUT = "mutuelle_due_mois_du_debut_de_suspension"
CODE_MUTUELLE_SANS_REMUNERATION = "conge_parental_mutuelle_sans_remuneration"

#: CCN de la métallurgie du 07/02/2022, annexe 9, art. 9.2.b (frais de santé,
#: Légifrance KALIARTI000046315266, ouvert le 28/11/2026) ; l'art. 15.2.b
#: (prévoyance, KALIARTI000046315320) dit la même chose mot pour mot :
#: « Le bénéfice des garanties mises en place par la présente annexe est
#: suspendu pour les salariés dont le contrat de travail est suspendu et ne
#: donne lieu à aucune indemnisation. » Sont « notamment » cités : le congé
#: sabbatique, le « congé parental d'éducation total », le congé pour création
#: d'entreprise et le « congé sans solde, tel que convenu après accord entre
#: l'employeur et le salarié » (tous saisis en sans solde dans Martine, voir
#: `shared.domain.suspension_non_indemnisee`). « Pendant la période de
#: suspension du contrat de travail non indemnisée, les garanties sont
#: maintenues au bénéfice du salarié pendant le mois au cours duquel intervient
#: cette suspension et le mois civil suivant, dès lors qu'il y aura eu paiement
#: de la cotisation pour le mois en cours. De fait, aucune cotisation n'est due
#: pour le mois civil suivant. » Au-delà, le salarié peut rester affilié « sous
#: réserve de s'acquitter intégralement de la cotisation […] la part salariale
#: et la part patronale » ; « l'organisme assureur prélève la cotisation
#: directement auprès du salarié » : rien au bulletin.
#:
#: D'où : le mois où la suspension commence, la cotisation est due ; à partir
#: du mois civil suivant, rien. Seul un mois civil entièrement suspendu, sans
#: aucun jour payé ni d'arrêt, perd sa mutuelle.
#:
#: Retour au cours du mois civil suivant (M+1) : lecture prudente, la mutuelle
#: est retenue. Le texte exonère M+1 de cotisation, mais le salarié revenu est
#: de nouveau affilié et couvert ; le mois n'est pas entièrement suspendu.
#:
#: Un arrêt de travail garde la mutuelle : il donne lieu à une indemnisation
#: (indemnités journalières de la Sécurité sociale), ce n'est pas une suspension
#: « qui ne donne lieu à aucune indemnisation », même retenu en entier sans
#: maintien de l'employeur.
SOURCE_METALLURGIE = "CCN métallurgie, annexe 9, art. 9.2.b"

#: Jours qui ne paient rien et ne disent rien de la suspension (week-end, repos,
#: férié) : ils n'empêchent pas un mois d'être entièrement suspendu.
_TYPES_NEUTRES = ("weekend", "repos", "ferie")


def _idcc(contexte: Any) -> str:
    try:
        cc = (contexte.contrat.get("remuneration") or {}).get("convention_collective") or {}
    except AttributeError:
        return ""
    if not isinstance(cc, dict):
        return ""
    return str(cc.get("idcc") or cc.get("code_idcc") or "").strip().lstrip("0")


def _adhere_a_la_mutuelle(contexte: Any) -> bool:
    try:
        spec = (contexte.contrat.get("specificites_paie") or {}).get("mutuelle") or {}
    except AttributeError:
        return False
    return isinstance(spec, dict) and bool(spec.get("adhesion"))


def _premier_et_dernier_jour_ouvre(
    annee: int, mois: int, jusqu_au: Optional[date] = None
) -> Optional[tuple[date, date]]:
    """Le premier et le dernier jour ouvré du mois civil (hors fériés), le dernier
    borné au départ du salarié ; None si aucun."""
    feries = feries_des_annees(annee, annee)
    fin = calendar.monthrange(annee, mois)[1]
    jours = [date(annee, mois, j) for j in range(1, fin + 1)]
    ouvres = [
        j for j in jours
        if j.weekday() < 5 and j not in feries and (jusqu_au is None or j <= jusqu_au)
    ]
    return (ouvres[0], ouvres[-1]) if ouvres else None


def _toutes_les_bornes(
    suspensions: List[Mapping[str, Any]] | None, calendrier: List[Mapping[str, Any]] | None
) -> list[tuple[date, date]]:
    """Les suspensions du salarié (demandes validées, chaînées) ; à défaut, les bornes
    d'un congé parental portées par le planning (posées à la validation)."""
    out = [b for b in (bornes_de_la_periode(p) for p in suspensions or []) if b]
    for evenement in calendrier or []:
        if est_jour_de_conge_parental(evenement):
            b = bornes_du_jour(evenement)
            if b and b not in out:
                out.append(b)
    return out


def suspension_de_tout_le_mois(
    suspensions: List[Mapping[str, Any]] | None,
    calendrier: List[Mapping[str, Any]] | None,
    annee: int,
    mois: int,
    jusqu_au: Optional[date] = None,
) -> Optional[tuple[date, date]]:
    """Les bornes de la suspension qui couvre tous les jours ouvrés du mois civil, ou None.

    Le mois civil, pas la période de paie : la cotisation de mutuelle est
    mensuelle et le texte parle du « mois civil suivant » (au forfait jours, la
    période peut être décalée). Les jours ouvrés hors fériés : une demande de
    sans solde porte souvent ses seuls jours ouvrés. `jusqu_au` : le départ du
    salarié dans le mois."""
    ouvres = _premier_et_dernier_jour_ouvre(annee, mois, jusqu_au)
    if ouvres is None:
        return None
    premier, dernier = ouvres
    for b in _toutes_les_bornes(suspensions, calendrier):
        if b[0] <= premier and b[1] >= dernier:
            return b
    return None


def _jours_neutres_du_planning(jours_prevus: List[Mapping[str, Any]] | None) -> set[date]:
    """Les jours que le planning prévu dit non travaillés (repos, week-end, férié) : le
    mercredi d'un temps partiel n'est pas converti par la validation d'un sans solde, et
    l'analyseur des heures ne garde pas ces jours à 0 h."""
    out: set[date] = set()
    for prevu in jours_prevus or []:
        type_jour = str(prevu.get("type") or "")
        if not any(type_jour == t or type_jour.startswith(t + "_") for t in _TYPES_NEUTRES):
            continue
        try:
            out.add(date(int(prevu["annee"]), int(prevu["mois"]), int(prevu["jour"])))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def periode_entierement_suspendue(
    calendrier: List[Mapping[str, Any]] | None,
    debut_periode: date,
    fin_periode: date,
    suspension: tuple[date, date],
    jours_prevus: List[Mapping[str, Any]] | None = None,
) -> bool:
    """Chaque jour ouvré de la période est-il un jour de la suspension ?

    Un jour ouvré l'est s'il porte une absence non rémunérée (ou un jour de
    congé parental) dans les bornes de la suspension ; un férié ne compte pas.
    Un jour de travail (absent du calendrier aux heures), un congé payé, un
    arrêt, une absence injustifiée : la période n'est pas entièrement suspendue.
    Le plafond de la Sécurité sociale ne sert pas ici : il compte un arrêt
    comme une suspension, et ses journées partielles le rendent non nul sur
    un sans solde de tout le mois."""
    suspendus: set[date] = set()
    feries: set[date] = feries_des_annees(debut_periode.year, fin_periode.year)
    feries |= _jours_neutres_du_planning(jours_prevus)
    autres: set[date] = set()
    for evenement in calendrier or []:
        try:
            jour = date.fromisoformat(str(evenement.get("date_complete"))[:10])
        except ValueError:
            continue
        if not (debut_periode <= jour <= fin_periode):
            continue
        type_jour = str(evenement.get("type") or "")
        if suspension[0] <= jour <= suspension[1] and (
            type_jour == "absence_non_remuneree" or est_jour_de_conge_parental(evenement)
        ):
            if type_jour == "ferie":
                feries.add(jour)
            else:
                suspendus.add(jour)
        elif type_jour == "ferie" or type_jour.startswith("ferie_"):
            feries.add(jour)
        elif any(type_jour == t or type_jour.startswith(t + "_") for t in _TYPES_NEUTRES):
            continue
        else:
            autres.add(jour)
    if autres:
        return False
    jour = debut_periode
    while jour <= fin_periode:
        if jour.weekday() < 5 and jour not in feries and jour not in suspendus:
            return False
        jour += timedelta(days=1)
    return True


def _date_de_sortie(contexte: Any) -> Optional[date]:
    try:
        contrat = (contexte.contrat.get("contrat") or {}) if isinstance(contexte.contrat, dict) else {}
    except AttributeError:
        return None
    valeur = contrat.get("date_sortie") or contrat.get("date_fin_contrat")
    try:
        return date.fromisoformat(str(valeur)[:10]) if valeur else None
    except ValueError:
        return None


def _nature(calendrier: List[Mapping[str, Any]] | None, annee: int, mois: int) -> str:
    for evenement in calendrier or []:
        if est_jour_de_conge_parental(evenement) and str(evenement.get("date_complete") or "")[:7] == f"{annee:04d}-{mois:02d}":
            return "Congé parental"
    return "Congé sans solde"


def poser_la_mutuelle_du_conge_parental(
    contexte: Any,
    calendrier: List[Mapping[str, Any]] | None,
    annee: int,
    mois: int,
    debut_periode: date,
    fin_periode: date,
    suspensions: List[Mapping[str, Any]] | None = None,
    jours_prevus: List[Mapping[str, Any]] | None = None,
) -> None:
    """Décide, avant les cotisations, si la mutuelle du mois civil est due.

    Chaque jour ouvré de la période doit être un jour de la suspension
    (`periode_entierement_suspendue`). `suspensions` : celles du salarié, lues
    par le générateur sur les demandes validées (saisie du mois). `jours_prevus` :
    le planning prévu (jours de repos d'un temps partiel).

    - Métallurgie, mois entier d'une suspension commencée avant le mois : plus
      de mutuelle (ni part salariale, ni part patronale, ni CSG ni forfait
      social sur celle-ci), mention sur le bulletin.
    - Métallurgie, mois entier qui est celui du début : due, mention.
    - Autres conventions : aucune règle de branche dans Martine. BOSS, protection
      sociale complémentaire, ch. 6, § 1550 : pas d'obligation de maintien
      pendant une suspension non indemnisée, mais le contrat d'assurance peut le
      prévoir. La mutuelle reste retenue ; un congé parental le signale.
    """
    setattr(contexte, ATTRIBUT_MUTUELLE_SUSPENDUE, None)
    if not _adhere_a_la_mutuelle(contexte):
        return
    sortie = _date_de_sortie(contexte)
    if sortie is not None and sortie < date(annee, mois, 1):
        return
    bornes = suspension_de_tout_le_mois(suspensions, calendrier, annee, mois, sortie)
    if bornes is None:
        return
    # Les jours de la période d'avant la suspension (forfait jours à période
    # décalée : 26/01 au 25/02, sans solde dès le 28/01) relèvent du mois civil
    # précédent, déjà cotisé ; ceux d'après le départ ne sont plus du contrat.
    debut_controle = max(debut_periode, bornes[0])
    fin_controle = min(fin_periode, sortie) if sortie else fin_periode
    if not periode_entierement_suspendue(
        calendrier, debut_controle, fin_controle, bornes, jours_prevus
    ):
        return
    debut_mois = date(annee, mois, 1)
    nature = _nature(calendrier, annee, mois)
    alertes = getattr(contexte, "alertes_baremes", None)
    alertes = alertes if isinstance(alertes, list) else None
    debut_txt = f"{bornes[0]:%d/%m/%Y}"
    if _idcc(contexte) == IDCC_METALLURGIE:
        if bornes[0] < debut_mois:
            setattr(contexte, ATTRIBUT_MUTUELLE_SUSPENDUE, bornes)
            message = (
                f"{nature} depuis le {debut_txt} : aucune cotisation de mutuelle ce mois "
                f"({SOURCE_METALLURGIE} : garanties maintenues le mois du début et le mois suivant, "
                "sans cotisation le mois suivant ; ensuite, une affiliation poursuivie se paie "
                "directement à l'assureur)."
            )
            code = CODE_MUTUELLE_SUSPENDUE
        else:
            message = (
                f"{nature} depuis le {debut_txt} : la mutuelle de ce premier mois est due "
                f"({SOURCE_METALLURGIE}) ; aucune cotisation le mois suivant."
            )
            code = CODE_MUTUELLE_DU_MOIS_DE_DEBUT
        if alertes is not None:
            alertes.append({"code": code, "severity": "info", "critique": False, "message": message})
        return
    if nature == "Congé parental" and alertes is not None:
        alertes.append(
            {
                "code": CODE_MUTUELLE_SANS_REMUNERATION,
                "severity": "warning",
                "critique": False,
                "message": (
                    "Congé parental : mutuelle retenue alors qu'aucune rémunération n'est versée ; "
                    "vérifiez le contrat."
                ),
            }
        )


def mutuelle_suspendue(contexte: Any) -> bool:
    """Vrai si la mutuelle du mois n'est pas due (suspension non indemnisée, métallurgie)."""
    return getattr(contexte, ATTRIBUT_MUTUELLE_SUSPENDUE, None) is not None
