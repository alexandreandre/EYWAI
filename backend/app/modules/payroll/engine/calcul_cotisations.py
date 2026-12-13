from app.core.logging import get_logger, log_payroll_debug

logger = get_logger("modules.payroll.engine.calcul_cotisations")
# moteur_paie/calcul_cotisations.py

from app.modules.payroll.engine.motif_recours import motif_recours_cdd
from .contexte import ContextePaie
from . import legal_constants as lc
from .exoneration_alternance import (
    assiette_residuelle,
    contexte_exoneration_apprenti,
    controle_salaire_minimum_alternant,
    exonerations_patronales_professionnalisation,
)
from .exoneration_stage import (
    assiette_stage_residuelle,
    contexte_exoneration_stage,
    cotisations_exclues_stage,
)
import calendar
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Dict, Any, List, Tuple, Optional
import json
from .cotisations_rubriques import enrichir_ligne_cotisation
from .regime_indemnites_rupture import (
    lignes_cotisations_indemnites_rupture,
    part_soumise_aux_cotisations,
)
from .baremes_loader import resoudre_taux_vm_pour_paie
from app.shared.domain.employment_rules import is_cadre
from app.modules.payroll.engine.mutuelles import mutuelles_du_salarie
from app.modules.payroll.engine.conge_parental import mutuelle_suspendue
from app.modules.payroll.engine.retraite_progressive import part_complementaire_prise_en_charge
from app.shared.domain.conge_parental import bornes_du_jour, est_jour_de_conge_parental
from app.modules.payroll.engine.codes_des_lignes import BLOC_COTISATIONS
from app.modules.payroll.engine.corrections_manuelles import LignesCorrigees, journal_du_contexte

# Fichier : moteur_paie/calcul_cotisations.py


CODE_TAUX_AT_MP_MANQUANT = "taux_at_mp_manquant"
MESSAGE_TAUX_AT_MP_MANQUANT = (
    "Taux accidents du travail (AT/MP) de la société non renseigné : la cotisation "
    "AT/MP est à 0 sur ce bulletin. Renseignez le taux notifié dans la fiche de la "
    "société (ou déposez une DSN qui le porte), puis régénérez le bulletin."
)


def taux_at_mp_de_la_societe(entreprise: Dict[str, Any]) -> Optional[float]:
    """Le taux AT/MP de la société, en pour cent ; None s'il n'est pas renseigné."""
    taux = (
        ((entreprise or {}).get("parametres_paie") or {}).get("taux_specifiques") or {}
    ).get("taux_at_mp")
    if taux is None or taux == "":
        return None
    try:
        return float(taux)
    except (TypeError, ValueError):
        return None


def _alerter_taux_at_mp_manquant(contexte: ContextePaie) -> None:
    """Une alerte par bulletin, critique : le bulletin est faux pour la part patronale
    tant que le taux manque (la validation groupée l'écarte, la RH le voit)."""
    alertes = getattr(contexte, "alertes_baremes", None)
    if not isinstance(alertes, list):
        return
    if any(isinstance(a, dict) and a.get("code") == CODE_TAUX_AT_MP_MANQUANT for a in alertes):
        return
    alertes.append(
        {
            "code": CODE_TAUX_AT_MP_MANQUANT,
            "severity": "warning",
            "critique": True,
            "message": MESSAGE_TAUX_AT_MP_MANQUANT,
        }
    )


def _produit_arrondi_centime(quantite: float, prix_unitaire: float) -> float:
    """Quantité × prix, arrondi au centime, la moitié s'éloignant de zéro.

    Le produit est fait en décimal et non en flottant : 17,33 × 1,50 vaut
    25,995 sur le papier mais 25,994999999999997 en binaire, et `round` — qui
    retient en plus le pair le plus proche — le fait redescendre à 25,99 quand
    Quadra imprime 26,00 (les cinq bulletins de février de Colorplast).
    """
    produit = Decimal(str(quantite)) * Decimal(str(prix_unitaire))
    return float(produit.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _assiette_forfait_social(lignes: List[Dict[str, Any]]) -> float:
    """Assiette du forfait social : toutes les contributions patronales de
    protection sociale complémentaire déjà calculées, frais de santé compris.

    Vérifié sur deux cabinets : Colorplast chez Quadra (salarié 044 janvier 2026,
    43,29 = 14,06 de prévoyance + 29,23 de mutuelle) et Mont Blanc Composite
    chez Cegid, cadres comme non-cadres.
    """
    return round(
        sum(
            float(ligne.get("montant_patronal") or 0.0)
            for ligne in lignes
            if ligne.get("coti_id")
            in {"mutuelle", "prevoyance_non_cadre", "prevoyance_cadre"}
        ),
        2,
    )


def est_cdd(contexte: ContextePaie) -> bool:
    """Contrat à durée déterminée, hors alternance et hors stage.

    L'apprentissage et la professionnalisation sont des CDD particuliers,
    expressément exclus de la contribution CPF-CDD (art. L6331-6 du code du
    travail), comme les contrats aidés et les stages.
    """
    type_contrat = (contexte.type_contrat or "").lower()
    if not type_contrat:
        return False
    if any(
        mot in type_contrat
        for mot in ("apprenti", "professionnalisation", "stage", "alternance")
    ):
        return False
    return "cdd" in type_contrat or "déterminée" in type_contrat or "determinee" in type_contrat


#: Exonérées pour les apprentis d'un employeur de moins de 11 salariés [R93].
COTISATIONS_EXONEREES_APPRENTI_MOINS_DE_11 = frozenset(
    {"CFP", "taxe_apprentissage", "taxe_apprentissage_solde"}
)

#: Motifs de recours DSN (S21.G00.40.021) d'un emploi saisonnier (L1242-2, 3°).
MOTIFS_RECOURS_SAISONNIER = frozenset({"03", "04"})


def cdd_saisonnier(contexte: ContextePaie) -> bool:
    """CDD saisonnier ou vendanges, d'après le motif de recours de la fiche."""
    classification = (contexte.contrat.get("remuneration", {}) or {}).get(
        "classification_conventionnelle"
    )
    spec = contexte.contrat.get("specificites_paie", {}) or {}
    return motif_recours_cdd(classification, spec) in MOTIFS_RECOURS_SAISONNIER


def _assiette_pour_base(
    base_id: str,
    *,
    salaire_brut: float,
    brut_plafonne: float,
    tranche_2: float,
) -> float:
    if base_id == "tranche_2":
        return tranche_2
    if base_id in ("brut_plafonne", "plafond_ss"):
        return brut_plafonne
    return salaire_brut


def _sommer_part_patronale_lignes_taux(
    lignes: List[Dict[str, Any]],
    *,
    salaire_brut: float,
    brut_plafonne: float,
    tranche_2: float,
) -> float:
    total = 0.0
    for ligne in lignes:
        base_id = ligne.get("base", "brut_plafonne")
        assiette = _assiette_pour_base(
            base_id,
            salaire_brut=salaire_brut,
            brut_plafonne=brut_plafonne,
            tranche_2=tranche_2,
        )
        total += assiette * (ligne.get("patronal", 0.0) or 0.0)
    return total


def _cumul_agirc_arrco_debut_mois(
    contexte: ContextePaie,
) -> Tuple[float, float, float]:
    """Cumuls ANNÉE CIVILE (reset au 1er janvier, UNIQUEMENT pour ces 3 clés —
    ne touche à aucun autre cumul existant) nécessaires à la régularisation
    progressive Agirc-Arrco de la tranche 2 : (cumul_brut, cumul_pss,
    cumul_tranche_2_déjà_appliquée), AVANT le mois courant.

    Principe (régularisation progressive Agirc-Arrco, cf. doctrine Agirc-Arrco
    sur le lissage des tranches en cas de rémunération variable) : chaque mois,
    la tranche 2 « correcte » est recalculée sur le CUMUL annuel (cumul brut vs
    cumul PMSS), puis on ne retient que la DIFFÉRENCE avec ce qui a déjà été
    appliqué les mois précédents. Un pic de rémunération suivi d'un mois plus
    bas peut donc légitimement produire une assiette tranche 2 NÉGATIVE un
    mois donné (régularisation à la baisse) — comportement confirmé sur les
    bulletins réels salarié 162/salarié 218 (Lewis mai 2026 : ligne « E_V7 PREVOYANCE NON
    CADRE TU2 META » à base négative -220,31 €, et « Complémentaire Tranche 2 »
    à base négative -220,31 € également, cohérent avec un même mécanisme
    appliqué uniformément à toutes les cotisations assises sur la tranche 2).
    """
    mois = getattr(contexte, "month", None)
    if mois == 1:
        return 0.0, 0.0, 0.0
    cumuls_racine = getattr(contexte, "cumuls", None) or {}
    if not isinstance(cumuls_racine, dict):
        return 0.0, 0.0, 0.0
    cumuls = cumuls_racine.get("cumuls") or {}
    if not isinstance(cumuls, dict):
        return 0.0, 0.0, 0.0
    try:
        return (
            float(cumuls.get("cumul_brut_agirc_arrco", 0.0) or 0.0),
            float(cumuls.get("cumul_pss_agirc_arrco", 0.0) or 0.0),
            float(cumuls.get("cumul_tranche_2_appliquee", 0.0) or 0.0),
        )
    except (TypeError, ValueError):
        return 0.0, 0.0, 0.0


#: Base de la CET déjà appelée sur l'année civile (régularisation progressive).
CLE_CUMUL_CET = "cumul_assiette_cet_appliquee"


def _cet_appliquee_debut_mois(
    contexte: ContextePaie, cumul_brut_avant: float, cumul_pss_avant: float
) -> float | None:
    """Base de la CET déjà appelée sur l'année, avant ce mois ; None si inconnue.

    Stockée depuis la régularisation de la CET (`CLE_CUMUL_CET`). À défaut :
    en janvier, rien ; le premier mois après une reprise, celle que l'ancien
    logiciel a appelée sur ses cumuls (il régularise : LEWIS, octobre 2026,
    F20) ; sinon inconnue (mois calculés par Martine avant ce mécanisme, qui
    n'appelait la CET que sur le mois)."""
    if getattr(contexte, "month", None) == 1:
        return 0.0
    cumuls_racine = getattr(contexte, "cumuls", None) or {}
    cumuls = cumuls_racine.get("cumuls") if isinstance(cumuls_racine, dict) else None
    if isinstance(cumuls, dict) and cumuls.get(CLE_CUMUL_CET) is not None:
        try:
            return float(cumuls.get(CLE_CUMUL_CET) or 0.0)
        except (TypeError, ValueError):
            return None
    if getattr(contexte, "fin_de_la_reprise", None):
        return _cet_due_sur_le_cumul(cumul_brut_avant, cumul_pss_avant)
    return None


def _cet_due_sur_le_cumul(cumul_brut: float, cumul_pss: float) -> float:
    """Base de la CET due sur l'année à ce jour : tout le cumul brut, dans la
    limite de 8 plafonds, quand il dépasse le cumul des plafonds ; rien sinon
    (Agirc-Arrco, régularisation progressive)."""
    if cumul_brut <= cumul_pss:
        return 0.0
    return min(cumul_brut, lc.FACTEUR_PLAFOND_TRANCHE_2 * cumul_pss)


def _cumul_tranche_1_appliquee_debut_mois(
    contexte: ContextePaie, cumul_brut_avant: float, cumul_t2_applique_avant: float
) -> float:
    """Tranche 1 déjà soumise sur l'année civile, avant le mois courant.

    Stockée depuis la régularisation progressive de la tranche 1 (clé
    `cumul_tranche_1_appliquee`) ; à défaut (cumuls antérieurs à ce mécanisme),
    reconstituée comme cumul brut − tranche 2 déjà appliquée.
    """
    mois = getattr(contexte, "month", None)
    if mois == 1:
        return 0.0
    cumuls_racine = getattr(contexte, "cumuls", None) or {}
    cumuls = cumuls_racine.get("cumuls") if isinstance(cumuls_racine, dict) else None
    if isinstance(cumuls, dict) and cumuls.get("cumul_tranche_1_appliquee") is not None:
        try:
            return float(cumuls.get("cumul_tranche_1_appliquee") or 0.0)
        except (TypeError, ValueError):
            pass
    return max(0.0, cumul_brut_avant - cumul_t2_applique_avant)


# Absences pendant lesquelles le contrat est suspendu sans rémunération : le
# plafond de la Sécurité sociale est réduit prorata temporis, en jours
# calendaires, pour les journées entières sans aucun maintien (R-278).
#: Un arrêt de travail suspend le contrat quelle que soit sa nature — maladie,
#: accident du travail, maternité, paternité : tous réduisent le plafond au
#: prorata. Seul `arret_maladie` y figurait, et l'accident du travail de salarié 086
#: (Colorplast, 23 au 29/05/2026) laissait son plafond entier.
_TYPES_ABSENCE_REDUISANT_PLAFOND = frozenset(
    {"arret_maladie", "arret_at", "arret_maternite", "arret_paternite",
     "absence_non_remuneree", "absence_injustifiee", "sans_solde", "conge_sans_solde"}
)


def _reduit_le_plafond(type_evenement: str) -> bool:
    """Un événement de ce type suspend-il le contrat sans rémunération ?

    La comparaison se fait par préfixe : l'analyseur ne pose pas
    `absence_injustifiee` mais `absence_injustifiee_base` et
    `absence_injustifiee_hs25`, selon la position de l'absence dans la semaine.
    L'égalité stricte les laissait passer, et aucune absence issue d'un pointage
    ne réduisait le plafond (Colorplast janvier 2026 : salarié 068 4 005,00 € au lieu
    des 3 875,81 € du cabinet).
    """
    type_evenement = str(type_evenement or "")
    return any(
        type_evenement == prefixe or type_evenement.startswith(prefixe + "_")
        for prefixe in _TYPES_ABSENCE_REDUISANT_PLAFOND
    )


def jours_maintenus_du_mois(
    jours_maintien: Optional[set[int]], resultats_maintien: Optional[Dict[str, Any]]
) -> set[int]:
    """Jours du mois couverts par un maintien réellement versé (R-278).

    Un droit à maintien que l'IJ absorbe entièrement ne verse rien : ces jours
    restent sans rémunération et réduisent le plafond.
    """
    bloc = ((resultats_maintien or {}).get("maintien") or {})
    return set(jours_maintien or ()) if float(bloc.get("maintien_verse") or 0.0) > 0 else set()


def ratio_plafond_periode(
    calendrier: List[Dict[str, Any]],
    date_debut: date,
    date_fin: date,
    contexte: ContextePaie,
    jours_maintenus: Optional[set[int]] = None,
    jours_prevus: Optional[List[Dict[str, Any]]] = None,
) -> float:
    """Fraction du plafond mensuel due sur la période : jours calendaires de
    présence rémunérée / jours calendaires de la période.

    Seules les journées entières sans aucun maintien réduisent le plafond
    (R. 242-2 CSS et BOSS, lus via fiche-paie.net et la documentation Sage ;
    R-278) : `jours_maintenus` (numéros des jours avec maintien, même partiel)
    et les journées incomplètes au regard de `jours_prevus` sont retenus.

    * jours hors contrat (avant l'entrée, après la sortie) : non retenus ;
    * jours d'absence non rémunérée (arrêt, absence non rémunérée, injustifiée,
      férié chômé non payé) : non retenus ;
    * un jour non ouvré (week-end, férié) encadré par deux jours d'absence est
      compté dans l'absence (l'arrêt court sur le week-end) ; en bord de mois il
      ne l'est pas ;
    * tous les jours ouvrés du contrat absents : plafond nul.

    Vérifié contre les bulletins du cabinet (Cegid) : entrée le 05/01 → 27/31 ;
    arrêt du 29 au 30/01 (Sat. 31 non compté) → 29/31 ; arrêt du 01 au 10/04
    (week-end et lundi de Pâques pontés) → 20/30 ; mois entier → 0.
    """
    from .calcul_brut import _jour_ferie_est_paye

    nb_jours = (date_fin - date_debut).days + 1
    if nb_jours <= 0:
        return 1.0
    contrat = contexte.contrat.get("contrat", {}) or {}

    def _d(value: Any) -> Optional[date]:
        try:
            return date.fromisoformat(str(value)[:10]) if value else None
        except (TypeError, ValueError):
            return None

    entree = _d(contrat.get("date_entree"))
    sortie = _d(contrat.get("date_sortie") or contrat.get("date_fin_contrat"))
    absents: set[date] = set()
    feries: set[date] = set()
    #: Heures d'absence du jour, comparées à l'horaire prévu (journée entière ?).
    heures_absence: Dict[date, float] = {}
    journees_partielles: set[date] = set()
    for ev in calendrier or []:
        jour = _d(ev.get("date_complete"))
        if jour is None or not (date_debut <= jour <= date_fin):
            continue
        type_ev = str(ev.get("type") or "")
        if type_ev == "ferie":
            feries.add(jour)
            if not _jour_ferie_est_paye(contexte, ev):
                absents.add(jour)
        elif _reduit_le_plafond(type_ev):
            absents.add(jour)
            heures_absence[jour] = heures_absence.get(jour, 0.0) + float(ev.get("heures") or 0.0)
            if 0.0 < float(ev.get("quotite_absence") or 1.0) < 1.0:
                journees_partielles.add(jour)

    # Un arrêt de travail suspend le contrat sur toute sa durée déclarée, pas
    # seulement sur les jours ouvrés inscrits au calendrier : le week-end et les
    # jours fériés qu'il enjambe en font partie. Sans cela, un arrêt qui commence
    # un samedi ne réduit le plafond qu'à partir du lundi. salarié 086 (Colorplast,
    # mai 2026), accident du travail du 23 au 29/05 : le cabinet retire 7 jours,
    # nous n'en retirions que 4 — les 23, 24 et 25 manquaient.
    # Un jour repassé en travail au planning au milieu d'un congé parental
    # n'est pas suspendu : il garde son plafond (les bornes du congé viennent
    # de la demande, pas du planning).
    travailles_au_planning: set[date] = set()
    for prevu in jours_prevus or []:
        try:
            if prevu.get("type") in ("travail", "work"):
                travailles_au_planning.add(
                    date(int(prevu["annee"]), int(prevu["mois"]), int(prevu["jour"]))
                )
        except (KeyError, TypeError, ValueError):
            continue
    for ev in calendrier or []:
        debut_arret = _d(ev.get("date_debut_arret_reel"))
        fin_arret = _d(ev.get("date_fin_arret_reel"))
        sauf: set[date] = set()
        if not (debut_arret and fin_arret) and est_jour_de_conge_parental(ev):
            # Le congé parental suspend le contrat de date à date, week-ends
            # compris, comme un arrêt : ses bornes sont celles de la demande.
            bornes = bornes_du_jour(ev)
            debut_arret, fin_arret = bornes if bornes else (None, None)
            sauf = travailles_au_planning
        if not (debut_arret and fin_arret):
            continue
        jour_arret = max(debut_arret, date_debut)
        # Premier mois après une reprise : les jours de l'arrêt traités par
        # l'ancien logiciel (période du forfait qui déborde sur le mois repris)
        # ne réduisent pas le plafond du mois.
        fin_reprise = getattr(contexte, "fin_de_la_reprise", None)
        if fin_reprise and jour_arret <= fin_reprise:
            jour_arret = fin_reprise + timedelta(days=1)
        borne = min(fin_arret, date_fin)
        while jour_arret <= borne:
            if jour_arret not in sauf:
                absents.add(jour_arret)
            jour_arret += timedelta(days=1)

    prevues: Dict[date, float] = {}
    for prevu in jours_prevus or []:
        try:
            jour = date(int(prevu["annee"]), int(prevu["mois"]), int(prevu["jour"]))
        except (KeyError, TypeError, ValueError):
            continue
        prevues[jour] = float(prevu.get("heures_prevues") or 0.0)
    journees_partielles |= {
        jour
        for jour, heures in heures_absence.items()
        if heures > 0 and heures < prevues.get(jour, 0.0) - 0.005
    }
    maintenus = set(jours_maintenus or ())
    absents = {j for j in absents if j not in journees_partielles and j.day not in maintenus}

    jours = [date_debut + timedelta(days=i) for i in range(nb_jours)]

    def _hors_contrat(j: date) -> bool:
        return bool((entree and j < entree) or (sortie and j > sortie))

    def _ouvre(j: date) -> bool:
        return j.weekday() < 5 and j not in feries

    ouvres_contrat = [j for j in jours if _ouvre(j) and not _hors_contrat(j)]
    if ouvres_contrat and all(j in absents for j in ouvres_contrat):
        return 0.0

    retenus = 0
    for idx, j in enumerate(jours):
        if _hors_contrat(j):
            continue
        if j in absents:
            continue
        if not _ouvre(j):
            avant = next((k for k in reversed(jours[:idx]) if _ouvre(k)), None)
            apres = next((k for k in jours[idx + 1 :] if _ouvre(k)), None)
            if (
                avant is not None
                and apres is not None
                and (avant in absents or _hors_contrat(avant))
                and (apres in absents or _hors_contrat(apres))
                and (avant in absents or apres in absents)
            ):
                continue
        retenus += 1
    return round(retenus / nb_jours, 6)


def _calculer_assiettes(
    contexte: ContextePaie, salaire_brut: float, remuneration_heures_supp: float
) -> Dict[str, float]:
    """Prépare toutes les bases de calcul (assiettes) nécessaires pour les cotisations."""
    pss_mensuel = contexte.baremes.get("pss", {}).get("mensuel", 0.0)
    duree_legale_hebdo = lc.DUREE_LEGALE_HEBDO

    # --- Plafond d'un temps partiel (Code de la sécurité sociale, art. R242-7) ---
    # Pour un salarié à temps partiel, le plafond est réduit au prorata de la
    # durée prévue au contrat sur la durée légale. La fiche dit le temps partiel
    # (`temps_travail.is_temps_partiel`) ; la clé `proratiser_plafond_ss` ne sert
    # plus qu'à couper la règle explicitement (à faux), si une pratique l'exige.
    pss_calcule = pss_mensuel
    duree_contrat_hebdo = contexte.duree_hebdo_contrat
    temps_travail = contexte.contrat.get("contrat", {}).get("temps_travail", {}) or {}
    proratiser_explicite = temps_travail.get("proratiser_plafond_ss")
    proratiser = (
        bool(temps_travail.get("is_temps_partiel"))
        if proratiser_explicite is None
        else bool(proratiser_explicite)
    )

    if proratiser and duree_contrat_hebdo < duree_legale_hebdo:
        # Plafond × (durée retenue / durée légale), sans arrondir les heures
        # mensuelles (24 h : 4 005 × 24/35 = 2 746,29 €). Les heures
        # complémentaires du mois relèvent la durée retenue (plafonnée à la
        # durée légale) : on les convertit en heures mensuelles.
        heures_contrat_mois = (duree_contrat_hebdo * 52) / 12
        heures_legales_mois = (duree_legale_hebdo * 52) / 12
        heures_comp_mois = float(
            getattr(contexte, "heures_complementaires_mois", 0.0) or 0.0
        )
        ratio = (
            min(
                1.0,
                (heures_contrat_mois + heures_comp_mois) / heures_legales_mois,
            )
            if heures_legales_mois > 0
            else 1.0
        )
        pss_calcule = round(pss_mensuel * ratio, 2)
        log_payroll_debug(logger, f'INFO: Plafond SS proratisé pour temps partiel (HC {heures_comp_mois}h) : {pss_calcule:.2f} €')

    # Plafond réduit prorata temporis (jours calendaires) pour une entrée/sortie
    # en cours de mois ou une suspension du contrat sans rémunération — ratio
    # posé par le run de paie via `ratio_plafond_periode` (1,0 à défaut).
    ratio_periode = getattr(contexte, "ratio_plafond_ss", None)
    try:
        ratio_periode = float(ratio_periode) if ratio_periode is not None else 1.0
    except (TypeError, ValueError):
        ratio_periode = 1.0
    if 0.0 <= ratio_periode < 1.0:
        pss_calcule = round(pss_calcule * ratio_periode, 2)
        log_payroll_debug(logger, f'INFO: Plafond SS proratisé sur la période ({ratio_periode:.4f}) : {pss_calcule:.2f} €')

    # Assiettes conditionnelles
    assiette_cet = 0.0

    # --- Tranche 2 : régularisation progressive Agirc-Arrco (cumul annuel) ---
    # Remplace l'ancien calcul purement mensuel (assiette_tranche_2 = max(0,
    # min(brut, 8×PSS) - PSS)) par une régularisation sur le cumul de l'année
    # civile : la tranche 2 correcte est recalculée chaque mois sur le cumul
    # brut vs cumul PMSS, et seule la DIFFÉRENCE avec ce qui a déjà été
    # appliqué les mois précédents est retenue ce mois-ci — SANS jamais
    # plancher à zéro (peut être négative en cas de régularisation à la
    # baisse). Pour un salarié à rémunération stable, cette formule est
    # mathématiquement ÉQUIVALENTE à l'ancien calcul mensuel (linéarité),
    # donc sans risque de régression pour l'immense majorité des salariés ;
    # elle ne diverge que lorsque le cumul brut/PSS fluctue de façon non
    # proportionnelle d'un mois à l'autre (nouvel embauché en cours d'année,
    # mois à rémunération variable...).
    cumul_brut_avant, cumul_pss_avant, cumul_t2_applique_avant = (
        _cumul_agirc_arrco_debut_mois(contexte)
    )
    cumul_brut_incl = cumul_brut_avant + salaire_brut
    cumul_pss_incl = cumul_pss_avant + pss_calcule
    cumul_tranche_2_correct = max(
        0.0,
        min(cumul_brut_incl, lc.FACTEUR_PLAFOND_TRANCHE_2 * cumul_pss_incl)
        - cumul_pss_incl,
    )
    assiette_tranche_2 = round(cumul_tranche_2_correct - cumul_t2_applique_avant, 2)
    # --- Tranche 1 : même régularisation progressive (cumul annuel) ---
    # La part plafonnée « correcte » de l'année est min(cumul brut, cumul PSS) ;
    # ce mois porte la différence avec ce qui a déjà été soumis. Rémunération
    # stable sous ou sur le plafond : strictement identique au calcul mensuel.
    # Elle ne diverge que lorsque des mois sous le plafond précèdent un mois
    # au-dessus (prime, régularisation) : la part inutilisée du plafond est
    # alors reprise, comme sur les bulletins du cabinet (AGOUMBI Zone 404
    # 05/2026 : 4 608 € entièrement en tranche 1). Sans cette symétrie, la
    # tranche 2 cumulative laissait échapper la différence à toute cotisation.
    cumul_t1_applique_avant = _cumul_tranche_1_appliquee_debut_mois(
        contexte, cumul_brut_avant, cumul_t2_applique_avant
    )
    # Le plancher suit le cumul déjà appliqué quand il est négatif (rappel
    # d'IJSS repris en brut négatif, salariée A, LEWIS) : un plancher à 0
    # « rattrapait » ce négatif sur le premier mois sans salaire ou à petit
    # salaire (375,58 € de tranche 1 sur un brut nul en novembre 2026). Les
    # cotisations portent sur les rémunérations versées (CSS L242-1). Cumul
    # appliqué positif ou nul : formule inchangée.
    cumul_tranche_1_correct = max(
        min(0.0, cumul_t1_applique_avant), min(cumul_brut_incl, cumul_pss_incl)
    )
    assiette_tranche_1 = round(
        max(0.0, cumul_tranche_1_correct - cumul_t1_applique_avant), 2
    )
    # CET (Contribution d'Équilibre Technique, 0,14 % sur tout le salaire
    # plafonné à 8 PSS) : due par les seuls salariés dont la rémunération
    # dépasse le plafond — apprécié comme les tranches, sur le cumul annuel :
    # tant que le cumul brut reste sous le cumul PSS, pas de CET (AGOUMBI Zone
    # 404 05/2026 : 4 608 € sur un mois, cumul sous le plafond, pas de CET).
    # Régularisation progressive (Agirc-Arrco, fiche « Taux de cotisations » :
    # « calculée sur l'ensemble de la rémunération annuelle du salarié dans le
    # cadre de la régularisation progressive », lue le 05/12/2026) : ce mois
    # porte la CET due sur l'année à ce jour moins celle due à la fin du mois
    # d'avant. Le cumul qui dépasse le plafond la doit sur tout le cumul ; celui
    # qui repasse dessous la rend (LEWIS, octobre 2026, F20 : −46,28 € rendus
    # par l'ancien logiciel, rien par Martine). Rémunération stable au-dessus
    # du plafond : le brut du mois, comme avant.
    assiette_cet_du_mois = (
        min(salaire_brut, lc.FACTEUR_PLAFOND_TRANCHE_2 * pss_calcule)
        if cumul_tranche_2_correct > 0
        else 0.0
    )
    cet_appliquee_avant = _cet_appliquee_debut_mois(
        contexte, cumul_brut_avant, cumul_pss_avant
    )
    cumul_cet_appliquee: float | None = None
    if cet_appliquee_avant is None or cumul_pss_avant <= 0 < cumul_brut_avant:
        # CET déjà appelée inconnue (cumuls d'avant ce mécanisme, hors premier
        # mois après une reprise), ou cumuls incomplets : le mois seul, comme
        # avant. Jamais rendre une CET que Martine n'a pas appelée.
        assiette_cet = assiette_cet_du_mois
        if cet_appliquee_avant is not None:
            cumul_cet_appliquee = round(cet_appliquee_avant + assiette_cet, 2)
    else:
        assiette_cet = round(
            _cet_due_sur_le_cumul(cumul_brut_incl, cumul_pss_incl) - cet_appliquee_avant, 2
        )
        cumul_cet_appliquee = round(cet_appliquee_avant + assiette_cet, 2)
    # Cumuls à jour (année civile), exposés via contexte pour persistance par
    # mettre_a_jour_cumuls (cf. payslip_run_common.py) — jamais un `if` sur un
    # salarié précis, s'applique uniformément à tous.
    try:
        contexte.agirc_arrco_cumuls_mois_courant = {
            "cumul_brut_agirc_arrco": round(cumul_brut_incl, 2),
            "cumul_pss_agirc_arrco": round(cumul_pss_incl, 2),
            "cumul_tranche_2_appliquee": round(
                cumul_t2_applique_avant + assiette_tranche_2, 2
            ),
            "cumul_tranche_1_appliquee": round(
                cumul_t1_applique_avant + assiette_tranche_1, 2
            ),
        }
        if cumul_cet_appliquee is not None:
            contexte.agirc_arrco_cumuls_mois_courant[CLE_CUMUL_CET] = cumul_cet_appliquee
    except Exception:
        pass

    # Parts patronales pour la base CSG (inchangé)
    mutuelle_spec = contexte.contrat.get("specificites_paie", {}).get("mutuelle", {})
    if not isinstance(mutuelle_spec, dict):
        mutuelle_spec = {}
    part_patronale_frais_sante = 0.0
    # Congé parental total, métallurgie : mutuelle suspendue, ni part ni CSG.
    if mutuelle_spec.get("adhesion") and not mutuelle_suspendue(contexte):
        # Nouveau format : charger depuis company_mutuelle_types si mutuelle_type_ids présent
        mutuelle_type_ids = mutuelle_spec.get("mutuelle_type_ids", [])
        if mutuelle_type_ids:
            for mutuelle in mutuelles_du_salarie(contexte, mutuelle_type_ids):
                if mutuelle.get("part_patronale_soumise_a_csg", True):
                    part_patronale_frais_sante += float(mutuelle.get("montant_patronal", 0.0))

        # Ancien format : lignes_specifiques (rétrocompatibilité)
        for ligne in mutuelle_spec.get("lignes_specifiques", []):
            # On ajoute la part patronale seulement si la ligne est marquée comme soumise à CSG
            if ligne.get(
                "part_patronale_soumise_a_csg", True
            ):  # True par défaut pour la compatibilité
                part_patronale_frais_sante += ligne.get("montant_patronal", 0.0) or 0.0

        # Fallback : montants inline sur mutuelle (sans mutuelle_type_ids ni lignes_specifiques)
        if (
            not mutuelle_type_ids
            and not mutuelle_spec.get("lignes_specifiques")
            and mutuelle_spec.get("montant_patronal") is not None
        ):
            if mutuelle_spec.get("part_patronale_soumise_a_csg", True):
                part_patronale_frais_sante += float(
                    mutuelle_spec.get("montant_patronal", 0.0) or 0.0
                )

    # Part plafonnée du mois, régularisée sur l'année (cf. ci-dessus) : égale à
    # min(brut, PSS) tant que le cumul brut n'a jamais dépassé le cumul PSS.
    brut_plafonne = assiette_tranche_1

    part_patronale_prevoyance = 0.0
    prevoyance_spec = contexte.contrat.get("specificites_paie", {}).get(
        "prevoyance", {}
    )
    if isinstance(prevoyance_spec, dict) and prevoyance_spec.get("adhesion"):
        lignes_prev = prevoyance_spec.get("lignes_specifiques", [])
        if lignes_prev:
            part_patronale_prevoyance = _sommer_part_patronale_lignes_taux(
                lignes_prev,
                salaire_brut=salaire_brut,
                brut_plafonne=brut_plafonne,
                tranche_2=assiette_tranche_2,
            )
        elif not is_cadre(contexte.statut_salarie):
            cotisation_prevoyance = contexte.get_cotisation_by_id(
                "prevoyance_non_cadre"
            )
            if cotisation_prevoyance and cotisation_prevoyance.get("patronal"):
                part_patronale_prevoyance = brut_plafonne * cotisation_prevoyance[
                    "patronal"
                ]

    part_patronale_retraite_sup = 0.0
    retraite_sup_spec = contexte.contrat.get("specificites_paie", {}).get(
        "retraite_sup", {}
    )
    if (
        isinstance(retraite_sup_spec, dict)
        and retraite_sup_spec.get("adhesion")
        and is_cadre(contexte.statut_salarie)
    ):
        part_patronale_retraite_sup = _sommer_part_patronale_lignes_taux(
            retraite_sup_spec.get("lignes_specifiques", []),
            salaire_brut=salaire_brut,
            brut_plafonne=brut_plafonne,
            tranche_2=assiette_tranche_2,
        )

    # --- Limite de 4 plafonds (chômage, AGS, APEC, abattement CSG) [R87] ---
    # Même régularisation progressive que les tranches (CSS R242-2, II ;
    # assiette du chômage alignée sur la Sécurité sociale, circulaire Unédic
    # n° 2025-05) : la part « correcte »
    # de l'année est min(cumul brut, 4 × cumul PSS) ; ce mois porte la
    # différence avec la part des mois d'avant. Sous la limite (presque tous
    # les salariés), c'est le brut du mois, au centime. Avant le 11/11/2026, ces
    # cotisations portaient sur tout le brut, sans limite.
    facteur_4p = lc.FACTEUR_PLAFOND_QUATRE_PLAFONDS
    if cumul_pss_avant <= 0 < cumul_brut_avant:
        # Cumuls incomplets (plafond des mois d'avant inconnu) : limite du mois.
        assiette_4_plafonds = min(salaire_brut, facteur_4p * pss_calcule)
    else:
        # Sans plancher à zéro sur la part d'avant : un cumul brut négatif (mois de
        # retenue, reprise) laisse la base du mois égale à son brut (filet du 11/11).
        assiette_4_plafonds = min(cumul_brut_incl, facteur_4p * cumul_pss_incl) - min(
            cumul_brut_avant, facteur_4p * cumul_pss_avant
        )
    assiette_4_plafonds = round(assiette_4_plafonds, 2)

    # CALCUL ASSIETTE CSG
    salaire_brut_hors_hs = salaire_brut - remuneration_heures_supp
    base_csg_normale = (
        (salaire_brut_hors_hs * 0.9825)
        + part_patronale_prevoyance
        + part_patronale_retraite_sup
        + part_patronale_frais_sante
    )
    base_csg_hs = remuneration_heures_supp * 0.9825
    # L'abattement de 1,75 % ne vaut que jusqu'à 4 plafonds : au-delà, la CSG et
    # la CRDS portent sur 100 % (CSS L136-2, I : « 1,75 % pour leur montant
    # inférieur à quatre fois la valeur du plafond » ; service-public F2302).
    excedent_4_plafonds = round(salaire_brut - assiette_4_plafonds, 2)
    if excedent_4_plafonds:
        base_csg_normale += excedent_4_plafonds * 0.0175

    return {
        "brut": salaire_brut,
        "plafond_ss": round(
            pss_calcule, 2
        ),  # On retourne le plafond potentiellement réduit
        "brut_plafonne": brut_plafonne,
        "tranche_2": round(assiette_tranche_2, 2),
        "assiette_cet": round(assiette_cet, 2),
        # La part du mois seul, sans la régularisation de l'année : la
        # surcotisation de la retraite progressive la compare au temps plein.
        "assiette_cet_du_mois": round(assiette_cet_du_mois, 2),
        # Chômage, AGS (code) et APEC (base du barème) : limite de 4 plafonds.
        "brut_4_plafonds": assiette_4_plafonds,
        "brut_cadre_4_plafonds": assiette_4_plafonds,
        "csg_crds_base_normale": round(base_csg_normale, 2),
        "csg_crds_base_hs": round(base_csg_hs, 2),
        # Parts patronales entrant dans la base CSG SANS abattement frais pro
        # (elles ne sont pas de la rémunération). Exposées pour que le régime
        # apprenti reconstruise la même base sur sa fraction résiduelle.
        "csg_parts_patronales": round(
            part_patronale_prevoyance
            + part_patronale_retraite_sup
            + part_patronale_frais_sante,
            2,
        ),
    }


def _calculer_une_ligne(
    libelle: str,
    assiette: float,
    taux_salarial: float,
    taux_patronal: float,
    coti_id: Optional[str] = None,
    autoriser_assiette_negative: bool = False,
) -> Dict[str, Any] | None:
    # Garde-fou générique : on écarte les lignes à assiette nulle/négative,
    # SAUF quand l'appelant signale explicitement (via `autoriser_assiette_negative`)
    # qu'une assiette négative est légitime — cas de la régularisation progressive
    # Agirc-Arrco tranche 2 (le cumul annuel peut requalifier T1/T2 à la baisse
    # un mois donné, cf. salarié 162/salarié 218 Lewis mai 2026). Généraliste : ne dépend
    # d'aucun salarié particulier, uniquement de la base de cotisation utilisée.
    if taux_salarial is None and taux_patronal is None:
        pass
    elif assiette < 0:
        if not autoriser_assiette_negative:
            return None
    elif assiette == 0:
        return None
    montant_salarial = round(assiette * (taux_salarial or 0.0), 2)
    montant_patronal = round(assiette * (taux_patronal or 0.0), 2)
    if montant_salarial == 0 and montant_patronal == 0:
        return None
    return enrichir_ligne_cotisation(
        {
            "libelle": libelle,
            "base": assiette,
            "taux_salarial": taux_salarial,
            "montant_salarial": montant_salarial,
            "taux_patronal": taux_patronal,
            "montant_patronal": montant_patronal,
        },
        coti_id=coti_id,
    )



def alerte_prevoyance_cadre(
    cadre: bool, adhesion: bool, lignes: Any
) -> Optional[Dict[str, Any]]:
    """Un cadre dont le bulletin ne portera aucune prévoyance ([B4], 12/10/2026).

    Pour un non-cadre adhérent sans ligne, le barème national s'applique. Pour
    un cadre, le moteur ne pose que les lignes de sa fiche : sans ligne, ou sans
    adhésion, aucune cotisation de prévoyance, et rien ne le disait. L'alerte
    n'arrête pas le calcul : c'est la génération qui refuse, avant lui
    (`shared/domain/prevoyance_obligatoire`, audit du 03/11/2026) ; le bac à
    sable, qui n'y passe pas, garde l'alerte.
    """
    if not cadre:
        return None
    if adhesion and not lignes:
        return {
            "code": "prevoyance_cadre_sans_ligne",
            "critique": False,
            "severity": "info",
            "message": (
                "Prévoyance cadre cochée sur la fiche, mais sans ligne : ce bulletin "
                "ne porte aucune cotisation de prévoyance. Saisissez les lignes du "
                "contrat de prévoyance sur la fiche, puis recalculez."
            ),
            "donnee_non_officielle": False,
        }
    if not adhesion:
        return {
            "code": "prevoyance_cadre_absente",
            "critique": False,
            "severity": "info",
            "message": (
                "Salarié cadre sans adhésion de prévoyance sur sa fiche : ce bulletin "
                "ne porte aucune cotisation de prévoyance. Vérifiez son affiliation, "
                "cochez la prévoyance et saisissez les lignes du contrat de prévoyance, "
                "puis recalculez."
            ),
            "donnee_non_officielle": False,
        }
    return None


def alerte_minimum_cadre_du_bulletin(
    contexte: ContextePaie, salaire_brut: float, lignes: List[Dict[str, Any]]
) -> Optional[Dict[str, Any]]:
    """Le minimum patronal de 1,50 % de la tranche A, part de santé du bulletin comprise."""
    from app.shared.domain.prevoyance_obligatoire import (
        alerte_minimum_cadre,
        cadre_de_la_prevoyance,
    )

    remuneration = contexte.contrat.get("remuneration", {}) or {}
    specificites = contexte.contrat.get("specificites_paie", {}) or {}
    if not cadre_de_la_prevoyance(
        {
            "statut": contexte.statut_salarie,
            "classification_conventionnelle": remuneration.get("classification_conventionnelle"),
            "specificites_paie": specificites,
            "contract_type": contexte.type_contrat,
        }
    ):
        return None
    pss = float((contexte.baremes.get("pss", {}) or {}).get("mensuel", 0.0) or 0.0)
    prevoyance = specificites.get("prevoyance") if isinstance(specificites.get("prevoyance"), dict) else {}
    return alerte_minimum_cadre(
        prevoyance.get("lignes_specifiques"),
        sante_patronale=sum(
            float(l.get("montant_patronal") or 0.0) for l in lignes if l.get("coti_id") == "mutuelle"
        ),
        tranche_a=min(max(float(salaire_brut or 0.0), 0.0), pss),
        idcc=(remuneration.get("convention_collective") or {}).get("idcc"),
    )


# Au-delà, un taux de prévoyance est presque sûrement saisi en % au lieu d'une
# fraction ([D1], 13/10/2026). Les fiches réelles plafonnent à 4,69 % salarial,
# 2,5 % patronal et 8 % de forfait social.
SEUILS_TAUX_PREVOYANCE = (
    ("salarial", 0.10, "salarial"),
    ("patronal", 0.10, "patronal"),
    ("forfait_social", 0.20, "forfait social"),
)


def _pourcent_fr(fraction: float) -> str:
    entier, _, decimales = f"{round(fraction * 100, 4):.4f}".partition(".")
    entier = f"{int(entier):,}".replace(",", " ")
    decimales = decimales.rstrip("0")
    return f"{entier},{decimales}" if decimales else entier


def alertes_taux_prevoyance(lignes: Any) -> List[Dict[str, Any]]:
    """Une alerte par ligne de prévoyance dont un taux est improbable ([D1]).

    Le bulletin se calcule quand même : l'alerte dit quoi vérifier sur la fiche.
    """
    alertes: List[Dict[str, Any]] = []
    for ligne in lignes if isinstance(lignes, list) else []:
        if not isinstance(ligne, dict):
            continue
        if all(ligne.get(cle) in (None, "") for cle in ("salarial", "patronal")):
            # Sans aucun taux, la ligne disparaissait du bulletin sans un mot (audit du 17/11).
            libelle = str(ligne.get("libelle") or "").strip() or "sans libellé"
            alertes.append({
                "code": "prevoyance_sans_taux",
                "critique": False,
                "severity": "warning",
                "message": (
                    f"Ligne de prévoyance « {libelle} » sans taux sur la fiche : elle n'apparaît "
                    "pas sur le bulletin. Saisissez ses taux salarial et patronal sur la fiche."
                ),
                "donnee_non_officielle": False,
            })
            continue
        parts = []
        for cle, seuil, nom in SEUILS_TAUX_PREVOYANCE:
            try:
                taux = float(ligne.get(cle) or 0.0)
            except (TypeError, ValueError):
                continue
            if taux > seuil:
                parts.append(f"{_pourcent_fr(taux)} % ({nom})")
        if not parts:
            continue
        taux_txt = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " et " + parts[-1]
        libelle = str(ligne.get("libelle") or "").strip() or "sans libellé"
        alertes.append({
            "code": "prevoyance_taux_improbable",
            "critique": False,
            "severity": "warning",
            "message": (
                f"Taux de prévoyance de {taux_txt} sur la ligne « {libelle} » : "
                "vérifiez la saisie sur la fiche."
            ),
            "donnee_non_officielle": False,
        })
    return alertes


def _dernier_jour_du_mois_de_paie(contexte: ContextePaie) -> Optional[date]:
    """Dernier jour du mois du bulletin ; None si la période est inconnue."""
    annee = getattr(contexte, "year", None)
    mois = getattr(contexte, "month", None)
    if annee and mois:
        return date(int(annee), int(mois), calendar.monthrange(int(annee), int(mois))[1])
    fin = getattr(contexte, "date_fin_periode", None)
    return fin if isinstance(fin, date) else None


def _apec_due(contexte: ContextePaie) -> bool:
    """APEC réservée aux cadres au sens AGIRC (statut catégoriel DSN).

    Un salarié « Cadre » en paie mais déclaré « Non-Cadre » en DSN (forfait jours
    non cadre de la plasturgie, Mont Blanc, mai 2026) n'y est pas assujetti, même
    si son statut de paie sert de base au calcul du brut forfait.
    """
    cat_dsn = (contexte.statut_categoriel_dsn or "").strip().lower()
    return is_cadre(contexte.statut_salarie) and not ("non" in cat_dsn and "cadre" in cat_dsn)


def _surcotisation_retraite_progressive(
    contexte: ContextePaie,
    brut_cotisable: float,
    assiettes: Dict[str, float],
    cotisations_du_bareme: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Lignes de surcotisation du mois, et leurs alertes ; [] sans réglage."""
    from .forfait_individuel import jours_du_forfait_de_la_fiche
    from .retraite_progressive import (
        alertes_du_mois,
        lignes_de_surcotisation,
        lire_reglage,
        salaires_temps_plein,
    )

    def signaler(alertes: List[Dict[str, Any]]) -> None:
        if isinstance(contexte.alertes_baremes, list):
            connus = {a.get("code") for a in contexte.alertes_baremes if isinstance(a, dict)}
            contexte.alertes_baremes.extend(a for a in alertes if a["code"] not in connus)

    specificites = contexte.contrat.get("specificites_paie", {}) or {}
    reglage = lire_reglage(specificites)
    annee, mois = getattr(contexte, "year", None), getattr(contexte, "month", None)
    if reglage is None or not (annee and mois) or not reglage.couvre(int(annee), int(mois)):
        return []
    # Aucune cotisation cochée, début ou fin en cours de mois : jamais en silence.
    alertes = alertes_du_mois(reglage, int(annee), int(mois))
    if not (reglage.vieillesse_temps_plein or reglage.complementaire_temps_plein):
        signaler(alertes)
        return []
    au_forfait = bool(contexte.is_forfait_jour)
    salaires = salaires_temps_plein(
        reglage,
        brut=float(brut_cotisable or 0.0),
        au_forfait_jours=au_forfait,
        jours_forfait=jours_du_forfait_de_la_fiche(specificites) if au_forfait else None,
        heures_contrat_mois=(float(contexte.duree_hebdo_contrat or 0.0) * 52) / 12,
        heures_complementaires_mois=float(getattr(contexte, "heures_complementaires_mois", 0.0) or 0.0),
        smic_horaire=float(contexte.smic_horaire or 0.0),
        # Posé par le générateur forfait ; absent, 218 jours.
        jours_forfait_societe=getattr(contexte, "jours_forfait_societe", None) if au_forfait else None,
    )
    signaler(list(salaires.alertes) + alertes)

    # Plafond entier du temps plein (R241-0-2, V), réduit seulement d'une
    # entrée, d'une sortie ou d'une absence non payée (ratio de la période).
    pss_mensuel = float((contexte.baremes.get("pss", {}) or {}).get("mensuel", 0.0) or 0.0)
    ratio = getattr(contexte, "ratio_plafond_ss", None)
    try:
        ratio = float(ratio) if ratio is not None else 1.0
    except (TypeError, ValueError):
        ratio = 1.0
    plafond = round(pss_mensuel * ratio, 2) if 0.0 <= ratio < 1.0 else pss_mensuel
    return lignes_de_surcotisation(
        reglage,
        salaires,
        cotisations_du_bareme=[
            c for c in cotisations_du_bareme if c.get("id") != "apec" or _apec_due(contexte)
        ],
        brut=float(brut_cotisable or 0.0),
        plafond=plafond,
        assiette_plafonnee=float(assiettes.get("brut_plafonne") or 0.0),
        assiette_tranche_2=float(assiettes.get("tranche_2") or 0.0),
        calculer_ligne=_calculer_une_ligne,
    )


def calculer_cotisations(
    contexte: ContextePaie,
    salaire_brut: float,
    remuneration_heures_supp: float = 0.0,
    total_heures_supp: float = 0.0,
) -> Tuple[List[Dict[str, Any]], float]:
    """
    Calcule toutes les cotisations sociales, salariales et patronales.
    """
    log_payroll_debug(logger, 'INFO: Démarrage du calcul des cotisations...')

    heures_mois_ref = (contexte.duree_hebdo_contrat * 52) / 12
    exo_stage = contexte_exoneration_stage(contexte, heures_mois_ref)
    brut_cotisable = salaire_brut
    ligne_exo_stage = None

    if exo_stage is not None:
        plafond_stage = exo_stage["plafond"]
        if salaire_brut <= plafond_stage + 0.01:
            lignes_stage = LignesCorrigees(
                journal_du_contexte(contexte),
                BLOC_COTISATIONS,
                [
                    enrichir_ligne_cotisation(
                        {
                            "libelle": "Gratification de stage exonérée",
                            "base": round(salaire_brut, 2),
                            "taux_salarial": None,
                            "montant_salarial": 0.0,
                            "taux_patronal": None,
                            "montant_patronal": 0.0,
                        },
                        coti_id="exoneration_stage",
                    )
                ],
            )
            return list(lignes_stage), round(
                sum(float(ligne.get("montant_salarial") or 0.0) for ligne in lignes_stage), 2
            )
        part_exo = round(min(salaire_brut, plafond_stage), 2)
        ligne_exo_stage = enrichir_ligne_cotisation(
            {
                "libelle": "Gratification de stage exonérée",
                "base": part_exo,
                "taux_salarial": None,
                "montant_salarial": 0.0,
                "taux_patronal": None,
                "montant_patronal": 0.0,
            },
            coti_id="exoneration_stage",
        )
        brut_cotisable = assiette_stage_residuelle(salaire_brut, plafond_stage)

    assiettes = _calculer_assiettes(contexte, brut_cotisable, remuneration_heures_supp)
    # Part d'une indemnité de rupture soumise aux cotisations : elle est au brut
    # mais sa CSG/CRDS se calcule sans abattement pour frais professionnels
    # (BOSS, Indemnités de rupture, § 80) — ligne à part, plus bas.
    part_rupture_soumise = part_soumise_aux_cotisations(
        getattr(contexte, "exit_indemnities", None)
    )
    if part_rupture_soumise > 0:
        assiettes["csg_crds_base_normale"] = round(
            assiettes["csg_crds_base_normale"] - part_rupture_soumise * 0.9825, 2
        )
    root_key = next(
        (k for k, v in contexte.baremes["cotisations"].items() if isinstance(v, list)),
        "cotisations",
    )
    liste_cotisations_brutes = contexte.baremes["cotisations"].get(root_key, [])
    # Retraite progressive : les lignes de surcotisation se calculent avant la
    # CSG, parce que la part salariale complémentaire prise en charge par
    # l'employeur entre dans son assiette (engine/retraite_progressive,
    # `part_complementaire_prise_en_charge`). [] sans réglage : rien ne bouge.
    lignes_retraite_progressive = _surcotisation_retraite_progressive(
        contexte, brut_cotisable, assiettes, liste_cotisations_brutes
    )
    prise_complementaire = part_complementaire_prise_en_charge(lignes_retraite_progressive)
    if prise_complementaire > 0:
        # Revenu d'activité hors L242-1, II : abattement de 1,75 % (L136-2, I),
        # sauf au-delà de quatre plafonds.
        sous_4_plafonds = assiettes["brut_4_plafonds"] >= assiettes["brut"]
        assiettes["csg_crds_base_normale"] = round(
            assiettes["csg_crds_base_normale"]
            + prise_complementaire * (0.9825 if sous_4_plafonds else 1.0),
            2,
        )
    # Chaque cotisation naît corrigée si une correction faite à la main la vise :
    # le total salarial, le plafond de la réduction des heures sup et l'assiette
    # du forfait social lisent la ligne corrigée.
    bulletin_cotisations = LignesCorrigees(journal_du_contexte(contexte), BLOC_COTISATIONS)

    # Exonération apprenti (None si non applicable). Tout est dynamique (barèmes).
    exo_apprenti = contexte_exoneration_apprenti(contexte)
    exoneration_salariale_apprenti = 0.0
    # Stagiaire : cotisations jamais dues sur la gratification (vide pour un salarié).
    exclues_stage = cotisations_exclues_stage(contexte)

    for coti_data in liste_cotisations_brutes:
        coti_id = coti_data.get("id")

        # --- BLOC CORRIGÉ ---
        # On vérifie l'adhésion spécifique du salarié à la prévoyance
        if coti_id in ["prevoyance_cadre", "prevoyance_non_cadre"]:
            continue
        # --- FIN DU BLOC ---

        # Filtres d'application
        if coti_id == "apec":
            if not _apec_due(contexte):
                continue
        elif coti_id == "prevoyance_cadre" and not is_cadre(contexte.statut_salarie):
            continue
        if coti_id == "prevoyance_non_cadre" and is_cadre(contexte.statut_salarie):
            continue
        if coti_id == "mutuelle":
            continue  # Géré manuellement plus bas

        # Mandataire social assimilé salarié : exclu de l'assurance chômage et de
        # l'AGS. Liste surchargeable via payroll_config.mandataire.cotisations_exclues.
        if contexte.is_mandataire:
            cfg_mandataire = contexte.baremes.get("mandataire", {}) or {}
            cotis_exclues = cfg_mandataire.get(
                "cotisations_exclues",
                ["assurance_chomage", "ags", "chomage", "apec"],
            )
            if coti_id in cotis_exclues:
                continue

        # Stagiaire : au-delà de la franchise, la part qui dépasse supporte les
        # cotisations de droit commun, mais jamais la retraite complémentaire,
        # l'assurance chômage (ni l'AGS) ni la contribution au dialogue social,
        # « quel que soit son montant » (BOSS, exonération stagiaires, § 70).
        if str(coti_id or "").lower() in exclues_stage:
            continue

        # Apprentis d'un employeur de moins de 11 salariés : rémunérations
        # exonérées de la contribution à la formation professionnelle (Code du
        # travail, L6331-1 : « Les rémunérations versées aux apprentis sont
        # exonérées de cette contribution ») et de la taxe d'apprentissage
        # (L6241-1-1, I) ; textes lus le 11/11/2026 [R93]. Avant, MAJI les payait.
        if (
            str(coti_id or "") in COTISATIONS_EXONEREES_APPRENTI_MOINS_DE_11
            and contexte.is_apprenti
            and contexte.effectif < lc.SEUIL_EFFECTIF_CFP
        ):
            continue

        libelle = coti_data.get("libelle", "")
        base_id = coti_data.get("base", "brut")
        assiette = assiettes.get(
            base_id,
            assiettes["brut_plafonne"]
            if base_id == "plafond_ss"
            else assiettes["brut"],
        )
        # Le barème dit « brut » pour le chômage et l'AGS : la limite de 4
        # plafonds s'applique (R87, 11/11/2026).
        if str(coti_id or "").lower() in ("assurance_chomage", "ags", "chomage"):
            assiette = assiettes["brut_4_plafonds"]

        taux_salarial = coti_data.get("salarial")
        taux_patronal_brut = coti_data.get("patronal")
        taux_patronal_final = taux_patronal_brut

        if isinstance(taux_patronal_brut, dict):
            if coti_id == "fnal":
                sous_le_seuil = contexte.effectif < lc.SEUIL_EFFECTIF_FNAL
                taux_patronal_final = (
                    taux_patronal_brut.get("taux_moins_50")
                    if sous_le_seuil
                    else taux_patronal_brut.get("taux_50_et_plus")
                )
                # Moins de 50 salariés : 0,10 % sur le salaire limité au plafond (CTP 332) ;
                # 50 et plus : 0,50 % sur la totalité (CTP 236).
                if sous_le_seuil:
                    assiette = assiettes["brut_plafonne"]
            elif coti_id == "CFP":
                taux_patronal_final = (
                    taux_patronal_brut.get("taux_moins_11")
                    if contexte.effectif < lc.SEUIL_EFFECTIF_CFP
                    else taux_patronal_brut.get("taux_11_et_plus")
                )
            elif coti_id in ["taxe_apprentissage", "taxe_apprentissage_solde"]:
                taux_patronal_final = (
                    taux_patronal_brut.get("taux_alsace_moselle")
                    if contexte.is_alsace_moselle
                    else taux_patronal_brut.get("taux_metropole")
                )
            else:
                taux_patronal_final = 0.0

        # Contribution au financement du compte personnel de formation des
        # titulaires de CDD (art. L6331-6 du code du travail) : 1 % de leur
        # rémunération, et d'eux seuls. Le cabinet la facture bien ainsi sur
        # Colorplast — salarié 086 et salarié 130, les deux seuls CDD, portent un point de
        # plus que les sept autres (2,646 % contre 1,646 % du brut, constant sur
        # les 43 bulletins de janvier à juillet 2026).
        if coti_id == "cpf_cdd" and not est_cdd(contexte):
            taux_patronal_final = 0.0
        # Ni ceux « visant les salariés occupant un emploi à caractère saisonnier
        # défini au 3° de l'article L. 1242-2 » (même article ; motifs DSN 03 et
        # 04, code.travail.gouv.fr lu le 11/11/2026) [R93].
        if coti_id == "cpf_cdd" and cdd_saisonnier(contexte):
            continue

        # SMIC mensuel TEMPS PLEIN (non proratisé) — seuils légaux maladie/AF.
        # Centralisé sur le contexte (DRY) sans changer le comportement existant.
        smic_mensuel = contexte.smic_mensuel
        # Bandeaux maladie/AF : supprimés à partir de 2026 (absorbés par la RGDU,
        # cf. legal_constants.ANNEE_BASCULE_RGDU). Avant 2026 : taux réduit sous seuil.
        annee_paie = getattr(contexte, "year", None) or lc.ANNEE_BASCULE_RGDU
        bandeaux_supprimes = annee_paie >= lc.ANNEE_BASCULE_RGDU
        if coti_id == "allocations_familiales":
            taux_patronal_final = (
                coti_data.get("patronal_plein")
                if bandeaux_supprimes or brut_cotisable > 3.5 * smic_mensuel
                else coti_data.get("patronal_reduit")
            )

        elif coti_id == "securite_sociale_maladie":
            taux_patronal_final = (
                coti_data.get("patronal_plein")
                if bandeaux_supprimes or brut_cotisable > 2.5 * smic_mensuel
                else coti_data.get("patronal_reduit")
            )
            if contexte.is_alsace_moselle:
                taux_salarial = coti_data.get("salarial_Alsace_Moselle", 0.0)

        elif coti_id == "at_mp":
            taux_at_mp = taux_at_mp_de_la_societe(contexte.entreprise)
            if taux_at_mp is None:
                # Société sans taux AT/MP (créée à la main, ou avant sa première
                # DSN) : le bulletin se calcule, AT/MP à 0, et le dit. Avant le
                # 04/12, None / 100 faisait échouer la génération (500).
                _alerter_taux_at_mp_manquant(contexte)
                taux_patronal_final = 0.0
            else:
                taux_patronal_final = taux_at_mp / 100.0

        elif coti_id == "assurance_chomage":
            # Taux modulé (bonus-malus) notifié à la société ; l'apprenti reste
            # au taux de droit commun (Comitech, bulletins de 2026).
            taux_module = (
                contexte.entreprise.get("parametres_paie", {})
                .get("taux_specifiques", {})
                .get("taux_assurance_chomage")
            )
            if taux_module is not None and not contexte.is_apprenti:
                taux_patronal_final = float(taux_module) / 100.0

        elif coti_id == "versement_mobilite":
            taux_patronal_final = resoudre_taux_vm_pour_paie(
                contexte.baremes,
                contexte.entreprise,
                alertes=contexte.alertes_baremes,
                jour_reference=_dernier_jour_du_mois_de_paie(contexte),
            )
            if taux_patronal_final is None:
                continue

        if coti_id == "csg" and isinstance(taux_salarial, dict):
            taux_csg_deductible = taux_salarial.get("deductible", 0.0)
            taux_csg_non_deductible = taux_salarial.get("non_deductible", 0.0)
            taux_csg_total = taux_csg_deductible + taux_csg_non_deductible

            # --- Cas apprenti : base CSG/CRDS ISOLÉE (pas de parts patronales) ---
            if exo_apprenti is not None:
                if not exo_apprenti["csg_crds_assujettie"]:
                    # Régime ancien : apprenti totalement exonéré de CSG/CRDS.
                    continue
                # Régime récent : CSG/CRDS sur la seule fraction au-delà du
                # plafond, mais construite comme le droit commun — abattement
                # frais pro sur la rémunération, puis ajout des parts patronales
                # prévoyance/frais santé (non abattues), et isolement de la
                # quote-part d'heures sup. (CSG intégralement non déductible).
                # La quote-part d'HS résiduelle suit la même proratisation que
                # la réduction salariale HS (cf. plus bas) : les HS sont réputées
                # réparties uniformément entre fraction exonérée et fraction due.
                residuel = assiette_residuelle(
                    brut_cotisable, exo_apprenti["plafond"]
                )
                part_remuneration = 1.0 - exo_apprenti["abattement_csg"]
                residuel_hs = (
                    round(remuneration_heures_supp * residuel / brut_cotisable, 2)
                    if brut_cotisable > 0
                    else 0.0
                )
                base_csg_apprenti = round(
                    (residuel - residuel_hs) * part_remuneration
                    + assiettes["csg_parts_patronales"],
                    2,
                )
                base_csg_apprenti_hs = round(residuel_hs * part_remuneration, 2)
                for ligne in [
                    _calculer_une_ligne(
                        "CSG déductible",
                        base_csg_apprenti,
                        taux_csg_deductible,
                        None,
                        coti_id="csg_deductible",
                    ),
                    _calculer_une_ligne(
                        "CSG/CRDS non déductible",
                        base_csg_apprenti,
                        taux_csg_non_deductible,
                        None,
                        coti_id="csg_non_deductible",
                    ),
                    _calculer_une_ligne(
                        "CSG/CRDS sur HS non déductible",
                        base_csg_apprenti_hs,
                        taux_csg_total,
                        None,
                        coti_id="csg_non_deductible",
                    ),
                ]:
                    if ligne:
                        bulletin_cotisations.append(ligne)
                continue

            for ligne in [
                _calculer_une_ligne(
                    "CSG déductible",
                    assiettes["csg_crds_base_normale"],
                    taux_csg_deductible,
                    None,
                    coti_id="csg_deductible",
                ),
                _calculer_une_ligne(
                    "CSG/CRDS non déductible",
                    assiettes["csg_crds_base_normale"],
                    taux_csg_non_deductible,
                    None,
                    coti_id="csg_non_deductible",
                ),
                _calculer_une_ligne(
                    "CSG/CRDS sur HS non déductible",
                    assiettes["csg_crds_base_hs"],
                    taux_csg_total,
                    None,
                    coti_id="csg_non_deductible",
                ),
            ]:
                if ligne:
                    bulletin_cotisations.append(ligne)
            continue

        if isinstance(taux_patronal_final, str):
            taux_patronal_final = 0.0

        ligne_calculee = _calculer_une_ligne(
            libelle,
            assiette,
            taux_salarial,
            taux_patronal_final,
            coti_id=coti_id,
            # Bases "tranche_2" et "assiette_cet" : régularisation progressive
            # Agirc-Arrco, cf. `_cumul_agirc_arrco_debut_mois` — l'assiette peut
            # légitimement devenir négative (jamais plafonnée à 0) un mois donné.
            autoriser_assiette_negative=(base_id in ("tranche_2", "assiette_cet")),
        )

        if ligne_calculee:
            bulletin_cotisations.append(ligne_calculee)

        # --- Exonération salariale apprenti (cotisations légales/conv. non exclues) ---
        # On accumule la part salariale calculée sur la fraction <= plafond.
        # Mutuelle/prévoyance/APEC restent dues (listées dans cotisations_exclues).
        if (
            exo_apprenti is not None
            and taux_salarial
            and not isinstance(taux_salarial, dict)
            and coti_id not in exo_apprenti["cotisations_exclues"]
            and coti_id
            not in ("csg", "csg_deductible", "csg_non_deductible", "crds")
        ):
            base_exoneree = min(assiette, exo_apprenti["plafond"])
            exoneration_salariale_apprenti += round(
                taux_salarial * base_exoneree, 2
            )

    # Contrat de professionnalisation : exonérations patronales éventuelles
    # (vides par défaut — la réduction générale couvre déjà l'historique).
    for ligne_pro in exonerations_patronales_professionnalisation(
        contexte, salaire_brut
    ):
        bulletin_cotisations.append(enrichir_ligne_cotisation(ligne_pro))

    # Contrôle (non bloquant) du salaire minimum conventionnel alternant.
    alerte_salaire = controle_salaire_minimum_alternant(contexte, salaire_brut)
    if alerte_salaire is not None and isinstance(contexte.alertes_baremes, list):
        contexte.alertes_baremes.append(alerte_salaire)

    # Ligne d'allègement visible : exonération des cotisations salariales apprenti.
    if exo_apprenti is not None and exoneration_salariale_apprenti > 0:
        bulletin_cotisations.append(
            enrichir_ligne_cotisation(
                {
                    "libelle": "Exonération cotisations salariales apprenti",
                    "base": round(min(salaire_brut, exo_apprenti["plafond"]), 2),
                    "taux_salarial": None,
                    "montant_salarial": -round(exoneration_salariale_apprenti, 2),
                    "taux_patronal": None,
                    "montant_patronal": 0.0,
                },
                coti_id="exoneration_apprenti_salariale",
            )
        )

    # Retraite progressive : vieillesse (et complémentaire) sur un temps plein,
    # lignes « Surcotisation retraite progressive » (engine/retraite_progressive).
    # Sans réglage sur la fiche, aucune ligne : bulletin inchangé au centime.
    # Calculées avant la boucle (leur CSG en dépend), posées ici.
    bulletin_cotisations.extend(lignes_retraite_progressive)

    # Ajout manuel des cotisations forfaitaires (mutuelle, etc.)
    mutuelle_spec = contexte.contrat.get("specificites_paie", {}).get("mutuelle", {})
    if not isinstance(mutuelle_spec, dict):
        mutuelle_spec = {}
    # Congé parental total commencé avant le mois, métallurgie : aucune ligne de
    # mutuelle (annexe 9, art. 9.2.b ; engine/conge_parental). Le forfait social
    # suit les lignes : il n'en porte plus la part patronale.
    if mutuelle_spec.get("adhesion") and not mutuelle_suspendue(contexte):
        # Nouveau format : charger depuis company_mutuelle_types si mutuelle_type_ids présent
        mutuelle_type_ids = mutuelle_spec.get("mutuelle_type_ids", [])
        if mutuelle_type_ids:
            # Jamais sautées : une lecture impossible arrête le calcul (engine/mutuelles.py).
            for mutuelle in mutuelles_du_salarie(contexte, mutuelle_type_ids):
                bulletin_cotisations.append(
                    enrichir_ligne_cotisation(
                        {
                            "libelle": mutuelle.get("libelle", "Mutuelle Frais de Santé"),
                            "base": None,
                            "taux_salarial": None,
                            "montant_salarial": float(mutuelle.get("montant_salarial", 0.0)),
                            "taux_patronal": None,
                            "montant_patronal": float(mutuelle.get("montant_patronal", 0.0)),
                        },
                        coti_id="mutuelle",
                    )
                )

        # Ancien format : lignes_specifiques (rétrocompatibilité)
        lignes_specifiques = mutuelle_spec.get("lignes_specifiques", [])
        for ligne in lignes_specifiques:
            bulletin_cotisations.append(
                enrichir_ligne_cotisation(
                    {
                        "libelle": ligne.get("libelle", "Mutuelle Frais de Santé"),
                        "base": None,
                        "taux_salarial": None,
                        "montant_salarial": ligne.get("montant_salarial", 0.0),
                        "taux_patronal": None,
                        "montant_patronal": ligne.get("montant_patronal", 0.0),
                    },
                    coti_id="mutuelle",
                )
            )

        # Fallback montants inline (sans mutuelle_type_ids ni lignes_specifiques)
        if (
            not mutuelle_type_ids
            and not lignes_specifiques
            and (
                mutuelle_spec.get("montant_salarial") is not None
                or mutuelle_spec.get("montant_patronal") is not None
            )
        ):
            bulletin_cotisations.append(
                enrichir_ligne_cotisation(
                    {
                        "libelle": mutuelle_spec.get("libelle", "Mutuelle Frais de Santé"),
                        "base": None,
                        "taux_salarial": None,
                        "montant_salarial": float(
                            mutuelle_spec.get("montant_salarial", 0.0) or 0.0
                        ),
                        "taux_patronal": None,
                        "montant_patronal": float(
                            mutuelle_spec.get("montant_patronal", 0.0) or 0.0
                        ),
                    },
                    coti_id="mutuelle",
                )
            )

    # Indemnités de rupture : CSG/CRDS au-delà du minimum et contribution
    # patronale de 40 % (engine/regime_indemnites_rupture).
    bulletin_cotisations.extend(lignes_cotisations_indemnites_rupture(contexte))

    if ligne_exo_stage is not None:
        bulletin_cotisations.insert(0, ligne_exo_stage)
    log_payroll_debug(logger, '\n--- 🔍 DEBUG PRÉVOYANCE ---')
    prevoyance_spec = contexte.contrat.get("specificites_paie", {}).get(
        "prevoyance", {}
    )
    if not isinstance(prevoyance_spec, dict):
        prevoyance_spec = {}
    adhesion_prevoyance = prevoyance_spec.get("adhesion", False)
    log_payroll_debug(logger, f'  -> Statut du salarié: {contexte.statut_salarie}')
    log_payroll_debug(logger, f'  -> Adhésion prévoyance détectée dans le contrat: {adhesion_prevoyance}')

    alerte_prevoyance = alerte_prevoyance_cadre(
        is_cadre(contexte.statut_salarie),
        bool(adhesion_prevoyance),
        prevoyance_spec.get("lignes_specifiques"),
    )
    if alerte_prevoyance is not None and isinstance(contexte.alertes_baremes, list):
        if not any(
            isinstance(a, dict) and a.get("code") == alerte_prevoyance["code"]
            for a in contexte.alertes_baremes
        ):
            contexte.alertes_baremes.append(alerte_prevoyance)

    # Lignes de la fiche, cadre comme non-cadre : un taux saisi en % se signale.
    if adhesion_prevoyance and isinstance(contexte.alertes_baremes, list):
        for alerte in alertes_taux_prevoyance(prevoyance_spec.get("lignes_specifiques")):
            if alerte not in contexte.alertes_baremes:
                contexte.alertes_baremes.append(alerte)

    if adhesion_prevoyance and is_cadre(contexte.statut_salarie):
        logger.info('  -> ✅ Branche CADRE sélectionnée.')
        # Cas CADRE : on lit les lignes depuis le contrat.json
        lignes_specifiques = prevoyance_spec.get("lignes_specifiques", [])
        log_payroll_debug(logger, f'  -> Lignes spécifiques trouvées pour le cadre: {len(lignes_specifiques)}')
        for ligne in lignes_specifiques:
            base_id = ligne.get("base", "brut_plafonne")
            assiette = assiettes.get(base_id, 0.0)
            ligne_calculee = _calculer_une_ligne(
                ligne.get("libelle"),
                assiette,
                ligne.get("salarial"),
                ligne.get("patronal"),
                coti_id="prevoyance_cadre",
                # Tranche B : régularisation progressive du plafond, comme la
                # retraite complémentaire (l'assiette peut être négative).
                autoriser_assiette_negative=(base_id == "tranche_2"),
            )
            if ligne_calculee:
                bulletin_cotisations.append(ligne_calculee)
                log_payroll_debug(logger, f'    -> Ligne calculée (Cadre): {ligne_calculee}')

    elif adhesion_prevoyance and not is_cadre(contexte.statut_salarie):
        logger.info('  -> ✅ Branche NON-CADRE sélectionnée.')
        lignes_specifiques = prevoyance_spec.get("lignes_specifiques", [])
        if lignes_specifiques:
            log_payroll_debug(
                logger,
                f'  -> Lignes spécifiques non-cadre: {len(lignes_specifiques)}',
            )
            for ligne in lignes_specifiques:
                base_id = ligne.get("base", "brut_plafonne")
                assiette = assiettes.get(base_id, 0.0)
                ligne_calculee = _calculer_une_ligne(
                    ligne.get("libelle"),
                    assiette,
                    ligne.get("salarial"),
                    ligne.get("patronal"),
                    coti_id="prevoyance_non_cadre",
                    autoriser_assiette_negative=(base_id == "tranche_2"),
                )
                if ligne_calculee:
                    bulletin_cotisations.append(ligne_calculee)
        else:
            coti_data = contexte.get_cotisation_by_id("prevoyance_non_cadre")
            if coti_data:
                log_payroll_debug(
                    logger,
                    f"  -> Règle 'prevoyance_non_cadre' barème global: {json.dumps(coti_data)}",
                )
                assiette = assiettes.get(coti_data.get("base", "brut_plafonne"), 0.0)
                ligne_calculee = _calculer_une_ligne(
                    coti_data.get("libelle"),
                    assiette,
                    coti_data.get("salarial"),
                    coti_data.get("patronal"),
                    coti_id="prevoyance_non_cadre",
                )
                if ligne_calculee:
                    bulletin_cotisations.append(ligne_calculee)
            else:
                logger.warning(
                    "  -> ❌ Règle 'prevoyance_non_cadre' INTROUVABLE dans les barèmes."
                )
    else:
        logger.warning("  -> ❌ Aucune branche de calcul de prévoyance n'a été exécutée.")

    # Forfait social : la loi, pas la fiche (décision d'Alexandre du 03/11/2026).
    # 8 % (CSS L137-16) sur toutes les parts patronales santé et prévoyance
    # (`_assiette_forfait_social`, vérifiée sur Quadra et Cegid), à partir de
    # 11 salariés : en dessous, l'employeur n'y est pas assujetti (L137-15).
    # Une seule ligne, adhérent à la prévoyance ou non : la mutuelle patronale
    # seule y est soumise.
    if contexte.effectif >= lc.SEUIL_EFFECTIF_FORFAIT_SOCIAL_PREVOYANCE:
        ligne_fs = _calculer_une_ligne(
            "Forfait social 8% sur prévoyance",
            _assiette_forfait_social(bulletin_cotisations),
            None,
            lc.TAUX_FORFAIT_SOCIAL_PREVOYANCE,
            coti_id="forfait_social",
        )
        if ligne_fs:
            bulletin_cotisations.append(ligne_fs)
    log_payroll_debug(logger, '--- FIN DEBUG PRÉVOYANCE ---\n')

    retraite_sup_spec = contexte.contrat.get("specificites_paie", {}).get(
        "retraite_sup", {}
    )
    if not isinstance(retraite_sup_spec, dict):
        retraite_sup_spec = {}
    if retraite_sup_spec.get("adhesion") and is_cadre(contexte.statut_salarie):
        for ligne in retraite_sup_spec.get("lignes_specifiques", []):
            base_id = ligne.get("base", "brut_plafonne")
            assiette = assiettes.get(base_id, 0.0)
            ligne_calculee = _calculer_une_ligne(
                ligne.get("libelle"),
                assiette,
                ligne.get("salarial"),
                ligne.get("patronal"),
                coti_id="retraite_sup",
            )
            if ligne_calculee:
                bulletin_cotisations.append(ligne_calculee)
                # Forfait social sur la retraite supplémentaire : 20 %, sans
                # l'exonération des moins de 11 salariés qui vaut pour les 8 %
                # de la prévoyance. Relevé sur salarié 146 (Colorplast) tous les mois
                # de 2026 : 19,00 € sur 94,98 € de part patronale.
                taux_fs = float(ligne.get("forfait_social") or 0.0)
                if taux_fs > 0 and ligne_calculee.get("montant_patronal", 0) > 0:
                    ligne_fs = _calculer_une_ligne(
                        f"Forfait social {taux_fs * 100:.0f}% sur retraite supplémentaire",
                        ligne_calculee["montant_patronal"],
                        None,
                        taux_fs,
                        coti_id="forfait_social",
                    )
                    if ligne_fs:
                        bulletin_cotisations.append(ligne_fs)

    # Ajout de la réduction salariale sur les heures supplémentaires
    if remuneration_heures_supp > 0:
        taux_reduction = (
            contexte.baremes.get("heures_supp", {})
            .get("reduction_salariale", {})
            .get("taux_reduction", {})
            .get("plafond_legal", 0.0)
        )
        # Apprenti : la fraction de rémunération <= plafond est déjà exonérée de
        # TOUTES les cotisations salariales, donc aucune cotisation n'est due sur
        # la quote-part d'heures sup. qu'elle contient. La réduction ne porte que
        # sur la part excédant le plafond, à proportion des HS dans le brut
        # (BOSS-Exo.HS / Urssaf : réduction limitée aux cotisations effectivement
        # dues). Vaut pour les deux régimes (79 % et 50 % du SMIC).
        base_reduction = remuneration_heures_supp
        if exo_apprenti is not None and brut_cotisable > 0:
            base_reduction = round(
                remuneration_heures_supp
                * assiette_residuelle(brut_cotisable, exo_apprenti["plafond"])
                / brut_cotisable,
                2,
            )
        montant_reduction_theorique = round(base_reduction * taux_reduction, 2)
        # Plafond légal MENSUEL (BOSS-Exo.HS-40, URSSAF) : la réduction ne peut
        # jamais excéder les cotisations salariales réellement dues par le
        # salarié sur la période — ce n'est PAS un plafond annuel cumulé (à ne
        # pas confondre avec le plafond fiscal IR de 7 500 €, mécanisme distinct).
        # On plafonne donc au total des cotisations salariales déjà calculées
        # à ce stade (toutes les lignes précédentes, exonérations incluses).
        cotisations_salariales_dues = round(
            sum(
                ligne.get("montant_salarial", 0.0) or 0.0
                for ligne in bulletin_cotisations
            ),
            2,
        )
        montant_reduction_plafonne = min(
            montant_reduction_theorique, max(cotisations_salariales_dues, 0.0)
        )
        montant_reduction = round(-montant_reduction_plafonne, 2)
        taux_salarial_effectif = (
            round(montant_reduction / base_reduction, 6)
            if base_reduction
            else -taux_reduction
        )
        bulletin_cotisations.append(
            enrichir_ligne_cotisation(
                {
                    "libelle": "Réduction de cotisations sur heures sup.",
                    "base": base_reduction,
                    "taux_salarial": taux_salarial_effectif,
                    "montant_salarial": montant_reduction,
                    "taux_patronal": None,
                    "montant_patronal": 0.0,
                },
                coti_id="reduction_hs_salariale",
            )
        )

    # Ajout de la déduction forfaitaire patronale sur les heures supplémentaires
    regles_deduction = contexte.baremes.get("heures_supp", {}).get(
        "deduction_patronale", {}
    )
    if total_heures_supp > 0 and regles_deduction:
        montant_par_heure = 0.0
        for palier in regles_deduction.get("montants_forfaitaires", []):
            if (
                palier.get("effectif_min", 0)
                <= contexte.effectif
                <= palier.get("effectif_max", 19)
            ):
                montant_par_heure = palier.get("montant_par_heure_sup_eur", 0.0)
                break

        if montant_par_heure > 0:
            montant_deduction = -_produit_arrondi_centime(
                total_heures_supp, montant_par_heure
            )
            bulletin_cotisations.append(
                enrichir_ligne_cotisation(
                    {
                        "libelle": "Déduction forfaitaire heures suppl. pat.",
                        "base": total_heures_supp,
                        "taux_salarial": None,
                        "montant_salarial": 0.0,
                        "taux_patronal": None,
                        "montant_patronal": montant_deduction,
                    },
                    coti_id="deduction_hs_patronale",
                )
            )

    if adhesion_prevoyance and isinstance(contexte.alertes_baremes, list):
        alerte_minimum = alerte_minimum_cadre_du_bulletin(contexte, salaire_brut, bulletin_cotisations)
        if alerte_minimum is not None and alerte_minimum not in contexte.alertes_baremes:
            contexte.alertes_baremes.append(alerte_minimum)

    total_cotisations_salariales = sum(
        ligne.get("montant_salarial", 0.0) or 0.0 for ligne in bulletin_cotisations
    )
    bulletin_cotisations = [
        enrichir_ligne_cotisation(ligne) for ligne in bulletin_cotisations
    ]
    logger.info('INFO: Calcul des cotisations terminé.')
    return bulletin_cotisations, round(total_cotisations_salariales, 2)
