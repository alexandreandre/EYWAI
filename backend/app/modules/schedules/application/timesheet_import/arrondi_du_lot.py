"""L'arrondi des arrivées et des départs, à l'enregistrement d'un relevé (IMP-ARR).

La règle est dans `domain.arrondi_pointages`. Ici : quels jours du lot elle
touche, la note que chacun garde au calendrier, et le bilan rendu à l'écran
(`commit_arrondis`). L'arrondi passe avant la tolérance de pointage de la
société (F13) : il dit les heures du jour, elle ramène au théorique ce qui en
est à quelques minutes.

Sont laissés tels quels, sans note : un jour non travaillé ou à 0 h, un jour
prévu en absence, des heures décidées par le fichier du client ou corrigées à la
relecture (la correction l'emporte toujours), un badge de tableur (il a son
propre calcul), et le forfait jours (l'appelant ne le donne pas).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.modules.schedules.domain.arrondi_pointages import (
    CLE_JOUR,
    ReglageArrondi,
    arrondir_le_jour,
)
from app.modules.schedules.domain.horaires_pointes import TYPES_AVEC_HORAIRE, TYPES_TRAVAILLES
from app.modules.schedules.domain.rules import coerce_jour
from app.modules.schedules.schemas.ai import AiDayEntry
from app.modules.schedules.schemas.persist import PersistTimesheetEmployee

Notes = dict[int, dict[str, Any]]


def lot_avec_horaires(employees: Iterable[PersistTimesheetEmployee]) -> bool:
    """Le lot porte-t-il au moins une arrivée ou un départ lus sur un relevé ?

    Un planning saisi en texte ou un total de semaine n'en porte aucun : il n'y a
    rien à arrondir, et rien à signaler."""
    return any(
        d.nature == "reel" and (d.heure_debut or d.heure_fin) for e in employees for d in e.days
    )


def _type(valeur: Any) -> str:
    return str(valeur or "").strip().lower()


def _jour_a_arrondir(day: AiDayEntry, prevu: Mapping[str, Any] | None) -> bool:
    return (
        _type(day.type) in TYPES_TRAVAILLES
        and isinstance(day.heures, (int, float))
        and day.heures > 0
        and not day.heures_fixees_par_fichier
        and not day.heures_corrigees
        and not (day.punch_entry_raw or day.punch_exit_raw)
        and (prevu is None or _type(prevu.get("type")) in TYPES_AVEC_HORAIRE)
    )


def _heures_prevues(prevu: Mapping[str, Any] | None) -> float:
    if prevu is None or _type(prevu.get("type")) not in TYPES_TRAVAILLES:
        return 0.0
    try:
        return float(prevu.get("heures_prevues") or 0.0)
    except (TypeError, ValueError):
        return 0.0


@dataclass
class ArrondiDuLot:
    """Le réglage de la société et ce qu'il a fait à ce lot."""

    reglage: ReglageArrondi
    jours: list[dict[str, Any]] = field(default_factory=list)

    def arrondir(
        self,
        year: int,
        month: int,
        reel_days: list[AiDayEntry],
        planned: Iterable[Any],
    ) -> tuple[list[AiDayEntry], Notes]:
        """Les jours aux heures arrondies, et la note de chacun (par jour du mois)."""
        prevus = {
            jour: entree
            for entree in planned or []
            if isinstance(entree, Mapping) and (jour := coerce_jour(entree.get("jour"))) is not None
        }
        notes: Notes = {}
        arrondis: list[AiDayEntry] = []
        for day in reel_days:
            jour = coerce_jour(day.jour)
            prevu = prevus.get(jour)
            if jour is None or not _jour_a_arrondir(day, prevu):
                # Même jour deux fois dans le lot : le dernier est écrit.
                notes.pop(jour, None)
                arrondis.append(day)
                continue
            note = arrondir_le_jour(
                self.reglage,
                jour=date(year, month, jour),
                debut=day.heure_debut,
                fin=day.heure_fin,
                dernier_badge=day.heure_dernier_badge,
                heures_releve=float(day.heures),
                heures_prevues=_heures_prevues(prevu),
                debut_prevu=(prevu or {}).get("start"),
            )
            notes[jour] = note
            change: dict[str, Any] = {}
            if note["heures"] != day.heures:
                change["heures"] = note["heures"]
            if note.get("badge_oublie"):
                change["heure_fin"] = day.heure_dernier_badge
            arrondis.append(day.model_copy(update=change) if change else day)
        return arrondis, notes

    def poser(
        self, employee_id: str, year: int, month: int, calendrier: list[dict[str, Any]], notes: Notes
    ) -> list[dict[str, Any]]:
        """Le calendrier réel fusionné, chaque jour du lot avec sa note.

        `heures` y devient ce qui est écrit : si la tolérance de la société a
        ramené le jour au théorique, la note le dit (`tolerance`)."""
        out: list[dict[str, Any]] = []
        for entree in calendrier:
            note = notes.get(entree.get("jour"))
            if note is None:
                out.append(entree)
                continue
            ecrites = entree.get("heures_faites")
            if ecrites is not None and ecrites != note["heures"]:
                note = {**note, "heures": ecrites, "tolerance": True}
            out.append({**entree, CLE_JOUR: note})
            self.jours.append(
                {"employee_id": employee_id, "annee": year, "mois": month, "jour": entree["jour"], **note}
            )
        return out

    def resume(self) -> dict[str, Any]:
        """Le bilan du lot : jours arrondis, retards, jours laissés au relevé."""

        def dates(jours: Iterable[dict[str, Any]], cle: str) -> list[dict[str, Any]]:
            champs = ("employee_id", "annee", "mois", "jour", cle)
            return [{c: j[c] for c in champs} for j in jours]

        return {
            "commit_arrondis": {
                "jours": sum(1 for j in self.jours if not j.get("motif")),
                "badges_oublies": sum(1 for j in self.jours if j.get("badge_oublie")),
                "retards": dates((j for j in self.jours if j.get("retard")), "retard"),
                "gardes": dates((j for j in self.jours if j.get("motif")), "motif"),
            }
        }
