"""Un congé ne se pose pas deux fois sur le même jour (relecture du 04/12).

Un congé payé posé sur un jour déjà couvert par un congé, un arrêt ou une
absence validé ou en attente, ou la même pose relancée (pose pour plusieurs
salariés rejouée), débitait deux fois le solde. Ces jours sont retirés de la
pose et l'écran le dit ; un jour avant l'entrée du salarié aussi (rien ne s'y
paie).

Ce qui couvre un jour :
- une demande en attente ou validée ; un arrêt seulement validé (même règle
  que `chevauchement_arret` : un arrêt resté en attente n'est visible nulle
  part) ;
- pas une prise en heures (repos compensateur, récupération) : la journée
  reste travaillée ;
- une demi-journée ne couvre que sa moitié : le matin posé laisse
  l'après-midi.

Module pur.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from typing import Any

from app.modules.absences.domain.enums import IJSS_ELIGIBLE_TYPES
from app.shared.domain.conge_parental import est_conge_parental

#: Congés contrôlés : ceux qui se posent jour par jour et débitent un solde
#: (ou retiennent une journée), et l'absence payée par l'entreprise (un jour
#: offert à toute une équipe ne se pose pas sur un congé déjà posé). Les
#: arrêts, la récupération et le congé parental ont leur propre contrôle.
TYPES_CONTROLES = frozenset(
    {"conge_paye", "rtt", "jtc", "repos_senior", "sans_solde", "absence_payee"}
)

_MOITIES = frozenset({"matin", "apres_midi"})

_LIBELLES = {
    "conge_paye": "congé payé",
    "rtt": "RTT",
    "jtc": "JTC",
    "repos_senior": "repos seniors",
    "sans_solde": "congé sans solde",
    "repos_compensateur": "repos compensateur",
    "recuperation_modulation": "récupération",
    "evenement_familial": "événement familial",
    "absence_payee": "absence payée par l'entreprise",
    "arret_maladie": "arrêt maladie",
    "arret_at": "arrêt accident du travail",
    "arret_paternite": "congé paternité",
    "arret_maternite": "congé maternité",
    "arret_maladie_pro": "maladie professionnelle",
}


def _jour(valeur: object) -> date | None:
    if isinstance(valeur, date):
        return valeur
    try:
        return date.fromisoformat(str(valeur)[:10])
    except ValueError:
        return None


def _moities(valeur: object) -> frozenset[str]:
    """Les moitiés de journée couvertes : la sienne pour une demi-journée,
    les deux pour un jour plein."""
    return frozenset({str(valeur)}) if valeur in _MOITIES else _MOITIES


def _demi_par_jour(demi_journees: Any) -> dict[str, str]:
    if not isinstance(demi_journees, Mapping):
        return {}
    out: dict[str, str] = {}
    for cle, valeur in demi_journees.items():
        iso = cle.isoformat() if isinstance(cle, date) else str(cle)[:10]
        out[iso] = str(valeur)
    return out


def _raison(absence: Mapping[str, Any]) -> str:
    libelle = _LIBELLES.get(str(absence.get("type") or ""), "absence")
    if est_conge_parental(absence):
        libelle = "congé parental d'éducation"
    statut = "demande en attente" if absence.get("status") == "pending" else "demande validée"
    return f"déjà posé : {libelle}, {statut}"


def jours_non_poses(
    type_absence: str | None,
    jours: Iterable[object],
    demi_journees: Any,
    existantes: Iterable[Mapping[str, Any]],
    *,
    date_entree: date | None = None,
    event_subtype: str | None = None,
) -> dict[date, str]:
    """{jour: raison} des jours de la pose qui ne seront pas posés.

    Vide pour un type non contrôlé (arrêts, récupération, congé parental…).
    """
    if type_absence not in TYPES_CONTROLES:
        return {}
    if est_conge_parental({"type": type_absence, "event_subtype": event_subtype}):
        return {}
    couverts: dict[date, dict[str, str]] = {}
    for absence in existantes:
        type_existant = str(absence.get("type") or "")
        statut = absence.get("status")
        if type_existant in IJSS_ELIGIBLE_TYPES:
            if statut != "validated":
                continue
        elif statut not in ("pending", "validated"):
            continue
        en_heures = set(_demi_par_jour(absence.get("heures_par_jour")))
        demi_existante = _demi_par_jour(absence.get("demi_journees"))
        raison = _raison(absence)
        for brut in absence.get("selected_days") or []:
            jour = _jour(brut)
            if jour is None or jour.isoformat() in en_heures:
                continue
            par_moitie = couverts.setdefault(jour, {})
            for moitie in _moities(demi_existante.get(jour.isoformat())):
                par_moitie.setdefault(moitie, raison)
    demi_nouvelle = _demi_par_jour(demi_journees)
    out: dict[date, str] = {}
    for brut in jours:
        jour = _jour(brut)
        if jour is None:
            continue
        if date_entree is not None and jour < date_entree:
            out[jour] = f"avant l'entrée du {date_entree:%d/%m/%Y}"
            continue
        deja = couverts.get(jour) or {}
        communes = sorted(set(deja) & _moities(demi_nouvelle.get(jour.isoformat())))
        if communes:
            out[jour] = deja[communes[0]]
    return out


def _periodes(jours: list[date]) -> str:
    """« le 12/11/2026 », « du 12/11/2026 au 13/11/2026 », séparés par des virgules."""
    blocs: list[tuple[date, date]] = []
    for jour in sorted(jours):
        if blocs and jour - blocs[-1][1] <= timedelta(days=1):
            blocs[-1] = (blocs[-1][0], jour)
        else:
            blocs.append((jour, jour))
    return ", ".join(
        f"le {d:%d/%m/%Y}" if d == f else f"du {d:%d/%m/%Y} au {f:%d/%m/%Y}" for d, f in blocs
    )


def _liste(non_poses: Mapping[date, str]) -> str:
    par_raison: dict[str, list[date]] = {}
    for jour in sorted(non_poses):
        par_raison.setdefault(non_poses[jour], []).append(jour)
    return " ; ".join(f"{_periodes(jours)} ({raison})" for raison, jours in par_raison.items())


def phrase_jours_non_poses(non_poses: Mapping[date, str]) -> str | None:
    """Ce que l'écran dit des jours retirés d'une pose faite pour le reste."""
    if not non_poses:
        return None
    debut = "Jour non posé" if len(non_poses) == 1 else "Jours non posés"
    return f"{debut} : {_liste(non_poses)}."


def phrase_rien_a_poser(non_poses: Mapping[date, str]) -> str:
    """Le refus quand aucun jour de la pose ne reste à poser."""
    phrase = f"Rien n'est posé : {_liste(non_poses)}."
    if any("en attente" in raison for raison in non_poses.values()):
        phrase += " Validez ou refusez d'abord la demande en attente."
    return phrase


__all__ = [
    "TYPES_CONTROLES",
    "jours_non_poses",
    "phrase_jours_non_poses",
    "phrase_rien_a_poser",
]
