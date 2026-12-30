from app.core.logging import get_logger, log_payroll_debug

logger = get_logger("modules.payroll.engine.calcul_conges")
# moteur_paie/calcul_conges.py

from .contexte import ContextePaie
from . import legal_constants as lc
from .iccp_arbitrage import (
    MaintienHoraireDetail,
    arbitrer_iccp,
    calculer_maintien_horaire,
    lire_parametres_conges,
)
from .valorisation_conges import (
    CODE_ALERTE_DIXIEME_A_VERIFIER,
    au_maintien,
    ecart_du_mois,
    valorisation_des_parametres,
)
from app.shared.domain.dixieme_conges import DIXIEME_NON_COMPARE, montant_dixieme
from dataclasses import replace
from typing import Dict, Any


def _lire_majoration_hs(contexte: ContextePaie) -> float:
    majoration_hs = None
    if hasattr(contexte, "get_bareme_value"):
        majoration_hs = contexte.get_bareme_value(
            "heures_supp",
            "regles_calcul_communes",
            "taux_majoration_par_defaut",
            "heures_supplementaires",
            0,
            "taux",
        )
    else:
        majoration_hs = (
            contexte.baremes.get("heures_supp", {})
            .get("regles_calcul_communes", {})
            .get("taux_majoration_par_defaut", {})
            .get("heures_supplementaires", [{}])[0]
            .get("taux")
        )
    if majoration_hs is None:
        return 0.0
    return float(majoration_hs)


def calculer_indemnite_conges(
    contexte: ContextePaie,
    nombre_jours_conges: float,
    salaire_horaire_base: float,
    *,
    valeur_du_jour: float | None = None,
) -> Dict[str, Any]:
    """
    Calcule l'indemnité de congés payés en comparant les deux méthodes
    et en retournant la plus avantageuse pour le salarié, en tenant compte des HS structurelles.

    `valeur_du_jour` (forfait jours) : le maintien vaut ce montant par jour, sans
    passer par la durée hebdomadaire, qu'un forfait en jours n'a pas.
    """
    log_payroll_debug(logger, "INFO: Démarrage du calcul de l'indemnité de congés payés...")

    params = lire_parametres_conges(getattr(contexte, "baremes", None))
    # Base journalière "normale" du maintien : plafonnée à la durée légale pour
    # un temps plein/temps majoré (comportement historique inchangé), mais
    # PRORATÉE pour un temps partiel — sinon l'indemnité de CP d'un salarié à
    # temps partiel est calculée sur une journée légale (7 h) au lieu de sa
    # journée contractuelle réelle, la sur-évaluant fortement (cf. Cegid MBC
    # mai 2026 salarié 190, temps partiel 20,08 h/sem ≈ 4 h/j : indemnité MARTINE sur 7
    # h/j au lieu de ~4,02 h/j, écart net +197,31 € alors que Cegid neutralise
    # exactement la retenue par l'indemnité). Même pattern que le repli
    # journalier d'absence (`_heures_journalieres_contrat`, `min(contrat,35)/5`).
    heures_normales_par_jour = (
        min(contexte.duree_hebdo_contrat, lc.DUREE_LEGALE_HEBDO) / 5
    )
    # Plafonnée à 0 : pour un temps partiel (contrat < légal), il n'existe pas
    # d'heures sup. structurelles à indemniser — sans ce plancher, la
    # soustraction devient NÉGATIVE et `calculer_maintien_horaire` (qui
    # calcule ensuite `part_normale = total - part_hs`) déduit un `part_hs`
    # négatif, ce qui GONFLE artificiellement `part_normale` (la ligne
    # réellement ajoutée au brut) bien au-dessus du total réel de l'indemnité
    # — même cas salarié 190 que ci-dessus, bug distinct découvert en creusant le
    # premier fix (le total `maintien.total` était déjà correct, seul le
    # découpage part_normale/part_hs affichée-et-utilisée-pour-le-brut était
    # faux).
    heures_supp_structurelles_par_jour = max(
        0.0, (contexte.duree_hebdo_contrat - lc.DUREE_LEGALE_HEBDO) / 5
    )
    majoration_hs = _lire_majoration_hs(contexte)

    maintien = calculer_maintien_horaire(
        float(nombre_jours_conges),
        salaire_horaire_base,
        heures_normales_par_jour=heures_normales_par_jour,
        heures_supp_par_jour=heures_supp_structurelles_par_jour,
        majoration_hs=majoration_hs,
    )
    if valeur_du_jour is not None:
        montant = round(float(nombre_jours_conges) * valeur_du_jour, 2)
        maintien = MaintienHoraireDetail(part_normale=montant, total=montant)

    # L3141-24 I : période d'acquisition, pas cumul de la période en cours.
    # La photographie est entrée par le canal des cumuls du générateur ; aucun
    # historique n'est relu ici, y compris au bac à sable.
    reference = (contexte.cumuls or {}).get("reference_dixieme_conges") or {}
    coefficient = float(reference.get("coefficient_jours_evenements") or 1.0)
    a_indemniser = float(nombre_jours_conges) * coefficient
    valeur_maintien = maintien.total / a_indemniser if a_indemniser > 0 else 0.0
    total = dixieme = 0.0
    alertes = list(reference.get("alertes") or [])
    non_compare = False
    for cle in ("periode_precedente", "periode_en_cours"):
        periode = reference.get(cle) or {}
        jours = min(a_indemniser, max(float(periode.get("restants") or 0), 0.0))
        if jours <= 0:
            continue
        montant = montant_dixieme(periode.get("base"), jours, float(periode.get("droits") or 0), taux=params["taux_dixieme"])
        maintien_partiel = round(jours * valeur_maintien, 2)
        total += max(maintien_partiel, montant or 0.0)
        dixieme += montant or 0.0
        non_compare = non_compare or montant is None
        alertes.extend(periode.get("alertes") or [])
        if montant is None and (cle == "periode_precedente" or not periode.get("alertes")):
            alertes.append(DIXIEME_NON_COMPARE)
        a_indemniser = round(a_indemniser - jours, 8)
    if a_indemniser > 0:
        total += round(a_indemniser * valeur_maintien, 2)
        alertes.append(DIXIEME_NON_COMPARE)
        non_compare = True
    resultat = arbitrer_iccp(float(nombre_jours_conges), maintien.total, round(dixieme, 2), maintien_horaire=maintien, alertes=alertes)
    resultat = replace(resultat, montant_final=round(max(total, maintien.total), 2),
                       methode_retenue="dixieme" if round(total, 2) > maintien.total else "maintien")
    parametres_paie = (getattr(contexte, "entreprise", None) or {}).get("parametres_paie")
    paye_au_maintien = au_maintien(valorisation_des_parametres(parametres_paie))
    if paye_au_maintien:
        # CP-MAINT : le maintien chaque mois ; le plus avantageux, calculé quand
        # même, garde son écart pour la fin de la période (L3141-24 II).
        deja = getattr(contexte, "valorisation_conges_du_mois", None) or {}
        du_mois = ecart_du_mois(maintien.total, resultat.montant_final)
        contexte.valorisation_conges_du_mois = {
            cle: round(float(deja.get(cle) or 0.0) + du_mois[cle], 2) for cle in du_mois
        }
        resultat = replace(resultat, montant_final=round(maintien.total, 2), methode_retenue="maintien")
    if paye_au_maintien:
        # Pas d'alerte le mois du congé. Seul un dixième non calculé est gardé, et le
        # dernier mois de la période le rappelle (valorisation_conges.py) : une prime
        # comptée dans la base n'empêche pas la comparaison.
        if non_compare:
            contexte.dixieme_conges_a_verifier = True
    elif alertes:
        existantes = getattr(contexte, "alertes_baremes", None)
        if not isinstance(existantes, list):
            contexte.alertes_baremes = existantes = []
        message = " ".join(dict.fromkeys(alertes))
        if not any(a.get("code") == CODE_ALERTE_DIXIEME_A_VERIFIER for a in existantes):
            existantes.append({"code": CODE_ALERTE_DIXIEME_A_VERIFIER, "message": message})

    methode_retenue = (
        "1/10ème" if resultat.methode_retenue == "dixieme" else "Maintien"
    )

    log_payroll_debug(logger, '\n--- Arbitrage Indemnité Congés Payés ---')
    log_payroll_debug(logger, f"\tMéthode 'Maintien de salaire'  : {resultat.indemnite_maintien:10.2f} €")
    log_payroll_debug(logger, f"\tMéthode 'Règle du 1/10ème'     : {resultat.indemnite_dixieme:10.2f} €")
    log_payroll_debug(logger, '\t--------------------------------------------')
    log_payroll_debug(logger, f'\tMontant retenu (plus avantageux) : {resultat.montant_final:10.2f} € (Méthode: {methode_retenue})')
    log_payroll_debug(logger, '----------------------------------------\n')

    total_heures_absence_global = maintien.heures_normales + maintien.heures_hs

    return {
        "montant_retenue": resultat.indemnite_maintien,
        "montant_indemnite": resultat.montant_final,
        "indemnite_maintien_base": maintien.part_normale,
        "indemnite_maintien_hs": maintien.part_hs,
        "nombre_jours": nombre_jours_conges,
        "methode_retenue": methode_retenue,
        "total_heures_absence": total_heures_absence_global,
        "heures_base": maintien.heures_normales,
        "heures_hs": maintien.heures_hs,
    }
