"""Le contrat qui vaut pour un mois de paie, et sa date de sortie.

La clôture d'un départ efface `current_exit_id` de la fiche : la date de sortie
ne se lisait plus que sur la fin de contrat, absente d'un CDI ou d'un
apprentissage. Un départ clôturé avant son bulletin de sortie rendait ce
bulletin impossible (« Ce collaborateur n'est pas actif », relevé du
12/10/2026, [D3]). La sortie d'un salarié parti se lit donc sur le départ de son
contrat en cours : le premier départ daté depuis le début de ce contrat, archivé
ou non, hors départ annulé et hors transfert.

Après « Nouveau contrat », la fiche décrit le nouveau contrat : un mois de
l'ancien se calcule sur la fiche que ce contrat avait, rangée avec lui
(`employee_contract_periods.fiche`) [D4]. Le mois où l'ancien finit et où le
nouveau commence a deux bulletins ; celui de l'ancien se demande par son
contrat rangé (`contract_period_id`) [D3].
"""

from __future__ import annotations

from datetime import date
from typing import Any, Mapping

from app.core.database import supabase
from app.core.logging import get_logger
from app.modules.employees.domain.duree_datee import (
    fiche_du_mois as duree_du_mois_sur_la_fiche,
    seuils_du_bulletin,
    temps_partiel_au_fil_des_mois,
)
from app.modules.collective_agreements.domain.convention_datee import (
    fiche_a_la_date,
    fin_du_mois,
)

logger = get_logger(__name__)

STATUTS_PARTIS = ("parti", "sorti", "inactif")
_DEPARTS_ANNULES = ("annulee", "annule", "cancelled", "canceled")


def _date(valeur: Any) -> date | None:
    if isinstance(valeur, date):
        return valeur
    if isinstance(valeur, str) and valeur.strip():
        try:
            return date.fromisoformat(valeur.strip()[:10])
        except ValueError:
            return None
    return None


def debut_du_contrat(employee: Mapping[str, Any]) -> date | None:
    """Le début du contrat de la fiche, comme la garde de présence de la paie."""
    return _date(employee.get("date_debut_execution") or employee.get("hire_date"))


class LecteurContrats:
    """Ce qui se lit en base (doublé en test)."""

    def sortie_du_contrat(self, employee_id: str, debut: date) -> str | None:
        """Dernier jour travaillé du premier départ daté depuis `debut`."""
        lignes = (
            supabase.table("employee_exits")
            .select("last_working_day, status, exit_type")
            .eq("employee_id", employee_id)
            .gte("last_working_day", debut.isoformat())
            .order("last_working_day")
            .execute()
            .data
        ) or []
        for ligne in lignes:
            if str(ligne.get("status") or "").lower() in _DEPARTS_ANNULES:
                continue
            if ligne.get("exit_type") == "transfert" or not ligne.get("last_working_day"):
                continue
            return str(ligne["last_working_day"])[:10]
        return None

    def contrat_passe_du_mois(self, employee_id: str, year: int, month: int) -> dict | None:
        """Le contrat rangé qui couvre au moins un jour du mois, le plus récent."""
        premier = date(year, month, 1)
        dernier = date(year + (month == 12), month % 12 + 1, 1)
        lignes = (
            supabase.table("employee_contract_periods")
            .select("*")
            .eq("employee_id", employee_id)
            .lt("date_debut", dernier.isoformat())
            .gte("date_fin", premier.isoformat())
            .order("date_fin", desc=True)
            .limit(1)
            .execute()
            .data
        ) or []
        return dict(lignes[0]) if lignes else None

    def contrat_range(self, period_id: str) -> dict | None:
        """Le contrat rangé, par son id."""
        lignes = (
            supabase.table("employee_contract_periods")
            .select("*")
            .eq("id", period_id)
            .limit(1)
            .execute()
            .data
        ) or []
        return dict(lignes[0]) if lignes else None

    def contrat_qui_finit_dans_le_mois(self, employee_id: str, year: int, month: int) -> dict | None:
        """Le contrat rangé avec sa fiche dont le dernier jour tombe dans le mois."""
        premier = date(year, month, 1)
        dernier = date(year + (month == 12), month % 12 + 1, 1)
        lignes = (
            supabase.table("employee_contract_periods")
            .select("*")
            .eq("employee_id", employee_id)
            .gte("date_fin", premier.isoformat())
            .lt("date_fin", dernier.isoformat())
            .order("date_fin", desc=True)
            .execute()
            .data
        ) or []
        return next((dict(l) for l in lignes if isinstance(l.get("fiche"), dict) and l["fiche"]), None)


lecteur_contrats = LecteurContrats()


def _sur_la_fiche_rangee(employee: Mapping[str, Any], rangee: Mapping[str, Any]) -> dict[str, Any]:
    """La fiche d'un contrat rangé : « parti », sans départ en cours (sa sortie se
    lit sur son départ, archivé)."""
    return {
        **employee,
        **rangee,
        "employment_status": "parti",
        "current_exit_id": None,
        "exit_last_working_day": None,
        "exit_type": None,
        "exit_status": None,
    }


def fiche_du_mois(
    employee: Mapping[str, Any],
    year: int,
    month: int,
    contract_period_id: str | None = None,
) -> dict[str, Any]:
    """La fiche sur laquelle le mois se calcule, avec la classification qui vaut
    au dernier jour du mois (changement daté, `convention_datee`), et la durée
    hebdomadaire de ce jour-là (horaire daté, `duree_datee`). Sans changement
    daté, la classification et la durée sont celles de la fiche, inchangées."""
    fiche = _fiche_du_contrat(employee, year, month, contract_period_id)
    # La durée d'abord : la liste des durées d'avant est dans la classification
    # de la fiche, que la classification datée peut remplacer par l'ancienne.
    fiche = duree_du_mois_sur_la_fiche(fiche, year, month)
    return fiche_a_la_date(fiche, fin_du_mois(year, month))


def seuils_dates_du_mois(
    employee: Mapping[str, Any],
    year: int,
    month: int,
    contract_period_id: str | None = None,
) -> dict[date, float]:
    """{lundi: seuil d'heures} des semaines du bulletin dont la durée n'est pas
    celle du mois (horaire daté) ; vide sans changement daté."""
    try:
        fiche = _fiche_du_contrat(employee, year, month, contract_period_id)
    except ValueError:
        return {}
    return seuils_du_bulletin(fiche, year, month)


def temps_partiel_du_mois(
    employee: Mapping[str, Any],
    year: int,
    month: int,
    *,
    entree: date | None = None,
    sortie: date | None = None,
    contract_period_id: str | None = None,
) -> dict[str, Any] | None:
    """Le temps partiel du mois et des mois d'avant (`temps_partiel_au_fil_des_mois`),
    lu comme les seuils sur la fiche entière : `fiche_du_mois` peut avoir remplacé
    la classification, où la liste des durées d'avant est rangée."""
    try:
        fiche = _fiche_du_contrat(employee, year, month, contract_period_id)
    except ValueError:
        return None
    return temps_partiel_au_fil_des_mois(fiche, year, month, entree=entree, sortie=sortie)


def _fiche_du_contrat(
    employee: Mapping[str, Any],
    year: int,
    month: int,
    contract_period_id: str | None = None,
) -> dict[str, Any]:
    """La fiche du contrat sur lequel le mois se calcule.

    Avec `contract_period_id` : la fiche de ce contrat rangé, quel que soit le
    mois. C'est le bulletin de l'ancien contrat dans un mois partagé [D3]. Sans
    fiche rangée, ou pour le contrat d'un autre salarié : refus (`ValueError`),
    jamais le calcul d'un contrat sur la fiche d'un autre.

    Un mois d'avant le contrat en cours appartient à un contrat rangé par
    « Nouveau contrat » : il se calcule sur la fiche que ce contrat avait,
    rangée avec lui, « parti » et sans départ en cours (sa sortie se lit sur son
    départ, archivé). Sans fiche rangée (contrat passé saisi à la main), rien
    ne change : le mois reste refusé plutôt que calculé sur la fiche d'un autre
    contrat [D4].
    """
    if contract_period_id:
        periode = lecteur_contrats.contrat_range(str(contract_period_id)) or {}
        rangee = periode.get("fiche")
        if (
            not isinstance(rangee, dict)
            or not rangee
            or str(periode.get("employee_id")) != str(employee.get("id"))
        ):
            raise ValueError(
                "Le contrat précédent de ce bulletin n'a pas sa fiche rangée : "
                "son bulletin ne peut pas être recalculé."
            )
        return _sur_la_fiche_rangee(employee, rangee)
    debut = debut_du_contrat(employee)
    if debut is None or (year, month) >= (debut.year, debut.month) or not employee.get("id"):
        return dict(employee)
    periode = lecteur_contrats.contrat_passe_du_mois(str(employee["id"]), year, month)
    rangee = (periode or {}).get("fiche")
    if not isinstance(rangee, dict) or not rangee:
        return dict(employee)
    return _sur_la_fiche_rangee(employee, rangee)


def mois_partage(employee: Mapping[str, Any], year: int, month: int) -> dict | None:
    """Le contrat rangé qui finit dans un mois où le contrat de la fiche commence, ou None.

    Ce mois a deux bulletins : celui du contrat de la fiche, et celui de ce
    contrat rangé [D3]. Se lit sur la fiche et les contrats rangés, pas sur les
    bulletins : le second reste proposé même supprimé.
    """
    debut = debut_du_contrat(employee)
    if debut is None or (debut.year, debut.month) != (year, month) or not employee.get("id"):
        return None
    periode = lecteur_contrats.contrat_qui_finit_dans_le_mois(str(employee["id"]), year, month)
    if not periode:
        return None
    fin = _date(periode.get("date_fin"))
    return periode if fin is not None and fin < debut else None


def sortie_du_contrat_en_cours(employee: Mapping[str, Any]) -> str | None:
    """Date de sortie d'un salarié parti dont le départ est clôturé, ou None.

    Seulement pour un salarié parti sans départ en cours : un départ en cours se
    lit par `current_exit_id`, un salarié actif n'a pas de sortie à chercher.
    """
    statut = str(employee.get("employment_status") or "actif").lower()
    if statut not in STATUTS_PARTIS or employee.get("current_exit_id"):
        return None
    debut = debut_du_contrat(employee)
    if debut is None or not employee.get("id"):
        return None
    try:
        return lecteur_contrats.sortie_du_contrat(str(employee["id"]), debut)
    except Exception:  # noqa: BLE001 — sans lecture, la fin de contrat de la fiche reste
        logger.warning("Départ du contrat en cours non lu (%s).", employee.get("id"), exc_info=True)
        return None
