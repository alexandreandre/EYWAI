"""Le bloc « Changements Contrat » (S21.G00.41) d'un changement de nature du contrat.

Cas d'origine : un CDD qui passe en CDI sans coupure (retour du 09/12/2026). Même contrat,
même numéro, même date de début : la nature (S21.G00.40.007) change, l'ancienne se déclare en
S21.G00.41.004 (cahier technique DSN 2026.1, bloc 41), avec la date de la modification
(.001) et la profondeur de recalcul (.028), obligatoire pour une modalité et posée au premier
du mois (p. 26).

La fiche garde `nature_changement = {"date", "anciens": {"S21.G00.41.004": nature},
"fin_prevue", "motif_recours"}` dans la classification, comme `temps_travail_changement` :
un mois d'avant le changement se déclare avec l'ancienne nature, sa fin prévue et son motif.
Seul le serveur pose la note ; ce que le client renvoie est ignoré.
"""

from __future__ import annotations

from datetime import date
from typing import AbstractSet, Any, Dict, Optional, Tuple

from app.modules.dsn_export.domain.contract_map import debut_du_contrat, map_contract_nature_to_dsn
from app.modules.dsn_import.domain.model import ChangementContratBlock

CLE = "nature_changement"
ANCIENNE_NATURE = "S21.G00.41.004"
NATURE_CDI = "01"


def _classification(fiche: Any) -> Dict[str, Any]:
    valeur = fiche.get("classification_conventionnelle") if isinstance(fiche, dict) else None
    return valeur if isinstance(valeur, dict) else {}


def _note(classification: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(classification, dict):
        return None
    note = classification.get(CLE)
    if not isinstance(note, dict) or not note.get("date"):
        return None
    anciens = note.get("anciens")
    if not isinstance(anciens, dict) or not anciens.get(ANCIENNE_NATURE):
        return None
    return note


def _motif(fiche: Dict[str, Any]) -> Optional[str]:
    specificites = fiche.get("specificites_paie")
    reprise = specificites.get("dsn_reprise") if isinstance(specificites, dict) else None
    motif = (
        _classification(fiche).get("motif_recours")
        or fiche.get("motif_recours_cdd")
        or (reprise.get("motif_recours") if isinstance(reprise, dict) else None)
    )
    return str(motif).strip() if motif else None


def _fin(fiche: Dict[str, Any]) -> Optional[str]:
    fin = str(fiche.get("contract_end_date") or "")[:10]
    return fin or None


def _en_attente(note: Optional[Dict[str, Any]], periodes_declarees: AbstractSet[str]) -> bool:
    return bool(note) and not any(p >= str(note["date"])[:7] for p in periodes_declarees)


def appliquer_changement_nature(
    fiche_avant: Dict[str, Any],
    type_apres: Any,
    classification_apres: Any,
    *,
    date_effet: date,
    depuis_import: bool,
    periodes_declarees: AbstractSet[str],
) -> Dict[str, Any]:
    """La classification à écrire, avec le changement de nature noté, gardé ou retiré."""
    base = classification_apres if isinstance(classification_apres, dict) else _classification(fiche_avant)
    resultat = {k: v for k, v in base.items() if k != CLE}
    existante = _note(_classification(fiche_avant))

    def garder() -> Dict[str, Any]:
        if existante:
            resultat[CLE] = existante
        return resultat

    nature_avant = map_contract_nature_to_dsn(fiche_avant.get("contract_type"))
    nature_apres = map_contract_nature_to_dsn(type_apres)
    if depuis_import or nature_avant == nature_apres:
        return garder()
    attente = _en_attente(existante, periodes_declarees)
    origine = existante if attente else None
    nature_d_origine = str(origine["anciens"][ANCIENNE_NATURE]) if origine else nature_avant
    if nature_d_origine == nature_apres:
        # Revenu à la nature déjà déclarée avant toute DSN : rien à déclarer.
        return resultat
    debut = debut_du_contrat(fiche_avant)
    if debut and debut[:10] >= f"{date_effet:%Y-%m}-01" and not attente:
        # Le contrat commence le mois du changement : aucune DSN n'a porté l'ancienne nature.
        return resultat
    resultat[CLE] = {
        "date": date_effet.isoformat(),
        "anciens": {ANCIENNE_NATURE: nature_d_origine},
        "fin_prevue": origine.get("fin_prevue") if origine else _fin(fiche_avant),
        "motif_recours": origine.get("motif_recours") if origine else _motif(fiche_avant),
    }
    return resultat


def _iso_vers_dsn(valeur: Any) -> str:
    texte = str(valeur or "")[:10]
    if len(texte) != 10:
        return ""
    annee, mois, jour = texte.split("-")
    return f"{jour}{mois}{annee}"


def contrat_du_mois(
    classification: Any, period: str, nature: str, fin_prevue: str, motif: str
) -> Tuple[str, str, str]:
    """(nature, fin prévisionnelle JJMMAAAA, motif) du mois déclaré : ceux d'avant le
    changement pour un mois antérieur. Un CDI ne déclare ni fin prévue ni motif."""
    note = _note(classification)
    if note and period[:7] < str(note["date"])[:7]:
        return (
            str(note["anciens"][ANCIENNE_NATURE]),
            _iso_vers_dsn(note.get("fin_prevue")) or fin_prevue,
            str(note.get("motif_recours") or motif or ""),
        )
    if nature == NATURE_CDI:
        return nature, "", ""
    return nature, fin_prevue, motif


def bloc_changement_nature(
    classification: Any,
    period: str,
    periodes_declarees: AbstractSet[str],
    debut_contrat: str,
) -> Optional[ChangementContratBlock]:
    """Le bloc 41 de l'ancienne nature, dans toute DSN du mois (régénérée comprise), et dans
    celles d'après tant qu'aucune DSN d'un mois intermédiaire n'est partie."""
    note = _note(classification)
    if not note:
        return None
    jour = str(note["date"])[:10]
    mois = jour[:7]
    if mois > period[:7] or any(mois <= p < period[:7] for p in periodes_declarees):
        return None
    if not debut_contrat or str(debut_contrat)[:10] >= f"{mois}-01":
        return None
    annee, m, j = jour.split("-")
    return ChangementContratBlock(
        date_modification=f"{j}{m}{annee}",
        rubriques={
            "S21.G00.41.001": f"{j}{m}{annee}",
            ANCIENNE_NATURE: str(note["anciens"][ANCIENNE_NATURE]),
            "S21.G00.41.028": f"01{m}{annee}",
        },
    )


def avis_changements_nature(
    employees_data: Any, period: str, periodes_declarees: AbstractSet[str]
) -> Optional[str]:
    """La ligne de l'aperçu DSN qui dit combien de changements de nature partent."""
    n = 0
    for row in employees_data or []:
        employee = (row.get("employee") or row) if isinstance(row, dict) else {}
        if bloc_changement_nature(
            employee.get("classification_conventionnelle"), period, periodes_declarees, debut_du_contrat(employee)
        ):
            n += 1
    if not n:
        return None
    return (
        f"Nature du contrat changée pour {n} salarié{'s' if n > 1 else ''} (passage en CDI) : la "
        "DSN déclare l'ancienne nature (bloc Changements Contrat, S21.G00.41)."
    )
