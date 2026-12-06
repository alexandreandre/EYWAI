"""La période à saisir pour la paie d'un mois — règles pures.

Le bulletin porte le mois civil ; les heures (heures sup, paniers) suivent la
fenêtre des variables (`shared.domain.periode_variables`). Le moteur lit
l'union des deux (`payslip_run_heures.creer_calendrier_etendu`). Le contrôle
amont doit juger la même union : sinon il bloque des jours que le moteur ne
lit pas (27–31/07 chez Colorplast, juillet 2026) et se tait sur ceux qu'il lit
(22–30/06). Constat du 20/09/2026, dossier salarié 044.

Module pur : l'appelant fournit la fenêtre, les calendriers et le contrat.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Iterable, Literal, Mapping, Sequence

from app.modules.schedules.domain.absent_a_typer import est_absent_a_typer
from app.modules.schedules.domain.calendar_generation_rules import (
    SCOPE_ORDER,
    WORK_TYPES,
    day_config_map,
    plan_couvre,
)
from app.modules.schedules.domain.conflits_arret import JourEnConflit, jours_en_conflit
from app.modules.schedules.domain.ecart_rules import (
    a_des_heures_pointees,
    is_day_ready_for_payroll,
)
from app.shared.domain.periode_variables import fin_au_depart

Motif = Literal["planning_absent", "prevu_sans_reel", "prevu_sans_heures", "reel_a_zero"]
#: (année, mois) → (calendrier prévu, calendrier réel) tels que stockés.
Calendriers = Mapping[tuple[int, int], tuple[list[dict[str, Any]], list[dict[str, Any]]]]

#: À partir de ce nombre de jours pointés sans prévu, le bulletin ne se force plus :
#: le moteur compterait chacune de ces heures en heure supplémentaire (contrôle du
#: 10/11/2026 : 13 salariés, brut jusqu'à trois fois trop haut). En dessous, c'est
#: une journée en plus, qu'une gestionnaire peut vouloir payer.
SEUIL_POINTES_SANS_PREVU = 3


@dataclass(frozen=True)
class JourASaisir:
    jour: date
    #: Dans la fenêtre des variables : le moteur lira ce jour pour les heures.
    bloquant: bool
    motif: Motif


@dataclass(frozen=True)
class PeriodeASaisir:
    debut: date
    fin: date
    fenetre: tuple[date, date]
    mois_civil: tuple[date, date]
    manquants: tuple[JourASaisir, ...]
    #: D'où vient la fenêtre : « regle » (société) ou « manuel » (surcharge du mois).
    origine: str = "regle"
    #: Heures saisies un jour d'arrêt ou d'absence non travaillée, sur l'union
    #: (`domain.conflits_arret`). Ce ne sont pas des jours à saisir : le statut
    #: n'en dépend pas ; la génération les refuse à part.
    conflits: tuple[JourEnConflit, ...] = ()
    #: Jours marqués « absent » à l'import, sans type encore : ni à saisir ni
    #: en conflit ; la génération les refuse à part, sans forçage.
    absents_a_typer: tuple[date, ...] = ()
    #: Jours de la fenêtre avec des heures pointées, mais aucune heure prévue.
    pointes_sans_prevu: tuple[date, ...] = ()

    @property
    def bloquants(self) -> tuple[JourASaisir, ...]:
        return tuple(j for j in self.manquants if j.bloquant)

    @property
    def informatifs(self) -> tuple[JourASaisir, ...]:
        return tuple(j for j in self.manquants if not j.bloquant)

    @property
    def statut(self) -> str:
        """`a_saisir` dès qu'un jour de la fenêtre manque, `saisi` sinon."""
        return "a_saisir" if self.bloquants else "saisi"


def _motif(planned: dict[str, Any] | None, actual: dict[str, Any] | None) -> Motif:
    """Pourquoi un jour n'est pas prêt — la décision, elle, reste à `is_day_ready_for_payroll`."""
    if not planned:
        return "planning_absent"
    if planned.get("heures_prevues") is None:
        return "prevu_sans_heures"
    if not actual or actual.get("heures_faites") is None:
        return "prevu_sans_reel"
    return "reel_a_zero"


def _chevauche(plan: Mapping[str, Any], debut: date, fin: date) -> bool:
    try:
        depart = date.fromisoformat(str(plan.get("start_date"))[:10]) if plan.get("start_date") else None
        arrivee = date.fromisoformat(str(plan.get("end_date"))[:10]) if plan.get("end_date") else None
    except ValueError:
        return False
    return (depart is None or depart <= fin) and (arrivee is None or arrivee >= debut)


def week_ends_du_modele(
    plans: Iterable[Mapping[str, Any]],
    modeles: Mapping[str, Mapping[str, Any]],
    salarie: Mapping[str, Any],
    debut: date,
    fin: date,
) -> frozenset[int]:
    """Les jours du week-end (5 = samedi, 6 = dimanche) que le modèle de semaine
    du salarié travaille entre `debut` et `fin`.

    Le modèle est celui des plans actifs qui le couvrent sur la période, de la
    portée la plus précise (salarié, service, équipe, société) : la génération
    du planning les applique dans cet ordre, le plus précis en dernier. Un samedi
    travaillé une fois au planning (modulation, samedi exceptionnel) ne change
    pas le modèle.
    """
    couvrants = [
        plan
        for plan in plans
        if plan.get("is_active", True)
        and plan.get("template_cycle")
        and plan_couvre(dict(plan), dict(salarie))
        and _chevauche(plan, debut, fin)
    ]
    if not couvrants:
        return frozenset()
    rang = max(SCOPE_ORDER.get(str(p.get("scope_type") or "company"), 0) for p in couvrants)
    jours: set[int] = set()
    for plan in couvrants:
        if SCOPE_ORDER.get(str(plan.get("scope_type") or "company"), 0) != rang:
            continue
        for modele_id in plan.get("template_cycle") or []:
            for numero, config in day_config_map((modeles.get(str(modele_id)) or {}).get("day_configs") or []).items():
                if numero in (6, 7) and config.get("type") in WORK_TYPES:
                    jours.add(numero - 1)
    return frozenset(jours)


def _par_jour(entrees: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    for entree in entrees:
        try:
            out[int(entree["jour"])] = entree
        except (KeyError, TypeError, ValueError):
            continue
    return out


def periode_a_saisir(
    *,
    annee: int,
    mois: int,
    fenetre: tuple[date, date],
    calendriers: Calendriers,
    date_entree: date | None = None,
    date_sortie: date | None = None,
    forfait: bool = False,
    origine: str = "regle",
    absences_validees: Sequence[Mapping[str, Any]] | None = None,
    week_ends_travailles: frozenset[int] = frozenset(),
) -> PeriodeASaisir:
    """Les jours manquants sur l'union du mois civil et de la fenêtre des variables.

    - Un forfait jour est jugé sur le mois civil seul : présence en jours, pas
      d'heures, la fenêtre des variables ne le concerne pas.
    - Rien n'est attendu avant l'entrée ni après la sortie, comme le moteur qui
      écarte tout événement hors contrat.
    - Un jour sans planning n'est attendu qu'un jour ouvré (lundi à vendredi)
      ou un jour du week-end que le modèle de semaine du salarié travaille
      (`week_ends_travailles`, cf. `week_ends_du_modele`). Un week-end sans
      planning ni heure pointée est sinon un repos, que le mois ait ou non une
      ligne : un planning partiel ne rend plus chaque week-end bloquant (Cartol,
      octobre 2026 : six refus pour « 26/09–27/09 »). Un samedi exceptionnel au
      planning ne fait pas travailler tous les samedis.
    - Un jour travaillé sans réel ne manque que chez un salarié qui pointe : une
      heure au moins au réel sur les mois de la période. Le moteur lit alors le
      réel, et un jour vide y vaut 0 h contre l'horaire — une semaine entière à
      −39 h efface les heures sup du mois avec la compensation entre semaines
      (02/10/2026). Sans aucune heure pointée, le moteur paie le prévu
      (`payroll.planning_repli.mois_sans_pointage`) : rien n'est à saisir.
      Un 0 h saisi un jour travaillé manque toujours.
    - Les heures saisies un jour d'arrêt ou d'absence non travaillée sont
      relevées sur la même union et dans les mêmes bornes (`conflits`) ; les
      arrêts validés (`absences_validees`) y ajoutent leurs week-ends, repos et
      fériés, que le planning ne retype pas.
    """
    mois_civil = (date(annee, mois, 1), date(annee, mois, calendar.monthrange(annee, mois)[1]))
    if forfait:
        fenetre = mois_civil
    # Mois de sortie : le moteur lit jusqu'au dernier jour du contrat.
    fenetre = (fenetre[0], fin_au_depart(fenetre[1], annee, mois, date_sortie))
    debut, fin = min(mois_civil[0], fenetre[0]), max(mois_civil[1], fenetre[1])
    par_mois = {cle: (_par_jour(prevu), _par_jour(reel)) for cle, (prevu, reel) in calendriers.items()}
    pointe = any(
        a_des_heures_pointees(list(reel.values()))
        for cle, (_, reel) in par_mois.items()
        if (debut.year, debut.month) <= cle <= (fin.year, fin.month)
    )

    def jour_du_modele(d: date) -> bool:
        return d.weekday() < 5 or d.weekday() in week_ends_travailles

    manquants: list[JourASaisir] = []
    absents: list[date] = []
    pointes_sans_prevu: list[date] = []
    jour = debut
    while jour <= fin:
        hors_contrat = (date_entree is not None and jour < date_entree) or (
            date_sortie is not None and jour > date_sortie
        )
        if not hors_contrat:
            dans_fenetre = fenetre[0] <= jour <= fenetre[1]
            planning = par_mois.get((jour.year, jour.month))
            if planning is not None and est_absent_a_typer(planning[0].get(jour.day)):
                absents.append(jour)
            if planning is None:
                if jour_du_modele(jour):
                    manquants.append(JourASaisir(jour, dans_fenetre, "planning_absent"))
            else:
                planned, actual = planning[0].get(jour.day), planning[1].get(jour.day)
                repos_du_modele = (
                    not planned
                    and not jour_du_modele(jour)
                    and not (actual and a_des_heures_pointees([actual]))
                )
                if not repos_du_modele and not is_day_ready_for_payroll(
                    planned, actual, forfait=forfait
                ):
                    motif = _motif(planned, actual)
                    if pointe or motif != "prevu_sans_reel":
                        manquants.append(JourASaisir(jour, dans_fenetre, motif))
                    if (
                        dans_fenetre
                        and not forfait
                        and motif in ("planning_absent", "prevu_sans_heures")
                        and actual
                        and a_des_heures_pointees([actual])
                    ):
                        pointes_sans_prevu.append(jour)
        jour += timedelta(days=1)

    def dans_la_periode(c: JourEnConflit) -> bool:
        try:
            d = date(c.annee or annee, c.mois or mois, c.jour)
        except ValueError:
            return False
        return (
            debut <= d <= fin
            and (date_entree is None or d >= date_entree)
            and (date_sortie is None or d <= date_sortie)
        )

    conflits = [
        c
        for (a, m), (prevu, reel) in sorted(calendriers.items())
        for c in jours_en_conflit(
            [{**e, "annee": a, "mois": m} for e in prevu if isinstance(e, dict)],
            [{**e, "annee": a, "mois": m} for e in reel if isinstance(e, dict)],
            [dict(x) for x in absences_validees or []],
        )
        if dans_la_periode(c)
    ]
    return PeriodeASaisir(
        debut, fin, fenetre, mois_civil, tuple(manquants), origine, tuple(conflits),
        tuple(absents), tuple(pointes_sans_prevu),
    )


def plages(jours: Iterable[date]) -> list[tuple[date, date]]:
    """Regroupe des dates triées en plages de jours consécutifs."""
    groupes: list[tuple[date, date]] = []
    for jour in sorted(jours):
        if groupes and jour == groupes[-1][1] + timedelta(days=1):
            groupes[-1] = (groupes[-1][0], jour)
        else:
            groupes.append((jour, jour))
    return groupes


def libelle_plages(jours: Iterable[date]) -> str:
    """« 22/06–26/06, 29/06–30/06 » — pour un message qui nomme ce qui manque."""
    return ", ".join(
        f"{a:%d/%m}" if a == b else f"{a:%d/%m}–{b:%d/%m}" for a, b in plages(jours)
    )


#: Pourquoi un jour manque, dit à la gestionnaire — dans cet ordre.
_RAISONS: dict[str, str] = {
    "planning_absent": "pas de planning",
    "prevu_sans_heures": "planning sans heures prévues",
    "prevu_sans_reel": "heures réelles non saisies",
    "reel_a_zero": "0 h au réel un jour travaillé",
}


def raisons_en_clair(jours: Iterable[JourASaisir]) -> str:
    """« heures réelles non saisies, 0 h au réel un jour travaillé » : ce qu'il
    faut corriger. Une semaine créée à vide se voit au calendrier comme une
    semaine saisie ; sans la raison, le refus ne dit pas où regarder."""
    motifs = {j.motif for j in jours}
    return ", ".join(texte for motif, texte in _RAISONS.items() if motif in motifs)


def message_planning_a_poser(prenom: str, jours: Sequence[date]) -> str:
    """Ce que voit la gestionnaire : ce qui manque, le risque, et quoi faire."""
    return (
        f"{prenom} n'a pas de planning prévu pour {len(jours)} jours pointés "
        f"({libelle_plages(jours)}). Sans planning, Martine compterait toutes ces heures "
        "en heures supplémentaires. Posez son planning dans le calendrier, puis relancez "
        "le bulletin."
    )


__all__ = [
    "JourASaisir",
    "PeriodeASaisir",
    "SEUIL_POINTES_SANS_PREVU",
    "libelle_plages",
    "message_planning_a_poser",
    "periode_a_saisir",
    "plages",
    "raisons_en_clair",
    "week_ends_du_modele",
]
