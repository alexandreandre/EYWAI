"""Vocabulaire partagé des jours de planning issus d'une absence validée.

Un jour de `planned_calendar` peut porter des métadonnées d'absence : nature de
l'arrêt, subrogation, historique des arrêts de l'année, vrai début d'un arrêt
multi-mois… Ces clés sont écrites par la validation d'absence et lues par le
moteur de paie (maintien de salaire, IJSS). Elles sont donc **propriété du
serveur** : une écriture de planning les reprend depuis l'entrée stockée et ne
les lit jamais du payload entrant, sans quoi n'importe quel porteur de
`schedules.update` pourrait fabriquer un arrêt de travail — ou « copier le mois
précédent » rejouer un arrêt sur un mois qui n'en a pas.

Ce module est pur (aucune I/O) et volontairement neutre : il est partagé par
schedules (fusion, régénération, import de pointages), absences (pose du
marqueur) et les scripts de reprise, qui en dupliquaient jusqu'ici des variantes
divergentes.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Mapping, Optional

# Valeur du marqueur de provenance posé sur un jour issu d'une absence validée.
ORIGINE_ABSENCE = "absence"

# Types de calendrier qu'une validation d'absence peut produire.
# Source : absences.infrastructure.providers.CalendarUpdateProvider
# (`type_mapping` + le cas arrêt de travail).
# Mapping type de demande d'absence -> type de jour au calendrier.
# Source unique : le provider de validation d'absence ET le script de reprise
# le consomment ; les types absents de ce dict (jtc, repos_senior) n'écrivent
# JAMAIS le calendrier : le jour reste travaillé, la paie ne retire rien.
# `sans_solde` écrit `absence_non_remuneree` : le jour se voit et le salaire
# est retenu.
#: Le moteur de paie ne compte que les jours `conges_payes` — `conge` ne figure
#: nulle part dans `payslip_run_heures`, `analyzer` ni `temps_travail_mois`. Un
#: congé payé écrit sous `conge` n'est donc ni travaillé ni en congé pour le
#: bulletin : il disparaît. Mesuré le 26/08/2026 : 371 jours dans ce cas sur le
#: groupe, dont la totalité de MAJI et de Zone 404.
#: `repos_compensateur` écrit encore `conge` et souffre du même aveuglement —
#: à trancher contre un bulletin réel avant de le basculer, son traitement en
#: paie n'étant pas celui d'un congé payé.
#: `evenement_familial` a été tranché le 15/09/2026 sur le bulletin de mars de
#: salarié 068 (Colorplast) : absence déduite sur la référence journalière légale
#: puis maintien intégral du salaire, brut inchangé. Il écrit désormais son
#: propre type, que le moteur lit.
ABSENCE_TYPE_TO_CALENDAR_TYPE: dict[str, str] = {
    "conge_paye": "conges_payes",
    "rtt": "rtt",
    "repos_compensateur": "conge",
    "recuperation_modulation": "conges_payes",
    "evenement_familial": "evenement_familial",
    "sans_solde": "absence_non_remuneree",
}

ABSENCE_CALENDAR_TYPES: frozenset[str] = frozenset(
    {
        "arret_maladie",
        "conge",
        "conges_payes",
        "evenement_familial",
        "rtt",
        "absence_non_remuneree",
    }
)

#: Jours non travaillés qu'un arrêt remplace, comme un jour de travail (retour
#: du 02/12/2026 : « arrêt prioritaire »). N'y sont pas : le week-end, le repos et
#: le férié (jamais retypés), les congés et autres absences d'une demande.
TYPES_REMPLACES_PAR_UN_ARRET: frozenset[str] = frozenset(
    {
        "activite_partielle",
        "absence_non_remuneree",
        "absence_injustifiee",
        "absent_a_typer",
        "ecole",
    }
)

# Clés d'un jour de planning que seul le serveur écrit.
SERVER_OWNED_ABSENCE_KEYS: frozenset[str] = frozenset(
    {
        "origine",
        "arret_type",
        "subrogation_active",
        "nombre_enfants",
        "historique_arrets_annee",
        "date_debut_arret_reel",
        "date_fin_arret_reel",
        "salaire_periode_reelle",
        "entree_avant_absence",
        # Demi-journée de CP : posées à la projection d'une absence validée,
        # consommées par le moteur de paie (0,5 jour) et le décompte de solde.
        "quotite_absence",
        "demi_journee",
        # Congé parental d'éducation (sans solde de sous-type
        # conge_parental_education) : le motif et les bornes de la demande,
        # pour le libellé du calendrier, du bulletin et le motif DSN 632.
        "motif_absence",
        "periode_absence",
    }
)


def daterange_days(start: date, end: date) -> list[date]:
    """Tous les jours calendaires de `start` à `end`, bornes incluses.

    Un arrêt de travail est une période calendaire (Cerfa : week-ends et fériés
    compris) : c'est l'expansion de référence pour les arrêts. `end < start`
    renvoie `[start]` — comportement historique de l'import DSN, conservé.
    """
    if end < start:
        return [start]
    days: list[date] = []
    current = start
    while current <= end:
        days.append(current)
        current += timedelta(days=1)
    return days


def is_absence_day(entry: Optional[Mapping[str, Any]]) -> bool:
    """Vrai si le jour est réellement issu d'une absence validée.

    Les deux conditions comptent : un marqueur `origine` posé par erreur sur un
    jour travaillé ne doit pas suffire à le geler contre les régénérations.
    """
    if not entry:
        return False
    return (
        entry.get("origine") == ORIGINE_ABSENCE
        and entry.get("type") in ABSENCE_CALENDAR_TYPES
    )


def strip_server_owned_keys(entry: dict[str, Any]) -> dict[str, Any]:
    """Retire les clés serveur d'un jour (mutation en place, entrée renvoyée)."""
    for cle in SERVER_OWNED_ABSENCE_KEYS:
        entry.pop(cle, None)
    return entry


__all__ = [
    "ABSENCE_CALENDAR_TYPES",
    "ABSENCE_TYPE_TO_CALENDAR_TYPE",
    "ORIGINE_ABSENCE",
    "SERVER_OWNED_ABSENCE_KEYS",
    "TYPES_REMPLACES_PAR_UN_ARRET",
    "daterange_days",
    "is_absence_day",
    "strip_server_owned_keys",
]
