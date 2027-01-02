from app.core.logging import get_logger, log_payroll_debug
from app.shared.pas_taux import (
    est_taux_bareme,
    taux_connu as taux_detenu,
    taux_personnalise_perime,
    terme_de_deux_mois_au_plus,
    zone_du_code_postal,
)

from .contexte import ContextePaie
from .exoneration_alternance import contexte_exoneration_apprenti
from .exoneration_stage import exoneration_ir_stage
from . import legal_constants as lc
from .smic import paliers_du_smic, smic_annuel_connu_au_mois
from datetime import date
from typing import Dict, Any, List, Optional
from app.modules.payroll.engine.mutuelles import mutuelles_du_salarie
from app.modules.payroll.engine.frais_professionnels import est_un_frais_professionnel
from app.modules.payroll.engine.protection_sociale import (
    parts_patronales_dans_le_net_social,
    parts_patronales_protection_sociale,
)
from app.modules.payroll.engine.corrections_manuelles import corriger_le_taux_d_impot, journal_du_contexte


logger = get_logger("modules.payroll.engine.calcul_net")
# moteur_paie/calcul_net.py
def _get_safe_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    return float(value)


def _participation_aggregats(
    participations: List[Dict[str, Any]] | None,
) -> tuple[float, float, float]:
    """Agrège les contributions des sommes de participation/intéressement (numéraire).

    Régime social/fiscal (Code du travail art. L3325-1 ; BOSS) : sommes exonérées
    de cotisations sociales, soumises à CSG/CRDS 9,7 % (6,8 % déductible + 2,9 %
    non déductible). La **part numéraire** est imposable à l'IR ; la part placée
    sur un plan d'épargne salariale (PEE) est exonérée d'IR.

    Chaque entrée : {brut, csg_deductible, csg_non_deductible, csg_total,
    acompte, part_pee}. Retourne (imposable, net_a_payer, net_social) :
    - imposable  = Σ (brut_numéraire − CSG déductible)
    - net_a_payer = Σ (brut − CSG totale − acompte déjà versé)  [part numéraire]
    - net_social  = Σ (brut − CSG totale)                        [part numéraire]
    """
    imposable = 0.0
    net = 0.0
    net_social = 0.0
    for p in participations or []:
        brut = _get_safe_float(p.get("brut"))
        part_pee = _get_safe_float(p.get("part_pee"))
        brut_numeraire = max(0.0, brut - part_pee)
        csg_ded = _get_safe_float(p.get("csg_deductible"))
        csg_total = _get_safe_float(
            p.get("csg_total"),
            csg_ded + _get_safe_float(p.get("csg_non_deductible")),
        )
        acompte = _get_safe_float(p.get("acompte"))
        # CSG déductible imputée au prorata de la part numéraire imposable.
        csg_ded_numeraire = csg_ded * (brut_numeraire / brut) if brut > 0 else 0.0
        csg_total_numeraire = csg_total * (brut_numeraire / brut) if brut > 0 else 0.0
        imposable += brut_numeraire - csg_ded_numeraire
        net_participation = brut_numeraire - csg_total_numeraire
        net += net_participation - acompte
        # Net social : part numéraire nette de CSG (comme le net à payer) + la
        # CSG/CRDS totale attribuable à la part PEE. La part PEE elle-même
        # (placée, non perçue ce mois-ci) ne contribue pas en brut au net
        # social, mais la CSG qui la grève reste une charge sociale déclarée
        # au titre du mois (cf. DSN salarié 146 mai 2026, S21.G00.58 type 03 :
        # participation 100 % PEE, CSG totale 517,16 €, contribution MNS
        # exactement 517,16 €, pas 0 € ni le brut intégral).
        csg_total_pee = csg_total - csg_total_numeraire
        net_social += net_participation + csg_total_pee
    return round(imposable, 2), round(net, 2), round(net_social, 2)


# Dans le fichier moteur_paie/calcul_net.py

# Dans le fichier moteur_paie/calcul_net.py


def _get_part_patronale_mutuelle(contexte: ContextePaie) -> float:
    """Part patronale mutuelle réintégrée au NET IMPOSABLE (avantage taxable).

    Utilisée UNIQUEMENT par `_calculer_net_imposable` (pas par le MNS), au travers
    de `_part_patronale_mutuelle_du_bulletin` qui la borne aux lignes calculées.

    La part patronale des frais de santé n'est jamais déductible (CGI art. 83,
    1° quater) : elle entre toujours dans le net imposable. L'ancien drapeau
    `part_patronale_reintegree_impot=False` copiait une erreur du cabinet
    (audit, R-017) ; il est ignoré."""
    mutuelle_spec = contexte.contrat.get("specificites_paie", {}).get("mutuelle", {})
    part_patronale_mutuelle = 0.0
    if not mutuelle_spec.get("adhesion"):
        return part_patronale_mutuelle

    mutuelle_type_ids = mutuelle_spec.get("mutuelle_type_ids", [])
    if mutuelle_type_ids:
        for mutuelle in mutuelles_du_salarie(contexte, mutuelle_type_ids):
            if mutuelle.get("part_patronale_soumise_a_csg", True):
                part_patronale_mutuelle += _get_safe_float(mutuelle.get("montant_patronal"))

    for ligne in mutuelle_spec.get("lignes_specifiques", []):
        if ligne.get("part_patronale_soumise_a_csg", True):
            part_patronale_mutuelle += _get_safe_float(ligne.get("montant_patronal"))

    if (
        not mutuelle_type_ids
        and not mutuelle_spec.get("lignes_specifiques")
        and mutuelle_spec.get("montant_patronal") is not None
        and mutuelle_spec.get("part_patronale_soumise_a_csg", True)
    ):
        part_patronale_mutuelle += _get_safe_float(mutuelle_spec.get("montant_patronal"))

    return round(part_patronale_mutuelle, 2)


def _part_patronale_mutuelle_du_bulletin(
    contexte: ContextePaie, lignes_cotisations: List[Dict[str, Any]]
) -> float:
    """Part patronale de mutuelle réintégrée au net imposable, bornée à ce que
    le bulletin calcule vraiment.

    La fiche dit quelles parts patronales se réintègrent (drapeaux de
    `_get_part_patronale_mutuelle`) ; les lignes calculées disent si elles
    existent. Sans ligne de mutuelle sur le bulletin — stagiaire sous la
    franchise, dont `calculer_cotisations` sort avant la mutuelle —, rien à
    réintégrer : 600 € de gratification n'ont pas à devenir 617,62 € imposables.
    Un salarié dont le bulletin porte sa mutuelle garde la valeur de la fiche.
    Une régularisation saisie à la main s'ajoute à ce plafond : elle corrige
    ce que le bulletin a vraiment versé. Une ligne corrigée à la main réintègre
    son écart de la même façon."""
    mutuelle = [ligne for ligne in lignes_cotisations if ligne.get("coti_id") == "mutuelle"]

    def _calculee(ligne: Dict[str, Any]) -> float:
        valeur = ligne.get("valeur_calculee")
        if isinstance(valeur, dict):
            return _get_safe_float(valeur.get("montant_patronal"))
        return _get_safe_float(ligne.get("montant_patronal"))

    calculee = round(sum(_calculee(ligne) for ligne in mutuelle if not ligne.get("regularisation")), 2)
    regularisee = round(
        sum(_get_safe_float(ligne.get("montant_patronal")) for ligne in mutuelle if ligne.get("regularisation")),
        2,
    )
    corrigee = round(
        sum(
            _get_safe_float(ligne.get("montant_patronal")) - _calculee(ligne)
            for ligne in mutuelle
            if isinstance(ligne.get("valeur_calculee"), dict)
        ),
        2,
    )
    fiche = _get_part_patronale_mutuelle(contexte)
    reintegree = min(fiche, calculee) if calculee > 0 else 0.0
    if (regularisee or corrigee) and fiche > 0:
        reintegree += regularisee + corrigee
    return round(max(0.0, reintegree), 2)


def _get_part_salariale_mutuelle_non_deductible(contexte: ContextePaie) -> float:
    """Part SALARIALE de mutuelle qui ne réduit PAS le net imposable.

    CGI art. 83, 1° quater (BOI-RSA-BASE-30-10-20, § 200 et 230, ouvert le
    09/11/2026) : les cotisations à la charge du salarié sont déductibles, sous
    plafond, s'il est affilié à titre obligatoire. L'exclusion des frais de
    santé ne vise que la part patronale. Le critère est donc le caractère
    obligatoire, pas l'absence de part patronale.

    Le drapeau est porté par le type de mutuelle
    (`part_salariale_deductible_impot`, défaut True). Il n'est posé que sur les
    compléments « Famille » facultatifs (`part_salariale_obligatoire=False`),
    seul cas où l'écart avec un bulletin réel du cabinet a été constaté et
    chiffré (salarié 146, juillet 2026 : imposable 2 570,73 € au lieu de
    2 668,88 €, PAS inférieur de 4,22 €). Une mutuelle obligatoire sans part
    patronale reste déductible : contrôlé sur 145 bulletins repris de Comitech,
    MAJI et Zone 404 (janvier-septembre 2026), aucun écart de net imposable
    n'égale le montant de la mutuelle, le cabinet la déduit donc aussi.

    N'affecte que le net imposable — ni les cotisations, ni la CSG. Le
    montant net social, lui, retire toutes les cotisations salariales de
    santé, options comprises (BOSS, « Montant net social », II.A.2).
    """
    mutuelle_spec = contexte.contrat.get("specificites_paie", {}).get("mutuelle", {})
    if not mutuelle_spec.get("adhesion"):
        return 0.0

    part_non_deductible = 0.0
    mutuelle_type_ids = mutuelle_spec.get("mutuelle_type_ids", [])
    if mutuelle_type_ids:
        for mutuelle in mutuelles_du_salarie(contexte, mutuelle_type_ids):
            if not mutuelle.get("part_salariale_deductible_impot", True):
                part_non_deductible += _get_safe_float(mutuelle.get("montant_salarial"))

    for ligne in mutuelle_spec.get("lignes_specifiques", []):
        if not ligne.get("part_salariale_deductible_impot", True):
            part_non_deductible += _get_safe_float(ligne.get("montant_salarial"))

    return round(part_non_deductible, 2)


def _part_salariale_mutuelle_non_deductible_du_bulletin(
    contexte: ContextePaie, lignes_cotisations: List[Dict[str, Any]]
) -> float:
    """Part salariale non déductible, bornée à ce que le bulletin retient vraiment.

    La fiche dit quelles parts ne se déduisent pas ; les lignes disent si elles
    existent ce mois-ci. Sans ligne de mutuelle (suspension non indemnisée en
    métallurgie, stagiaire sous la franchise), rien à réintégrer — comme
    `_part_patronale_mutuelle_du_bulletin`."""
    fiche = _get_part_salariale_mutuelle_non_deductible(contexte)
    if fiche <= 0:
        return 0.0
    retenue = round(
        sum(
            _get_safe_float(ligne.get("montant_salarial"))
            for ligne in lignes_cotisations or []
            if ligne.get("coti_id") == "mutuelle"
        ),
        2,
    )
    return round(min(fiche, max(0.0, retenue)), 2)


def _csg_des_primes_imposables(
    primes_soumises_impot: List[Dict[str, Any]] | None,
) -> tuple[float, float]:
    """(CSG déductible, CSG/CRDS totale) portées par des primes hors brut.

    Une prime de partage de la valeur qui n'est pas exonérée de tout (50
    salariés et plus, ou 3 Smic) reste hors cotisations mais porte CSG/CRDS
    (cf. `engine.ppv`) : la prime dit ce qu'elle doit, le net imposable en
    retire la part déductible, le net à payer et le net social la totalité.
    """
    deductible = 0.0
    totale = 0.0
    for prime in primes_soumises_impot or []:
        ded = _get_safe_float(prime.get("csg_deductible"))
        deductible += ded
        totale += ded + _get_safe_float(prime.get("csg_non_deductible"))
    return deductible, totale


def _mois_de_paie(contexte: ContextePaie) -> Optional[date]:
    """Premier jour du mois du bulletin, posé par les run_* (`year`, `month`).

    Sans mois, celui de la fin de période ; sans rien, None (période inconnue).
    """
    annee = getattr(contexte, "year", None)
    mois = getattr(contexte, "month", None)
    if annee and mois:
        return date(int(annee), int(mois), 1)
    fin = getattr(contexte, "date_fin_periode", None)
    if isinstance(fin, date):
        return date(fin.year, fin.month, 1)
    if annee:
        return date(int(annee), 1, 1)
    return None


def calculer_montant_net_social(
    contexte: ContextePaie,
    salaire_brut: float,
    total_cotisations_salariales: float,
    primes_non_soumises: List[Dict[str, Any]],
    participations: List[Dict[str, Any]] | None = None,
    primes_soumises_impot: List[Dict[str, Any]] | None = None,
    lignes_cotisations: List[Dict[str, Any]] | None = None,
) -> float:
    """
    Montant net social (BOSS, arrêté 31/01/2023 modifié — en vigueur 07/2023).

    MNS = brut
        + primes non soumises (compléments de rémunération net-only)
        + primes non soumises à cotisations mais imposables (revenus de
          remplacement versés par l'employeur : IJSS subrogées, PPV imposable,
          remboursement de prévoyance non cotisé mais imposable…)
        − cotisations sociales obligatoires salariales (CSG/CRDS incluses)
        (toutes les cotisations salariales de santé se retirent, options
          individuelles « Famille » comprises : BOSS, II.A.2 ; Martine les
          rajoutait du 28/09 au 02/11/2026 pour suivre l'ancien logiciel)

    Justification : l'arrêté du 31 janvier 2023 définit le montant net social
    comme l'ensemble des sommes versées au salarié (rémunérations, primes,
    avantages ET revenus de remplacement complémentaires versés par
    l'employeur) diminuées des seules cotisations et contributions sociales
    obligatoires. Une prime « non soumise à cotisations mais soumise à l'impôt »
    est une somme effectivement versée au salarié — elle fait donc partie du
    MNS au même titre qu'une prime non soumise classique. Elle était jusqu'ici
    ajoutée au net imposable et au net à payer mais omise du MNS, ce qui
    laissait le MNS inférieur au net à payer avant impôt dès qu'un tel élément
    existait (ex. « NPRV Remboursement prévoyance » net-only imposable, IJSS
    subrogées imposables). Vérifié sur salarié 014 (Lewis, mai 2026) : le MNS réel
    Cegid inclut bien le remboursement de prévoyance imposable net-only.

    + parts patronales santé, prévoyance et retraite supplémentaire des lignes
      de cotisation, SEULEMENT pour un mois de paie à partir de janvier 2027
      (`protection_sociale.DEBUT_PARTS_PATRONALES_DANS_LE_NET_SOCIAL`). En
      2026, le BOSS les exclut (« ne doivent pas être prises en compte ») ; sa
      mise à jour du 02/10/2026 les fait entrer pour les revenus dus à compter
      du 01/01/2027 (décret n° 2026-1129 du 02/12/2026). Du 01/11 au 04/11/2026, Martine
      les ajoutait sans condition de date (commit 697daa44) : faux en 2026.

    Hors PAS et remboursements de frais professionnels : une ligne marquée
    `frais_professionnels` (note de frais du module, indemnité forfaitaire)
    est versée au net à payer mais n'entre pas dans le MNS (BOSS, Montant net
    social, II, A, 1 : « Les remboursements de frais professionnels (au réel ou
    forfaitaires) dans la limite de chacun de leurs plafonds d'exonération »).
    """
    # Seuls les compléments de rémunération (montant positif) entrent dans le
    # MNS. Une « prime non soumise » négative est une retenue (prêt, acompte) :
    # le MNS compte les revenus « même en cas de saisies sur salaire » (BOSS,
    # Montant net social, II.A.1), une retenue ne le réduit pas. Le net à payer
    # garde la retenue (`_calculer_net_a_payer`).
    total_primes_non_soumises = sum(
        _get_safe_float(p.get("montant"))
        for p in primes_non_soumises
        if not est_un_frais_professionnel(p) and _get_safe_float(p.get("montant")) > 0
    )
    total_primes_soumises_impot = sum(
        _get_safe_float(p.get("montant")) for p in (primes_soumises_impot or [])
    ) - _csg_des_primes_imposables(primes_soumises_impot)[1]
    _, _, net_social_participation = _participation_aggregats(participations)
    part_sante = part_prevoyance = 0.0
    if parts_patronales_dans_le_net_social(_mois_de_paie(contexte)):
        part_sante, part_prevoyance = parts_patronales_protection_sociale(lignes_cotisations or [])
    mns = (
        _get_safe_float(salaire_brut)
        + part_sante
        + part_prevoyance
        + total_primes_non_soumises
        + total_primes_soumises_impot
        - _get_safe_float(total_cotisations_salariales)
        + net_social_participation
    )
    return round(mns, 2)


def _cumul_hs_exonerees_ir_debut_mois(contexte: ContextePaie) -> float:
    """Cumul NET des HS/HC déjà exonérées d'IR depuis le 1ᵉʳ janvier de l'année
    civile en cours, AVANT le mois traité (art. 81 quater CGI, plafond annuel
    7 500 €). Reset explicite au mois de janvier UNIQUEMENT pour ce compteur —
    ne touche pas aux autres cumuls (`brut_total`, `net_imposable`, etc.) qui
    ont des logiques de fenêtre différentes et volontaires (cf.
    `mettre_a_jour_cumuls`).
    """
    mois = getattr(contexte, "month", None)
    if mois == 1:
        return 0.0
    cumuls_racine = getattr(contexte, "cumuls", None) or {}
    if not isinstance(cumuls_racine, dict):
        return 0.0
    cumuls = cumuls_racine.get("cumuls") or {}
    if not isinstance(cumuls, dict):
        return 0.0
    # Le compteur se lit en net de la seule CSG déductible (R-361). Les cumuls
    # écrits avant cette règle, ou repris du cabinet, gardent un compteur à
    # 9,7 % sous-évalué ; le cumul de la ligne imprimée est déjà à 6,8 %.
    try:
        return max(
            float(cumuls.get("hs_exonerees_ir_cumul", 0.0) or 0.0),
            float(cumuls.get("montant_net_hs_exonerees_cumul", 0.0) or 0.0),
        )
    except (TypeError, ValueError):
        return 0.0


def _calculer_net_imposable(
    contexte: ContextePaie,
    salaire_brut: float,
    total_cotisations_salariales: float,
    lignes_cotisations: List[Dict[str, Any]],
    remuneration_heures_supp: float,  # <-- NOUVEAU: On passe le montant des HS
    primes_soumises_impot: List[
        Dict[str, Any]
    ] = None,  # <-- NOUVEAU: Primes soumises à l'impôt (ex: PPV si effectif >= 50)
    participations: List[Dict[str, Any]] | None = None,
) -> tuple[float, float]:
    if primes_soumises_impot is None:
        primes_soumises_impot = []

    montant_csg_non_deductible = 0.0
    montant_csg_sur_hs = 0.0
    for ligne in lignes_cotisations:
        # Les lignes CSG de participation et de PPV sont traitées à part (elles
        # ne s'appliquent pas au brut de salaire) : ne pas les réintégrer ici.
        if ligne.get("is_participation") or ligne.get("is_ppv"):
            continue
        libelle = ligne.get("libelle", "").lower()
        # CSG/CRDS assise sur les heures supplémentaires : traitée à part, plus
        # bas, avec la défiscalisation des HS.
        if "sur hs" in libelle:
            montant_csg_sur_hs += _get_safe_float(ligne.get("montant_salarial"))
        elif "csg/crds" in libelle and "non déductible" in libelle:
            montant_csg_non_deductible += _get_safe_float(ligne.get("montant_salarial"))

    part_patronale_mutuelle = _part_patronale_mutuelle_du_bulletin(
        contexte, lignes_cotisations
    )
    part_salariale_mutuelle_non_deductible = (
        _part_salariale_mutuelle_non_deductible_du_bulletin(contexte, lignes_cotisations)
    )

    salaire_brut_safe = _get_safe_float(salaire_brut)
    total_cotisations_safe = _get_safe_float(total_cotisations_salariales)

    # --- Défiscalisation des heures supplémentaires (art. 81 quater CGI) ---
    # La part exonérée est le brut des HS moins la seule CSG déductible (6,8 %
    # sur 98,25 % : net-entreprises, fiche 2066, relevée par Legisocial, R-361).
    # La CSG non déductible et la CRDS des HS, qui ne diminuent pas un revenu
    # imposable, sont réintégrées. Sous le plafond de 7 500 €, le net imposable
    # ne bouge pas ; le compteur du plafond et le mois où il est atteint, si.
    brut_hs = _get_safe_float(remuneration_heures_supp)
    hs_defiscalisees_theorique = montant_net_hs_exonerees(
        contexte, lignes_cotisations, remuneration_heures_supp
    )
    if hs_defiscalisees_theorique > 0:
        csg_deductible_hs = brut_hs - hs_defiscalisees_theorique
        csg_non_deductible_hs = max(0.0, montant_csg_sur_hs - csg_deductible_hs)
    else:
        # Taux de CSG déductible introuvable : la CSG entière, faute de mieux.
        hs_defiscalisees_theorique = max(0.0, brut_hs - montant_csg_sur_hs)
        csg_non_deductible_hs = 0.0

    # --- Formule standard du net imposable "brut" ---
    net_imposable_avant_defiscalisation = (
        (salaire_brut_safe - total_cotisations_safe)
        + montant_csg_non_deductible
        + csg_non_deductible_hs
        + part_patronale_mutuelle
        + part_salariale_mutuelle_non_deductible
    )

    # --- Plafond ANNUEL d'exonération (art. 81 quater CGI, 7 500 € net/an,
    # cf. legal_constants.PLAFOND_EXONERATION_IR_HS_ANNUEL_NET) : le montant
    # exonéré ce mois-ci est plafonné au solde restant sur l'année civile.
    # Au-delà, le surplus redevient imposable (pas de défiscalisation IR sur
    # ce surplus, la réduction de cotisations salariales à 11,31% n'est PAS
    # concernée — mécanisme distinct, cf. calcul_cotisations.py).
    cumul_avant_ce_mois = _cumul_hs_exonerees_ir_debut_mois(contexte)
    solde_plafond_restant = max(
        0.0, lc.PLAFOND_EXONERATION_IR_HS_ANNUEL_NET - cumul_avant_ce_mois
    )
    hs_defiscalisees = min(hs_defiscalisees_theorique, solde_plafond_restant)
    net_imposable_apres_hs = net_imposable_avant_defiscalisation - hs_defiscalisees

    # --- NOUVEAU : Ajout des primes soumises à l'impôt (ex: PPV si effectif >= 50) ---
    montant_primes_soumises_impot = 0.0
    for prime in primes_soumises_impot:
        montant_prime = _get_safe_float(prime.get("montant"))
        montant_primes_soumises_impot += montant_prime
    # CSG déductible d'une PPV soumise à CSG/CRDS : hors de l'imposable.
    montant_primes_soumises_impot -= _csg_des_primes_imposables(primes_soumises_impot)[0]

    # --- Participation / intéressement (part numéraire imposable IR) ---
    imposable_participation, _, _ = _participation_aggregats(participations)

    # Indemnités de rupture : le brut porte leur part soumise aux cotisations, le
    # net imposable leur part imposable (CGI 80 duodecies, BOSS « Indemnités de
    # rupture » § 50, 60, 940) ; les cotisations et la CSG déductible de la part
    # soumise restent déduites (BOFIP BOI-RSA-BASE-30-30, § 100).
    from app.modules.payroll.engine.regime_indemnites_rupture import ecart_imposable_et_soumis

    ecart_rupture = ecart_imposable_et_soumis(getattr(contexte, "exit_indemnities", None))

    net_imposable_final = (
        net_imposable_apres_hs
        + montant_primes_soumises_impot
        + imposable_participation
        + ecart_rupture
    )

    # Le bloc de debug détaillé
    log_payroll_debug(logger, '\n--- Calcul du Net Imposable ---')
    log_payroll_debug(logger, f'\t  Net Social (Net à payer av. impôt) : {salaire_brut_safe - total_cotisations_safe:10.2f} €')
    log_payroll_debug(logger, f'\t+ CSG/CRDS non déductible          : {montant_csg_non_deductible:10.2f} €')
    log_payroll_debug(logger, f'\t+ Part Patronale Mutuelle          : {part_patronale_mutuelle:10.2f} €')
    if part_salariale_mutuelle_non_deductible:
        log_payroll_debug(logger, f'\t+ Part salariale mutuelle non déd. : {part_salariale_mutuelle_non_deductible:10.2f} €')
    log_payroll_debug(logger, '\t--------------------------------------------')
    log_payroll_debug(logger, f'\t= Imposable avant défiscalisation  : {net_imposable_avant_defiscalisation:10.2f} €')
    log_payroll_debug(logger, f'\t- Exonération Heures Supp. (net)   : {hs_defiscalisees:10.2f} € (théorique {hs_defiscalisees_theorique:10.2f} €, plafond annuel restant {solde_plafond_restant:10.2f} €, cumul avant ce mois {cumul_avant_ce_mois:10.2f} €)')
    if montant_primes_soumises_impot > 0:
        log_payroll_debug(logger, f"\t+ Primes soumises à l'impôt        : {montant_primes_soumises_impot:10.2f} €")
    if imposable_participation:
        log_payroll_debug(logger, f"\t+ Participation (num. imposable)   : {imposable_participation:10.2f} €")
    log_payroll_debug(logger, '\t--------------------------------------------')
    log_payroll_debug(logger, f'\t= NET IMPOSABLE                    : {round(net_imposable_final, 2):10.2f} €')
    log_payroll_debug(logger, '---------------------------------\n')

    return round(net_imposable_final, 2), round(hs_defiscalisees, 2)


def _taux_csg_deductible_bareme(contexte: ContextePaie) -> float:
    """Taux de CSG déductible du catalogue, quelle que soit sa forme."""
    for coti_id in ("csg", "csg_deductible"):
        coti = contexte.get_cotisation_by_id(coti_id) or {}
        salarial = coti.get("salarial")
        if isinstance(salarial, dict):
            taux = _get_safe_float(salarial.get("deductible"))
        else:
            taux = _get_safe_float(salarial)
        if taux > 0:
            return taux
    return 0.0


def montant_net_hs_exonerees(
    contexte: ContextePaie,
    lignes_cotisations: List[Dict[str, Any]],
    remuneration_heures_supp: float,
) -> float:
    """Montant net des heures supplémentaires exonérées, ligne du bulletin.

    Le modèle de bulletin clarifié impose cette ligne sous le bloc impôt : c'est
    le montant que le salarié reporte sur sa déclaration, et qui entre dans son
    revenu fiscal de référence.

        montant = rémunération brute des HS − CSG **déductible** afférente

    La CSG non déductible et la CRDS n'en sont pas retranchées : par
    construction, elles ne diminuent pas un revenu imposable. Vérifié sur les
    bulletins du cabinet de Colorplast, janvier à juillet 2026 — la formule
    tombe juste sur les 27 bulletins, celle qui retrancherait les 9,7 % entiers
    sur aucun.

    C'est aussi la part que `_calculer_net_imposable` retranche et que compte le
    plafond annuel de 7 500 € (art. 81 quater CGI, R-361). Le plafond n'est pas
    appliqué à cette ligne : il écrête la somme retranchée du net imposable.
    """
    brut_hs = _get_safe_float(remuneration_heures_supp)
    if brut_hs <= 0:
        return 0.0

    # Le taux se lit d'abord sur la ligne de CSG déductible du bulletin : c'est
    # celui que le calcul a réellement appliqué, quelle que soit la forme du
    # barème. Repli sur le catalogue, qui porte aujourd'hui une entrée unique
    # `csg` avec `salarial.deductible` (et, historiquement, une entrée
    # `csg_deductible` dont `salarial` est un nombre).
    taux_csg_deductible = 0.0
    base_csg_hs = 0.0
    for ligne in lignes_cotisations:
        if ligne.get("is_participation") or ligne.get("is_ppv"):
            continue
        libelle = str(ligne.get("libelle", "")).lower()
        if "sur hs" in libelle:
            base_csg_hs += _get_safe_float(ligne.get("base"))
        elif "csg" in libelle and "déductible" in libelle and "non déductible" not in libelle:
            taux_csg_deductible = taux_csg_deductible or _get_safe_float(
                ligne.get("taux_salarial")
            )
    if taux_csg_deductible <= 0:
        taux_csg_deductible = _taux_csg_deductible_bareme(contexte)
    if taux_csg_deductible <= 0:
        logger.warning(
            "Taux de CSG déductible introuvable : le montant net des heures "
            "supplémentaires exonérées n'est pas calculé."
        )
        return 0.0
    if base_csg_hs <= 0:
        # Heures sup saisies à la main, sans ligne de CSG dédiée : on retient la
        # rémunération des HS abattue des frais professionnels, comme l'assiette
        # qu'aurait portée la ligne (même 0,9825 que `calcul_cotisations`).
        base_csg_hs = brut_hs * 0.9825

    return round(max(0.0, brut_hs - taux_csg_deductible * base_csg_hs), 2)


def _base_pas_du_mois(contexte: ContextePaie, net_imposable_mois: float) -> float:
    """Base mensuelle du prélèvement à la source.

    Cas général : la base PAS = net imposable du mois.

    Apprenti et stagiaire : la rémunération (la gratification) est exonérée
    d'impôt jusqu'au SMIC annuel (CGI art. 81 bis), somme des SMIC mensuels
    de l'année (`_smic_annuel_de_l_exoneration`).
    On ne rabote QUE la base PAS (le net imposable affiché/déclaré DSN reste
    inchangé : net-entreprises, fiche 1891, la rémunération nette fiscale garde
    la part exonérée, déclarée à part). L'exonération étant annuelle, on raisonne
    en cumul : la base imposable du mois est la fraction du cumul annuel
    dépassant le plafond.
    Conséquence connue : un « saut » de PAS le mois où le cumul franchit le
    SMIC annuel (comportement correct sur l'année).
    """
    net_imposable_mois = _get_safe_float(net_imposable_mois)
    if net_imposable_mois < 0:
        # Un net imposable négatif ne donne lieu à aucun prélèvement : assiette
        # et montant du PAS à zéro, le net fiscal se déclare signé (fiche
        # DSN-info n° 1810 ; CT DSN 2026.1, 50.009 et 50.013 jamais négatifs).
        # Le moteur rendait l'impôt au salarié (audit du 03/11/2026, D 4a).
        return 0.0

    exo = contexte_exoneration_apprenti(contexte)
    if exo is not None:
        exoneration_ir = exo.get("exoneration_ir") or {}
    else:
        exoneration_ir = exoneration_ir_stage(contexte) or {}
    if not exoneration_ir.get("actif"):
        abattement = _abattement_contrat_court(contexte)
        if abattement:
            return round(max(0.0, net_imposable_mois - abattement), 2)
        return net_imposable_mois

    pct_annuel = _get_safe_float(exoneration_ir.get("plafond_annuel_pct_smic"))
    if pct_annuel <= 0:
        return net_imposable_mois

    plafond_ir_annuel = _smic_annuel_de_l_exoneration(contexte) * pct_annuel

    # Le plafond d'exonération court sur l'ANNÉE CIVILE. En janvier,
    # le générateur lit décembre N-1 et `net_imposable` n'est pas remis à zéro à
    # l'écriture : sans cette garde, l'apprenti arriverait en janvier avec le
    # cumul de l'année précédente et serait imposé dès le premier euro.
    cumuls = (
        {}
        if getattr(contexte, "month", None) == 1
        else (contexte.cumuls_annee_precedente if isinstance(contexte.cumuls, dict) else {})
    )
    net_imposable_cumule_avant = _get_safe_float(cumuls.get("net_imposable"))
    net_imposable_cumule_avec = net_imposable_cumule_avant + net_imposable_mois

    base_pas_cumulee_avant = max(0.0, net_imposable_cumule_avant - plafond_ir_annuel)
    base_pas_cumulee_avec = max(0.0, net_imposable_cumule_avec - plafond_ir_annuel)
    base_pas_mois = base_pas_cumulee_avec - base_pas_cumulee_avant
    return round(max(0.0, base_pas_mois), 2)


def _smic_annuel_de_l_exoneration(contexte: ContextePaie) -> float:
    """Montant annuel du SMIC, limite d'exonération des apprentis et stagiaires.

    BOI-RSA-CHAMP-20-50-50 § 400, remarque 2 : quand le SMIC varie en cours
    d'année, la somme des SMIC mensuels bruts de chaque mois, arrondie à l'euro
    le plus proche (22 215 € pour 2026 : 5 × 1 823,03 + 6 × 1 867,02 +
    1 897,35 ; net-entreprises, 02/12/2026). Avant : le SMIC du mois × 12.

    Un mois ne dépend que de ce qui est connu à ce mois : limite du mois M =
    SMIC mensuels des mois 1 à M + SMIC du mois M × (12 − M)
    (`smic_annuel_connu_au_mois`). Novembre recalculé après la pose du palier
    de décembre ne bouge pas ; décembre donne la somme des douze mois.
    """
    fin = getattr(contexte, "date_fin_periode", None)
    if isinstance(fin, date):
        annee, mois = fin.year, fin.month
    else:
        annee, mois = getattr(contexte, "year", None), getattr(contexte, "month", None) or 12
    if annee:
        annuel = smic_annuel_connu_au_mois(
            getattr(contexte, "baremes", None) or {}, int(annee), int(mois)
        )
        if annuel > 0:
            return annuel
    return contexte.smic_mensuel * 12


def _la_grille_s_applique(contexte: ContextePaie) -> bool:
    """Aucun taux personnalisé valable : le mois se calcule à la grille par défaut."""
    bloc_pas = contexte.contrat.get("specificites_paie", {}).get(
        "prelevement_a_la_source", {}
    )
    return (
        taux_detenu(bloc_pas) is None
        or est_taux_bareme(bloc_pas.get("type_taux"))
        or taux_personnalise_perime(bloc_pas, _periode_de_paie(contexte))
    )


def _date_de_contrat(valeur: Any) -> Optional[date]:
    try:
        return date.fromisoformat(str(valeur)[:10])
    except (TypeError, ValueError):
        return None


CODE_ABATTEMENT_A_METTRE_A_JOUR = "pas_abattement_contrat_court_a_mettre_a_jour"


def _smic_revalorise_depuis(
    contexte: ContextePaie, fin_periode: date, depuis: date
) -> date | None:
    """La date d'un palier du Smic en vigueur à la paie et postérieur à `depuis`, ou None.

    L'abattement est la moitié du Smic net : un Smic revalorisé après le dernier
    montant connu annonce un nouveau montant (01/12/2026 : 766 € → 778 €).
    """
    baremes = getattr(contexte, "baremes", None)
    if not isinstance(baremes, dict):
        return None
    paliers = [
        debut
        for debut, _m in paliers_du_smic({"smic": baremes.get("smic") or {}})
        if depuis < debut <= fin_periode
    ]
    return max(paliers) if paliers else None


CODE_TAUX_PAS_PERIME = "pas_taux_perime_grille"


def _signaler_taux_pas_perime(contexte: ContextePaie, taux_de_la_grille: float) -> None:
    """Le dernier taux de la DGFiP a plus de deux mois : la grille a servi, on le dit.

    Le net change sans geste de personne le mois où le taux se périme : sans cette
    alerte, rien ne le disait sur le bulletin (01/01/2027).
    """
    bloc = contexte.contrat.get("specificites_paie", {}).get("prelevement_a_la_source", {})
    alertes = getattr(contexte, "alertes_baremes", None)
    if (
        not isinstance(alertes, list)
        or not taux_personnalise_perime(bloc, _periode_de_paie(contexte))
        or any(a.get("code") == CODE_TAUX_PAS_PERIME for a in alertes)
    ):
        return
    annee, mois = str(bloc["periode"]).split("-")
    ancien, grille = (
        f"{_get_safe_float(t):g}".replace(".", ",") for t in (bloc.get("taux"), taux_de_la_grille)
    )
    alertes.append(
        {
            "code": CODE_TAUX_PAS_PERIME,
            "critique": False,
            "severity": "warning",
            "message": (
                f"Impôt à la source : le dernier taux reçu de la DGFiP ({ancien} %) date de "
                f"{mois}/{annee}, plus de deux mois. La grille par défaut s'applique ({grille} %). "
                "Déposez le dernier compte rendu de la DGFiP, puis recalculez."
            ),
        }
    )


def _signaler_abattement_a_mettre_a_jour(contexte: ContextePaie, message: str) -> None:
    alertes = getattr(contexte, "alertes_baremes", None)
    if not isinstance(alertes, list) or any(
        a.get("code") == CODE_ABATTEMENT_A_METTRE_A_JOUR for a in alertes
    ):
        return
    alertes.append(
        {
            "code": CODE_ABATTEMENT_A_METTRE_A_JOUR,
            "critique": False,
            "severity": "warning",
            "message": message,
        }
    )


def _montant_de_l_abattement(contexte: ContextePaie, fin_periode: date) -> float:
    """Le montant en vigueur à la paie, le dernier connu pour une année à venir (signalé).

    Aussi signalé, sans bloquer : un Smic revalorisé après le dernier montant
    connu (le montant suit le Smic, il est sans doute périmé).
    """
    montant = 0.0
    debut_du_montant = None
    for debut, valeur in lc.ABATTEMENT_PAS_CONTRATS_COURTS:
        if fin_periode >= debut:
            montant, debut_du_montant = valeur, debut
    derniere_annee = lc.ABATTEMENT_PAS_CONTRATS_COURTS[-1][0].year
    if montant and fin_periode.year > derniere_annee:
        _signaler_abattement_a_mettre_a_jour(
            contexte,
            f"Abattement des contrats courts : montant {derniere_annee} "
            f"({montant:.0f} €) appliqué en {fin_periode.year}, à mettre à jour "
            "dès la parution du nouveau montant.",
        )
    elif montant and debut_du_montant is not None:
        revalorisation = _smic_revalorise_depuis(contexte, fin_periode, debut_du_montant)
        if revalorisation is not None:
            _signaler_abattement_a_mettre_a_jour(
                contexte,
                f"Abattement des contrats courts : {montant:.0f} € appliqué, alors que le "
                f"Smic a été revalorisé le {revalorisation:%d/%m/%Y} ; montant à mettre "
                "à jour dès sa parution.",
            )
    return montant


def _abattement_contrat_court(contexte: ContextePaie) -> float:
    """Abattement « contrats courts » du mois, 0 s'il ne s'applique pas.

    CGI 204 H, III-1-d ; BOI-IR-PAS-20-20-30-10 § 230 à 290 : CDD (quelle que soit
    sa nature, stage et contrat de professionnalisation compris) ou mission dont
    le terme initial n'excède pas deux mois, sans taux transmis, sur les mois
    civils concernés par les deux premiers mois du contrat.

    Le terme initial n'est pas sur la fiche, seule la fin actuelle : un contrat
    court renouvelé au-delà de deux mois n'est pas abattu (comportement
    d'avant) ; un terme imprécis non plus, sa durée minimale étant inconnue.
    """
    fin_periode = getattr(contexte, "date_fin_periode", None)
    if not isinstance(fin_periode, date):
        return 0.0
    if not (
        getattr(contexte, "is_cdd", False)
        or getattr(contexte, "is_interim", False)
        or getattr(contexte, "is_professionnalisation", False)
        or getattr(contexte, "is_stagiaire", False)
    ):
        return 0.0
    contrat = contexte.contrat.get("contrat") or {}
    debut = _date_de_contrat(contrat.get("date_debut_execution") or contrat.get("date_entree"))
    fin = _date_de_contrat(contrat.get("date_fin_contrat"))
    if debut is None or fin is None or not terme_de_deux_mois_au_plus(debut, fin):
        return 0.0
    # Mois civils des deux premiers mois : l'embauche, le suivant, et celui de
    # l'échéance quand le contrat y finit (§ 290, exemple 1).
    ecart = (fin_periode.year - debut.year) * 12 + fin_periode.month - debut.month
    if not 0 <= ecart <= 2 or not _la_grille_s_applique(contexte):
        return 0.0
    return _montant_de_l_abattement(contexte, fin_periode)


def _periode_de_paie(contexte: ContextePaie) -> Optional[str]:
    """La période de paie « AAAA-MM », pour juger la péremption du taux PAS."""
    fin = getattr(contexte, "date_fin_periode", None)
    if isinstance(fin, date):
        return f"{fin.year:04d}-{fin.month:02d}"
    return None


def taux_pas_du_mois(contexte: ContextePaie, base_pas: float) -> float:
    """Taux de prélèvement à la source réellement applicable ce mois-ci, en %.

    Deux cas relèvent de la grille par défaut, et pour la même raison : on ne
    détient pas de taux personnalisé.

    - aucun taux connu — un nouvel embauché avant le premier compte rendu métier.
      La loi impose alors la grille, pas l'absence de prélèvement : un taux
      inconnu n'est pas un taux nul ;
    - un taux de type barème (13 métropole, 23 et 33 outre-mer, et leurs
      variantes proratisées 17/27/37). Ce taux-là n'appartient pas au salarié :
      il se déduit de la rémunération du mois. Celui qu'une DSN nous transmet
      vaut pour le mois de cette DSN et pour lui seul ; le réappliquer tel quel
      le mois suivant figerait un barème qui doit suivre la paie.

    Un taux personnalisé transmis par la DGFiP est en revanche appliqué tel quel,
    y compris s'il vaut 0 % : c'est un taux, pas une absence de taux. Il se périme
    toutefois : passé deux mois sans nouvel envoi (sa période est antérieure de
    plus de `ANCIENNETE_TOLEREE_MOIS` mois à la paie), la DGFiP l'a probablement
    remplacé, et la grille reprend (CGI 1671 ; même seuil que l'écran des taux).
    Un taux saisi à la main, sans période transmise, n'a pas de date d'envoi :
    il n'est pas périmé.

    « Aucun taux connu » comprend le `taux: 0` qu'un formulaire pose par défaut,
    sans type, sans identifiant, sans période et case « personnalisé » décochée
    (`app.shared.pas_taux.taux_connu`, [B1]).
    """
    if _la_grille_s_applique(contexte):
        return taux_pas_neutre(grille_pas_du_mois(contexte), base_pas, _zone_pas(contexte))
    bloc_pas = contexte.contrat.get("specificites_paie", {}).get(
        "prelevement_a_la_source", {}
    )
    return _get_safe_float(taux_detenu(bloc_pas))


CODE_GRILLE_PAS_SANS_DATE = "pas_grille_sans_date_d_effet"


def grille_pas_du_mois(contexte: ContextePaie) -> list[dict[str, Any]]:
    """La grille de taux par défaut en vigueur à la paie (fin de la période).

    Le barème « pas » porte la grille courante (`baremes`) et, facultativement,
    un `historique` de grilles datées de leur entrée en vigueur (`date_debut`) :
    la plus récente qui précède la paie l'emporte. Les grilles changent au
    1er mai (BOI-BAREME-000037 : 1 620 € de base exonérée « à compter du 1er mai
    2025 », 1 635 € « à compter du 1er mai 2026 ») : sans date, un mois de
    janvier à avril 2026 recalculé prenait la grille de mai.

    Sans historique, ou avant son premier palier, la grille courante, comme
    avant. Une grille courante qui n'est celle d'aucun palier a été posée sans
    date : elle remplace le dernier palier (comportement d'avant pour les mois
    récents), avec une alerte.
    """
    baremes = getattr(contexte, "baremes", None) or {}
    courante = baremes.get("pas") or []
    fin = getattr(contexte, "date_fin_periode", None)
    paliers: list[tuple[date, list]] = []
    for palier in baremes.get("pas_historique") or []:
        debut = _date_de_contrat((palier or {}).get("date_debut"))
        grille = (palier or {}).get("baremes")
        if debut is not None and isinstance(grille, list) and grille:
            paliers.append((debut, grille))
    if not paliers or not isinstance(fin, date):
        return courante
    paliers.sort(key=lambda p: p[0])
    if courante and courante != paliers[-1][1]:
        alertes = getattr(contexte, "alertes_baremes", None)
        if isinstance(alertes, list) and not any(
            a.get("code") == CODE_GRILLE_PAS_SANS_DATE for a in alertes
        ):
            alertes.append(
                {
                    "code": CODE_GRILLE_PAS_SANS_DATE,
                    "critique": False,
                    "severity": "warning",
                    "message": (
                        "Prélèvement à la source : la grille de taux par défaut en vigueur "
                        "n'a pas de date d'effet dans l'historique du barème ; elle est "
                        f"appliquée depuis le {paliers[-1][0]:%d/%m/%Y}. À dater."
                    ),
                }
            )
        paliers[-1] = (paliers[-1][0], courante)
    applicables = [grille for debut, grille in paliers if debut <= fin]
    return applicables[-1] if applicables else courante


def _calculer_prelevement_a_la_source(
    contexte: ContextePaie, net_imposable: float
) -> float:
    # Base PAS éventuellement réduite (exonération IR apprenti) : le taux, quelle
    # que soit son origine, s'applique sur cette base-là.
    base_pas = _base_pas_du_mois(contexte, net_imposable)
    montant_pas = base_pas * (taux_pas_du_mois(contexte, base_pas) / 100.0)
    return round(montant_pas, 2)


def _zone_pas(contexte: ContextePaie) -> str:
    """Zone du barème PAS, déterminée par le département d'établissement.

    Le barème n'a que trois zones : métropole, Antilles-Réunion, Guyane-Mayotte.
    L'Alsace-Moselle n'en est pas une — c'est une particularité d'assurance
    maladie, sans effet sur l'impôt. La rattacher ici renvoyait une zone absente
    du barème, et le repli tombait alors sur la première de la liste, celle des
    Antilles.
    """
    identification = contexte.entreprise.get("identification") or {}
    adresse = identification.get("adresse") or {}
    return zone_du_code_postal(adresse.get("code_postal"))


def taux_pas_neutre(
    baremes_pas: List[Dict[str, Any]],
    net_imposable: float,
    zone: str = "metropole",
) -> float:
    """Taux de la grille par défaut, en pourcentage.

    Le barème scrapé stocke ses taux en fraction (0,075 pour 7,5 %) ; on rend un
    pourcentage, unité commune au taux individuel de la fiche salarié et au reste
    du moteur. Sans cette conversion, le prélèvement sortait cent fois trop faible.
    """
    if not baremes_pas or net_imposable <= 0:
        return 0.0
    zone_norm = zone.lower().replace("-", "_")
    selected = None
    for entry in baremes_pas:
        if not isinstance(entry, dict):
            continue
        z = str(entry.get("zone", "")).lower().replace("-", "_")
        if z == zone_norm or zone_norm in z or z in zone_norm:
            selected = entry
            break
    if selected is None and baremes_pas:
        selected = baremes_pas[0] if isinstance(baremes_pas[0], dict) else None
    if not selected:
        return 0.0
    tranches = selected.get("tranches") or []
    if not isinstance(tranches, list):
        return 0.0

    def _plafond_key(t: Dict[str, Any]) -> float:
        p = t.get("plafond")
        return float("inf") if p is None else float(p)

    tranches_sorted = sorted(tranches, key=_plafond_key)
    for tr in tranches_sorted:
        plafond = tr.get("plafond")
        # BOI-BAREME-000037 : « inférieure à 1 635 euros : 0 % ; supérieure ou
        # égale à 1 635 euros et inférieure à 1 698 euros : 0,5 % » — la borne
        # appartient à la tranche du dessus.
        if plafond is None or net_imposable < float(plafond):
            try:
                return round(float(tr.get("taux") or 0.0) * 100.0, 2)
            except (TypeError, ValueError):
                return 0.0
    if tranches_sorted:
        try:
            return round(float(tranches_sorted[-1].get("taux") or 0.0) * 100.0, 2)
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def deduction_titres_restaurant(contexte: ContextePaie) -> float:
    """La part salariale des titres-restaurant du mois, retirée du net à payer."""
    tr_spec = contexte.contrat.get("specificites_paie", {}).get("titres_restaurant", {})
    if not tr_spec.get("beneficie"):
        return 0.0
    part_salariale = _get_safe_float(tr_spec.get("valeur_faciale")) - _get_safe_float(
        tr_spec.get("part_patronale")
    )
    return part_salariale * _get_safe_float(tr_spec.get("nombre_par_mois"))


def _calculer_net_a_payer(
    net_social: float,
    montant_pas: float,
    contexte: ContextePaie,
    primes_non_soumises: List[Dict[str, Any]],
    montant_acompte: float = 0.0,
    primes_soumises_impot: List[Dict[str, Any]] = None,
    participations: List[Dict[str, Any]] | None = None,
    avantages_en_nature: float = 0.0,
) -> tuple[float, float, float]:
    if primes_soumises_impot is None:
        primes_soumises_impot = []

    log_payroll_debug(logger, '\n--- Calcul du Net À Payer ---')
    log_payroll_debug(logger, f'\t  Net Social (base de départ)      : {net_social:10.2f} €')
    log_payroll_debug(logger, f'\t- Impôt sur le revenu              : {montant_pas:10.2f} €')

    net_apres_impot = _get_safe_float(net_social) - _get_safe_float(montant_pas)
    log_payroll_debug(logger, '\t--------------------------------------------')
    log_payroll_debug(logger, f'\t= Net après impôt                  : {net_apres_impot:10.2f} €')

    # Initialisation du net à payer
    net_a_payer = net_apres_impot

    # Déduction des titres-restaurant
    deduction_tr = deduction_titres_restaurant(contexte)
    if deduction_tr:
        log_payroll_debug(logger, f'\t- Déduction Titres-Restaurant      : {deduction_tr:10.2f} €')
        net_a_payer -= deduction_tr

    # Ajout du remboursement transport
    transport_spec = contexte.contrat.get("specificites_paie", {}).get("transport", {})
    cout_total_abonnement = _get_safe_float(
        transport_spec.get("abonnement_mensuel_total", 0.0)
    )
    remboursement_transport = 0.0

    if cout_total_abonnement > 0:
        remboursement_transport = round(cout_total_abonnement * 0.5, 2)
        log_payroll_debug(logger, f'\t+ Remboursement Transport          : {remboursement_transport:10.2f} €')
        net_a_payer += remboursement_transport

    # L'indemnité trajet domicile-travail est désormais produite comme saisie
    # mensuelle par payroll_variables (règle transport_domicile_travail), afin
    # d'être visible et corrigeable dans Saisies > Primes, proratisée à
    # l'entrée/sortie et retirée en cas d'absence sur tout le mois.
    # La conserver ici la compterait deux fois. La variable reste renvoyée à 0
    # pour ne pas modifier le contrat de retour ni le gabarit du bulletin.
    indemnite_transport_fixe = 0.0

    # Ajout des primes non soumises aux cotisations ni à l'impôt
    montant_primes_non_soumises = 0.0
    for prime in primes_non_soumises:
        montant_prime = _get_safe_float(prime.get("montant"))
        montant_primes_non_soumises += montant_prime

    # Une entrée non soumise peut être négative (retenue nette : acompte déjà
    # versé, régularisation…) : on l'applique quel que soit le signe, de façon
    # cohérente avec le calcul du montant net social.
    if montant_primes_non_soumises:
        log_payroll_debug(logger, f'\t+ Primes non soumises              : {montant_primes_non_soumises:10.2f} €')
        net_a_payer += montant_primes_non_soumises

    # --- NOUVEAU : Ajout des primes soumises à l'impôt (non soumises aux cotisations) ---
    # Ces primes ne sont pas dans le brut car non soumises aux cotisations, mais doivent être dans le net à payer
    montant_primes_soumises_impot = 0.0
    for prime in primes_soumises_impot:
        montant_prime = _get_safe_float(prime.get("montant"))
        montant_primes_soumises_impot += montant_prime
    # Une PPV soumise à CSG/CRDS est versée nette de sa CSG/CRDS.
    montant_primes_soumises_impot -= _csg_des_primes_imposables(primes_soumises_impot)[1]

    if montant_primes_soumises_impot > 0:
        log_payroll_debug(logger, f"\t+ Primes soumises à l'impôt        : {montant_primes_soumises_impot:10.2f} €")
        net_a_payer += montant_primes_soumises_impot

    # --- Participation / intéressement : net numéraire (brut − CSG) − acompte ---
    _, net_participation, _ = _participation_aggregats(participations)
    if net_participation:
        log_payroll_debug(logger, f'\t+ Participation (net numéraire)     : {net_participation:10.2f} €')
        net_a_payer += net_participation

    if montant_acompte:
        # Signe positif : acompte déjà versé (retenue). Signe négatif : régularisation
        # nette à ajouter (ex. remboursement panier/frais pro hors assiette sociale,
        # cf. salarié 008 Mont Blanc Composite mai 2026) — dans les deux cas, un ajustement
        # qui ne doit toucher QUE le net à payer, jamais le net imposable ni le MNS.
        log_payroll_debug(logger, f'\t- Acompte/régularisation nette      : {montant_acompte:10.2f} €')
        net_a_payer -= montant_acompte

    # L'avantage en nature est entré au brut pour porter cotisations et impôt ;
    # il a été fourni en nature, il ne se verse pas en argent (BOSS, Avantages
    # en nature, § 20 ; net-entreprises, fiche 827).
    if avantages_en_nature:
        log_payroll_debug(logger, f'\t- Avantages en nature (déduction)   : {avantages_en_nature:10.2f} €')
        net_a_payer -= avantages_en_nature
    log_payroll_debug(logger, '\t--------------------------------------------')
    log_payroll_debug(logger, f'\t= NET À PAYER                      : {round(net_a_payer, 2):10.2f} €')
    log_payroll_debug(logger, '-----------------------------\n')

    return round(net_a_payer, 2), remboursement_transport, indemnite_transport_fixe


def calculer_net_et_impot(
    contexte: ContextePaie,
    salaire_brut: float,
    lignes_cotisations: List[Dict[str, Any]],
    total_cotisations_salariales: float,
    primes_non_soumises: List[Dict[str, Any]],
    remuneration_heures_supp: float,
    montant_acompte: float = 0.0,
    primes_soumises_impot: List[
        Dict[str, Any]
    ] = None,  # <-- NOUVEAU: Primes soumises à l'impôt (ex: PPV si effectif >= 50)
    participations: List[Dict[str, Any]] | None = None,
) -> Dict[str, float]:
    if primes_soumises_impot is None:
        primes_soumises_impot = []

    log_payroll_debug(logger, "INFO: Démarrage du calcul des nets et de l'impôt...")

    net_social = round(
        _get_safe_float(salaire_brut) - _get_safe_float(total_cotisations_salariales), 2
    )

    # MODIFIÉ: On passe la nouvelle variable à la fonction de calcul
    net_imposable, hs_exonerees_ir_mois = _calculer_net_imposable(
        contexte,
        salaire_brut,
        total_cotisations_salariales,
        lignes_cotisations,
        remuneration_heures_supp,
        primes_soumises_impot,  # <-- NOUVEAU: Primes soumises à l'impôt
        participations,
    )

    base_pas = _base_pas_du_mois(contexte, net_imposable)
    # Le taux du mois peut être corrigé à la main ; le montant suit, avec la
    # même formule que `_calculer_prelevement_a_la_source`.
    taux_du_mois = taux_pas_du_mois(contexte, base_pas)
    taux_pas_applique, correction_impot = corriger_le_taux_d_impot(
        taux_du_mois, base_pas, journal_du_contexte(contexte)
    )
    grille_appliquee = _la_grille_s_applique(contexte) and not correction_impot
    if grille_appliquee and base_pas > 0:
        _signaler_taux_pas_perime(contexte, taux_du_mois)
    montant_impot = round(base_pas * (taux_pas_applique / 100.0), 2)
    montant_net_social = calculer_montant_net_social(
        contexte,
        salaire_brut,
        total_cotisations_salariales,
        primes_non_soumises,
        participations,
        primes_soumises_impot,
        lignes_cotisations=lignes_cotisations,
    )
    from app.modules.payroll.engine.calcul_brut import montant_avantages_en_nature

    avantages_en_nature = montant_avantages_en_nature(contexte)
    net_a_payer, remboursement_transport, indemnite_transport_fixe = _calculer_net_a_payer(
        net_social,
        montant_impot,
        contexte,
        primes_non_soumises,
        montant_acompte,  # <--- AJOUTEZ L'ARGUMENT ICI
        primes_soumises_impot,  # <-- NOUVEAU: Primes soumises à l'impôt
        participations,
        avantages_en_nature,
    )
    logger.info("INFO: Calcul des nets et de l'impôt terminé.")
    resultats = {
        "net_social": net_social,
        "montant_net_social": montant_net_social,
        "net_imposable": net_imposable,
        "base_pas": base_pas,
        "montant_impot_pas": montant_impot,
        # Le taux effectivement retenu, qui n'est pas toujours celui de la fiche :
        # sans taux personnalisé, c'est la grille du mois qui s'applique.
        "taux_pas_applique": taux_pas_applique,
        "pas_a_la_grille": grille_appliquee,
        "net_a_payer": net_a_payer,
        "remboursement_transport": remboursement_transport,
        "indemnite_transport_fixe": indemnite_transport_fixe,
        "acompte_verse": montant_acompte,  # <--- AJOUTEZ CETTE LIGNE
        # Valeur des avantages en nature retirée du net à payer (entrée au brut).
        "avantages_en_nature": avantages_en_nature,
        # Part salariale des titres-restaurant, retirée du net à payer (R-213).
        "titres_restaurant": round(deduction_titres_restaurant(contexte), 2),
        # Montant NET des HS/HC effectivement exonéré d'IR ce mois-ci, après
        # écrêtement au plafond annuel 7 500 € (art. 81 quater CGI) — à
        # cumuler dans `employee_schedules.cumuls.hs_exonerees_ir_cumul`
        # (cf. `mettre_a_jour_cumuls`).
        "hs_exonerees_ir_mois": hs_exonerees_ir_mois,
        # Montant net des HS exonérées tel qu'il s'imprime sous le bloc impôt et
        # entre dans le revenu fiscal de référence du salarié : brut des HS moins
        # la seule CSG déductible (cf. `montant_net_hs_exonerees`). Égal à
        # `hs_exonerees_ir_mois`, sauf le mois où le plafond annuel l'écrête.
        "montant_net_hs_exonerees": montant_net_hs_exonerees(
            contexte, lignes_cotisations, remuneration_heures_supp
        ),
    }
    # La clé n'existe qu'avec une correction : un bulletin sans correction ne change pas.
    if correction_impot is not None:
        resultats["correction_impot"] = correction_impot
    return resultats
