"""Modifier un arrêt déjà posé, sans l'annuler (retour d'Elsa du 09/12/2026).

La demande change de nature, de type d'arrêt ou de subrogation ; ses jours ne
bougent pas. Le planning porte ces informations sur chaque jour de l'arrêt (le
moteur de paie les y lit) : elles y sont réécrites SANS conversion — un jour
remis en travail au calendrier le reste (relecture du 09/12). Si le planning
échoue, la demande et le planning reprennent leurs valeurs d'avant.

Subrogation : la valeur saisie, sinon la règle de la société, comme à la
validation (une demande importée n'en a pas). Les bulletins des mois de l'arrêt
passent « à recalculer » d'eux-mêmes : leur empreinte lit les absences et le
planning. Le signalement DSN se refait si la nature change (avis à l'écran).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from app.core.calendar_write_context import relancer_si_calendrier_reserve
from app.core.logging import get_logger
from app.modules.absences.application.queries import (
    build_historique_arrets_annee,
    resolve_nombre_enfants_employee,
)
from app.modules.absences.application.subrogation_effective import (
    subrogations_effectives,
)
from app.modules.absences.domain.enums import IJSS_ELIGIBLE_TYPES
from app.modules.absences.domain.modification_arret import (
    champs_a_ecrire,
    cible_modification_arret,
    notes_si_la_nature_change,
    phrase_bulletins_apres_modification,
    refus_modification_arret,
)
from app.modules.absences.infrastructure.providers import calendar_update_provider
from app.modules.absences.infrastructure.repository import absence_repository
from app.modules.schedules.infrastructure.calendar_edit_repository import (
    attendre_calendriers_libres,
)

logger = get_logger(__name__)


def _jours(demande: dict[str, Any]) -> list[date]:
    return sorted(date.fromisoformat(str(d)[:10]) for d in demande.get("selected_days") or [])


def _subrogation(demande: dict[str, Any]) -> bool | None:
    return subrogations_effectives([demande]).get(str(demande.get("id") or ""))


def _rafraichir(demande: dict[str, Any], request_id: str) -> None:
    """Les informations de l'arrêt sur ses jours du planning, sans conversion."""
    jours = _jours(demande)
    if not jours:
        return
    employee_id = str(demande["employee_id"])
    historique: list[dict[str, Any]] = []
    if str(demande.get("type") or "") in IJSS_ELIGIBLE_TYPES:
        historique = build_historique_arrets_annee(
            employee_id, jours[0].year, exclude_request_id=request_id
        )
    sub = _subrogation(demande)
    relancer_si_calendrier_reserve(
        lambda: calendar_update_provider.rafraichir_meta_arret(
            employee_id,
            jours,
            arret_type=str(demande.get("arret_type")) if demande.get("arret_type") else None,
            subrogation_active=sub,
            nombre_enfants=resolve_nombre_enfants_employee(employee_id),
            historique_arrets_annee=historique or None,
        )
    )


def _phrases_bulletins(demande: dict[str, Any], jours: list[date]) -> list[str]:
    from app.modules.absences.application.bulletins_valides import (
        mois_des_bulletins_valides,
    )

    try:
        valides = mois_des_bulletins_valides(
            str(demande["employee_id"]), str(demande.get("company_id") or ""), jours
        )
    except Exception:
        logger.warning("Bulletins validés illisibles après la modification d'un arrêt", exc_info=True)
        valides = []
    return phrase_bulletins_apres_modification(
        sorted({(d.year, d.month) for d in jours}), valides
    )


def _autres_arrets(demande: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        return absence_repository.list_by_employee_id(str(demande["employee_id"])) or []
    except Exception:
        logger.warning("Arrêts voisins illisibles", exc_info=True)
        return []


def modifier_arret(
    request_id: str,
    company_id: str,
    *,
    type_: str | None = None,
    arret_type: str | None = None,
    subrogation_active: bool | None = None,
) -> dict[str, Any]:
    """Change la nature, le type d'arrêt ou la subrogation d'un arrêt validé.

    Raises: LookupError (arrêt d'une autre société ou inconnu), ValueError
    (refus, en français), RuntimeError (planning non mis à jour, rien changé).
    """
    demande = absence_repository.get_by_id(request_id)
    if not demande or str(demande.get("company_id")) != str(company_id):
        raise LookupError("Arrêt non trouvé.")
    cible = cible_modification_arret(
        demande, type_=type_, arret_type=arret_type, subrogation_active=subrogation_active
    )
    refus = refus_modification_arret(demande, cible)
    if refus:
        raise ValueError(refus)
    maj, notes = champs_a_ecrire(demande, cible)
    if not maj:
        return {**demande, "notes": ["Rien n'a changé."]}

    jours = _jours(demande)
    attendre_calendriers_libres(str(demande["employee_id"]), {(d.year, d.month) for d in jours})
    absence_repository.update(request_id, maj)
    try:
        _rafraichir({**demande, **maj}, request_id)
    except Exception as exc:
        logger.exception("Planning non mis à jour après la modification de l'arrêt %s", request_id)
        absence_repository.update(request_id, {k: demande.get(k) for k in maj})
        try:
            _rafraichir(demande, request_id)
        except Exception:
            logger.exception("Planning d'avant non rétabli pour l'arrêt %s", request_id)
        raise RuntimeError(
            "L'arrêt n'a pas été modifié : son planning n'a pas pu être mis à jour. Réessayez."
        ) from exc
    ligne = absence_repository.get_by_id(request_id) or {**demande, **maj}
    notes += notes_si_la_nature_change(demande, maj, _autres_arrets(demande))
    return {**ligne, "notes": [*notes, *_phrases_bulletins(demande, jours)]}


__all__ = ["modifier_arret"]
