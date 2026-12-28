"""Contrôles non bloquants : convention collective et cohérence paie."""

from __future__ import annotations

import unicodedata
from datetime import date
from itertools import pairwise
from typing import Any, Dict, List, Optional

from app.modules.collective_agreements.application.idcc_resolution import (
    resolve_minimum_for_classification,
)
from app.modules.collective_agreements.rules.constants import SMH_NATIONAL_IDCC
from app.modules.modulation.domain.heures_complementaires import complementaires_du_compteur
from app.modules.payroll.domain.ijss_deduites import est_alerte_ijss_au_salarie
from app.modules.collective_agreements.rules.resolver import (
    code_postal_from_entreprise,
    resolve_salaires_minima,
)
from app.modules.payroll.domain.report_nap_negatif import (
    CODE_ALERTE as CODE_ALERTE_NET_NEGATIF,
    message_net_negatif,
)
from app.modules.payroll.engine.smic import HEURES_MENSUELLES_TEMPS_PLEIN, paliers_du_smic
from app.modules.payroll.engine.valorisation_conges import alerte_du_dixieme_masquee

NET_SUPERIEUR_BRUT_MESSAGE = "Net > Brut"
_ALERT_CODES_NON_ACTIONNABLES_LISTE = {
    "prime_anciennete_non_applicable_cadre",
    "prime_anciennete_prorata_zero",
    # Ancienneté insuffisante pour la prime : cas normal d'un salarié récent.
    # Le moteur ne l'émet plus, mais les bulletins générés avant le fix la portent.
    "prime_anciennete_non_eligible",
}
_MAINTIEN_MESSAGES_NON_ACTIONNABLES_LISTE = {
    "Ancienneté insuffisante pour le maintien légal",
    "IJSS versées directement au salarié",
}


def _maintien_non_actionnable(message: str) -> bool:
    """Les alertes du maintien qui informent sans rien demander (la déduction
    d'IJSS sans subrogation comprise)."""
    return message in _MAINTIEN_MESSAGES_NON_ACTIONNABLES_LISTE or est_alerte_ijss_au_salarie(
        message
    )


def _is_smh_national_idcc(idcc: str) -> bool:
    normalized = idcc.strip()
    if normalized in SMH_NATIONAL_IDCC:
        return True
    stripped = normalized.lstrip("0") or "0"
    return stripped in {x.lstrip("0") for x in SMH_NATIONAL_IDCC}


def _alert(
    *,
    code: str,
    message: str,
    critique: bool = False,
    donnee_non_officielle: bool = False,
    a_arbitrer: bool = False,
) -> Dict[str, Any]:
    alerte = {
        "code": code,
        "critique": critique,
        "severity": "warning" if critique else "info",
        "message": message,
        "donnee_non_officielle": donnee_non_officielle,
    }
    if a_arbitrer:
        # Point à arbitrer par la RH, pas un défaut du bulletin : la génération
        # le remonte discrètement (severity « info »), hors du compte des alertes.
        alerte["a_arbitrer"] = True
    return alerte


def _minimum_conventionnel_ajuste(contexte, minimum: float) -> float:
    """Prorata temps partiel (< 35 h) sur le minimum mensuel SMH."""
    contrat = (contexte.contrat.get("contrat") or {}) if hasattr(contexte, "contrat") else {}
    temps = contrat.get("temps_travail") or {}
    try:
        duree = float(temps.get("duree_hebdomadaire") or 35)
    except (TypeError, ValueError):
        duree = 35.0
    if 0 < duree < 35:
        return round(minimum * duree / 35.0, 2)
    return minimum


def _salaire_contractuel_pour_minimum(contexte, salaire_brut: float) -> float:
    """Salaire mensuel avant absences, pertinent pour contrôler le minimum CCN."""
    remuneration = (
        contexte.contrat.get("remuneration", {})
        if hasattr(contexte, "contrat")
        else {}
    )
    salaire_base = remuneration.get("salaire_de_base") or {}
    raw = salaire_base.get("valeur") if isinstance(salaire_base, dict) else salaire_base
    try:
        valeur = float(raw)
    except (TypeError, ValueError):
        valeur = 0.0
    return valeur if valeur > 0 else float(salaire_brut)


def controle_convention_collective(contexte, salaire_brut: float) -> List[Dict[str, Any]]:
    """
    Vérifie la cohérence salaire / convention collective (non bloquant).
    Les alertes sont stockées dans payslip_data.alertes_baremes pour la RH.
    """
    type_contrat = str(getattr(contexte, "type_contrat", "") or "").lower()
    contrat_alternance = any(
        label in type_contrat for label in ("apprentissage", "professionnalisation")
    )
    if getattr(contexte, "is_alternant", False) or contrat_alternance:
        return []

    cc = (
        contexte.contrat.get("remuneration", {}).get("convention_collective", {}) or {}
    )
    idcc = str(cc.get("idcc") or "").strip()
    if not idcc:
        return []

    libelle_cc = str(cc.get("libelle") or cc.get("name") or f"IDCC {idcc}").strip()
    regles_cc = contexte.baremes.get("conventions_collectives", {}).get(
        f"idcc_{idcc}", {}
    )
    if not regles_cc and idcc.isdigit():
        for variant in (idcc.zfill(4), idcc.lstrip("0") or "0"):
            regles_cc = contexte.baremes.get("conventions_collectives", {}).get(
                f"idcc_{variant}", {}
            )
            if regles_cc:
                break

    alertes: List[Dict[str, Any]] = []

    if not regles_cc:
        alertes.append(
            _alert(
                code="cc_regles_absentes",
                # Paramétrage manquant côté outil : le bulletin reste juste,
                # seul le contrôle des minima ne peut pas être joué.
                critique=False,
                message=(
                    f"Aucune règle paie extraite pour {libelle_cc} (IDCC {idcc}). "
                    "Le moteur ne peut pas vérifier les minima conventionnels."
                ),
            )
        )
        return alertes

    classification = (
        contexte.contrat.get("remuneration", {}).get("classification_conventionnelle")
        or {}
    )
    has_lookup_key = any(
        classification.get(field) is not None
        for field in ("coefficient", "classe_emploi", "classe")
    )
    if not has_lookup_key:
        alertes.append(
            _alert(
                code="cc_classification_manquante",
                critique=False,
                message=(
                    f"Classification conventionnelle absente sur la fiche salarié "
                    f"({libelle_cc}). Impossible de contrôler le minimum conventionnel."
                ),
            )
        )
        return alertes

    minima = resolve_salaires_minima(
        regles_cc,
        code_postal=code_postal_from_entreprise(contexte.entreprise),
    )
    if not minima:
        alertes.append(
            _alert(
                code="cc_grille_vide",
                critique=False,
                message=(
                    f"Aucune grille salariale disponible pour {libelle_cc} "
                    f"(IDCC {idcc}). Mettez à jour la convention depuis Légifrance."
                ),
            )
        )
        return alertes

    min_row = resolve_minimum_for_classification(
        minima, classification, idcc=idcc
    )
    if min_row is None:
        coeff = classification.get("coefficient")
        try:
            coeff_num = float(coeff) if coeff is not None else None
        except (TypeError, ValueError):
            coeff_num = None

        if _is_smh_national_idcc(idcc) and coeff_num is not None and coeff_num > 18:
            message = (
                f"Classe d'emploi absente ou invalide pour {libelle_cc} "
                f"(coefficient de position {coeff_num:g} non utilisable pour le "
                f"barème SMH). Renseignez la classe (1-18) sur la fiche salarié."
            )
        elif coeff_num is not None:
            message = (
                f"Coefficient {coeff_num:g} absent de la grille {libelle_cc}. "
                "Vérifiez la classification ou mettez à jour la convention."
            )
        else:
            message = (
                f"Classification absente de la grille {libelle_cc}. "
                "Vérifiez la classification ou mettez à jour la convention."
            )
        alertes.append(
            _alert(
                code="cc_coefficient_hors_grille",
                critique=False,
                message=message,
            )
        )
        return alertes

    if _is_smh_national_idcc(idcc):
        # Le SMH métallurgie est une garantie sur l'année civile complète
        # (articles 138 à 140 IDCC 3248). Son assiette comprend les éléments
        # bruts éligibles versés sur l'année : comparer ici le seul salaire
        # contractuel mensuel à SMH / 12 produit des faux positifs.
        return alertes

    minimum_applicable = float(min_row.get("valeur") or 0)
    minimum_applicable = _minimum_conventionnel_ajuste(contexte, minimum_applicable)
    libelle_poste = min_row.get("libelle")
    try:
        coeff_affiche = float(min_row.get("coefficient") or 0)
    except (TypeError, ValueError):
        coeff_affiche = 0.0

    salaire_controle = _salaire_contractuel_pour_minimum(contexte, salaire_brut)
    if salaire_controle + 0.01 < minimum_applicable:
        poste = f" ({libelle_poste})" if libelle_poste else ""
        alertes.append(
            _alert(
                code="cc_salaire_sous_minimum",
                critique=True,
                message=(
                    f"Salaire contractuel ({salaire_controle:.2f} €) inférieur au minimum "
                    f"conventionnel{poste} pour le coefficient {coeff_affiche:g} "
                    f"({minimum_applicable:.2f} € — {libelle_cc})."
                ),
            )
        )

    return alertes


#: Forfait jours Syntec : coefficients IC qui l'ouvrent (position 2.3 et plus) et
#: part du minimum à verser. Accord du 22/06/1999, art. 4.1 et 4.4, avenant n° 2
#: du 13/12/2022 (Légifrance, KALITEXT000047348407).
_FORFAIT_SYNTEC_PART_DU_MINIMUM = {150.0: 1.22, 170.0: 1.20, 210.0: 1.20, 270.0: 1.20}


def controle_forfait_jours_syntec(contexte, salaire_brut: float) -> List[Dict[str, Any]]:
    """Signale un forfait jours que la convention Syntec n'autorise pas (non bloquant).

    Le texte ouvre aussi le forfait au-delà de 2 PASS annuels et au mandataire social :
    le premier cas se lit sur le salaire, le second n'existe pas sur la fiche et le
    message le rappelle. Sans coefficient, `cc_classification_manquante` parle déjà.
    Le texte vise la rémunération annuelle : le contrôle du mois invite à vérifier.
    """
    if not getattr(contexte, "is_forfait_jour", False):
        return []
    remuneration = contexte.contrat.get("remuneration", {})
    idcc = str((remuneration.get("convention_collective") or {}).get("idcc") or "").strip()
    if idcc.lstrip("0") != "1486":
        return []
    classification = remuneration.get("classification_conventionnelle") or {}
    try:
        coefficient = float(classification.get("coefficient"))
    except (TypeError, ValueError):
        return []

    salaire = _salaire_contractuel_pour_minimum(contexte, salaire_brut)
    baremes = getattr(contexte, "baremes", None) or {}
    try:
        pass_annuel = float((baremes.get("pss") or {}).get("annuel") or 0)
    except (TypeError, ValueError):
        pass_annuel = 0.0
    if pass_annuel > 0 and salaire * 12 > 2 * pass_annuel:
        return []

    part = _FORFAIT_SYNTEC_PART_DU_MINIMUM.get(coefficient)
    if part is None:
        return [
            _alert(
                code="cc_forfait_position_insuffisante",
                critique=True,
                message=(
                    f"Forfait jours au coefficient {coefficient:g} : la convention Syntec le "
                    "réserve à la position 2.3 et au-delà (coefficient 150 minimum), au "
                    "salarié payé plus de 2 PASS par an ou au mandataire social. À corriger "
                    "par avenant, ou à vérifier."
                ),
            )
        ]

    regles = baremes.get("conventions_collectives", {}).get(f"idcc_{idcc}", {})
    minima = resolve_salaires_minima(
        regles, code_postal=code_postal_from_entreprise(contexte.entreprise)
    )
    ligne = resolve_minimum_for_classification(minima, classification, idcc=idcc)
    if ligne is None:
        return []
    plancher = round(float(ligne.get("valeur") or 0) * part, 2)
    if salaire + 0.01 >= plancher:
        return []
    return [
        _alert(
            code="cc_forfait_sous_plancher",
            critique=True,
            message=(
                f"Forfait jours : salaire de {_euros_fr(salaire)} € sous le plancher Syntec de "
                f"{_euros_fr(plancher)} € ({part * 100:.0f} % du minimum du coefficient "
                f"{coefficient:g}). À corriger par avenant, ou à vérifier sur la "
                "rémunération de l'année."
            ),
        )
    ]


def controle_prime_anciennete(contexte) -> List[Dict[str, Any]]:
    """Alertes non bloquantes liées à la prime d'ancienneté CCN."""
    from app.modules.collective_agreements.rules.prime_calcul import (
        check_eligibilite_prime_anciennete,
        compute_anciennete_annees,
        est_prime_metallurgie,
        message_point_introuvable,
        resolve_prime_anciennete_config,
    )

    cc = (
        contexte.contrat.get("remuneration", {}).get("convention_collective", {}) or {}
    )
    idcc = str(cc.get("idcc") or "").strip()
    if not idcc:
        return []

    regles_cc = contexte.baremes.get("conventions_collectives", {}).get(
        f"idcc_{idcc}", {}
    )
    if not regles_cc and idcc.isdigit():
        for variant in (idcc.zfill(4), idcc.lstrip("0") or "0"):
            regles_cc = contexte.baremes.get("conventions_collectives", {}).get(
                f"idcc_{variant}", {}
            )
            if regles_cc:
                break

    regles_prime = regles_cc.get("prime_anciennete") or {}
    if not regles_prime:
        return []

    date_entree = getattr(contexte, "date_anciennete_prime", None) or contexte.date_entree
    if not date_entree:
        return []

    from datetime import date as date_cls

    ref = getattr(contexte, "date_fin_periode", None) or date_cls.today()
    resolved = resolve_prime_anciennete_config(regles_prime, contexte.entreprise, a_la_date=ref)
    anciennete = compute_anciennete_annees(date_entree, ref, mode="floor")
    from app.modules.collective_agreements.rules.prime_calcul import cap_anciennete_annees

    anciennete = cap_anciennete_annees(anciennete, regles_prime)
    eligible, motif, _ = check_eligibilite_prime_anciennete(
        regles_prime=regles_prime,
        contrat=contexte.contrat,
        anciennete_annees=anciennete,
        statut=contexte.statut_salarie,
        min_annees_override=resolved.get("min_annees_override"),
    )

    alertes: List[Dict[str, Any]] = []
    if not eligible:
        from app.modules.collective_agreements.rules.prime_calcul import (
            _normalize_statut_label,
        )

        statuts_exclus = (regles_prime.get("eligibilite") or {}).get(
            "statuts_exclus"
        ) or []
        statut_n = _normalize_statut_label(contexte.statut_salarie or "")
        for exclu in statuts_exclus:
            exclu_n = _normalize_statut_label(str(exclu))
            if exclu_n == "cadre" and statut_n in ("cadre", "cadres"):
                alertes.append(
                    _alert(
                        code="prime_anciennete_non_applicable_cadre",
                        message=(
                            "Prime d'ancienneté non applicable : statut cadre "
                            "exclu par la convention collective."
                        ),
                    )
                )
                break
        return alertes

    if est_prime_metallurgie(regles_prime) and resolved.get("valeur_point") is None:
        cp = resolved.get("code_postal") or code_postal_from_entreprise(
            contexte.entreprise
        )
        alertes.append(
            _alert(
                code="prime_anciennete_vp_zone_introuvable",
                message=message_point_introuvable(cp),
            )
        )

    classification = (
        contexte.contrat.get("remuneration", {}).get("classification_conventionnelle")
        or {}
    )
    has_classe = any(
        classification.get(k) is not None for k in ("classe_emploi", "classe", "coefficient")
    )
    if not has_classe:
        alertes.append(
            _alert(
                code="prime_anciennete_classification_manquante",
                message=(
                    "Prime d'ancienneté : classification conventionnelle "
                    "(classe) manquante sur la fiche salarié."
                ),
            )
        )

    return alertes


def _date_d_un_evenement(evenement: Dict[str, Any], annee_defaut: Optional[int]) -> Optional[date]:
    jour = _date_iso(evenement.get("date_complete"))
    if jour:
        return jour
    try:
        return date(
            int(evenement.get("annee") or annee_defaut or 0),
            int(evenement["mois"]),
            int(evenement["jour"]),
        )
    except (KeyError, TypeError, ValueError):
        return None


def controle_premier_mai_travaille(contexte, annee: Optional[int] = None) -> List[Dict[str, Any]]:
    """Travail pointé le 1er mai : l'indemnité égale au salaire n'est pas calculée.

    C. trav. L3133-6 (ouvert le 09/11/2026) : « les salariés occupés le 1er mai ont
    droit, en plus du salaire correspondant au travail accompli, à une indemnité
    égale au montant de ce salaire ». Alerte seule : le montant du bulletin ne
    change pas, l'indemnité se pose depuis la page Primes.
    """
    heures = 0.0
    for evenement in getattr(contexte, "evenements_paie", None) or []:
        if not isinstance(evenement, dict) or evenement.get("source_repli_planning"):
            continue
        if not str(evenement.get("type") or "").startswith("travail"):
            continue
        jour = _date_d_un_evenement(evenement, annee)
        if jour is None or (jour.month, jour.day) != (5, 1):
            continue
        try:
            heures += max(0.0, float(evenement.get("heures") or 0.0))
        except (TypeError, ValueError):
            continue
    if heures <= 0:
        return []

    if getattr(contexte, "is_forfait_jour", False):
        constat = "Jour travaillé le 1er mai"
        estimation = ""
    else:
        from app.modules.payroll.engine.calcul_brut import _get_salaire_horaire_base
        from app.modules.modulation.domain.hour_account_rules import heures_en_texte

        constat = f"{heures_en_texte(round(heures, 2))} travaillées le 1er mai"
        estimation = ""
        try:
            taux = _get_salaire_horaire_base(contexte, contexte.duree_hebdo_contrat)
            if taux > 0:
                estimation = f" (environ {_euros_fr(heures * taux)}, au taux de base)"
        except Exception:  # noqa: BLE001 — l'estimation est un confort, pas le contrôle
            estimation = ""
    return [
        {
            "code": "premier_mai_travaille",
            "critique": False,
            "severity": "warning",
            "message": (
                f"{constat} : une indemnité égale au salaire de ce travail est due en "
                f"plus{estimation} (C. trav. L3133-6). Martine ne la calcule pas seule : "
                "ajoutez-la depuis la page Primes."
            ),
        }
    ]


_MOTS_DU_RACHAT = ("jour", "rtt", "repos", "forfait")


def _sans_accents(texte: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texte) if unicodedata.category(c) != "Mn"
    ).lower()


def controle_taux_sous_smic(contexte, details_brut: Any) -> List[Dict[str, Any]]:
    """Signale un salaire de base sous le SMIC horaire (hors alternants).

    Le minimum conventionnel ne suffit pas : le contrôle du 10/11/2026 a trouvé
    une fiche à 1 700 € pour 39 h et une autre à 2,84 € de l'heure, sans alerte
    SMIC. Le plus souvent, c'est le salaire ou la durée de la fiche qui est faux.
    """
    if getattr(contexte, "is_alternant", False) or getattr(contexte, "is_apprenti", False):
        return []
    try:
        smic = float(getattr(contexte, "smic_horaire", 0) or 0)
    except (TypeError, ValueError):
        return []
    if smic <= 0:
        return []
    for ligne in details_brut or []:
        if not isinstance(ligne, dict):
            continue
        if not str(ligne.get("libelle") or "").lower().startswith("salaire de base"):
            continue
        taux = ligne.get("taux")
        if isinstance(taux, (int, float)) and 0 < taux and taux + 0.005 < smic:
            return [
                _alert(
                    code="salaire_sous_smic",
                    critique=True,
                    message=(
                        f"Salaire de base à {taux:.2f} € de l'heure, sous le SMIC horaire "
                        f"({smic:.2f} €) : vérifiez le salaire et la durée du contrat sur la fiche."
                    ),
                )
            ]
    return []


def alerte_prime_soumise_imposee(libelle: str) -> Dict[str, Any]:
    """Une prime soumise à cotisations reste dans le net imposable : on le dit.

    Le choix « non imposable » n'est appliqué qu'aux primes non soumises. Aucune
    prime n'est dans ce cas au 10/11/2026 ; le traitement fiscal, faute de source
    ouverte, n'est pas codé : l'alerte évite un état silencieux.
    """
    return _alert(
        code="prime_soumise_comptee_imposable",
        critique=True,
        message=(
            f"La prime « {libelle} » est réglée non imposable, mais elle est soumise à "
            "cotisations : Martine la compte dans le net imposable. Vérifiez son réglage."
        ),
    )


def controle_rachat_de_jours(details_brut: Any) -> List[Dict[str, Any]]:
    """Rachat de jours de repos tapé comme une prime libre, ou hors du forfait jours :
    Martine le paie, sans son régime (celui du forfait jours : `rachat_jours_forfait`).

    L'avenant écrit et la majoration d'au moins 10 % viennent de C. trav. L3121-59
    (ouvert le 09/11/2026). Le régime social et fiscal (réduction salariale,
    déduction patronale des petites entreprises, exonération d'impôt) est décrit par
    Tissot (2022) et d'autres sources secondaires ; les textes officiels n'ont pas
    été ouverts : le message ne donne ni taux ni montant. Alerte seule.
    """
    libelles = []
    for ligne in details_brut or []:
        if not isinstance(ligne, dict) or float(ligne.get("gain") or 0.0) <= 0:
            continue
        # La prime du catalogue, au forfait jours : son régime est appliqué.
        if ligne.get("is_rachat_jours"):
            continue
        libelle = str(ligne.get("libelle") or "")
        texte = _sans_accents(libelle)
        if "rachat" in texte and "cet" not in texte.split() and any(m in texte for m in _MOTS_DU_RACHAT):
            libelles.append(libelle)
    if not libelles:
        return []
    return [
        {
            "code": "rachat_de_jours_sans_regime",
            "critique": False,
            "severity": "warning",
            "message": (
                f"« {', '.join(sorted(set(libelles)))} » : Martine ne sait pas traiter ce rachat de "
                "jours de repos. Il est payé comme une prime, avec toutes ses cotisations, "
                "sans réduction salariale, déduction patronale ni exonération d'impôt : "
                "à vérifier et à corriger à la main. Au forfait jours, choisissez plutôt la prime "
                "« Rachat de jours de repos (forfait jours) » de la liste. Il faut aussi un avenant "
                "écrit et une majoration d'au moins 10 % (C. trav. L3121-59)."
            ),
        }
    ]


def controle_plafond_transport(
    cumul_annuel: float,
    frais_pro: Dict[str, Any] | None,
    *,
    avec_abonnement_public: bool = False,
    annee: int,
    cumul_mois_precedents: float = 0.0,
) -> List[Dict[str, Any]]:
    """Signale, UNE FOIS, le franchissement du plafond annuel d'exonération.

    Contrôle non bloquant : le bulletin n'est PAS modifié. Une réintégration
    automatique changerait des bulletins qui convergent aujourd'hui avec ceux
    du cabinet, sans que la RH l'ait décidé. Le rôle du logiciel est de rendre
    l'écart visible ; la décision de régulariser appartient à la RH.

    C'est donc un **point à arbitrer, pas un défaut du bulletin** : il est
    classé en information et non en alerte. Et il ne se répète pas — le
    plafond étant annuel, une fois franchi il le reste jusqu'en décembre ;
    le signaler sur les dix bulletins suivants n'apprend rien et apprend
    surtout à ne plus regarder. On ne parle donc que le mois du
    franchissement, en comparant le cumul du mois à celui d'avant.
    """
    from app.modules.payroll.engine.plafond_transport import (
        depassement_annuel,
        plafond_annuel_transport,
    )

    plafond = plafond_annuel_transport(
        frais_pro, avec_abonnement_public=avec_abonnement_public
    )
    exces = depassement_annuel(cumul_annuel, plafond)
    if exces <= 0:
        return []
    # Deja franchi le mois d'avant : rien de nouveau a dire.
    if depassement_annuel(cumul_mois_precedents, plafond) > 0:
        return []

    def _eur(v: float) -> str:
        return f"{v:,.2f}".replace(",", " ").replace(".", ",")

    return [
        _alert(
            code="transport_plafond_annuel_depasse",
            critique=False,
            a_arbitrer=True,
            message=(
                f"Indemnité de transport : {_eur(cumul_annuel)} € versés en {annee} "
                f"pour {_eur(plafond)} € exonérables, excédent {_eur(exces)} € "
                "à arbitrer (bulletin inchangé)."
            ),
        )
    ]


def _euros_fr(valeur: float) -> str:
    return f"{valeur:,.2f}".replace(",", " ").replace(".", ",")


def _date_iso(valeur: Any) -> Optional[date]:
    if isinstance(valeur, date):
        return valeur
    try:
        return date.fromisoformat(str(valeur or "")[:10])
    except ValueError:
        return None


#: Rémunération minimale d'un apprenti, en % du SMIC, par année d'apprentissage
#: puis tranche d'âge (service-public.fr, fiche F2918).
_POURCENTAGE_SMIC_APPRENTI = {
    1: {"moins_18": 27, "18_20": 43, "21_25": 53, "26_plus": 100},
    2: {"moins_18": 39, "18_20": 51, "21_25": 61, "26_plus": 100},
    3: {"moins_18": 55, "18_20": 67, "21_25": 78, "26_plus": 100},
}


def _minimum_conventionnel_du_poste(contexte) -> Optional[float]:
    """Le minimum mensuel de la classification de la fiche, proratisé au temps
    partiel ; None si la convention, la grille ou le coefficient manquent, ou
    pour le SMH de la métallurgie, qui se juge sur l'année (articles 138 à 140)."""
    remuneration = (getattr(contexte, "contrat", {}) or {}).get("remuneration", {}) or {}
    cc = remuneration.get("convention_collective") or {}
    idcc = str(cc.get("idcc") or "").strip()
    classification = remuneration.get("classification_conventionnelle") or {}
    baremes = getattr(contexte, "baremes", None) or {}
    if not idcc or not classification or _is_smh_national_idcc(idcc):
        return None
    conventions = baremes.get("conventions_collectives", {})
    regles_cc = conventions.get(f"idcc_{idcc}", {})
    if not regles_cc and idcc.isdigit():
        for variante in (idcc.zfill(4), idcc.lstrip("0") or "0"):
            regles_cc = conventions.get(f"idcc_{variante}", {})
            if regles_cc:
                break
    if not regles_cc:
        return None
    minima = resolve_salaires_minima(
        regles_cc,
        code_postal=code_postal_from_entreprise(getattr(contexte, "entreprise", None) or {}),
    )
    ligne = resolve_minimum_for_classification(minima, classification, idcc=idcc) if minima else None
    if ligne is None:
        return None
    valeur = float(ligne.get("valeur") or 0)
    return _minimum_conventionnel_ajuste(contexte, valeur) if valeur > 0 else None


def controle_salaire_apprenti(contexte, salaire_brut: float) -> List[Dict[str, Any]]:
    """Signale un salaire d'apprenti sous le minimum légal (non bloquant).

    Pourcentage du SMIC selon l'âge et l'année d'apprentissage ; la tranche
    d'âge change le 1er du mois suivant l'anniversaire. Il manque une donnée
    (naissance, début du contrat, période, salaire) : on ne dit rien.
    """
    if not getattr(contexte, "is_apprenti", False):
        return []
    naissance = _date_iso(getattr(contexte, "date_naissance", ""))
    debut = _date_iso(getattr(contexte, "date_debut_execution", ""))
    fin_periode = _date_iso(getattr(contexte, "date_fin_periode", None))
    if not (naissance and debut and fin_periode):
        return []
    remuneration = (getattr(contexte, "contrat", {}) or {}).get("remuneration", {}) or {}
    salaire_base = remuneration.get("salaire_de_base") or {}
    brut = salaire_base.get("valeur") if isinstance(salaire_base, dict) else salaire_base
    try:
        salaire = float(brut)
    except (TypeError, ValueError):
        return []
    if salaire <= 0:
        return []

    premier = fin_periode.replace(day=1)
    if premier < debut:
        return []
    age = premier.year - naissance.year - ((premier.month, premier.day) < (naissance.month, naissance.day))
    annees = premier.year - debut.year - ((premier.month, premier.day) < (debut.month, debut.day))
    annee = min(annees + 1, 3)
    if age < 18:
        tranche = "moins_18"
    elif age < 21:
        tranche = "18_20"
    elif age < 26:
        tranche = "21_25"
    else:
        tranche = "26_plus"
    pourcentage = _POURCENTAGE_SMIC_APPRENTI[annee][tranche]

    try:
        smic = float(contexte.smic_mensuel_proratise())
    except (AttributeError, TypeError, ValueError):
        return []
    if smic <= 0:
        return []
    minimum = round(smic * pourcentage / 100.0, 2)
    # À partir de 21 ans : le plus élevé du SMIC et du minimum conventionnel de
    # l'emploi occupé, au même pourcentage (service-public.fr F2918, ouvert le 08/11/2026).
    if tranche in ("21_25", "26_plus"):
        du_poste = _minimum_conventionnel_du_poste(contexte)
        if du_poste is not None:
            minimum_conventionnel = round(du_poste * pourcentage / 100.0, 2)
            if minimum_conventionnel > minimum and salaire < minimum_conventionnel - 0.005:
                return [
                    _alert(
                        code="apprenti_salaire_sous_minimum_conventionnel",
                        critique=False,
                        message=(
                            f"Salaire de l'apprenti ({_euros_fr(salaire)} €) sous le minimum "
                            f"conventionnel : {pourcentage} % du minimum de l'emploi occupé, soit "
                            f"{_euros_fr(minimum_conventionnel)} € (tranche d'âge de {age} ans). "
                            "Vérifiez le coefficient du poste sur la fiche."
                        ),
                    )
                ]
    if salaire >= minimum - 0.005:
        return []
    return [
        _alert(
            code="apprenti_salaire_sous_minimum_legal",
            critique=False,
            message=(
                f"Salaire de l'apprenti ({_euros_fr(salaire)} €) sous le minimum légal : "
                f"{pourcentage} % du SMIC, soit {_euros_fr(minimum)} € "
                f"(année {annee} d'apprentissage, tranche d'âge de {age} ans). "
                "Un accord ou la convention peut fixer plus ; à vérifier sur le contrat."
            ),
        )
    ]


CODE_ALTERNANT_SMIC_D_AVANT = "alternant_salaire_au_smic_d_avant"
#: Heures d'un mois à temps plein : 35 × 52 / 12 (le SMIC mensuel publié) et 151,67
#: (des fiches reprises de l'ancien logiciel : trois centimes d'écart à 65 %).
_HEURES_DU_SMIC_MENSUEL = (HEURES_MENSUELLES_TEMPS_PLEIN, 151.67)
_ECART_D_ARRONDI = 0.02


def _pourcentage_entier_du_smic(salaire: float, smic_horaire: float, quotite: float) -> int | None:
    """Le pourcentage entier du SMIC mensuel (25 à 100 %) que vaut un salaire, à deux
    centimes près ; None sinon."""
    for heures in _HEURES_DU_SMIC_MENSUEL:
        mensuel = smic_horaire * heures * quotite
        pourcentage = round(salaire / mensuel * 100)
        if (
            25 <= pourcentage <= 100
            and abs(salaire - round(mensuel * pourcentage / 100, 2)) <= _ECART_D_ARRONDI + 1e-9
        ):
            return pourcentage
    return None


def controle_alternant_au_smic_d_avant(contexte, salaire: float | None) -> list[dict[str, Any]]:
    """Signale un alternant payé un pourcentage entier d'un SMIC passé (non bloquant).

    Le salaire vient de la fiche et ne suit pas le SMIC tout seul. Au-dessus du
    minimum légal (54 % pour 53 % dus, convention ou contrat), rien ne disait qu'une
    hausse n'y était pas arrivée. Un salaire qui n'est un pourcentage entier d'aucun
    ancien SMIC connu, ou qui l'est du SMIC de la période, ne dit rien.
    """
    apprenti = bool(getattr(contexte, "is_apprenti", False))
    if not apprenti and not getattr(contexte, "is_professionnalisation", False):
        return []
    fin_periode = _date_iso(getattr(contexte, "date_fin_periode", None))
    if fin_periode is None or not salaire or salaire <= 0:
        return []
    paliers = [
        p for p in paliers_du_smic(getattr(contexte, "baremes", None) or {}) if p[0] <= fin_periode
    ]
    if len(paliers) < 2:
        return []
    duree = float(getattr(contexte, "duree_hebdo_contrat", 0) or 0)
    quotite = duree / 35 if 0 < duree < 35 else 1.0
    en_vigueur_depuis, smic_du_jour = paliers[-1]
    if _pourcentage_entier_du_smic(salaire, smic_du_jour, quotite) is not None:
        return []
    for (_debut, ancien), (remplace_le, _suivant) in reversed(list(pairwise(paliers))):
        pourcentage = _pourcentage_entier_du_smic(salaire, ancien, quotite)
        if pourcentage is None:
            continue
        attendu = round(smic_du_jour * HEURES_MENSUELLES_TEMPS_PLEIN * quotite * pourcentage / 100, 2)
        qui = "l'apprenti" if apprenti else "l'alternant (contrat de professionnalisation)"
        return [
            _alert(
                code=CODE_ALTERNANT_SMIC_D_AVANT,
                critique=False,
                message=(
                    f"Salaire de {qui}, {_euros_fr(salaire)} € : {pourcentage} % du SMIC d'avant "
                    f"le {remplace_le:%d/%m/%Y} ; au SMIC de ce mois : {_euros_fr(attendu)} €. "
                    "S'il suit le SMIC : fiche du salarié, « Changer le salaire », "
                    f"date d'effet {en_vigueur_depuis:%d/%m/%Y}."
                ),
            )
        ]
    return []


def controle_heures_complementaires(contexte) -> List[Dict[str, Any]]:
    """Signale des heures complémentaires au-delà de la limite d'un temps partiel.

    Limite : 1/10 de la durée hebdomadaire ou mensuelle prévue au contrat
    (service-public.fr, fiche F32428, ouverte le 12/10/2026). Un accord peut
    prévoir autrement : aucun réglage ne le porte, le message invite à vérifier.
    Au compteur de modulation, elles se comptent sur la période, pas sur le mois.
    Non bloquant.
    """
    du_compteur = complementaires_du_compteur(getattr(contexte, "saisie_du_mois", None))
    if du_compteur is not None:
        return _limite_sur_la_periode_de_modulation(contexte, du_compteur)
    heures = getattr(contexte, "heures_complementaires_mois", None)
    try:
        heures = float(heures)
        duree = float(getattr(contexte, "duree_hebdo_contrat", 0) or 0)
    except (TypeError, ValueError):
        return []
    if not 0 < duree < 35 or heures <= 0:
        return []
    limite = round(duree * 52 / 12 / 10, 2)
    if heures <= limite + 0.005:
        return []
    return [
        _alert(
            code="temps_partiel_heures_complementaires_limite",
            critique=False,
            message=(
                f"Heures complémentaires : {_euros_fr(heures)} h ce mois, au-delà de la limite de "
                f"{_euros_fr(limite)} h (un dixième de la durée du contrat, sauf accord "
                "qui prévoit autrement : à vérifier)."
            ),
        )
    ]


def _limite_sur_la_periode_de_modulation(
    contexte, du_compteur: Dict[str, float]
) -> List[Dict[str, Any]]:
    """Heures complémentaires payées par le compteur depuis le début du compte :
    un cinquième du contrat pour la métallurgie (CCN 3248, art. 117.2), un dixième
    sinon (même source que la limite du mois)."""
    if du_compteur["hc1"] + du_compteur["hc2"] <= 0:
        return []
    contrat = getattr(contexte, "contrat", None) or {}
    convention = (contrat.get("remuneration") or {}).get("convention_collective") or {}
    metallurgie = str(convention.get("idcc") or "").strip() == "3248"
    limite = round(du_compteur["dixieme"] * (2 if metallurgie else 1), 2)
    if du_compteur["payees"] <= limite + 0.005:
        return []
    return [
        _alert(
            code="temps_partiel_heures_complementaires_limite",
            critique=False,
            message=(
                f"Heures complémentaires : {_euros_fr(du_compteur['payees'])} h payées depuis le "
                f"début de la période de modulation, au-delà de la limite de {_euros_fr(limite)} h "
                f"(un {'cinquième' if metallurgie else 'dixième'} de la durée du contrat sur ces "
                "mois, sauf accord qui prévoit autrement : à vérifier)."
            ),
        )
    ]


def controle_net_superieur_brut(
    salaire_brut: float,
    net_a_payer: float,
) -> List[Dict[str, Any]]:
    """Signale un net à payer supérieur au brut (avertissement non bloquant)."""
    try:
        brut = float(salaire_brut)
        net = float(net_a_payer)
    except (TypeError, ValueError):
        return []
    if brut < 0 or net <= brut + 0.009:
        return []
    return [
        _alert(
            code="net_superieur_brut",
            critique=False,
            message=NET_SUPERIEUR_BRUT_MESSAGE,
        )
    ]


def _rh_alert_message(raw: Dict[str, Any]) -> str:
    code = str(raw.get("code") or "").strip()
    if code == "net_superieur_brut":
        return NET_SUPERIEUR_BRUT_MESSAGE
    return str(raw.get("message") or "").strip()


def _codes_alertes_baremes(payslip_data: Dict[str, Any]) -> set[str]:
    codes: set[str] = set()
    for raw in payslip_data.get("alertes_baremes") or []:
        if isinstance(raw, dict) and raw.get("code"):
            codes.add(str(raw["code"]))
    return codes


def _brut_reference_net_depuis_bulletin(payslip_data: Dict[str, Any]) -> Optional[float]:
    """Brut de comparaison incluant la participation numéraire hors salaire brut."""
    brut = payslip_data.get("salaire_brut")
    try:
        total = float(brut) if brut is not None else None
    except (TypeError, ValueError):
        return None
    if total is None:
        return None

    participation_numeraire = 0.0
    for participation in payslip_data.get("participations") or []:
        if not isinstance(participation, dict):
            continue
        try:
            brut_participation = float(participation.get("brut") or 0)
            part_pee = float(participation.get("part_pee") or 0)
        except (TypeError, ValueError):
            continue
        participation_numeraire += max(0.0, brut_participation - part_pee)
    if participation_numeraire:
        total += participation_numeraire

    synthese_net = payslip_data.get("synthese_net") or {}
    try:
        total += max(0.0, -float(synthese_net.get("acompte_verse") or 0))
    except (AttributeError, TypeError, ValueError):
        pass
    for prime in payslip_data.get("primes_non_soumises") or []:
        if not isinstance(prime, dict):
            continue
        try:
            total += max(0.0, float(prime.get("montant") or 0))
        except (TypeError, ValueError):
            continue
    for revenu in payslip_data.get("revenus_hors_brut_imposables") or []:
        if not isinstance(revenu, dict):
            continue
        try:
            total += max(0.0, float(revenu.get("montant") or 0))
        except (TypeError, ValueError):
            continue
    if participation_numeraire or total != float(brut):
        return round(total, 2)

    for ligne in payslip_data.get("calcul_du_brut") or []:
        if not isinstance(ligne, dict):
            continue
        libelle = str(ligne.get("libelle") or "").lower()
        if "participation" not in libelle or "brut" not in libelle:
            continue
        try:
            total += float(ligne.get("gain") or 0)
        except (TypeError, ValueError):
            continue
    return round(total, 2)


def avertissements_de_generation(payslip_data: Dict[str, Any]) -> List[Any]:
    """Ce que la génération renvoie : les alertes en chaînes, comme avant, et les
    points à arbitrer (`a_arbitrer`) en `{code, severity: "info", message}` pour
    que le front les montre sans orange ni compte d'alerte."""
    sortie: List[Any] = []
    seen: set[str] = set()
    for raw in payslip_data.get("alertes_baremes") or []:
        if not isinstance(raw, dict):
            continue
        code = str(raw.get("code") or "")
        if code in _ALERT_CODES_NON_ACTIONNABLES_LISTE or alerte_du_dixieme_masquee(code, payslip_data):
            continue
        msg = _rh_alert_message(raw)
        if not msg or msg in seen:
            continue
        seen.add(msg)
        if raw.get("a_arbitrer"):
            sortie.append({"code": str(raw.get("code") or ""), "severity": "info", "message": msg})
        else:
            sortie.append(msg)
    for msg in _messages_alertes_hors_baremes(payslip_data, seen):
        sortie.append(msg)
    return sortie


def codes_des_alertes_du_bulletin(payslip_data: Dict[str, Any]) -> Dict[str, str]:
    """Le code de chaque message d'alerte de la liste : le front y lit l'écran où
    l'alerte se corrige (retour du 28/12/2026 : chaque alerte mène à son écran)."""
    codes: Dict[str, str] = {}
    for raw in payslip_data.get("alertes_baremes") or []:
        if not isinstance(raw, dict):
            continue
        code, message = str(raw.get("code") or ""), _rh_alert_message(raw)
        if code and message:
            codes.setdefault(message, code)
    for raw in extraire_alertes_rh_depuis_bulletin(payslip_data):
        code, message = str(raw.get("code") or ""), str(raw.get("message") or "").strip()
        if code and message:
            codes.setdefault(message, code)
    net_negatif = message_net_negatif_du_bulletin(payslip_data)
    if net_negatif:
        codes.setdefault(net_negatif, CODE_ALERTE_NET_NEGATIF)
    return codes


def extraire_messages_alertes_rh(payslip_data: Dict[str, Any]) -> List[str]:
    """Messages d'alerte RH pour listes / génération (persistés + détection legacy)."""
    return [
        a if isinstance(a, str) else str(a.get("message") or "")
        for a in avertissements_de_generation(payslip_data)
    ]


def _messages_alertes_hors_baremes(payslip_data: Dict[str, Any], seen: set[str]) -> List[str]:
    """Alertes détectées hors `alertes_baremes` (legacy, maintien, net > brut)."""
    messages: List[str] = []

    for raw in extraire_alertes_rh_depuis_bulletin(payslip_data):
        code = str(raw.get("code") or "")
        if code == "net_superieur_brut" or code in _ALERT_CODES_NON_ACTIONNABLES_LISTE:
            continue
        msg = str(raw.get("message") or "").strip()
        if _maintien_non_actionnable(msg):
            continue
        if msg and msg not in seen:
            messages.append(msg)
            seen.add(msg)

    if "net_superieur_brut" not in _codes_alertes_baremes(payslip_data):
        brut_f = _brut_reference_net_depuis_bulletin(payslip_data)
        net = payslip_data.get("net_a_payer")
        try:
            net_f = float(net) if net is not None else None
        except (TypeError, ValueError):
            net_f = None
        if brut_f is not None and net_f is not None:
            for alerte in controle_net_superieur_brut(brut_f, net_f):
                msg = str(alerte.get("message") or "").strip()
                if msg and msg not in seen:
                    messages.append(msg)
                    seen.add(msg)

    if CODE_ALERTE_NET_NEGATIF not in _codes_alertes_baremes(payslip_data):
        msg = message_net_negatif_du_bulletin(payslip_data)
        if msg and msg not in seen:
            messages.append(msg)
            seen.add(msg)
    return messages


def message_net_negatif_du_bulletin(payslip_data: Dict[str, Any]) -> Optional[str]:
    """Message « net à payer négatif » du bulletin, ou None si le net est ≥ 0."""
    try:
        net = float(payslip_data.get("net_a_payer"))
    except (TypeError, ValueError):
        return None
    if net > -0.005:
        return None
    en_tete = payslip_data.get("en_tete") or {}
    if not isinstance(en_tete, dict):
        en_tete = {}
    try:
        annee = int(en_tete.get("annee")) if en_tete.get("annee") else None
        mois = int(en_tete.get("mois")) if en_tete.get("mois") else None
    except (TypeError, ValueError):
        annee = mois = None
    return message_net_negatif(round(net, 2), annee, mois)


def extraire_alertes_rh_depuis_bulletin(
    payslip_data: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Agrège les alertes moteur paie pour affichage RH (API / anomalies).

    Une alerte de repli (``replis.alerte_de_repli`` : une lecture ou une écriture
    a échoué, le bulletin peut être faux) garde ``"repli": True`` : la validation
    groupée l'écarte comme une alerte critique (VALID-PRETS, relecture du 04/12).
    """
    out: List[Dict[str, Any]] = []

    for raw in payslip_data.get("alertes_baremes") or []:
        if not isinstance(raw, dict):
            continue
        code = str(raw.get("code") or "")
        if code in _ALERT_CODES_NON_ACTIONNABLES_LISTE or alerte_du_dixieme_masquee(code, payslip_data):
            continue
        msg = _rh_alert_message(raw)
        if not msg:
            continue
        alerte: dict[str, Any] = {
            "source": "moteur_paie",
            "code": str(raw.get("code") or "alerte_paie"),
            "severite": "bloquant" if raw.get("critique") else "avertissement",
            "message": msg,
        }
        if raw.get("repli") is True:
            alerte["repli"] = True
        out.append(alerte)

    synthese = payslip_data.get("synthese_net") or {}
    if isinstance(synthese, dict):
        for msg in synthese.get("alertes_maintien") or []:
            text = str(msg).strip()
            if text and not _maintien_non_actionnable(text):
                out.append(
                    {
                        "source": "maintien_salaire",
                        "code": "maintien_salaire",
                        "severite": "avertissement",
                        "message": text,
                    }
                )

    return out
