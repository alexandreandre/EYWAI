"""La durée hebdomadaire d'un salarié à une date (horaire daté, lot H1 du 26/12/2026).

Cas d'origine : un salarié de Cartol passe de 35 h à 28 h au 01/10/2026, alors que
la période de paie d'octobre commence le 21/09. Avec une seule durée pour toute la
période, les semaines de septembre (faites à 35 h) se comparaient à 28 h : 7 h de
trop chacune au compteur de modulation (4,99 h → 18,99 h).

La fiche garde, dans sa classification (pas de migration), la liste
`durees_precedentes` : `[{"a_partir_du", "duree_avant", "temps_partiel_avant"}]`.
La durée de la fiche vaut depuis la date la plus récente ; avant chaque date,
c'est la durée d'avant. Seul le serveur pose la liste.

- un mois de paie lit sa durée à son dernier jour (comme la classification
  datée) : salaire, quotité, taux horaire ;
- le seuil des heures d'une semaine se lit jour par jour (lundi à vendredi, un
  cinquième de la durée du jour chacun) : une semaine coupée par le changement
  a un seuil entre les deux (35 h lun-mer puis 28 h jeu-ven : 32,2 h).
"""

from __future__ import annotations

import calendar
import copy
import json
from datetime import date, timedelta
from typing import Any, Iterable, Mapping, Optional

#: La liste posée dans la classification de la fiche.
CLE_DUREES = "durees_precedentes"
#: Le champ de la requête : la nouvelle durée vaut à partir de cette date.
CHAMP_DATE_TEMPS_TRAVAIL = "temps_travail_a_partir_du"


def _jour(valeur: Any) -> Optional[date]:
    if isinstance(valeur, date):
        return valeur
    if isinstance(valeur, str) and valeur.strip():
        try:
            return date.fromisoformat(valeur.strip()[:10])
        except ValueError:
            return None
    return None


def _nombre(valeur: Any) -> Optional[float]:
    try:
        n = float(valeur)
    except (TypeError, ValueError):
        return None
    return n if n > 0 else None


def _en_dict(valeur: Any) -> Any:
    """Une classification rangée en texte JSON se lit comme un objet."""
    if isinstance(valeur, str):
        try:
            lue = json.loads(valeur)
        except ValueError:
            return valeur
        return lue if isinstance(lue, dict) else valeur
    return valeur


def _classification(fiche: Any) -> Mapping[str, Any]:
    valeur = _en_dict(fiche.get("classification_conventionnelle")) if isinstance(fiche, Mapping) else None
    return valeur if isinstance(valeur, Mapping) else {}


def durees_precedentes(classification: Any) -> list[dict[str, Any]]:
    """Les entrées valides, de la plus récente à la plus ancienne."""
    if not isinstance(classification, Mapping):
        return []
    lues = []
    for entree in classification.get(CLE_DUREES) or []:
        if not isinstance(entree, Mapping):
            continue
        jour, duree = _jour(entree.get("a_partir_du")), _nombre(entree.get("duree_avant"))
        if jour is None or duree is None:
            continue
        lues.append(
            {
                "a_partir_du": jour.isoformat(),
                "duree_avant": duree,
                "temps_partiel_avant": bool(entree.get("temps_partiel_avant")),
            }
        )
    return sorted(lues, key=lambda e: e["a_partir_du"], reverse=True)


def temps_au(fiche: Any, jour: date) -> tuple[Optional[float], bool]:
    """(durée hebdomadaire, temps partiel) en vigueur ce jour-là."""
    duree = _nombre(fiche.get("duree_hebdomadaire")) if isinstance(fiche, Mapping) else None
    partiel = bool(fiche.get("is_temps_partiel")) if isinstance(fiche, Mapping) else False
    for entree in durees_precedentes(_classification(fiche)):
        if jour < date.fromisoformat(entree["a_partir_du"]):
            duree, partiel = entree["duree_avant"], entree["temps_partiel_avant"]
        else:
            break
    return duree, partiel


def duree_au(fiche: Any, jour: date) -> Optional[float]:
    return temps_au(fiche, jour)[0]


def fiche_du_mois(fiche: Any, annee: int, mois: int) -> Any:
    """La fiche telle que le bulletin du mois la lit : durée et temps partiel au
    dernier jour du mois. Sans changement daté, la fiche même (même objet)."""
    if not isinstance(fiche, Mapping) or not durees_precedentes(_classification(fiche)):
        return fiche
    duree, partiel = temps_au(fiche, date(annee, mois, calendar.monthrange(annee, mois)[1]))
    if duree is None or (
        duree == _nombre(fiche.get("duree_hebdomadaire"))
        and partiel == bool(fiche.get("is_temps_partiel"))
    ):
        return fiche
    copie = dict(fiche)
    copie["duree_hebdomadaire"] = duree
    copie["is_temps_partiel"] = partiel
    return copie


def lundis_des_mois(mois_lus: Iterable[Mapping[str, int]]) -> list[date]:
    """Les lundis des semaines qui touchent les mois lus par le bulletin."""
    lundis: set[date] = set()
    for m in mois_lus:
        annee, mois = int(m["year"]), int(m["month"])
        d = date(annee, mois, 1)
        fin = date(annee, mois, calendar.monthrange(annee, mois)[1])
        while d <= fin:
            lundis.add(d - timedelta(days=d.weekday()))
            d += timedelta(days=7)
        lundis.add(fin - timedelta(days=fin.weekday()))
    return sorted(lundis)


def seuil_de_la_semaine(fiche: Any, lundi: date) -> Optional[float]:
    """Le seuil d'heures de la semaine : un cinquième de la durée de chaque jour,
    du lundi au vendredi."""
    durees = [duree_au(fiche, lundi + timedelta(days=i)) for i in range(5)]
    if any(d is None for d in durees):
        return None
    return round(sum(d / 5.0 for d in durees), 2)  # type: ignore[operator]


def seuils_des_semaines(
    fiche: Any, lundis: Iterable[date], duree_du_mois: Optional[float]
) -> dict[date, float]:
    """{lundi: seuil} des semaines dont le seuil n'est pas la durée du mois ;
    vide sans changement daté (rien ne change alors)."""
    if not isinstance(fiche, Mapping) or not durees_precedentes(_classification(fiche)):
        return {}
    seuils = {}
    for lundi in lundis:
        seuil = seuil_de_la_semaine(fiche, lundi)
        if seuil is not None and (duree_du_mois is None or abs(seuil - float(duree_du_mois)) > 1e-9):
            seuils[lundi] = seuil
    return seuils


def seuils_du_bulletin(fiche: Any, annee: int, mois: int) -> dict[date, float]:
    """Les seuils datés des semaines du mois et du mois d'avant (la période de paie
    peut commencer le mois d'avant, Cartol : 21/09-20/10) ; vide sans changement
    daté, ou quand toutes ces semaines ont la durée du mois."""
    if not isinstance(fiche, Mapping) or not durees_precedentes(_classification(fiche)):
        return {}
    precedent = (annee, mois - 1) if mois > 1 else (annee - 1, 12)
    lundis = lundis_des_mois(
        [{"year": precedent[0], "month": precedent[1]}, {"year": annee, "month": mois}]
    )
    duree_du_mois = temps_au(fiche, date(annee, mois, calendar.monthrange(annee, mois)[1]))[0]
    return seuils_des_semaines(fiche, lundis, duree_du_mois)


#: En dessous, le contrat est à temps partiel (durée légale, C. trav. L3121-27).
_TEMPS_PLEIN = 35.0


def _est_partielle(duree: Optional[float]) -> bool:
    return duree is not None and duree < _TEMPS_PLEIN - 0.01


def temps_partiel_au_fil_des_mois(
    fiche: Any,
    annee: int,
    mois: int,
    *,
    entree: Optional[date] = None,
    sortie: Optional[date] = None,
) -> Optional[dict[str, Any]]:
    """Le temps partiel du mois et des mois d'avant ; None si le contrat est à
    temps plein depuis son début.

    - `regimes` : les passages d'un régime à l'autre depuis l'entrée
      ({"2026-10-01": "partiel"}, {"2026-11-01": "plein"}) ; vide s'il est à temps
      partiel depuis le début du contrat ;
    - `dixiemes` : par mois ({"2026-10": 12.1333}), sur ce mois et les onze d'avant,
      le dixième des heures du contrat, sur les seuls jours à temps partiel entre
      l'entrée et la sortie ;
    - `dernier_dixieme` : celui d'un mois entier au dernier horaire à temps partiel ;
    - `entree` : le mois d'entrée ("2026-09"), absent s'il n'est pas connu ;
    - `en_cours` : « partiel » ou « plein », au dernier jour du mois."""
    if not isinstance(fiche, Mapping):
        return None
    fin = date(annee, mois, calendar.monthrange(annee, mois)[1])
    regimes: dict[str, str] = {}
    for entree_datee in reversed(durees_precedentes(_classification(fiche))):
        jour = date.fromisoformat(entree_datee["a_partir_du"])
        if jour > fin or (entree is not None and jour <= entree):
            continue
        partiel = _est_partielle(duree_au(fiche, jour))
        if partiel != _est_partielle(entree_datee["duree_avant"]):
            regimes[jour.isoformat()] = "partiel" if partiel else "plein"
    if not regimes and not _est_partielle(duree_au(fiche, fin)):
        return None

    dixiemes: dict[str, float] = {}
    a, m = annee, mois
    for _ in range(12):
        nb_jours = calendar.monthrange(a, m)[1]
        jours = [date(a, m, j) for j in range(1, nb_jours + 1)]
        durees = [
            duree_au(fiche, j)
            for j in jours
            if (entree is None or j >= entree) and (sortie is None or j <= sortie)
        ]
        partielles = [d for d in durees if _est_partielle(d)]
        if partielles:
            dixiemes[f"{a:04d}-{m:02d}"] = round(sum(partielles) / nb_jours * 52 / 12 / 10, 4)
        if entree is not None and entree >= jours[0]:
            break
        a, m = (a, m - 1) if m > 1 else (a - 1, 12)
    derniere = duree_au(fiche, fin)
    en_cours = "partiel" if _est_partielle(derniere) else "plein"
    if en_cours == "plein":
        derniere = duree_au(fiche, date.fromisoformat(max(regimes)) - timedelta(days=1))
    return {
        "regimes": regimes,
        "dixiemes": dixiemes,
        "dernier_dixieme": round(float(derniere or 0.0) * 52 / 12 / 10, 4),
        "en_cours": en_cours,
        **({"entree": f"{entree.year:04d}-{entree.month:02d}"} if entree is not None else {}),
    }


def noter_changement_de_duree(
    fiche_avant: Mapping[str, Any],
    classification_a_ecrire: Any,
    *,
    duree_apres: Any,
    temps_partiel_apres: Any,
    a_partir_du: date,
    debut_contrat: Optional[date] = None,
) -> Any:
    """La classification à écrire, avec la liste des durées tenue à jour.

    La liste enregistrée est gardée (celle que le client renvoie est ignorée). Un
    changement de durée ou de temps partiel y ajoute la durée en vigueur la veille
    de `a_partir_du` ; les entrées à cette date ou après sont remplacées (une
    correction). Une date au début du contrat ou avant corrige la fiche depuis
    l'origine : la liste est vidée.
    """
    stockees = durees_precedentes(_classification(fiche_avant))
    nouvelle = _nombre(duree_apres)
    change = nouvelle is not None and (
        nouvelle != _nombre(fiche_avant.get("duree_hebdomadaire"))
        or bool(temps_partiel_apres) != bool(fiche_avant.get("is_temps_partiel"))
    )
    lue = _en_dict(classification_a_ecrire)
    if not change and not stockees:
        # Rien à tenir : la classification telle quelle (NULL ou texte compris),
        # sans une liste que le client aurait renvoyée.
        if isinstance(lue, Mapping) and CLE_DUREES in lue:
            return {k: v for k, v in lue.items() if k != CLE_DUREES}
        return classification_a_ecrire
    base = dict(lue) if isinstance(lue, Mapping) else {}
    base.pop(CLE_DUREES, None)
    if not change:
        # Rien ne change dans la durée : la liste enregistrée reste telle quelle.
        if stockees:
            base[CLE_DUREES] = copy.deepcopy(sorted(stockees, key=lambda e: e["a_partir_du"]))
        return base
    if debut_contrat is not None and a_partir_du <= debut_contrat:
        return base
    gardees = [e for e in stockees if date.fromisoformat(e["a_partir_du"]) < a_partir_du]
    duree_veille, partiel_veille = temps_au(fiche_avant, a_partir_du - timedelta(days=1))
    if duree_veille is not None and nouvelle is not None and (
        abs(duree_veille - nouvelle) > 1e-9 or partiel_veille != bool(temps_partiel_apres)
    ):
        gardees.append(
            {
                "a_partir_du": a_partir_du.isoformat(),
                "duree_avant": duree_veille,
                "temps_partiel_avant": partiel_veille,
            }
        )
    if gardees:
        base[CLE_DUREES] = copy.deepcopy(sorted(gardees, key=lambda e: e["a_partir_du"]))
    return base


__all__ = [
    "CHAMP_DATE_TEMPS_TRAVAIL",
    "CLE_DUREES",
    "duree_au",
    "durees_precedentes",
    "fiche_du_mois",
    "lundis_des_mois",
    "noter_changement_de_duree",
    "seuil_de_la_semaine",
    "seuils_des_semaines",
    "seuils_du_bulletin",
    "temps_au",
    "temps_partiel_au_fil_des_mois",
]
