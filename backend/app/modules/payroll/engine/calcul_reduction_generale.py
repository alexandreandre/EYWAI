# moteur_paie/calcul_reduction_generale.py

from __future__ import annotations

import unicodedata

from datetime import date

from app.core.logging import get_logger, log_payroll_debug

from .cotisations_rubriques import enrichir_ligne_cotisation

from typing import Any

from app.modules.payroll.engine.contexte import ContextePaie
from app.modules.payroll.engine import legal_constants as lc
from app.modules.payroll.engine.smic import paliers_du_smic, smic_horaire_au
from app.modules.payroll.engine.corrections_manuelles import corriger_la_reduction_generale, journal_du_contexte

# Note: Ce module suppose l'existence d'un objet "contexte" qui contient
# les informations de l'employé, de l'entreprise et les barèmes/taux.


logger = get_logger("modules.payroll.engine.calcul_reduction_generale")

def _calculer_parametre_T(contexte: ContextePaie) -> float:
    """
    Calcule dynamiquement le paramètre T en additionnant les taux de cotisations
    patronales concernées par la réduction générale.

    Cette méthode est plus robuste qu'un T hardcodé car elle s'adapte
    aux changements de législation si le fichier cotisations.json est à jour.
    """
    taux_a_sommer = {}
    cotisations_data = contexte.baremes.get("cotisations", {}).get("cotisations", [])

    # On convertit la liste en dictionnaire pour un accès facile par ID
    catalogue_cotisations = {c["id"]: c for c in cotisations_data}

    # 1. Taux fixes
    taux_a_sommer["maladie"] = catalogue_cotisations.get(
        "securite_sociale_maladie", {}
    ).get("patronal_reduit", 0.0)
    taux_a_sommer["allocations_familiales"] = catalogue_cotisations.get(
        "allocations_familiales", {}
    ).get("patronal_reduit", 0.0)
    taux_a_sommer["vieillesse_plaf"] = catalogue_cotisations.get(
        "retraite_secu_plafond", {}
    ).get("patronal", 0.0)
    taux_a_sommer["vieillesse_deplaf"] = catalogue_cotisations.get(
        "retraite_secu_deplafond", {}
    ).get("patronal", 0.0)
    taux_a_sommer["csa"] = catalogue_cotisations.get("csa", {}).get("patronal", 0.0)
    taux_a_sommer["chomage"] = catalogue_cotisations.get("assurance_chomage", {}).get(
        "patronal", 0.0
    )

    # 2. Taux de retraite complémentaire (T1 uniquement)
    taux_a_sommer["retraite_comp_t1"] = catalogue_cotisations.get(
        "retraite_comp_t1", {}
    ).get("patronal", 0.0)
    taux_a_sommer["ceg_t1"] = catalogue_cotisations.get("ceg_t1", {}).get(
        "patronal", 0.0
    )

    # 3. Taux variables selon l'entreprise
    effectif = contexte.effectif
    fnal_taux = catalogue_cotisations.get("fnal", {}).get("patronal", {})
    if effectif >= lc.SEUIL_EFFECTIF_FNAL:
        taux_a_sommer["fnal"] = fnal_taux.get("taux_50_et_plus", 0.0)
    else:
        taux_a_sommer["fnal"] = fnal_taux.get("taux_moins_50", 0.0)

    # 4. Taux AT/MP (spécifique à l'entreprise/employé)
    # Il est essentiel que ce taux soit correctement renseigné.
    taux_at_mp = contexte.entreprise.get("parametres_paie", {}).get("taux_at_mp", 0.0)
    if not taux_at_mp:
        logger.warning("AVERTISSEMENT: Le taux AT/MP n'est pas défini. La réduction générale sera sous-évaluée.")
    taux_a_sommer["at_mp"] = taux_at_mp

    parametre_T = sum(taux_a_sommer.values())

    # Le T est plafonné à une valeur maximale (en 2025, 0.3333 pour un taux AT/MP de 1.50%).
    # On peut ajouter un plafond de sécurité si nécessaire, mais le calcul dynamique est la norme.

    log_payroll_debug(logger, f'DEBUG [Réduction]: Calcul du paramètre T = {parametre_T:.6f}')
    return parametre_T


# Dans moteur_paie/calcul_reduction_generale.py


CODE_SMIC_REFERENCE_DIFFERE = "smic_reference_reduction_differe"
CODE_SMIC_REFERENCE_ANNEE_INCONNUE = "smic_reference_reduction_annee_inconnue"
CODE_SMIC_REFERENCE_ABSENT = "smic_reference_reduction_absent"


def _paliers_du_smic(baremes: dict[str, Any]) -> list[tuple[date, float]]:
    """Les paliers lisibles de `smic.historique` : (date d'effet, SMIC horaire)."""
    return paliers_du_smic({"smic": baremes.get("smic") or {}})


def smic_horaire_au_1er_janvier(baremes: dict[str, Any], annee: int) -> float | None:
    """SMIC horaire du palier daté du 1er janvier `annee` dans `smic.historique`.

    Le SMIC est revalorisé chaque 1er janvier : l'historique doit porter un palier
    daté de ce jour. None s'il n'y est pas : la réduction se calcule alors sur un
    SMIC de repli, signalé (voir `_smic_de_repli`).
    """
    premier_janvier = date(annee, 1, 1)
    valeur = None
    for debut, montant in _paliers_du_smic(baremes):
        if debut == premier_janvier:
            valeur = montant
    return valeur


def _smic_de_repli(baremes: dict[str, Any], annee: int) -> float:
    """Le SMIC connu le plus proche de celui du 1er janvier `annee`, faute de palier.

    D'abord la clé dédiée du barème de la réduction (`smic_reference_horaire`,
    mise à jour à la main avec son année), puis le palier en vigueur au 1er
    janvier (le dernier daté d'avant), puis le SMIC courant. 0 si rien.
    """
    config_red = baremes.get("reduction_generale") or {}
    try:
        cle = float(config_red.get("smic_reference_horaire") or 0.0)
    except (TypeError, ValueError):
        cle = 0.0
    if cle > 0:
        return cle
    premier_janvier = date(annee, 1, 1)
    anterieurs = [p for p in _paliers_du_smic(baremes) if p[0] < premier_janvier]
    if anterieurs:
        return max(anterieurs)[1]
    smic = baremes.get("smic") or {}
    try:
        return float(smic.get("smic_horaire_brut") or smic.get("cas_general") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _ajouter_alerte_unique(contexte: ContextePaie, alerte: dict[str, Any]) -> None:
    """Ajoute l'alerte au bulletin, une seule fois par code."""
    alertes = getattr(contexte, "alertes_baremes", None)
    if not isinstance(alertes, list):
        alertes = []
        contexte.alertes_baremes = alertes
    if any(isinstance(a, dict) and a.get("code") == alerte["code"] for a in alertes):
        return
    alertes.append(alerte)


def _signaler_smic_de_repli(contexte: ContextePaie, smic_horaire: float, annee: int) -> None:
    """Alerte : la réduction générale part d'un SMIC de repli, à vérifier.
    `annee` : celle du SMIC cherché."""
    _ajouter_alerte_unique(
        contexte,
        {
            "code": CODE_SMIC_REFERENCE_ABSENT,
            "critique": False,
            "severity": "warning",
            "message": (
                f"SMIC du 1er janvier {annee} absent de l'historique : réduction "
                f"générale calculée sur {_montant_fr(smic_horaire)} € de l'heure, "
                "à vérifier."
            ),
        },
    )


def _signaler_annee_du_smic_inconnue(
    contexte: ContextePaie, smic_horaire: float, annee: int
) -> None:
    """Alerte : Martine ne sait pas encore quel SMIC le décret retient pour `annee`."""
    _ajouter_alerte_unique(
        contexte,
        {
            "code": CODE_SMIC_REFERENCE_ANNEE_INCONNUE,
            "critique": False,
            "severity": "warning",
            "message": (
                f"Réduction générale de {annee} : le décret qui fixe son SMIC de référence "
                f"n'est pas encore entré dans Martine. Elle est calculée sur le SMIC du "
                f"1er janvier {annee} ({_montant_fr(smic_horaire)} €), à vérifier."
            ),
        },
    )


def smic_de_reference_pour_explication(contexte: Any, annee: int | None) -> float | None:
    """Le SMIC que la RGDU de `annee` retient, pour l'expliquer au bulletin.

    None avant la RGDU (Fillon : SMIC courant) ou sans palier au 1er janvier :
    l'explication n'affirme rien qu'elle ne sait.
    """
    if not annee or int(annee) < lc.ANNEE_BASCULE_RGDU:
        return None
    try:
        return smic_horaire_au_1er_janvier(
            getattr(contexte, "baremes", None) or {}, lc.annee_du_smic_de_la_reduction(int(annee))
        )
    except Exception:  # noqa: BLE001 — une explication, jamais un échec du bulletin
        return None


def _signaler_cle_dediee_differente(
    contexte: ContextePaie, cle: Any, smic_1er_janvier: float, annee: int
) -> None:
    """Alerte (une par bulletin) si `smic_reference_horaire` diffère de l'historique."""
    try:
        valeur_cle = float(cle)
    except (TypeError, ValueError):
        return
    if round(valeur_cle, 4) == round(smic_1er_janvier, 4):
        return
    _ajouter_alerte_unique(
        contexte,
        {
            "code": CODE_SMIC_REFERENCE_DIFFERE,
            "critique": False,
            "severity": "warning",
            "message": (
                "Réduction générale : le SMIC de référence saisi dans son barème "
                f"({_montant_fr(valeur_cle)} €) diffère du SMIC au 1er janvier {annee} "
                f"de l'historique du SMIC ({_montant_fr(smic_1er_janvier)} €). "
                f"Martine retient {_montant_fr(smic_1er_janvier)} €. "
                "À vérifier avant de valider ce bulletin."
            ),
        }
    )


def _smic_horaire_de_reference(contexte: ContextePaie) -> float:
    """SMIC horaire de référence de la réduction générale du bulletin.

    RGDU (>= 2026) : celui du 1er janvier de l'année que le décret retient
    (`lc.ANNEE_DU_SMIC_DE_LA_REDUCTION` : 2026 pour 2026 et pour 2027 ;
    service-public F24542 : « 3 × SMIC calculé pour un an, valeur au 1er janvier
    2026 »), lu dans l'historique du SMIC [I12]. Une année que la table ne
    connaît pas encore prend son propre 1er janvier, avec une alerte. La clé `smic_reference_horaire` du barème
    de la réduction n'est alors qu'un contrôle.

    Sans palier au 1er janvier, pas de refus : janvier 2027 ne doit pas bloquer
    toute la paie pour une donnée oubliée (12/10/2026). La réduction se calcule
    sur le SMIC connu le plus proche (`_smic_de_repli`) et une alerte, au
    bulletin et dans la liste du mois, dit lequel.

    Fillon (< 2026) : clé dédiée, sinon le SMIC en vigueur à la fin de la
    période du bulletin (lecteur unique `engine.smic`, plus la valeur du jour).
    """
    config_red = contexte.baremes.get("reduction_generale", {}) or {}
    annee = getattr(contexte, "year", None) or lc.ANNEE_BASCULE_RGDU
    if annee >= lc.ANNEE_BASCULE_RGDU:
        annee_du_smic = lc.annee_du_smic_de_la_reduction(annee)
        smic_horaire = smic_horaire_au_1er_janvier(contexte.baremes, annee_du_smic)
        if smic_horaire is None:
            smic_horaire = _smic_de_repli(contexte.baremes, annee_du_smic)
            if smic_horaire > 0:
                _signaler_smic_de_repli(contexte, smic_horaire, annee_du_smic)
            return smic_horaire
        if annee not in lc.ANNEE_DU_SMIC_DE_LA_REDUCTION:
            _signaler_annee_du_smic_inconnue(contexte, smic_horaire, annee)
        cle = config_red.get("smic_reference_horaire")
        if cle is not None:
            _signaler_cle_dediee_differente(contexte, cle, smic_horaire, annee_du_smic)
        return smic_horaire
    fin_periode = getattr(contexte, "date_fin_periode", None) or date(int(annee), 12, 31)
    return float(
        config_red.get("smic_reference_horaire")
        or smic_horaire_au(contexte.baremes, fin_periode)
        or 0.0
    )


def _calculer_smic_de_reference_cumule(
    contexte: ContextePaie, heures_remunerees_cumulees: float
) -> float:
    """SMIC de référence cumulé = SMIC horaire de référence × heures rémunérées.

    Règle URSSAF : le SMIC de référence de la réduction est proportionnel aux
    heures rémunérées, **majorées des heures supplémentaires et complémentaires**
    (comptées au taux normal). On multiplie donc directement un SMIC horaire par
    le total des heures rémunérées cumulées — valable pour temps plein, 39 h ou
    temps partiel (pas de dénominateur `duree_hebdo`, qui faussait le taux
    horaire effectif pour les contrats ≠ 35 h).

    Le SMIC horaire de référence : voir `_smic_horaire_de_reference`.
    """
    smic_horaire = _smic_horaire_de_reference(contexte)
    if smic_horaire <= 0:
        raise ValueError("SMIC horaire de référence introuvable pour la réduction.")

    smic_reference_cumule = round(smic_horaire * heures_remunerees_cumulees, 2)

    log_payroll_debug(
        logger,
        f"DEBUG [Réduction]: SMIC de référence cumulé = {smic_reference_cumule:.2f} € "
        f"(pour {heures_remunerees_cumulees:.2f}h)",
    )

    return smic_reference_cumule


def calculer_coefficient_rgdu(
    brut_cumule: float,
    smic_ref_cumule: float,
    *,
    tmin: float,
    tdelta: float,
    p: float,
    point_sortie: float = 3.0,
) -> tuple[float, dict[str, Any]]:
    """Coefficient de la Réduction Générale Dégressive Unique (RGDU, >= 2026).

    Formule officielle (décret n°2025-887) :
        C = Tmin + (Tdelta × [ (1/2) × (point_sortie × SMIC / Brut − 1) ]^P)

    Bornage : plancher Tmin, plafond Tmax = Tmin + Tdelta, et **nullité par
    discontinuité dès `Brut >= point_sortie × SMIC`** (à 3 SMIC le crochet vaut 0,
    la formule donnerait Tmin et non 0 : la coupure est explicite). Arrondi 4 décimales.

    Fonction PURE : source unique consommée par le moteur ET la page diagnostic
    super-admin (pas de duplication de formule).

    Retourne `(coefficient, detail)` où `detail` documente chaque étape pour l'UI.
    """
    tmax = round(tmin + tdelta, 4)
    seuil_sortie = round(point_sortie * smic_ref_cumule, 2)
    detail: dict[str, Any] = {
        "formule_complete": (
            "C = Tmin + (Tdelta × [ (1/2) × (point_sortie × SMIC / Brut − 1) ]^P)"
        ),
        "tmin": tmin,
        "tdelta": tdelta,
        "p": p,
        "point_sortie": point_sortie,
        "tmax": tmax,
        "smic_ref_cumule": round(smic_ref_cumule, 2),
        "seuil_sortie": round(seuil_sortie, 2),
        "brut_cumule": round(brut_cumule, 2),
    }

    if smic_ref_cumule <= 0 or brut_cumule <= 0:
        detail["resultat"] = "Brut ou SMIC nul → coefficient 0"
        detail["coefficient_C_final"] = 0.0
        return 0.0, detail

    if round(brut_cumule, 2) >= seuil_sortie:
        detail["condition"] = (
            f"Brut cumulé ({brut_cumule:.2f}) ≥ {point_sortie} × SMIC "
            f"({seuil_sortie:.2f})"
        )
        detail["resultat"] = "Non éligible (discontinuité au point de sortie) → 0"
        detail["coefficient_C_final"] = 0.0
        return 0.0, detail

    crochet = 0.5 * (seuil_sortie / brut_cumule - 1)
    crochet_puissance = crochet ** p
    coefficient_brut = tmin + tdelta * crochet_puissance
    coefficient = round(min(coefficient_brut, tmax), 4)

    detail["etape_crochet"] = {
        "calcul": "(1/2) × (point_sortie × SMIC / Brut − 1)",
        "valeur": f"0.5 × ({point_sortie} × {smic_ref_cumule:.2f} / {brut_cumule:.2f} − 1)",
        "resultat": round(crochet, 6),
    }
    detail["etape_puissance"] = {
        "calcul": "crochet ^ P",
        "valeur": f"{crochet:.6f} ^ {p}",
        "resultat": round(crochet_puissance, 6),
    }
    detail["coefficient_avant_plafond"] = round(coefficient_brut, 6)
    detail["plafond_applique"] = coefficient_brut > tmax
    detail["coefficient_C_final"] = coefficient
    return coefficient, detail


#: Prime du catalogue : le maintien de salaire dû pour des mois d'arrêt, payé plus tard.
PRIME_RAPPEL_MAINTIEN = "rappel_maintien_salaire"


def heures_retablies_par_les_rappels_de_maintien(
    primes: Any, heures_mois_complet: float, salaire_mois_complet: float
) -> float:
    """Heures de SMIC de référence que les rappels de maintien du mois rétablissent.

    Un arrêt sort du SMIC à proportion du salaire que l'employeur n'a pas maintenu
    (CSS D241-7, IV, 5e alinéa). Payé plus tard, le maintien en rétablit la part, le
    mois où la paie en tient compte (BOSS, allègements généraux, § 800) : heures d'un
    mois complet × rappel ÷ salaire d'un mois complet. Quadra fait de même (Comitech,
    septembre 2026). Sans ces heures, le rappel entrait au brut seul et la réduction
    baissait, jusqu'à se rembourser (M.G., octobre 2026 : −606,28 € au lieu de
    +1 524,86 €). Un trop-versé repris (rappel négatif) les retire.
    """
    rappels = sum(
        float(p.get("montant") or 0.0)
        for p in primes or []
        if isinstance(p, dict) and p.get("prime_id") == PRIME_RAPPEL_MAINTIEN
    )
    if not rappels or salaire_mois_complet <= 0 or heures_mois_complet <= 0:
        return 0.0
    return round(heures_mois_complet * rappels / salaire_mois_complet, 2)


CODE_ALERTE_RAPPEL_PRIME_LIBRE = "rappel_maintien_prime_libre"


def _sans_accent(texte: str) -> str:
    return unicodedata.normalize("NFKD", texte).encode("ascii", "ignore").decode().lower()


def _ressemble_a_un_rappel_de_maintien(libelle: str) -> bool:
    mots = _sans_accent(libelle)
    return "maintien" in mots and ("rappel" in mots or "regul" in mots)


def signaler_rappels_de_maintien_en_prime_libre(contexte: Any, primes: Any) -> None:
    """Une prime libre au libellé de rappel de maintien : la réduction générale baisse sans le dire.

    Seule la prime du catalogue rétablit les heures de SMIC (`heures_retablies_par_les_rappels_de_maintien`) ;
    sous un libellé libre, le rappel entre au brut seul. Alerte seule : le montant ne change pas.
    """
    libelles = sorted(
        {
            str(p.get("libelle"))
            for p in primes or []
            if isinstance(p, dict)
            and p.get("prime_id") != PRIME_RAPPEL_MAINTIEN
            and _ressemble_a_un_rappel_de_maintien(str(p.get("libelle") or ""))
        }
    )
    if not libelles:
        return
    _ajouter_alerte_unique(
        contexte,
        {
            "code": CODE_ALERTE_RAPPEL_PRIME_LIBRE,
            "critique": False,
            "severity": "warning",
            "message": (
                f"« {', '.join(libelles)} » ressemble à un rappel de maintien saisi en prime libre : "
                "le rappel entre au brut sans ses heures de SMIC, et la réduction générale baisse. "
                "Si c'en est un, choisissez « Rappel de maintien de salaire » dans le catalogue "
                "des primes. À vérifier avant de valider ce bulletin."
            ),
        },
    )


#: Prime du catalogue : indemnités complémentaires de prévoyance versées par la paie
#: pendant un arrêt, pour leur part soumise (celle que l'employeur finance).
PRIME_IJ_PREVOYANCE = "ij_complementaires_prevoyance"

CODE_ALERTE_IJ_PREVOYANCE_PRIME_LIBRE = "ij_prevoyance_prime_libre"


def ij_complementaires_de_prevoyance(primes: Any) -> float:
    """Indemnités complémentaires de prévoyance du mois, à compter comme un maintien.

    Le SMIC d'un mois d'arrêt est corrigé du rapport entre la rémunération due au
    titre du mois et celle d'un mois de présence (CSS D241-7, IV, 5e alinéa). Les
    indemnités complémentaires entrent dans la première dès que l'employeur finance
    la prévoyance, même quand l'organisme les paie (BOSS, allègements généraux, mise
    à jour du 1er juillet 2024) : elles rendent les heures de l'arrêt comme un
    maintien. Quadra fait de même (Cartol, janvier à avril 2026 : 28,09 h de SMIC
    retenues pour 391,82 € de prévoyance). Sans elles, octobre 2026 remboursait toute
    la réduction de l'année d'une salariée en arrêt : +107,52 € au lieu de −389,08 €.
    """
    return round(
        sum(
            float(p.get("montant") or 0.0)
            for p in primes or []
            if isinstance(p, dict) and p.get("prime_id") == PRIME_IJ_PREVOYANCE
        ),
        2,
    )


def signaler_ij_prevoyance_en_prime_libre(contexte: Any, primes: Any) -> None:
    """Une prime libre soumise au libellé de prévoyance : la réduction générale baisse sans le dire.

    Seule la prime du catalogue compte dans le rapport des salaires
    (`ij_complementaires_de_prevoyance`). Alerte seule : le montant ne change pas.
    """
    libelles = sorted(
        {
            str(p.get("libelle"))
            for p in primes or []
            if isinstance(p, dict)
            and p.get("prime_id") != PRIME_IJ_PREVOYANCE
            and "prevoyance" in _sans_accent(str(p.get("libelle") or ""))
        }
    )
    if not libelles:
        return
    _ajouter_alerte_unique(
        contexte,
        {
            "code": CODE_ALERTE_IJ_PREVOYANCE_PRIME_LIBRE,
            "critique": False,
            "severity": "warning",
            "message": (
                f"« {', '.join(libelles)} » ressemble à des indemnités de prévoyance saisies en "
                "prime libre : elles entrent au brut sans rendre les heures de SMIC de l'arrêt, et "
                "la réduction générale baisse. Si ce sont elles, choisissez « Indemnités "
                "complémentaires de prévoyance (part soumise) » dans le catalogue des primes. "
                "À vérifier avant de valider ce bulletin."
            ),
        },
    )


def heures_reduction_forfait_jours(
    jours_du_forfait: float, rapport_salaires: float = 1.0
) -> float:
    """Heures du SMIC de référence d'un mois, pour un salarié au forfait annuel en jours.

    CSS D241-7, IV, 3e alinéa, et BOSS (allègements généraux, § 860) : le SMIC
    annuel est « corrigé du rapport entre le nombre de jours prévu au forfait du
    salarié, et 218 jours ». Un mois complet vaut donc la durée légale mensuelle
    (35 × 52 / 12 = 151,67 h) × jours du forfait / 218 : 150,28 h pour 216 jours,
    comme le compte Quadra. Le nombre de jours travaillés dans le mois n'y entre
    pas ; un forfait n'est jamais compté au-delà de 218 jours (pas de majoration
    pour des jours de repos rachetés, § 860).

    `rapport_salaires` corrige le mois d'une absence non payée, d'un arrêt sans
    maintien intégral ou d'une entrée/sortie en cours de mois (D241-7, IV,
    5e alinéa ; voir `rapport_salaires_forfait_jours`). Il est borné à [0, 1].
    """
    jours = float(jours_du_forfait or 0.0)
    if jours <= 0:
        raise ValueError(
            "Nombre de jours du forfait inconnu : la réduction générale d'un "
            "salarié au forfait jours ne peut pas être calculée."
        )
    jours = min(jours, lc.JOURS_FORFAIT_LEGAL)
    rapport = min(1.0, max(0.0, float(rapport_salaires)))
    heures_mois_complet = (lc.DUREE_LEGALE_HEBDO * 52) / 12 * jours / lc.JOURS_FORFAIT_LEGAL
    return round(heures_mois_complet * rapport, 2)


def rapport_salaires_forfait_jours(
    salaire_du_forfait: float,
    retenues_d_absence: float,
    maintien_employeur: float,
) -> float:
    """Rapport des salaires du mois d'un salarié au forfait jours, borné à [0, 1].

    D241-7, IV, 5e alinéa : le SMIC du mois est corrigé du rapport entre la
    rémunération due au titre du mois et celle qui aurait été due si le salarié
    avait été présent tout le mois, hors éléments non affectés par l'absence.
    Pour un forfait jours, la seconde est le salaire du forfait ; la première en
    retire les retenues d'absence non payée, d'arrêt et d'entrée ou de sortie, et
    y rajoute le maintien versé par l'employeur (les IJSS subrogées n'y entrent
    pas, BOSS § 790). Les primes, rappels et indemnités de rupture ne sont
    affectés par aucune absence : ils restent hors du rapport. Les congés payés
    sont payés (retenue compensée par l'indemnité) : ils ne réduisent rien
    (BOSS § 630), l'appelant ne les compte donc pas dans les retenues.
    """
    salaire = float(salaire_du_forfait or 0.0)
    if salaire <= 0:
        return 0.0
    du_au_titre_du_mois = (
        salaire - float(retenues_d_absence or 0.0) + float(maintien_employeur or 0.0)
    )
    return min(1.0, max(0.0, du_au_titre_du_mois / salaire))


class OuvertureReductionIncomplete(ValueError):
    """Cumuls repris sans heures alors qu'une réduction a déjà été appliquée.

    `ValueError` : les générateurs la rendent telle quelle à l'écran (refus 400).
    """


def _montant_fr(montant: float) -> str:
    return f"{montant:,.2f}".replace(",", " ").replace(".", ",")


def _verifier_cumuls_coherents(
    brut_cumule: float, heures_cumulees: float, reduction_deja_appliquee: float
) -> None:
    """Refuse un cumul d'heures vide quand une réduction a déjà été appliquée.

    Une réduction cumulée suppose un SMIC de référence cumulé, donc des heures.
    Un solde d'ouverture repris sans elles (cas d'un forfait jours chez Quadra,
    qui n'imprime pas d'heures) ferait conclure la formule annualisée à plus de
    3 SMIC : le bulletin rembourserait toute la réduction de l'année. Mieux vaut
    ne pas le calculer et dire pourquoi.
    """
    if brut_cumule > 0 and heures_cumulees <= 0 and reduction_deja_appliquee > 0:
        raise OuvertureReductionIncomplete(
            "Réduction générale : les cumuls du mois précédent portent "
            f"{_montant_fr(reduction_deja_appliquee)} € de réduction déjà appliquée "
            f"sur {_montant_fr(brut_cumule)} € de brut, mais aucune heure de SMIC de "
            "référence. Calculé ainsi, ce bulletin rembourserait toute la réduction "
            "de l'année. Le bulletin n'est pas calculé : il faut d'abord compléter "
            "les heures de la réduction générale dans le solde d'ouverture repris."
        )


#: Base de la réduction posée par une reprise (solde d'ouverture), pour que la
#: régularisation reparte de celle de l'ancien logiciel et non des cumuls imprimés :
#: - `reduction_generale_depuis_mois` : premier mois qu'il a fait entrer dans sa
#:   régularisation (l'explication de la ligne le nomme) ;
#: - `brut_hors_reduction_generale` : le brut des mois d'avant, qu'il en a laissés hors ;
#: - `heures_hors_reduction_generale` : les heures à retirer de la base pour retrouver
#:   celle de l'ancien logiciel : celles des mois d'avant, et l'écart entre le « Cumul
#:   heures » imprimé et les heures de SMIC qu'il a réellement retenues. Négatif quand
#:   il en a retenu plus que le cumul imprimé (arrêt payé en maintien) : la base gagne
#:   alors ces heures. La lecture ne descend jamais sous zéro.
#: Absents partout ailleurs. Effacés en janvier : ils ne valent que pour l'année de
#: la reprise.
CLE_DEPART_REDUCTION = "reduction_generale_depuis_mois"
CLE_BRUT_HORS_REDUCTION = "brut_hors_reduction_generale"
CLE_HEURES_HORS_REDUCTION = "heures_hors_reduction_generale"
CLES_POINT_DE_DEPART_REDUCTION = (
    CLE_DEPART_REDUCTION,
    CLE_BRUT_HORS_REDUCTION,
    CLE_HEURES_HORS_REDUCTION,
)

#: Prime de partage de la valeur versée dans l'année civile, part exonérée : elle
#: entre dans la rémunération de la réduction (CSS L241-13, III ; BOSS § 170 et
#: § 200, au mois de son versement ; règle R-B1) sans être du brut soumis. La
#: part au-delà du plafond est déjà dans le brut. Remise à zéro en janvier.
#: Distincte de `ppv_reduction_generale`, la trace de la reprise du 01/11/2026
#: (PPV de Quadra posée par un `brut_hors_reduction_generale` négatif).
CLE_PPV_ANNEE = "ppv_annee_civile"
#: La part de la ligne du mois que le cumul ajoute à `ppv_annee_civile`.
CLE_PPV_DU_MOIS = "ppv_du_mois"


def _lire_cumuls_precedents(contexte: ContextePaie) -> tuple[float, float, float]:
    """Lit les cumuls (brut, heures rémunérées, réduction déjà appliquée) du mois N-1.

    La régularisation progressive de la réduction générale se calcule sur l'ANNÉE
    CIVILE. Or le générateur lit délibérément décembre N-1 quand il produit
    janvier, et aucun de ces trois compteurs n'est remis à zéro à l'écriture.
    Sans la garde de janvier ci-dessous, le coefficient partirait du brut de toute
    l'année précédente, et la réduction déjà appliquée l'an dernier serait
    soustraite de celle du mois : le bulletin de janvier rembourserait la
    réduction de l'année entière.

    Même garde que `calcul_cotisations._cumul_agirc_arrco_debut_mois` et
    `calcul_net._cumul_hs_exonerees_ir_debut_mois`, qui l'avaient déjà pour leurs
    propres compteurs d'année civile.

    Le brut est `brut_annee_civile`, remis à zéro en janvier comme les heures et
    la réduction : `brut_total` porte aussi l'année d'avant (précarité, dixième
    des congés), et février aurait remboursé la réduction de janvier. Les cumuls
    écrits avant ce compteur (reprise, septembre 2026) n'ont que `brut_total`,
    qui est alors le cumul de l'année civile 2026.
    """
    if getattr(contexte, "month", None) == 1:
        return 0.0, 0.0, 0.0
    if contexte.cumuls is None:
        contexte.cumuls = {}
    cumuls_precedents = (
        contexte.cumuls.get("cumuls", {}) if isinstance(contexte.cumuls, dict) else {}
    )
    brut_cumule = cumuls_precedents.get(
        "brut_annee_civile", cumuls_precedents.get("brut_total", 0.0)
    )
    brut_cumule = float(brut_cumule or 0.0) + float(cumuls_precedents.get(CLE_PPV_ANNEE) or 0.0)
    heures_cumulees = cumuls_precedents.get("heures_remunerees", 0.0)
    reduction_deja_appliquee = abs(
        cumuls_precedents.get("reduction_generale_patronale", 0.0)
    )
    # Base posée par une reprise : la régularisation repart de celle de l'ancien
    # logiciel (Comitech : rien en janvier, heures de SMIC qu'il a retenues). Les
    # cumuls imprimés, eux, restent les siens. Voir CLES_POINT_DE_DEPART_REDUCTION.
    brut_hors = cumuls_precedents.get(CLE_BRUT_HORS_REDUCTION)
    heures_hors = cumuls_precedents.get(CLE_HEURES_HORS_REDUCTION)
    if brut_hors or heures_hors:
        brut_cumule = max(0.0, float(brut_cumule or 0.0) - float(brut_hors or 0.0))
        heures_cumulees = max(0.0, float(heures_cumulees or 0.0) - float(heures_hors or 0.0))
    return brut_cumule, heures_cumulees, reduction_deja_appliquee


def _resultat_remboursement_seul(
    salaire_brut_mois: float, reduction_deja_appliquee: float
) -> dict[str, Any] | None:
    """Ligne de remboursement quand plus aucune réduction n'est due (régularisation)."""
    if reduction_deja_appliquee <= 0:
        return None
    return enrichir_ligne_cotisation(
        {
            "libelle": "Réduction générale de cotisations patronales",
            "base": salaire_brut_mois,
            "taux_salarial": None,
            "montant_salarial": 0.0,
            "taux_patronal": None,
            # Remboursement : montant patronal positif (annule le cumul déjà appliqué).
            "montant_patronal": round(reduction_deja_appliquee, 2),
            "valeur_cumulative_a_enregistrer": 0.0,
        },
        coti_id="reduction_generale",
    )


def calculer_reduction_generale(
    contexte: ContextePaie,
    salaire_brut_mois: float,
    heures_remunerees_mois: float,
    ppv_mois: float = 0.0,
) -> dict[str, Any] | None:
    """Réduction générale des cotisations patronales avec régularisation progressive.

    Garde-fou par période (`contexte.year`) :
      - `year < 2026` → ancienne réduction Fillon (RGCP) conservée à l'identique ;
      - `year >= 2026` → Réduction Générale Dégressive Unique (RGDU).

    On n'applique jamais une formule structurellement fausse à une période antérieure.

    Args:
        contexte: L'objet contexte (barèmes, cumuls, effectif, year).
        salaire_brut_mois: Le salaire brut du mois en cours.
        heures_remunerees_mois: Le total des heures du mois qui entrent dans le
                               calcul du SMIC de référence (travail, HS, CP, etc.).
        ppv_mois: La part exonérée de la prime de partage de la valeur versée ce
                  mois, hors du brut soumis (voir CLE_PPV_ANNEE).
    """
    annee = getattr(contexte, "year", None) or lc.ANNEE_BASCULE_RGDU
    if getattr(contexte, "is_stagiaire", False):
        return None
    if annee < lc.ANNEE_BASCULE_RGDU:
        ligne = _calculer_reduction_fillon(contexte, salaire_brut_mois, heures_remunerees_mois)
    else:
        ligne = _calculer_reduction_rgdu(
            contexte, salaire_brut_mois, heures_remunerees_mois, ppv_mois
        )
    # Corrigée à la main par son montant : son cumul enregistre la réduction
    # réellement appliquée, et le mois suivant régularise depuis là (spec § 6).
    journal = journal_du_contexte(contexte)
    if journal is None or ligne is None:
        return ligne
    return corriger_la_reduction_generale(ligne, journal, _lire_cumuls_precedents(contexte)[2])


def _assiette_de_la_reduction(
    contexte: ContextePaie, brut_cumule: float, ppv_mois: float = 0.0
) -> float:
    """La rémunération que le coefficient multiplie, depuis celle qui le fait.

    Les deux sont les mêmes jusqu'en 2026 ; dès 2027, la prime de partage de la
    valeur (celle du mois et celle déjà cumulée dans l'année) n'est plus que
    dans la seconde.
    """
    annee = getattr(contexte, "year", None) or lc.ANNEE_BASCULE_RGDU
    if annee < lc.ANNEE_PPV_HORS_ASSIETTE_DE_LA_REDUCTION:
        return brut_cumule
    ppv = float(ppv_mois or 0.0)
    if getattr(contexte, "month", None) != 1 and isinstance(contexte.cumuls, dict):
        ppv += float((contexte.cumuls.get("cumuls") or {}).get(CLE_PPV_ANNEE) or 0.0)
    return max(0.0, brut_cumule - ppv)


def _parametres_rgdu(contexte: ContextePaie, config: dict[str, Any]) -> dict[str, float]:
    tdelta_cfg = config.get("tdelta", {}) or {}
    if contexte.effectif >= lc.SEUIL_EFFECTIF_FNAL:
        tdelta = float(tdelta_cfg.get("fnal_50_et_plus", 0.0))
    else:
        tdelta = float(tdelta_cfg.get("fnal_moins_50", 0.0))
    return {
        "tmin": float(config.get("tmin", 0.0)),
        "tdelta": tdelta,
        "p": float(config.get("p", 1.75)),
        "point_sortie": float(config.get("point_sortie_smic", 3.0)),
    }


CODE_ALERTE_ECART_OUVERTURE = "ecart_ouverture_reduction_generale"


def ecart_d_ouverture_reduction(contexte: ContextePaie) -> dict[str, float] | None:
    """Réduction due à l'ouverture d'après les cumuls repris, moins celle déjà appliquée.

    Positif : le premier mois calculé rattrape de la réduction ; négatif : il en
    reprend. None hors RGDU, en janvier, ou sans base (ni brut ni heures repris).
    """
    annee = getattr(contexte, "year", None) or lc.ANNEE_BASCULE_RGDU
    if annee < lc.ANNEE_BASCULE_RGDU:
        return None
    config = contexte.baremes.get("reduction_generale", {}) or {}
    if not config or not config.get("actif", False):
        return None
    brut_prec, heures_prec, reduction_deja = _lire_cumuls_precedents(contexte)
    if brut_prec <= 0 or heures_prec <= 0:
        return None
    coefficient, _detail = calculer_coefficient_rgdu(
        brut_prec,
        _calculer_smic_de_reference_cumule(contexte, heures_prec),
        **_parametres_rgdu(contexte, config),
    )
    due = round(_assiette_de_la_reduction(contexte, brut_prec) * coefficient, 2)
    return {
        "brut": round(brut_prec, 2),
        "due": due,
        "deja": round(reduction_deja, 2),
        "ecart": round(due - reduction_deja, 2),
    }


def signaler_ecart_d_ouverture_au_premier_mois(
    contexte: ContextePaie, company_id: str | None, year: int, month: int
) -> None:
    """Le premier mois après la reprise : la régularisation anormale se voit sur le bulletin.

    Tolérance (arrondi) : max(1 €, brut cumulé × 0,0001), un palier du coefficient.
    Alerte seule : le montant du bulletin ne dépend pas de ce contrôle.
    """
    if not company_id:
        return
    from app.shared.reprise_paie import fin_de_la_reprise_au_premier_mois

    try:
        fin_reprise = fin_de_la_reprise_au_premier_mois(company_id, year, month)
        constat = ecart_d_ouverture_reduction(contexte) if fin_reprise else None
    except Exception:  # noqa: BLE001 - un contrôle n'empêche pas le bulletin
        logger.warning("Écart d'ouverture de la réduction non contrôlé", exc_info=True)
        return
    if not constat or abs(constat["ecart"]) < max(1.0, constat["brut"] * 0.0001):
        return
    sens = "rattrape" if constat["ecart"] > 0 else "reprend"
    _ajouter_alerte_unique(
        contexte,
        {
            "code": CODE_ALERTE_ECART_OUVERTURE,
            "critique": False,
            "severity": "warning",
            "message": (
                f"Réduction générale du premier mois après la reprise : d'après les cumuls repris au "
                f"{fin_reprise:%d/%m/%Y}, la réduction due serait de {_montant_fr(constat['due'])} €, "
                f"alors que l'ancien logiciel en a appliqué {_montant_fr(constat['deja'])} €. Ce bulletin "
                f"{sens} donc {_montant_fr(abs(constat['ecart']))} € en plus de la réduction du mois : "
                "vérifiez les heures et la réduction du solde d'ouverture. "
                "À vérifier avant de valider ce bulletin."
            ),
        },
    )


def _calculer_reduction_rgdu(
    contexte: ContextePaie,
    salaire_brut_mois: float,
    heures_remunerees_mois: float,
    ppv_mois: float = 0.0,
) -> dict[str, Any] | None:
    """Branche RGDU (>= 2026). Lit les paramètres scrapables dans payroll_config."""
    log_payroll_debug(logger, 'INFO: Calcul de la Réduction Générale (RGDU 2026)...')

    config = contexte.baremes.get("reduction_generale", {}) or {}
    brut_prec, heures_prec, reduction_deja = _lire_cumuls_precedents(contexte)

    # Dispositif absent ou explicitement désactivé (ex. abrogation) : aucune
    # réduction, mais on rembourse une éventuelle réduction déjà cumulée.
    if not config or not config.get("actif", False):
        log_payroll_debug(logger, 'INFO: RGDU inactive (absente ou actif=false).')
        return _resultat_remboursement_seul(salaire_brut_mois, reduction_deja)

    _verifier_cumuls_coherents(brut_prec, heures_prec, reduction_deja)

    ppv_mois = round(float(ppv_mois or 0.0), 2)
    brut_total_cumule = brut_prec + salaire_brut_mois + ppv_mois
    assiette_cumulee = _assiette_de_la_reduction(contexte, brut_total_cumule, ppv_mois)
    heures_total_cumulees = heures_prec + heures_remunerees_mois
    smic_reference_total_cumule = _calculer_smic_de_reference_cumule(
        contexte, heures_total_cumulees
    )

    coefficient_C, _detail = calculer_coefficient_rgdu(
        brut_total_cumule,
        smic_reference_total_cumule,
        **_parametres_rgdu(contexte, config),
    )

    reduction_totale_due = round(assiette_cumulee * coefficient_C, 2)
    montant_reduction_mois = reduction_totale_due - reduction_deja
    montant_final = -round(montant_reduction_mois, 2)

    log_payroll_debug(logger, f'DEBUG [RGDU]: Coeff = {coefficient_C} | Total dû = {reduction_totale_due:.2f} € | Mois = {montant_final} €')

    ligne = {
        "libelle": "Réduction générale de cotisations patronales",
        "base": salaire_brut_mois,
        "taux_salarial": None,
        "montant_salarial": 0.0,
        "taux_patronal": coefficient_C if coefficient_C > 0 else None,
        "montant_patronal": montant_final,
        "valeur_cumulative_a_enregistrer": reduction_totale_due,
        # SMIC retenu du mois, que la DSN déclare (S21.G00.79 type 01).
        "smic_reference_mois": _calculer_smic_de_reference_cumule(
            contexte, heures_remunerees_mois
        ),
    }
    if ppv_mois:
        ligne[CLE_PPV_DU_MOIS] = ppv_mois
    return enrichir_ligne_cotisation(ligne, coti_id="reduction_generale")


def _calculer_reduction_fillon(
    contexte: ContextePaie,
    salaire_brut_mois: float,
    heures_remunerees_mois: float,
) -> dict[str, Any] | None:
    """Ancienne réduction Fillon (RGCP), conservée pour les périodes < 2026.

    Méthode de régularisation progressive : C = (T / 0,6) × (1,6 × SMIC / brut − 1).
    """
    log_payroll_debug(logger, 'INFO: Calcul de la Réduction Générale (Fillon, période < 2026)...')

    # --- ÉTAPE 1 : Récupérer les données cumulées du mois précédent ---
    (
        brut_cumule_annee_N_1,
        heures_cumulees_annee_N_1,
        reduction_deja_appliquee_N_1,
    ) = _lire_cumuls_precedents(contexte)

    # --- ÉTAPE 2 : Calculer les nouveaux cumuls pour le mois en cours ---
    brut_total_cumule = brut_cumule_annee_N_1 + salaire_brut_mois
    heures_total_cumulees = heures_cumulees_annee_N_1 + heures_remunerees_mois

    # --- ÉTAPE 3 : Calculer les paramètres de la formule sur les cumuls ---
    parametre_T = _calculer_parametre_T(contexte)
    smic_reference_total_cumule = _calculer_smic_de_reference_cumule(
        contexte, heures_total_cumulees
    )

    # --- ÉTAPE 4 : Appliquer la formule de la réduction générale sur les cumuls ---
    seuil_eligibilite_cumule = 1.6 * smic_reference_total_cumule

    if brut_total_cumule >= seuil_eligibilite_cumule:
        log_payroll_debug(logger, f'INFO: Brut cumulé ({brut_total_cumule:.2f} €) >= 1.6 * SMIC cumulé ({seuil_eligibilite_cumule:.2f} €). La réduction totale est de 0.')
        # S'il y a eu une réduction les mois précédents, il faut la "rembourser".
        montant_reduction_mois = -reduction_deja_appliquee_N_1
        coefficient_C = 0.0
        reduction_totale_due = (
            0.0  # LIGNE CORRIGÉE : Initialise la variable dans ce cas
        )

    else:
        # Formule : C = (T / 0,6) × ([1,6 × SMIC cumulé / Rémunération brute cumulée] - 1)
        if brut_total_cumule == 0:
            return None  # Division par zéro, pas de salaire, pas de réduction.

        coefficient_C = (parametre_T / 0.6) * (
            (seuil_eligibilite_cumule / brut_total_cumule) - 1
        )
        coefficient_C = min(
            max(0, coefficient_C), parametre_T
        )  # Le coefficient est borné entre 0 et T

        reduction_totale_due = brut_total_cumule * coefficient_C

        # --- ÉTAPE 5 : Calculer la réduction du mois par différence ---
        montant_reduction_mois = reduction_totale_due - reduction_deja_appliquee_N_1

    montant_final = -round(montant_reduction_mois, 2)

    log_payroll_debug(logger, f'DEBUG [Réduction]: Coeff C cumulé = {coefficient_C:.6f} | Réduction totale due = {reduction_totale_due:.2f} €')
    log_payroll_debug(logger, f'DEBUG [Réduction]: Déjà appliqué = {reduction_deja_appliquee_N_1:.2f} € | Montant du mois = {montant_final} €')

    return enrichir_ligne_cotisation(
        {
            "libelle": "Réduction générale de cotisations patronales",
            "base": salaire_brut_mois,
            "taux_salarial": None,
            "montant_salarial": 0.0,
            "taux_patronal": round(coefficient_C, 6) if coefficient_C > 0 else None,
            "montant_patronal": montant_final,
            # Info supplémentaire pour la mise à jour des cumuls
            "valeur_cumulative_a_enregistrer": round(reduction_totale_due, 2),
            # SMIC retenu du mois, que la DSN déclare (S21.G00.79 type 01).
            "smic_reference_mois": _calculer_smic_de_reference_cumule(
                contexte, heures_remunerees_mois
            ),
        },
        coti_id="reduction_generale",
    )
