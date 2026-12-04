"""Formules de prévoyance de la société : copie sur la fiche (02/11/2026).

Une formule porte les lignes qu'on taperait sur la fiche (libellé, taux
salarial, patronal et de forfait social en fraction, base facultative). La
choisir les COPIE dans `specificites_paie.prevoyance.lignes_specifiques`, la
seule chose que lit le moteur, et pose `formule_id` pour savoir d'où elles
viennent. Aucune autre clé de la prévoyance ne bouge.
"""

from __future__ import annotations

import copy
from collections.abc import Iterable, Mapping
from typing import Any

#: La base que le moteur prend quand une ligne n'en dit rien
#: (`calcul_cotisations._sommer_part_patronale_lignes_taux`).
BASE_PAR_DEFAUT = "brut_plafonne"
_TAUX = ("salarial", "patronal", "forfait_social")


def appliquer_formule(prevoyance: Mapping[str, Any] | None, formule: Mapping[str, Any]) -> dict[str, Any]:
    """La prévoyance de la fiche avec les lignes de la formule (copie, entrées intactes)."""
    resultat = copy.deepcopy(dict(prevoyance or {}))
    resultat.setdefault("adhesion", True)
    lignes = []
    for rang, ligne in enumerate(formule.get("lignes") or [], start=1):
        copie = copy.deepcopy(dict(ligne))
        copie["id"] = f"prevoyance_{rang}"
        lignes.append(copie)
    resultat["lignes_specifiques"] = lignes
    resultat["formule_id"] = str(formule["id"])
    return resultat


def _taux(valeur: Any) -> float:
    try:
        return round(float(valeur or 0), 8)
    except (TypeError, ValueError):
        return float("nan")


def _cle(ligne: Mapping[str, Any]) -> tuple:
    autres = tuple(
        sorted(
            (k, repr(v))
            for k, v in ligne.items()
            if k not in {"id", "base", "libelle", *_TAUX}
        )
    )
    return (
        str(ligne.get("libelle") or "").strip(),
        *(_taux(ligne.get(t)) for t in _TAUX),
        str(ligne.get("base") or BASE_PAR_DEFAUT),
        autres,
    )


def cle_des_lignes(lignes: Iterable[Mapping[str, Any]] | None) -> tuple:
    """Une clé comparable et hachable : mêmes lignes, même ordre, identifiants exclus."""
    return tuple(_cle(l) for l in (lignes or []))


def lignes_identiques(a: Iterable[Mapping[str, Any]] | None, b: Iterable[Mapping[str, Any]] | None) -> bool:
    """Mêmes lignes, dans le même ordre, sans tenir compte des identifiants."""
    return cle_des_lignes(a) == cle_des_lignes(b)


def fiche_a_mettre_a_jour(specificites: Mapping[str, Any] | None, formule: Mapping[str, Any]) -> bool:
    """La fiche porte cette formule mais plus ses lignes."""
    prevoyance = (specificites or {}).get("prevoyance")
    if not isinstance(prevoyance, Mapping) or str(prevoyance.get("formule_id") or "") != str(formule["id"]):
        return False
    return not lignes_identiques(prevoyance.get("lignes_specifiques"), formule.get("lignes"))


def formule_convient(formule: Mapping[str, Any], cadre: bool) -> bool:
    categorie = formule.get("statut_categoriel") or "tous"
    return categorie == "tous" or (categorie == "cadre") == cadre


# --- Attribution d'office (04/12/2026) -------------------------------------------------------
#
# Retour d'une gestionnaire de cabinet (séance du 04/12) : « il a fallu que ce soit moi qui
# aille dans la fiche du salarié pour dire je veux tel contrat prévoyance » ; dans son
# logiciel, un salarié non-cadre créé reçoit d'office la prévoyance non-cadre, sinon « le
# bulletin va passer sans votre cotisation prévoyance ». Martine attribue donc d'office la
# formule de la catégorie du salarié (cadre / non-cadre) à une fiche dont la prévoyance n'est
# pas encore décidée ; la RH peut la décocher, et une prévoyance décochée le reste.
#
# Relecture du 04/12/2026 : la catégorie se lit d'une seule façon, partout
# (`shared.domain.prevoyance_obligatoire.cadre_de_la_prevoyance`, recopiée à l'écran par
# `cadreDeLaPrevoyance`) ; Martine ne remplace jamais une formule posée (seul le formulaire,
# au changement de statut, le propose et le montre) ; à l'import, la DSN fait foi : sans
# prévoyance déclarée, rien n'est attribué.

#: Marque posée sur la prévoyance de la fiche quand Martine l'a attribuée d'office.
CLE_D_OFFICE = "attribuee_d_office"


def categorie(cadre: bool) -> str:
    return "cadre" if cadre else "non_cadre"


def libelle_categorie(cadre: bool) -> str:
    return "cadre" if cadre else "non-cadre"


def formules_de_la_categorie(formules: Iterable[Mapping[str, Any]], cadre: bool) -> list[Mapping[str, Any]]:
    """Les formules actives qui conviennent : celles de la catégorie, sinon celles « tous »."""
    actives = [f for f in formules or [] if f.get("is_active", True) and formule_convient(f, cadre)]
    exactes = [f for f in actives if (f.get("statut_categoriel") or "tous") != "tous"]
    return exactes or actives


def formule_d_office(formules: Iterable[Mapping[str, Any]], cadre: bool) -> Mapping[str, Any] | None:
    """La formule que Martine attribue d'office : la seule de la catégorie, sinon celle
    marquée « par défaut » ; aucune si plusieurs sans marque (la RH choisit)."""
    candidates = formules_de_la_categorie(formules, cadre)
    if len(candidates) == 1:
        return candidates[0]
    marquees = [f for f in candidates if f.get("par_defaut")]
    return marquees[0] if len(marquees) == 1 else None


def _par_id(formules: Iterable[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    return {str(f.get("id")): f for f in formules or []}


def a_attribuer_d_office(prevoyance: Mapping[str, Any] | None) -> bool:
    """La prévoyance de la fiche attend-elle encore la formule d'office ?

    Oui seulement si elle n'est pas décidée : jamais posée, ou cochée sans ligne. Martine
    ne remplace JAMAIS une formule ni des lignes déjà sur la fiche (relecture du 04/12/2026 :
    5 fiches de Mont Blanc Composite, statut cadre et classification non-cadre, auraient
    perdu la formule cadre choisie par la RH) ; une prévoyance décochée le reste. Seul le
    formulaire, quand la RH y change le statut, propose la formule de la nouvelle catégorie,
    et le montre avant d'enregistrer (`formulesPrevoyance.decisionDOffice`).
    """
    if not isinstance(prevoyance, Mapping) or "adhesion" not in prevoyance:
        return True
    return bool(prevoyance.get("adhesion")) and not prevoyance.get("lignes_specifiques")


def attribuer_d_office(prevoyance: Mapping[str, Any] | None, formule: Mapping[str, Any]) -> dict[str, Any]:
    """La prévoyance cochée, avec les lignes de la formule et la marque « d'office »."""
    resultat = appliquer_formule(prevoyance, formule)
    resultat["adhesion"] = True
    resultat[CLE_D_OFFICE] = True
    return resultat


def prevoyance_d_office(
    prevoyance: Mapping[str, Any] | None, formules: Iterable[Mapping[str, Any]], cadre: bool
) -> dict[str, Any] | None:
    """La prévoyance à poser sur la fiche, ou None si rien ne change."""
    if not a_attribuer_d_office(prevoyance):
        return None
    formule = formule_d_office(formules, cadre)
    if formule is None:
        return None
    return attribuer_d_office(prevoyance, formule)


def formule_identique(
    lignes: Iterable[Mapping[str, Any]] | None, formules: Iterable[Mapping[str, Any]], cadre: bool
) -> Mapping[str, Any] | None:
    """La formule de la catégorie dont les lignes sont exactement celles-ci (import DSN)."""
    lignes = list(lignes or [])
    if not lignes:
        return None
    for formule in formules_de_la_categorie(formules, cadre):
        if lignes_identiques(lignes, formule.get("lignes")):
            return formule
    return None


def ids_par_defaut_apres(
    formules: Iterable[Mapping[str, Any]], ids: Iterable[str], formule_id: str, par_defaut: bool
) -> list[str]:
    """Les formules marquées « par défaut » après ce changement : une seule par catégorie."""
    par_id = _par_id(formules)
    formule_id = str(formule_id)
    marquees = [str(i) for i in ids or [] if str(i) in par_id and str(i) != formule_id]
    if par_defaut:
        categorie_de = (par_id.get(formule_id) or {}).get("statut_categoriel") or "tous"
        marquees = [i for i in marquees if (par_id[i].get("statut_categoriel") or "tous") != categorie_de]
        marquees.append(formule_id)
    return sorted(marquees)
