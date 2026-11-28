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
from datetime import date
from typing import Any, Callable, Dict, List, Mapping, Optional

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
# Mutuelle (frais de santé) pendant un congé parental d'éducation total (L22)
# ---------------------------------------------------------------------------

IDCC_METALLURGIE = "3248"

#: Attribut du contexte : les bornes du congé parental qui suspendent la
#: mutuelle du mois (métallurgie), ou None. Lu par `calcul_cotisations`.
ATTRIBUT_MUTUELLE_SUSPENDUE = "mutuelle_suspendue_conge_parental"

CODE_MUTUELLE_SUSPENDUE = "conge_parental_mutuelle_suspendue"
CODE_MUTUELLE_DU_MOIS_DE_DEBUT = "conge_parental_mutuelle_du_mois_de_debut"
CODE_MUTUELLE_SANS_REMUNERATION = "conge_parental_mutuelle_sans_remuneration"

#: CCN de la métallurgie du 07/02/2022, annexe 9, art. 9.2.b (frais de santé,
#: Légifrance KALIARTI000046315266, ouvert le 28/11/2026) ; l'art. 15.2.b
#: (prévoyance, KALIARTI000046315320) dit la même chose mot pour mot :
#: « Le bénéfice des garanties mises en place par la présente annexe est
#: suspendu pour les salariés dont le contrat de travail est suspendu et ne
#: donne lieu à aucune indemnisation. » Le « congé parental d'éducation total »
#: est cité. « Pendant la période de suspension du contrat de travail non
#: indemnisée, les garanties sont maintenues au bénéfice du salarié pendant le
#: mois au cours duquel intervient cette suspension et le mois civil suivant,
#: dès lors qu'il y aura eu paiement de la cotisation pour le mois en cours.
#: De fait, aucune cotisation n'est due pour le mois civil suivant. » Au-delà,
#: le salarié peut rester affilié « sous réserve de s'acquitter intégralement
#: de la cotisation […] la part salariale et la part patronale » ; « l'organisme
#: assureur prélève la cotisation directement auprès du salarié » : rien au
#: bulletin.
#:
#: D'où : le mois où le congé commence, la cotisation est due (parts salariale
#: et patronale, comme d'habitude) ; à partir du mois civil suivant, rien.
#: Seul un mois civil entièrement suspendu, sans aucun jour payé, perd sa
#: mutuelle : le mois du retour (partiel) la garde, le salarié est réaffilié.
SOURCE_METALLURGIE = "CCN métallurgie, annexe 9, art. 9.2.b"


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


def conge_parental_de_tout_le_mois(
    calendrier: List[Mapping[str, Any]] | None, annee: int, mois: int
) -> Optional[tuple[date, date]]:
    """Les bornes du congé parental qui couvre tout le mois civil, ou None.

    Le mois civil, pas la période de paie : la cotisation de mutuelle est
    mensuelle et le texte parle du « mois civil suivant » (au forfait jours, la
    période peut être décalée)."""
    debut_mois = date(annee, mois, 1)
    fin_mois = date(annee, mois, calendar.monthrange(annee, mois)[1])
    for evenement in calendrier or []:
        if not est_jour_de_conge_parental(evenement):
            continue
        bornes = bornes_du_jour(evenement)
        if bornes and bornes[0] <= debut_mois and bornes[1] >= fin_mois:
            return bornes
    return None


#: Types d'événements qui ne paient rien (le préfixe suffit : `absence_injustifiee_base`).
_TYPES_NON_PAYES = (
    "absence_non_remuneree", "absence_injustifiee", "sans_solde", "conge_sans_solde",
    "weekend", "repos",
)


def jour_paye_dans_la_periode(
    calendrier: List[Mapping[str, Any]] | None, debut_periode: date, fin_periode: date
) -> bool:
    """Un jour de la période paie-t-il quelque chose (travail, congé payé…) hors du congé ?

    Le plafond de la Sécurité sociale ne suffit pas au forfait jours : son calcul
    n'y lit pas le planning prévu et compte tout jour des bornes du congé comme
    suspendu, même repassé en travail."""
    for evenement in calendrier or []:
        if est_jour_de_conge_parental(evenement):
            continue
        try:
            jour = date.fromisoformat(str(evenement.get("date_complete"))[:10])
        except ValueError:
            continue
        if not (debut_periode <= jour <= fin_periode):
            continue
        type_jour = str(evenement.get("type") or "")
        if any(type_jour == t or type_jour.startswith(t + "_") for t in _TYPES_NON_PAYES):
            continue
        if type_jour.startswith("travail") or float(evenement.get("heures") or 0.0) > 0.0:
            return True
    return False


def poser_la_mutuelle_du_conge_parental(
    contexte: Any,
    calendrier: List[Mapping[str, Any]] | None,
    annee: int,
    mois: int,
    debut_periode: date,
    fin_periode: date,
) -> None:
    """Décide, avant les cotisations, si la mutuelle du mois civil est due.

    Le mois doit être sans aucun jour payé. À appeler après
    `ratio_plafond_periode` : un plafond nul dit qu'aucun jour ouvré de la
    période n'est payé aux heures (le planning prévu y entre : un jour repassé
    en travail le rend non nul) ; au forfait jours, les événements de la période
    le disent (`jour_paye_dans_la_periode`).

    - Métallurgie, mois entier de congé parental commencé avant le mois : plus
      de mutuelle (ni part salariale, ni part patronale, ni CSG ni forfait
      social sur celle-ci), mention sur le bulletin.
    - Métallurgie, mois entier qui est celui du début : due, mention.
    - Autres conventions : aucune règle de branche dans Martine. BOSS, protection
      sociale complémentaire, ch. 6, § 1550 : pas d'obligation de maintien
      pendant une suspension non indemnisée, mais le contrat d'assurance peut le
      prévoir. La mutuelle reste retenue, le bulletin le signale.
    """
    setattr(contexte, ATTRIBUT_MUTUELLE_SUSPENDUE, None)
    if not _adhere_a_la_mutuelle(contexte):
        return
    if float(getattr(contexte, "ratio_plafond_ss", 1.0) or 0.0) > 0.0:
        return
    if jour_paye_dans_la_periode(calendrier, debut_periode, fin_periode):
        return
    bornes = conge_parental_de_tout_le_mois(calendrier, annee, mois)
    if bornes is None:
        return
    debut_mois = date(annee, mois, 1)
    alertes = getattr(contexte, "alertes_baremes", None)
    alertes = alertes if isinstance(alertes, list) else None
    debut_txt = f"{bornes[0]:%d/%m/%Y}"
    if _idcc(contexte) == IDCC_METALLURGIE:
        if bornes[0] < debut_mois:
            setattr(contexte, ATTRIBUT_MUTUELLE_SUSPENDUE, bornes)
            message = (
                f"Congé parental depuis le {debut_txt} : aucune cotisation de mutuelle ce mois "
                f"({SOURCE_METALLURGIE} : garanties maintenues le mois du début et le mois suivant, "
                "sans cotisation le mois suivant ; ensuite, une affiliation poursuivie se paie "
                "directement à l'assureur)."
            )
            code = CODE_MUTUELLE_SUSPENDUE
        else:
            message = (
                f"Congé parental depuis le {debut_txt} : la mutuelle de ce premier mois est due "
                f"({SOURCE_METALLURGIE}) ; aucune cotisation le mois suivant."
            )
            code = CODE_MUTUELLE_DU_MOIS_DE_DEBUT
        if alertes is not None:
            alertes.append({"code": code, "severity": "info", "critique": False, "message": message})
        return
    if alertes is not None:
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
    """Vrai si la mutuelle du mois n'est pas due (congé parental, métallurgie)."""
    return getattr(contexte, ATTRIBUT_MUTUELLE_SUSPENDUE, None) is not None
