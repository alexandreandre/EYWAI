from app.core.logging import get_logger

logger = get_logger("modules.payroll.engine.calcul_brut_forfait")
# moteur_paie/calcul_brut_forfait.py
"""
Module de calcul du salaire brut pour les employés en forfait jour.

Le forfait jour fonctionne différemment du mode horaire :
- Pas d'heures supplémentaires (forfait annuel)
- Salaire généralement fixe
- Absences déduites en jours, pas en heures
- Pas de calcul de taux horaire
"""

from .contexte import ContextePaie
from .indemnites_sortie_brut import lignes_indemnites_sortie_soumises
from datetime import date, timedelta
from typing import Dict, Any, List, Optional
from app.shared.domain.employment_rules import is_cadre
from .calcul_conges import calculer_indemnite_conges
from .calcul_brut import (
    LIBELLES_ARRET,
    _parse_date_contrat,
    _nature_de_l_arret,
    LIBELLE_ICCP_DEPART,
    _calculer_iccp_cdd,
    _calculer_iccp_depart,
    _calculer_ifm_interim,
    _alerte_prime_anciennete_remplacee,
    _prime_saisie_hors_assiette_activite_partielle,
    _calculer_prime_precarite_cdd,
    _saisie_prime_anciennete_du_mois,
    _format_jours_conges,
    ligne_en_jours,
    lignes_conges_en_jours,
    _jour_ferie_est_paye,
    _jours_evenement_conges,
    _quotite_absence,
    _libelle_dates_conges,
    feries_retenus_avec_leur_absence,
    iccp_saisie_au_mois,
    montant_iccp_saisie,
)
from .activite_partielle import heures_chomees_des_saisies
from .forfait_individuel import jours_du_forfait_de_la_fiche
from .temps_travail_mois import TempsDuMois, jours_ouvres_hors_feries, quotite_forfait
from .legal_constants import DUREE_LEGALE_HEBDO
from .methode_retenue_absence import METHODE_RETENUE_HORAIRE_REEL, methode_des_parametres

#: Une journée de forfait vaut 7 h (fiche « forfaits jours » du ministère du
#: Travail) : les heures chômées d'activité partielle en jours.
HEURES_JOURNEE_FORFAIT = 7.0

# Jours ouvrés moyens par mois (261 j / 12) : valorisation d'une journée de
# forfait, à défaut d'un paramètre société `forfait_jours_ouvres_mois`.
JOURS_OUVRES_MOYENS_MOIS = 21.67


def _jours_ouvres_du_mois_civil(annee: int, mois: int) -> int:
    """Du lundi au vendredi, fériés compris (même compte que la retenue réelle aux heures)."""
    premier = date(annee, mois, 1)
    suivant = date(annee + (mois == 12), mois % 12 + 1, 1)
    return sum(1 for k in range((suivant - premier).days) if (premier + timedelta(days=k)).weekday() < 5)


def _diviseur_jour_absence(contexte: ContextePaie, fin_periode: Optional[date] = None) -> float:
    """Nombre de jours ouvrés retenu pour valoriser UNE journée d'absence en
    forfait jour (arrêt, absence non rémunérée, férié non payé).

    Convention de paie, pas règle légale : 21,67 (moyenne légale) par défaut,
    un cabinet peut retenir 22 (`companies.settings.forfait_jours_ouvres_mois`).
    Retenue « réelle » de la société (D4, `methode_retenue_absence`) : les jours
    ouvrés du mois du bulletin. Les congés payés restent valorisés sur la moyenne
    21,67 (méthode du maintien), quel que soit ce paramètre.
    """
    parametres = contexte.entreprise.get("parametres_paie", {}) or {}
    if methode_des_parametres(parametres) == METHODE_RETENUE_HORAIRE_REEL:
        annee, mois = getattr(contexte, "year", None), getattr(contexte, "month", None)
        if not (isinstance(annee, int) and isinstance(mois, int) and 1 <= mois <= 12) and fin_periode:
            annee, mois = fin_periode.year, fin_periode.month
        if isinstance(annee, int) and isinstance(mois, int) and 1 <= mois <= 12:
            return float(_jours_ouvres_du_mois_civil(annee, mois))
    brut = parametres.get(
        "forfait_jours_ouvres_mois"
    )
    try:
        valeur = float(brut) if brut is not None else 0.0
    except (TypeError, ValueError):
        valeur = 0.0
    return valeur if valeur > 0 else JOURS_OUVRES_MOYENS_MOIS
from .salary_evolution_brut import (
    lignes_rappel_salaire,
    salaire_contractuel_avec_evolution,
)
from app.modules.payroll.engine.lien_saisie import lier_a_la_saisie
from app.modules.payroll.engine.codes_des_lignes import BLOC_BRUT
from app.modules.payroll.engine.conge_parental import RetenuesDuCongeParental
from app.modules.payroll.engine.mi_temps_therapeutique import CLE_TEMPS_PAYE
from app.modules.payroll.engine.corrections_manuelles import LignesCorrigees, journal_du_contexte

#: Jours travaillés ou payés d'un mois au forfait : sans aucun d'eux, le mois
#: est sans travail (la règle des fériés d'une absence le traite à part). Un jour
#: du mi-temps thérapeutique qui a payé du temps (`CLE_TEMPS_PAYE`) en est un.
TYPES_JOURS_TRAVAILLES_OU_PAYES = frozenset(
    {"travail_base", "travail", "conges_payes", "ecole", "rtt", "formation"}
)

#: Les retenues d'absence qui entrent dans le rapport des salaires de la
#: réduction générale au forfait jours (`retenues_absence_mois`).
FAMILLES_RETENUES_FORFAIT = (
    "brut:absence_entree_sortie",
    "brut:absence_injustifiee",
    "brut:absence_non_remuneree",
    "brut:absence_ferie_non_paye",
    "brut:absence_maladie",
    "brut:arret",
    "brut:retenue_absence_mois_complet",
    "brut:retenue_arret_reporte_periode",
)


def _aligner_le_maintien_sur_la_retenue(contexte: ContextePaie, salaire_journalier_absence: float) -> None:
    """Retenue « réelle » (D4) : le maintien relit `coefficient_horaire_reel` (comme
    aux heures) pour qu'une journée maintenue rende exactement la journée retenue
    (salaire ÷ jours ouvrés du mois), et non la journée lissée (÷ 21,67). En
    « lissée », rien n'est posé : le maintien reste celui d'avant."""
    parametres = contexte.entreprise.get("parametres_paie", {}) or {}
    if methode_des_parametres(parametres) != METHODE_RETENUE_HORAIRE_REEL:
        return
    from .calcul_brut import _get_salaire_horaire_base

    try:
        taux = _get_salaire_horaire_base(contexte, float(contexte.duree_hebdo_contrat or 0.0))
    except Exception:  # noqa: BLE001 — taux illisible : le maintien signale déjà son repli
        return
    journee_lissee = float(taux or 0.0) * (DUREE_LEGALE_HEBDO / 5.0)
    if journee_lissee > 0:
        contexte.coefficient_horaire_reel = salaire_journalier_absence / journee_lissee


def _construire_ligne_avantages_en_nature(
    contexte: ContextePaie,
) -> Dict[str, Any] | None:
    """
    Construit la ligne d'avantages en nature (identique au mode horaire).
    """
    total_avantages = 0.0
    regles_aen = contexte.entreprise.get("parametres_paie", {}).get(
        "avantages_en_nature", {}
    ) or {}
    situation_salarie_aen = contexte.contrat.get("remuneration", {}).get(
        "avantages_en_nature", {}
    ) or {}

    situation_repas = situation_salarie_aen.get("repas", {})
    if situation_repas.get("nombre_par_mois", 0) > 0:
        valeur_forfaitaire_repas = regles_aen.get("repas_valeur_forfaitaire", 0.0)
        total_avantages += situation_repas["nombre_par_mois"] * valeur_forfaitaire_repas

    situation_logement = situation_salarie_aen.get("logement", {})
    if situation_logement.get("beneficie"):
        bareme_logement = regles_aen.get("logement_bareme_forfaitaire", [])
        salaire_mensuel = contexte.salaire_base_mensuel
        nb_pieces = situation_logement.get("nombre_pieces_principales", 1)
        for tranche in bareme_logement:
            if salaire_mensuel <= tranche.get("remuneration_max", float("inf")):
                valeur = tranche["valeur_1_piece"]
                if nb_pieces > 1:
                    valeur += tranche["valeur_par_piece"] * (nb_pieces - 1)
                total_avantages += valeur
                break

    situation_pret = situation_salarie_aen.get("pret_employeur", {})
    if isinstance(situation_pret, dict):
        montant_pret = situation_pret.get("montant_mensuel", 0) or 0
        if montant_pret > 0:
            total_avantages += float(montant_pret)

    if total_avantages > 0:
        return {
            "libelle": "Avantages en nature",
            "quantite": None,
            "taux": None,
            "gain": round(total_avantages, 2),
            "perte": None,
        }
    return None


def _calculer_prime_anciennete(
    contexte: ContextePaie,
    *,
    date_debut_periode: date,
    date_fin_periode: date,
    jours_maintien: Optional[set[int | date]] = None,
    temps_du_mois: Optional[TempsDuMois] = None,
) -> Dict[str, Any] | None:
    # La prime d'ancienneté de la CCN plasturgie (IDCC 292) est réservée aux
    # non-cadres (ouvriers/employés/techniciens). Les salariés en forfait jour
    # cadres n'y ont pas droit — les bulletins Cegid ne la portent pas
    # (cf. salarié 174/salarié 095/salarié 145/salarié 029/salarié 024 mai 2026 : base = brut exact,
    # sans ligne prime d'ancienneté).
    if is_cadre(contexte.statut_salarie):
        return None

    from app.modules.payroll.engine.prime_anciennete import calculer_ligne_prime_anciennete

    ligne = calculer_ligne_prime_anciennete(
        contexte,
        date_debut_periode=date_debut_periode,
        date_fin_periode=date_fin_periode,
        jours_maintien=jours_maintien,
        temps_du_mois=temps_du_mois,
    )
    if not ligne:
        return None
    ligne.pop("meta", None)
    return ligne


def lignes_des_jours_payes_au_forfait(
    contexte: ContextePaie,
    jours: list[dict[str, Any]],
    *,
    deja_au_calendrier: set[str],
    exclus: set[date],
    fin_de_la_reprise: date | None,
    date_debut_periode: date,
    date_fin_periode: date,
    valeur_jour_conges: float,
    valeur_jour_absence: float,
) -> list[dict[str, Any]]:
    """Les lignes, en jours, des congés payés et des événements familiaux du forfait.

    Congés : « Absence congés payés (n jours : dates) » au maintien (salaire ÷
    21,67, la valeur des congés au forfait), puis l'indemnité, le plus avantageux
    du maintien et du dixième comme aux heures (L3141-24 vaut pour tous les
    salariés ; L3121-62 n'écarte au forfait jours que les durées du travail).
    Événement familial : une retenue par jour sur la journée
    d'absence de la société, puis « Maintien de salaire (événement familial) »
    de leur somme, comme aux heures. Un jour hors de la période, du contrat ou
    du mois repris, un week-end, ou un jour qui a déjà son événement, n'imprime
    rien.
    """
    conges: list[dict[str, Any]] = []
    familiaux: list[tuple[date, dict[str, Any]]] = []
    for evenement in sorted(jours, key=lambda e: str(e.get("date_complete") or "")):
        try:
            jour = date.fromisoformat(str(evenement.get("date_complete") or "")[:10])
        except ValueError:
            continue
        if not (date_debut_periode <= jour <= date_fin_periode) or jour.weekday() >= 5:
            continue
        if jour in exclus or (fin_de_la_reprise and jour <= fin_de_la_reprise):
            continue
        if jour.isoformat() in deja_au_calendrier:
            continue
        if evenement.get("type") == "conges_payes":
            conges.append(evenement)
        elif evenement.get("type") == "evenement_familial":
            familiaux.append((jour, evenement))
    lignes: list[dict[str, Any]] = []
    if conges:
        jours_conges = sum(_jours_evenement_conges(ev) for ev in conges)
        dates = _libelle_dates_conges(conges)
        libelle = "Absence congés payés " + (
            f"({_format_jours_conges(jours_conges)} : {dates})"
            if dates
            else f"({_format_jours_conges(jours_conges)})"
        )
        resultat = calculer_indemnite_conges(
            contexte, jours_conges, 0.0, valeur_du_jour=valeur_jour_conges
        )
        lignes.extend(lignes_conges_en_jours(libelle, resultat))
    if familiaux:
        total = 0.0
        jours_familiaux = 0.0
        for jour, evenement in familiaux:
            quotite = _jours_evenement_conges(evenement)
            retenue = round(quotite * valeur_jour_absence, 2)
            total += retenue
            jours_familiaux += quotite
            lignes.append(
                ligne_en_jours(f"Absence événement familial du {jour:%d/%m/%y}", quotite, perte=retenue)
            )
        lignes.append(
            ligne_en_jours(
                "Maintien de salaire (événement familial)", jours_familiaux, gain=round(total, 2)
            )
        )
    return lignes


def _jours_evenement_absence(evenement: Dict[str, Any]) -> float:
    """Jours imputés sur un jour d'absence en forfait jour.

    En forfait jour l'unité portante est le JOUR (`heures = 1` signifie 1 jour) :
    un jour d'arrêt est posé `heures_prevues=0` — côté horaire c'est le signal
    d'imputer la journée entière (`calcul_brut._heures_evenement_absence` replie
    sur la référence journalière légale), ici il vaut donc 1 jour. Le plafond à 1
    garantit qu'un jour calendaire ne peut jamais coûter plus d'une journée de
    forfait, même si la quantité du jour a été saisie en heures (7,0/7,5) par un
    template horaire.
    """
    heures = evenement.get("heures")
    if heures is None or heures == 0:
        return 1.0
    return min(float(heures), 1.0)


def _calculer_deduction_absence_forfait_jour(
    contexte: ContextePaie, nombre_jours_absence: int, salaire_journalier: float
) -> Dict[str, Any]:
    """
    Calcule la déduction pour une absence en forfait jour.

    Args:
        contexte: Contexte de paie
        nombre_jours_absence: Nombre de jours d'absence
        salaire_journalier: Salaire journalier (salaire mensuel / nombre de jours ouvrés)

    Returns:
        Dictionnaire avec les informations de déduction
    """
    montant_deduction = round(nombre_jours_absence * salaire_journalier, 2)
    return {
        "libelle": f"Absence injustifiée ({nombre_jours_absence} jour{'s' if nombre_jours_absence > 1 else ''})",
        "quantite": nombre_jours_absence,
        "taux": round(salaire_journalier, 4),
        "gain": None,
        "perte": montant_deduction,
    }


def _brut_des_lignes(lignes: List[Dict[str, Any]], salaire_contractuel: float) -> float:
    """Le brut des lignes, comme le total plus bas : retenues plafonnées au
    salaire du forfait, jamais négatif."""
    gains = sum(l.get("gain", 0.0) or 0.0 for l in lignes if not l.get("is_sous_total"))
    pertes = min(sum(l.get("perte", 0.0) or 0.0 for l in lignes), salaire_contractuel)
    return max(gains - pertes, 0.0)


def _date_de_sortie(contexte: ContextePaie) -> Optional[date]:
    contrat = contexte.contrat.get("contrat", {}) or {}
    try:
        return date.fromisoformat(
            str(contrat.get("date_sortie") or contrat.get("date_fin_contrat"))[:10]
        )
    except (TypeError, ValueError):
        return None


def reference_du_mois_civil_si_periode_decalee(
    contexte: ContextePaie,
    debut_periode: date,
    fin_periode: date,
    feries_periode: set[date],
) -> float | None:
    """Jours ouvrés hors fériés du mois civil du bulletin, quand la période de paie
    de la société ne l'est pas : la référence des jours d'activité partielle, que
    le bulletin paie au mois civil (R5122-14, `bornes_du_bulletin`). None sans
    décalage (rien ne change) ou sans mois du bulletin (appelant hors générateur).

    Fériés : ceux du calendrier pour les jours de la période, la liste légale pour
    les jours du mois civil qui en sortent (le calendrier du forfait n'a que la
    période).
    """
    annee, mois = getattr(contexte, "year", None), getattr(contexte, "month", None)
    if not isinstance(annee, int) or not isinstance(mois, int) or not 1 <= mois <= 12:
        return None
    from app.shared.domain.periode_variables import bornes_mois_civil
    from app.shared.domain.suspension_non_indemnisee import feries_des_annees

    debut, fin = bornes_mois_civil(annee, mois)
    if (debut, fin) == (debut_periode, fin_periode):
        return None
    feries = {jour for jour in feries_periode if debut <= jour <= fin} | {
        jour
        for jour in feries_des_annees(annee, annee)
        if debut <= jour <= fin and not debut_periode <= jour <= fin_periode
    }
    return float(len(jours_ouvres_hors_feries(debut, fin, feries)))


def bornes_de_la_sortie(contexte: ContextePaie) -> Optional[tuple[date, date]]:
    """Le mois civil du bulletin quand le contrat finit au plus tard ce mois-là
    ([H12]) : la sortie s'y paie, avec son prorata, comme au moteur des
    heures. None hors du moteur forfait (bornes non posées) ou sans sortie."""
    bornes = getattr(contexte, "bornes_du_depart", None)
    sortie = _date_de_sortie(contexte)
    if not bornes or sortie is None or sortie > bornes[1]:
        return None
    return bornes


def _ajouter_lignes_de_fin_de_contrat(
    contexte: ContextePaie,
    lignes: List[Dict[str, Any]],
    *,
    salaire_contractuel: float,
    valeur_jour: float,
    date_debut_periode: date,
    date_fin_periode: date,
    primes_saisies: Optional[List[Dict[str, Any]]] = None,
) -> None:
    """Une indemnité de congés saisie au mois l'emporte sur le calcul, qui ne
    s'y ajoute pas, et reste hors de l'assiette de la précarité
    (calcul_brut.iccp_saisie_au_mois)."""
    iccp_saisie = iccp_saisie_au_mois(primes_saisies)
    brut_hors_precarite = _brut_des_lignes(lignes, salaire_contractuel)
    montant_fin = 0.0
    ligne_precarite = _calculer_prime_precarite_cdd(
        contexte,
        brut_hors_precarite - montant_iccp_saisie(primes_saisies),
        date_debut_periode,
        date_fin_periode,
    )
    if ligne_precarite:
        lignes.append(ligne_precarite)
        montant_fin = ligne_precarite.get("gain", 0.0) or 0.0
    ligne_ifm = _calculer_ifm_interim(
        contexte, brut_hors_precarite, date_debut_periode, date_fin_periode
    )
    if ligne_ifm:
        lignes.append(ligne_ifm)
        montant_fin = ligne_ifm.get("gain", 0.0) or 0.0
    ligne_iccp = None if iccp_saisie else _calculer_iccp_cdd(
        contexte,
        brut_hors_precarite,
        montant_fin,
        date_debut_periode,
        date_fin_periode,
        lignes_brut=lignes,
        valeur_jour=valeur_jour,
    )
    if ligne_iccp:
        lignes.append(ligne_iccp)
    iccp_legale_calculee, ligne_iccp_depart = (False, None) if iccp_saisie else _calculer_iccp_depart(
        contexte,
        brut_hors_precarite,
        date_debut_periode,
        date_fin_periode,
        valeur_jour=valeur_jour,
        lignes_brut=lignes,
    )
    if ligne_iccp_depart:
        lignes.append(ligne_iccp_depart)
    # Indemnités du dossier de départ soumises à cotisations (préavis, congés
    # payés) : dans le brut, pas après les cotisations ; l'indemnité de congés
    # du dossier cède la place à la règle par période quand elle a été calculée.
    lignes_sortie = lignes_indemnites_sortie_soumises(contexte)
    if iccp_legale_calculee or iccp_saisie:
        lignes_sortie = [l for l in lignes_sortie if l.get("libelle") != LIBELLE_ICCP_DEPART]
    lignes.extend(lignes_sortie)


def _jours_ouvres_entre(debut: date, fin: date) -> set[date]:
    return {
        debut + timedelta(days=k)
        for k in range((fin - debut).days + 1)
        if (debut + timedelta(days=k)).weekday() < 5
    }


def _toute_la_periode_d_origine(contexte: ContextePaie, jours: set[date], fin_de_periode: date) -> bool:
    """Les jours reportés couvrent-ils tous les jours ouvrés de leur période d'origine ?"""
    from .period_forfait import definir_periode_de_paie

    premier = min(jours)
    debut_mois = premier.replace(day=1)
    fin_mois = (debut_mois + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    if _jours_ouvres_entre(debut_mois, fin_mois) <= jours:
        return True
    annee, mois = (fin_de_periode.year, fin_de_periode.month - 1) if fin_de_periode.month > 1 else (
        fin_de_periode.year - 1,
        12,
    )
    try:
        debut, fin = definir_periode_de_paie(contexte, annee, mois)
    except Exception:
        return False
    ouvres = _jours_ouvres_entre(debut, fin)
    return bool(ouvres) and ouvres <= jours


def jours_ouvres_de_la_periode(
    debut: date,
    fin: date,
    feries: set[date],
    entree: date | None,
    sortie: date | None,
) -> int:
    """Jours du lundi au vendredi de la période, sous contrat, hors fériés : les
    mêmes bornes que les jours travaillés du forfait (`jours_dans_periode`),
    jamais le mois civil d'un mois de sortie."""
    nombre = 0
    jour = debut
    while jour <= fin:
        if (
            jour.weekday() < 5
            and jour not in feries
            and not (entree and jour < entree)
            and not (sortie and jour > sortie)
        ):
            nombre += 1
        jour += timedelta(days=1)
    return nombre


def calculer_salaire_brut_forfait(
    contexte: ContextePaie,
    calendrier_saisie: List[Dict[str, Any]],
    date_debut_periode: date,
    date_fin_periode: date,
    primes_saisies: List[Dict[str, Any]] = None,
    jours_maintien: Optional[set[int | date]] = None,
    jours_payes_presentes: list[dict[str, Any]] | None = None,
) -> Dict[str, Any]:
    """
    Calcule le salaire brut pour un employé en forfait jour.

    `jours_payes_presentes` : congés payés et événements familiaux du planning,
    posés à 0 jour (`analyser_jours_forfait.jours_payes_a_presenter_au_forfait`) :
    leurs lignes s'impriment en jours, l'indemnité de congés au plus avantageux.

    En forfait jour :
    - Le salaire de base est généralement fixe
    - Pas d'heures supplémentaires
    - Les absences sont déduites en jours
    - Les congés payés sont gérés différemment (maintien de salaire ou 1/10ème)

    Args:
        contexte: Contexte de paie
        calendrier_saisie: Liste des événements de paie (jours travaillés/absents)
        date_debut_periode: Date de début de la période de paie
        date_fin_periode: Date de fin de la période de paie
        primes_saisies: Liste des primes exceptionnelles

    Returns:
        Dictionnaire avec le salaire brut total et les détails
    """
    # Chaque ligne naît corrigée si une correction faite à la main la vise.
    lignes_composants_brut = LignesCorrigees(journal_du_contexte(contexte), BLOC_BRUT)
    salaire_contractuel = salaire_contractuel_avec_evolution(
        contexte, contexte.salaire_base_mensuel
    )

    # Salaire journalier : moyenne légale 21,67 j (261 j / 12) pour les congés
    # payés (méthode du maintien) ; les autres absences se valorisent sur le
    # diviseur société (21,67 par défaut, 22 chez certains cabinets).
    jours_ouvres_moyens_mois = JOURS_OUVRES_MOYENS_MOIS
    salaire_journalier = salaire_contractuel / jours_ouvres_moyens_mois
    salaire_journalier_absence = salaire_contractuel / _diviseur_jour_absence(contexte, date_fin_periode)
    _aligner_le_maintien_sur_la_retenue(contexte, salaire_journalier_absence)

    # 1. Salaire de base (forfait mensuel)
    lignes_composants_brut.append(
        {
            "libelle": "Salaire de base (forfait jour)",
            "quantite": None,
            "taux": None,
            "gain": round(salaire_contractuel, 2),
            "perte": None,
        }
    )

    contrat = contexte.contrat.get("contrat", {}) or {}
    try:
        date_entree = date.fromisoformat(str(contrat.get("date_entree"))[:10])
    except (TypeError, ValueError):
        date_entree = None
    try:
        date_sortie = date.fromisoformat(
            str(contrat.get("date_sortie") or contrat.get("date_fin_contrat"))[:10]
        )
    except (TypeError, ValueError):
        date_sortie = None

    # Mois de la sortie : le prorata d'entrée et de sortie se fait sur les jours
    # ouvrés du mois civil, comme au moteur des heures ([H12]) ; sinon sur la
    # période de la société.
    debut_prorata, fin_prorata = bornes_de_la_sortie(contexte) or (
        date_debut_periode,
        date_fin_periode,
    )
    jours_ouvres_mois = [
        debut_prorata + timedelta(days=offset)
        for offset in range((fin_prorata - debut_prorata).days + 1)
        if (debut_prorata + timedelta(days=offset)).weekday() < 5
    ]
    # Entré dès le premier jour ouvré (hors férié) du mois = présent tout le
    # mois : aucun prorata d'entrée. Un férié chômé avant l'embauche n'est pas
    # un jour perdu (J.S., MAJI, entré le lundi 04/05/2026 après le 1er mai :
    # salaire plein chez le cabinet).
    feries_periode = {
        date.fromisoformat(j["date_complete"])
        for j in calendrier_saisie
        if j.get("type") == "ferie" and j.get("date_complete")
    }
    premier_jour_ouvre = next(
        (jour for jour in jours_ouvres_mois if jour not in feries_periode), None
    )
    if date_entree and premier_jour_ouvre and date_entree <= premier_jour_ouvre:
        date_entree_effective = None
    else:
        date_entree_effective = date_entree
    jours_hors_contrat = [
        jour
        for jour in jours_ouvres_mois
        if (date_entree_effective and jour < date_entree_effective)
        or (date_sortie and jour > date_sortie)
    ]
    # Retenues du salaire du forfait qui entrent dans le rapport des salaires de
    # la réduction générale (CSS D241-7, IV, 5e al.) : entrée ou sortie, absences
    # non payées, arrêts. Les congés payés n'en font pas partie (payés).
    retenues_absence_mois = 0.0
    if jours_hors_contrat and jours_ouvres_mois:
        taux_prorata = salaire_contractuel / len(jours_ouvres_mois)
        retenues_absence_mois += round(len(jours_hors_contrat) * taux_prorata, 2)
        lignes_composants_brut.append(
            {
                "libelle": "Absence pour entrée ou sortie",
                "quantite": float(len(jours_hors_contrat)),
                "taux": round(taux_prorata, 4),
                "gain": None,
                "perte": round(len(jours_hors_contrat) * taux_prorata, 2),
                "is_entree_sortie": True,
            }
        )

    # 2. Traitement des événements de la période
    # Une seule période pour tout au forfait jours (pas de fenêtre des
    # variables) : le congé parental la suit, comme l'arrêt — pas le mois
    # civil, qui ne vaut qu'au générateur des heures (`evenements_de_la_periode`).
    jours_dans_periode = [
        j
        for j in calendrier_saisie
        if "date_complete" in j
        # Un arrêt reporté se retient à part (2 bis), une seule fois.
        and not j.get("is_regularisation_anterieure")
        and date_debut_periode
        <= date.fromisoformat(j["date_complete"])
        <= date_fin_periode
    ]
    # Un férié compris dans un arrêt ou un congé sans solde suit l'absence : une
    # journée retenue, que seul le maintien couvre, comme au moteur des heures
    # (`feries_retenus_avec_leur_absence`, sources citées). Arrêt du 04/05 au
    # 31/05/2026, le 1er mai hors de l'arrêt : les 8, 14 et 25 mai restaient
    # payés (777,50 € d'un forfait de 3 608 €, 171,64 € aux heures).
    jours_dans_periode, _ = feries_retenus_avec_leur_absence(
        contexte,
        jours_dans_periode,
        # Premier mois après une reprise : un jour travaillé du mois repris ne
        # rend pas le mois partiel.
        mois_sans_travail=not any(
            (j.get("type") in TYPES_JOURS_TRAVAILLES_OU_PAYES or bool(j.get(CLE_TEMPS_PAYE)))
            and not (
                getattr(contexte, "fin_de_la_reprise", None)
                and date.fromisoformat(j["date_complete"]) <= contexte.fin_de_la_reprise
            )
            for j in jours_dans_periode
        ),
        retyper_le_mois_entier=True,
    )

    jours_conges_dans_periode = []
    nombre_jours_absence_injustifiee = 0
    nombre_jours_travailles = 0
    # Journées retenues (arrêt, non rémunérée, injustifiée, férié non payé) :
    # sert à reconnaître un mois entièrement absent.
    jours_absence_non_payes = 0.0
    #: Pour la prime d'ancienneté (`temps_travail_mois`) : journées d'absence
    #: injustifiée ou non rémunérée, et jours d'arrêt retenus.
    jours_absences_non_payees_prime = 0.0
    jours_arret_prime: list[tuple[date, float]] = []

    jours_hors_contrat_set = set(jours_hors_contrat)
    # Congé parental d'éducation : retenu comme un sans solde, écrit par période.
    retenues_conge_parental = RetenuesDuCongeParental()
    for evenement in jours_dans_periode:
        type_ev = evenement.get("type", "")
        heures = evenement.get("heures", 0.0)
        # Un jour avant l'entrée ou après la sortie est déjà retenu par le
        # prorata d'entrée/sortie : un férié ou une absence posés sur ce jour
        # ne doivent pas être retenus une seconde fois (FILLINGER Zone 404,
        # entré le 27/04 : lundi de Pâques 06/04 retenu deux fois).
        try:
            if date.fromisoformat(evenement["date_complete"]) in jours_hors_contrat_set:
                continue
        except (KeyError, TypeError, ValueError):
            pass

        # En forfait jour, heures = 1 signifie "1 jour"
        if type_ev == "travail_base":
            nombre_jours_travailles += heures
        elif type_ev == "conges_payes":
            jours_conges_dans_periode.append(evenement)
        elif "absence_injustifiee" in type_ev:
            # Un jour calendaire coûte au plus UNE journée de forfait : le jour
            # posé porte souvent 7 h / 7,8 h « prévues » (gabarit horaire), qui
            # valaient ici 7,8 journées et vidaient le brut (ASSANHAJI Zone 404
            # 03/2026 : 5 j d'absence non rémunérée → brut 0 au lieu de 2 788).
            jours_abs = _jours_evenement_absence(evenement)
            nombre_jours_absence_injustifiee += jours_abs
            jours_absence_non_payes += jours_abs
            jours_absences_non_payees_prime += jours_abs
            date_absence = date.fromisoformat(evenement["date_complete"]).strftime(
                "%d/%m/%y"
            )
            montant_deduction = round(jours_abs * salaire_journalier_absence, 2)
            retenues_absence_mois += montant_deduction
            lignes_composants_brut.append(
                {
                    "libelle": f"Absence injustifiée du {date_absence} ({_format_jours_conges(jours_abs)})",
                    "quantite": jours_abs,
                    "taux": round(salaire_journalier_absence, 4),
                    "gain": None,
                    "perte": montant_deduction,
                }
            )
        elif type_ev == "absence_non_remuneree":
            # Une demi-journée sans solde retient une demi-journée, pas le jour.
            jours_abs = min(_jours_evenement_absence(evenement), _quotite_absence(evenement))
            nombre_jours_absence_injustifiee += jours_abs
            jours_absence_non_payes += jours_abs
            jours_absences_non_payees_prime += jours_abs
            date_absence = date.fromisoformat(evenement["date_complete"]).strftime(
                "%d/%m/%y"
            )
            montant_deduction = round(jours_abs * salaire_journalier_absence, 2)
            retenues_absence_mois += montant_deduction
            if retenues_conge_parental.retient(evenement):
                retenues_conge_parental.ajouter(
                    evenement,
                    quantite=jours_abs,
                    taux=salaire_journalier_absence,
                    perte=montant_deduction,
                )
            else:
                lignes_composants_brut.append(
                    {
                        "libelle": f"Absence non rémunérée du {date_absence} ({_format_jours_conges(jours_abs)})",
                        "quantite": jours_abs,
                        "taux": round(salaire_journalier_absence, 4),
                        "gain": None,
                        "perte": montant_deduction,
                    }
                )
        elif type_ev == "ferie" and not _jour_ferie_est_paye(contexte, evenement):
            # Férié chômé non payé (ancienneté < 3 mois, art. L3133-3) : même
            # règle qu'en mode horaire, une journée de forfait retenue.
            jours_abs = 1.0
            jours_absence_non_payes += jours_abs
            retenues_absence_mois += round(jours_abs * salaire_journalier_absence, 2)
            date_absence = date.fromisoformat(evenement["date_complete"]).strftime(
                "%d/%m/%y"
            )
            lignes_composants_brut.append(
                {
                    "libelle": f"Abs. jour férié non payé du {date_absence}",
                    "quantite": jours_abs,
                    "taux": round(salaire_journalier_absence, 4),
                    "gain": None,
                    "perte": round(jours_abs * salaire_journalier_absence, 2),
                }
            )
        elif type_ev == "arret_maladie":
            # Symétrique de la branche `arret_maladie` du mode horaire
            # (`calcul_brut`) : sans elle, un jour d'arrêt était purement ignoré
            # en forfait jour — aucune retenue, brut = forfait plein — alors que
            # le maintien employeur, lui, était bien réinjecté par
            # `_appliquer_maintien_arret_maladie`. La retenue se valorise sur la
            # journée de forfait ; le maintien (et les IJSS subrogées) sont
            # ajoutés en aval par le moteur maintien, pas ici.
            jours_abs = _jours_evenement_absence(evenement)
            jours_absence_non_payes += jours_abs
            jour_arret = date.fromisoformat(evenement["date_complete"])
            # Un férié compris dans l'arrêt y est retypé (`feries_retenus_avec_leur_absence`) :
            # retenu comme jour d'arrêt, il compte aussi pour la prime.
            if jour_arret.weekday() < 5:
                jours_arret_prime.append((jour_arret, jours_abs))
            date_absence = jour_arret.strftime("%d/%m/%y")
            montant_deduction = round(jours_abs * salaire_journalier_absence, 2)
            retenues_absence_mois += montant_deduction
            lignes_composants_brut.append(
                {
                    "libelle": f"Absence maladie du {date_absence}",
                    "quantite": jours_abs,
                    "taux": round(salaire_journalier_absence, 4),
                    "gain": None,
                    "perte": montant_deduction,
                }
            )

    # 2 bis. Arrêt reporté d'un bulletin précédent (régularisation antérieure,
    # retour d'Elsa du 26/11) : hors de la période, retenu à ses dates sur la
    # journée de forfait. Il ne rend pas ce mois-ci « entièrement absent » ; le
    # maintien et les IJ de ses jours sont ajoutés en aval, comme pour le mois.
    jours_d_arret_reporte: list[date] = []
    entree_du_contrat = _parse_date_contrat(
        ((contexte.contrat or {}).get("contrat") or {}).get("date_entree")
    )
    for evenement in calendrier_saisie:
        if not (
            evenement.get("arret_reporte")
            and str(evenement.get("type") or "").startswith("arret")
        ) or evenement.get("sans_retenue"):
            # Requalifié d'une absence déjà retenue : maintien et IJ seulement.
            continue
        try:
            jour_arret = date.fromisoformat(evenement["date_complete"])
        except (KeyError, TypeError, ValueError):
            continue
        # Un jour de forfait est un jour ouvré : le week-end ne se retient pas.
        # Un jour d'avant l'entrée appartient au contrat d'avant (D3).
        if jour_arret.weekday() >= 5 or jour_arret in jours_hors_contrat_set or (
            entree_du_contrat is not None and jour_arret < entree_du_contrat
        ):
            continue
        jours_d_arret_reporte.append(jour_arret)
        jours_abs = _jours_evenement_absence(evenement)
        # La prime d'ancienneté le compte à sa date, comme aux heures : maintenu
        # par son bloc (`jours_maintien`, en dates), il la garde ; sinon il la retire.
        jours_arret_prime.append((jour_arret, jours_abs))
        montant_deduction = round(jours_abs * salaire_journalier_absence, 2)
        retenues_absence_mois += montant_deduction
        nature = LIBELLES_ARRET.get(_nature_de_l_arret(evenement), "arrêt de travail")
        lignes_composants_brut.append(
            {
                "libelle": f"Absence {nature} du {jour_arret:%d/%m/%y} (arrêt reporté)",
                "quantite": jours_abs,
                "taux": round(salaire_journalier_absence, 4),
                "gain": None,
                "perte": montant_deduction,
                "is_arret_maladie": True,
                "arret_reporte": True,
            }
        )
    # Toute la période d'origine reportée (son mois civil, ou la période de paie
    # d'avant) : la retenue vaut le salaire du mois, comme aux heures.
    if jours_d_arret_reporte and _toute_la_periode_d_origine(
        contexte, set(jours_d_arret_reporte), date_fin_periode
    ):
        complement_reporte = round(
            salaire_contractuel
            - sum(
                l.get("perte") or 0.0
                for l in lignes_composants_brut
                if l.get("arret_reporte")
            ),
            2,
        )
        if abs(complement_reporte) >= 0.01:
            retenues_absence_mois += complement_reporte
            lignes_composants_brut.append(
                {
                    "libelle": "Arrêt reporté sur toute la période : retenue ramenée au salaire du mois",
                    "quantite": None,
                    "taux": None,
                    "gain": None if complement_reporte > 0 else round(-complement_reporte, 2),
                    "perte": complement_reporte if complement_reporte > 0 else None,
                    "arret_reporte": True,
                }
            )
    lignes_composants_brut.extend(
        retenues_conge_parental.lignes(
            date_debut_periode, date_fin_periode, suffixe=_format_jours_conges
        )
    )

    # 3. Calcul des congés payés (somme des quotités : une demi-journée = 0,5)
    if jours_conges_dans_periode:
        nombre_jours_conges = sum(
            _jours_evenement_conges(ev) for ev in jours_conges_dans_periode
        )
        # Pour le forfait jour, on utilise le même calcul que pour les heures
        # mais adapté : on calcule le taux horaire équivalent pour la méthode du maintien
        # En pratique, pour le forfait jour, on utilise souvent la méthode du 1/10ème
        # ou le maintien de salaire

        # Calcul d'un taux horaire équivalent pour la compatibilité avec calcul_conges
        # On utilise une base de 7 heures par jour pour le calcul
        nombre_jours_conges * 7.0
        taux_horaire_equivalent = salaire_journalier / 7.0

        resultat_conges = calculer_indemnite_conges(
            contexte, nombre_jours_conges, taux_horaire_equivalent
        )

        dates_conges = _libelle_dates_conges(jours_conges_dans_periode)
        libelle_conges = "Absence congés payés " + (
            f"({_format_jours_conges(float(resultat_conges['nombre_jours']))} : {dates_conges})"
            if dates_conges
            else f"({_format_jours_conges(float(resultat_conges['nombre_jours']))})"
        )
        # En jours, une seule indemnité (FJ-LIGNES, 03/12) : montants inchangés.
        lignes_composants_brut.extend(lignes_conges_en_jours(libelle_conges, resultat_conges))

    # 3 bis. Mois entièrement absent : la retenue vaut exactement le salaire du
    # mois (hors prorata d'entrée/sortie), quel que soit le nombre de jours
    # ouvrés du mois. Sans ce complément, février (20 j ouvrés) laissait un
    # brut résiduel de 7,7 % à un salarié absent tout le mois (ANDRE MAJI
    # 02/2026 : 513,86 € au lieu de 0), tandis que mars (22 j) sur-déduisait.
    # Premier mois après une reprise : les jours que l'ancien logiciel a traités
    # ne comptent pas (leurs absences ne sont plus au calendrier).
    # Sauf l'absence non payée qu'il a laissée à ce bulletin, retenue plus haut.
    fin_de_la_reprise = getattr(contexte, "fin_de_la_reprise", None)
    laisses_par_la_reprise = {
        j["date_complete"][:10]
        for j in jours_dans_periode
        if j.get("type") == "absence_non_remuneree"
    }
    jours_ouvres_contrat = [
        jour
        for jour in jours_ouvres_mois
        if jour not in set(jours_hors_contrat)
        and not (
            fin_de_la_reprise
            and jour <= fin_de_la_reprise
            and jour.isoformat() not in laisses_par_la_reprise
        )
    ]
    # Les fériés compris dans une absence y sont déjà, retypés plus haut. Arrêt
    # du 20/04 au 10/06/2026 : 21 jours ouvrés absents en mai, fériés compris ;
    # seuls 17 étaient comptés, et 777,50 € restaient d'un forfait de 3 608 €.
    # Un férié payé hors de toute absence garde le mois partiel.
    salaire_retenu_en_entier = bool(
        jours_ouvres_contrat and jours_absence_non_payes >= len(jours_ouvres_contrat) - 1e-9
    )
    if salaire_retenu_en_entier:
        perte_entree_sortie = sum(
            (ligne.get("perte") or 0.0)
            for ligne in lignes_composants_brut
            if ligne.get("is_entree_sortie")
        )
        # La retenue d'un arrêt reporté porte sur le mois d'avant : le
        # complément ne la reprend pas (elle s'ajoute au mois entier absent).
        perte_absences = sum(
            (ligne.get("perte") or 0.0)
            for ligne in lignes_composants_brut
            if ligne.get("perte")
            and not ligne.get("is_entree_sortie")
            and not ligne.get("arret_reporte")
        )
        # Le salaire du mois tel que le bulletin le porte : corrigé à la main
        # s'il l'a été (relecture A2, 18/11 : 4 400 € saisis, 200 € restaient).
        salaire_du_mois = salaire_contractuel + lignes_composants_brut.effet.sur_le_brut(
            "brut:salaire_base"
        )
        complement = round(salaire_du_mois - perte_entree_sortie - perte_absences, 2)
        if abs(complement) >= 0.01:
            retenues_absence_mois += complement
            lignes_composants_brut.append(
                {
                    "libelle": "Absence sur tout le mois : retenue ramenée au salaire du mois",
                    "quantite": None,
                    "taux": None,
                    "gain": None if complement > 0 else round(-complement, 2),
                    "perte": complement if complement > 0 else None,
                    "is_retenue_ramenee": True,
                }
            )

    # 3 ter. Congés payés et événements familiaux posés au planning du forfait
    # (FJ-LIGNES, M5, retour d'Elsa du 03/12, P0) : la loi veut les dates et le
    # montant de l'indemnité au bulletin (service-public F559, mention
    # obligatoire). Le planning du forfait les pose à 0 jour : ils n'arrivaient
    # jamais ici, le salaire restait entier, sans ligne. Ils s'impriment en
    # jours, la retenue au maintien et l'indemnité au plus avantageux : le brut ne
    # monte que de ce que le dixième donne en plus.
    lignes_presentees = lignes_des_jours_payes_au_forfait(
        contexte,
        jours_payes_presentes or [],
        # Un événement familial n'a pas d'autre ligne que celle-ci.
        deja_au_calendrier={
            str(ev.get("date_complete") or "")[:10]
            for ev in jours_dans_periode
            if ev.get("type") != "evenement_familial"
        },
        exclus=jours_hors_contrat_set,
        fin_de_la_reprise=getattr(contexte, "fin_de_la_reprise", None),
        date_debut_periode=date_debut_periode,
        date_fin_periode=date_fin_periode,
        valeur_jour_conges=salaire_journalier,
        valeur_jour_absence=salaire_journalier_absence,
    )
    debut_presentees = len(lignes_composants_brut)
    lignes_composants_brut.extend(lignes_presentees)
    pertes_presentees = sum(
        (ligne.get("perte", 0.0) or 0.0) for ligne in list(lignes_composants_brut)[debut_presentees:]
    )

    # 4. Ajout des primes, avantages et calcul des totaux
    # La prime d'ancienneté suit les jours payés de la période (CCN métallurgie,
    # art. 142 ; `temps_travail_mois`) : congés, fériés, RTT, formation et arrêt
    # maintenu restent payés ; une journée d'activité partielle vaut 7 h. Les
    # jours hors contrat s'y retirent dans la même proportion que du salaire
    # (jours ouvrés du mois, fériés compris) ; un forfait réduit la touche au
    # prorata de ses jours (÷ 218).
    reference_prime = float(len(jours_ouvres_hors_feries(debut_prorata, fin_prorata, feries_periode)))
    # Les jours chômés d'activité partielle sont ceux du mois civil (R5122-14,
    # `bornes_du_bulletin`) : ils se rapportent à ses jours ouvrés, comme au
    # salaire, pas à ceux d'une période de paie décalée (LEWIS, octobre 2026 :
    # 4 jours sur 22, pas sur 25).
    reference_ap_prime = reference_du_mois_civil_si_periode_decalee(
        contexte, debut_prorata, fin_prorata, feries_periode
    )
    hors_contrat_prime = (
        reference_prime * len(jours_hors_contrat) / len(jours_ouvres_mois) if jours_ouvres_mois else 0.0
    )
    try:
        jours_forfait_fiche = jours_du_forfait_de_la_fiche((contexte.contrat or {}).get("specificites_paie"))
    except ValueError:
        # Forfait de fiche illisible : la réduction générale arrête le bulletin et le dit.
        jours_forfait_fiche = None
    ligne_prime_anciennete = _calculer_prime_anciennete(
        contexte,
        date_debut_periode=date_debut_periode,
        date_fin_periode=date_fin_periode,
        jours_maintien=jours_maintien,
        temps_du_mois=TempsDuMois(
            unite="jours",
            reference=reference_prime,
            absences_non_payees=jours_absences_non_payees_prime,
            activite_partielle=heures_chomees_des_saisies(primes_saisies) / HEURES_JOURNEE_FORFAIT,
            reference_activite_partielle=reference_ap_prime,
            hors_contrat=hors_contrat_prime,
            jours_arret=tuple(jours_arret_prime),
            quotite=quotite_forfait(jours_forfait_fiche),
            mois_entierement_absent=salaire_retenu_en_entier,
        ),
    )
    # Comme au générateur des heures : la prime du mois saisie remplace le
    # calcul conventionnel, et le bulletin le dit ; une régularisation s'ajoute.
    saisie_anciennete = _saisie_prime_anciennete_du_mois(primes_saisies)
    if ligne_prime_anciennete and saisie_anciennete is not None:
        _alerte_prime_anciennete_remplacee(contexte, ligne_prime_anciennete, saisie_anciennete)
        ligne_prime_anciennete = None
    if saisie_anciennete is not None:
        _prime_saisie_hors_assiette_activite_partielle(contexte, primes_saisies)
    if ligne_prime_anciennete:
        lignes_composants_brut.append(ligne_prime_anciennete)

    if primes_saisies:
        for prime in primes_saisies:
            lignes_composants_brut.append(
                lier_a_la_saisie(
                    {
                        "libelle": prime.get("libelle", "Prime"),
                        # Seules les heures chômées d'activité partielle en
                        # portent (comme en heures) ; les autres primes, rien.
                        "quantite": prime.get("quantite"),
                        "taux": prime.get("taux"),
                        "gain": prime.get("montant", 0.0),
                        "perte": None,
                        # Jours de repos rachetés : régime propre (`rachat_jours_forfait`).
                        **({"is_rachat_jours": True} if prime.get("is_rachat_jours") else {}),
                    },
                    prime,
                )
            )

    ligne_aen = _construire_ligne_avantages_en_nature(contexte)
    if ligne_aen:
        lignes_composants_brut.append(ligne_aen)
    for ligne_rappel in lignes_rappel_salaire(contexte):
        lignes_composants_brut.append(ligne_rappel)

    # Fin de contrat : précarité, fin de mission et indemnité compensatrice de
    # congés, par les mêmes calculs que le moteur des heures. Un jour de congé
    # vaut ici le salaire / 21,67, la valeur des congés au forfait.
    # Le mois de la fin de contrat est le mois civil du bulletin quand le
    # moteur forfait l'a posé (`bornes_du_depart`, [H12]) : une fin de CDD au
    # 25/09 se paie en septembre même si la période de la société finit le 20.
    debut_fin_contrat, fin_fin_contrat = getattr(contexte, "bornes_du_depart", None) or (
        date_debut_periode,
        date_fin_periode,
    )
    _ajouter_lignes_de_fin_de_contrat(
        contexte,
        lignes_composants_brut,
        salaire_contractuel=salaire_contractuel,
        valeur_jour=salaire_journalier,
        date_debut_periode=debut_fin_contrat,
        date_fin_periode=fin_fin_contrat,
        primes_saisies=primes_saisies,
    )

    # Le salaire du forfait et les retenues d'absence que lit la réduction
    # générale suivent les lignes corrigées.
    effet = lignes_composants_brut.effet
    salaire_forfait_mois = salaire_contractuel + effet.sur_le_brut("brut:salaire_base")
    if effet.corrigees:
        retenues_absence_mois -= effet.sur_le_brut(*FAMILLES_RETENUES_FORFAIT)

    total_gains = sum(
        ligne.get("gain", 0.0) or 0.0
        for ligne in lignes_composants_brut
        if not ligne.get("is_sous_total")
    )
    # L'arrêt reporté reprend une journée payée le mois d'avant : ni le
    # plafond des retenues ni le plancher du brut ne la portent. Le maintien
    # de ses jours, ajouté en aval, s'y compense (mois entier absent compris).
    pertes_reportees = sum(
        ligne.get("perte", 0.0) or 0.0
        for ligne in lignes_composants_brut
        if ligne.get("arret_reporte")
    )
    total_pertes = sum(
        ligne.get("perte", 0.0) or 0.0 for ligne in lignes_composants_brut
    ) - pertes_reportees

    # Protection : Les déductions d'absence ne peuvent pas dépasser le salaire de base
    # (sauf si des primes/avantages sont ajoutés)
    salaire_base_seul = salaire_forfait_mois
    # Le complément « retenue ramenée au salaire du mois » rend déjà en gain ce
    # que les retenues du jour ont de trop : le plafond porte sur les retenues
    # nettes de ce gain. Sinon le trop était rendu deux fois (mois entier sans
    # solde sur une période du 21/09 au 25/10 : 645,50 € de brut au lieu de 0).
    rendu_par_le_complement = sum(
        ligne.get("gain", 0.0) or 0.0
        for ligne in lignes_composants_brut
        if ligne.get("is_retenue_ramenee")
    )
    # Les retenues des congés et événements familiaux imprimés (3 ter) sont
    # rendues par leur indemnité, au moins à l'identique : elles n'entrent pas dans le
    # plafond, sinon leur indemnité passerait en plus.
    if total_pertes - rendu_par_le_complement - pertes_presentees > salaire_base_seul:
        logger.warning(f"AVERTISSEMENT: Les déductions d'absence ({total_pertes - rendu_par_le_complement - pertes_presentees:.2f} €) dépassent le salaire de base ({salaire_base_seul:.2f} €). Les déductions sont limitées au salaire de base.")
        # Limiter les déductions au salaire de base uniquement
        # (les primes et avantages peuvent compenser)
        total_pertes = salaire_base_seul + rendu_par_le_complement + pertes_presentees

    total_brut = total_gains - total_pertes

    # Protection finale : Le brut ne peut pas être négatif
    if total_brut < 0:
        logger.warning(f'AVERTISSEMENT: Le salaire brut calculé est négatif ({total_brut:.2f} €). Il est ramené à 0 €.')
        total_brut = 0.0
    total_brut -= pertes_reportees

    # En forfait jour, pas d'heures supplémentaires
    remuneration_hs_totale = 0.0
    total_heures_supp = 0.0

    return {
        "salaire_brut_total": round(total_brut, 2),
        "lignes_composants_brut": list(lignes_composants_brut),
        "remuneration_brute_heures_supp": round(remuneration_hs_totale, 2),
        "total_heures_supp": round(total_heures_supp, 2),
        "nombre_jours_travailles": round(nombre_jours_travailles, 2),
        # Jours ouvrés de la période dans le contrat, fériés exclus, sur les
        # mêmes bornes que les jours travaillés : l'alerte d'un forfait réduit
        # au planning plein (`alertes_du_forfait`).
        "jours_ouvres_de_la_periode": jours_ouvres_de_la_periode(
            date_debut_periode, date_fin_periode, feries_periode, date_entree_effective, date_sortie
        ),
        "nombre_jours_absence": round(nombre_jours_absence_injustifiee, 2),
        # Rapport des salaires de la réduction générale (forfait jours).
        "salaire_forfait_mois": round(salaire_forfait_mois, 2),
        "retenues_absence_mois": round(retenues_absence_mois, 2),
    }
