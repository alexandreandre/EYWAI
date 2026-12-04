"""Prévoyance attribuée d'office selon le statut (retour du 04/12/2026).

Création d'une fiche, import DSN, changement de statut : quand la société a une formule
de prévoyance pour la catégorie du salarié (la seule, ou celle marquée « par défaut »),
Martine la pose sur une fiche dont la prévoyance n'est pas encore décidée, cochée et
marquée « attribuée d'office ». La RH peut la décocher ; une prévoyance décochée le reste,
et une formule déjà posée n'est jamais remplacée ici (`domain.rules.a_attribuer_d_office`).
À l'import, la DSN fait foi : sans prévoyance déclarée, rien n'est attribué.

La catégorie se lit toujours avec `cadre_de_la_prevoyance` (l'écran : `cadreDeLaPrevoyance`).

Rien ici n'arrête une création, un import ou un enregistrement : une lecture des formules
qui échoue laisse la fiche telle quelle, et l'alerte de la fiche le dira.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date
from typing import Any

from app.core.logging import get_logger
from app.modules.prevoyance_formules.domain.rules import (
    formule_d_office,
    formule_identique,
    formules_de_la_categorie,
    prevoyance_d_office,
)
from app.shared.domain.prevoyance_obligatoire import (
    cadre_de_la_prevoyance,
    hors_de_la_prevoyance,
)

logger = get_logger("modules.prevoyance_formules.d_office")

#: Ce qui décide de la catégorie : statut, classification (non-cadre au forfait), contrat.
CHAMPS_DE_LA_CATEGORIE = ("statut", "classification_conventionnelle", "contract_type")


def formules_de_la_societe(company_id: str) -> list[dict[str, Any]]:
    """Les formules de la société, chacune avec `par_defaut`."""
    from app.modules.prevoyance_formules.application.service import lister_formules

    return lister_formules(str(company_id))


def _formules_ou_rien(company_id: Any) -> list[dict[str, Any]]:
    if not company_id:
        return []
    try:
        return formules_de_la_societe(str(company_id))
    except Exception:  # la fiche reste telle quelle, l'alerte le dira
        logger.warning("Formules de prévoyance illisibles pour la société %s.", company_id, exc_info=True)
        return []


def _dict(valeur: Any) -> dict[str, Any]:
    return dict(valeur) if isinstance(valeur, Mapping) else {}


def _avec_prevoyance(donnees: dict[str, Any], prevoyance: dict[str, Any]) -> dict[str, Any]:
    specificites = _dict(donnees.get("specificites_paie"))
    return {**donnees, "specificites_paie": {**specificites, "prevoyance": prevoyance}}


def prevoyance_a_la_creation(
    company_id: str,
    employee_data: dict[str, Any],
    *,
    lire_formules: Callable[[str], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """La fiche à créer, avec la formule de sa catégorie si sa prévoyance n'est pas choisie."""
    if hors_de_la_prevoyance(employee_data):
        return employee_data
    formules = (lire_formules or _formules_ou_rien)(company_id)
    prevoyance = _dict(employee_data.get("specificites_paie")).get("prevoyance")
    nouvelle = prevoyance_d_office(prevoyance, formules, cadre_de_la_prevoyance(employee_data))
    return _avec_prevoyance(employee_data, nouvelle) if nouvelle else employee_data


def prevoyance_au_changement_de_statut(
    fiche: Mapping[str, Any],
    update_data: dict[str, Any],
    *,
    lire_formules: Callable[[str], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """La mise à jour, avec la formule de la nouvelle catégorie si le statut change.

    Seulement si l'appelant n'envoie pas lui-même la prévoyance (le formulaire la
    recalcule et la montre avant d'enregistrer), si la catégorie change vraiment et si la
    prévoyance de la fiche n'est pas décidée : une formule déjà posée reste, même de
    l'autre catégorie (seul le formulaire la remplace, sous les yeux de la RH).
    """
    if not any(champ in update_data for champ in CHAMPS_DE_LA_CATEGORIE):
        return update_data
    entrantes = update_data.get("specificites_paie")
    if isinstance(entrantes, Mapping) and "prevoyance" in entrantes:
        return update_data
    apres = {**dict(fiche), **{k: update_data[k] for k in CHAMPS_DE_LA_CATEGORIE if k in update_data}}
    if isinstance(entrantes, Mapping):
        apres["specificites_paie"] = {**_dict(fiche.get("specificites_paie")), **dict(entrantes)}
    cadre = cadre_de_la_prevoyance(apres)
    if cadre == cadre_de_la_prevoyance(dict(fiche)) or hors_de_la_prevoyance(apres):
        return update_data
    formules = (lire_formules or _formules_ou_rien)(str(fiche.get("company_id") or ""))
    prevoyance = _dict(fiche.get("specificites_paie")).get("prevoyance")
    nouvelle = prevoyance_d_office(prevoyance, formules, cadre)
    if not nouvelle:
        return update_data
    return {**update_data, "specificites_paie": {**_dict(entrantes), "prevoyance": nouvelle}}


def _aujourd_hui() -> date:
    from app.shared.domain.temps_local import aujourd_hui_local

    return aujourd_hui_local()


def _contrat_termine(payload: Mapping[str, Any], aujourd_hui: date) -> bool:
    try:
        fin = date.fromisoformat(str(payload.get("contract_end_date") or "")[:10])
    except ValueError:
        return False
    return fin < aujourd_hui


def prevoyance_de_l_import(
    company_id: str,
    payload: dict[str, Any],
    existante: Mapping[str, Any] | None,
    *,
    aujourd_hui: date | None = None,
    lire_formules: Callable[[str], list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """La fiche importée de la DSN, rapprochée des formules de la société. La DSN fait foi.

    - Aucune prévoyance déclarée : rien n'est attribué (plasturgie avant trois mois, salarié
      hors du contrat : le vrai bulletin n'en a pas) ; l'alerte de la fiche le dit s'il
      existe une formule de sa catégorie. Une fiche déjà cochée garde la sienne : l'import
      mensuel ne défait pas une formule posée.
    - Des lignes déclarées : elles restent (ce que le cabinet a payé) ; si ce sont exactement
      celles d'une formule de la catégorie, la fiche la porte.
    - Une affiliation déclarée sans montant : la fiche garde ses lignes ; sans lignes, et
      sous contrat, elle reçoit la formule de sa catégorie (la DSN dit qu'il est couvert,
      la formule donne les taux).
    """
    specificites = _dict(payload.get("specificites_paie"))
    if "prevoyance" not in specificites:
        return payload
    if hors_de_la_prevoyance(payload):
        return payload
    dsn = _dict(specificites.get("prevoyance"))
    fiche = _dict(_dict((existante or {}).get("specificites_paie")).get("prevoyance"))
    if not dsn.get("adhesion"):
        if fiche.get("adhesion"):
            reste = {k: v for k, v in specificites.items() if k != "prevoyance"}
            return {**payload, "specificites_paie": reste}
        return payload
    formules = (lire_formules or _formules_ou_rien)(company_id)
    cadre = cadre_de_la_prevoyance(payload)
    if dsn.get("lignes_specifiques"):
        formule = formule_identique(dsn.get("lignes_specifiques"), formules, cadre)
        if formule is None:
            return payload
        return _avec_prevoyance(payload, {**dsn, "formule_id": str(formule["id"])})
    if _contrat_termine(payload, aujourd_hui or _aujourd_hui()):
        return payload
    # Ce que la fiche portera après l'import (les clés de la DSN posées sur les siennes).
    apres = {**fiche, **dsn}
    nouvelle = prevoyance_d_office(apres, formules, cadre)
    if not nouvelle:
        return payload
    return _avec_prevoyance(payload, nouvelle)


def formule_de_sa_categorie(employee: Mapping[str, Any], formules: list[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """La formule que la fiche devrait porter (d'office), sinon la première de sa catégorie."""
    cadre = cadre_de_la_prevoyance(dict(employee))
    d_office = formule_d_office(formules, cadre)
    if d_office is not None:
        return d_office
    candidates = formules_de_la_categorie(formules, cadre)
    return candidates[0] if candidates else None


def lecteur_de_la_formule(employee: Mapping[str, Any]) -> Callable[[], Mapping[str, Any] | None]:
    """Pour les alertes : lit les formules seulement si la fiche n'a pas de prévoyance."""

    def lire() -> Mapping[str, Any] | None:
        return formule_de_sa_categorie(employee, _formules_ou_rien(employee.get("company_id")))

    return lire
