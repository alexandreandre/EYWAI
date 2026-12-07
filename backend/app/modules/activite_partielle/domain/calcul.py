"""Activité partielle : l'indemnité d'une heure chômée et les deux lignes du mois.

Règle légale (R5122-18 ; service-public F13898 et F2300) : l'employeur verse
60 % du salaire brut par heure chômée, entre un plancher et un plafond qui
suivent le SMIC du mois du bulletin (`BORNES_LEGALES`). Un accord ou une
décision de l'employeur peut prévoir plus : le taux est un réglage de la
société, et un plancher ou un plafond posé à la main garde la priorité
(`bornes_du_mois`). L'indemnité ne dépasse jamais le salaire horaire lui-même
(un salarié ne gagne pas plus à être chômé). Un salarié à temps partiel a droit
au SMIC horaire (7e et 8e alinéas), au plus son net horaire habituel (6e
alinéa, appliqué au bulletin : `engine.activite_partielle.indemnite_au_net_horaire`).

Les deux lignes posées dans les variables du mois sont celles que le moteur
paie déjà (payslip_run_heures) : la retenue des heures chômées, avec leur
nombre, et l'indemnité, revenu de remplacement.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from typing import Any

LIBELLE_RETENUE = "Heures chômées (act. part.)"
LIBELLE_INDEMNITE = "Indemnité activité partielle"
LIBELLES = (LIBELLE_RETENUE, LIBELLE_INDEMNITE)
#: Clé portée par la ligne d'indemnité calculée au calendrier : heures, salaire
#: horaire et réglage, pour la recalculer au bulletin avec la prime d'ancienneté.
CLE_CALCUL_INDEMNITE = "calcul_indemnite_activite_partielle"

TAUX_LEGAL = 60.0
#: Valeurs de juin à novembre 2026, gardées comme défaut de `calculer` (tests) ;
#: le bulletin et l'écran prennent celles du mois (`bornes_du_mois`).
PLANCHER_LEGAL = 9.74
PLAFOND_LEGAL = 33.24

#: (date d'effet, plancher, SMIC horaire brut) de l'indemnité horaire, palier
#: en vigueur le dernier jour du mois du bulletin. Le plancher est le SMIC
#: horaire NET publié, qu'aucun barème de Martine ne porte : il reste ici. Le
#: SMIC brut de la ligne ne sert qu'à l'écran et au calcul du calendrier ; au
#: bulletin, le SMIC du temps partiel et le plafond se lisent dans le SMIC des
#: barèmes du mois (`engine.activite_partielle.indemnite_avec_la_prime`), et un
#: écart avec cette ligne se signale (`alerte_smic_de_l_activite_partielle`).
#: Sources ouvertes le 06/12/2026 :
#: - service-public F13898 (indemnité) : 9,40 € et 32,08 € (copie Web Archive du
#:   28/11/2025) ; 9,52 € et 32,45 € (copie du 06/03/2026) ; 9,90 € et 33,78 €
#:   (page vérifiée le 01/12/2026). Aucune copie entre mars et décembre 2026 ;
#: - service-public F2300 (SMIC brut et net de l'heure) : 11,88 € et 9,40 €
#:   (vérifiée le 13/06/2025) ; 12,02 € et 9,52 € (vérifiée le 01/01/2026) ;
#:   12,31 € et 9,74 € (vérifiée le 01/06/2026, copie du 04/07/2026) ; 12,51 € et
#:   9,90 € (vérifiée le 01/12/2026) ;
#: - R5122-18, 2e alinéa : rémunération prise en compte au plus 4,5 SMIC
#:   horaires ; le plafond vaut 60 % × 4,5 = 2,7 SMIC (`plafond_au_smic`).
#: Le premier palier ne vaut que pour 2025 (sa date d'effet n'est pas sourcée) :
#: avant, la table ne sait pas (`smic_de_la_table` rend None, le bulletin le dit).
BORNES_LEGALES: tuple[tuple[date, float, float], ...] = (
    (date(2025, 1, 1), 9.40, 11.88),
    (date(2026, 1, 1), 9.52, 12.02),
    (date(2026, 6, 1), 9.74, 12.31),
    (date(2026, 12, 1), 9.90, 12.51),
)


def plafond_au_smic(smic_horaire: float) -> float:
    """Plafond de l'indemnité horaire : 60 % de 4,5 SMIC horaires (R5122-18, 2e alinéa)."""
    return round(2.7 * float(smic_horaire) + 1e-9, 2)


_PLANCHERS_LEGAUX = frozenset(p for _d, p, _s in BORNES_LEGALES)
_PLAFONDS_LEGAUX = frozenset(plafond_au_smic(s) for _d, _p, s in BORNES_LEGALES)


def _fin_du_mois(annee: int, mois: int) -> date:
    return date(annee, mois, calendar.monthrange(annee, mois)[1])


def _palier(annee: int, mois: int) -> tuple[date, float, float]:
    """Le palier du mois ; avant le premier, le premier (le bulletin le signale)."""
    fin = _fin_du_mois(annee, mois)
    connus = [p for p in BORNES_LEGALES if p[0] <= fin]
    return connus[-1] if connus else BORNES_LEGALES[0]


def smic_de_la_table(annee: int, mois: int) -> float | None:
    """SMIC brut de la ligne de la table pour ce mois ; None avant le premier palier."""
    fin = _fin_du_mois(annee, mois)
    connus = [p for p in BORNES_LEGALES if p[0] <= fin]
    return connus[-1][2] if connus else None


def bornes_legales(annee: int, mois: int) -> tuple[float, float]:
    """(plancher, plafond) légaux de l'indemnité horaire du mois, selon la table."""
    _d, plancher, smic = _palier(annee, mois)
    return plancher, plafond_au_smic(smic)


def smic_horaire_du_mois(annee: int, mois: int) -> float:
    """SMIC horaire brut du mois selon la table (calcul du calendrier et de l'écran ;
    le bulletin prend celui de ses barèmes)."""
    return _palier(annee, mois)[2]


def valeur_posee_a_la_main(valeur: Any, legales: frozenset[float]) -> float | None:
    """Une valeur du réglage qui n'est égale à aucune valeur légale d'un palier :
    elle a été posée à la main. None sinon (pré-remplie par l'écran, ou vide)."""
    try:
        v = round(float(valeur), 2)
    except (TypeError, ValueError):
        return None
    return None if v in legales or v <= 0 else v


def plafond_pose_a_la_main(reglage: dict[str, Any]) -> float | None:
    return valeur_posee_a_la_main(reglage.get("plafond_horaire"), _PLAFONDS_LEGAUX)


def bornes_du_mois(reglage: dict[str, Any], annee: int, mois: int) -> tuple[float, float]:
    """(plancher, plafond) du mois pour la société.

    Une valeur enregistrée égale à une valeur légale d'un palier (celle que
    l'écran pré-remplit, 9,74 € et 33,24 € chez LEWIS) n'est pas un choix : la
    valeur légale du mois la remplace. Une autre valeur a été posée à la main
    (accord, décision de l'employeur) : elle garde la priorité, sans jamais
    descendre sous la valeur légale du mois (le plus haut des deux).
    """
    plancher, plafond = bornes_legales(annee, mois)
    pose_plancher = valeur_posee_a_la_main(reglage.get("plancher_horaire"), _PLANCHERS_LEGAUX)
    pose_plafond = plafond_pose_a_la_main(reglage)
    return (
        plancher if pose_plancher is None else max(plancher, pose_plancher),
        plafond if pose_plafond is None else max(plafond, pose_plafond),
    )


@dataclass(frozen=True)
class CalculActivitePartielle:
    heures_chomees: float
    taux_horaire: float
    indemnite_horaire: float
    retenue: float
    indemnite: float
    regle: str
    #: Heures ramenées au maximum de la période (R5122-19).
    plafonne: bool = False


def _r2(x: float) -> float:
    return round(x + 1e-9, 2)


def taux_horaire_du_contrat(
    salaire_de_base: Any, duree_hebdomadaire: Any
) -> float | None:
    """Salaire mensuel ÷ heures mensuelles du contrat (durée hebdo × 52 ÷ 12)."""
    valeur = (
        salaire_de_base.get("valeur")
        if isinstance(salaire_de_base, dict)
        else salaire_de_base
    )
    try:
        mensuel = float(valeur)
        hebdo = float(duree_hebdomadaire or 35)
    except (TypeError, ValueError):
        return None
    if mensuel <= 0 or hebdo <= 0:
        return None
    return round(mensuel / (hebdo * 52 / 12), 4)


def taux_horaire_forfait_jours(
    salaire_de_base: Any, jours_forfait: float | None
) -> float | None:
    """Forfait annuel en jours : la journée vaut le salaire mensuel ÷ (22 × jours ÷ 218),
    l'heure la journée ÷ 7 (fiche « forfaits jours » du ministère du Travail, 11/2024 :
    3 500 € pour 218 jours = 22,73 € de l'heure ; 2 000 € pour 109 jours = 25,97 €).
    """
    valeur = (
        salaire_de_base.get("valeur")
        if isinstance(salaire_de_base, dict)
        else salaire_de_base
    )
    try:
        mensuel = float(valeur)
    except (TypeError, ValueError):
        return None
    jours = float(jours_forfait or 218)
    if mensuel <= 0 or jours <= 0:
        return None
    return round(mensuel / (22 * jours / 218) / 7, 4)


def assiette_horaire_avec_prime(
    taux_horaire: float, salaire_mensuel: float | None, prime_mensuelle: float | None
) -> float:
    """Rémunération horaire de l'indemnité, prime d'ancienneté comprise.

    R5122-18 : l'indemnité vaut 60 % de la « rémunération brute servant
    d'assiette de l'indemnité de congés payés telle que prévue au II de
    l'article L. 3141-24 », ramenée à l'heure (code.travail.gouv.fr, lu le
    26/11/2026). Ce II est le maintien du salaire que le salarié aurait perçu
    s'il avait travaillé : la prime d'ancienneté du mois en fait partie (elle
    reste payée pendant les congés, et la base du dixième la compte). Même
    nombre d'heures que le salaire horaire : salaire horaire × (1 + prime ÷
    salaire).
    """
    try:
        salaire = float(salaire_mensuel or 0.0)
        prime = float(prime_mensuelle or 0.0)
    except (TypeError, ValueError):
        return float(taux_horaire)
    if salaire <= 0 or prime <= 0:
        return float(taux_horaire)
    return round(float(taux_horaire) * (1 + prime / salaire), 4)


def indemnite_par_heure(
    assiette_horaire: float,
    *,
    taux_indemnite: float,
    plancher: float,
    plafond: float,
    smic_temps_partiel: float | None = None,
) -> tuple[float, str]:
    """L'indemnité d'une heure chômée et la règle qui l'a fixée : le taux de la
    société, borné par le plancher et le plafond, jamais plus que l'assiette.

    `smic_temps_partiel` : le SMIC horaire du mois, pour un salarié à temps
    partiel (R5122-18, 7e alinéa) ; payé sous le SMIC, il touche son taux
    horaire (8e alinéa : la borne de l'assiette). Le net horaire habituel (6e
    alinéa) se borne au bulletin (`indemnite_au_net_horaire`)."""
    assiette = float(assiette_horaire)
    indemnite = assiette * float(taux_indemnite) / 100
    regle = f"{float(taux_indemnite):g} % du salaire horaire"
    if smic_temps_partiel and float(smic_temps_partiel) > float(plancher):
        if indemnite < float(smic_temps_partiel):
            indemnite = float(smic_temps_partiel)
            regle = (
                f"SMIC horaire de {indemnite:.2f} €, temps partiel, au plus le net horaire habituel"
            ).replace(".", ",")
    elif indemnite < plancher:
        indemnite = plancher
        regle = f"plancher de {plancher:.2f} € par heure".replace(".", ",")
    if indemnite > plafond:
        indemnite = plafond
        regle = f"plafond de {plafond:.2f} € par heure".replace(".", ",")
    if indemnite > assiette:
        indemnite = assiette
        regle = "salaire horaire (l'indemnité ne le dépasse pas)"
    return round(indemnite, 4), regle


def indemnite_du_mois(heures: float, indemnite_horaire: float) -> float:
    return _r2(float(heures) * float(indemnite_horaire))


def heures_retenues(
    heures_chomees: float,
    *,
    heures_max: float | None = None,
    heures_si_tout_chome: float | None = None,
    tout_chome: bool = False,
    sans_travail: bool = False,
    **_autres: Any,
) -> float:
    """Les heures chômées que le bulletin paie, bornes de la période comprises
    (voir `calculer`) ; l'écran et la DSN comptent les mêmes."""
    heures = round(max(0.0, float(heures_chomees)), 2)
    if (tout_chome or sans_travail) and heures_si_tout_chome is not None:
        return round(max(0.0, float(heures_si_tout_chome)), 2)
    if heures_max is not None and heures > round(float(heures_max), 2):
        return round(max(0.0, float(heures_max)), 2)
    return heures


def _retenue(brute: float, salaire: float | None, tout_chome: bool) -> float:
    if salaire and salaire > 0:
        if tout_chome:
            return _r2(salaire)
        return _r2(min(brute, salaire))
    return _r2(brute)


def calculer(
    heures_chomees: float,
    taux_horaire: float,
    *,
    taux_indemnite: float = TAUX_LEGAL,
    plancher: float = PLANCHER_LEGAL,
    plafond: float = PLAFOND_LEGAL,
    heures_max: float | None = None,
    heures_si_tout_chome: float | None = None,
    salaire: float | None = None,
    tout_chome: bool = False,
    sans_travail: bool = False,
    assiette_horaire: float | None = None,
    smic_temps_partiel: float | None = None,
) -> CalculActivitePartielle:
    """`assiette_horaire` : la rémunération horaire de l'indemnité (R5122-18),
    quand elle dépasse le salaire horaire (prime d'ancienneté comprise, voir
    `assiette_horaire_avec_prime`). La retenue reste au salaire horaire.

    Bornes de la période (R5122-19), toutes facultatives :
    - `heures_max` : heures chômées au plus (durée prévue du mois moins les
      heures non chômées) ;
    - `tout_chome` : rien d'autre n'est dû sur la période ; les heures valent
      alors `heures_si_tout_chome` (la durée d'un mois civil entier), s'il est
      donné, et la retenue vaut le salaire ;
    - `sans_travail` : aucune heure travaillée, mais des jours payés (férié,
      congé) ; les heures valent `heures_si_tout_chome` (la durée du mois
      moins ces jours) et la retenue reste bornée au salaire ;
    - `salaire` : la retenue ne le dépasse jamais (salarié mensualisé sous
      contrat toute la période : le bulletin ne paie pas plus que lui).
    """
    heures = heures_retenues(
        heures_chomees,
        heures_max=heures_max,
        heures_si_tout_chome=heures_si_tout_chome,
        tout_chome=tout_chome,
        sans_travail=sans_travail,
    )
    plafonne = not (tout_chome or sans_travail) and heures < round(max(0.0, float(heures_chomees)), 2)
    horaire = float(taux_horaire)
    indemnite_horaire, regle = indemnite_par_heure(
        horaire if assiette_horaire is None else float(assiette_horaire),
        taux_indemnite=taux_indemnite,
        plancher=plancher,
        plafond=plafond,
        smic_temps_partiel=smic_temps_partiel,
    )
    return CalculActivitePartielle(
        heures_chomees=heures,
        taux_horaire=round(horaire, 4),
        indemnite_horaire=indemnite_horaire,
        retenue=_retenue(heures * horaire, salaire, tout_chome),
        indemnite=indemnite_du_mois(heures, indemnite_horaire),
        regle=regle,
        plafonne=plafonne,
    )


def refus_periode(reglage: dict[str, Any], annee: int, mois: int) -> str | None:
    """Le mois doit tomber dans la période d'activité partielle de la société."""
    if not reglage.get("active"):
        return "L'activité partielle n'est pas activée pour cette société (Paramètres, Paie)."
    premier = f"{annee:04d}-{mois:02d}-01"
    dernier = f"{annee:04d}-{mois:02d}-31"
    debut = str(reglage.get("date_debut") or "")[:10]
    fin = str(reglage.get("date_fin") or "")[:10]
    if debut and dernier < debut:
        return f"Ce mois est avant le début de l'activité partielle ({debut[8:10]}/{debut[5:7]}/{debut[:4]})."
    if fin and premier > fin:
        return f"Ce mois est après la fin de l'activité partielle ({fin[8:10]}/{fin[5:7]}/{fin[:4]})."
    return None
