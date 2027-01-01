"""Activité partielle : les heures et le taux imprimés sur le bulletin."""

from __future__ import annotations

from typing import Any, Dict

from .csg_revenus_remplacement import taux_csg_de_l_activite_partielle


def heures_et_taux(montant: float, heures: float) -> Dict[str, float]:
    """Colonnes « base » et « taux » d'une ligne d'activité partielle.

    Rien sans heures saisies : le taux ne s'invente pas.
    """
    if heures <= 0:
        return {}
    return {"quantite": round(heures, 2), "taux": round(abs(montant) / heures, 4)}


#: Identifiant de l'indemnité dans le bulletin : le coût employeur et la
#: déclaration la reconnaissent par lui (`engine.bulletin`).
PRIME_ID_INDEMNITE = "indemnite_activite_partielle"


def _texte(prime_id: object, libelle: object) -> str:
    return f"{prime_id} {libelle}".lower()


def heures_chomees_de_la_retenue(
    prime_id: object, libelle: object, montant: float, quantite: object
) -> float:
    """Heures chômées portées par la retenue « Heures chômées (act. part.) ».

    Le Smic de référence de la réduction générale en est diminué : le montant
    seul ne les donne pas, la saisie les porte (`quantity`). 0 pour toute
    autre ligne.
    """
    texte = _texte(prime_id, libelle)
    if montant < 0 and ("chôm" in texte or "chom" in texte) and "act" in texte and "part" in texte:
        try:
            return abs(float(quantite or 0.0))
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def heures_chomees_des_saisies(saisies: object) -> float:
    """Heures chômées d'activité partielle des saisies du mois, telles que le
    moteur les reçoit (`libelle`, `montant`, `quantite` posée par
    `heures_et_taux`) : calendrier et saisie à la main passent par là."""
    total = 0.0
    for saisie in saisies or []:
        if not isinstance(saisie, dict):
            continue
        try:
            montant = float(saisie.get("montant") or 0.0)
        except (TypeError, ValueError):
            continue
        total += heures_chomees_de_la_retenue(
            saisie.get("prime_id"),
            saisie.get("libelle") or saisie.get("name"),
            montant,
            saisie.get("quantite", saisie.get("quantity")),
        )
    return round(total, 2)


def est_l_indemnite(prime_id: object, libelle: object) -> bool:
    """La ligne est l'indemnité d'activité partielle (revenu de remplacement)."""
    texte = _texte(prime_id, libelle)
    return "indemn" in texte and "activit" in texte and "partiel" in texte


def ligne_d_indemnite(libelle: object, montant: float) -> dict[str, object] | None:
    """L'indemnité, rangée hors des primes : exonérée de cotisations, imposable,
    reconnue par son identifiant. Rien pour un montant nul ou négatif."""
    if montant <= 0:
        return None
    return {
        "prime_id": PRIME_ID_INDEMNITE,
        "libelle": libelle,
        "montant": round(montant, 2),
    }


# CSG/CRDS de l'indemnité légale (Urssaf, « Activité partielle », publié le
# 25/03/2026) : revenu de remplacement exclu des cotisations, soumis à la CSG
# au seul taux de 6,20 % (dont 3,80 % déductible, service-public F2971 ; 9,20 %
# dont 6,80 % depuis 2027, voir `csg_revenus_remplacement`) et à la CRDS de
# 0,50 %, après un abattement de 1,75 %. Le prélèvement est écrêté
# pour ne pas faire descendre l'indemnité nette, cumulée avec le salaire net,
# sous le Smic brut d'un temps plein ; il se précompte dans l'ordre CSG
# déductible, CSG non déductible, CRDS. Les bulletins Quadra de LEWIS (juin
# 2026) font de même : 3,80 % et 2,90 % sur 98,25 %, annulés à 100 % sous le Smic.
ASSIETTE_APRES_ABATTEMENT = 0.9825
HEURES_SMIC_TEMPS_PLEIN = 35 * 52 / 12


def lignes_csg_de_l_indemnite(
    indemnites: list[dict[str, object]],
    *,
    salaire_brut: float,
    total_salarial: float,
    smic_horaire: float,
    annee: int | None,
) -> list[dict[str, object]]:
    """Les lignes de CSG/CRDS des indemnités d'activité partielle du mois.

    `total_salarial` : les retenues salariales du salaire, déjà calculées. Rien
    si le net (salaire net + indemnité) reste sous le Smic brut temps plein ;
    entre les deux, le prélèvement est réduit à l'excédent.
    """
    indemnite = round(sum(float(i.get("montant") or 0.0) for i in indemnites), 2)
    if indemnite <= 0:
        return []
    base = round(indemnite * ASSIETTE_APRES_ABATTEMENT, 2)
    taux_deductible, taux_non_deductible = taux_csg_de_l_activite_partielle(annee)
    deductible = round(base * taux_deductible, 2)
    non_deductible = round(base * taux_non_deductible, 2)
    smic_mensuel = float(smic_horaire or 0.0) * HEURES_SMIC_TEMPS_PLEIN
    marge = round(float(salaire_brut) - float(total_salarial) + indemnite - smic_mensuel, 2)
    if smic_mensuel > 0:
        disponible = max(0.0, marge)
        deductible = min(deductible, disponible)
        non_deductible = min(non_deductible, round(disponible - deductible, 2))
    lignes: list[dict[str, object]] = []
    for libelle, taux, montant in (
        ("CSG déductible activité partielle", taux_deductible, deductible),
        (
            "CSG/CRDS non déductible activité partielle",
            taux_non_deductible,
            non_deductible,
        ),
    ):
        if montant > 0:
            lignes.append(
                {
                    "libelle": libelle,
                    "base": base,
                    "taux_salarial": taux,
                    "montant_salarial": round(montant, 2),
                    "taux_patronal": 0.0,
                    "montant_patronal": 0.0,
                    "is_csg_activite_partielle": True,
                }
            )
    return lignes


def indemnite_avec_la_prime(
    indemnite: Dict[str, Any],
    calcul: Dict[str, Any] | None,
    prime_mensuelle: float | None,
    *,
    smic_horaire: float | None = None,
) -> None:
    """Recalcule au bulletin l'indemnité d'activité partielle calculée au
    calendrier (`calcul`, posé par
    `activite_partielle.application.service.lignes_du_calendrier`).

    R5122-18 : 60 % (ou le taux de la société) de la rémunération servant
    d'assiette de l'indemnité de congés payés (L3141-24, II), prime d'ancienneté
    comprise, avec le plancher, le plafond et jamais plus que l'assiette. La
    retenue des heures chômées reste au salaire horaire : la prime du mois en est
    déjà diminuée (`temps_travail_mois`).

    `smic_horaire` : le SMIC des barèmes du mois. Il fait le plafond (2,7 SMIC,
    2e alinéa ; un plafond posé à la main plus haut est gardé) et le SMIC du
    temps partiel (7e alinéa). Le plancher (SMIC net publié) reste celui du
    calendrier. Une indemnité saisie à la main n'a pas de `calcul` : elle reste
    telle quelle. Montant inchangé : la ligne n'est pas touchée.
    """
    from app.modules.activite_partielle.domain.calcul import (
        assiette_horaire_avec_prime,
        indemnite_du_mois,
        indemnite_par_heure,
        plafond_au_smic,
    )

    if not calcul:
        return
    prime = prime_mensuelle if prime_mensuelle and prime_mensuelle > 0 else None
    try:
        heures = float(calcul["heures"])
        taux = float(calcul["taux_horaire"])
        plafond = float(calcul["plafond"])
        smic_temps_partiel = calcul.get("smic_temps_partiel")
        smic = float(smic_horaire or 0.0)
        if smic > 0:
            plafond = plafond_au_smic(smic)
            if calcul.get("plafond_a_la_main"):
                plafond = max(plafond, float(calcul["plafond_a_la_main"]))
            if smic_temps_partiel:
                smic_temps_partiel = smic
        assiette = assiette_horaire_avec_prime(taux, calcul.get("salaire_mensuel"), prime)
        horaire, _regle = indemnite_par_heure(
            assiette,
            taux_indemnite=float(calcul["taux_indemnite"]),
            plancher=float(calcul["plancher"]),
            plafond=plafond,
            smic_temps_partiel=smic_temps_partiel,
        )
    except (KeyError, TypeError, ValueError):
        return
    if heures <= 0:
        return
    montant = indemnite_du_mois(heures, horaire)
    if abs(montant - float(indemnite.get("montant") or 0.0)) < 0.005:
        return
    indemnite["montant"] = montant
    indemnite.update(heures_et_taux(indemnite["montant"], heures))


def net_horaire_habituel(
    contexte: Any, calcul: Dict[str, Any] | None, prime_mensuelle: float | None
) -> float | None:
    """La rémunération nette horaire habituelle d'un salarié à temps partiel
    (R5122-18, 6e alinéa) : le net d'un mois NORMAL, sans chômage, divisé par
    les heures du contrat.

    Le mois normal : le salaire mensuel du contrat (prime d'ancienneté d'un mois
    travaillé comprise, quand le bulletin la connaît), cotisé par le vrai calcul
    des cotisations de ce salarié (`calculer_cotisations`, mutuelle fixe et
    prévoyance comprises), sur une copie du contexte : plafond de la sécurité
    sociale entier, sans journal de corrections ni alerte (même sonde que
    `garantie_nette.taux_salarial_marginal`). Pas sur le mois chômé : un mois
    tout chômé a un brut nul (aucune borne) et la mutuelle fixe y pèse plus
    lourd (relecture du 07/12). Arrondi au dix-millième inférieur : l'indemnité
    ne dépasse jamais ce net. None hors temps partiel, ou si le calcul échoue.
    """
    import copy
    import logging
    import math

    from .calcul_cotisations import calculer_cotisations

    if not calcul or not calcul.get("smic_temps_partiel"):
        return None
    try:
        salaire = float(calcul["salaire_mensuel"])
        taux = float(calcul["taux_horaire"])
    except (KeyError, TypeError, ValueError):
        return None
    if salaire <= 0 or taux <= 0:
        return None
    prime = float(prime_mensuelle) if prime_mensuelle and prime_mensuelle > 0 else 0.0
    brut_normal = round(salaire + prime, 2)
    heures_du_contrat = salaire / taux
    try:
        sonde = copy.copy(contexte)
        sonde.corrections_du_mois = None
        sonde.alertes_baremes = []
        sonde.ratio_plafond_ss = 1.0
        _lignes, retenues = calculer_cotisations(sonde, brut_normal)
    except Exception:
        logging.getLogger(__name__).exception(
            "Activité partielle : net horaire habituel non calculé"
        )
        return None
    retenues = float(retenues)
    if not 0 <= retenues < brut_normal or heures_du_contrat <= 0:
        return None
    return math.floor((brut_normal - retenues) / heures_du_contrat * 10000) / 10000


def _euros(valeur: float) -> str:
    return f"{valeur:.2f} €".replace(".", ",")


#: Ce que le SMIC des barèmes fait au bulletin (`indemnite_avec_la_prime`).
_CALCULES_AVEC_LUI = (
    "le plafond de l'activité partielle (2,7 SMIC) et le plancher du temps partiel "
    "(le SMIC horaire) ont été calculés avec lui"
)


def alerte_smic_de_l_activite_partielle(
    calculs: list, smic_horaire: float | None, annee: int, mois: int
) -> Dict[str, Any] | None:
    """Le SMIC des barèmes du mois n'est pas celui de la table des planchers
    (`BORNES_LEGALES`), ou le mois est avant la table. Rien sans indemnité
    calculée au calendrier (une saisie à la main n'a pas de calcul).

    Le message dit quel SMIC paraît périmé, ce qui a été calculé avec lui (au
    bulletin, le plafond et le SMIC du temps partiel se lisent dans les barèmes ;
    le plancher du temps plein, SMIC net publié, dans la table), et quoi faire
    (relecture du 07/12 : « plancher à mettre à jour » visait le mauvais objet) :
    - barèmes plus bas que la table (synchro manquée, SMIC du 01/12/2026) : le
      SMIC des barèmes paraît périmé ; le mettre à jour, puis régénérer ;
    - barèmes plus hauts, ou mois hors de la table : une hausse que la table ne
      connaît pas ; le plancher du temps plein vient de la table ;
    - SMIC absent des barèmes : rien n'a été calculé avec lui.
    """
    from app.modules.activite_partielle.domain.calcul import smic_de_la_table

    if not any(calcul for _indemnite, calcul in calculs or []):
        return None
    smic = round(float(smic_horaire or 0.0), 2)
    table = smic_de_la_table(annee, mois)
    if table is not None and abs(table - smic) < 0.005:
        return None
    if smic <= 0:
        message = (
            "SMIC absent des barèmes du mois : le plafond de l'activité partielle et le "
            "plancher du temps partiel viennent de la table de Martine"
            + (f" ({_euros(table)})" if table is not None else "")
            + ". Mettez à jour le SMIC dans les barèmes, puis régénérez le bulletin."
        )
    elif table is not None and smic < table:
        message = (
            f"Le SMIC des barèmes du mois ({_euros(smic)}) paraît périmé ({_euros(table)} attendu) : "
            f"{_CALCULES_AVEC_LUI}. Mettez à jour le SMIC dans les barèmes, puis régénérez le bulletin."
        )
    else:
        connu = f"{_euros(table)} pour ce mois" if table is not None else "aucun SMIC pour ce mois"
        message = (
            f"Le SMIC des barèmes du mois ({_euros(smic)}) n'est pas dans la table des planchers "
            f"de Martine ({connu}) : {_CALCULES_AVEC_LUI}, le plancher du temps plein (SMIC net) "
            "avec la table, peut-être périmée. Vérifiez le SMIC des barèmes ; s'il est juste, "
            "prévenez le support pour mettre la table à jour, puis régénérez le bulletin."
        )
    return {
        "code": "activite_partielle_plancher_a_mettre_a_jour",
        "severity": "warning",
        "critique": False,
        "message": message,
    }


def indemnite_au_net_horaire(
    indemnite: Dict[str, Any],
    calcul: Dict[str, Any] | None,
    *,
    net_horaire: float | None,
) -> None:
    """Borne l'indemnité d'un salarié à temps partiel à son net horaire habituel.

    R5122-18 (version du 01/01/2023, Légifrance lu le 06/12/2026) : au temps
    partiel, le taux horaire de l'indemnité ne descend pas sous le SMIC horaire
    (7e alinéa : `smic_temps_partiel` dans `calcul`), mais « l'indemnité nette
    versée par l'employeur ne peut excéder la rémunération nette horaire
    habituelle du salarié » (6e alinéa) : `net_horaire`, celui d'un mois normal
    (`net_horaire_habituel`). L'indemnité n'est pas cotisée : la borner ne
    change pas les cotisations. Temps plein, saisie à la main, net inconnu ou
    indemnité déjà sous ce net : rien ne change.
    """
    from app.modules.activite_partielle.domain.calcul import indemnite_du_mois

    if not calcul or not calcul.get("smic_temps_partiel") or not net_horaire:
        return
    try:
        heures = float(calcul["heures"])
        montant = float(indemnite.get("montant") or 0.0)
    except (KeyError, TypeError, ValueError):
        return
    if heures <= 0 or montant <= 0 or montant / heures <= float(net_horaire):
        return
    indemnite["montant"] = indemnite_du_mois(heures, float(net_horaire))
    indemnite.update(heures_et_taux(indemnite["montant"], heures))
