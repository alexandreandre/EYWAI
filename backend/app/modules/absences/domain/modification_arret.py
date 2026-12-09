"""Modifier un arrêt déjà posé, sans l'annuler : nature, type d'arrêt, subrogation.

Retour d'Elsa du 09/12/2026 : la subrogation d'un arrêt ne se changeait qu'en
l'annulant puis en le ressaisissant. En le ressaisissant, un accident du travail
est devenu un arrêt maladie, et le salarié a perdu son maintien (trois mois
d'ancienneté en accident du travail, un an en maladie, en métallurgie). Ici, la
même demande garde ses jours, ses pièces et ses IJ saisies ; seuls ces trois
champs changent, et le planning les reprend. Si la nature change, le motif du
signalement DSN change aussi : l'écran le dit.

Les dates gardent leur parcours (annuler, ressaisir) : elles portent les IJSS et
la DSN. Un mi-temps thérapeutique se saisit jour par jour, un arrêt en période :
passer de l'un à l'autre se refuse aussi.

Module pur.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from typing import Any

from app.modules.absences.domain.date_accident import (
    TYPES_ARRET_ACCIDENT,
    avec_date_accident,
    date_accident_de,
)
from app.modules.absences.domain.enums import SALARY_CERTIFICATE_ABSENCE_TYPES
from app.modules.absences.domain.nature_arret import (
    LIBELLES_NATURE,
    incoherence_nature_type_d_arret,
)

MI_TEMPS_THERAPEUTIQUE = "mi_temps_therapeutique"
CONGE_SUPPLEMENTAIRE_NAISSANCE = "conge_supplementaire_naissance"

#: Les champs qu'une modification peut écrire sur la demande.
CHAMPS_MODIFIABLES = ("type", "arret_type", "subrogation_active")


def cible_modification_arret(
    demande: Mapping[str, Any],
    *,
    type_: str | None = None,
    arret_type: str | None = None,
    subrogation_active: bool | None = None,
) -> dict[str, Any]:
    """Les valeurs voulues ; un champ non fourni garde celle de la demande.

    Le congé supplémentaire de naissance n'a jamais de subrogation : la CPAM
    indemnise le salarié, l'employeur n'avance rien (comme à la validation).
    """
    cible = {
        "type": type_ or demande.get("type"),
        "arret_type": arret_type or demande.get("arret_type"),
        "subrogation_active": (
            bool(subrogation_active)
            if subrogation_active is not None
            else demande.get("subrogation_active")
        ),
    }
    if cible["arret_type"] == CONGE_SUPPLEMENTAIRE_NAISSANCE:
        cible["subrogation_active"] = False
    return cible


def refus_modification_arret(
    demande: Mapping[str, Any], cible: Mapping[str, Any]
) -> str | None:
    """Pourquoi cette modification ne se fait pas, en français simple ; sinon None."""
    if str(demande.get("type") or "") not in SALARY_CERTIFICATE_ABSENCE_TYPES:
        return "Seul un arrêt de travail se modifie ici."
    statut = str(demande.get("status") or "")
    if statut != "validated":
        if statut == "pending":
            return "Cet arrêt est en attente : validez-le avec la bonne nature et la bonne subrogation."
        return "Cet arrêt est annulé ou refusé : posez-en un nouveau."
    nature = str(cible.get("type") or "")
    if nature not in SALARY_CERTIFICATE_ABSENCE_TYPES:
        return (
            "Un arrêt garde une nature d'arrêt : "
            + ", ".join(f"« {v} »" for v in LIBELLES_NATURE.values())
            + "."
        )
    incoherence = incoherence_nature_type_d_arret(nature, cible.get("arret_type"))
    if incoherence:
        return incoherence
    avant_mtt = demande.get("arret_type") == MI_TEMPS_THERAPEUTIQUE
    apres_mtt = cible.get("arret_type") == MI_TEMPS_THERAPEUTIQUE
    if avant_mtt != apres_mtt:
        return (
            "Un mi-temps thérapeutique se saisit jour par jour, un arrêt du … au … : "
            "pour passer de l'un à l'autre, annulez cet arrêt puis ressaisissez-le."
        )
    return None


def champs_a_ecrire(
    demande: Mapping[str, Any], cible: Mapping[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    """Ce qui change sur la demande, et ce qu'il faut en dire.

    Une date d'accident ne vaut que pour sa nature (accident du travail ou de
    trajet : l'accident ; maladie professionnelle : la première constatation) :
    elle est retirée quand la nature change, comme le fait la fenêtre de saisie.
    """
    maj = {
        champ: cible.get(champ)
        for champ in CHAMPS_MODIFIABLES
        if cible.get(champ) != demande.get(champ)
    }
    notes: list[str] = []
    if "type" in maj and date_accident_de(demande) is not None:
        maj["demi_journees"] = avec_date_accident(demande.get("demi_journees"), None)
        if str(maj["type"]) in TYPES_ARRET_ACCIDENT:
            laquelle = (
                "de la première constatation"
                if maj["type"] == "arret_maladie_pro"
                else "de l'accident"
            )
            notes.append(
                f"La date saisie est retirée : indiquez celle {laquelle} dans "
                "« Signalements DSN », si vous l'avez."
            )
        else:
            notes.append("La date de l'accident est retirée : elle ne vaut pas pour cette nature.")
    return maj, notes


def _bornes(demande: Mapping[str, Any]) -> tuple[date, date] | None:
    jours = sorted(str(j)[:10] for j in demande.get("selected_days") or [])
    if not jours:
        return None
    return date.fromisoformat(jours[0]), date.fromisoformat(jours[-1])


def notes_si_la_nature_change(
    demande: Mapping[str, Any],
    maj: Mapping[str, Any],
    autres_arrets: Iterable[Mapping[str, Any]],
) -> list[str]:
    """Ce que la RH doit savoir quand la nature ou le type change.

    - Une prolongation saisie comme demande à part (arrêt voisin, deux jours de
      reprise au plus) n'est rattachée qu'à un arrêt de sa famille : si la
      famille change, elle devient un nouvel arrêt (carence, maintien) ; on la
      nomme pour qu'elle soit changée aussi.
    - Le motif du signalement DSN suit la nature : un nouveau signalement est
      à faire.
    """
    if "type" not in maj and "arret_type" not in maj:
        return []
    from app.modules.payroll.engine.prolongation_arret import (
        ECART_MAX_PROLONGATION_JOURS,
        famille_d_arret,
    )

    notes: list[str] = []
    bornes = _bornes(demande)
    ancienne = famille_d_arret(demande.get("arret_type"))
    nouvelle = famille_d_arret(maj.get("arret_type", demande.get("arret_type")))
    if bornes and ancienne != nouvelle:
        debut, fin = bornes
        ecart = timedelta(days=ECART_MAX_PROLONGATION_JOURS)
        for autre in autres_arrets:
            if str(autre.get("id")) == str(demande.get("id")) or autre.get("status") != "validated":
                continue
            if str(autre.get("type") or "") not in SALARY_CERTIFICATE_ABSENCE_TYPES:
                continue
            b = _bornes(autre)
            if not b or famille_d_arret(autre.get("arret_type")) != ancienne:
                continue
            if fin < b[0] <= fin + ecart or debut - ecart <= b[1] < debut:
                nature = LIBELLES_NATURE.get(str(autre.get("type")), str(autre.get("type")))
                notes.append(
                    f"L'arrêt voisin du {b[0]:%d/%m/%Y} au {b[1]:%d/%m/%Y} reste « {nature} » : "
                    "s'il prolonge celui-ci, modifiez-le aussi."
                )
    if "type" in maj:
        notes.append(
            "Le motif du signalement DSN suit la nature : vérifiez « Signalements DSN »."
        )
    return notes


def _liste(mois: list[tuple[int, int]]) -> str:
    lisibles = [f"{m:02d}/{a}" for a, m in mois]
    if len(lisibles) == 1:
        return lisibles[0]
    return ", ".join(lisibles[:-1]) + f" et {lisibles[-1]}"


def phrase_bulletins_apres_modification(
    mois_de_l_arret: list[tuple[int, int]], mois_valides: list[tuple[int, int]]
) -> list[str]:
    """Ce que l'écran dit des bulletins : ceux à recalculer, ceux déjà validés."""
    valides = sorted(set(mois_valides))
    a_recalculer = sorted(set(mois_de_l_arret) - set(valides))
    phrases: list[str] = []
    if a_recalculer:
        quoi = "le bulletin" if len(a_recalculer) == 1 else "les bulletins"
        phrases.append(f"Recalculez {quoi} de {_liste(a_recalculer)}.")
    if valides:
        if len(valides) == 1:
            tete = f"Le bulletin de {_liste(valides)} est déjà validé : il ne change pas"
        else:
            tete = f"Les bulletins de {_liste(valides)} sont déjà validés : ils ne changent pas"
        phrases.append(f"{tete} ; à régulariser au besoin sur un prochain bulletin.")
    return phrases


__all__ = [
    "CHAMPS_MODIFIABLES",
    "MI_TEMPS_THERAPEUTIQUE",
    "champs_a_ecrire",
    "cible_modification_arret",
    "notes_si_la_nature_change",
    "phrase_bulletins_apres_modification",
    "refus_modification_arret",
]
