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
effective du travail, le salarié bénéficie du crédit total ». Le premier arrêt
d'une chaîne séparée de la précédente par au moins un jour (l'écart même que
rejoue le plan, `paliers_convention.ecarts_entre_chaines`) porte `reprise_avant`
quand Martine sait le dire :

- False : aucun jour travaillé dans l'écart. Chaque jour y est une absence
  entière, un repos, un férié, un jour d'arrêt, ou tombe dans la période d'un
  bulletin repris ou validé qui n'a ni brut, ni heure payée, ni activité
  partielle, ni prévoyance (Cartol, J.N.B. : juin 2026 au planning « travail »,
  réel recopié du planning, bulletin de Quadra à 0 € et 0 h) ;
- True : un jour au moins est travaillé : jour « travail » ou école au
  planning, demi-journée d'absence, absence posée en heures sous les heures
  prévues ; un réel saisi (heures faites hors repli du planning) l'emporte sur
  le bulletin ;
- absent : Martine ne sait pas (jour sans planning, jour d'activité partielle,
  type inconnu) ; le plan garde sa règle d'avant.

Seuls les bulletins des mois antérieurs au bulletin calculé sont lus, et un
bulletin ne parle que des jours de sa période (forfait jours : période décalée).

Choix prudent (06/12/2026) : un mois d'activité partielle totale ou payé par la
prévoyance n'est pas lu comme un mois sans travail ; le plan garde sa règle
d'avant (crédit neuf après un écart). Bulletins illisibles (lecture en échec, ou
période illisible d'un bulletin qui pouvait parler de l'écart) : les bulletins
ne tranchent pas cet écart, le planning seul le juge (règle d'avant), et
l'arrêt qui suit l'écart porte `reprise_non_lue`. Ce module ne sait pas la
convention : le maintien le dit sur le bulletin, seulement si la règle aurait
joué (métallurgie, `CODE_REPLI_REPRISE_EFFECTIVE`) ; ailleurs, rien.

Le réel d'un jour est la somme de ses saisies (hors repli du planning) : un
jour est travaillé si elle est positive, quel que soit l'ordre des saisies.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Callable, Iterable, Mapping, Optional

from app.modules.payroll.engine.paliers_convention import ArretDuPlan, ecarts_entre_chaines
from app.shared.domain.absence_calendar import ABSENCE_CALENDAR_TYPES
from app.shared.domain.dixieme_conges import texte_normalise

logger = logging.getLogger(__name__)

#: Jours de planning travaillés (l'école d'un apprenti est du travail effectif).
TYPES_TRAVAILLES = frozenset({"travail", "work", "ecole", "formation"})
#: Absences posées : sans travail si elles prennent la journée entière.
TYPES_ABSENCE = (ABSENCE_CALENDAR_TYPES - {"arret_maladie"}) | frozenset(
    {"absence_justifiee", "absent_a_typer"}
)
#: Jours sans travail, quelle que soit leur durée.
TYPES_REPOS = frozenset({"weekend", "repos", "ferie", "arret_maladie"})

#: Bulletins qui font foi pour une période sans travail : repris de l'ancien
#: logiciel, ou validés. Un brouillon calculé par Martine ne compte pas.
ORIGINE_IMPORTE = "importe"
STATUT_VALIDE = "valide"

#: Clé posée sur l'arrêt qui suit un écart quand la reprise n'a pas pu être
#: lue (bulletins illisibles ou non lus) : lue par `paliers_convention`.
REPRISE_NON_LUE = "reprise_non_lue"

#: Nature d'un jour d'écart. « Travaillé, réel saisi » : aucun bulletin ne le
#: contredit ; « travaillé » : un bulletin à 0 € de la période le peut.
_TRAVAILLE_REEL, _TRAVAILLE, _SANS_TRAVAIL, _INCONNU = (
    "travaille_reel", "travaille", "sans_travail", "inconnu",
)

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


def _mois_voisin(annee: int, mois: int, decalage: int) -> tuple[int, int]:
    rang = annee * 12 + (mois - 1) + decalage
    return rang // 12, rang % 12 + 1


# --- Le bulletin d'une période ---------------------------------------------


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


@dataclass(frozen=True)
class PeriodeDeBulletin:
    debut: date
    fin: date
    sans_travail: bool


def _periode(bulletin: Mapping[str, Any], annee: int, mois: int) -> Optional[tuple[date, date]]:
    """Les bornes de la période du bulletin ; sans bornes, le mois civil ; illisibles : None."""
    en_tete = (bulletin.get("payslip_data") or {}).get("en_tete") or {}
    brut_debut = en_tete.get("date_debut_periode") if isinstance(en_tete, Mapping) else None
    brut_fin = en_tete.get("date_fin_periode") if isinstance(en_tete, Mapping) else None
    if brut_debut in (None, "") and brut_fin in (None, ""):
        suivant = _mois_voisin(annee, mois, 1)
        return date(annee, mois, 1), date(*suivant, 1) - timedelta(days=1)
    debut, fin = _date(brut_debut), _date(brut_fin)
    if debut is None or fin is None or fin < debut:
        return None
    return debut, fin


def periodes_des_bulletins(bulletins: Iterable[Mapping[str, Any]]) -> list[PeriodeDeBulletin]:
    """La période de chaque bulletin repris ou validé, et s'il est sans travail.

    `bulletins` : lignes de `payslips` (year, month, origine, status,
    payslip_data), avec celles du mois d'avant pour lire les heures du mois.
    Un bulletin dont la période est illisible ne parle d'aucun jour
    (`_periodes_et_illisibles` dit lesquels).
    """
    return _periodes_et_illisibles(bulletins)[0]


def _periodes_et_illisibles(
    bulletins: Iterable[Mapping[str, Any]],
) -> tuple[list[PeriodeDeBulletin], set[tuple[int, int]]]:
    """Les périodes lisibles, et les mois (année, mois) des bulletins repris ou
    validés dont la période est illisible."""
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

    periodes: list[PeriodeDeBulletin] = []
    illisibles: set[tuple[int, int]] = set()
    for (annee, mois), lignes in par_mois.items():
        for b in lignes:
            if str(b.get("origine") or "") != ORIGINE_IMPORTE and str(b.get("status") or "") != STATUT_VALIDE:
                continue
            bornes = _periode(b, annee, mois)
            if bornes is None:
                illisibles.add((annee, mois))
                continue
            periodes.append(
                PeriodeDeBulletin(
                    *bornes,
                    sans_travail=bulletin_sans_travail(b.get("payslip_data") or {}, _cumul_avant(annee, mois)),
                )
            )
    return periodes, illisibles


def _couvert_par_un_bulletin_sans_travail(jour: date, periodes: list[PeriodeDeBulletin]) -> bool:
    couvrants = [p for p in periodes if p.debut <= jour <= p.fin]
    return bool(couvrants) and all(p.sans_travail for p in couvrants)


# --- Les jours d'un écart -------------------------------------------------


@dataclass
class Planning:
    """Le prévu et le réel des mois lus, jour par jour."""

    prevu: dict[date, Mapping[str, Any]]
    #: Le réel d'un jour : ses saisies additionnées (`_reel_du_mois`).
    reel: dict[date, Mapping[str, Any]]
    mois_lus: set[tuple[int, int]]


def _reel_saisi(entree: Optional[Mapping[str, Any]]) -> bool:
    """Des heures faites saisies (pas recopiées du planning faute de pointage)."""
    if not entree or entree.get("source_repli_planning"):
        return False
    return (_nombre(entree.get("heures_faites")) or 0.0) > 0


def _absence_partielle(entree: Mapping[str, Any]) -> Optional[bool]:
    """Une absence d'une partie de la journée : True ; entière : False ; inconnu : None."""
    quotite = _nombre(entree.get("quotite_absence"))
    if entree.get("demi_journee") or (quotite is not None and 0 < quotite < 1):
        return True
    heures = _nombre(entree.get("heures_prevues"))
    if heures is None or heures <= 0:
        return False
    # Absence posée en heures : rapportée aux heures prévues du jour avant l'absence.
    avant = entree.get("entree_avant_absence")
    prevues = _nombre(avant.get("heures_prevues")) if isinstance(avant, Mapping) else None
    if prevues is None or prevues <= 0:
        return None
    return heures < prevues - 0.005


def _nature_du_jour(jour: date, planning: Planning, arrets: list[tuple[date, date]]) -> str:
    """Ce que le planning et le réel disent du jour, avant les bulletins."""
    if any(d <= jour <= f for d, f in arrets):
        return _SANS_TRAVAIL
    entree = planning.prevu.get(jour)
    if entree is None:
        # Mois au planning sans ce jour : un week-end n'est pas travaillé.
        if (jour.year, jour.month) in planning.mois_lus and jour.weekday() >= 5:
            return _SANS_TRAVAIL
        return _INCONNU
    type_jour = str(entree.get("type") or "").strip().lower()
    if type_jour in TYPES_TRAVAILLES:
        heures = _nombre(entree.get("heures_prevues"))
        if heures is not None and heures <= 0:
            return _SANS_TRAVAIL
    elif type_jour in TYPES_ABSENCE:
        partielle = _absence_partielle(entree)
        if partielle is None:
            return _INCONNU
        if not partielle:
            return _SANS_TRAVAIL
    elif type_jour in TYPES_REPOS:
        return _SANS_TRAVAIL
    else:
        # Activité partielle, type inconnu : Martine ne tranche pas.
        return _INCONNU
    return _TRAVAILLE_REEL if _reel_saisi(planning.reel.get(jour)) else _TRAVAILLE


def _ecarts(arrets: list[dict[str, Any]]) -> list[tuple[dict[str, Any], date, date]]:
    """(premier arrêt d'une chaîne, premier jour, dernier jour) de chaque écart."""
    par_cle: dict[tuple[date, date, str], dict[str, Any]] = {}
    plan: list[ArretDuPlan] = []
    for arret in arrets:
        debut, fin = _date(arret.get("debut")), _date(arret.get("fin"))
        if debut is None or fin is None:
            continue
        a = ArretDuPlan(debut, fin, str(arret.get("type") or "maladie"))
        par_cle.setdefault((a.debut, a.fin, a.type_arret), arret)
        plan.append(a)
    return [
        (par_cle[(tete.debut, tete.fin, tete.type_arret)], fin_precedente + timedelta(days=1),
         tete.debut - timedelta(days=1))
        for tete, fin_precedente in ecarts_entre_chaines(plan)
        if (tete.debut - fin_precedente).days > 1
    ]


def _jours(debut: date, fin: date) -> Iterable[date]:
    jour = debut
    while jour <= fin:
        yield jour
        jour += timedelta(days=1)


def poser_les_reprises(
    arrets: list[dict[str, Any]],
    planning: Planning,
    lire_les_bulletins: Callable[[list[tuple[int, int]]], list[dict[str, Any]]],
    mois_du_bulletin: tuple[int, int],
) -> None:
    """Pose `reprise_avant` sur le premier arrêt de chaque chaîne qui suit un écart.

    `lire_les_bulletins(mois)` rend les bulletins des mois demandés ; il n'est
    appelé que si un écart a un jour travaillé (sans réel saisi) ou inconnu, et
    jamais pour le mois du bulletin calculé ni un mois postérieur.

    Un bulletin repris ou validé dont la période est illisible, d'un mois qui
    pouvait parler d'un jour douteux de l'écart : les bulletins ne tranchent pas
    cet écart (le planning seul, règle d'avant), et l'arrêt porte
    `reprise_non_lue` (sauf si un réel saisi tranche déjà).
    """
    ecarts = _ecarts(arrets)
    if not ecarts:
        return
    bornes = [
        (d, f) for d, f in ((_date(a.get("debut")), _date(a.get("fin"))) for a in arrets)
        if d is not None and f is not None
    ]
    natures = {
        id(arret): {jour: _nature_du_jour(jour, planning, bornes) for jour in _jours(debut, fin)}
        for arret, debut, fin in ecarts
    }
    # Un bulletin peut couvrir un jour du mois d'avant (période décalée) ; ses
    # heures du mois se lisent contre le cumul du mois d'avant.
    a_lire: set[tuple[int, int]] = set()
    for jours in natures.values():
        for jour, nature in jours.items():
            if nature in (_TRAVAILLE, _INCONNU):
                for decalage in (-1, 0, 1):
                    a_lire.add(_mois_voisin(jour.year, jour.month, decalage))
    a_lire = {m for m in a_lire if m < mois_du_bulletin}
    periodes, illisibles = (
        _periodes_et_illisibles(lire_les_bulletins(sorted(a_lire))) if a_lire else ([], set())
    )
    for arret, _debut, _fin in ecarts:
        jours = natures[id(arret)]
        douteux = {j for j, n in jours.items() if n in (_TRAVAILLE, _INCONNU)}
        # Un bulletin illisible pouvait couvrir un jour douteux : aucun bulletin
        # ne tranche cet écart (un lisible à 0 € ne dit pas tout du mois).
        bulletins_surs = not any(
            _mois_voisin(j.year, j.month, d) in illisibles for j in douteux for d in (-1, 0, 1)
        )
        vus = set()
        for jour, nature in jours.items():
            if (
                bulletins_surs
                and jour in douteux
                and _couvert_par_un_bulletin_sans_travail(jour, periodes)
            ):
                nature = _SANS_TRAVAIL
            vus.add(nature)
        if _TRAVAILLE_REEL not in vus and not bulletins_surs:
            arret[REPRISE_NON_LUE] = True
            logger.warning(
                "Reprise du travail avant l'arrêt du %s : bulletin de période illisible, "
                "règle d'avant (crédit neuf après un écart)",
                arret.get("debut"),
            )
        if vus & {_TRAVAILLE, _TRAVAILLE_REEL}:
            arret["reprise_avant"] = True
        elif _INCONNU not in vus:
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


def _jours_du_mois(annee: int, mois: int, calendrier: Any) -> dict[date, Mapping[str, Any]]:
    jours: dict[date, Mapping[str, Any]] = {}
    for jour in calendrier if isinstance(calendrier, list) else []:
        try:
            jours[date(annee, mois, int((jour or {}).get("jour")))] = jour
        except (TypeError, ValueError):
            continue
    return jours


def _reel_du_mois(annee: int, mois: int, calendrier: Any) -> dict[date, Mapping[str, Any]]:
    """Le réel de chaque jour : ses saisies additionnées, jamais la dernière seule.

    Les saisies recopiées du planning (`source_repli_planning`) ne sont pas des
    saisies : un jour qui n'a qu'elles reste « recopié »."""
    heures: dict[date, float] = {}
    saisis: set[date] = set()
    for entree in calendrier if isinstance(calendrier, list) else []:
        if not isinstance(entree, Mapping):
            continue
        try:
            jour = date(annee, mois, int(entree.get("jour")))
        except (TypeError, ValueError):
            continue
        heures.setdefault(jour, 0.0)
        if entree.get("source_repli_planning"):
            continue
        saisis.add(jour)
        heures[jour] += _nombre(entree.get("heures_faites")) or 0.0
    return {
        jour: {"heures_faites": round(total, 2), **({} if jour in saisis else {"source_repli_planning": True})}
        for jour, total in heures.items()
    }


def arrets_connus_du_salarie(employee_id: str, annee: int, mois: int) -> list[dict[str, Any]]:
    """[{debut, fin, type[, reprise_avant]}] des arrêts lus aux calendriers, de l'année d'avant au mois."""
    from app.core.database import supabase

    lignes = (
        supabase.table("employee_schedules")
        .select("year, month, planned_calendar, actual_hours")
        .eq("employee_id", employee_id)
        .gte("year", annee - 1)
        .lte("year", annee)
        .execute()
        .data
    ) or []
    arrets: dict[tuple[str, str], str] = {}
    planning = Planning(prevu={}, reel={}, mois_lus=set())
    for ligne in lignes:
        a, m = int(ligne.get("year") or 0), int(ligne.get("month") or 0)
        if a == annee and m > mois:
            continue
        calendrier: Any = (ligne.get("planned_calendar") or {}).get("calendrier_prevu") or []
        if isinstance(calendrier, list) and calendrier:
            planning.mois_lus.add((a, m))
        planning.prevu.update(_jours_du_mois(a, m, calendrier))
        reel = ligne.get("actual_hours") or {}
        # Un réel recopié du planning (mois sans pointage) n'est pas un pointage.
        if isinstance(reel, Mapping) and reel.get("source") != "calendrier_prevu":
            planning.reel.update(_reel_du_mois(a, m, reel.get("calendrier_reel")))
        for jour in calendrier if isinstance(calendrier, list) else []:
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
            connus,
            planning,
            lambda demandes: _bulletins_des_mois(employee_id, demandes),
            (annee, mois),
        )
    except Exception:  # noqa: BLE001 - sans bulletins lus, la règle d'avant, et l'arrêt le porte
        logger.warning(
            "Reprise du travail entre deux arrêts non lue pour le salarié %s : "
            "règle d'avant (crédit neuf après un écart)",
            employee_id,
            exc_info=True,
        )
        for arret in connus:
            arret.pop("reprise_avant", None)
        try:
            tetes = [arret for arret, _debut, _fin in _ecarts(connus)]
        except Exception:  # noqa: BLE001 - au pire, chaque arrêt
            tetes = connus
        for arret in tetes:
            arret[REPRISE_NON_LUE] = True
    return connus


__all__ = [
    "PeriodeDeBulletin",
    "Planning",
    "arrets_connus_du_salarie",
    "bulletin_sans_travail",
    "periodes_des_bulletins",
    "poser_les_reprises",
]
