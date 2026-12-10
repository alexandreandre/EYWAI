"""Forfait jours : jours de repos rachetés et dépassement du forfait (Elsa, 09/12/2026).

Martine ne paie rien seule : un rachat veut l'accord écrit du salarié et un avenant
de l'année (C. trav. L3121-59). La RH le saisit dans les primes (nombre de jours et
montant, majoration comprise) ; le bulletin imprime la ligne et applique son régime.

Sources ouvertes le 09/12/2026 :
- L3121-59 : majoration d'au moins 10 %, avenant valable pour l'année en cours ;
- L3121-66 : 235 jours au plus dans l'année, à défaut d'accord collectif ;
- CSS L241-17, I, 4° ; BOSS, exonérations des heures supplémentaires, § 160 et 580 :
  réduction salariale et déduction patronale sur les jours rachetés AU-DELÀ DE 218 jours travaillés (seuil
  proratisé l'année de l'entrée) ; la déduction vaut sept fois celle d'une heure
  (10,50 € ou 3,50 € par jour selon l'effectif) ;
- CGI 81 quater (sources secondaires, texte non ouvert) : exonération d'impôt des mêmes
  jours, dans la limite annuelle que `calcul_net` tient déjà pour les heures sup.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Mapping

from . import legal_constants as lc

#: L'identifiant de la prime au catalogue (`monthly_inputs.catalog_prime_id`).
PRIME_ID_RACHAT = "rachat_jours_repos"
LIBELLE_RACHAT = "Rachat de jours de repos (forfait jours)"
#: Jours rachetés depuis janvier, dans les cumuls du salarié (remis à zéro en janvier).
CLE_CUMUL_JOURS_RACHETES = "jours_rachetes_forfait"

MAJORATION_MINIMALE = 0.10
#: Le plafond d'un forfait annuel en jours sur une année complète : un temps
#: plein (C. trav. L3121-64, I, 3°, rappelé par la CCN 3248, art. 103.3).
JOURS_DU_FORFAIT_PLEIN = 218.0
JOURS_MAXIMUM_AVEC_RACHAT = 235
#: Une journée rachetée vaut sept heures pour la déduction patronale.
HEURES_PAR_JOUR_RACHETE = 7.0

#: La prime telle que l'écran de saisie la propose, à côté de celles de la base.
PRIME_DU_CATALOGUE: Dict[str, Any] = {
    "id": PRIME_ID_RACHAT,
    "libelle": LIBELLE_RACHAT,
    "soumise_a_cotisations": True,
    "soumise_a_impot": True,
}


@dataclass(frozen=True)
class RachatDuMois:
    """Les jours rachetés du bulletin. Les « exonérés » passent les 218 jours."""

    jours: float = 0.0
    montant: float = 0.0
    jours_exoneres: float = 0.0
    montant_exonere: float = 0.0
    #: Rachetés depuis janvier, ce mois compris.
    cumul: float = 0.0
    #: Rachats saisis sans nombre de jours : payés, sans allègement.
    sans_nombre: List[str] = field(default_factory=list)

    @property
    def heures_de_deduction(self) -> float:
        return round(self.jours_exoneres * HEURES_PAR_JOUR_RACHETE, 2)


def _nombre(valeur: Any) -> float:
    try:
        return float(valeur or 0.0)
    except (TypeError, ValueError):
        return 0.0


def est_un_rachat(saisie: Mapping[str, Any]) -> bool:
    return str(saisie.get("prime_id") or "") == PRIME_ID_RACHAT


def colonnes_du_rachat(saisie: Mapping[str, Any]) -> Dict[str, Any]:
    """Nombre de jours et valeur d'un jour, pour la ligne du bulletin ; rien pour une
    autre prime, ou un rachat saisi sans nombre de jours."""
    if not est_un_rachat(saisie):
        return {}
    jours, montant = _nombre(saisie.get("quantity")), _nombre(saisie.get("montant"))
    if jours <= 0 or montant <= 0:
        return {"is_rachat_jours": True}
    return {"is_rachat_jours": True, "quantite": round(jours, 2), "taux": round(montant / jours, 4)}


def _cumuls_d_avant(contexte: Any) -> Dict[str, Any]:
    racine = getattr(contexte, "cumuls", None)
    cumuls = racine.get("cumuls") if isinstance(racine, dict) else None
    return cumuls if isinstance(cumuls, dict) else {}


def _part_de_l_annee(contexte: Any, annee: int) -> float:
    """Part de l'année civile sous contrat, l'année de l'entrée ; 1 sinon."""
    entree = ((getattr(contexte, "contrat", None) or {}).get("contrat") or {}).get("date_entree")
    try:
        jour = date.fromisoformat(str(entree)[:10])
    except ValueError:
        return 1.0
    if jour.year != annee:
        return 1.0
    total = 366 if calendar.isleap(annee) else 365
    return ((date(annee, 12, 31) - jour).days + 1) / total


def rachat_du_mois(
    primes: List[Dict[str, Any]] | None,
    contexte: Any,
    *,
    jours_du_forfait: float,
    annee: int,
    mois: int,
) -> RachatDuMois:
    """Les rachats du mois, et leur part exonérée.

    Un forfait de 216 jours : les deux premiers jours rachetés de l'année mènent à
    218, sans allègement ; les suivants les ont. Le rang d'un jour se compte avec
    les rachats des mois d'avant.
    """
    rachats = [p for p in primes or [] if p.get("is_rachat_jours")]
    avant = 0.0 if mois == 1 else _nombre(_cumuls_d_avant(contexte).get(CLE_CUMUL_JOURS_RACHETES))
    comptes = [p for p in rachats if _nombre(p.get("quantite")) > 0]
    sans_nombre = [str(p.get("libelle") or LIBELLE_RACHAT) for p in rachats if p not in comptes]
    jours = round(sum(_nombre(p["quantite"]) for p in comptes), 2)
    montant = round(sum(_nombre(p.get("montant")) for p in comptes), 2)
    if jours <= 0:
        return RachatDuMois(cumul=avant, sans_nombre=sans_nombre)
    sans_allegement = max(0.0, lc.JOURS_FORFAIT_LEGAL - float(jours_du_forfait)) * _part_de_l_annee(
        contexte, annee
    )
    jours_exoneres = round(min(jours, max(0.0, avant + jours - sans_allegement)), 2)
    return RachatDuMois(
        jours=jours,
        montant=montant,
        jours_exoneres=jours_exoneres,
        montant_exonere=round(montant * jours_exoneres / jours, 2),
        cumul=round(avant + jours, 2),
        sans_nombre=sans_nombre,
    )


def _fr(valeur: float) -> str:
    return f"{valeur:g}".replace(".", ",")


def _euros(valeur: float) -> str:
    return f"{valeur:.2f} €".replace(".", ",")


def _jours(valeur: float) -> str:
    return f"{_fr(valeur)} jour{'s' if valeur >= 2 else ''}"


def _alerte(code: str, message: str) -> Dict[str, Any]:
    return {"code": code, "severity": "warning", "critique": False, "message": message}


def alerte_forfait_reduit_planning_plein(
    forfait_de_la_fiche: float | None, jours_travailles: float, jours_ouvres: float
) -> Dict[str, Any] | None:
    """Un forfait réduit (43 ou 171 jours sur la fiche) avec un planning à temps
    plein : chaque jour ouvré du mois est compté travaillé, et le décompte des
    jours du forfait part faux, sans rien changer au salaire, qui est fixe
    (J.S. et D.G., retour d'Elsa du 09/12/2026).

    Un mois au forfait réduit compte à peu près les jours ouvrés × forfait / 218 ;
    l'alerte vient au-delà d'un jour de plus, quand ce forfait prévoit au moins
    deux jours de repos de plus qu'un temps plein dans le mois. Un forfait de la
    société (sans forfait sur la fiche) ou un forfait plein n'est jamais signalé."""
    if forfait_de_la_fiche is None or jours_ouvres <= 0:
        return None
    forfait = float(forfait_de_la_fiche)
    if forfait <= 0 or forfait >= JOURS_DU_FORFAIT_PLEIN:
        return None
    attendus = jours_ouvres * forfait / JOURS_DU_FORFAIT_PLEIN
    if attendus > jours_ouvres - 2:
        # Moins de deux jours de repos de plus qu'un temps plein dans le mois
        # (forfait de 200 jours et plus) : des repos pris en bloc un autre mois
        # ne se voient pas sur un mois, rien à signaler.
        return None
    if jours_travailles <= attendus + 1:
        return None
    return _alerte(
        "forfait_reduit_planning_plein",
        f"Forfait réduit à {_jours(forfait)} par an : {_jours(jours_travailles)} travaillés ce mois "
        f"sur {_jours(jours_ouvres)} ouvrés, alors qu'à ce forfait un mois en compte environ "
        f"{_jours(round(attendus))}. Vérifiez son planning : les jours non travaillés doivent y "
        "être en repos, sinon le décompte des jours du forfait est faux (le salaire, fixe, ne change pas).",
    )


def alertes_du_forfait(
    contexte: Any,
    rachat: RachatDuMois,
    *,
    jours_du_forfait: float,
    jours_travailles_du_mois: float,
    valeur_jour: float,
    mois: int,
    forfait_de_la_fiche: float | None = None,
    jours_ouvres_du_mois: float = 0.0,
) -> List[Dict[str, Any]]:
    """Forfait dépassé, plafond de 235 jours, rachat incomplet ou sous le minimum,
    forfait réduit au planning à temps plein.

    Le décompte des jours part de janvier, ou du premier bulletin de Martine après
    une reprise : il peut en manquer, jamais en inventer.
    """
    from app.modules.payroll.documents.bulletin_view import CLE_CUMUL_JOURS_FORFAIT

    avant = 0.0 if mois == 1 else _nombre(_cumuls_d_avant(contexte).get(CLE_CUMUL_JOURS_FORFAIT))
    travailles = round(avant + _nombre(jours_travailles_du_mois), 2)
    forfait = float(jours_du_forfait)
    alertes: List[Dict[str, Any]] = []
    en_trop = round(travailles - forfait - rachat.cumul, 2)
    if en_trop > 0:
        alertes.append(
            _alerte(
                "forfait_jours_depasse",
                f"Forfait jours dépassé : {_jours(travailles)} travaillés pour un forfait de "
                f"{_jours(forfait)}"
                + (f" et {_fr(rachat.cumul)} racheté{'s' if rachat.cumul >= 2 else ''}" if rachat.cumul else "")
                + f", soit {_fr(en_trop)} de trop. Faites prendre des jours de repos, ou, avec un "
                f"avenant signé, ajoutez la prime « {LIBELLE_RACHAT} » (majoration d'au moins 10 %, "
                "C. trav. L3121-59). L'année de l'entrée, le forfait s'augmente des congés non encore acquis.",
            )
        )
    if max(travailles, forfait + rachat.cumul if rachat.cumul else 0.0) > JOURS_MAXIMUM_AVEC_RACHAT:
        alertes.append(
            _alerte(
                "forfait_jours_maximum",
                f"Plus de {JOURS_MAXIMUM_AVEC_RACHAT} jours dans l'année : c'est le maximum légal "
                "d'un forfait jours, rachats compris, sauf accord collectif (C. trav. L3121-66).",
            )
        )
    for libelle in rachat.sans_nombre:
        alertes.append(
            _alerte(
                "rachat_de_jours_sans_nombre",
                f"« {libelle} » : nombre de jours absent. Le montant est payé sans l'allègement de "
                "cotisations et d'impôt. Supprimez la prime et ressaisissez-la avec le nombre de jours.",
            )
        )
    planning_plein = alerte_forfait_reduit_planning_plein(
        forfait_de_la_fiche, _nombre(jours_travailles_du_mois), _nombre(jours_ouvres_du_mois)
    )
    if planning_plein:
        alertes.append(planning_plein)
    if rachat.jours > 0 and valeur_jour > 0:
        minimum = round(rachat.jours * valeur_jour * (1 + MAJORATION_MINIMALE), 2)
        if rachat.montant < minimum - 0.05:
            alertes.append(
                _alerte(
                    "rachat_de_jours_sous_le_minimum",
                    f"Rachat de {_jours(rachat.jours)} payé {_euros(rachat.montant)} : avec la "
                    f"majoration légale de 10 %, il vaut au moins {_euros(minimum)} "
                    f"({_euros(valeur_jour)} par jour avant majoration).",
                )
            )
    return alertes
