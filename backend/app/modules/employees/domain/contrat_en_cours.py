"""Le contrat en cours d'un salarié : prolonger un CDD, le passer en CDI.

Règles pures, sans base. Spécification : docs/superpowers/specs/2026-12-09-contrat-en-cours-design.md.

Sources ouvertes le 09/12/2026 (service-public F38 et F40) :
- un CDD à terme précis se renouvelle 2 fois au plus, sauf convention ou accord de
  branche, par une clause du contrat ou un avenant proposé avant le terme ; un CDD sans
  terme précis ne se renouvelle pas ; durée totale, renouvellements compris : 18 mois
  dans le cas général, 24 mois en attente de la suppression d'un poste, la fin de la
  saison pour un saisonnier ;
- le renouvellement reste le même contrat : la prime de précarité se paie à la vraie
  fin, sur tout le contrat (L1243-8) ;
- passage en CDI à l'issue du CDD, renouvelé ou non : pas de prime de précarité,
  ancienneté gardée ; la relation qui continue après le terme sans renouvellement
  devient un CDI (L1243-11).

Les avertissements ne bloquent jamais ; se refuse seulement ce qui fausserait la fiche.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from app.modules.employees.domain.nouveau_contrat import est_cdd

RENOUVELLEMENTS_MAX = 2
DUREE_MAX_MOIS = 18
#: Plafond par motif de recours DSN (S21.G00.40.021) quand il diffère du cas général.
#: None : pas de durée maximale fixe (03 saisonnier : fin de saison ; 06 objet défini).
PLAFOND_PAR_MOTIF: dict[str, int | None] = {"13": 24, "03": None, "06": None}

#: Les événements du contrat en cours (renouvellements, passage en CDI), dans les
#: spécificités de la fiche. Aucun bulletin ne les lit.
CLE_HISTORIQUE = "historique_contrat"
#: Champ de la mise à jour (pas une colonne) : la date d'effet d'un changement de
#: nature du contrat, pour la note DSN (bloc 41) que pose `update_employee`.
CHAMP_DATE_NATURE = "nature_a_partir_du"

_STATUTS_PARTIS = ("parti", "sorti", "inactif")


def _date(valeur: Any) -> date | None:
    if isinstance(valeur, date):
        return valeur
    if isinstance(valeur, str) and valeur.strip():
        try:
            return date.fromisoformat(valeur.strip()[:10])
        except ValueError:
            return None
    return None


def _jj_mm_aaaa(d: date) -> str:
    return d.strftime("%d/%m/%Y")


def _ajouter_mois(d: date, n: int) -> date:
    rang = d.year * 12 + d.month - 1 + n
    annee, mois = divmod(rang, 12)
    mois += 1
    suivant = date(annee + (mois == 12), mois % 12 + 1, 1)
    dernier = (suivant - timedelta(days=1)).day
    return date(annee, mois, min(d.day, dernier))


def debut_du_contrat(fiche: Mapping[str, Any]) -> date | None:
    return _date(fiche.get("date_debut_execution")) or _date(fiche.get("hire_date"))


def duree_du_contrat(debut: date, fin: date) -> tuple[int, int]:
    """(mois, jours) du premier au dernier jour, celui-ci compris."""
    lendemain = fin + timedelta(days=1)
    mois = 0
    while _ajouter_mois(debut, mois + 1) <= lendemain:
        mois += 1
    return mois, (lendemain - _ajouter_mois(debut, mois)).days


def historique(fiche: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Les événements notés sur la fiche (renouvellements, passage en CDI)."""
    specificites = fiche.get("specificites_paie")
    liste = specificites.get(CLE_HISTORIQUE) if isinstance(specificites, Mapping) else None
    return [dict(e) for e in liste if isinstance(e, Mapping)] if isinstance(liste, list) else []


def _fin_de_l_ancienne_dsn(fiche: Mapping[str, Any]) -> date | None:
    """La fin du contrat déclarée par l'ancien logiciel (reprise DSN, JJMMAAAA ou ISO)."""
    specificites = fiche.get("specificites_paie")
    reprise = specificites.get("dsn_reprise") if isinstance(specificites, Mapping) else None
    brut = str((reprise or {}).get("date_fin_contrat") or "").strip() if isinstance(reprise, Mapping) else ""
    if len(brut) == 8 and brut.isdigit():
        try:
            return date(int(brut[4:]), int(brut[2:4]), int(brut[:2]))
        except ValueError:
            return None
    return _date(brut)


def renouvellement_avant_martine(fiche: Mapping[str, Any]) -> dict[str, Any] | None:
    """Le renouvellement fait avant Martine, ou hors du bouton « Prolonger » (09/12/2026).

    L'ancienne DSN déclarait une fin ; la fiche du CDD en porte une plus tardive, sans
    renouvellement noté qui l'explique : le CDD a été renouvelé une fois. Seul le dernier
    renouvellement d'avant se voit (la DSN ne garde que la dernière fin déclarée)."""
    if not est_cdd(fiche.get("contract_type")):
        return None
    ancienne = _fin_de_l_ancienne_dsn(fiche)
    notes = historique(fiche)
    premiere = _date(notes[0].get("ancienne_fin")) if notes else _date(fiche.get("contract_end_date"))
    debut = debut_du_contrat(fiche)
    if ancienne is None or premiere is None or ancienne >= premiere:
        return None
    if debut is not None and ancienne < debut:
        return None
    return {
        "evenement": "renouvellement",
        "rang": 1,
        "avant_martine": True,
        "date_avenant": None,
        "ancienne_fin": ancienne.isoformat(),
        "nouvelle_fin": premiere.isoformat(),
    }


def historique_complet(fiche: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Les événements du contrat, celui d'avant Martine compris, renouvellements numérotés
    dans l'ordre."""
    avant = renouvellement_avant_martine(fiche)
    evenements = ([avant] if avant else []) + historique(fiche)
    rang = 0
    for e in evenements:
        if e.get("evenement") == "renouvellement":
            rang += 1
            e["rang"] = rang
    return evenements


def nombre_de_renouvellements(fiche: Mapping[str, Any]) -> int:
    return sum(1 for e in historique_complet(fiche) if e.get("evenement") == "renouvellement")


def motif_de_recours(fiche: Mapping[str, Any]) -> str:
    """Le motif du CDD (code DSN), où le lit la DSN : contrat, fiche, puis reprise."""
    classification = fiche.get("classification_conventionnelle")
    specificites = fiche.get("specificites_paie")
    reprise = specificites.get("dsn_reprise") if isinstance(specificites, Mapping) else None
    return str(
        (classification.get("motif_recours") if isinstance(classification, Mapping) else None)
        or fiche.get("motif_recours_cdd")
        or (reprise.get("motif_recours") if isinstance(reprise, Mapping) else None)
        or ""
    ).strip()


def plafond_en_mois(motif: str | None) -> int | None:
    return PLAFOND_PAR_MOTIF.get((motif or "").strip(), DUREE_MAX_MOIS)


@dataclass(frozen=True)
class Verdict:
    refus: str | None
    avertissements: tuple[str, ...] = ()
    rang: int = 0
    duree_mois: int | None = None
    duree_jours: int | None = None
    plafond_mois: int | None = None


def _sans_geste(fiche: Mapping[str, Any]) -> str | None:
    statut = str(fiche.get("employment_status") or "actif").lower()
    if statut == "en_sortie":
        return (
            "Un départ est en cours : annulez-le dans Départs pour prolonger le contrat "
            "ou le passer en CDI."
        )
    if statut in _STATUTS_PARTIS:
        return "Le salarié est parti : son prochain contrat se crée par « Nouveau contrat »."
    return None


def verifier_prolongation(fiche: Mapping[str, Any], nouvelle_fin: date, date_avenant: date) -> Verdict:
    """Le renouvellement du CDD de la fiche jusqu'à `nouvelle_fin`, avenant du `date_avenant`."""
    refus = _sans_geste(fiche)
    if refus:
        return Verdict(refus)
    if not est_cdd(fiche.get("contract_type")):
        return Verdict(
            "Seul un CDD se prolonge. Pour corriger le contrat, utilisez « Corriger »."
        )
    fin = _date(fiche.get("contract_end_date"))
    if fin is None:
        return Verdict(
            "Ce CDD est sans date de fin : un CDD sans terme précis ne se renouvelle pas."
        )
    if nouvelle_fin <= fin:
        return Verdict(
            f"La nouvelle date de fin doit être après le {_jj_mm_aaaa(fin)}. "
            "Pour avancer la fin, utilisez « Corriger »."
        )
    avertissements: list[str] = []
    rang = nombre_de_renouvellements(fiche) + 1
    if rang > RENOUVELLEMENTS_MAX:
        avertissements.append(
            f"C'est le {rang}e renouvellement : la loi en permet {RENOUVELLEMENTS_MAX}, sauf "
            "convention ou accord de branche qui en prévoit davantage."
        )
    debut = debut_du_contrat(fiche)
    plafond = plafond_en_mois(motif_de_recours(fiche))
    mois = jours = None
    if debut is not None:
        mois, jours = duree_du_contrat(debut, nouvelle_fin)
        if plafond is not None and (mois, jours) > (plafond, 0):
            avertissements.append(
                f"La durée totale dépasse {plafond} mois, la durée maximale de ce CDD, "
                "renouvellements compris (sauf convention ou accord de branche)."
            )
    if date_avenant > fin:
        avertissements.append(
            f"L'avenant est daté après la fin du CDD ({_jj_mm_aaaa(fin)}) : ce n'est plus un "
            "renouvellement. Si le salarié a continué à travailler, la loi le considère en CDI "
            f"depuis le {_jj_mm_aaaa(fin + timedelta(days=1))} (art. L1243-11) : utilisez "
            "plutôt « Passer en CDI »."
        )
    return Verdict(None, tuple(avertissements), rang, mois, jours, plafond)


def verifier_passage_cdi(fiche: Mapping[str, Any], date_effet: date) -> Verdict:
    """Le CDD de la fiche devient un CDI le `date_effet`, sans coupure."""
    refus = _sans_geste(fiche)
    if refus:
        return Verdict(refus)
    type_ = str(fiche.get("contract_type") or "").strip()
    if type_.upper() == "CDI":
        return Verdict("Le contrat est déjà un CDI.")
    if not est_cdd(type_):
        return Verdict(
            "Seul un CDD passe en CDI ici. Pour un autre contrat, préparez la sortie, puis "
            "« Nouveau contrat »."
        )
    debut = debut_du_contrat(fiche)
    if debut is not None and date_effet <= debut:
        return Verdict(f"Le CDI commence après le début du CDD ({_jj_mm_aaaa(debut)}).")
    avertissements: list[str] = []
    fin = _date(fiche.get("contract_end_date"))
    if fin is not None and date_effet > fin + timedelta(days=1):
        lendemain = _jj_mm_aaaa(fin + timedelta(days=1))
        avertissements.append(
            f"Le CDD finissait le {_jj_mm_aaaa(fin)}. Si le salarié a continué à travailler, il "
            f"est en CDI depuis le {lendemain} (art. L1243-11) : choisissez cette date. S'il y a "
            "eu une coupure, préparez la sortie, puis « Nouveau contrat »."
        )
    return Verdict(None, tuple(avertissements), nombre_de_renouvellements(fiche))


def ecritures_prolongation(
    fiche: Mapping[str, Any], nouvelle_fin: date, date_avenant: date, *, aujourd_hui: date
) -> dict[str, Any]:
    """La mise à jour de la fiche : la nouvelle fin, et le renouvellement noté.

    Seule la clé de l'historique part dans les spécificités : `update_employee` les
    fusionne avec celles de la fiche. Le renouvellement d'avant Martine y est écrit avec
    lui : noté, il n'est plus déduit (pas de double compte)."""
    evenement = {
        "evenement": "renouvellement",
        "rang": nombre_de_renouvellements(fiche) + 1,
        "date_avenant": date_avenant.isoformat(),
        "ancienne_fin": str(fiche.get("contract_end_date") or "")[:10] or None,
        "nouvelle_fin": nouvelle_fin.isoformat(),
        "enregistre_le": aujourd_hui.isoformat(),
    }
    return {
        "contract_end_date": nouvelle_fin.isoformat(),
        "specificites_paie": {CLE_HISTORIQUE: historique_complet(fiche) + [evenement]},
    }


def ecritures_passage_cdi(
    fiche: Mapping[str, Any], date_effet: date, *, aujourd_hui: date
) -> dict[str, Any]:
    """La mise à jour de la fiche : CDI sans date de fin, le passage noté.

    La fin et le motif repris du cabinet étaient ceux du CDD : vidés, la DSN d'un CDI
    n'en porte pas (la note DSN les garde pour les mois d'avant)."""
    evenement = {
        "evenement": "passage_cdi",
        "date_effet": date_effet.isoformat(),
        "ancien_type": str(fiche.get("contract_type") or "").strip() or None,
        "ancienne_fin": str(fiche.get("contract_end_date") or "")[:10] or None,
        "enregistre_le": aujourd_hui.isoformat(),
    }
    # Le renouvellement d'avant Martine s'écrit : la fin de la reprise, qui le montrait, est vidée.
    specificites: dict[str, Any] = {CLE_HISTORIQUE: historique_complet(fiche) + [evenement]}
    actuelles = fiche.get("specificites_paie")
    reprise = actuelles.get("dsn_reprise") if isinstance(actuelles, Mapping) else None
    if isinstance(reprise, Mapping) and (reprise.get("motif_recours") or reprise.get("date_fin_contrat")):
        specificites["dsn_reprise"] = {"motif_recours": None, "date_fin_contrat": None}
    return {
        "contract_type": "CDI",
        "contract_end_date": None,
        "specificites_paie": specificites,
        CHAMP_DATE_NATURE: date_effet.isoformat(),
    }


def message_prolongation(nouvelle_fin: date, rang: int) -> str:
    return f"CDD prolongé jusqu'au {_jj_mm_aaaa(nouvelle_fin)} (renouvellement {rang})."


def message_passage_cdi(date_effet: date) -> str:
    return (
        f"CDI à partir du {_jj_mm_aaaa(date_effet)} : ancienneté gardée, pas de prime de "
        "précarité."
    )
