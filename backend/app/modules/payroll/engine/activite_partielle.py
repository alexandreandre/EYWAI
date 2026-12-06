"""Activité partielle : les heures et le taux imprimés sur le bulletin."""

from __future__ import annotations

from typing import Any, Dict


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
# au seul taux de 6,20 % (dont 3,80 % déductible, service-public F2971) et à la
# CRDS de 0,50 %, après un abattement de 1,75 %. Le prélèvement est écrêté
# pour ne pas faire descendre l'indemnité nette, cumulée avec le salaire net,
# sous le Smic brut d'un temps plein ; il se précompte dans l'ordre CSG
# déductible, CSG non déductible, CRDS. Les bulletins Quadra de LEWIS (juin
# 2026) font de même : 3,80 % et 2,90 % sur 98,25 %, annulés à 100 % sous le Smic.
TAUX_CSG_DEDUCTIBLE = 0.038
TAUX_CSG_CRDS_NON_DEDUCTIBLE = 0.029
ASSIETTE_APRES_ABATTEMENT = 0.9825
HEURES_SMIC_TEMPS_PLEIN = 35 * 52 / 12


def lignes_csg_de_l_indemnite(
    indemnites: list[dict[str, object]],
    *,
    salaire_brut: float,
    total_salarial: float,
    smic_horaire: float,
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
    deductible = round(base * TAUX_CSG_DEDUCTIBLE, 2)
    non_deductible = round(base * TAUX_CSG_CRDS_NON_DEDUCTIBLE, 2)
    smic_mensuel = float(smic_horaire or 0.0) * HEURES_SMIC_TEMPS_PLEIN
    marge = round(float(salaire_brut) - float(total_salarial) + indemnite - smic_mensuel, 2)
    if smic_mensuel > 0:
        disponible = max(0.0, marge)
        deductible = min(deductible, disponible)
        non_deductible = min(non_deductible, round(disponible - deductible, 2))
    lignes: list[dict[str, object]] = []
    for libelle, taux, montant in (
        ("CSG déductible activité partielle", TAUX_CSG_DEDUCTIBLE, deductible),
        (
            "CSG/CRDS non déductible activité partielle",
            TAUX_CSG_CRDS_NON_DEDUCTIBLE,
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
) -> None:
    """Recalcule, avec la prime d'ancienneté du mois dans l'assiette, l'indemnité
    d'activité partielle calculée au calendrier (`calcul`, posé par
    `activite_partielle.application.service.lignes_du_calendrier`).

    R5122-18 : 60 % (ou le taux de la société) de la rémunération servant
    d'assiette de l'indemnité de congés payés (L3141-24, II), prime d'ancienneté
    comprise, avec le plancher, le plafond et jamais plus que l'assiette. La
    retenue des heures chômées reste au salaire horaire : la prime du mois en est
    déjà diminuée (`temps_travail_mois`). Une indemnité saisie à la main n'a pas
    de `calcul` : elle reste telle quelle. Sans prime, rien ne change.
    """
    from app.modules.activite_partielle.domain.calcul import (
        assiette_horaire_avec_prime,
        indemnite_du_mois,
        indemnite_par_heure,
    )

    if not calcul or not prime_mensuelle or prime_mensuelle <= 0:
        return
    try:
        heures = float(calcul["heures"])
        taux = float(calcul["taux_horaire"])
        assiette = assiette_horaire_avec_prime(taux, calcul.get("salaire_mensuel"), prime_mensuelle)
        horaire, _regle = indemnite_par_heure(
            assiette,
            taux_indemnite=float(calcul["taux_indemnite"]),
            plancher=float(calcul["plancher"]),
            plafond=float(calcul["plafond"]),
            smic_temps_partiel=calcul.get("smic_temps_partiel"),
        )
    except (KeyError, TypeError, ValueError):
        return
    if heures <= 0:
        return
    indemnite["montant"] = indemnite_du_mois(heures, horaire)
    indemnite.update(heures_et_taux(indemnite["montant"], heures))


def indemnite_au_net_horaire(
    indemnite: Dict[str, Any],
    calcul: Dict[str, Any] | None,
    prime_mensuelle: float | None,
    *,
    salaire_brut: float,
    total_salarial: float,
) -> None:
    """Borne l'indemnité d'un salarié à temps partiel à son net horaire habituel.

    R5122-18 (version du 01/01/2023, Légifrance lu le 06/12/2026) : au temps
    partiel, le taux horaire de l'indemnité ne descend pas sous le SMIC horaire
    (7e alinéa, posé au calendrier : `smic_temps_partiel` dans `calcul`), mais
    « l'indemnité nette versée par l'employeur ne peut excéder la rémunération
    nette horaire habituelle du salarié » (6e alinéa). Le net horaire habituel
    est l'assiette horaire (prime d'ancienneté comprise, comme
    `indemnite_avec_la_prime`) diminuée du taux des retenues salariales du
    salaire du mois (`total_salarial` ÷ `salaire_brut`, avant la CSG des IJSS et
    de l'indemnité). L'indemnité n'est pas cotisée : la borner ne change pas les
    cotisations. Temps plein, saisie à la main, ou indemnité déjà sous ce net :
    rien ne change.
    """
    from app.modules.activite_partielle.domain.calcul import (
        assiette_horaire_avec_prime,
        indemnite_du_mois,
    )

    if not calcul or not calcul.get("smic_temps_partiel"):
        return
    try:
        heures = float(calcul["heures"])
        taux = float(calcul["taux_horaire"])
        brut = float(salaire_brut)
        retenues = float(total_salarial)
        montant = float(indemnite.get("montant") or 0.0)
    except (KeyError, TypeError, ValueError):
        return
    if heures <= 0 or brut <= 0 or not 0 <= retenues < brut or montant <= 0:
        return
    assiette = assiette_horaire_avec_prime(taux, calcul.get("salaire_mensuel"), prime_mensuelle)
    net_horaire = round(assiette * (1 - retenues / brut), 4)
    if montant / heures <= net_horaire:
        return
    indemnite["montant"] = indemnite_du_mois(heures, net_horaire)
    indemnite.update(heures_et_taux(indemnite["montant"], heures))
