"""Fiche individuelle détaillée : chaque rubrique du brut et chaque cotisation,
mois par mois, avec base, taux et montants, puis le total de la période.

Retour du 04/12/2026 (fiche individuelle de Silae, mode détaillé : « les bases
et les détails des cotisations », pour vérifier un solde de tout compte). Les
lignes sont celles du détail du bulletin (`detail_du_bulletin.construire_detail`,
le même que l'onglet « Détail ») : rien n'est recalculé. Une valeur que le
bulletin n'a pas reste vide (None), jamais 0.
"""

from __future__ import annotations

import re
from typing import Any

from app.modules.exports.infrastructure.fiche_individuelle import libelle_chiffre
from app.modules.exports.infrastructure.journal_recapitulatif import _rubrique
from app.modules.payroll.documents.detail_du_bulletin import construire_detail

EN_TETES_BRUT = ["Mois", "Bulletin", "Libellé", "Quantité / base", "Taux", "Gain", "Retenue"]
EN_TETES_COTISATIONS = [
    "Mois",
    "Bulletin",
    "Rubrique",
    "Libellé",
    "Base",
    "Taux salarial %",
    "Montant salarial",
    "Taux patronal %",
    "Montant patronal",
]
EN_TETES_TOTAUX = [
    "Partie",
    "Rubrique",
    "Libellé",
    "Base cumulée",
    "Montant salarial",
    "Montant patronal",
    "Mois",
]

#: « Absence maladie 220926-230926 » (bulletin repris) : la rubrique sans ses dates.
_DATES_COLLEES = re.compile(r"\s+\d{6}(\s*-\s*\d{6})?$")
#: « Absence congés payés (1 jour : 23/10) » : la rubrique sans le détail des jours.
_JOURS_ENTRE_PARENTHESES = re.compile(r"\s*\(\d+(?:[,.]\d+)? jours? ?:[^)]*\)$")


def _rubrique_sans_dates(libelle: str) -> str:
    sans = _JOURS_ENTRE_PARENTHESES.sub("", _rubrique(libelle))
    return _DATES_COLLEES.sub("", sans).strip() or libelle


def _plus(cumul: float | None, valeur: Any) -> float | None:
    """Le cumul et la valeur ; une valeur absente ne crée pas de zéro."""
    if isinstance(valeur, (int, float)) and not isinstance(valeur, bool):
        return (cumul or 0.0) + float(valeur)
    return cumul


def _arrondi(valeur: Any) -> Any:
    return round(valeur, 2) if isinstance(valeur, float) else valeur


def detail_de_la_fiche(fiche: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Trois tableaux : brut mois par mois, cotisations mois par mois, totaux par
    rubrique sur la période. Les mois sans bulletin compté n'ont pas de ligne
    (la feuille « Fiche » dit pourquoi)."""
    etats = fiche["lignes"][0]["valeurs"] if fiche.get("lignes") else {}
    brut: list[dict[str, Any]] = []
    cotisations: list[dict[str, Any]] = []
    # (partie, rubrique, libellé) → [base, salarial, patronal, mois vus]
    totaux: dict[tuple[str, str, str], list[Any]] = {}

    def total(cle: tuple[str, str, str]) -> list[Any]:
        return totaux.setdefault(cle, [None, None, None, set()])

    for mois in fiche["mois"]:
        etat = etats.get(mois)
        for bulletin in fiche.get("bulletins_par_mois", {}).get(mois, []):
            detail = construire_detail(bulletin["payslip_data"])
            for ligne in detail["brut"]["lignes"]:
                # Le sous-total répète des lignes déjà là.
                if ligne["sous_total"]:
                    continue
                brut.append(
                    {
                        "Mois": libelle_chiffre(mois),
                        "Bulletin": etat,
                        "Libellé": ligne["libelle"],
                        "Quantité / base": ligne["quantite"],
                        "Taux": ligne["taux"],
                        "Gain": ligne["gain"],
                        "Retenue": ligne["retenue"],
                    }
                )
                if ligne["information"]:
                    continue
                cumul = total(("Brut", "", _rubrique_sans_dates(ligne["libelle"])))
                cumul[0] = _plus(cumul[0], ligne["quantite"])
                if ligne["gain"] is not None or ligne["retenue"] is not None:
                    cumul[1] = _plus(cumul[1], (ligne["gain"] or 0.0) - (ligne["retenue"] or 0.0))
                cumul[3].add(mois)
            for rubrique in detail["cotisations"]["rubriques"]:
                for ligne in rubrique["lignes"]:
                    cotisations.append(
                        {
                            "Mois": libelle_chiffre(mois),
                            "Bulletin": etat,
                            "Rubrique": rubrique["libelle"],
                            "Libellé": ligne["libelle"],
                            "Base": ligne["base"],
                            "Taux salarial %": ligne["taux_salarial"],
                            "Montant salarial": ligne["montant_salarial"],
                            "Taux patronal %": ligne["taux_patronal"],
                            "Montant patronal": ligne["montant_patronal"],
                        }
                    )
                    cumul = total(("Cotisations", rubrique["libelle"], ligne["libelle"]))
                    cumul[0] = _plus(cumul[0], ligne["base"])
                    cumul[1] = _plus(cumul[1], ligne["montant_salarial"])
                    cumul[2] = _plus(cumul[2], ligne["montant_patronal"])
                    cumul[3].add(mois)

    lignes_totaux = [
        {
            "Partie": partie,
            "Rubrique": rubrique,
            "Libellé": libelle,
            # Le cumul des quantités du brut n'a de sens que pour des heures : gardé tel quel.
            "Base cumulée": _arrondi(base),
            "Montant salarial": _arrondi(salarial),
            "Montant patronal": _arrondi(patronal),
            "Mois": len(mois_vus),
        }
        for (partie, rubrique, libelle), (base, salarial, patronal, mois_vus) in totaux.items()
    ]
    return {"brut": brut, "cotisations": cotisations, "totaux": lignes_totaux}
