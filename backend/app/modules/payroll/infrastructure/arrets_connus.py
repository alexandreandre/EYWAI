"""Les arrêts d'un salarié, lus aux calendriers : ce qu'une demande peut prolonger.

Chaque jour d'arrêt porte les bornes de sa demande (`date_debut_arret_reel`,
`date_fin_arret_reel`). Le bulletin et l'aperçu « Maintien & subrogation »
lisent les mêmes, pour dire la même chose d'une prolongation : l'année du
bulletin jusqu'à son mois, et l'année d'avant (un arrêt de décembre prolongé
en janvier).

Reprise effective du travail entre deux arrêts (métallurgie, art. 91.1.3,
modifié par l'avenant du 10/06/2024, en vigueur depuis le 27/06/2024 ;
Légifrance relu le 06/12/2026) : « si plusieurs absences pour maladie ou
accident, séparées par une reprise effective du travail, ont été indemnisées au
cours de ces douze mois, la durée totale d'indemnisation ne dépasse pas celle
définie » ; « en cas de nouvel arrêt de travail postérieur à l'arrêt de travail
à cheval sur deux années civiles et séparé du précédent par une reprise
effective du travail, le salarié bénéficie du crédit total ». L'arrêt qui suit
un écart d'au moins un jour porte `reprise_avant` quand Martine sait le dire :

- False : aucun jour travaillé dans l'écart. Chaque jour y est une absence, un
  repos, un férié, un jour d'arrêt, ou tombe dans un mois dont le bulletin
  repris ou validé n'a ni brut, ni heure payée, ni activité partielle, ni
  prévoyance (Cartol, J.N.B. : juin 2026 au planning « travail », bulletin de
  Quadra à 0 € et 0 h) ;
- True : un jour au moins est travaillé au planning ;
- absent : Martine ne sait pas (jour sans planning, jour d'activité partielle,
  type inconnu) ; le plan garde sa règle d'avant.

Choix prudent (06/12/2026) : un mois d'activité partielle totale ou payé par la
prévoyance n'est pas lu comme un mois sans travail ; le plan garde sa règle
d'avant (crédit neuf après un écart).
"""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from typing import Any, Iterable, Mapping, Optional

from app.modules.payroll.domain.baremes_maintien import FAMILLE_PARENTALITE, famille_du_type
from app.shared.domain.absence_calendar import ABSENCE_CALENDAR_TYPES
from app.shared.domain.dixieme_conges import texte_normalise

logger = logging.getLogger(__name__)

#: Jours de planning travaillés : un seul dans l'écart, et le travail a repris.
TYPES_TRAVAILLES = frozenset({"travail", "work", "ecole", "formation"})
#: Jours de planning sans travail : absences posées, arrêts, repos, fériés.
TYPES_SANS_TRAVAIL = ABSENCE_CALENDAR_TYPES | frozenset(
    {"weekend", "repos", "ferie", "absence_justifiee", "absent_a_typer"}
)

#: Bulletins qui font foi pour un mois sans travail : repris de l'ancien
#: logiciel, ou validés. Un brouillon calculé par Martine ne compte pas.
ORIGINE_IMPORTE = "importe"
STATUT_VALIDE = "valide"

_TRAVAILLE, _SANS_TRAVAIL, _INCONNU = "travaille", "sans_travail", "inconnu"

#: Une ligne d'activité partielle ou de prévoyance (libellé normalisé).
_AP_OU_PREVOYANCE = re.compile(
    r"\bactivite partielle|\bact part|\bchomage partiel|\bapld\b|\bprev(?:oyance)?\b"
)
#: Parties du bulletin qui ne sont pas des gains : cotisations (« Prévoyance »
#: y est une cotisation), cumuls, en-tête, pied.
_HORS_GAINS = frozenset(
    {"structure_cotisations", "cotisations_officielles", "cumuls", "en_tete", "pied_de_page", "reprise"}
)
_MONTANTS = ("gain", "perte", "montant", "montant_salarial")


def _nombre(valeur: Any) -> Optional[float]:
    if valeur is None or isinstance(valeur, bool):
        return None
    try:
        return float(valeur)
    except (TypeError, ValueError):
        return None


def _date(valeur: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(valeur)[:10])
    except (TypeError, ValueError):
        return None


# --- Le bulletin d'un mois -------------------------------------------------


def _lignes(valeur: Any, profondeur: int = 0) -> Iterable[Mapping[str, Any]]:
    if profondeur > 4:
        return
    if isinstance(valeur, Mapping):
        if "libelle" in valeur:
            yield valeur
        for cle, enfant in valeur.items():
            if profondeur == 0 and cle in _HORS_GAINS:
                continue
            if isinstance(enfant, (Mapping, list)):
                yield from _lignes(enfant, profondeur + 1)
    elif isinstance(valeur, list):
        for enfant in valeur:
            yield from _lignes(enfant, profondeur + 1)


def _activite_partielle_ou_prevoyance(payslip_data: Mapping[str, Any]) -> bool:
    """Une indemnité d'activité partielle ou de prévoyance, un complément prévoyance."""
    for ligne in _lignes(payslip_data):
        if not _AP_OU_PREVOYANCE.search(texte_normalise(ligne.get("libelle"))):
            continue
        if any((_nombre(ligne.get(cle)) or 0.0) != 0.0 for cle in _MONTANTS):
            return True
    prevoyance = ((payslip_data.get("bloc_maintien") or {}).get("prevoyance") or {})
    if isinstance(prevoyance, Mapping) and (_nombre(prevoyance.get("montant")) or 0.0) > 0:
        return True
    synthese = payslip_data.get("synthese_net") or {}
    if isinstance(synthese, Mapping):
        for cle, valeur in synthese.items():
            if ("partielle" in str(cle) or "prevoyance" in str(cle)) and (_nombre(valeur) or 0.0) != 0.0:
                return True
    return False


def _heures_cumulees(payslip_data: Mapping[str, Any]) -> Optional[float]:
    bloc = payslip_data.get("cumuls")
    cumuls = bloc.get("cumuls") if isinstance(bloc, Mapping) else None
    return _nombre(cumuls.get("heures_remunerees")) if isinstance(cumuls, Mapping) else None


def bulletin_sans_travail(
    payslip_data: Mapping[str, Any], heures_cumulees_avant: Optional[float]
) -> bool:
    """Ni brut, ni heure payée, ni activité partielle, ni prévoyance.

    Les heures du mois : le cumul de l'année du bulletin moins celui du mois
    d'avant (`heures_cumulees_avant`, 0 en janvier, None s'il manque). Un cumul
    nul suffit ; sinon, sans le cumul d'avant, Martine ne sait pas : non.
    """
    brut = _nombre(payslip_data.get("salaire_brut"))
    if brut is None or abs(brut) >= 0.005:
        return False
    cumul = _heures_cumulees(payslip_data)
    if cumul is None:
        return False
    if abs(cumul) >= 0.005:
        if heures_cumulees_avant is None or abs(cumul - heures_cumulees_avant) >= 0.005:
            return False
    return not _activite_partielle_ou_prevoyance(payslip_data)


def mois_sans_travail(bulletins: Iterable[Mapping[str, Any]]) -> set[tuple[int, int]]:
    """Les mois dont tous les bulletins repris ou validés sont sans travail.

    `bulletins` : lignes de `payslips` (year, month, origine, status,
    payslip_data), avec celles du mois d'avant pour lire les heures du mois.
    """
    par_mois: dict[tuple[int, int], list[Mapping[str, Any]]] = {}
    for b in bulletins:
        try:
            cle = (int(b.get("year")), int(b.get("month")))
        except (TypeError, ValueError):
            continue
        par_mois.setdefault(cle, []).append(b)

    def _cumul_avant(annee: int, mois: int) -> Optional[float]:
        if mois == 1:
            return 0.0
        avant = par_mois.get((annee, mois - 1)) or []
        cumuls = {_heures_cumulees(b.get("payslip_data") or {}) for b in avant}
        return cumuls.pop() if len(cumuls) == 1 else None

    sans: set[tuple[int, int]] = set()
    for (annee, mois), lignes in par_mois.items():
        font_foi = [
            b for b in lignes
            if str(b.get("origine") or "") == ORIGINE_IMPORTE or str(b.get("status") or "") == STATUT_VALIDE
        ]
        if font_foi and all(
            bulletin_sans_travail(b.get("payslip_data") or {}, _cumul_avant(annee, mois)) for b in font_foi
        ):
            sans.add((annee, mois))
    return sans


# --- Les écarts entre deux arrêts -----------------------------------------


def _nature_du_jour(
    jour: date,
    planning: Mapping[date, Mapping[str, Any]],
    mois_lus: set[tuple[int, int]],
    mois_a_zero: set[tuple[int, int]],
    arrets: list[tuple[date, date]],
) -> str:
    if (jour.year, jour.month) in mois_a_zero:
        return _SANS_TRAVAIL
    if any(d <= jour <= f for d, f in arrets):
        return _SANS_TRAVAIL
    entree = planning.get(jour)
    if entree is None:
        # Mois au planning sans ce jour : un week-end n'est pas travaillé.
        if (jour.year, jour.month) in mois_lus and jour.weekday() >= 5:
            return _SANS_TRAVAIL
        return _INCONNU
    type_jour = str(entree.get("type") or "").strip().lower()
    if type_jour in TYPES_TRAVAILLES:
        heures = _nombre(entree.get("heures_prevues"))
        return _SANS_TRAVAIL if heures is not None and heures <= 0 else _TRAVAILLE
    if type_jour in TYPES_SANS_TRAVAIL:
        return _SANS_TRAVAIL
    # Activité partielle, type inconnu : Martine ne tranche pas.
    return _INCONNU


def _ecarts(arrets: list[dict[str, Any]]) -> list[tuple[dict[str, Any], date, date]]:
    """(arrêt, premier jour, dernier jour) de chaque écart avant un arrêt.

    L'arrêt précédent est celui que le plan rejoue avant (`paliers_convention`) :
    les congés de naissance et de maternité n'y comptent pas.
    """
    ecarts = []
    fin_precedente: Optional[date] = None
    for arret in arrets:
        if famille_du_type(arret.get("type")) == FAMILLE_PARENTALITE:
            continue
        debut, fin = _date(arret.get("debut")), _date(arret.get("fin"))
        if debut is None or fin is None:
            continue
        if fin_precedente is not None and (debut - fin_precedente).days > 1:
            ecarts.append((arret, fin_precedente + timedelta(days=1), debut - timedelta(days=1)))
        fin_precedente = fin if fin_precedente is None else max(fin_precedente, fin)
    return ecarts


def _jours(debut: date, fin: date) -> Iterable[date]:
    jour = debut
    while jour <= fin:
        yield jour
        jour += timedelta(days=1)


def poser_les_reprises(
    arrets: list[dict[str, Any]],
    planning: Mapping[date, Mapping[str, Any]],
    mois_lus: set[tuple[int, int]],
    lire_les_bulletins,
) -> None:
    """Pose `reprise_avant` sur chaque arrêt qui suit un écart, quand Martine sait.

    `lire_les_bulletins(mois)` rend les bulletins des mois demandés ; il n'est
    appelé que si un écart a un jour travaillé ou inconnu au planning.
    """
    ecarts = _ecarts(arrets)
    if not ecarts:
        return
    bornes = [
        (d, f) for d, f in ((_date(a.get("debut")), _date(a.get("fin"))) for a in arrets)
        if d is not None and f is not None
    ]
    a_verifier: set[tuple[int, int]] = set()
    for _arret, debut, fin in ecarts:
        for jour in _jours(debut, fin):
            if _nature_du_jour(jour, planning, mois_lus, set(), bornes) != _SANS_TRAVAIL:
                a_verifier.add((jour.year, jour.month))
    mois_a_zero: set[tuple[int, int]] = set()
    if a_verifier:
        demandes = a_verifier | {(a, m - 1) for a, m in a_verifier if m > 1}
        mois_a_zero = mois_sans_travail(lire_les_bulletins(sorted(demandes))) & a_verifier
    for arret, debut, fin in ecarts:
        natures = {_nature_du_jour(j, planning, mois_lus, mois_a_zero, bornes) for j in _jours(debut, fin)}
        if _TRAVAILLE in natures:
            arret["reprise_avant"] = True
        elif _INCONNU not in natures:
            arret["reprise_avant"] = False


def _bulletins_des_mois(employee_id: str, mois: list[tuple[int, int]]) -> list[dict[str, Any]]:
    from app.core.database import supabase

    lignes: list[dict[str, Any]] = []
    for annee in sorted({a for a, _m in mois}):
        res = (
            supabase.table("payslips")
            .select("year, month, origine, status, payslip_data")
            .eq("employee_id", employee_id)
            .eq("year", annee)
            .in_("month", sorted({m for a, m in mois if a == annee}))
            .execute()
        )
        lignes.extend(res.data or [])
    return lignes


def arrets_connus_du_salarie(employee_id: str, annee: int, mois: int) -> list[dict[str, Any]]:
    """[{debut, fin, type[, reprise_avant]}] des arrêts lus aux calendriers, de l'année d'avant au mois."""
    from app.core.database import supabase

    lignes = (
        supabase.table("employee_schedules")
        .select("year, month, planned_calendar")
        .eq("employee_id", employee_id)
        .gte("year", annee - 1)
        .lte("year", annee)
        .execute()
        .data
    ) or []
    arrets: dict[tuple[str, str], str] = {}
    planning: dict[date, Mapping[str, Any]] = {}
    mois_lus: set[tuple[int, int]] = set()
    for ligne in lignes:
        a, m = int(ligne.get("year") or 0), int(ligne.get("month") or 0)
        if a == annee and m > mois:
            continue
        calendrier: Any = (ligne.get("planned_calendar") or {}).get("calendrier_prevu") or []
        if isinstance(calendrier, list) and calendrier:
            mois_lus.add((a, m))
        for jour in calendrier if isinstance(calendrier, list) else []:
            try:
                planning[date(a, m, int((jour or {}).get("jour")))] = jour
            except (TypeError, ValueError):
                pass
            debut = (jour or {}).get("date_debut_arret_reel")
            if not debut:
                continue
            fin = jour.get("date_fin_arret_reel") or debut
            arrets.setdefault(
                (str(debut)[:10], str(fin)[:10]), str(jour.get("arret_type") or "maladie")
            )
    connus: list[dict[str, Any]] = [
        {"debut": debut, "fin": fin, "type": type_arret}
        for (debut, fin), type_arret in sorted(arrets.items())
    ]
    try:
        poser_les_reprises(
            connus, planning, mois_lus, lambda demandes: _bulletins_des_mois(employee_id, demandes)
        )
    except Exception:  # noqa: BLE001 - sans bulletins lus, la règle d'avant
        logger.warning(
            "Reprise du travail entre deux arrêts non lue pour le salarié %s : "
            "règle d'avant (crédit neuf après un écart)",
            employee_id,
            exc_info=True,
        )
        for arret in connus:
            arret.pop("reprise_avant", None)
    return connus


__all__ = [
    "arrets_connus_du_salarie",
    "bulletin_sans_travail",
    "mois_sans_travail",
    "poser_les_reprises",
]
