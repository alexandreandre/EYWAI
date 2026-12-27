"""Temps payé du mois, pour le prorata de la prime d'ancienneté (CCN métallurgie).

Règle (enquête du 26/11/2026, textes ouverts sur Légifrance) :

    ratio = 1 − temps non payé ÷ référence  (+ part des heures supplémentaires)

- CCN de la métallurgie du 7 février 2022, art. 142 : « Le montant de la prime
  d'ancienneté varie avec l'horaire de travail. Il supporte donc, le cas échéant,
  les majorations pour heures supplémentaires ou au titre des conventions de
  forfait en jours sur l'année ». La prime suit le temps payé, pas le temps pointé.
- Ne la font baisser que les heures que le bulletin ne paie pas : absence
  injustifiée, non rémunérée ou sans solde ; heures chômées d'activité partielle
  (payées par l'indemnité, R. 5122-18, pas par le salaire) ; arrêt non maintenu ;
  jours hors contrat (entrée ou sortie en cours de mois).
- Restent payés, donc présents : congés payés (L. 3141-24 II), jours fériés
  chômés (L. 3133-3), RTT, formation, école, événements familiaux, arrêt maintenu
  (CCN art. 91.1.2), et le mois court ou long : la mensualisation est
  indépendante du nombre de jours du mois (L. 3242-1).
- Heures supplémentaires : plein mois ÷ référence × heures × (1 + majoration).
  Au forfait en jours, la majoration de 30 % est déjà portée par le plein mois
  (art. 139) : pas de part d'heures supplémentaires.

Le temps payé se mesure sur la durée du contrat : la durée mensuelle du contrat
(durée hebdomadaire × 52 ÷ 12) au générateur des heures, les jours ouvrés de la
période (lundi à vendredi hors fériés) au forfait jours. Il est ensuite ramené à
la durée pleine (`quotite`) : 151,67 h, ou 218 jours au forfait. Un temps partiel
de 28 h touche 80 % de la prime, comme le cabinet la verse (prime × 0,8, vérifié
sur deux bulletins). Au-delà de 35 h, les heures sup structurelles du contrat
portent la prime avec leur majoration (`majoration_contrat`, art. 142 : « supporte
[…] les majorations pour heures supplémentaires ») : 39 h, c'est 151,67 h +
17,33 h × 1,25 = 173,33 h ÷ 151,67 h. Retour de l'expert-comptable du 10/12/2026
(Silae, 39 h : 5,61 × 2,9 % × 100 × 7 ans × 179,58 ÷ 151,67 = 134,84 €, heures sup
du mois comprises). L'ancien cabinet de Cartol versait la prime pleine à 37,5 h,
sans la majoration : Martine suit le texte. Les heures sup du mois se rapportent
à la durée légale (151,67 h).

Chaque temps non payé se rapporte à la période qui le paie (retour du 04/12/2026, LEWIS,
octobre) : l'activité partielle au mois civil (R5122-14), les absences et les arrêts à la
période du salaire. Au forfait jours d'une société à période décalée (21/09 au 25/10), 4 jours
chômés d'octobre pèsent 4 sur les 22 jours ouvrés du mois civil, comme au salaire, et non 4 sur
les 25 de la période (`reference_activite_partielle`). Aux heures, la référence est la durée du
contrat, sans période : rien à ramener.

Le générateur mesure ce qu'il a retenu et le donne ici (`TempsDuMois`) : la
prime ne relit ni le calendrier ni les pointages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Iterable, Literal, Optional, Set

Unite = Literal["heures", "jours"]


@dataclass(frozen=True)
class TempsDuMois:
    """Ce que le bulletin a retenu du mois, dans l'unité de la référence."""

    unite: Unite
    reference: float
    #: Absence injustifiée, non rémunérée, sans solde.
    absences_non_payees: float = 0.0
    #: Heures chômées d'activité partielle (en jours au forfait : heures ÷ 7).
    activite_partielle: float = 0.0
    #: Temps hors contrat : entrée ou sortie en cours de mois.
    hors_contrat: float = 0.0
    #: Jours d'arrêt retenus : (date, quantité retenue ce jour-là). Le maintien
    #: décide ensuite lesquels restent payés.
    jours_arret: tuple[tuple[date, float], ...] = field(default_factory=tuple)
    #: Σ heures supplémentaires × (1 + majoration) ; 0 au forfait jours.
    heures_sup_majorees: float = 0.0
    #: Heures complémentaires d'un temps partiel : du temps payé en plus du contrat.
    #: Pour leur durée : l'art. 142 ne nomme que les majorations des heures sup.
    #: Métallurgie seulement (`prime_anciennete` les met à 0 ailleurs).
    heures_complementaires: float = 0.0
    #: Part de la durée pleine : contrat ÷ 151,67 h (temps partiel), jours du
    #: forfait ÷ 218 (forfait réduit) ; jamais plus de 1.
    quotite: float = 1.0
    #: Durée à laquelle se rapportent les heures sup (151,67 h) ; la référence à défaut.
    reference_heures_sup: float | None = None
    #: Contrat au-delà de 35 h : (151,67 h + heures sup structurelles × (1 + majoration))
    #: ÷ 151,67 h ; 1 sinon. Multiplie le temps payé quand les heures sup comptent.
    majoration_contrat: float = 1.0
    #: Le salaire du mois est retenu en entier (aucun jour prévu travaillé ; « Complément
    #: retenue absence intégrale du mois », ou au forfait « Absence sur tout le mois ») :
    #: le temps non payé couvre alors tout le temps sous contrat, au prorata des absences
    #: qui ne sont pas payées (un arrêt maintenu reste payé).
    mois_entierement_absent: bool = False
    #: Référence de l'activité partielle quand elle n'est pas payée sur la même période que
    #: le reste : le bulletin la paie au mois civil (R5122-14, `bornes_du_bulletin`), alors
    #: qu'au forfait jours les absences suivent la période de paie de la société (21/09 au
    #: 25/10 pour octobre chez LEWIS). Les jours chômés se rapportent alors aux jours ouvrés
    #: du mois civil, comme au salaire. None : la référence (période = mois civil, ou heures,
    #: dont la référence est la durée du contrat, sans période).
    reference_activite_partielle: float | None = None


@dataclass(frozen=True)
class TempsRetenuResult:
    temps_retenu: float
    reference: float
    ratio: float
    mode: str
    detail: dict[str, Any]


#: Durée pleine : 35 h par semaine, 151,67 h par mois ; 218 jours au forfait
#: (CSS D241-7, IV, comme la réduction générale du forfait réduit).
HEURES_MOIS_DUREE_LEGALE = 151.67
JOURS_FORFAIT_PLEIN = 218.0


def reference_heures_du_contrat(duree_hebdo: float) -> float:
    """Durée mensuelle du contrat : 151,67 h pour 35 h."""
    return round((duree_hebdo * 52) / 12, 2) if duree_hebdo and duree_hebdo > 0 else 151.67


def quotite_heures(duree_hebdo: float) -> float:
    """Temps partiel : contrat ÷ 35 h ; au-delà de 35 h, 1."""
    if not duree_hebdo or duree_hebdo <= 0:
        return 1.0
    return min(float(duree_hebdo) / 35.0, 1.0)


def majoration_du_contrat(heures_sup_structurelles: float, majoration: float) -> float:
    """Part de la prime d'un contrat au-delà de 35 h : 39 h à 25 %, (151,67 + 17,33 × 1,25) ÷ 151,67."""
    if not heures_sup_structurelles or heures_sup_structurelles <= 0:
        return 1.0
    return (
        HEURES_MOIS_DUREE_LEGALE + float(heures_sup_structurelles) * (1 + float(majoration or 0.0))
    ) / HEURES_MOIS_DUREE_LEGALE


def part_du_mois_plein(temps: "TempsDuMois", *, inclure_heures_sup: bool = True) -> float:
    """Le mois travaillé en entier, en part de la prime pleine : quotité du temps
    partiel, majoration du contrat au-delà de 35 h quand les heures sup comptent."""
    quotite = min(max(float(temps.quotite), 0.0), 1.0)
    return quotite * (float(temps.majoration_contrat) if inclure_heures_sup else 1.0)


def quotite_forfait(jours_du_forfait: float | None) -> float:
    """Forfait réduit : jours du forfait ÷ 218 ; sans forfait propre, 1."""
    if not jours_du_forfait or jours_du_forfait <= 0:
        return 1.0
    return min(float(jours_du_forfait) / JOURS_FORFAIT_PLEIN, 1.0)


def jours_ouvres_hors_feries(debut: date, fin: date, feries: Iterable[date]) -> list[date]:
    """Les lundis à vendredis de la période, fériés exclus."""
    exclus = set(feries)
    jours = []
    for offset in range((fin - debut).days + 1):
        jour = debut + timedelta(days=offset)
        if jour.weekday() < 5 and jour not in exclus:
            jours.append(jour)
    return jours


def activite_partielle_dans_la_reference(temps: TempsDuMois) -> float:
    """Le temps chômé, ramené à la référence : 4 jours chômés du mois civil sur ses 22 jours
    ouvrés pèsent 4 × 25 ÷ 22 jours d'une période de paie de 25 jours (même part du mois que
    le salaire en retient). Sans référence propre, tel quel."""
    chome = float(temps.activite_partielle)
    propre = temps.reference_activite_partielle
    if not chome or propre is None or float(propre) <= 0 or float(temps.reference) <= 0:
        return chome
    return chome * float(temps.reference) / float(propre)


def dates_maintenues(jours_maintien: Iterable[int | date] | None, debut: date, fin: date) -> set[date]:
    """Les jours maintenus en dates. Le maintien les rend par leur numéro dans la période du
    bulletin (`compute_jours_avec_maintien_mois`) : le 17 est le 17 de cette période, jamais le
    17 du mois d'avant (F.M., octobre 2026 : le 17/09 reporté passait pour le 17/10 maintenu)."""
    jours = set(jours_maintien or ())
    dates = {j for j in jours if isinstance(j, date)}
    numeros = {j for j in jours if isinstance(j, int)}
    jour = debut
    while numeros and jour <= fin:
        if jour.day in numeros:
            dates.add(jour)
        jour += timedelta(days=1)
    return dates


def ratio_du_temps_paye(
    temps: TempsDuMois,
    *,
    jours_maintien: set[date] | None = None,
    maladie_si_maintien: bool = True,
    inclure_heures_sup: bool = True,
    ratio_plafond: float | None = None,
) -> TempsRetenuResult:
    """Ratio de la prime : 1 − temps non payé ÷ référence, plus les heures sup majorées.

    Un jour d'arrêt reste payé quand l'employeur le maintient (`jours_maintien`,
    en dates : `dates_maintenues`) et que la règle le prévoit (`maladie_si_maintien`).
    """
    jours_maintien = jours_maintien or set()
    reference = float(temps.reference)
    arret_non_maintenu = sum(
        float(quantite)
        for jour, quantite in temps.jours_arret
        if not (maladie_si_maintien and jour in jours_maintien)
    )
    activite_partielle = activite_partielle_dans_la_reference(temps)
    non_paye = (
        float(temps.absences_non_payees)
        + activite_partielle
        + float(temps.hors_contrat)
        + arret_non_maintenu
    )
    if temps.mois_entierement_absent:
        absences = (
            float(temps.absences_non_payees)
            + activite_partielle
            + sum(float(quantite) for _jour, quantite in temps.jours_arret)
        )
        if absences > 0:
            part_non_payee = (
                float(temps.absences_non_payees) + activite_partielle + arret_non_maintenu
            ) / absences
            sous_contrat = max(float(temps.reference) - float(temps.hors_contrat), 0.0)
            non_paye = float(temps.hors_contrat) + sous_contrat * part_non_payee
    if reference <= 0:
        return TempsRetenuResult(
            temps_retenu=0.0,
            reference=0.0,
            ratio=0.0,
            mode=temps.unite,
            detail={"reason": "reference_nulle"},
        )
    quotite = min(max(float(temps.quotite), 0.0), 1.0)
    part_pleine = part_du_mois_plein(temps, inclure_heures_sup=inclure_heures_sup)
    present = min(max(reference - non_paye, 0.0), reference)
    heures_sup = float(temps.heures_sup_majorees) if inclure_heures_sup else 0.0
    reference_hs = float(temps.reference_heures_sup or reference)
    complementaires = float(temps.heures_complementaires) if inclure_heures_sup else 0.0
    ratio = part_pleine * present / reference + (
        (heures_sup + complementaires) / reference_hs if reference_hs > 0 else 0.0
    )
    if ratio_plafond is not None:
        ratio = min(ratio, ratio_plafond)
    return TempsRetenuResult(
        temps_retenu=round(present + heures_sup + complementaires, 2),
        reference=round(reference, 2),
        ratio=round(ratio, 6),
        mode=temps.unite,
        detail={
            "absences_non_payees": round(float(temps.absences_non_payees), 2),
            "activite_partielle": round(float(temps.activite_partielle), 2),
            "reference_activite_partielle": temps.reference_activite_partielle,
            "hors_contrat": round(float(temps.hors_contrat), 2),
            "arret_non_maintenu": round(arret_non_maintenu, 2),
            "heures_sup_majorees": round(heures_sup, 2),
            **(
                {"heures_complementaires": round(complementaires, 2)} if complementaires > 0 else {}
            ),
            "quotite": round(quotite, 6),
            "majoration_contrat": round(part_pleine / quotite, 6) if quotite > 0 else 1.0,
            "mois_entierement_absent": bool(temps.mois_entierement_absent),
        },
    )
