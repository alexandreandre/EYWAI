"""Charge ce qu'il faut pour juger la période à saisir d'un mois.

La fenêtre vient du même endroit que pour le moteur
(`periode_variables_service.resoudre_fenetre_variables`) ; les plannings des
mois couverts par l'union sont lus en une requête par mois ; le contrat borne
la période. Le jugement lui-même est dans `domain.periode_a_saisir`.
"""

from __future__ import annotations

import logging
from datetime import date
from typing import Any

from app.modules.payroll.application.periode_variables_service import (
    resoudre_fenetre_variables,
)
from app.modules.schedules.domain.ecart_rules import parse_iso_date
from app.modules.schedules.domain.periode_a_saisir import (
    PeriodeASaisir,
    periode_a_saisir,
    week_ends_du_modele,
)
from app.modules.schedules.infrastructure.arrets_valides import arrets_valides_reader
from app.modules.schedules.infrastructure.repository import schedule_repository
from app.modules.schedules.infrastructure.schedule_plans_repository import (
    modeles_de_semaine_reader,
)
from app.shared.domain.employment_rules import is_forfait_jour
from app.shared.domain.periode_variables import bornes_mois_civil, semaines_iso


logger = logging.getLogger(__name__)


class ArretsIllisibles(Exception):
    """Les arrêts validés n'ont pas pu être lus alors qu'ils étaient exigés."""


def _mois_couverts(debut: date, fin: date) -> list[tuple[int, int]]:
    mois: list[tuple[int, int]] = []
    annee, m = debut.year, debut.month
    while (annee, m) <= (fin.year, fin.month):
        mois.append((annee, m))
        annee, m = (annee + 1, 1) if m == 12 else (annee, m + 1)
    return mois


def _bornes_contrat(employee: dict[str, Any]) -> tuple[date | None, date | None]:
    """Entrée : `hire_date`. Sortie : dernier jour travaillé de la sortie en cours,
    sinon la fin de contrat — la résolution qu'utilise déjà le STC."""
    entree = parse_iso_date(employee.get("hire_date"))
    sortie = parse_iso_date(
        employee.get("exit_last_working_day") or employee.get("contract_end_date")
    )
    return entree, sortie


def _calendriers(
    ligne: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]] | None:
    if ligne is None:
        return None
    prevu = (ligne.get("planned_calendar") or {}).get("calendrier_prevu") or []
    reel = (ligne.get("actual_hours") or {}).get("calendrier_reel") or []
    return list(prevu), list(reel)


def charger_periodes_a_saisir(
    company_id: str,
    employees: list[dict[str, Any]],
    annee: int,
    mois: int,
    *,
    arrets_obligatoires: bool = False,
) -> dict[str, PeriodeASaisir]:
    """La période à saisir de chaque salarié, en une lecture par mois couvert.

    Les arrêts validés rattachent leurs week-ends aux conflits. S'ils ne se
    lisent pas : les écrans de lecture (tableau de bord, revue pré-paie)
    continuent sans eux, avec un avertissement ; la génération
    (`arrets_obligatoires`) reçoit `ArretsIllisibles` et refuse.
    """
    fenetre = resoudre_fenetre_variables(str(company_id), annee, mois)
    debut_mois, fin_mois = bornes_mois_civil(annee, mois)
    ids = [str(e["id"]) for e in employees if e.get("id")]
    debut_union, fin_union = min(debut_mois, fenetre.debut), max(fin_mois, fenetre.fin)
    lignes = {
        cle: schedule_repository.list_schedules_for_employees(ids, cle[0], cle[1])
        for cle in _mois_couverts(debut_union, fin_union)
    }
    # Les week-ends d'un arrêt gardent leur type au planning : seul l'arrêt
    # validé dit qu'ils sont couverts (heures saisies = conflit).
    try:
        arrets = arrets_valides_reader.par_salarie(ids, debut_union, fin_union)
    except Exception as exc:  # noqa: BLE001 — lecture annexe, décision ci-dessous
        if arrets_obligatoires:
            raise ArretsIllisibles(str(exc)) from exc
        logger.warning(
            "Arrêts validés illisibles (%s, %02d/%d) : période jugée sans eux — %s",
            company_id,
            mois,
            annee,
            exc,
        )
        arrets = {}
    # Le modèle de semaine dit quels week-ends sont travaillés. Illisible : un
    # week-end sans planning reste un repos, comme un mois sans ligne.
    try:
        plans, modeles = modeles_de_semaine_reader.plans_et_modeles(str(company_id))
    except Exception as exc:  # noqa: BLE001 — lecture annexe, repli ci-dessous
        logger.info(
            "Modèles de semaine illisibles (%s) : week-ends sans planning jugés en repos — %s",
            company_id,
            exc,
        )
        plans, modeles = [], {}
    resultat: dict[str, PeriodeASaisir] = {}
    for employee in employees:
        eid = str(employee.get("id") or "")
        if not eid:
            continue
        calendriers = {}
        for cle, par_salarie in lignes.items():
            cal = _calendriers(par_salarie.get(eid))
            if cal is not None:
                calendriers[cle] = cal
        entree, sortie = _bornes_contrat(employee)
        resultat[eid] = periode_a_saisir(
            annee=annee,
            mois=mois,
            fenetre=(fenetre.debut, fenetre.fin),
            calendriers=calendriers,
            date_entree=entree,
            date_sortie=sortie,
            forfait=is_forfait_jour(employee.get("statut"), employee.get("is_forfait_jour")),
            origine=fenetre.origine,
            absences_validees=arrets.get(eid, []),
            week_ends_travailles=week_ends_du_modele(
                plans, modeles, employee, debut_union, fin_union
            ),
        )
    return resultat


def charger_periode_a_saisir(
    company_id: str,
    employee: dict[str, Any],
    annee: int,
    mois: int,
    *,
    arrets_obligatoires: bool = False,
) -> PeriodeASaisir:
    return charger_periodes_a_saisir(
        company_id, [employee], annee, mois, arrets_obligatoires=arrets_obligatoires
    )[str(employee["id"])]


def resume_api(periode: PeriodeASaisir) -> dict[str, Any]:
    """Les champs additifs des réponses (422, avertissements, anomalies)."""
    debut, fin = periode.fenetre
    return {
        "fenetre": {
            "debut": debut.isoformat(),
            "fin": fin.isoformat(),
            "semaines": semaines_iso(debut, fin),
            "origine": periode.origine,
        },
        "jours_manquants": [j.jour.isoformat() for j in periode.bloquants],
        "jours_informatifs": [j.jour.isoformat() for j in periode.informatifs],
    }


__all__ = [
    "ArretsIllisibles",
    "charger_periode_a_saisir",
    "charger_periodes_a_saisir",
    "resume_api",
]
