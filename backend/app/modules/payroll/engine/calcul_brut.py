# moteur_paie/calcul_brut.py

import math
import re
from .contexte import ContextePaie
from . import legal_constants as lc
import unicodedata
from datetime import date, timedelta
from typing import Dict, Any, Iterable, List, Optional
from .calcul_conges import calculer_indemnite_conges
from .iccp_fin_contrat import (
    PeriodeConges,
    indemnite_fin_de_contrat,
    valeur_jour_maintien,
)
from .indemnites_sortie_brut import lignes_indemnites_sortie_soumises
from .preavis import ajouter_les_conges_du_preavis, conges_du_preavis_du_dossier
from .motif_recours import prime_precarite_exclue_par_motif
from .precarite_non_due import precarite_non_due_au_dossier
from .iccp_arbitrage import lire_parametres_conges
from .heures_prevues import heures_prevues_sous_contrat, repartir_heures_du_contrat
from .salary_evolution_brut import (
    lignes_rappel_salaire,
    salaire_contractuel_avec_evolution,
)
from .salaire_contractuel import (
    heures_mensuelles_legales,
    heures_sup_structurelles_mensuelles as compute_hs_structurelles_mensuelles,
    salaire_hors_hs_structurelles,
    taux_horaire_base_hors_hs_structurelles,
)
from app.modules.payroll.engine.lien_saisie import lier_a_la_saisie
from app.modules.payroll.engine.activite_partielle import heures_chomees_des_saisies
from app.modules.payroll.engine.temps_travail_mois import (
    HEURES_MOIS_DUREE_LEGALE,
    TempsDuMois,
    majoration_du_contrat,
    quotite_heures,
    reference_heures_du_contrat,
)
from app.modules.modulation.domain.heures_complementaires import complementaires_du_compteur
from app.shared.domain.absence_calendar import ABSENCE_TYPE_TO_CALENDAR_TYPE
from app.shared.domain.absences_de_la_reprise import absence_laissee_par_la_reprise
from app.modules.payroll.engine.codes_des_lignes import BLOC_BRUT
from app.modules.payroll.engine.conge_parental import RetenuesDuCongeParental
from app.shared.domain.conge_parental import est_jour_de_conge_parental
from app.modules.payroll.engine.corrections_manuelles import (
    CLE_REGULARISATIONS_HEURES,
    effet_des_regularisations_heures,
    heures_complementaires_declarees,
    lignes_de_regularisation_heures,
    LignesCorrigees,
    journal_du_contexte,
    recaler_le_sous_total,
)


def _heures_journalieres_contrat(duree_hebdo: float) -> float:
    """Durée journalière de référence (lun–ven) pour un jour d'absence isolé.

    Basée sur la durée légale (35 h) et non la durée contractuelle : une journée
    d'arrêt maladie/férié non payé se valorise sur la référence légale pour les
    salariés à temps plein (au-delà de 35 h, les heures sont structurelles et
    n'ont pas à être perdues sur une simple journée d'absence) ; en deçà (temps
    partiel), on garde le prorata contractuel.
    """
    if duree_hebdo and duree_hebdo > 0:
        return min(duree_hebdo, lc.DUREE_LEGALE_HEBDO) / 5.0
    return 7.0


#: Libellé de la ligne de retenue, par nature d'arrêt de travail.
LIBELLES_ARRET: Dict[str, str] = {
    "arret_maladie": "arrêt maladie",
    "arret_at": "accident du travail",
    "arret_maladie_pro": "maladie professionnelle",
    "arret_maternite": "congé maternité",
    "arret_paternite": "congé paternité",
    "arret_adoption": "congé d'adoption",
    "arret_conge_naissance": "congé supplémentaire de naissance",
}

#: Nature d'un arrêt d'après son type d'arrêt, quand rien d'autre ne la dit.
NATURE_DU_TYPE_D_ARRET: Dict[str, str] = {
    "accident_travail": "arret_at",
    "accident_trajet": "arret_at",
    "rechute_at": "arret_at",
    "maladie_professionnelle": "arret_maladie_pro",
}


def _nature_de_l_arret(evenement: Dict[str, Any]) -> str:
    """Nature d'un jour d'arrêt, pour le libellé de sa ligne de retenue.

    La validation d'une demande d'arrêt pose tous les jours en `arret_maladie`
    au calendrier [F16]. La nature se lit donc, dans l'ordre : sur le type de
    jour quand il la porte (`arret_at` repris de Quadra) ; sur la demande
    validée d'origine (`source_absence`, seule à dire maternité ou paternité) ;
    sur le type d'arrêt (accident du travail, de trajet, rechute, maladie
    professionnelle) ; sinon c'est un arrêt maladie.
    """
    type_ev = str(evenement.get("type") or "")
    if type_ev in LIBELLES_ARRET and type_ev != "arret_maladie":
        return type_ev
    # L'adoption se saisit sous un congé maternité ou paternité : son type le dit.
    if str(evenement.get("arret_type") or "") == "adoption":
        return "arret_adoption"
    if str(evenement.get("arret_type") or "") == "conge_supplementaire_naissance":
        return "arret_conge_naissance"
    source = str(evenement.get("source_absence") or "")
    if source in LIBELLES_ARRET and source != "arret_maladie":
        return source
    return NATURE_DU_TYPE_D_ARRET.get(str(evenement.get("arret_type") or ""), type_ev)


def _heures_evenement_absence(evenement: Dict[str, Any], duree_hebdo: float) -> float:
    """Heures imputées sur une absence (impute la journée si heures absentes/nulles)."""
    heures = evenement.get("heures")
    if heures is None or heures == 0:
        return _heures_journalieres_contrat(duree_hebdo)
    return float(heures)


def _heures_absence_non_remuneree(evenement: Dict[str, Any], duree_hebdo: float) -> float:
    """Heures retenues pour un jour d'absence non rémunérée (congé sans solde).

    Un jour qui porte ses heures prévues les retient telles quelles. Un jour à
    0 h — ce qu'écrit la validation d'une demande « sans solde » — retient la
    durée journalière du CONTRAT (durée hebdomadaire ÷ 5), et sa moitié pour
    une demi-journée (`quotite_absence`). Sur un contrat de 39 h, 7,8 h, que le
    prorata du contrat répartit en 7 h de base et 0,8 h structurelle : ce que
    retient Quadra pour un jour de « Congés sans solde » (Colorplast, août
    2026 : 4 jours, 28 h et 3,2 h) et ce que le moteur retient déjà pour une
    journée d'arrêt. La journée légale (7 h) répartie 35/39 ne retenait que
    6,28 + 0,72 h, et une demi-journée retenait une journée entière.
    """
    heures = evenement.get("heures")
    if heures is None or heures == 0:
        journee = duree_hebdo / 5.0 if duree_hebdo and duree_hebdo > 0 else 7.0
        return round(journee * _quotite_absence(evenement), 2)
    return float(heures)


def _periodes_d_arret(
    jours: list[tuple[date, str, float, Any]],
) -> list[Dict[str, Any]]:
    """Regroupe les jours d'arrêt retenus en périodes continues.

    Deux jours appartiennent à la même période s'ils sont de même nature et
    qu'aucun jour ouvré (lundi à vendredi) hors arrêt ne les sépare : un
    week-end ne coupe pas un arrêt, un jour travaillé si.
    """
    periodes: list[Dict[str, Any]] = []
    for jour, type_ev, heures, regularisation in sorted(jours, key=lambda j: j[0]):
        courante = periodes[-1] if periodes else None
        continue_la_periode = (
            courante is not None
            and courante["type"] == type_ev
            and courante["regularisation"] == regularisation
            and not any(
                (courante["fin"] + timedelta(days=k)).weekday() < 5
                for k in range(1, (jour - courante["fin"]).days)
            )
        )
        if continue_la_periode:
            courante["fin"] = jour
            courante["heures"] += heures
        else:
            periodes.append(
                {
                    "type": type_ev,
                    "debut": jour,
                    "fin": jour,
                    "heures": heures,
                    "regularisation": regularisation,
                }
            )
    return periodes


def _libelle_periode_d_arret(periode: Dict[str, Any]) -> str:
    nature = LIBELLES_ARRET.get(periode["type"], "arrêt de travail")
    debut, fin = periode["debut"], periode["fin"]
    if periode.get("regularisation") == "reporte":
        # Jours d'un mois précédent (arrêt reporté) : l'année se lit aussi.
        if debut == fin:
            return f"Absence {nature} du {debut:%d/%m/%y} (arrêt reporté)"
        return f"Absence {nature} du {debut:%d/%m/%y} au {fin:%d/%m/%y} (arrêt reporté)"
    if debut == fin:
        return f"Absence {nature} du {debut:%d/%m}"
    return f"Absence {nature} du {debut:%d/%m} au {fin:%d/%m}"


#: Réglage de société (`parametres_paie.methode_retenue_absence`) : sans lui, une
#: absence se retient au taux de base.
from app.modules.payroll.engine.methode_retenue_absence import (  # noqa: E402
    METHODE_RETENUE_HORAIRE_REEL,
    METHODE_RETENUE_TAUX_DE_BASE,
)
#: Début du type d'un jour retenu au taux d'absence.
TYPES_RETENUS = ("absence_injustifiee", "absence_non_remuneree", "arret")


def _jours_ouvres_du_mois(jour: date) -> int:
    """Du lundi au vendredi, fériés compris."""
    premier = jour.replace(day=1)
    suivant = (premier + timedelta(days=32)).replace(day=1)
    return sum(
        1 for k in range((suivant - premier).days) if (premier + timedelta(days=k)).weekday() < 5
    )


def coefficient_horaire_reel(
    contexte: ContextePaie,
    jour: date,
    evenements: Iterable[Dict[str, Any]] = (),
    mois_sans_travail: bool = False,
) -> float:
    """Rapport du taux de retenue d'une absence au taux de base du salarié.

    1 : le taux de base (salaire ÷ 151,67 h), règle du groupe et du cabinet (retour
    du 08/12/2026). L'horaire réel (salaire du mois divisé par les heures de ce
    mois-là, en jours ouvrés, fériés compris : Cass. soc. 11/02/1982, 80-40.359,
    R-381) reste la règle :
    - d'une société réglée sur `horaire_reel` (celle de tous du 09/11 au 09/12/2026) ;
    - d'un mi-temps thérapeutique : la moitié du mois vaut la moitié du salaire ;
    - s'il retient moins, d'une absence de plus de la moitié du mois. 22 jours sur 23
      au taux de base dépasseraient le salaire, et le jour travaillé ne serait pas
      payé. Un mois sans aucun travail a déjà sa limite, le salaire.
    """
    parametres = (getattr(contexte, "entreprise", None) or {}).get("parametres_paie", {}) or {}
    methode = parametres.get("methode_retenue_absence") or METHODE_RETENUE_TAUX_DE_BASE
    jours_ouvres = _jours_ouvres_du_mois(jour)
    reel = heures_mensuelles_legales() / (lc.DUREE_LEGALE_HEBDO / 5.0) / jours_ouvres
    if methode == METHODE_RETENUE_HORAIRE_REEL:
        return reel
    absents: set[date] = set()
    for evenement in evenements:
        jour_absent = date.fromisoformat(evenement["date_complete"])
        if (jour_absent.year, jour_absent.month) != (jour.year, jour.month):
            continue
        if evenement.get("arret_type") == "mi_temps_therapeutique":
            return reel
        if (
            str(evenement.get("type") or "").startswith(TYPES_RETENUS)
            and jour_absent.weekday() < 5
            and _quotite_absence(evenement) >= 1.0
        ):
            absents.add(jour_absent)
    if len(absents) * 2 > jours_ouvres and not mois_sans_travail:
        return min(1.0, reel)
    return 1.0


def _repartir_absence_au_prorata_du_contrat(
    heures: float, duree_hebdo: float
) -> tuple[float, float]:
    """Heures d'absence d'un contrat > 35 h : (part au taux de base, part HS).

    Chaque heure planifiée absente est retirée 35/39 au taux de base et 4/39
    sur les heures sup structurelles mensualisées — la règle du cabinet
    (Quadra) : 8,5 h → 7,63 + 0,87 ; 7,8 h → 7,00 + 0,80 ; 0,25 h → 0,22 +
    0,03. La part de base est arrondie au centième, le reste va aux HS pour
    que les deux parts fassent exactement les heures absentes.
    """
    part_base = round(heures * lc.DUREE_LEGALE_HEBDO / duree_hebdo, 2)
    part_hs = round(heures - part_base, 2)
    return part_base, max(part_hs, 0.0)


def _jours_evenement_conges(evenement: Dict[str, Any]) -> float:
    """Quotité de jour consommée par un événement conges_payes.

    0.5 = demi-journée (clé `quotite_absence` posée par la validation
    d'absence) ; absente ou invalide = jour plein. Plafonnée à 1 : jamais
    plus d'un jour de CP par jour calendaire (miroir du plafond forfait,
    cf. calcul_brut_forfait._jours_evenement_absence).
    """
    return _quotite_absence(evenement)


def _quotite_absence(evenement: Dict[str, Any]) -> float:
    """Fraction de jour d'une absence : 0,5 pour une demi-journée, sinon 1."""
    try:
        quotite = float(evenement.get("quotite_absence") or 1.0)
    except (TypeError, ValueError):
        quotite = 1.0
    if quotite <= 0:
        return 1.0
    return min(quotite, 1.0)


def _libelle_dates_conges(evenements: List[Dict[str, Any]]) -> str:
    """« 13/07, 15/07→17/07, 21/07 (½) » — plages de jours pleins consécutifs
    compressées, demi-journées marquées. Chaîne vide si aucune date lisible."""
    jours: List[tuple] = []
    for ev in evenements:
        try:
            d = date.fromisoformat(ev["date_complete"])
        except (KeyError, TypeError, ValueError):
            continue
        jours.append((d, 0.0 < _jours_evenement_conges(ev) < 1.0))
    if not jours:
        return ""
    jours.sort()
    segments: List[str] = []
    debut, fin = None, None

    def _flush():
        if debut is None:
            return
        if debut == fin:
            segments.append(debut.strftime("%d/%m"))
        else:
            segments.append(f"{debut.strftime('%d/%m')}→{fin.strftime('%d/%m')}")

    for d, est_demi in jours:
        if est_demi:
            _flush()
            debut, fin = None, None
            segments.append(f"{d.strftime('%d/%m')} (½)")
            continue
        if fin is not None and (d - fin).days == 1:
            fin = d
            continue
        _flush()
        debut, fin = d, d
    _flush()
    libelle = ", ".join(segments)
    if len(libelle) > 70 and len(jours) > 1:
        return f"du {jours[0][0].strftime('%d/%m')} au {jours[-1][0].strftime('%d/%m')}"
    return libelle


def ligne_en_jours(
    libelle: str,
    jours: float,
    *,
    gain: float | None = None,
    perte: float | None = None,
) -> dict[str, Any]:
    """Une ligne de congés en jours (CP-JOURS et FJ-LIGNES, retour d'Elsa du 03/12) :
    la quantité en jours, le taux = valeur d'une journée, le montant inchangé.

    Le taux est le montant divisé par les jours, arrondi à quatre décimales : la
    quantité × le taux redonne le montant au centime (écart au plus 31 × 0,00005 €).
    """
    montant = gain if gain is not None else perte
    taux = round(float(montant) / jours, 4) if montant is not None and jours > 0 else None
    return {
        "libelle": libelle,
        "quantite": round(float(jours), 2),
        "taux": taux,
        "gain": gain,
        "perte": perte,
    }


#: Libellé de l'indemnité de congés payés au maintien : une seule ligne, sans
#: « (partie base) » (M22, retour d'Elsa du 03/12, comme Quadra).
LIBELLE_INDEMNITE_CONGES = "Indemnité de congés payés"


def lignes_conges_en_jours(
    libelle_absence: str, resultat_conges: dict[str, Any]
) -> list[dict[str, Any]]:
    """Les lignes d'un congé payé, en jours, aux deux générateurs.

    L'absence garde son montant (`montant_retenue`) ; au maintien, la partie
    base et la partie heures sup du contrat forment une seule indemnité, leur
    somme au centime ; au dixième, l'indemnité garde son libellé. Aucun montant
    ne change : seuls la quantité (jours au lieu d'heures), le taux et le
    libellé de l'indemnité.
    """
    jours = float(resultat_conges["nombre_jours"])
    lignes = [ligne_en_jours(libelle_absence, jours, perte=resultat_conges["montant_retenue"])]
    if resultat_conges["methode_retenue"] == "Maintien":
        part_hs = resultat_conges["indemnite_maintien_hs"]
        indemnite = round(
            float(resultat_conges["indemnite_maintien_base"])
            + (float(part_hs) if part_hs > 0 else 0.0),
            2,
        )
        lignes.append(ligne_en_jours(LIBELLE_INDEMNITE_CONGES, jours, gain=indemnite))
    else:
        lignes.append(
            ligne_en_jours(
                "Indemnité de congés payés (règle du 1/10ème)",
                jours,
                gain=resultat_conges["montant_indemnite"],
            )
        )
    return lignes


def _format_jours_conges(nombre: float) -> str:
    """« 1 jour », « 5 jours », « 0,5 jour », « 2,5 jours » (libellé bulletin)."""
    if nombre == int(nombre):
        n = int(nombre)
        return f"{n} jour" + ("s" if n > 1 else "")
    label = f"{nombre:.1f}".replace(".", ",")
    return f"{label} jour" + ("s" if nombre > 1 else "")


def _parse_date_contrat(value: Any) -> date | None:
    if not value:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _bornes_sous_contrat(
    contexte: ContextePaie,
    date_debut_periode: date,
    date_fin_periode: date,
) -> tuple[date, date]:
    """Premier et dernier jour de la période couverts par le contrat."""
    contrat = contexte.contrat.get("contrat", {}) or {}
    date_entree = _parse_date_contrat(contrat.get("date_entree"))
    date_sortie = _parse_date_contrat(
        contrat.get("date_sortie") or contrat.get("date_fin_contrat")
    )
    debut_effectif = (
        max(date_debut_periode, date_entree) if date_entree else date_debut_periode
    )
    fin_effective = (
        min(date_fin_periode, date_sortie) if date_sortie else date_fin_periode
    )
    return debut_effectif, fin_effective


def _facteur_prorata_entree_sortie(
    contexte: ContextePaie,
    date_debut_periode: date,
    date_fin_periode: date,
) -> float:
    """Prorata entrée/sortie selon les jours ouvrés réellement sous contrat."""
    debut_effectif, fin_effective = _bornes_sous_contrat(
        contexte, date_debut_periode, date_fin_periode
    )

    if fin_effective < debut_effectif:
        return 0.0

    jours_ouvres_mois = sum(
        1
        for offset in range((date_fin_periode - date_debut_periode).days + 1)
        if (date_debut_periode + timedelta(days=offset)).weekday() < 5
    )
    jours_presence = sum(
        1
        for offset in range((fin_effective - debut_effectif).days + 1)
        if (debut_effectif + timedelta(days=offset)).weekday() < 5
    )
    if jours_ouvres_mois <= 0:
        return 1.0
    return jours_presence / jours_ouvres_mois


def _est_la_journee_de_solidarite(contexte: ContextePaie, jour: date) -> bool:
    """La journée de solidarité, paramétrée par l'entreprise
    (`parametres_paie.jour_solidarite`) ; à défaut d'accord (art. L3133-11),
    le lundi de Pentecôte."""
    jour_solidarite = (contexte.entreprise.get("parametres_paie", {}) or {}).get(
        "jour_solidarite"
    )
    date_solidarite = _parse_date_contrat(jour_solidarite) if jour_solidarite else None
    if date_solidarite is None:
        from app.modules.absences.domain.rtt_forfait import _easter_sunday

        date_solidarite = _easter_sunday(jour.year) + timedelta(days=50)
    return date_solidarite == jour


def _jour_ferie_est_paye(contexte: ContextePaie, evenement: Dict[str, Any]) -> bool:
    """Jour férié chômé payé, sous condition légale d'ancienneté (art. L3133-3 C. trav.).

    Le maintien de salaire d'un jour férié chômé (hors 1er mai) suppose au moins
    3 mois d'ancienneté dans l'entreprise — c'est le défaut légal appliqué ici.
    Une CCN/usage plus favorable peut abaisser le seuil (0 = payé dès l'embauche)
    via specificites_paie.jours_feries_anciennete_min_mois. L'ancienneté retenue
    tient compte d'une reprise éventuelle (seniority_reference_date / DSN).
    """
    spec = contexte.contrat.get("specificites_paie", {}) or {}
    seuil_raw = spec.get("jours_feries_anciennete_min_mois")
    if seuil_raw is None:
        seuil_mois = 3.0  # défaut légal L3133-3
    else:
        try:
            seuil_mois = float(seuil_raw)
        except (TypeError, ValueError):
            seuil_mois = 3.0
    if seuil_mois <= 0:
        return True

    date_ferie = _parse_date_contrat(evenement.get("date_complete"))
    if not date_ferie:
        return True

    # Un férié qui tombe un samedi ou un dimanche sans heures prévues n'est pas
    # chômé : aucune journée de travail n'est perdue, il n'y a rien à retenir.
    # L3133-3 garantit le salaire du jour férié chômé ; un jour de repos n'en
    # est pas un. Cartol, novembre 2026 (forfait entré le 07/09) : le dimanche
    # 01/11 retenait une journée de forfait, 143,05 €.
    if date_ferie.weekday() >= 5 and not float(evenement.get("heures") or 0):
        return True

    # 1er mai : chômé et payé sans condition d'ancienneté (art. L3133-4/5 C. trav.).
    if date_ferie.month == 5 and date_ferie.day == 1:
        return True

    # Journée de solidarité : jour férié travaillé/neutre par convention, sans effet
    # de paie (`_est_la_journee_de_solidarite`).
    if _est_la_journee_de_solidarite(contexte, date_ferie):
        return True

    # Ancienneté = date la plus favorable (embauche ou reprise d'ancienneté).
    from app.shared.seniority_reference import resolve_date_anciennete_from_contrat

    contrat_block = contexte.contrat.get("contrat", {}) or {}
    ancres = [
        _parse_date_contrat(contrat_block.get("date_entree")),
        _parse_date_contrat(resolve_date_anciennete_from_contrat(contexte.contrat)),
    ]
    ancres = [d for d in ancres if d]
    if not ancres:
        return True
    from app.shared.seniority_reference import decaler_selon_le_contrat

    # Congé parental à temps plein : compté pour moitié (L1225-54).
    date_ref = decaler_selon_le_contrat(min(ancres), contexte.contrat)

    mois_anciennete = (date_ferie.year - date_ref.year) * 12 + (
        date_ferie.month - date_ref.month
    )
    if date_ferie.day < date_ref.day:
        mois_anciennete -= 1

    # Reprise d'ancienneté : mois de service antérieurs (contrat précédent,
    # groupe...) comptés dans l'ancienneté entreprise au sens de L3133-3.
    prior = contrat_block.get("prior_service_months")
    try:
        mois_anciennete += int(prior) if prior else 0
    except (TypeError, ValueError):
        pass

    return mois_anciennete >= seuil_mois


def _euros_fr(montant: float) -> str:
    return f"{montant:,.2f}".replace(",", " ").replace(".", ",") + " €"


def _brut_avant_la_reprise(spec: Dict[str, Any]) -> float | None:
    """Le brut du contrat payé les années d'avant par l'ancien logiciel, saisi
    sur la fiche (`brut_contrat_avant_reprise`) ; None si rien n'est saisi."""
    try:
        montant = float(spec.get("brut_contrat_avant_reprise"))
    except (TypeError, ValueError):
        return None
    return montant if math.isfinite(montant) and montant >= 0 else None


def _calculer_prime_precarite_cdd(
    contexte: ContextePaie,
    salaire_brut_hors_precarite: float,
    date_debut_periode: date,
    date_fin_periode: date,
) -> Dict[str, Any] | None:
    """Prime de précarité CDD (dernier mois), taux depuis payroll_config.cdd."""
    if not contexte.is_cdd or not contexte.est_dernier_mois_cdd(
        date_debut_periode, date_fin_periode
    ):
        return None

    spec = contexte.contrat.get("specificites_paie", {}) or {}
    if spec.get("exclure_prime_precarite") or spec.get("cdd_sans_precarite"):
        return None
    # Motif de recours de la fiche (saisonnier, vendanges, usage, L1242-3) :
    # pas d'indemnité de fin de contrat (Code du travail, art. L1243-10, 1°).
    classification = (contexte.contrat.get("remuneration", {}) or {}).get(
        "classification_conventionnelle"
    )
    if prime_precarite_exclue_par_motif(classification, spec):
        return None
    # « Prime de précarité non due » saisie au départ (dossier du mois de sortie).
    if precarite_non_due_au_dossier(getattr(contexte, "exit_indemnities", None)):
        return None

    cfg = (contexte.baremes.get("cdd", {}) or {}).get("precarite", {}) or {}
    if cfg.get("actif") is False:
        return None
    taux = float(cfg.get("taux", 0.10))

    cumuls = (
        contexte.cumuls.get("cumuls", {})
        if isinstance(contexte.cumuls, dict)
        else {}
    )
    # Base : la rémunération totale brute du contrat (L1243-8), renouvellements
    # compris : le cumul `brut_total` du mois d'avant, moins ce qu'un contrat
    # précédent y a laissé la même année (le générateur le pose,
    # `cumul_avant_le_contrat`). Pour un mois repris de l'ancien logiciel, le
    # cumul est celui de l'année civile : un CDI de janvier-février restait dans
    # la base d'un CDD de juin-septembre (audit du 03/11/2026, F 2).
    brut_avant = float(cumuls.get("brut_total", 0.0))
    explication: str | None = None
    avant_le_contrat = (contexte.contrat.get("contrat", {}) or {}).get("cumul_avant_le_contrat")
    if isinstance(avant_le_contrat, dict):
        deja = float(avant_le_contrat.get("brut_total_avant") or 0.0)
        au_debut = avant_le_contrat.get("brut_total_au_debut")
        # Un cumul reparti de zéro au premier mois du contrat [D3] ne porte pas
        # le contrat d'avant : rien à retirer.
        repart_de_zero = au_debut is not None and float(au_debut) < deja
        if deja > 0 and not repart_de_zero:
            brut_avant = max(0.0, brut_avant - deja)
    # Commencé une année d'avant : le cumul repris ne compte que l'année civile,
    # sauf si Martine le suit depuis le premier mois du contrat.
    lu = avant_le_contrat if isinstance(avant_le_contrat, dict) else {}
    debut = str(lu.get("debut") or contexte.date_entree or "")[:4]
    incomplet = (
        debut.isdigit()
        and int(debut) < date_fin_periode.year
        and not lu.get("suivi_depuis_le_debut")
    )
    deja_paye = _brut_avant_la_reprise(spec)
    alerte: tuple[str, str] | None = None
    if incomplet and deja_paye is not None:
        brut_avant += deja_paye
        explication = (
            f"{taux * 100:g} % de {_euros_fr(brut_avant + salaire_brut_hors_precarite)}, toute la "
            f"rémunération brute du contrat, dont {_euros_fr(deja_paye)} payés avant Martine "
            "(fiche du salarié)"
        )
    elif incomplet and lu:
        alerte = (
            "precarite_base_annee_precedente",
            f"Indemnité de fin de contrat : le contrat a commencé en {debut}, et le cumul repris "
            "ne compte que l'année civile. Base prise : "
            f"{_euros_fr(brut_avant + salaire_brut_hors_precarite)}. Ajoutez le brut payé en "
            f"{debut} sur la fiche du salarié, « Brut de ce contrat payé avant Martine » "
            "(article L1243-8 du Code du travail).",
        )
    elif deja_paye:
        alerte = (
            "precarite_brut_saisi_non_compte",
            f"Indemnité de fin de contrat : les {_euros_fr(deja_paye)} de « Brut de ce contrat payé "
            "avant Martine » (fiche du salarié) ne sont pas ajoutés, les cumuls de Martine "
            "portent déjà tout le contrat. Videz la case.",
        )
    if alerte and isinstance(getattr(contexte, "alertes_baremes", None), list):
        contexte.alertes_baremes.append(
            {"code": alerte[0], "critique": False, "severity": "warning", "message": alerte[1]}
        )
    brut_cumule_contrat = brut_avant + salaire_brut_hors_precarite
    montant = round(brut_cumule_contrat * taux, 2)
    if montant <= 0:
        return None

    return {
        "libelle": "Prime de précarité (CDD)",
        "quantite": None,
        "taux": taux,
        "gain": montant,
        "perte": None,
        **({"explication": explication} if explication else {}),
    }


def _calculer_ifm_interim(
    contexte: ContextePaie,
    salaire_brut_hors_indemnites: float,
    date_debut_periode: date,
    date_fin_periode: date,
) -> Dict[str, Any] | None:
    """Indemnité de fin de mission (intérim), dernier mois de mission.

    Base légale : 10 % de la rémunération brute totale de la mission. Taux dans
    payroll_config.interim.ifm (défaut 0,10). Désactivable par flag
    specificites_paie.exclure_ifm.
    """
    if not contexte.is_interim or not contexte.est_dernier_mois_mission(
        date_debut_periode, date_fin_periode
    ):
        return None

    spec = contexte.contrat.get("specificites_paie", {}) or {}
    if spec.get("exclure_ifm"):
        return None

    cfg = (contexte.baremes.get("interim", {}) or {}).get("ifm", {}) or {}
    if cfg.get("actif") is False:
        return None
    taux = float(cfg.get("taux", 0.10))

    cumuls = (
        contexte.cumuls.get("cumuls", {})
        if isinstance(contexte.cumuls, dict)
        else {}
    )
    base = float(cumuls.get("brut_total", 0.0)) + salaire_brut_hors_indemnites
    montant = round(base * taux, 2)
    if montant <= 0:
        return None

    return {
        "libelle": "Indemnité de fin de mission (intérim)",
        "quantite": None,
        "taux": taux,
        "gain": montant,
        "perte": None,
    }


def _iccp_legale_par_periode(
    contexte: ContextePaie,
    brut_du_mois: float,
    taux: float,
    taux_horaire_base: float | None,
    majoration_hs25: float | None,
    valeur_jour: float | None = None,
    lignes_brut: List[Dict[str, Any]] | None = None,
    plancher_contrat: bool = False,
) -> Any:
    """Règle légale : par période de référence, sur les jours restants, dixième
    contre maintien (engine/iccp_fin_contrat). Le run a posé les compteurs et la
    rémunération des périodes ; le brut du mois de sortie s'ajoute ici à la
    période en cours. None sans compteurs ou sans taux horaire.

    `valeur_jour` : la valeur d'un jour de congé quand elle ne se déduit pas
    d'un horaire (forfait jours : le salaire / 21,67)."""
    periodes_cfg = getattr(contexte, "cp_fin_de_contrat", None)
    if not (isinstance(periodes_cfg, dict) and periodes_cfg and (taux_horaire_base or valeur_jour)):
        return None
    if valeur_jour is None:
        valeur_jour = valeur_jour_maintien(
            taux_horaire_base, contexte.duree_hebdo_contrat, float(majoration_hs25 or 0.0)
        )
    from app.shared.domain.dixieme_conges import calculer_base_dixieme
    from app.modules.payroll.infrastructure.reference_dixieme import lignes_pour_dixieme

    correction = calculer_base_dixieme(brut_du_mois, lignes_pour_dixieme({"calcul_du_brut": lignes_brut or []}))
    brut_du_mois = correction.base if correction.base is not None else brut_du_mois
    for message in correction.alertes:
        if isinstance(getattr(contexte, "alertes_baremes", None), list):
            contexte.alertes_baremes.append({"code": "dixieme_sortie_a_verifier", "message": message})
    periodes: List[PeriodeConges] = []
    precedente = periodes_cfg.get("periode_precedente")
    if isinstance(precedente, dict):
        periodes.append(
            PeriodeConges(
                libelle=str(precedente.get("libelle") or "période précédente"),
                brut=None if precedente.get("brut") is None else float(precedente["brut"]),
                droits=float(precedente.get("droits") or 0.0),
                restants=float(precedente.get("restants") or 0.0),
            )
        )
    en_cours = periodes_cfg.get("periode_en_cours")
    if isinstance(en_cours, dict):
        periodes.append(
            PeriodeConges(
                libelle=str(en_cours.get("libelle") or "période en cours"),
                brut=None if en_cours.get("brut_avant_mois") is None else round(float(en_cours["brut_avant_mois"]) + brut_du_mois, 2),
                droits=float(en_cours.get("droits") or 0.0),
                restants=float(en_cours.get("restants") or 0.0),
            )
        )
    # Préavis dispensé par l'employeur (ou délai de prévenance non respecté) :
    # les congés acquis jusqu'à sa fin théorique et l'indemnité, dans leur
    # période (L1234-5, engine/preavis).
    periodes = ajouter_les_conges_du_preavis(
        periodes, conges_du_preavis_du_dossier(getattr(contexte, "exit_indemnities", None))
    )
    # CP-MAINT : au maintien, le minimum ne repaie pas les régularisations de
    # congés déjà versées pendant le contrat (au défaut : 0, rien ne change).
    from app.modules.payroll.engine.valorisation_conges import regularise_pendant_le_contrat

    deja_verse = regularise_pendant_le_contrat(contexte, lignes_brut) if plancher_contrat else 0.0
    return indemnite_fin_de_contrat(
        periodes,
        taux=taux,
        valeur_jour=valeur_jour,
        plancher_contrat=plancher_contrat,
        deja_verse=deja_verse,
    )


def base_et_taux_affiches_iccp(resultat: Any) -> tuple[float | None, float | None]:
    """Base et taux imprimés sur la ligne d'indemnité de fin de contrat,
    cohérents avec la méthode retenue — le montant n'en dépend pas :
    - dixième sur chaque période : le taux du dixième, sans base (inchangé) ;
    - maintien sur chaque période : les jours restants et la valeur d'un jour,
      jamais 10 % à côté d'un montant de maintien ;
    - mélange des deux : ni base ni taux, aucun couple ne donne le montant ; la
      mention du bulletin détaille chaque période."""
    if getattr(resultat, "plancher_applique", False):
        return None, None
    methodes = {d.methode for d in resultat.periodes}
    if methodes <= {"dixieme"}:
        return None, resultat.taux
    if methodes <= {"maintien", "maintien_seul"}:
        jours = round(sum(float(d.periode.restants or 0.0) for d in resultat.periodes), 2)
        return jours, round(float(resultat.valeur_jour), 2)
    return None, None


LIBELLE_ICCP_DEPART = "Indemnité compensatrice de congés payés"


def _est_une_iccp(libelle: Any) -> bool:
    texte = _sans_accents(str(libelle or "").lower())
    if "compensatrice" in texte and "conge" in texte:
        return True
    if "cp des cdd" in texte:
        return True
    return "fin de contrat" in texte and bool(re.search(r"\b(cp|conges?)\b", texte))


def _iccp_saisies(primes_saisies: Optional[List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    return [
        prime
        for prime in primes_saisies or []
        if isinstance(prime, dict) and _est_une_iccp(prime.get("libelle") or prime.get("name"))
    ]


def iccp_saisie_au_mois(primes_saisies: Optional[List[Dict[str, Any]]]) -> bool:
    """Une indemnité compensatrice de congés saisie comme variable du mois
    (« Indemnités de fin de contrat (CP) », « Ind.de CP des CDD »…) : elle
    l'emporte sur le calcul, qui ne s'y ajoute pas. Zone 404, juin 2026 : la
    saisie de 2 076,60 et le calcul par période de 2 536,23 se cumulaient."""
    return bool(_iccp_saisies(primes_saisies))


def montant_iccp_saisie(primes_saisies: Optional[List[Dict[str, Any]]]) -> float:
    """Le montant de ces saisies : il n'entre pas dans l'assiette de la prime
    de précarité (l'indemnité de congés se calcule sur elle, pas l'inverse)."""
    total = 0.0
    for prime in _iccp_saisies(primes_saisies):
        try:
            total += float(prime.get("montant") or 0.0)
        except (TypeError, ValueError):
            continue
    return round(total, 2)


def _calculer_iccp_depart(
    contexte: ContextePaie,
    brut_du_mois: float,
    date_debut_periode: date,
    date_fin_periode: date,
    *,
    taux_horaire_base: float | None = None,
    majoration_hs25: float | None = None,
    valeur_jour: float | None = None,
    lignes_brut: List[Dict[str, Any]] | None = None,
) -> tuple[bool, Dict[str, Any] | None]:
    """Départ autre qu'une fin de CDD ou de mission (démission, licenciement,
    rupture, retraite, fin de période d'essai) : la même règle légale par
    période, sans précarité. Rend (calculée, ligne) : calculée=False quand les
    compteurs manquent, et l'estimation du dossier de départ reste alors en
    repli ; calculée=True la remplace, même à zéro jour restant."""
    if not getattr(contexte, "depart_du_mois", False):
        return False, None
    if (contexte.is_cdd and contexte.est_dernier_mois_cdd(date_debut_periode, date_fin_periode)) or (
        getattr(contexte, "is_interim", False)
        and contexte.est_dernier_mois_mission(date_debut_periode, date_fin_periode)
    ):
        return False, None
    # Aucun drapeau ne l'exclut : l'indemnité compensatrice de congés est due
    # quelle que soit la cause de la rupture (C. trav. L3141-28).
    taux = lire_parametres_conges(contexte.baremes)["taux_dixieme"]
    resultat = _iccp_legale_par_periode(
        contexte, brut_du_mois, taux, taux_horaire_base, majoration_hs25, valeur_jour, lignes_brut
    )
    if resultat is None:
        return False, None
    contexte.detail_iccp_fin_contrat = resultat.resume()
    if resultat.total <= 0:
        return True, None
    return True, {
        "libelle": LIBELLE_ICCP_DEPART,
        "quantite": None,
        "taux": taux,
        "gain": resultat.total,
        "perte": None,
    }


def _calculer_iccp_cdd(
    contexte: ContextePaie,
    salaire_brut_hors_precarite: float,
    montant_precarite: float,
    date_debut_periode: date,
    date_fin_periode: date,
    *,
    lignes_brut: List[Dict[str, Any]] | None = None,
    taux_horaire_base: float | None = None,
    majoration_hs25: float | None = None,
    valeur_jour: float | None = None,
) -> Dict[str, Any] | None:
    """Indemnité compensatrice de congés payés (dernier mois), méthode du 1/10e.

    Applicable au CDD et à la mission d'intérim. Base légale : 1/10 de la
    rémunération brute totale du contrat, prime de précarité / IFM comprise.
    Taux dans payroll_config.cdd.indemnite_conges (ou interim.indemnite_conges),
    défaut 0,10. Aucun drapeau de la fiche ne l'exclut : elle est due quelle
    que soit la cause de la rupture (C. trav. L1242-16, L3141-28) ; seule la
    précarité a des exclusions (L1243-10).
    """
    is_cdd_fin = contexte.is_cdd and contexte.est_dernier_mois_cdd(
        date_debut_periode, date_fin_periode
    )
    is_interim_fin = contexte.is_interim and contexte.est_dernier_mois_mission(
        date_debut_periode, date_fin_periode
    )
    if not (is_cdd_fin or is_interim_fin):
        return None

    # Un dossier de départ ne prime que s'il porte lui-même une ICCP : ses
    # autres indemnités (préavis, licenciement…) n'ont pas à faire taire
    # celle du contrat (fin de CDD, cf. `ecarter_iccp_du_dossier_pour_fin_cdd`).
    dossier = getattr(contexte, "exit_indemnities", None) or {}
    if float((dossier.get("indemnite_conges") or {}).get("montant") or 0) > 0:
        return None

    if getattr(contexte, "block_iccp_cdd", False):
        return None

    cle_regime = "interim" if is_interim_fin else "cdd"
    cfg = (contexte.baremes.get(cle_regime, {}) or {}).get(
        "indemnite_conges", {}
    ) or {}
    if cfg.get("actif") is False:
        return None
    taux = float(cfg.get("taux", 0.10))

    cumuls = (
        contexte.cumuls.get("cumuls", {})
        if isinstance(contexte.cumuls, dict)
        else {}
    )
    brut_du_mois = salaire_brut_hors_precarite + max(montant_precarite, 0.0)
    resultat = _iccp_legale_par_periode(
        contexte,
        brut_du_mois,
        taux,
        taux_horaire_base,
        majoration_hs25,
        valeur_jour,
        lignes_brut,
        plancher_contrat=True,
    )
    quantite_affichee, taux_affiche = None, taux
    if resultat is not None:
        contexte.detail_iccp_fin_contrat = resultat.resume()
        montant = resultat.total
        quantite_affichee, taux_affiche = base_et_taux_affiches_iccp(resultat)
    else:
        # Repli sans compteurs (bac à sable sans base, tests) : le dixième de
        # toute la rémunération du contrat, précarité comprise.
        from app.shared.domain.dixieme_conges import calculer_base_dixieme
        from app.modules.payroll.infrastructure.reference_dixieme import lignes_pour_dixieme

        reference = (contexte.cumuls or {}).get("reference_dixieme_conges")
        if isinstance(reference, dict):
            base_avant = (reference.get("contrat") or {}).get("base")
            if base_avant is None:
                raise ValueError("Rémunération du contrat inconnue : indemnité de congés non calculable sans compteurs ni bulletins de référence complets.")
        else:
            base_avant = float(cumuls.get("brut_total", 0.0))
        mois = calculer_base_dixieme(brut_du_mois, lignes_pour_dixieme({"calcul_du_brut": lignes_brut or []}))
        base = float(base_avant) + (mois.base or 0.0)
        montant = round(base * taux, 2)
        from app.modules.payroll.engine.replis import (
            CODE_REPLI_DIXIEME_CONTRAT,
            MESSAGE_DIXIEME_CONTRAT_NON_DEDUIT,
            signaler_repli,
        )

        contexte.detail_iccp_fin_contrat = {
            "methode": "dixieme_global",
            "base": round(base, 2),
            "taux": taux,
            "montant": montant,
            "mention": MESSAGE_DIXIEME_CONTRAT_NON_DEDUIT,
        }
        signaler_repli(contexte, CODE_REPLI_DIXIEME_CONTRAT)
    if montant <= 0:
        return None

    libelle_iccp = (
        "Indemnité compensatrice de congés payés (intérim)"
        if is_interim_fin
        else "Indemnité compensatrice de congés payés (CDD)"
    )
    return {
        "libelle": libelle_iccp,
        "quantite": quantite_affichee,
        "taux": taux_affiche,
        "gain": montant,
        "perte": None,
    }


def taux_majore(taux_horaire: float, majoration: float) -> float:
    """Taux horaire majoré, arrondi à 4 décimales au pair le plus proche.

    C'est l'arrondi de Quadra : 12,689 × 1,25 = 15,86125 s'imprime 15,8612, et
    17,33 h × 15,8612 = 274,87 (274,88 sans l'arrondi du taux). Vérifié sur
    toutes les heures sup de 2026 : 159 lignes sur 163 chez Comitech, 83 sur 83
    chez Colorplast, contre 146 et 81 sans.
    """
    from decimal import ROUND_HALF_EVEN, Decimal

    exact = Decimal(str(taux_horaire)) * (Decimal(1) + Decimal(str(majoration)))
    return float(exact.quantize(Decimal("0.0001"), rounding=ROUND_HALF_EVEN))


def _taux_majoration_hs(contexte: ContextePaie, index: int = 0) -> Optional[float]:
    """Lit le taux de majoration HS depuis heures_supp (None si absent)."""
    if hasattr(contexte, "get_bareme_value"):
        val = contexte.get_bareme_value(
            "heures_supp",
            "regles_calcul_communes",
            "taux_majoration_par_defaut",
            "heures_supplementaires",
            index,
            "taux",
        )
    else:
        hs_list = (
            (getattr(contexte, "baremes", {}) or {})
            .get("heures_supp", {})
            .get("regles_calcul_communes", {})
            .get("taux_majoration_par_defaut", {})
            .get("heures_supplementaires", [])
        )
        val = None
        if isinstance(hs_list, list) and len(hs_list) > index:
            val = hs_list[index].get("taux")
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def est_ligne_heures_complementaires(ligne: Dict[str, Any]) -> bool:
    """La ligne paie des heures complémentaires d'un temps partiel : celle que le
    moteur produit (« Heures complémentaires majorées à 10% ») ou une saisie du
    mois (« Heure complémentaire majorée 10% »). Les saisies n'ont pas de code
    de catalogue stable pour ces heures : le libellé fait foi, accents ignorés."""
    libelle = unicodedata.normalize("NFKD", str(ligne.get("libelle") or ""))
    libelle = "".join(c for c in libelle if not unicodedata.combining(c)).strip().lower()
    return libelle.startswith(("heure complementaire", "heures complementaire"))


def _taux_majoration_hc(contexte: ContextePaie, index: int = 0) -> Optional[float]:
    """Lit le taux de majoration des heures complémentaires (temps partiel).

    Source : heures_supp.regles_calcul_communes.taux_majoration_par_defaut
    .heures_complementaires[index].taux (None si absent).
    """
    if hasattr(contexte, "get_bareme_value"):
        val = contexte.get_bareme_value(
            "heures_supp",
            "regles_calcul_communes",
            "taux_majoration_par_defaut",
            "heures_complementaires",
            index,
            "taux",
        )
    else:
        hc_list = (
            (getattr(contexte, "baremes", {}) or {})
            .get("heures_supp", {})
            .get("regles_calcul_communes", {})
            .get("taux_majoration_par_defaut", {})
            .get("heures_complementaires", [])
        )
        val = None
        if isinstance(hc_list, list) and len(hc_list) > index:
            val = hc_list[index].get("taux")
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _get_salaire_horaire_base(
    contexte: ContextePaie, duree_hebdo_reelle: float
) -> float:
    salaire_mensuel = contexte.salaire_base_mensuel
    duree_legale_hebdo = lc.DUREE_LEGALE_HEBDO
    if (
        salaire_hors_hs_structurelles(contexte.contrat)
        and duree_hebdo_reelle > duree_legale_hebdo
    ):
        return taux_horaire_base_hors_hs_structurelles(salaire_mensuel)
    if duree_hebdo_reelle <= duree_legale_hebdo:
        heures_mensuelles = round((duree_hebdo_reelle * 52) / 12, 2)
        return salaire_mensuel / heures_mensuelles if heures_mensuelles > 0 else 0.0
    heures_mensuelles_legales = round((duree_legale_hebdo * 52) / 12, 2)
    heures_sup_structurelles_mensuelles = round(
        ((duree_hebdo_reelle - duree_legale_hebdo) * 52) / 12, 2
    )
    majoration_hs = _taux_majoration_hs(contexte, 0)
    if majoration_hs is None:
        majoration_hs = 0.0
    heures_equivalentes_majorees = heures_mensuelles_legales + (
        heures_sup_structurelles_mensuelles * (1 + majoration_hs)
    )
    return (
        salaire_mensuel / heures_equivalentes_majorees
        if heures_equivalentes_majorees > 0
        else 0.0
    )


def _construire_ligne_avantages_en_nature(
    contexte: ContextePaie,
) -> Dict[str, Any] | None:
    # Cette fonction reste inchangée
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


def montant_avantages_en_nature(contexte: ContextePaie) -> float:
    """Valeur des avantages en nature du mois, telle qu'elle entre au brut.

    Le net à payer la retire ensuite : l'avantage a été fourni en nature, il
    n'est pas versé en argent. BOSS, Avantages en nature, § 20 (valeur brute au
    bulletin, cotisée comme le salaire) ; net-entreprises, fiche 827 (« Après
    détermination du salaire net imposable, il sera déduit du salaire net à
    verser au salarié »). Même source que la ligne du brut, au forfait jours
    comme à l'heure, prêt employeur compris.
    """
    ligne = _construire_ligne_avantages_en_nature(contexte)
    if not ligne:
        return 0.0
    # La ligne corrigée à la main fait foi : relire le contrat verserait en
    # argent l'écart entre sa valeur et la correction. Le journal ne se consomme
    # pas : la ligne du brut, posée à part, y retrouve la même correction.
    LignesCorrigees(journal_du_contexte(contexte), BLOC_BRUT, [ligne])
    return float(ligne.get("gain") or 0.0)


def _calculer_prime_anciennete(
    contexte: ContextePaie,
    *,
    date_debut_periode: date,
    date_fin_periode: date,
    jours_maintien: Optional[set[int | date]] = None,
    temps_du_mois: Optional[TempsDuMois] = None,
) -> Dict[str, Any] | None:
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


#: Une saisie d'ancienneté qui porte un de ces mots corrige un autre mois : elle
#: s'ajoute à la prime du mois, elle ne la remplace pas.
_MOTS_REGULARISATION = ("regul", "rappel", "rattrapage", "reliquat", "complement")


def _sans_accents(texte: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", texte) if not unicodedata.combining(c)
    )


def _saisie_prime_anciennete_du_mois(
    primes_saisies: Optional[List[Dict[str, Any]]],
) -> Dict[str, Any] | None:
    """La saisie qui EST la prime d'ancienneté du mois, s'il y en a une.

    Une prime d'ancienneté saisie (reprise d'un bulletin réel) remplace le
    calcul conventionnel. Une régularisation ou un rappel (« Régul prime
    ancienneté 01/26 »), ou une reprise négative, corrige un autre mois : elle
    ne remplace rien (enquête du 11/10/2026, [G4]).
    """
    for prime in primes_saisies or []:
        label = _sans_accents(
            " ".join(
                str(prime.get(key) or "") for key in ("prime_id", "libelle", "name")
            ).lower()
        )
        if "anciennet" not in label:
            continue
        if any(mot in label for mot in _MOTS_REGULARISATION):
            continue
        try:
            montant = float(prime.get("montant") or 0.0)
        except (TypeError, ValueError):
            montant = 0.0
        if montant <= 0:
            continue
        return prime
    return None


def _prime_anciennete_deja_saisie(
    primes_saisies: Optional[List[Dict[str, Any]]],
) -> bool:
    """La prime du mois est saisie : elle remplace le calcul conventionnel."""
    return _saisie_prime_anciennete_du_mois(primes_saisies) is not None


def _prime_saisie_hors_assiette_activite_partielle(
    contexte: ContextePaie, primes_saisies: Optional[List[Dict[str, Any]]]
) -> None:
    """La prime d'ancienneté saisie remplace le calcul : l'indemnité d'activité
    partielle ne porte alors aucune prime dans son assiette, et le bulletin le
    dit s'il y a des heures chômées (jamais en silence)."""
    contexte.prime_anciennete_plein_mois = None
    if heures_chomees_des_saisies(primes_saisies) <= 0:
        return
    alertes = getattr(contexte, "alertes_baremes", None)
    if isinstance(alertes, list):
        alertes.append(
            {
                "code": "activite_partielle_sans_prime_saisie",
                "severity": "warning",
                "critique": False,
                "message": (
                    "La prime d'ancienneté du mois est saisie à la main : l'indemnité "
                    "d'activité partielle est calculée sans elle (R5122-18 la compte "
                    "dans l'assiette). Vérifiez l'indemnité avant de valider."
                ),
            }
        )


def _alerte_prime_anciennete_remplacee(
    contexte: ContextePaie, calculee: Dict[str, Any], saisie: Dict[str, Any]
) -> None:
    alertes = getattr(contexte, "alertes_baremes", None)
    if not isinstance(alertes, list):
        return
    # La prime calculée est écartée : ce qu'on signalait sur elle ne vaut plus.
    from app.modules.payroll.engine.prime_anciennete import CODE_PRIME_MOIS_SANS_SALAIRE

    alertes[:] = [a for a in alertes if not (isinstance(a, dict) and a.get("code") == CODE_PRIME_MOIS_SANS_SALAIRE)]

    def _eur(valeur: Any) -> str:
        try:
            return f"{float(valeur or 0.0):,.2f}".replace(",", " ").replace(".", ",")
        except (TypeError, ValueError):
            return "0,00"

    alertes.append(
        {
            "code": "prime_anciennete_remplacee",
            "severity": "info",
            "critique": False,
            "message": (
                f"Prime d'ancienneté conventionnelle ({_eur(calculee.get('gain'))} €) "
                f"écartée : la saisie « {saisie.get('libelle') or saisie.get('name') or ''} » "
                f"({_eur(saisie.get('montant'))} €) la remplace ce mois-ci."
            ),
        }
    )


# def _calculer_hs_semaine(heures_travaillees: float, duree_contrat_hebdo: float, regles_majoration: List[Dict]) -> Dict[float, float]:
#     """
#     Calcule la répartition des heures supplémentaires pour UNE semaine.
#     """
#     heures_sup_semaine = max(0, heures_travaillees - duree_contrat_hebdo)
#     if heures_sup_semaine == 0:
#         return {}

#     hs_par_taux = {}
#     heures_restantes_a_ventiler = heures_sup_semaine

#     # On prend en compte les HS structurelles déjà incluses dans la durée du contrat
#     heures_structurelles = max(0, duree_contrat_hebdo - 35)

#     # Le seuil de passage à 50% est après 8h au total (structurelles + conjoncturelles)
#     seuil_majoration_max = 8.0

#     # On calcule combien d'heures à 25% on peut encore faire cette semaine
#     heures_a_25_restantes = max(0, seuil_majoration_max - heures_structurelles)

#     taux_25 = regles_majoration[0].get('taux', 0.25)
#     taux_50 = regles_majoration[1].get('taux', 0.50)

#     # On ventile les heures sup de la semaine
#     heures_a_25 = min(heures_restantes_a_ventiler, heures_a_25_restantes)
#     if heures_a_25 > 0:
#         hs_par_taux[taux_25] = heures_a_25
#         heures_restantes_a_ventiler -= heures_a_25

#     if heures_restantes_a_ventiler > 0:
#         hs_par_taux[taux_50] = heures_restantes_a_ventiler

#     return hs_par_taux

# Fichier : moteur_paie/calcul_brut.py

# moteur_paie/calcul_brut.py


#: Types d'événements comptés sur la fenêtre des variables et non sur le mois
#: civil : ce que la gestionnaire de paie arrête à une date qu'elle choisit,
#: les heures supplémentaires et les absences non rémunérées (retour Gaëlle,
#: Colorplast, 14/09/2026 : fenêtre arrêtée au 26/07, la semaine du 27 au 31
#: est celle de la paie d'août — salarié 108, salarié 130, Marion). Le salaire de base
#: est mensualisé ; congés, arrêts et fériés appartiennent au mois du bulletin
#: (IJSS, DSN). Les fenêtres sont des semaines entières contiguës
#: (`shared.domain.periode_variables`) : un jour n'appartient qu'à une seule.
TYPES_RATTACHES_AUX_VARIABLES = frozenset(
    {
        "travail_hs25",
        "travail_hs50",
        "absence_injustifiee_base",
        "absence_injustifiee_hs25",
        "absence_non_remuneree",
        # Congé pour événement familial : le cabinet paie sur le bulletin de
        # mars celui de salarié 068 du 25 au 27 février, la fenêtre de février
        # s'arrêtant au 22. Comme les heures sup et les absences non payées,
        # c'est un élément variable que la gestionnaire arrête à sa date.
        # L'arrêt maladie, lui, reste au mois civil : le cabinet déduit
        # l'intégralité de celui de salarié 140 (16 au 28/03) sur mars, alors
        # que la semaine du 23 appartient à la fenêtre d'avril — il porte ses
        # propres dates, pour les IJSS comme pour la DSN.
        "evenement_familial",
        # Congé payé : même chose, le cabinet paie sur le bulletin de mars
        # celui de salarié 140 du 23 février. L'indemnité et le décompte du solde
        # suivent donc la fenêtre, pas le mois civil.
        "conges_payes",
    }
)


def _est_une_absence(type_ev: str) -> bool:
    """Une journée non travaillée : congé, absence, arrêt — pas une heure faite."""
    return (
        type_ev in ("conges_payes", "absence_non_remuneree", "evenement_familial")
        or "absence_injustifiee" in type_ev
        or type_ev.startswith("arret")
    )


def _absence_qui_retient_la_journee(type_ev: str) -> bool:
    """Arrêt, absence non rémunérée ou injustifiée : la journée sort du salaire."""
    return (
        type_ev.startswith("arret")
        or type_ev == "absence_non_remuneree"
        or "absence_injustifiee" in type_ev
    )


def _absence_de_la_demande_du_ferie(ferie: dict[str, Any]) -> str | None:
    """Le type de jour de l'absence dont la demande validée couvre ce férié,
    quand elle retient la journée (un congé sans solde : `absence_non_remuneree`).

    La validation ne retype pas les fériés et ne leur pose aucune borne hors
    arrêt ; la génération les marque depuis la demande (`source_absence`). Un
    sans solde du vendredi 1er mai 2026 au 31 mai laissait le 1er mai payé.
    """
    type_jour = ABSENCE_TYPE_TO_CALENDAR_TYPE.get(str(ferie.get("source_absence") or ""))
    return type_jour if type_jour and _absence_qui_retient_la_journee(type_jour) else None


def _bornes_de_l_arret(evenement: dict[str, Any]) -> tuple[date, date] | None:
    debut = _parse_date_contrat(evenement.get("date_debut_arret_reel"))
    fin = _parse_date_contrat(evenement.get("date_fin_arret_reel"))
    return (debut, fin) if debut and fin else None


def _periodes_d_absence(
    jours: list[dict[str, Any]], feries: set[date]
) -> list[tuple[date, date, dict[str, Any]]]:
    """Les périodes d'absence de la période de paie, chacune avec un de ses jours.

    Un arrêt a ses bornes réelles : la validation les pose sur chacun de ses
    jours. Une autre absence n'en a pas : ses jours se suivent tant que seuls
    des week-ends ou des fériés les séparent.
    """
    periodes: list[tuple[date, date, dict[str, Any]]] = []
    sans_bornes: list[tuple[date, dict[str, Any]]] = []
    for evenement in jours:
        type_ev = str(evenement.get("type") or "")
        if evenement.get("is_regularisation_anterieure") or not _absence_qui_retient_la_journee(
            type_ev
        ):
            continue
        bornes = _bornes_de_l_arret(evenement) if type_ev.startswith("arret") else None
        if bornes:
            periodes.append((bornes[0], bornes[1], evenement))
        else:
            sans_bornes.append((date.fromisoformat(evenement["date_complete"]), evenement))
    suivies: list[tuple[date, date, dict[str, Any]]] = []
    for jour, evenement in sorted(sans_bornes, key=lambda j: j[0]):
        courante = suivies[-1] if suivies else None
        if (
            courante is not None
            and courante[2].get("type") == evenement.get("type")
            and all(
                (courante[1] + timedelta(days=k)).weekday() >= 5
                or (courante[1] + timedelta(days=k)) in feries
                for k in range(1, (jour - courante[1]).days)
            )
        ):
            suivies[-1] = (courante[0], jour, courante[2])
        else:
            suivies.append((jour, jour, evenement))
    return periodes + suivies


def _feries_payes_d_un_mois_sans_travail(
    contexte: ContextePaie, jours: list[dict[str, Any]]
) -> tuple[list[date], dict[date, dict[str, Any]]]:
    """Les fériés chômés payés d'un mois sans jour travaillé, hors absence ou dedans.

    Hors de toute absence, un férié payé (art. L3133-3 et L3133-5) qui tombe un
    jour ouvré garde sa paie : le mois n'est pas entièrement absent. Dans une
    absence, il la suit : un arrêt couvre ses fériés (la validation leur pose
    ses bornes sans les retyper), un congé sans solde aussi. Rend les dates
    hors absence, et pour chaque férié compris dans une absence un jour de
    cette absence.
    """
    feries = [
        ev
        for ev in jours
        if ev.get("type") == "ferie" and not ev.get("is_regularisation_anterieure")
    ]
    dates_feries = {date.fromisoformat(ev["date_complete"]) for ev in feries}
    periodes = _periodes_d_absence(jours, dates_feries)
    hors_absence: list[date] = []
    dans_une_absence: dict[date, dict[str, Any]] = {}
    for ferie in feries:
        jour = date.fromisoformat(ferie["date_complete"])
        if jour.weekday() >= 5 and not float(ferie.get("heures") or 0):
            continue
        if not _jour_ferie_est_paye(contexte, ferie):
            continue  # retenu par sa propre ligne, quoi qu'il arrive
        couvrante = next((p for p in periodes if p[0] <= jour <= p[1]), None)
        bornes = _bornes_de_l_arret(ferie)
        absence_de_la_demande = _absence_de_la_demande_du_ferie(ferie)
        if couvrante is not None:
            dans_une_absence[jour] = couvrante[2]
        elif bornes and bornes[0] <= jour <= bornes[1]:
            dans_une_absence[jour] = {**ferie, "type": "arret_maladie"}
        elif absence_de_la_demande:
            dans_une_absence[jour] = {**ferie, "type": absence_de_la_demande}
        else:
            hors_absence.append(jour)
    return hors_absence, dans_une_absence


def _suspend_le_contrat(absence: dict[str, Any]) -> bool:
    """Arrêt ou congé sans solde : le contrat est suspendu, ses fériés le suivent."""
    type_ev = str(absence.get("type") or "")
    return type_ev.startswith("arret") or type_ev == "absence_non_remuneree"


def feries_retenus_avec_leur_absence(
    contexte: ContextePaie,
    jours: list[dict[str, Any]],
    *,
    mois_sans_travail: bool,
    retyper_le_mois_entier: bool = False,
) -> tuple[list[dict[str, Any]], bool]:
    """Les jours de la période, les fériés compris dans une absence retypés en
    jours de cette absence ; et si le mois est entièrement absent.

    Un férié compris dans un arrêt ou un congé sans solde n'est pas payé comme
    férié : il est retenu avec l'absence, et seul le maintien le couvre, s'il
    est indemnisé. Convention de la plasturgie, avenant Collaborateurs, art. 11
    (Légifrance KALITEXT000005682080) : l'indemnité du férié est due pour une
    perte de salaire « du fait du chômage d'un jour férié » ; le maintien
    (avenant du 15/05/1991, art. 13 ; accord cadres, art. 5 c) vaut la
    rémunération qu'il « aurait perçue s'il avait normalement travaillé », en
    jours calendaires. C. trav. D1226-1 ; suspension du contrat : Cass. soc.
    24/06/1998 n° 96-44.234 et 14/04/1999 n° 97-42.064 ; arrêt maladie :
    CA Douai 30/05/2025 n° 24/00480. S.G., arrêt du 05/05 au 20/05/2026 : la
    retenue comptait 10 journées, le maintien 12, les 8 et 14 mai étaient
    payés deux fois.

    Mois sans jour travaillé et sans férié payé hors absence : il est entier,
    la retenue complète va jusqu'au salaire et rien n'est retypé. Mois sans
    jour travaillé avec un férié payé hors absence : tous les fériés compris
    dans une absence sont retenus (règle du 24/10). Mois travaillé : ceux d'un
    arrêt ou d'un congé sans solde, hors journée de solidarité ; entre deux
    absences injustifiées, le férié reste payé (art. L3133-3).
    `retyper_le_mois_entier` (forfait jours, qui reconnaît le mois entier en
    comptant les journées retenues) retype aussi ceux du mois entier.
    """
    hors_absence, dans_une_absence = _feries_payes_d_un_mois_sans_travail(contexte, jours)
    entier = mois_sans_travail and not hors_absence
    if entier and not retyper_le_mois_entier:
        return jours, True
    if not mois_sans_travail:
        # La journée de solidarité garde sa règle, sans effet de paie : Quadra,
        # chez Colorplast, ne la retient pas avec un accident du travail qui la
        # couvre (A.D., « Absence A.T. 230526-290526 », 28 h sans le 25 mai).
        dans_une_absence = {
            jour: absence
            for jour, absence in dans_une_absence.items()
            if _suspend_le_contrat(absence) and not _est_la_journee_de_solidarite(contexte, jour)
        }
    if not dans_une_absence:
        return jours, entier
    return [
        _ferie_retenu_avec_son_absence(
            evenement, dans_une_absence[date.fromisoformat(evenement["date_complete"])]
        )
        if evenement.get("type") == "ferie"
        and not evenement.get("is_regularisation_anterieure")
        and date.fromisoformat(evenement["date_complete"]) in dans_une_absence
        # Férié d'un mi-temps entièrement travaillé : rien n'est retenu, il reste payé.
        and _part_du_ferie_du_mi_temps(evenement) != 0
        else evenement
        for evenement in jours
    ], entier


def _part_du_ferie_du_mi_temps(ferie: dict[str, Any]) -> float | None:
    """Férié compris dans un mi-temps thérapeutique : la part retenue avec l'arrêt
    (heures, ou jour au forfait), le reste étant payé comme un férié chômé (C. trav.
    L3133-3, décision du 07/12/2026). None : un férié d'un autre arrêt."""
    from app.modules.payroll.engine.mi_temps_therapeutique import CLE_FERIE_RETENU

    part = ferie.get(CLE_FERIE_RETENU)
    if part is None:
        return None
    try:
        return max(float(part), 0.0)
    except (TypeError, ValueError):
        return None


def _ferie_retenu_avec_son_absence(
    ferie: dict[str, Any], absence: dict[str, Any]
) -> dict[str, Any]:
    """Le férié devient un jour de l'absence qui le couvre, retenu pour une journée ;
    dans un mi-temps thérapeutique, pour sa seule part non travaillée."""
    jour = {
        cle: valeur
        for cle, valeur in absence.items()
        if cle not in ("quotite_absence", "demi_journee", "jour", "mois", "annee")
    }
    part = _part_du_ferie_du_mi_temps(ferie)
    jour.update(
        {
            "date_complete": ferie["date_complete"],
            # 0 h : la journée (repli sur la durée du contrat ; 1 jour au forfait).
            "heures": part if part else 0.0,
            "ferie_compris_dans_l_absence": True,
        }
    )
    if part:
        jour["mi_temps_therapeutique"] = True
        if ferie.get("quotite_mi_temps") is not None:
            jour["quotite_mi_temps"] = ferie["quotite_mi_temps"]
    return jour


def evenements_de_la_periode(
    calendrier_saisie: List[Dict[str, Any]],
    bornes_mois: tuple[date, date],
    bornes_variables: Optional[tuple[date, date]],
) -> List[Dict[str, Any]]:
    """Filtre les événements selon la fenêtre qui les concerne.

    `bornes_variables` à None = comportement historique, une seule fenêtre.
    """
    debut_mois, fin_mois = bornes_mois
    retenus: List[Dict[str, Any]] = []
    for evenement in calendrier_saisie:
        # Une régularisation antérieure est volontairement datée d'un mois
        # antérieur : elle reste rattachée au bulletin courant.
        if evenement.get("is_regularisation_anterieure"):
            retenus.append(evenement)
            continue
        try:
            date_evenement = date.fromisoformat(evenement["date_complete"])
        except (KeyError, TypeError, ValueError):
            continue
        # Le congé parental d'éducation suspend le contrat et porte ses propres
        # dates (DSN 632) : comme l'arrêt, il reste au mois civil, même posé
        # sous le type du sans solde (C. trav. L1225-47).
        if (
            bornes_variables is not None
            and evenement.get("type") in TYPES_RATTACHES_AUX_VARIABLES
            and not est_jour_de_conge_parental(evenement)
        ):
            debut, fin = bornes_variables
        else:
            debut, fin = debut_mois, fin_mois
        if debut <= date_evenement <= fin:
            retenus.append(evenement)
    return retenus


def _mois_precedent_paye(
    jours_prevus: Optional[List[Dict[str, Any]]], debut_du_mois: date
) -> Optional[bool]:
    """Le mois civil précédent avait-il au moins un jour travaillé ou payé au
    planning ? None si le planning des mois voisins n'est pas fourni.

    Un jour du mi-temps thérapeutique qui a payé du temps (`temps_mi_temps_paye`,
    posé par le générateur) est payé : un mois tout en mi-temps n'est pas absent
    (décision du 07/12/2026)."""
    from app.modules.payroll.engine.mi_temps_therapeutique import CLE_TEMPS_PAYE

    precedent = debut_du_mois - timedelta(days=1)
    du_mois = [
        j
        for j in jours_prevus or []
        if str(j.get("annee")) == str(precedent.year) and str(j.get("mois")) == str(precedent.month)
    ]
    if not du_mois:
        return None
    return any(
        j.get("type") in ("travail", "work", "conges_payes", "ecole", "activite_partielle")
        or bool(j.get(CLE_TEMPS_PAYE))
        for j in du_mois
    )


def _jours_repousses_non_retenus(
    bulletin_precedent: Optional[Dict[str, Any]],
    jours: List[date],
    jours_prevus: Optional[List[Dict[str, Any]]],
    debut_du_mois: date,
) -> bool:
    """Le bulletin du mois précédent a-t-il laissé ces jours sans retenue ?

    Sur le bulletin lui-même quand il existe : non s'il retenait le mois entier
    (complément ou plafond de l'absence intégrale), ni que sa fenêtre allait
    au-delà de ces jours ; venu de l'ancien logiciel (sans fenêtre), ses retenues
    datées tranchent, et non si elles ne se lisent pas ; oui sinon. Sans bulletin du mois précédent, le
    planning tranche : un mois payé n'aura pas ces jours dans sa fenêtre."""
    if not jours:
        return False
    if isinstance(bulletin_precedent, dict) and bulletin_precedent.get("existe"):
        if bulletin_precedent.get("mois_entier"):
            return False
        try:
            fin = date.fromisoformat(str(bulletin_precedent.get("fin_variables") or "")[:10])
        except ValueError:
            retenus = bulletin_precedent.get("jours_retenus")
            return isinstance(retenus, list) and all(j.isoformat() not in retenus for j in jours)
        return all(jour > fin for jour in jours)
    if isinstance(bulletin_precedent, dict):
        return _mois_precedent_paye(jours_prevus, debut_du_mois) is True
    return False


def _rendre_les_jours_repousses(
    contexte: ContextePaie, lignes: list, jours: list, montant: float
) -> None:
    """Les jours repoussés du mois précédent qu'aucun salaire ne peut plus porter :
    rendus par une ligne, signalés par une alerte (le bulletin précédent ne les
    a pas retenus : les y porter ne les retient pas deux fois)."""
    montant_fr = f"{montant:.2f}".replace(".", ",")
    lignes.append(
        {
            "libelle": "Absences du mois précédent non retenues (salaire du mois suspendu)",
            "quantite": None,
            "taux": None,
            "gain": montant,
            "perte": None,
        }
    )
    alertes = getattr(contexte, "alertes_baremes", None)
    if isinstance(alertes, list) and jours:
        n = len(jours)
        alertes.append(
            {
                "code": "absences_mois_precedent_non_retenues",
                "message": (
                    f"{n} jour{'s' if n > 1 else ''} d'absence non rémunérée du "
                    f"{jours[0]:%d/%m/%Y} au {jours[-1]:%d/%m/%Y} ({montant_fr} €) n'ont pu "
                    "être retenus : il ne reste rien à payer ce mois-ci. Le bulletin du mois "
                    "précédent ne les a pas retenus (sa fenêtre s'arrêtait avant) : "
                    "régularisez-les sur ce bulletin-là."
                ),
            }
        )


def calculer_salaire_brut(
    contexte: ContextePaie,
    calendrier_saisie: List[Dict[str, Any]],
    date_debut_periode: date,
    date_fin_periode: date,
    primes_saisies: List[Dict[str, Any]] = None,
    jours_maintien: Optional[set[int | date]] = None,
    actual_hours_all_months: Optional[List[Dict[str, Any]]] = None,
    nb_jours_travail_planifies: Optional[int] = None,
    date_debut_variables: Optional[date] = None,
    date_fin_variables: Optional[date] = None,
    jours_prevus: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    Calcule le salaire brut à partir d'une liste d'événements de paie déjà analysés.

    ``jours_prevus`` (optionnel) : le planning du mois et de ses deux voisins
    (`annee`, `mois`, `jour`, `type`, `heures_prevues`). Sur un mois d'entrée
    ou de sortie sans surcharge, les heures payées sont alors celles que
    l'horaire du salarié prévoit les jours sous contrat (cf.
    `heures_prevues.heures_prevues_sous_contrat`), au lieu du prorata en jours
    ouvrés. Sans planning, ou si le planning ne fait pas la durée du contrat,
    le prorata en jours ouvrés reste la règle.

    ``nb_jours_travail_planifies`` (optionnel) : nombre de jours de type
    ``"travail"`` OU ``"conges_payes"`` dans le `planned_calendar` BRUT du mois
    (avant analyse) — les congés payés comptent aussi comme "couvert" (le
    salarié est normalement rémunéré via l'indemnité de CP, ce n'est PAS une
    absence intégrale non rémunérée). Sert UNIQUEMENT à détecter une absence
    couvrant l'intégralité du mois calendaire (aucun jour de travail NI de CP
    planifié nulle part), afin de compléter la retenue jusqu'au montant
    mensualisé total (fériés/repos inclus, cf. Cegid MBC mai 2026 salarié 258/salarié 011).
    ⚠️ Ne PAS utiliser les accumulateurs d'heures travaillées
    du présent calcul pour cette détection : `heures_travail_base_total` est
    TOUJOURS à 0 pour un salarié "heures" (le type d'événement "travail_base"
    n'est émis que par le chemin forfait-jour, jamais par
    `analyser_horaires_du_mois`) — l'utiliser comme signal a provoqué une
    régression sur salarié 130 (Colorplast, mois normal sans pointage soumis) lors
    d'une première tentative. Le signal fiable est le calendrier BRUT, pas les
    événements analysés. Si `None` (valeur par défaut, tous les appelants
    existants sauf `payslip_run_heures.py`), le complément ne se déclenche
    jamais — comportement strictement inchangé.
    """
    # Chaque ligne naît corrigée si une correction faite à la main la vise
    # (théorème de la correction à la main, étape 2) : tout ce qui se calcule
    # ensuite depuis les lignes (précarité, indemnité compensatrice, heures sup)
    # part de la valeur voulue.
    lignes_composants_brut = LignesCorrigees(journal_du_contexte(contexte), BLOC_BRUT)
    duree_legale_hebdo = lc.DUREE_LEGALE_HEBDO
    duree_contrat_hebdo = contexte.duree_hebdo_contrat
    salaire_contractuel = salaire_contractuel_avec_evolution(
        contexte, contexte.salaire_base_mensuel
    )
    facteur_prorata = _facteur_prorata_entree_sortie(
        contexte, date_debut_periode, date_fin_periode
    )
    jours_ouvres_mois = sum(
        1
        for offset in range((date_fin_periode - date_debut_periode).days + 1)
        if (date_debut_periode + timedelta(days=offset)).weekday() < 5
    )
    jours_ouvres_presence = round(jours_ouvres_mois * facteur_prorata)
    taux_horaire_de_base = _get_salaire_horaire_base(contexte, duree_contrat_hebdo)
    remuneration_mois_partiel: Dict[str, Any] = {}
    if facteur_prorata < 1.0:
        specificites = contexte.contrat.get("specificites_paie", {}) or {}
        candidate = specificites.get("remuneration_mois_partiel")
        if isinstance(candidate, dict):
            remuneration_mois_partiel = candidate

    heures_base_reelles = remuneration_mois_partiel.get("heures_base")
    if not isinstance(heures_base_reelles, (int, float)) or isinstance(
        heures_base_reelles, bool
    ) or heures_base_reelles < 0:
        heures_base_reelles = None

    heures_hs_structurelles_reelles = remuneration_mois_partiel.get(
        "heures_hs_structurelles"
    )
    if not isinstance(heures_hs_structurelles_reelles, (int, float)) or isinstance(
        heures_hs_structurelles_reelles, bool
    ) or heures_hs_structurelles_reelles < 0:
        heures_hs_structurelles_reelles = None

    retenue_entree_sortie_heures = remuneration_mois_partiel.get(
        "retenue_entree_sortie_heures"
    )
    if not isinstance(retenue_entree_sortie_heures, (int, float)) or isinstance(
        retenue_entree_sortie_heures, bool
    ) or retenue_entree_sortie_heures <= 0:
        retenue_entree_sortie_heures = None

    heures_hs_exonerees = remuneration_mois_partiel.get("heures_hs_exonerees")
    if not isinstance(heures_hs_exonerees, (int, float)) or isinstance(
        heures_hs_exonerees, bool
    ) or heures_hs_exonerees < 0:
        heures_hs_exonerees = None

    montant_hs_exonerees = remuneration_mois_partiel.get("montant_hs_exonerees")
    if not isinstance(montant_hs_exonerees, (int, float)) or isinstance(
        montant_hs_exonerees, bool
    ) or montant_hs_exonerees < 0:
        montant_hs_exonerees = None

    # Mois d'entrée ou de sortie sans surcharge : les heures que l'horaire du
    # salarié prévoit les jours sous contrat, partagées entre base et heures sup
    # structurelles, comme Quadra (septembre 2026 : sortie le mardi 15/09 sur
    # l'horaire 8,5/5, 86,50 h et non 11 jours × 7,80 = 85,80 h ; entrée le
    # lundi 28/09 sur l'horaire d'hiver, 25,00 h et non 23,40 h). Sans planning,
    # ou si son horaire ne fait pas la durée du contrat, le prorata en jours
    # ouvrés reste la règle (cf. `heures_prevues`).
    heures_prevues_mois_partiel: float | None = None
    if (
        facteur_prorata < 1.0
        and jours_prevus
        and heures_base_reelles is None
        and heures_hs_structurelles_reelles is None
        and retenue_entree_sortie_heures is None
    ):
        debut_contrat, fin_contrat = _bornes_sous_contrat(
            contexte, date_debut_periode, date_fin_periode
        )
        heures_prevues_mois_partiel = heures_prevues_sous_contrat(
            jours_prevus, debut_contrat, fin_contrat, duree_contrat_hebdo
        )
    heures_base_prevues: float | None = None
    heures_sup_structurelles_prevues: float | None = None
    if heures_prevues_mois_partiel is not None:
        heures_base_prevues, heures_sup_structurelles_prevues = (
            repartir_heures_du_contrat(heures_prevues_mois_partiel, duree_contrat_hebdo)
        )
    #: Heures sup structurelles d'où se tire la quote-part journalière des
    #: absences d'un mois incomplet. Elle reste celle du prorata en jours
    #: ouvrés quand les heures payées suivent le planning : seules les heures
    #: payées changent, pas les retenues.
    heures_sup_structurelles_quote_part: float | None = None

    majoration_hs25 = _taux_majoration_hs(contexte, 0)
    majoration_hs50 = _taux_majoration_hs(contexte, 1)
    if majoration_hs25 is None:
        majoration_hs25 = 0.0
    if majoration_hs50 is None:
        majoration_hs50 = 0.0

    remuneration_hs_structurelles = 0.0
    heures_sup_structurelles_mensuelles = 0.0
    #: Heures de base réellement payées : la quantité portée par la ligne
    #: « Salaire de base ». Vaut le mois plein d'ordinaire, et les seules heures
    #: dues sur un mois d'entrée ou de sortie.
    heures_base_remunerees = 0.0

    # 1. Décomposition du salaire de base
    if duree_contrat_hebdo < duree_legale_hebdo:
        heures_mensuelles_contrat = round((duree_contrat_hebdo * 52) / 12, 2)
        if facteur_prorata < 1.0:
            # Mois d'entrée/sortie : les heures réellement dues, si saisies
            # (`remuneration_mois_partiel.heures_base`, comme à temps plein),
            # priment sur le prorata calendaire — un temps partiel à répartition
            # irrégulière (7/7/3/7/7) n'est pas payé « jours ouvrés × durée / 5 »
            # (BOULAY MAJI 04/2026 : 24,33 h dues, 24,80 h par prorata).
            heures_mensuelles_contrat = round(
                heures_base_reelles
                if heures_base_reelles is not None
                else heures_base_prevues
                if heures_base_prevues is not None
                else jours_ouvres_presence * duree_contrat_hebdo / 5,
                2,
            )
            gain_base = round(
                heures_mensuelles_contrat * taux_horaire_de_base, 2
            )
        else:
            gain_base = round(salaire_contractuel, 2)
        heures_base_remunerees = heures_mensuelles_contrat
        lignes_composants_brut.append(
            {
                "libelle": "Salaire de base",
                "quantite": heures_mensuelles_contrat,
                "taux": round(taux_horaire_de_base, 4),
                "gain": gain_base,
                "perte": None,
            }
        )
        remuneration_hs_structurelles = 0.0
        heures_sup_structurelles_mensuelles = 0.0
    else:
        heures_mensuelles_legales_val = heures_mensuelles_legales()
        hors_hs = salaire_hors_hs_structurelles(contexte.contrat)
        if facteur_prorata < 1.0:
            heures_mensuelles_legales_val = round(
                heures_base_reelles
                if heures_base_reelles is not None
                else heures_base_prevues
                if heures_base_prevues is not None
                else jours_ouvres_presence * duree_legale_hebdo / 5,
                2,
            )
            salaire_base_35h = round(
                heures_mensuelles_legales_val * taux_horaire_de_base, 2
            )
        elif hors_hs:
            salaire_base_35h = round(salaire_contractuel, 2)
        else:
            salaire_base_35h = heures_mensuelles_legales_val * taux_horaire_de_base
        heures_base_remunerees = heures_mensuelles_legales_val
        lignes_composants_brut.append(
            {
                "libelle": "Salaire de base",
                "quantite": heures_mensuelles_legales_val,
                "taux": round(
                    salaire_base_35h / heures_mensuelles_legales_val
                    if heures_mensuelles_legales_val
                    else taux_horaire_de_base,
                    4,
                ),
                "gain": round(salaire_base_35h, 2),
                "perte": None,
            }
        )
        remuneration_hs_structurelles = 0.0
        heures_sup_structurelles_mensuelles = 0.0
        if duree_contrat_hebdo > duree_legale_hebdo:
            if facteur_prorata < 1.0:
                hs_jours_ouvres = round(
                    jours_ouvres_presence
                    * (duree_contrat_hebdo - duree_legale_hebdo)
                    / 5,
                    2,
                )
                heures_sup_structurelles_mensuelles = round(
                    heures_hs_structurelles_reelles
                    if heures_hs_structurelles_reelles is not None
                    else heures_sup_structurelles_prevues
                    if heures_sup_structurelles_prevues is not None
                    else hs_jours_ouvres,
                    2,
                )
                if heures_sup_structurelles_prevues is not None:
                    heures_sup_structurelles_quote_part = hs_jours_ouvres
            else:
                heures_sup_structurelles_mensuelles = (
                    compute_hs_structurelles_mensuelles(duree_contrat_hebdo)
                )
            if hors_hs:
                taux_horaire_majore = taux_majore(taux_horaire_de_base, majoration_hs25)
                remuneration_hs_structurelles = round(
                    heures_sup_structurelles_mensuelles * taux_horaire_majore, 2
                )
                total_contractuel = round(
                    salaire_base_35h + remuneration_hs_structurelles, 2
                )
            elif facteur_prorata < 1.0:
                taux_horaire_majore = taux_majore(taux_horaire_de_base, majoration_hs25)
                remuneration_hs_structurelles = round(
                    heures_sup_structurelles_mensuelles * taux_horaire_majore, 2
                )
                total_contractuel = round(
                    salaire_base_35h + remuneration_hs_structurelles, 2
                )
            else:
                remuneration_hs_structurelles = salaire_contractuel - salaire_base_35h
                total_contractuel = salaire_contractuel
            taux_horaire_majore = (
                remuneration_hs_structurelles / heures_sup_structurelles_mensuelles
                if heures_sup_structurelles_mensuelles > 0
                else 0
            )
            majoration_pct = (
                (taux_horaire_majore / taux_horaire_de_base - 1) * 100
                if taux_horaire_de_base > 0
                else 0
            )
            lignes_composants_brut.append(
                {
                    "libelle": f"Heures suppl. structurelles majorées à {majoration_pct:.0f}%",
                    "quantite": heures_sup_structurelles_mensuelles,
                    "taux": round(taux_horaire_majore, 4),
                    "gain": round(remuneration_hs_structurelles, 2),
                    "perte": None,
                }
            )
            lignes_composants_brut.append(
                {
                    "libelle": "SOUS-TOTAL SALAIRE CONTRACTUEL",
                    "quantite": round(
                        heures_mensuelles_legales_val + heures_sup_structurelles_mensuelles,
                        2,
                    ),
                    "taux": None,
                    "gain": total_contractuel,
                    "perte": None,
                    "is_sous_total": True,
                }
            )

    if retenue_entree_sortie_heures is not None:
        lignes_composants_brut.append(
            {
                "libelle": "Absence pour entrée ou sortie",
                "quantite": round(retenue_entree_sortie_heures, 2),
                "taux": round(taux_horaire_de_base, 4),
                "gain": None,
                "perte": round(
                    retenue_entree_sortie_heures * taux_horaire_de_base, 2
                ),
            }
        )

    # Montant mensualisé total du salaire de base (+ HS structurelles si contrat
    # au-dessus de la durée légale) — référence pour la retenue "mois complet
    # d'absence" ci-dessous (indépendant du branchement temps plein/temps
    # partiel/HS structurelles).
    montant_base_mensualise = (
        gain_base
        if duree_contrat_hebdo < duree_legale_hebdo
        else round(salaire_base_35h + remuneration_hs_structurelles, 2)
    )

    # 2. Préparation des taux et des accumulateurs
    taux_hs25 = taux_majore(taux_horaire_de_base, majoration_hs25)
    taux_hs50 = taux_majore(taux_horaire_de_base, majoration_hs50)

    # Heures complémentaires (temps partiel) : majorations dédiées (10 % puis 25 %).
    majoration_hc1 = _taux_majoration_hc(contexte, 0)
    majoration_hc2 = _taux_majoration_hc(contexte, 1)
    if majoration_hc1 is None:
        majoration_hc1 = 0.10
    if majoration_hc2 is None:
        majoration_hc2 = 0.25
    taux_hc1 = taux_majore(taux_horaire_de_base, majoration_hc1)
    taux_hc2 = taux_majore(taux_horaire_de_base, majoration_hc2)

    smoothing_gain = float(getattr(contexte, "modulation_smoothing_gain", 0) or 0)
    if smoothing_gain > 0:
        lignes_composants_brut.append(
            {
                "libelle": "Lissage modulation",
                "quantite": None,
                "taux": None,
                "gain": round(smoothing_gain, 2),
                "perte": None,
            }
        )

    heures_travail_base_total = 0.0
    heures_travail_hs25_total = 0.0
    heures_travail_hs50_total = 0.0
    heures_travail_hc1_total = 0.0
    heures_travail_hc2_total = 0.0
    heures_absence_hs_total = 0.0  #
    # Heures d'absence retirées sur les HS structurelles au prorata du contrat
    # (contrats > 35 h), cf. `_repartir_absence_au_prorata_du_contrat`.
    heures_hs_structurelles_perdues = 0.0
    # Heures dont la paie a réellement été retirée par une absence NON
    # rémunérée (injustifiée, non rémunérée, férié chômé non payé). Elles
    # sortent du SMIC de référence de la réduction générale, qui est
    # proportionnel aux heures rémunérées. L'arrêt maladie en est exclu : la
    # rémunération y est maintenue en tout ou partie et le SMIC suit alors la
    # part restée à la charge de l'employeur (règle distincte).
    # La retenue d'entrée ou de sortie démarre le compteur : ces heures-là ne
    # sont pas payées non plus. Le mois est mensualisé en entier puis la part
    # antérieure à l'embauche (ou postérieure à la sortie) est retirée, donc
    # elles doivent sortir des heures rémunérées et du SMIC de référence —
    # sinon on réclame un allègement sur des heures qu'on n'a pas payées, le
    # défaut corrigé en janvier pour les absences non rémunérées. salarié 130
    # (Colorplast, avril 2026) : 30,50 h retirées de sa paie mais laissées dans
    # son compteur, 82,02 € d'allègement de trop.
    heures_absence_non_payees = float(retenue_entree_sortie_heures or 0.0)
    #: Les mêmes heures, sans l'entrée ou la sortie ni le férié non payé : ce
    #: que la prime d'ancienneté perd pour une absence injustifiée, non
    #: rémunérée ou sans solde (`temps_travail_mois`).
    heures_absences_non_payees_prime = 0.0

    contrat_dates = contexte.contrat.get("contrat", {}) or {}
    date_entree_contrat = _parse_date_contrat(contrat_dates.get("date_entree"))
    date_sortie_contrat = _parse_date_contrat(
        contrat_dates.get("date_sortie") or contrat_dates.get("date_fin_contrat")
    )
    fin_de_la_reprise = getattr(contexte, "fin_de_la_reprise", None)
    jours_dans_periode = []
    bornes_variables = (
        (date_debut_variables, date_fin_variables)
        if date_debut_variables and date_fin_variables
        else None
    )
    for evenement in evenements_de_la_periode(
        calendrier_saisie,
        (date_debut_periode, date_fin_periode),
        bornes_variables,
    ):
        try:
            date_evenement = date.fromisoformat(evenement["date_complete"])
        except (KeyError, TypeError, ValueError):
            continue
        # Aucun événement ne peut produire de paie hors contrat. Sauf le solde
        # des heures sup compensées entre semaines : il est posé au dernier jour
        # de la fenêtre des variables, mais ses heures ont été faites avant la
        # sortie (fin de CDD au 15/09, fenêtre au 20/09 : 12,5 h calculées,
        # aucune payée).
        if date_entree_contrat and date_evenement < date_entree_contrat:
            continue
        if (
            date_sortie_contrat
            and date_evenement > date_sortie_contrat
            and not evenement.get("compensation_semaines")
        ):
            continue
        # Premier mois après une reprise : une absence datée jusqu'à la bascule a
        # été traitée par l'ancien logiciel sur son dernier bulletin (Quadra, août :
        # congés sans solde du 24 et du 28/08). Les heures de ces jours restent, et
        # l'absence non payée que ce bulletin ne retient pas à sa date aussi : elle
        # était pour le suivant (`absence_laissee_par_la_reprise`).
        if (
            fin_de_la_reprise
            and date_evenement <= fin_de_la_reprise
            and _est_une_absence(evenement.get("type", ""))
            and not evenement.get("is_regularisation_anterieure")
            and not absence_laissee_par_la_reprise(
                evenement, date_evenement, getattr(contexte, "bulletin_precedent", None)
            )
        ):
            continue
        jours_dans_periode.append(evenement)

    # Mois sans aucun jour travaillé au planning : il n'est entièrement absent
    # que si aucun férié payé ne tombe hors de toute absence. Comitech, mai
    # 2026 (S.G.) : arrêt du 04/05 au 31/05, le vendredi 1er mai férié. Le
    # chômage du 1er mai « ne peut être une cause de réduction de salaire »
    # (art. L3133-5) : Quadra retient les seuls jours de l'arrêt, fériés de
    # l'arrêt compris (« Absence maladie 040526-310526 », 140 h), et laisse
    # 171,64 € ; Martine retenait tout le mois. Le mois n'étant pas entier, la
    # retenue se fait jour par jour, et les fériés compris dans l'absence y
    # entrent comme des jours de l'absence : c'est ce que retenait déjà le
    # complément ci-dessous, et ce que le maintien compte (`_periode_couverte`
    # ne voit pas non plus ce mois comme entier).
    # Dans un mois travaillé aussi, un férié compris dans un arrêt ou un congé
    # sans solde suit l'absence (`feries_retenus_avec_leur_absence`).
    jours_dans_periode, mois_entierement_absent = feries_retenus_avec_leur_absence(
        contexte, jours_dans_periode, mois_sans_travail=nb_jours_travail_planifies == 0
    )

    # Retenue d'absence : au taux de base, sauf exceptions (`coefficient_horaire_reel`).
    # Le mois d'entrée ou de sortie garde sa proratisation propre.
    def coef_retenue(jour: date) -> float:
        if facteur_prorata < 1.0:
            return 1.0
        return coefficient_horaire_reel(
            contexte, jour, jours_dans_periode, nb_jours_travail_planifies == 0
        )

    coef_retenue_du_mois = coef_retenue(date_debut_periode)
    #: Lu par le maintien : une journée maintenue restitue ce que l'absence a retiré.
    contexte.coefficient_horaire_reel = coef_retenue_du_mois

    # 3. Traitement de tous les événements de la période
    jours_conges_dans_periode = []
    deduction_arret_maladie_total = 0.0
    #: Heures retirées de la paie par un arrêt de travail. Elles ne sortent du
    #: SMIC de référence qu'à proportion de ce que l'employeur ne maintient pas
    #: — arbitrage fait en aval, où le maintien est connu.
    heures_arret_deduites = 0.0
    #: Congé pour événement familial : heures déduites et journées légales
    #: équivalentes, gardées à part pour remettre exactement la même somme.
    montant_evenement_familial = 0.0
    jours_legaux_evenement_familial = 0.0
    jours_absence_legale_equivalents = 0.0
    # Les journees deduites sur la reference legale, ventilees par origine :
    # leur quote-part d'heures sup structurelles n'est comptee dans aucun
    # accumulateur (contrairement aux absences fractionnees, ou `part_hs`
    # entre directement dans `heures_absence_non_payees`). On la leur rend
    # en fin de calcul, quand la quote-part journaliere est connue.
    jours_absence_legale_ferie = 0.0
    jours_absence_legale_arret = 0.0
    #: Dont jours d'arrêts reportés d'un bulletin précédent : leur part d'HS
    #: structurelles porte sur le mois d'avant, hors du plafond de ce mois-ci.
    jours_absence_legale_reportes = 0.0
    # Cumul des retenues "absence non rémunérée" / "arrêt maladie" / "réduction
    # HS structurelles" déjà appliquées jour par jour — comparé au montant
    # mensualisé total (ci-dessus) UNIQUEMENT si `nb_jours_travail_planifies==0`
    # (aucun jour "travail" dans le calendrier BRUT du mois, cf. docstring).
    montant_absence_pleine_total = 0.0
    # Retenues des jours d'avant le mois civil (fenêtre des variables qui
    # commence le mois précédent) : jamais absorbées par le plafond ou le
    # complément du mois entier, qui ne valent que pour le mois civil.
    retenue_avant_le_mois = 0.0
    jours_avant_le_mois: list[date] = []
    #: Part d'heures sup structurelles de ces jours (contrat > 35 h).
    heures_hs_avant_le_mois = 0.0
    #: Jours d'arrêt retenus : (date, type, heures, régularisation antérieure :
    #: False, True, ou « reporte » pour un arrêt repris du bulletin précédent).
    jours_d_arret_a_retenir: list[tuple[date, str, float, Any]] = []
    # Congé parental d'éducation : retenu comme un sans solde, écrit par période.
    retenues_conge_parental = RetenuesDuCongeParental()
    for evenement in jours_dans_periode:
        type_ev = evenement.get("type", "")
        heures = evenement.get("heures", 0.0)

        if type_ev == "travail_base" or type_ev == "absence_justifiee":
            heures_travail_base_total += heures
        elif type_ev == "travail_hs25":
            heures_travail_hs25_total += heures
        elif type_ev == "travail_hs50":
            heures_travail_hs50_total += heures
        elif type_ev in ("travail_hc", "travail_hc10"):
            heures_travail_hc1_total += heures
        elif type_ev == "travail_hc25":
            heures_travail_hc2_total += heures
        elif "absence_injustifiee" in type_ev:
            if actual_hours_all_months is not None:
                date_abs = date.fromisoformat(evenement["date_complete"])
                from app.modules.payroll.planning_repli import mois_sans_pointage

                if mois_sans_pointage(
                    actual_hours_all_months,
                    annee=date_abs.year,
                    mois=date_abs.month,
                ):
                    continue

            taux_deduction = taux_horaire_de_base
            is_hs_absence = False
            if "hs25" in type_ev:
                taux_deduction = taux_hs25
                is_hs_absence = True

            heures_abs = _heures_evenement_absence(evenement, duree_contrat_hebdo)
            if duree_contrat_hebdo > lc.DUREE_LEGALE_HEBDO:
                # Contrat > 35 h : chaque heure d'absence est retirée au prorata
                # du contrat, 35/39 au taux de base et 4/39 sur les heures sup
                # structurelles mensualisées, sur les heures planifiées du jour.
                # C'est ce que fait le cabinet : Colorplast juillet 2026,
                # journée de 8,5 h → 7,63 + 0,87 (Marion, retour Gaëlle 12/09) ;
                # MBC, journées de 7,8 h → 7,00 + 0,80. La position de l'absence
                # dans la semaine (base/hs25 de l'analyseur) n'entre pas en jeu,
                # et une journée n'est plus plafonnée à 7 h.
                part_base, part_hs = _repartir_absence_au_prorata_du_contrat(
                    heures_abs, duree_contrat_hebdo
                )
                if not evenement.get("is_regularisation_anterieure"):
                    heures_hs_structurelles_perdues += part_hs
                    heures_absence_non_payees += part_hs
                    heures_absences_non_payees_prime += part_hs
                heures_absence_non_payees += part_base
                heures_absences_non_payees_prime += part_base
                heures_abs = part_base
                taux_deduction = taux_horaire_de_base
                type_ev = "absence_injustifiee_base"
            elif is_hs_absence:
                heures_absence_hs_total += heures_abs
                heures_absence_non_payees += heures_abs
                heures_absences_non_payees_prime += heures_abs
            else:
                # Même règle que l'arrêt maladie (cf. bloc arret_maladie plus
                # bas, cas salarié 222) : la retenue « base » d'une journée
                # d'absence se plafonne à la référence journalière LÉGALE
                # (min(contrat, 35)/5). Un contrat 39 h planifié 8,5 h/j
                # retenait 8,5 h au taux de base — les heures structurelles
                # du jour, payées majorées, étaient retenues au taux normal —
                # et la quote-part d'HS structurelles n'était jamais réduite
                # (retour Gaëlle 07/09, salarié 140 juillet : sur-retenue base
                # +19,72 € et réduction HS absente). Le `min` préserve les
                # absences fractionnaires (0,25 h reste 0,25 h). Un jour planifié
                # moins que la référence (vendredi de 5 h) retire ses seules heures
                # planifiées : la retenue suit le temps non travaillé (Cass. soc.
                # 11/02/1982, 80-40359 ; C. trav. L1331-2, R-282).
                heures_abs = min(
                    heures_abs, _heures_journalieres_contrat(duree_contrat_hebdo)
                )
                heures_absence_non_payees += heures_abs
                heures_absences_non_payees_prime += heures_abs
                if not evenement.get("is_regularisation_anterieure"):
                    jours_absence_legale_equivalents += (
                        heures_abs / lc.DUREE_LEGALE_HEBDO * 5
                    )

            taux_deduction *= coef_retenue(date.fromisoformat(evenement["date_complete"]))
            montant_deduction = round(heures_abs * taux_deduction, 2)
            date_absence = date.fromisoformat(evenement["date_complete"]).strftime(
                "%d/%m/%y"
            )
            libelle_absence = (
                f"Absence injustifiée du {date_absence} ({type_ev.split('_')[-1]})"
            )
            lignes_composants_brut.append(
                {
                    "libelle": libelle_absence,
                    "quantite": heures_abs,
                    "taux": round(taux_deduction, 4),
                    "gain": None,
                    "perte": montant_deduction,
                }
            )

        elif type_ev == "absence_non_remuneree":
            heures_abs = _heures_absence_non_remuneree(evenement, duree_contrat_hebdo)
            part_hs = 0.0
            if duree_contrat_hebdo > lc.DUREE_LEGALE_HEBDO:
                # Même prorata du contrat que l'absence injustifiée ci-dessus
                # (salarié 086, Colorplast juin 2026 : 8,5 h → 7,63 + 0,87).
                heures_abs, part_hs = _repartir_absence_au_prorata_du_contrat(
                    heures_abs, duree_contrat_hebdo
                )
            taux_retenue = taux_horaire_de_base * coef_retenue(
                date.fromisoformat(evenement["date_complete"])
            )
            montant_deduction = round(heures_abs * taux_retenue, 2)
            # Une régularisation antérieure (cf. `is_regularisation_anterieure`)
            # ne doit PAS contribuer à la quote-part des HS structurelles
            # mensualisées DU MOIS COURANT (cette quote-part concerne le mois
            # d'origine, déjà clos — Cegid ne réduit pas les HS structurelles
            # de mai pour une absence d'avril rattachée au bulletin de mai,
            # cf. salarié 170 mai 2026 MBC : sans cette exclusion, la retenue est
            # sur-évaluée d'une réduction HS structurelles fantôme).
            heures_absence_non_payees += heures_abs
            heures_absences_non_payees_prime += heures_abs
            if not evenement.get("is_regularisation_anterieure"):
                if duree_contrat_hebdo > lc.DUREE_LEGALE_HEBDO:
                    heures_hs_structurelles_perdues += part_hs
                    heures_absence_non_payees += part_hs
                    heures_absences_non_payees_prime += part_hs
                else:
                    jours_absence_legale_equivalents += (
                        heures_abs / lc.DUREE_LEGALE_HEBDO * 5
                    )
                montant_absence_pleine_total += montant_deduction
                jour_de_l_absence = date.fromisoformat(evenement["date_complete"])
                if jour_de_l_absence < date_debut_periode:
                    retenue_avant_le_mois += montant_deduction
                    jours_avant_le_mois.append(jour_de_l_absence)
                    if duree_contrat_hebdo > lc.DUREE_LEGALE_HEBDO:
                        heures_hs_avant_le_mois += part_hs
            if retenues_conge_parental.retient(evenement):
                retenues_conge_parental.ajouter(
                    evenement, quantite=heures_abs, taux=taux_retenue, perte=montant_deduction
                )
            else:
                date_absence = date.fromisoformat(evenement["date_complete"]).strftime(
                    "%d/%m/%y"
                )
                lignes_composants_brut.append(
                    {
                        "libelle": f"Absence non rémunérée du {date_absence}",
                        "quantite": heures_abs,
                        "taux": round(taux_retenue, 4),
                        "gain": None,
                        "perte": montant_deduction,
                    }
                )
        elif type_ev == "conges_payes":
            jours_conges_dans_periode.append(evenement)
        elif type_ev == "evenement_familial":
            # Congé pour événement familial (art. L3142-1 et suivants) :
            # absence autorisée dont la rémunération est intégralement
            # maintenue. Déduite puis remise à l'identique, comme le fait le
            # cabinet — le brut ne bouge pas, mais la journée cesse d'être
            # invisible. Écrite jusqu'ici sous le type `conge`, que le moteur
            # ne lit nulle part, elle n'était ni travaillée ni en congé : elle
            # ne figurait pas au bulletin et minorait les heures sup de sa
            # semaine (371 jours dans ce cas sur le groupe au 26/08/2026).
            #
            # Ni le compteur d'heures, ni le plafond, ni le SMIC de référence
            # ne bougent : la rémunération étant maintenue, ces trois-là ne se
            # réduisent pas. Le cabinet retire pourtant les heures du compteur
            # et proratise le plafond, alors qu'il garde les heures d'un congé
            # payé — sans conséquence financière ici, le brut restant sous le
            # plafond dans les deux cas. Écarts documentés dans
            # `data/colorplast/rapprochements/2026-09-15-colorplast-mars-2026-ligne-a-ligne.md`.
            heures_abs = min(
                _heures_evenement_absence(evenement, duree_contrat_hebdo),
                _heures_journalieres_contrat(duree_contrat_hebdo),
            )
            montant_deduction = round(heures_abs * taux_horaire_de_base, 2)
            montant_evenement_familial += montant_deduction
            if not evenement.get("is_regularisation_anterieure"):
                jours_legaux_evenement_familial += (
                    heures_abs / lc.DUREE_LEGALE_HEBDO * 5
                )
            date_absence = date.fromisoformat(evenement["date_complete"]).strftime(
                "%d/%m/%y"
            )
            lignes_composants_brut.append(
                {
                    "libelle": f"Absence événement familial du {date_absence}",
                    "quantite": heures_abs,
                    "taux": round(taux_horaire_de_base, 4),
                    "gain": None,
                    "perte": montant_deduction,
                }
            )
        elif type_ev == "ferie" and not _jour_ferie_est_paye(contexte, evenement):
            # Comme l'arrêt maladie et le congé pour événement familial, une
            # journée de férié non payé se valorise sur la référence journalière
            # légale : 7 h de base, la quote-part d'heures sup structurelles
            # étant retirée séparément juste après. Déduire les heures planifiées
            # (7,80 sur un contrat de 39 h) retirerait deux fois la part
            # structurelle. salarié 086 et salarié 130, Colorplast mai 2026 : le cabinet
            # déduit 7,00 h à 12,20 (85,40) et 0,80 h structurelles.
            heures_abs = min(
                _heures_evenement_absence(evenement, duree_contrat_hebdo),
                _heures_journalieres_contrat(duree_contrat_hebdo),
            )
            taux_retenue = taux_horaire_de_base * coef_retenue(
                date.fromisoformat(evenement["date_complete"])
            )
            montant_deduction = round(heures_abs * taux_retenue, 2)
            heures_absence_non_payees += heures_abs
            if not evenement.get("is_regularisation_anterieure"):
                jours_absence_legale_equivalents += (
                    heures_abs / lc.DUREE_LEGALE_HEBDO * 5
                )
                jours_absence_legale_ferie += heures_abs / lc.DUREE_LEGALE_HEBDO * 5
                # Mois entièrement absent : la retenue du férié fait partie de
                # celle du mois. Laissée hors du cumul, elle s'ajoutait au
                # complément et le mois retenait 7 h de plus que le salaire.
                montant_absence_pleine_total += montant_deduction
            date_absence = date.fromisoformat(evenement["date_complete"]).strftime(
                "%d/%m/%y"
            )
            lignes_composants_brut.append(
                {
                    "libelle": f"Abs. jour férié non payé du {date_absence}",
                    "quantite": heures_abs,
                    "taux": round(taux_retenue, 4),
                    "gain": None,
                    "perte": montant_deduction,
                }
            )
        elif type_ev.startswith("arret"):
            # Tous les arrêts de travail se déduisent de la même façon —
            # maladie, accident du travail, maternité, paternité. Seul le
            # maintien de salaire les distingue, et il se joue ailleurs (à
            # partir de `arret_type`). La branche ne reconnaissait que
            # `arret_maladie` : l'accident du travail de salarié 086 (Colorplast,
            # 23 au 29/05/2026) passait à travers, 390,40 € de trop au brut.
            #
            # La retenue d'un jour d'arrêt se valorise sur la référence
            # journalière LÉGALE (7 h temps plein), jamais sur les heures
            # planifiées du jour (souvent 7,5 h contractuelles issues d'un
            # template) : le salaire de base est mensualisé sur 151,67 h légales
            # et la quote-part d'HS structurelle est déjà retirée séparément par
            # la ligne « Heures sup. du contrat non faites ». Déduire 7,5 h au taux de
            # base retirerait deux fois la part structurelle (sur-déduction, cf.
            # salarié 222 MBC mai 2026 : 7,5 h vs 7 h → −0,5 h/jour de trop). Le
            # `min` préserve les arrêts fractionnaires (demi-journée < réf.
            # légale, ex. 3,5 h), imputés à leur valeur réelle.
            #
            # Un arrêt ne se retient que sur les jours ouvrés : le samedi et le
            # dimanche n'y sont pas, sauf s'ils portent des heures prévues. Un
            # arrêt saisi à l'écran type aussi les week-ends au calendrier
            # (Colorplast, août 2026 : 15 jours retenus au lieu des 11 jours
            # ouvrés du cabinet).
            jour_arret = date.fromisoformat(evenement["date_complete"])
            if jour_arret.weekday() >= 5 and not float(evenement.get("heures") or 0):
                continue
            # Arrêt reporté sur un jour déjà retenu comme absence non rémunérée
            # (requalifié) : pas de seconde retenue ; maintien et IJ seulement.
            if evenement.get("arret_reporte") and evenement.get("sans_retenue"):
                continue
            heures_abs = min(
                _heures_evenement_absence(evenement, duree_contrat_hebdo),
                _heures_journalieres_contrat(duree_contrat_hebdo),
            )
            heures_arret_deduites += heures_abs
            # Arrêt reporté d'un bulletin précédent (Elsa, 26/11) : comme Quadra
            # chez Comitech (juillet 2026, arrêt du 29-30/06 sur juillet, 20
            # journées × 0,80 h), sa journée retire aussi sa part d'heures sup
            # structurelles. Une régularisation saisie à la main garde la règle
            # du cabinet de MBC (salarié 170, mai 2026) : pas de part d'HS.
            regularisation = (
                "reporte"
                if evenement.get("arret_reporte")
                else bool(evenement.get("is_regularisation_anterieure"))
            )
            if not regularisation or regularisation == "reporte":
                jours_absence_legale_equivalents += (
                    heures_abs / lc.DUREE_LEGALE_HEBDO * 5
                )
                jours_absence_legale_arret += heures_abs / lc.DUREE_LEGALE_HEBDO * 5
            if regularisation == "reporte":
                jours_absence_legale_reportes += heures_abs / lc.DUREE_LEGALE_HEBDO * 5
            # La retenue s'écrit par période et par nature, après la boucle.
            jours_d_arret_a_retenir.append(
                (jour_arret, _nature_de_l_arret(evenement), heures_abs, regularisation)
            )

    # Le congé parental suit le mois civil (`evenements_de_la_periode`) : le
    # libellé se borne au mois du bulletin.
    lignes_composants_brut.extend(
        retenues_conge_parental.lignes(date_debut_periode, date_fin_periode)
    )

    # Une ligne par période d'arrêt, comme le cabinet (« Absence maladie
    # 170826-310826 ») : les heures de la période au taux de base, arrondies une
    # seule fois. Une ligne par jour arrondissait chaque jour (7 h à 13,1430 =
    # 92,00) et perdait un centime sur 11 jours.
    #: Arrêts d'un autre mois retenus ici (reportés du bulletin précédent ou régularisés) :
    #: le SMIC de référence d'un mois retenu en entier les corrige à part (BOSS § 790).
    heures_arret_d_autres_mois = 0.0
    retenue_arret_d_autres_mois = 0.0
    for periode in _periodes_d_arret(jours_d_arret_a_retenir):
        taux_retenue = taux_horaire_de_base * coef_retenue(periode["debut"])
        montant_deduction = round(periode["heures"] * taux_retenue, 2)
        deduction_arret_maladie_total += montant_deduction
        if periode["regularisation"]:
            heures_arret_d_autres_mois += periode["heures"]
            retenue_arret_d_autres_mois += montant_deduction
        if not periode["regularisation"]:
            montant_absence_pleine_total += montant_deduction
        lignes_composants_brut.append(
            {
                "libelle": _libelle_periode_d_arret(periode),
                "quantite": round(periode["heures"], 2),
                "taux": round(taux_retenue, 4),
                "gain": None,
                "perte": montant_deduction,
                "is_arret_maladie": True,
            }
        )

    # Réduction proportionnelle des HS structurelles mensualisées (salaire_hors_hs_structurelles)
    # pour les journées d'absence déduites sur la référence légale : le salarié absent un
    # jour ne génère pas non plus sa quote-part de l'heure supplémentaire structurelle de
    # ce jour-là (17,33 h/mois répartis sur les jours ouvrés légaux du mois).
    heures_hs_perdues = 0.0
    heures_hs_perdues_reportees = 0.0
    #: Part des heures sup structurelles perdues qui revient aux jours d'arrêt, et sa
    #: retenue : le maintien de l'arrêt se rapporte à la base ET à cette part.
    heures_hs_des_arrets = 0.0
    retenue_hs_des_arrets = 0.0
    if jours_absence_legale_equivalents > 0 and heures_sup_structurelles_mensuelles > 0:
        jours_legaux_mensuels = (
            jours_ouvres_presence
            if facteur_prorata < 1.0
            else heures_mensuelles_legales() / (lc.DUREE_LEGALE_HEBDO / 5)
        )
        quote_part_hs_journaliere = (
            (
                heures_sup_structurelles_quote_part
                if heures_sup_structurelles_quote_part is not None
                else heures_sup_structurelles_mensuelles
            )
            / jours_legaux_mensuels
        )
        heures_hs_perdues = (
            quote_part_hs_journaliere * jours_absence_legale_equivalents
        )
        heures_hs_perdues_reportees = quote_part_hs_journaliere * jours_absence_legale_reportes
        # Un jour non travaillé et non payé ne vaut pas 7 h mais 7,80 sur un
        # contrat de 39 h : 7 h de base plus la quote-part d'heure sup
        # structurelle du jour. Le brut retirait bien les deux, mais le
        # compteur d'heures et le SMIC de référence ne voyaient que la base —
        # la part structurelle des jours fériés non payés et des jours d'arrêt
        # y revenait comme si elle avait été payée. Colorplast mai 2026 :
        # salarié 086 338,70 h au compteur au lieu des 333,90 du cabinet, soit
        # 6 jours × 0,80. On la rattache à l'absence dont elle vient, pour que
        # le maintien d'un arrêt la restitue comme il restitue la base.
        heures_absence_non_payees += (
            quote_part_hs_journaliere * jours_absence_legale_ferie
        )
        heures_hs_des_arrets = quote_part_hs_journaliere * jours_absence_legale_arret
        heures_arret_deduites += heures_hs_des_arrets
    # Part des absences retirée directement sur les HS structurelles (contrat
    # > 35 h, prorata du contrat) : elle s'ajoute à la quote-part par journée.
    heures_hs_perdues = round(heures_hs_perdues + heures_hs_structurelles_perdues, 2)
    if heures_hs_perdues > 0 and heures_sup_structurelles_mensuelles > 0:
        if heures_hs_perdues > 0:
            taux_hs_retenue = taux_horaire_majore * coef_retenue_du_mois
            montant_reduction_hs = round(heures_hs_perdues * taux_hs_retenue, 2)
            retenue_hs_des_arrets = round(heures_hs_des_arrets * taux_hs_retenue, 2)
            heures_arret_d_autres_mois += heures_hs_perdues_reportees
            retenue_arret_d_autres_mois += round(heures_hs_perdues_reportees * taux_hs_retenue, 2)
            # La part des jours reportés ne se ramène pas au salaire du mois.
            montant_absence_pleine_total += montant_reduction_hs - round(
                heures_hs_perdues_reportees * taux_hs_retenue, 2
            )
            # La part d'heures sup des jours repoussés du mois précédent les
            # suit (ligne et alerte des jours non retenus, plus bas).
            retenue_avant_le_mois += round(heures_hs_avant_le_mois * taux_hs_retenue, 2)
            lignes_composants_brut.append(
                {
                    "libelle": "Heures sup. du contrat non faites (absence)",
                    "quantite": heures_hs_perdues,
                    "taux": round(taux_hs_retenue, 4),
                    "gain": None,
                    "perte": montant_reduction_hs,
                    "is_reduction_hs": True,
                }
            )

    # Congé pour événement familial : sa quote-part d'heures sup structurelles
    # est retirée comme pour toute journée d'absence, puis l'ensemble — base et
    # heures sup — est remis par une ligne de maintien. Le calcul de la
    # quote-part est celui des autres absences, appliqué aux seules journées
    # d'événement familial (salarié 068, mars 2026 : 3 jours, 21,00 h de base pour
    # 271,93 € et 2,40 h structurelles pour 38,85 €, maintien de 310,78 €).
    if jours_legaux_evenement_familial > 0:
        if heures_sup_structurelles_mensuelles > 0:
            jours_legaux_mensuels = (
                jours_ouvres_presence
                if facteur_prorata < 1.0
                else heures_mensuelles_legales() / (lc.DUREE_LEGALE_HEBDO / 5)
            )
            heures_hs_evenement_familial = round(
                (
                    heures_sup_structurelles_quote_part
                    if heures_sup_structurelles_quote_part is not None
                    else heures_sup_structurelles_mensuelles
                )
                * jours_legaux_evenement_familial
                / jours_legaux_mensuels,
                2,
            )
            if heures_hs_evenement_familial > 0:
                montant_hs_evenement_familial = round(
                    heures_hs_evenement_familial * taux_horaire_majore, 2
                )
                montant_evenement_familial += montant_hs_evenement_familial
                lignes_composants_brut.append(
                    {
                        "libelle": "Heures sup. du contrat non faites (événement familial)",
                        "quantite": heures_hs_evenement_familial,
                        "taux": round(taux_horaire_majore, 4),
                        "gain": None,
                        "perte": montant_hs_evenement_familial,
                    }
                )
        montant_evenement_familial = round(montant_evenement_familial, 2)
        if montant_evenement_familial > 0:
            lignes_composants_brut.append(
                {
                    "libelle": "Maintien de salaire (événement familial)",
                    "quantite": None,
                    "taux": None,
                    "gain": montant_evenement_familial,
                    "perte": None,
                }
            )

    # Absence couvrant l'INTÉGRALITÉ du mois calendaire (cf. Cegid MBC mai 2026
    # salarié 258/salarié 011 — arrêt maladie/prolongation de rechute, AUCUN jour "travail"
    # planifié nulle part dans le calendrier BRUT du mois, pas seulement "zéro
    # heure travaillée" au sens des accumulateurs ci-dessus qui sont TOUJOURS à
    # 0 pour un salarié "heures", cf. docstring). La retenue jour-ouvré-par-
    # jour-ouvré ne déduit pas les jours fériés/repos compris dans la période
    # (ils ne sont ni travaillés ni "absents" au sens du calendrier), mais
    # Cegid déduit alors l'intégralité du salaire mensualisé. Gaté strictement
    # sur `nb_jours_travail_planifies == 0` (calendrier brut fourni par
    # l'appelant, cf. payslip_run_heures.py) : ne peut PAS se déclencher pour
    # un salarié qui a ne serait-ce qu'un seul jour "travail" planifié dans le
    # mois, quel que soit l'état du pointage. Ni pour un mois dont un férié payé
    # tombe hors de toute absence (`mois_entierement_absent`, plus haut) : la
    # retenue y reste celle des jours d'absence, jamais plus que le salaire.
    #: Salaire du mois retenu en entier : la prime d'ancienneté le suit (`TempsDuMois`).
    salaire_retenu_en_entier = False
    # Jours repoussés du mois précédent par la fenêtre des variables : quand ce
    # mois-là a été payé (au moins un jour travaillé ou payé au planning) et que
    # son bulletin Martine s'arrêtait avant eux, il ne les a pas retenus ; ils se
    # retiennent ici, sur ce qui reste du salaire, et ce qui ne tient pas est
    # rendu et signalé. Quand il était
    # lui-même entièrement absent, sa retenue du mois entier les couvrait déjà :
    # les compter ici avec le mois est juste (aucune ligne, aucune alerte).
    separer_les_jours_repousses = retenue_avant_le_mois > 0.01 and _jours_repousses_non_retenus(
        getattr(contexte, "bulletin_precedent", None),
        jours_avant_le_mois,
        jours_prevus,
        date_debut_periode,
    )
    retenue_du_mois = montant_absence_pleine_total - (
        retenue_avant_le_mois if separer_les_jours_repousses else 0.0
    )
    if nb_jours_travail_planifies == 0 and retenue_du_mois > 0:
        salaire_retenu_en_entier = mois_entierement_absent
        retenue_du_mois_finale = retenue_du_mois
        complement_absence_pleine = round(montant_base_mensualise - retenue_du_mois, 2)
        if complement_absence_pleine > 0.01 and mois_entierement_absent:
            lignes_composants_brut.append(
                {
                    "libelle": "Complément retenue absence intégrale du mois "
                    "(jours fériés/repos inclus)",
                    "quantite": None,
                    "taux": None,
                    "gain": None,
                    "perte": complement_absence_pleine,
                }
            )
            retenue_du_mois_finale = montant_base_mensualise
        elif complement_absence_pleine < -0.01:
            # Mois de plus de 21,67 jours ouvrés : la retenue jour par jour
            # (22 × 7,8 h pour un 39 h) dépasse le salaire mensualisé. Comme
            # Quadra (« Absence maladie 010726-310726 » = salaire de base en
            # juillet 2026, 22 jours ouvrés), la retenue s'arrête au salaire.
            lignes_composants_brut.append(
                {
                    "libelle": "Retenue absence intégrale du mois limitée au salaire mensuel",
                    "quantite": None,
                    "taux": None,
                    "gain": -complement_absence_pleine,
                    "perte": None,
                }
            )
            retenue_du_mois_finale = montant_base_mensualise
        if separer_les_jours_repousses:
            reste_du_salaire = max(0.0, montant_base_mensualise - retenue_du_mois_finale)
            non_retenu = round(retenue_avant_le_mois - min(retenue_avant_le_mois, reste_du_salaire), 2)
            if non_retenu > 0.01:
                _rendre_les_jours_repousses(
                    contexte, lignes_composants_brut, sorted(jours_avant_le_mois), non_retenu
                )

    # Saisie manuelle (monthly_inputs) : HS conjoncturelles déclarées sans badgeage.
    declared_conj = float(contexte.heures_sup_du_mois or 0)
    declared_conj_50 = float(contexte.heures_sup_du_mois_50 or 0)
    if contexte.heures_sup_declaration_bulletin:
        # Déclarées depuis le bulletin : elles font foi, même nulles, même quand
        # leur total égale celui du planning (audit du 28/09). Le bulletin garde
        # la trace de ce que le planning donnait.
        contexte.heures_sup_declarees = {
            "hs25": round(declared_conj, 2),
            "hs50": round(declared_conj_50, 2),
            "planning": round(heures_travail_hs25_total + heures_travail_hs50_total, 2),
        }
        heures_travail_hs25_total = round(declared_conj, 2)
        heures_travail_hs50_total = round(declared_conj_50, 2)
    elif declared_conj > 0 or declared_conj_50 > 0:
        calendar_conj = heures_travail_hs25_total + heures_travail_hs50_total
        if abs((declared_conj + declared_conj_50) - calendar_conj) > 0.001:
            heures_travail_hs25_total = round(declared_conj, 2)
            heures_travail_hs50_total = round(declared_conj_50, 2)

    # 4. Ajout des lignes de GAIN pour les heures travaillées (après accumulation)
    # if heures_travail_base_total > 0:
    #     lignes_composants_brut.append({"libelle": "Heures normales travaillées", "quantite": round(heures_travail_base_total, 2), "taux": round(taux_horaire_de_base, 4), "gain": round(heures_travail_base_total * taux_horaire_de_base, 2), "perte": None})
    if heures_travail_hs25_total > 0:
        gain = round(heures_travail_hs25_total * taux_hs25, 2)
        lignes_composants_brut.append(
            {
                "libelle": f"Heures suppl. majorées à {majoration_hs25 * 100:.0f}%",
                "quantite": round(heures_travail_hs25_total, 2),
                "taux": round(taux_hs25, 4),
                "gain": gain,
                "perte": None,
            }
        )
    if heures_travail_hs50_total > 0:
        gain = round(heures_travail_hs50_total * taux_hs50, 2)
        lignes_composants_brut.append(
            {
                "libelle": f"Heures suppl. majorées à {majoration_hs50 * 100:.0f}%",
                "quantite": round(heures_travail_hs50_total, 2),
                "taux": round(taux_hs50, 4),
                "gain": gain,
                "perte": None,
            }
        )
    # Heures complémentaires déclarées depuis le bulletin (page client du
    # 10/11) : comme les heures sup déclarées, elles font foi, même nulles, et
    # le bulletin garde ce que le planning donnait.
    hc_declarees = heures_complementaires_declarees(contexte.saisie_du_mois)
    if hc_declarees is not None:
        contexte.heures_complementaires_declarees = {
            "hc1": hc_declarees[0],
            "hc2": hc_declarees[1],
            "planning": round(heures_travail_hc1_total + heures_travail_hc2_total, 2),
        }
        heures_travail_hc1_total, heures_travail_hc2_total = hc_declarees
    else:
        # Temps partiel au compteur de modulation : celles que le compteur paie
        # (ses heures ont quitté le calendrier de la période).
        hc_du_compteur = complementaires_du_compteur(contexte.saisie_du_mois)
        if hc_du_compteur is not None:
            heures_travail_hc1_total = hc_du_compteur["hc1"]
            heures_travail_hc2_total = hc_du_compteur["hc2"]

    # Heures complémentaires (temps partiel) : rémunération majorée (10 % puis
    # 25 %, BOSS § 290). Réduction salariale et exonération d'impôt comme les
    # heures sup (plus bas), sans déduction forfaitaire patronale.
    if heures_travail_hc1_total > 0:
        gain = round(heures_travail_hc1_total * taux_hc1, 2)
        lignes_composants_brut.append(
            {
                "libelle": f"Heures complémentaires majorées à {majoration_hc1 * 100:.0f}%",
                "quantite": round(heures_travail_hc1_total, 2),
                "taux": round(taux_hc1, 4),
                "gain": gain,
                "perte": None,
            }
        )
    if heures_travail_hc2_total > 0:
        gain = round(heures_travail_hc2_total * taux_hc2, 2)
        lignes_composants_brut.append(
            {
                "libelle": f"Heures complémentaires majorées à {majoration_hc2 * 100:.0f}%",
                "quantite": round(heures_travail_hc2_total, 2),
                "taux": round(taux_hc2, 4),
                "gain": gain,
                "perte": None,
            }
        )

    # Heures d'un autre mois régularisées sur ce bulletin : une ligne à elles, en
    # plus des heures du planning, au taux de majoration de la société.
    lignes_regul_heures = lignes_de_regularisation_heures(
        contexte.saisie_du_mois.get(CLE_REGULARISATIONS_HEURES),
        taux_horaire_de_base,
        {
            "hs1": majoration_hs25,
            "hs2": majoration_hs50,
            "hc1": majoration_hc1,
            "hc2": majoration_hc2,
        },
        taux_majore,
    )
    lignes_composants_brut.extend(lignes_regul_heures)
    effet_regul_heures = effet_des_regularisations_heures(lignes_regul_heures)

    # 5. Calcul final des congés (somme des quotités : une demi-journée = 0,5)
    if jours_conges_dans_periode:
        nombre_jours_conges = sum(
            _jours_evenement_conges(ev) for ev in jours_conges_dans_periode
        )
        resultat_conges = calculer_indemnite_conges(
            contexte, nombre_jours_conges, taux_horaire_de_base
        )
        dates_conges = _libelle_dates_conges(jours_conges_dans_periode)
        libelle_conges = "Absence congés payés " + (
            f"({_format_jours_conges(float(resultat_conges['nombre_jours']))} : {dates_conges})"
            if dates_conges
            else f"({_format_jours_conges(float(resultat_conges['nombre_jours']))})"
        )
        # CP-JOURS (M22, 03/12) : en jours, une seule indemnité, montants inchangés.
        lignes_conges = lignes_conges_en_jours(libelle_conges, resultat_conges)
        # Lu par `heures_de_conges` : l'onglet « Détail » et l'état récapitulatif.
        lignes_conges[0]["heures"] = round(resultat_conges["total_heures_absence"], 2)
        lignes_composants_brut.extend(lignes_conges)

    # 6. Ajout des primes, avantages et calcul des totaux
    # La prime d'ancienneté suit le temps payé du mois (CCN métallurgie, art.
    # 142 ; `temps_travail_mois`) : ce que la boucle ci-dessus a retenu, les
    # heures chômées d'activité partielle saisies, les heures sup payées.
    reference_prime = reference_heures_du_contrat(duree_contrat_hebdo)
    if retenue_entree_sortie_heures is not None:
        hors_contrat_prime = float(retenue_entree_sortie_heures)
    elif heures_prevues_mois_partiel is not None:
        # Mois d'entrée ou de sortie payé sur l'horaire des jours sous contrat :
        # la prime suit les mêmes heures que le salaire.
        hors_contrat_prime = max(reference_prime - heures_prevues_mois_partiel, 0.0)
    else:
        hors_contrat_prime = reference_prime * (1.0 - facteur_prorata)
    ligne_prime_anciennete = _calculer_prime_anciennete(
        contexte,
        date_debut_periode=date_debut_periode,
        date_fin_periode=date_fin_periode,
        jours_maintien=jours_maintien,
        temps_du_mois=TempsDuMois(
            unite="heures",
            reference=reference_prime,
            absences_non_payees=heures_absences_non_payees_prime,
            activite_partielle=heures_chomees_des_saisies(primes_saisies),
            hors_contrat=hors_contrat_prime,
            # Une journée d'arrêt non maintenue retire la journée du contrat
            # (7,80 h sur 39 h) : la retenue en compte 7 h de base, plus la
            # quote-part des heures sup structurelles retirée à part. Un jour
            # d'arrêt reporté d'un bulletin précédent y entre à sa date : maintenu
            # par son bloc (`jours_maintien`, en dates), il garde la prime que le
            # bulletin d'origine a versée (CCN métallurgie, art. 91.1.3 et 142) ;
            # non maintenu (carence, droits épuisés), il la retire comme un jour
            # d'absence non payé. Jamais comparé au jour du mois qui porte le même
            # numéro (F.M., octobre 2026 : 70 h de septembre comptées non payées).
            jours_arret=tuple(
                (jour, quantite * max(duree_contrat_hebdo, lc.DUREE_LEGALE_HEBDO) / lc.DUREE_LEGALE_HEBDO)
                for jour, _nature, quantite, _regul in jours_d_arret_a_retenir
            ),
            heures_sup_majorees=(
                heures_travail_hs25_total * (1 + majoration_hs25)
                + heures_travail_hs50_total * (1 + majoration_hs50)
            ),
            heures_complementaires=heures_travail_hc1_total + heures_travail_hc2_total,
            quotite=quotite_heures(duree_contrat_hebdo),
            reference_heures_sup=HEURES_MOIS_DUREE_LEGALE,
            # Au-delà de 35 h, les heures sup structurelles portent la prime avec
            # la majoration que le bulletin leur paie (art. 142).
            majoration_contrat=majoration_du_contrat(
                compute_hs_structurelles_mensuelles(duree_contrat_hebdo), majoration_hs25
            ),
            mois_entierement_absent=salaire_retenu_en_entier,
        ),
    )
    # La prime du mois saisie remplace le calcul conventionnel, et le bulletin
    # le dit ; une régularisation s'ajoute au calcul.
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
                        "quantite": prime.get("quantite"),
                        "taux": prime.get("taux"),
                        "gain": prime.get("montant", 0.0),
                        "perte": None,
                    },
                    prime,
                )
            )
    ligne_aen = _construire_ligne_avantages_en_nature(contexte)
    if ligne_aen:
        lignes_composants_brut.append(ligne_aen)
    for ligne_rappel in lignes_rappel_salaire(contexte):
        lignes_composants_brut.append(ligne_rappel)

    # Prime de précarité CDD (dernier mois) — calculée avant le total brut.
    total_gains_inter = sum(
        ligne.get("gain", 0.0) or 0.0
        for ligne in lignes_composants_brut
        if not ligne.get("is_sous_total")
    )
    total_pertes_inter = sum(
        ligne.get("perte", 0.0) or 0.0 for ligne in lignes_composants_brut
    )
    brut_hors_precarite = total_gains_inter - total_pertes_inter
    ligne_precarite = _calculer_prime_precarite_cdd(
        contexte,
        brut_hors_precarite - montant_iccp_saisie(primes_saisies),
        date_debut_periode,
        date_fin_periode,
    )
    montant_indemnite_fin = 0.0
    if ligne_precarite:
        lignes_composants_brut.append(ligne_precarite)
        montant_indemnite_fin = ligne_precarite.get("gain", 0.0) or 0.0

    # Indemnité de fin de mission (intérim), dernier mois — équivalent précarité.
    ligne_ifm = _calculer_ifm_interim(
        contexte, brut_hors_precarite, date_debut_periode, date_fin_periode
    )
    if ligne_ifm:
        lignes_composants_brut.append(ligne_ifm)
        montant_indemnite_fin = ligne_ifm.get("gain", 0.0) or 0.0

    # Une indemnité de congés saisie au mois l'emporte sur le calcul.
    iccp_saisie = iccp_saisie_au_mois(primes_saisies)

    # Indemnité compensatrice de congés payés (1/10e), dernier mois CDD/mission.
    ligne_iccp = None if iccp_saisie else _calculer_iccp_cdd(
        contexte,
        brut_hors_precarite,
        montant_indemnite_fin,
        date_debut_periode,
        date_fin_periode,
        lignes_brut=lignes_composants_brut,
        taux_horaire_base=taux_horaire_de_base,
        majoration_hs25=majoration_hs25,
    )
    if ligne_iccp:
        lignes_composants_brut.append(ligne_iccp)

    # Autres départs : la règle légale par période remplace l'estimation du
    # dossier de départ quand les compteurs sont là.
    iccp_legale_calculee, ligne_iccp_depart = (False, None) if iccp_saisie else _calculer_iccp_depart(
        contexte,
        brut_hors_precarite,
        date_debut_periode,
        date_fin_periode,
        taux_horaire_base=taux_horaire_de_base,
        majoration_hs25=majoration_hs25,
        lignes_brut=lignes_composants_brut,
    )
    if ligne_iccp_depart:
        lignes_composants_brut.append(ligne_iccp_depart)

    # Indemnités du dossier de départ soumises à cotisations (préavis, congés
    # payés) : dans le brut, pas après les cotisations.
    lignes_sortie = lignes_indemnites_sortie_soumises(contexte)
    if iccp_legale_calculee or iccp_saisie:
        lignes_sortie = [l for l in lignes_sortie if l.get("libelle") != LIBELLE_ICCP_DEPART]
    lignes_composants_brut.extend(lignes_sortie)

    # Les heures et montants que le calcul tient à part des lignes suivent les
    # lignes corrigées (spec § 6, quantités) : heures payées, heures sup
    # structurelles, absences non payées, arrêts, heures sup perdues.
    effet = lignes_composants_brut.effet
    heures_base_corrigees = False
    if effet.corrigees:
        heures_base_corrigees = effet.quantite("brut:salaire_base") != 0
        heures_base_remunerees = round(heures_base_remunerees + effet.quantite("brut:salaire_base"), 2)
        heures_sup_structurelles_mensuelles = round(
            heures_sup_structurelles_mensuelles + effet.quantite("brut:hs_structurelles"), 2
        )
        remuneration_hs_structurelles = round(
            remuneration_hs_structurelles + effet.sur_le_brut("brut:hs_structurelles"), 2
        )
        heures_absence_non_payees += effet.quantite(
            "brut:absence_injustifiee", "brut:absence_non_remuneree", "brut:absence_ferie_non_paye"
        )
        heures_arret_deduites += effet.quantite("brut:arret")
        deduction_arret_maladie_total -= effet.sur_le_brut("brut:arret")
        heures_hs_perdues = round(heures_hs_perdues + effet.quantite("brut:reduction_hs_absence"), 2)
        recaler_le_sous_total(lignes_composants_brut)

    # Le calcul du brut total reste inchangé
    total_gains = sum(
        ligne.get("gain", 0.0) or 0.0
        for ligne in lignes_composants_brut
        if not ligne.get("is_sous_total")
    )
    total_pertes = sum(
        ligne.get("perte", 0.0) or 0.0 for ligne in lignes_composants_brut
    )
    total_brut = total_gains - total_pertes

    # Étape 1 : Isoler les gains liés aux HS (structurelles et conjoncturelles)
    # Note: La rémunération des HS structurelles est déjà calculée plus haut.
    remuneration_hs_conjoncturelles = sum(
        ligne.get("gain", 0.0)
        for ligne in lignes_composants_brut
        if ligne.get("libelle", "").startswith("Heures suppl. majorées")
    )

    # Heures complémentaires d'un temps partiel, calculées ou saisies : même
    # réduction de cotisations salariales (CSS art. L241-17, I, 5°) et même
    # exonération d'impôt dans la limite annuelle de 7 500 € (CGI art. 81
    # quater) que les heures sup — BOSS « Exonérations heures supplémentaires
    # et complémentaires » § 110 à 140 et § 290. Elles n'entrent pas dans le
    # nombre d'heures de la déduction forfaitaire patronale, réservée aux heures
    # supplémentaires (Urssaf) : `total_heures_supp` ne les compte pas.
    remuneration_heures_complementaires = sum(
        float(ligne.get("gain") or 0.0)
        for ligne in lignes_composants_brut
        if not ligne.get("is_sous_total") and est_ligne_heures_complementaires(ligne)
    )

    # Étape 2 (NOUVEAU) : Isoler les pertes liées aux HS
    pertes_heures_supp = sum(
        ligne.get("perte", 0.0)
        for ligne in lignes_composants_brut
        if ligne.get("is_reduction_hs")
        or (
            "absence" in ligne.get("libelle", "").lower()
            and (
                "hs25" in ligne.get("libelle", "").lower()
                or "hs50" in ligne.get("libelle", "").lower()
            )
        )
    )

    # Étape 3 : Calculer la rémunération NETTE des heures supplémentaires
    remuneration_hs_totale = (
        remuneration_hs_structurelles
        + remuneration_hs_conjoncturelles
        + remuneration_heures_complementaires
        + effet_regul_heures.gain_heures_sup
        + effet_regul_heures.gain_heures_complementaires
    ) - pertes_heures_supp

    # Le total des heures supp pour la déduction forfaitaire patronale n'est pas impacté par les absences
    heures_sup_conjoncturelles = (
        heures_travail_hs25_total
        + heures_travail_hs50_total
        + effet.quantite("brut:heures_sup")
        + effet_regul_heures.heures_sup
    )
    total_heures_supp_mois = (
        heures_sup_structurelles_mensuelles + heures_sup_conjoncturelles
    ) - heures_absence_hs_total
    if heures_hs_exonerees is not None:
        total_heures_supp_mois = (
            heures_hs_exonerees
            + effet.quantite("brut:heures_sup", "brut:hs_structurelles")
            + effet_regul_heures.heures_sup
        )
    if montant_hs_exonerees is not None:
        remuneration_hs_totale = (
            montant_hs_exonerees
            + effet.sur_le_brut(
                "brut:heures_sup", "brut:hs_structurelles", "brut:heures_complementaires"
            )
            + effet_regul_heures.gain_heures_sup
            + effet_regul_heures.gain_heures_complementaires
        )

    # --- FIN DU BLOC CORRIGÉ ---

    # Heures complémentaires du mois : exposées au calcul des cotisations pour
    # relever le prorata du plafond SS temps partiel (assiette).
    try:
        contexte.heures_complementaires_mois = round(
            heures_travail_hc1_total
            + heures_travail_hc2_total
            + effet.quantite("brut:heures_complementaires")
            + effet_regul_heures.heures_complementaires,
            2,
        )
    except Exception:
        pass

    return {
        # `+ 0.0` : un mois retenu au centime près s'arrondit à -0,0, que le
        # bulletin imprimerait « -0,00 ».
        "salaire_brut_total": round(total_brut, 2) + 0.0,
        "lignes_composants_brut": list(lignes_composants_brut),
        "remuneration_brute_heures_supp": round(remuneration_hs_totale, 2),
        "total_heures_supp": round(total_heures_supp_mois, 2),
        # HS conjoncturelles seules (au-delà de l'horaire contractuel) : utile
        # pour le SMIC de référence de la réduction (heures rémunérées = contrat
        # + conjoncturelles + complémentaires), sans double-compter le structurel.
        "heures_sup_conjoncturelles": round(heures_sup_conjoncturelles, 2),
        # Heures de base effectivement payées — mois plein, ou les seules heures
        # dues sur un mois d'entrée ou de sortie. Le compteur d'heures et le
        # SMIC de référence en partent : salarié 086, embauché le 23/03/2026, a
        # 47,50 h de base et non 151,67 (Quadra imprime 50,50 h de période).
        "heures_base_remunerees": round(heures_base_remunerees, 2),
        "heures_base_corrigees": heures_base_corrigees,
        # Heures à taux normal d'un autre mois payées ici : elles comptent dans le
        # SMIC de référence de la réduction générale.
        "heures_normales_regularisees": effet_regul_heures.heures_normales,
        # Heures retirées de la paie par une absence non rémunérée : à sortir du
        # SMIC de référence de la réduction générale (arrêt maladie exclu).
        "heures_absence_non_payees": round(heures_absence_non_payees, 2),
        # Salaire du mois retenu en entier (aucun jour prévu travaillé) : les heures du
        # contrat que la retenue jour par jour ne couvre pas ne sont pas payées non plus.
        "salaire_retenu_en_entier": bool(salaire_retenu_en_entier),
        # Salaire de la période sous contrat (base et heures sup structurelles, déjà
        # proratisées sur un mois d'entrée ou de sortie, moins la ligne « Absence pour
        # entrée ou sortie » s'il y en a une) et les heures de cette ligne : la référence
        # du SMIC d'un mois retenu en entier (BOSS allègements § 770).
        "salaire_du_mois_sous_contrat": round(
            montant_base_mensualise
            - (
                round(retenue_entree_sortie_heures * taux_horaire_de_base, 2)
                if retenue_entree_sortie_heures is not None
                else 0.0
            ),
            2,
        ),
        "heures_hors_contrat": round(float(retenue_entree_sortie_heures or 0.0), 2),
        # Part « heures sup structurelles » de ces absences, déjà retirée du brut
        # par la ligne « Heures sup. du contrat non faites ». Le compteur d'heures sup
        # imprimé la retranche aussi (salarié 068 16,97 et non 17,33 ; salarié 140
        # 16,20). Ne pas la soustraire une seconde fois du SMIC de référence :
        # `heures_absence_non_payees` la contient déjà.
        "heures_sup_perdues_absence": round(heures_hs_perdues, 2),
        "deduction_arret_maladie": round(deduction_arret_maladie_total, 2),
        # Retenue de la part d'heures sup structurelles des jours d'arrêt (dans la ligne
        # « Heures sup. du contrat non faites ») : `heures_arret_deduites` la compte en heures.
        "retenue_hs_des_arrets": retenue_hs_des_arrets,
        # Dont arrêts d'un autre mois (reportés ou régularisés), base et heures sup.
        "heures_arret_d_autres_mois": round(heures_arret_d_autres_mois, 2),
        "retenue_arret_d_autres_mois": round(retenue_arret_d_autres_mois, 2),
        "heures_arret_deduites": round(heures_arret_deduites, 2),
        "heures_complementaires": round(
            heures_travail_hc1_total
            + heures_travail_hc2_total
            + effet.quantite("brut:heures_complementaires")
            + effet_regul_heures.heures_complementaires,
            2,
        ),
    }
