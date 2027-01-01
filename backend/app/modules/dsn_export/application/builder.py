"""Construction d'une DSN (P26V01, P27V01 selon le mois) depuis société / salariés / bulletins."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import AbstractSet, Any, Dict, List, Optional, Tuple

from app.shared.domain.effectif_seuils import effectif_retenu
from app.modules.dsn_export.domain.changement_convention import (
    bloc_changement_convention,
    idcc_du_mois,
)
from app.modules.dsn_export.domain.changement_nature import (
    bloc_changement_nature,
    contrat_du_mois,
)
from app.modules.dsn_export.domain.changement_pcs import bloc_changement_pcs, pcs_du_mois
from app.modules.dsn_export.domain.changement_temps_travail import (
    blocs_changement_temps_travail,
    temps_du_mois,
)
from app.modules.dsn_export.domain.settings import (
    DsnSettings,
    commune_versement_mobilite,
    identifiant_urssaf,
    normaliser_idcc,
    normaliser_naf,
)
from app.modules.dsn_export.domain.contract_map import (
    anciennete_entreprise,
    debut_du_contrat,
    fin_reprise_du_contrat,
    iso_to_dsn_date,
    map_codification_ue,
    map_contract_nature_to_dsn,
    map_modalite_temps,
    proratisation_du_plafond,
    map_sexe_to_dsn,
    map_statut_categoriel_rc,
    map_statut_to_dsn,
    numero_du_contrat,
    period_bounds,
    period_to_mois_principal,
)
from app.modules.dsn_export.domain.pays_naissance import (
    commune_et_departement,
    naissance_hors_metropole,
)
from app.modules.dsn_export.domain.agregats import (
    CODES_PRIME_PARTAGE_VALEUR,
    bordereau_urssaf,
    montant_retraite_complementaire,
)
from app.modules.dsn_export.domain.cotisation_mapping import (
    CODE_EXONERATION_APPRENTI_PAR_DISPOSITIF,
    build_bases_and_cotisations,
)
from app.modules.dsn_export.domain.deux_contrats import fusionner
from app.modules.dsn_export.domain.rectification import DeclarationRemplacee
from app.modules.dsn_export.domain.societe_de_test import essai_impose
from app.modules.dsn_export.domain.regularisation_pas import (
    avis_versement_dgfip,
    blocs_regularisation_pas,
)
from app.modules.dsn_export.domain.amenagement_temps_travail import bloc_retraite_progressive
from app.modules.dsn_export.domain.norme import (
    NORME_P26,
    norme_de_la_periode,
    porte_la_proratisation_du_plafond,
    porte_les_amenagements,
    porte_les_codes_ape,
)
from app.modules.dsn_export.domain.versements_complementaires import (
    bloc_versement_complementaire,
    cotisations_par_contrat,
    est_fin_de_trimestre,
)
from app.modules.dsn_export.domain.evenements import (
    bloc_fin_contrat,
    blocs_arret,
    blocs_suspension,
    blocs_temps_partiel_therapeutique,
    declaration_activite_partielle,
    date_de_fin,
    date_dsn,
    dsn as en_date_dsn,
    indemnites_de_rupture,
    jours_hors_plafond,
    primes_partage_valeur,
)
from app.modules.dsn_export.domain.remuneration_map import (
    build_remunerations_from_payslip,
    jours_calendaires,
)
from app.modules.dsn_export.domain.writer import ponctuation_de_la_norme
from app.modules.dsn_import.domain.model import (
    AffiliationBlock,
    AmenagementTempsTravailBlock,
    ArretTravailBlock,
    BordereauBlock,
    ContratBlock,
    FinContratBlock,
    PrimeBlock,
    SuspensionContratBlock,
    TempsPartielTherapeutiqueBlock,
    DeclarationBlock,
    DsnFile,
    EtablissementBlock,
    EntrepriseBlock,
    EnvoiBlock,
    IndividuBlock,
    OrganismePscBlock,
    VersementBlock,
    VersementOrganismeBlock,
)
from app.shared.domain.employment_rules import mois_du_contrat_en_cours
from app.shared.dsn_validation import build_siret_from_siren_nic
from app.shared.pas_taux import taux_personnalise_perime, terme_de_deux_mois_au_plus
from app.modules.dsn_export.domain.temps_plein_reconstitue import salarie_cotisant_a_temps_plein
from app.modules.dsn_export.domain.situations_non_gerees import (
    AVERTISSEMENT_EMPLOYEURS_MULTIPLES,
    avertissement_cotisations_hors_bulletin,
    avertissements_du_bulletin,
)
# Parts patronales déclarées en autres éléments de revenu brut (S21.G00.54) :
# 92 la santé, 93 la prévoyance ; même lecture que le montant net social.
from app.modules.payroll.engine.forfait_individuel import jours_du_forfait_de_la_fiche
from app.modules.payroll.engine.legal_constants import PSS_MENSUEL_PAR_ANNEE
from app.modules.payroll.engine.protection_sociale import (
    COTI_PREVOYANCE_RETRAITE_SUP,
    COTI_SANTE,
    famille_protection_sociale as _famille_psc,
    parts_patronales_protection_sociale as _parts_patronales_psc,
)


def _extracteurs_bulletin():
    """Import différé : ``exports.infrastructure`` importe ce module en retour."""
    from app.modules.exports.infrastructure.payslip_accounting_extract import (
        extract_cotisations_from_payslip,
        extract_pas_amount,
    )

    return extract_cotisations_from_payslip, extract_pas_amount


# Version déclarée dans S10.G00.00.003 : celle de notre générateur DSN, à
# incrémenter quand la sortie change de forme.
VERSION_LOGICIEL = "1.0"

# Rubriques que le cabinet déclare à valeur fixe sur la totalité de nos
# fichiers : 1654 contrats, 43 DSN, 7 sociétés, aucune variation. Ce sont les
# valeurs « non concerné » de la norme. Elles restent regroupées ici pour être
# revues d'un coup le jour où le cahier technique les contredit.
CONSTANTES_INDIVIDU = {
    "S21.G00.30.023": "01",
}
CONSTANTES_CONTRAT = {
    "S21.G00.40.016": "99",
    "S21.G00.40.024": "99",
    "S21.G00.40.026": "99",
    "S21.G00.40.036": "01",
    "S21.G00.40.037": "01",
}


class DsnBuildError(ValueError):
    """Donnée obligatoire manquante pour générer la DSN.

    ``refus`` : pour un fichier sans aucun salarié, ce qui a écarté chacun d'eux.
    """

    def __init__(self, message: str, refus: Tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.refus = refus


MESSAGE_TAUX_SANS_IDENTIFIANT = (
    "Taux PAS de type 01 sans identifiant du compte rendu DGFiP (NIR {nir}, saisie manuelle "
    "probable) : déclaré en barème 13 (S21.G00.50.007) ; le prochain taux reçu le remplacera"
)


def taux_pas_sans_identifiant(employee: Dict[str, Any]) -> bool:
    """Le taux du mois est-il de type 01 sans identifiant du CRM connu ?"""
    reprise = _reprise_dsn(employee)
    return str(employee.get("pas_type_taux") or reprise.get("pas_type") or "") == "01" and not (
        employee.get("pas_identifiant_taux") or reprise.get("pas_identifiant")
    )


MESSAGE_URSSAF_MANQUANT = (
    "Identifiant de l'Urssaf destinataire manquant : ni le SIRET de l'Urssaf (14 chiffres) "
    "dans le paramétrage DSN, ni un N° URSSAF à 14 chiffres sur la fiche société. "
    "Sans lui, la DSN ne porte pas le bordereau Urssaf."
)


def _voie_dsn(valeur: str) -> str:
    """Nettoie un libellé de voie pour la DSN.

    La norme refuse la virgule dans les adresses (CSL-11) — l'apostrophe, elle,
    est admise : le cabinet déclare « ZA L'OUSSON NORD » sans encombre. On ne
    corrige que ce qui est interdit, on ne réécrit pas l'adresse.
    """
    texte = ponctuation_de_la_norme(str(valeur or "")).replace(",", " ")
    return " ".join(texte.split())


def _ville_dsn(valeur: str) -> str:
    """Nettoie une localité (S21.G00.30.010, CSL-00).

    La regex de la norme n'y admet ni apostrophe ni trait d'union : le cabinet
    déclare « L ABSIE » et « LE BOURGET DU LAC ». On remplace l'interdit par
    une espace, rien d'autre. L'apostrophe et le tiret d'un texte collé se
    remettent droits d'abord : sinon le nettoyage ne les voit pas.
    """
    texte = re.sub(r"[',/-]|\.{2,}", " ", ponctuation_de_la_norme(str(valeur or "")))
    return " ".join(texte.split())


def _texte_dsn(valeur: str) -> str:
    """Nettoie un texte libre soumis à CSL-11 (30.007, 30.016…).

    Apostrophe, espace, trait d'union et point n'y sont admis qu'« à bon
    escient » : jamais accolés à un autre séparateur, ni en bord de champ.
    Vu chez le cabinet : virgule et barre oblique retirées, « SAINT PAUL -
    REUNION » resserré en « SAINT PAUL REUNION ». On ne corrige que l'interdit.
    """
    texte = re.sub(r"[,/]|\.{2,}", " ", ponctuation_de_la_norme(str(valeur or "")))
    texte = re.sub(r"\s+-\s+", " ", texte)
    return " ".join(texte.split()).strip(" .'-")


def _addr(obj: Any) -> Dict[str, str]:
    if not isinstance(obj, dict):
        return {"rue": "", "code_postal": "", "ville": ""}
    return {
        "rue": _voie_dsn(obj.get("rue") or obj.get("street") or ""),
        "code_postal": str(obj.get("code_postal") or obj.get("postal_code") or ""),
        "ville": _ville_dsn(obj.get("ville") or obj.get("city") or ""),
    }


def _siren_nic(siret: str) -> Tuple[str, str]:
    clean = (siret or "").replace(" ", "")
    if len(clean) >= 14:
        return clean[:9], clean[9:14]
    if len(clean) == 9:
        return clean, "00000"
    return clean[:9], (clean[9:] or "00000").zfill(5)[:5]


def _montant_signe(montant: float) -> str:
    """Un montant au format signé du CT (`-?…`), sans « -0.00 »."""
    arrondi = round(float(montant or 0), 2)
    return f"{arrondi:.2f}" if arrondi != 0 else "0.00"


def _montant_positif(montant: float) -> str:
    """Un montant au format non signé du CT (`[0]*…`) : un négatif vaut 0.00."""
    return _montant_signe(max(0.0, round(float(montant or 0), 2)))


def _jours_d_arret_reportes(payslip_data: Dict[str, Any]) -> List[date]:
    """Les jours d'arrêt d'avant le mois que le bulletin reprend (sa trace)."""
    from app.modules.payroll.application.arrets_reportes import (
        jours_reportes_par_le_bulletin,
    )

    return sorted(jours_reportes_par_le_bulletin(payslip_data))


def _net_imposable(payslip_data: Dict[str, Any]) -> float:
    synthese = payslip_data.get("synthese_net")
    if isinstance(synthese, dict):
        return float(synthese.get("net_imposable") or 0)
    return float(payslip_data.get("net_imposable") or 0)


def _net_a_payer(payslip_data: Dict[str, Any]) -> float:
    """Net versé DSN (S21.G00.50.004).

    Si le bulletin stocke un solde après acomptes (net racine << net imposable),
    on réintègre les acomptes. Sinon on garde le net racine tel quel.
    """
    synthese = payslip_data.get("synthese_net")
    acompte = 0.0
    pas = 0.0
    if isinstance(synthese, dict):
        acompte = float(synthese.get("acompte_verse") or 0)
        pas_obj = synthese.get("impot_prelevement_a_la_source")
        if isinstance(pas_obj, dict):
            pas = float(pas_obj.get("montant") or 0)

    net_imp = _net_imposable(payslip_data)
    top = payslip_data.get("net_a_payer")
    top_val = None
    if top is not None and top != "":
        try:
            top_val = float(top)
        except (TypeError, ValueError):
            top_val = None

    if top_val is not None:
        if acompte > 0 and net_imp > 100 and top_val < 0.5 * net_imp:
            return round(top_val + acompte, 2)
        return top_val

    if isinstance(synthese, dict):
        for key in ("net_a_payer", "net_verse"):
            if synthese.get(key) is not None:
                try:
                    return float(synthese[key])
                except (TypeError, ValueError):
                    pass
        for key in ("montant_net_social", "net_social_avant_impot"):
            if synthese.get(key) is not None:
                try:
                    val = float(synthese[key])
                    if key == "montant_net_social":
                        val -= pas
                    return round(val, 2)
                except (TypeError, ValueError):
                    pass
    return 0.0


def _arrondi(valeur: float) -> float:
    from decimal import ROUND_HALF_UP, Decimal

    return float(Decimal(str(round(valeur, 6))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _epargne_salariale(payslip_data: Dict[str, Any], period: str) -> List[Tuple[str, float, int]]:
    """(type 54, montant, exercice) de la participation et de l'intéressement versés.

    11 participation, 12 intéressement, sur leur montant brut ; 37 la part
    versée directement par l'employeur (hors part placée). L'exercice est
    celui du libellé (« Participation 2025 »), à défaut l'année précédente.
    Un acompte déjà versé ne réduit pas le montant déclaré (ancien
    logiciel, mai 2026).
    """
    annee_precedente = int(period[:4]) - 1
    elements: List[Tuple[str, float, float, str]] = []
    for ligne in payslip_data.get("participations") or []:
        if isinstance(ligne, dict) and float(ligne.get("brut") or 0) > 0:
            elements.append(
                (
                    str(ligne.get("libelle") or ""),
                    float(ligne["brut"]),
                    float(ligne.get("part_pee") or 0),
                    "participations",
                )
            )
    if not elements:
        for ligne in payslip_data.get("primes_non_soumises") or []:
            if not isinstance(ligne, dict):
                continue
            libelle = str(ligne.get("libelle") or "")
            texte = libelle.lower().strip()
            if not (texte.startswith("participation") or texte.startswith("intéressement") or texte.startswith("interessement")):
                continue
            montant = float(ligne.get("montant") or 0)
            if montant > 0:
                elements.append((libelle, montant, 0.0, "primes"))
    cumuls: Dict[Tuple[str, int], float] = {}
    for libelle, brut, place, _ in elements:
        texte = libelle.lower()
        type_54 = "12" if "intéressement" in texte or "interessement" in texte else "11"
        annee = re.search(r"\b(20\d{2})\b", libelle)
        exercice = int(annee.group(1)) if annee else annee_precedente
        cumuls[(type_54, exercice)] = cumuls.get((type_54, exercice), 0.0) + brut
        if brut - place > 0:
            cumuls[("37", exercice)] = cumuls.get(("37", exercice), 0.0) + brut - place
    return [(t, round(m, 2), e) for (t, e), m in sorted(cumuls.items())]


def _net_verse(net_fiscal: float, lignes: List[Dict[str, Any]]) -> float:
    """Montant net versé (S21.G00.50.004), formule du CT 2026.

    RNF - fraction de CSG non déductible (2,40 %) - CRDS (0,50 %) - part
    patronale « frais de santé » réintégrée dans la base fiscale. Ni le
    prélèvement à la source, ni les heures sup exonérées (hors RNF), ni les
    remboursements de frais, acomptes, prêts ou saisies n'y entrent : ce n'est
    pas le net à payer. Les deux fractions s'appliquent à l'assiette de chaque
    ligne non déductible (2,90 % comme 9,70 %), chacune arrondie : c'est le
    calcul de l'ancien logiciel, au centime sur 146 salariés-mois de 2026.
    """
    non_deductible = 0.0
    for ligne in lignes:
        coti_id = str(ligne.get("coti_id") or "")
        libelle = str(ligne.get("libelle") or "").lower()
        base = float(ligne.get("base") or 0)
        if coti_id == "crds":
            non_deductible += float(ligne.get("montant_salarial") or 0)
        elif coti_id == "csg_non_deductible" or (
            not coti_id and "csg" in libelle and "non d" in libelle
        ):
            non_deductible += _arrondi(base * 0.024) + _arrondi(base * 0.005)
    sante, _ = _parts_patronales_psc(lignes)
    return round(net_fiscal - non_deductible - sante, 2)


def _smic_reduction_generale(
    lignes: List[Dict[str, Any]],
    synthese_net: Dict[str, Any],
    payslip_data: Dict[str, Any],
    employee: Dict[str, Any],
) -> Optional[float]:
    """SMIC retenu pour la réduction générale du mois (S21.G00.79 type 01).

    Le moteur le pose sur la ligne de réduction (`smic_reference_mois`). Un
    bulletin calculé avant (septembre 2026) se rattrape par le calcul même du
    moteur : SMIC horaire de référence × heures rémunérées du mois, écart
    entre le cumul du bulletin et celui du bulletin précédent de l'année
    (`smic_horaire_reduction`, `heures_cumulees_avant`, posés par l'export).

    Le SMIC d'une DSN du cabinet (reprise) n'est jamais réutilisé : il ne vaut
    que pour son mois, et une valeur périmée passerait sans refus.

    Le calcul ne rend jamais un négatif (R-459) : celui du cabinet vient d'un
    cumul corrigé (DSN Quadra 2026 : 11 cas), celui d'un écart de cumuls
    d'heures vient d'un cumul reparti de zéro (apprenti de Comitech, -1 736,89).
    Pas de valeur : l'alerte de composant manquant se déclenche.
    """
    for ligne in lignes:
        if str(ligne.get("coti_id") or "") == "reduction_generale" and ligne.get(
            "smic_reference_mois"
        ) is not None:
            # Zéro est une vraie valeur : un mois sans heure payée.
            if float(ligne["smic_reference_mois"]) >= 0:
                return float(ligne["smic_reference_mois"])
    valeur = synthese_net.get("montant_smic_reduction_generale")
    if valeur:
        return float(valeur)
    horaire = employee.get("smic_horaire_reduction")
    cumul = ((payslip_data.get("cumuls") or {}).get("cumuls") or {}).get("heures_remunerees")
    if horaire in (None, "") or cumul in (None, ""):
        return None
    heures_du_mois = round(float(cumul) - float(employee.get("heures_cumulees_avant") or 0), 2)
    if heures_du_mois < 0:
        return None
    return round(float(horaire) * heures_du_mois, 2)


def heures_cumulees_avant(
    bulletins: List[Dict[str, Any]], annee: int, mois: int, employee: Dict[str, Any]
) -> float:
    """Heures rémunérées cumulées au dernier bulletin de l'année avant ``mois``.

    ``bulletins`` : les bulletins de l'année du salarié (`month`, `cumuls`).
    Seuls comptent ceux du contrat en cours : le moteur repart de zéro au
    premier mois d'un nouveau contrat. Aucun bulletin antérieur : zéro.
    """
    anterieurs = [
        b
        for b in bulletins
        if int(b.get("month") or 0) < mois
        and mois_du_contrat_en_cours(employee, annee, int(b.get("month") or 0))
    ]
    if not anterieurs:
        return 0.0
    dernier = max(anterieurs, key=lambda b: int(b.get("month") or 0))
    cumuls = ((dernier.get("cumuls") or {}).get("cumuls") or {})
    return float(cumuls.get("heures_remunerees") or 0.0)


def _jours_plafond(
    payslip_data: Dict[str, Any],
    period: str,
    period_start: str,
    period_end: str,
    absences: List[Dict[str, Any]],
) -> int:
    """Jours calendaires retenus pour le plafond (S21.G00.53 unité 40).

    Ceux de la paie d'abord : elle proratise le plafond au jour près (entrée,
    sortie, arrêt, absence non rémunérée) et garde le plafond retenu ; le ratio
    au plafond plein, rapporté aux jours du mois, les redonne. À défaut, la
    période d'emploi moins les arrêts et les absences non rémunérées.
    """
    import calendar

    year, month = (int(x) for x in period.split("-")[:2])
    nb_jours = calendar.monthrange(year, month)[1]
    parametres = payslip_data.get("parametres") or {}
    pss = parametres.get("pss_mensuel") if isinstance(parametres, dict) else None
    plein = (
        parametres.get("pss_mensuel_plein") if isinstance(parametres, dict) else None
    ) or PSS_MENSUEL_PAR_ANNEE.get(year)  # bulletins d'avant le 04/10/2026
    if pss not in (None, "") and plein:
        return int(round(float(pss) / float(plein) * nb_jours))
    jours = jours_calendaires(period_start, period_end)
    debut, fin = date_dsn(period_start), date_dsn(period_end)
    if debut and fin:
        jours -= jours_hors_plafond(absences, payslip_data, debut, fin)
    return max(0, jours)


def _cdd_court_ou_imprecis(nature: str, employee: Dict[str, Any]) -> bool:
    """CDD dont le terme initial n'excède pas deux mois, ou à terme imprécis."""
    from datetime import date as _date

    if nature != "02":
        return False
    try:
        debut = _date.fromisoformat(debut_du_contrat(employee))
    except ValueError:
        return False
    fin_texte = str(employee.get("contract_end_date") or "")[:10]
    if not fin_texte:
        return True
    try:
        fin = _date.fromisoformat(fin_texte)
    except ValueError:
        return False
    return terme_de_deux_mois_au_plus(debut, fin)


def _jours_chomes_du_contrat(
    employee: Dict[str, Any], debut_mois: Optional[date], fin_mois: Optional[date]
) -> List[Tuple[date, float]]:
    """(date, heures) des jours d'activité partielle posés au calendrier que
    le bulletin paie (`activite_partielle_dsn`, joint par le chargeur), jusqu'au
    dernier jour du contrat s'il tombe dans le mois (65.002 CCH-13)."""
    fin_contrat = date_de_fin(employee, debut_mois, fin_mois) if debut_mois and fin_mois else None
    jours: List[Tuple[date, float]] = []
    for entree in employee.get("activite_partielle_dsn") or []:
        if not isinstance(entree, dict):
            continue
        try:
            jour = date.fromisoformat(str(entree.get("date") or "")[:10])
        except ValueError:
            continue
        if fin_contrat is None or jour <= fin_contrat:
            jours.append((jour, float(entree.get("heures") or 0)))
    return jours


def _jours_forfait(
    payslip_data: Dict[str, Any],
    period_start: str,
    period_end: str,
    absences: List[Dict[str, Any]],
) -> float:
    """Jours travaillés d'un forfait jours (53 type 01, en jours).

    Ceux de la paie quand le bulletin les porte ; sinon les jours ouvrés de la
    période, hors fériés, moins les jours d'arrêt ou d'absence non rémunérée —
    22 en juin 2026, comme l'ancien logiciel.
    """
    from datetime import timedelta

    from app.modules.absences.domain.rtt_forfait import french_public_holiday_dates
    from app.modules.dsn_export.domain.evenements import (
        MOTIFS_SUSPENSION_NON_REMUNEREE,
        periodes_d_arret,
        suspensions_du_bulletin,
    )

    stocke = payslip_data.get("nombre_jours_travailles")
    if stocke not in (None, ""):
        return float(stocke)
    debut, fin = date_dsn(period_start), date_dsn(period_end)
    if not debut or not fin:
        return 0.0
    feries = set(french_public_holiday_dates(debut.year))
    absents = set()
    for periode in periodes_d_arret(absences):
        jour = periode.debut
        while jour <= periode.fin:
            absents.add(jour)
            jour += timedelta(days=1)
    for motif, debut_s, fin_s in suspensions_du_bulletin(payslip_data):
        if motif in MOTIFS_SUSPENSION_NON_REMUNEREE:
            jour = debut_s
            while jour <= fin_s:
                absents.add(jour)
                jour += timedelta(days=1)
    jours = 0
    jour = debut
    while jour <= fin:
        if jour.weekday() < 5 and jour not in feries and jour not in absents:
            jours += 1
        jour += timedelta(days=1)
    return float(jours)


def taux_pas_du_mois(lignes: List[Dict[str, Any]], periode: str) -> Dict[str, str]:
    """Type et identifiant du taux PAS en vigueur pour le mois déclaré.

    `employee_pas_rates` garde chaque taux reçu (CRM de la DGFiP, ou repris
    des DSN de l'ancien logiciel) daté de sa période : on retient le dernier
    reçu au plus tard le mois déclaré. Un taux « 01 - transmis par la DGFiP »
    exige son identifiant (50.008, CCH-11) ; un barème n'en a pas. Sa période
    suit : elle dit s'il était périmé pour un bulletin qui ne le dit pas.
    """
    retenus = [
        l
        for l in lignes
        if isinstance(l, dict) and str(l.get("periode") or "") <= periode and l.get("type_taux")
    ]
    if not retenus:
        return {}
    dernier = max(retenus, key=lambda l: str(l.get("periode") or ""))
    resultat = {"pas_type_taux": str(dernier["type_taux"])}
    if dernier.get("periode"):
        resultat["pas_periode_taux"] = str(dernier["periode"])
    if dernier.get("identifiant_taux"):
        resultat["pas_identifiant_taux"] = str(dernier["identifiant_taux"])
    return resultat


def _defauts_contrat(
    company: Dict[str, Any],
    employees_data: List[Dict[str, Any]],
    settings: Optional[DsnSettings],
    annee: int,
) -> Dict[str, str]:
    """Ce que l'établissement fixe pour tous ses contrats.

    L'IDCC déclaré de l'établissement, son taux AT, et le code risque AT
    quand tous les contrats qui en portent un portent le même — un
    établissement à plusieurs risques ne se devine pas.
    """
    defauts: Dict[str, str] = {}
    idcc = normaliser_idcc((settings.idcc if settings else "") or company.get("idcc") or "")
    if idcc:
        defauts["idcc"] = idcc
    taux_at = company.get("taux_at_mp")
    if taux_at not in (None, ""):
        try:
            defauts["taux_at"] = f"{float(taux_at):.2f}"
        except (TypeError, ValueError):
            pass
    codes = set()
    for row in employees_data:
        employe = (row or {}).get("employee") or row or {}
        classification = employe.get("classification_conventionnelle")
        if isinstance(classification, dict) and classification.get("classification_dsn"):
            codes.add(str(classification["classification_dsn"]))
    if len(codes) == 1:
        defauts["code_risque_at"] = codes.pop()
    # Dispositif de l'apprentissage (40.008) : 64 sous 11 salariés (ou
    # entreprise artisanale), 65 au-delà pour une entreprise non inscrite au
    # répertoire des métiers.
    # L'effectif saisi pour l'année ; sans saisie ni compte, les salariés déclarés.
    effectif = effectif_retenu(company, annee).valeur or len(employees_data)
    defauts["dispositif_apprentissage"] = "65" if effectif >= 11 else "64"
    return defauts


#: Code régime de base (maladie, vieillesse, accident du travail) du régime
#: général : 40.018, 40.020, 40.039.
REGIME_GENERAL = "200"


def _pas_details(payslip_data: Dict[str, Any]) -> Tuple[float, float, Optional[float]]:
    """Retourne (montant, taux, assiette) ; assiette None si la paie ne la dit pas.

    Une assiette à zéro est une vraie valeur : l'apprenti sous le seuil
    d'exonération n'a rien de soumis au PAS (50.013 = 0.00).
    """
    synthese = payslip_data.get("synthese_net")
    if not isinstance(synthese, dict):
        return 0.0, 0.0, None
    pas_obj = synthese.get("impot_prelevement_a_la_source")
    if isinstance(pas_obj, dict):
        assiette = pas_obj.get("base")
        if assiette is None:
            assiette = pas_obj.get("assiette")
        return (
            float(pas_obj.get("montant") or 0),
            float(pas_obj.get("taux") or 0),
            float(assiette) if assiette not in (None, "") else None,
        )
    _, extract_pas_amount = _extracteurs_bulletin()
    montant = extract_pas_amount(synthese)
    return montant, 0.0, _net_imposable(payslip_data)


def _pas_a_la_grille(
    payslip_data: Dict[str, Any], employee: Dict[str, Any], period: str
) -> bool:
    """Le bulletin a-t-il pris la grille par défaut, pas un taux de la DGFiP ?

    Il le dit depuis le 01/01/2027. Un bulletin calculé avant ne dit rien, alors
    que le moteur écartait déjà un taux de plus de deux mois : la période du
    dernier taux reçu répond à sa place, avec la même règle que le moteur.
    """
    synthese = payslip_data.get("synthese_net")
    impot = synthese.get("impot_prelevement_a_la_source") if isinstance(synthese, dict) else None
    if isinstance(impot, dict) and impot.get("grille") is not None:
        return impot["grille"] is True
    return taux_personnalise_perime(
        {"type_taux": employee.get("pas_type_taux"), "periode": employee.get("pas_periode_taux")},
        period,
    )


def _heures_remunerees(payslip_data: Dict[str, Any]) -> float:
    for key in ("heures_remunerees", "heures_travaillees", "heures"):
        if payslip_data.get(key) is not None:
            try:
                return float(payslip_data[key])
            except (TypeError, ValueError):
                pass
    calcul = payslip_data.get("calcul_du_brut")
    if isinstance(calcul, dict):
        for key in ("heures_remunerees", "heures_base", "heures"):
            if calcul.get(key) is not None:
                try:
                    return float(calcul[key])
                except (TypeError, ValueError):
                    pass
    return 151.67


def _classification(employee: Dict[str, Any]) -> Dict[str, Any]:
    """Classification conventionnelle de la fiche, déjà codée pour la DSN."""
    valeur = employee.get("classification_conventionnelle")
    return valeur if isinstance(valeur, dict) else {}


DEPARTEMENTS_METROPOLE = set(f"{n:02d}" for n in range(1, 96)) | {"2A", "2B"}


def _reprise_dsn(employee: Dict[str, Any]) -> Dict[str, Any]:
    """La reprise DSN du salarié : au niveau racine dans les jeux de
    conformité, sous specificites_paie en base réelle (dsn_reprise_loader)."""
    specs = employee.get("specificites_paie") or {}
    if not isinstance(specs, dict):
        specs = {}
    reprise = employee.get("dsn_reprise") or specs.get("dsn_reprise") or {}
    return reprise if isinstance(reprise, dict) else {}


def _naissance(employee: Dict[str, Any], nir: str) -> Tuple[str, str, str, List[str]]:
    """Retourne (lieu, département, pays, avertissements).

    Le cabinet déclare le libellé de commune seul, le département dans sa propre
    rubrique et le pays en code ISO. Notre fiche stocke ``BOURG SAINT MAURICE
    (73)`` : on sépare les deux, et on retombe sur le NIR si le libellé ne porte
    pas le département.
    """
    avertissements: List[str] = []
    libelle, departement = commune_et_departement(employee.get("lieu_naissance") or "")
    if len(nir) >= 7 and (not departement or (departement == "20" and nir[5:7] in ("2A", "2B"))):
        # « 20 » n'est admis que pour les naissances d'avant 1976 : le NIR dit laquelle.
        departement = nir[5:7]
    libelle = _texte_dsn(libelle)
    pays = ""
    reprise = _reprise_dsn(employee)
    if departement in DEPARTEMENTS_METROPOLE:
        pays = "FR"
    elif departement:
        # Né hors de métropole : la fiche ou la reprise des DSN du cabinet d'abord,
        # qui déclare '99' + pays (souvent 'FR') pour l'étranger, '97' + 'FR' pour
        # les DOM, Mayotte comprise. Sans elles (embauché depuis la reprise), le
        # lieu (« (974) », « (988) ») ou le NIR.
        code, deduit = naissance_hors_metropole(departement, nir)
        pays = str(
            employee.get("pays_naissance") or reprise.get("pays_naissance") or deduit
        ).strip().upper()
        if pays:
            departement = str(reprise.get("departement_naissance") or "").strip() or code
        else:
            avertissements.append(
                f"Code pays de naissance inconnu pour le NIR {nir[:13]} "
                f"(né hors de France, département {departement})"
            )
            departement = ""
    return libelle, departement, pays, avertissements


def _sexe_declare(employee: Dict[str, Any], nir: str) -> Tuple[str, List[str]]:
    """Sexe déclaré : le NIR fait foi quand la fiche le contredit.

    Le premier chiffre du NIR porte le sexe et il est contrôlé par la clé ; une
    fiche qui le contredit est une erreur de saisie, pas une source.
    """
    depuis_fiche = map_sexe_to_dsn(employee.get("sexe") or employee.get("gender"))
    if not nir or nir[0] not in ("1", "2"):
        return depuis_fiche, []
    depuis_nir = "01" if nir[0] == "1" else "02"
    if depuis_nir != depuis_fiche:
        return depuis_nir, [
            f"Sexe de la fiche contredit par le NIR {nir[:13]} : "
            f"c'est le NIR qui est déclaré"
        ]
    return depuis_fiche, []


def _is_cadre(employee: Dict[str, Any]) -> bool:
    statut = str(employee.get("statut") or "").lower()
    if "cadre" in statut and "non" not in statut:
        return True
    cat = str(employee.get("statut_categoriel") or employee.get("categorie") or "").lower()
    return "cadre" in cat and "non" not in cat


def build_envoi(
    *,
    dsn_type: str = "dsn_mensuelle_normale",
    essai: bool = False,
    settings: Optional[DsnSettings] = None,
    norme: str = NORME_P26,
) -> EnvoiBlock:
    # S10.G00.00.005 : 01 fichier d'essai, 02 fichier réel. S10.G00.00.007 :
    # point de dépôt, 01 net-entreprises (02 serait la MSA), essai compris.
    # Valeurs de la norme livrée avec DSN-VAL et des fichiers acceptés du
    # cabinet (005 = 02, 007 = 01).
    essai = essai or "test" in (dsn_type or "").lower()
    code_envoi = "01" if essai else "02"
    parametres = settings or DsnSettings()
    rubriques = {
        "S10.G00.00.001": "Martine Paie",
        "S10.G00.00.002": "Martine",
        "S10.G00.00.003": VERSION_LOGICIEL,
        "S10.G00.00.004": "0",
        "S10.G00.00.005": code_envoi,
        "S10.G00.00.006": norme,
        "S10.G00.00.007": "01",
        "S10.G00.00.008": "01",
    }
    # Émetteur du fichier (S10.G00.01) : peut différer de la société déclarée
    # quand une entité du groupe télétransmet pour les autres.
    if parametres.emetteur_siren:
        rubriques.update(
            {
                "S10.G00.01.001": parametres.emetteur_siren,
                "S10.G00.01.002": parametres.emetteur_nic,
                "S10.G00.01.003": parametres.emetteur_raison_sociale,
                "S10.G00.01.004": parametres.emetteur_rue,
                "S10.G00.01.005": parametres.emetteur_code_postal,
                "S10.G00.01.006": parametres.emetteur_ville,
            }
        )
    if parametres.contact_emetteur_nom:
        rubriques.update(
            {
                "S10.G00.02.001": parametres.contact_emetteur_type or "02",
                "S10.G00.02.002": parametres.contact_emetteur_nom,
                "S10.G00.02.004": parametres.contact_emetteur_email,
                "S10.G00.02.005": parametres.contact_emetteur_telephone,
            }
        )
    return EnvoiBlock(
        periode=code_envoi,
        norme=norme,
        type_envoi="01",
        rubriques=rubriques,
    )


def build_declaration(
    period: str,
    *,
    settings: Optional[DsnSettings] = None,
    date_constitution: Optional[str] = None,
    remplace: Optional[DeclarationRemplacee] = None,
) -> DeclarationBlock:
    """``remplace`` : la déclaration qu'un annule et remplace intégral écrase (R-174)."""
    mois = period_to_mois_principal(period)
    parametres = settings or DsnSettings()
    type_declaration = "03" if remplace else "01"
    rubriques = {
        "S20.G00.05.001": "01",
        "S20.G00.05.002": type_declaration,
        "S20.G00.05.003": "11",
        "S20.G00.05.004": str(remplace.ordre_suivant) if remplace else "1",
        "S20.G00.05.005": mois,
        "S20.G00.05.007": date_constitution or date.today().strftime("%d%m%Y"),
        "S20.G00.05.008": "01",
        "S20.G00.05.010": "01",
    }
    # Le bloc contact déclaration se répète par organisme destinataire ; les
    # rubriques répétées sont portées à part, un dict ne les tiendrait pas.
    contacts: List[Dict[str, str]] = []
    for contact in parametres.contacts_declaration:
        contacts.append(
            {
                "S20.G00.07.001": contact.nom,
                "S20.G00.07.002": contact.telephone,
                "S20.G00.07.003": contact.email,
                "S20.G00.07.004": contact.code_destinataire,
            }
        )
    return DeclarationBlock(
        nature="01",
        type_declaration=type_declaration,
        mois_principal=mois,
        rubriques=rubriques,
        contacts=contacts,
    )


def build_entreprise(
    company: Dict[str, Any],
    *,
    settings: Optional[DsnSettings] = None,
    norme: str = NORME_P26,
) -> EntrepriseBlock:
    siret = str(company.get("siret") or "")
    siren, nic = _siren_nic(siret)
    if not siren or len(siren) != 9:
        raise DsnBuildError("SIREN/SIRET société manquant ou invalide")
    parametres = settings or DsnSettings()
    addr = _addr(company.get("address") or company.get("adresse"))
    # Le NAF déclaré prime sur celui de la fiche société : c'est celui que
    # connaît l'URSSAF, et il s'écrit sans séparateur.
    naf = parametres.naf or normaliser_naf(
        str(company.get("code_naf") or company.get("naf") or "")
    )
    avec_codes_ape = porte_les_codes_ape(norme)
    if not naf and avec_codes_ape:
        raise DsnBuildError("Code NAF manquant pour l'établissement")
    rubriques = {
        "S21.G00.06.001": siren,
        "S21.G00.06.002": nic,
        "S21.G00.06.004": addr["rue"],
        "S21.G00.06.005": addr["code_postal"],
        "S21.G00.06.006": addr["ville"],
    }
    if avec_codes_ape:
        rubriques["S21.G00.06.003"] = naf
    if parametres.complement_adresse:
        rubriques["S21.G00.06.007"] = parametres.complement_adresse
    if parametres.commune_implantation:
        rubriques["S21.G00.06.008"] = parametres.commune_implantation
    if parametres.idcc:
        rubriques["S21.G00.06.015"] = parametres.idcc
    return EntrepriseBlock(
        siren=siren,
        nic_siege=nic,
        raison_sociale=str(company.get("name") or company.get("raison_sociale") or ""),
        code_naf=naf,
        adresse_rue=addr["rue"],
        adresse_cp=addr["code_postal"],
        adresse_ville=addr["ville"],
        rubriques=rubriques,
    )


def _rubriques_etablissement(
    nic: str,
    entreprise: EntrepriseBlock,
    addr: Dict[str, str],
    settings: Optional[DsnSettings],
    norme: str = NORME_P26,
) -> Dict[str, str]:
    parametres = settings or DsnSettings()
    rubriques = {
        "S21.G00.11.001": nic,
        "S21.G00.11.003": addr["rue"],
        "S21.G00.11.004": addr["code_postal"],
        "S21.G00.11.005": addr["ville"],
    }
    if porte_les_codes_ape(norme):
        rubriques["S21.G00.11.002"] = entreprise.code_naf
    if parametres.complement_adresse:
        rubriques["S21.G00.11.006"] = parametres.complement_adresse
    if parametres.commune_implantation:
        rubriques["S21.G00.11.007"] = parametres.commune_implantation
    if parametres.idcc:
        rubriques["S21.G00.11.022"] = parametres.idcc
    for code, valeur in sorted((parametres.rubriques_etablissement or {}).items()):
        if valeur:
            rubriques.setdefault(code, valeur)
    return rubriques


def build_etablissement(
    company: Dict[str, Any],
    entreprise: EntrepriseBlock,
    *,
    settings: Optional[DsnSettings] = None,
    norme: str = NORME_P26,
) -> EtablissementBlock:
    siret = str(company.get("siret") or "")
    siren, nic = _siren_nic(siret)
    if len(siret.replace(" ", "")) != 14:
        siret = build_siret_from_siren_nic(siren, nic)
    addr = _addr(company.get("address") or company.get("adresse"))
    etab = EtablissementBlock(
        siret=siret,
        nic=nic,
        raison_sociale=entreprise.raison_sociale,
        code_naf=entreprise.code_naf,
        adresse_rue=addr["rue"],
        adresse_cp=addr["code_postal"],
        adresse_ville=addr["ville"],
        rubriques=_rubriques_etablissement(nic, entreprise, addr, settings, norme),
    )
    # Contrats collectifs (bloc S21.G00.15). Priorité au paramétrage DSN de la
    # société, repris des fiches de paramétrage OC ; l'ancien chemin
    # company.mutuelle_types reste en repli.
    contrats_psc = (settings.organismes_complementaires if settings else None) or [
        mt
        for mt in (company.get("mutuelle_types") or company.get("psc_contracts") or [])
        if isinstance(mt, dict)
    ]
    for idx, mt in enumerate(contrats_psc, start=1):
        if not isinstance(mt, dict):
            continue
        ref = str(mt.get("reference") or mt.get("reference_contrat") or mt.get("code") or "")
        org = str(mt.get("organisme") or mt.get("code_organisme") or "")
        if not ref and not org:
            continue
        deleg = str(mt.get("delegataire") or mt.get("code_delegataire") or "")
        nature = str(mt.get("nature") or "01")
        # L'ordre déclaré dans le paramétrage prime : c'est lui que les blocs 70
        # des salariés référencent, il survit aux réordonnancements de la liste.
        ordre = str(mt.get("ordre") or idx)
        rubriques = {
            "S21.G00.15.001": ref,
            "S21.G00.15.002": org,
            "S21.G00.15.004": nature,
            "S21.G00.15.005": ordre,
        }
        if deleg:
            rubriques["S21.G00.15.003"] = deleg
        etab.organismes_psc.append(
            OrganismePscBlock(
                reference_contrat=ref,
                code_organisme=org,
                code_nature=nature,
                rang=ordre,
                rubriques=rubriques,
            )
        )
    return etab


#: « 61 - Contrat de Professionnalisation » (S21.G00.40.008).
DISPOSITIF_PROFESSIONNALISATION = "61"


def _dispositif_du_contrat(employee: Dict[str, Any], defauts: Dict[str, str]) -> str:
    """Dispositif de politique publique du contrat (S21.G00.40.008)."""
    classification = _classification(employee)
    dispositif = str(
        classification.get("dispositif_politique_publique")
        or employee.get("dispositif_politique")
        or "99"
    )
    apprentissage = dispositif in {"64", "65", "66"} or "apprenti" in str(
        employee.get("contract_type") or ""
    ).lower()
    if dispositif == "99" and apprentissage and defauts.get("dispositif_apprentissage"):
        # Un apprenti déclaré « sans dispositif » perd ses exonérations et
        # son contrat se lit comme un CDD ordinaire.
        dispositif = defauts["dispositif_apprentissage"]
    if dispositif == "99" and "professionnalisation" in str(
        employee.get("contract_type") or ""
    ).lower():
        dispositif = DISPOSITIF_PROFESSIONNALISATION
    return dispositif


def build_individu_from_payroll(
    employee: Dict[str, Any],
    payslip_data: Dict[str, Any],
    *,
    period: str,
    company_siret: str,
    require_cotisation_codes: bool = False,
    default_ops: str = "",
    settings: Optional[DsnSettings] = None,
    defauts_contrat: Optional[Dict[str, str]] = None,
    norme: Optional[str] = None,
) -> Tuple[IndividuBlock, List[str]]:
    """``norme`` : celle du fichier, quand ce n'est pas celle du mois (signalement)."""
    warnings: List[str] = []
    norme = norme or norme_de_la_periode(period)
    defauts = defauts_contrat or {}
    nir = str(employee.get("nir") or "").replace(" ", "").upper()
    if not nir:
        raise DsnBuildError(
            f"NIR manquant pour {employee.get('last_name')} {employee.get('first_name')}"
        )
    # DSN P26 : S21.G00.30.001 = 13 chiffres (sans clé)
    nir_dsn = nir[:13] if len(nir) >= 13 else nir
    addr = _addr(employee.get("adresse") or employee.get("address"))
    period_start, period_end = period_bounds(period)
    try:
        jours_forfait_salarie = jours_du_forfait_de_la_fiche(employee.get("specificites_paie"))
    except ValueError as erreur:
        raise DsnBuildError(f"NIR {nir_dsn} : {erreur}") from erreur
    unite, q_ref, quotite, modalite = map_modalite_temps(
        is_temps_partiel=bool(employee.get("is_temps_partiel")),
        duree_hebdo=(
            float(employee["duree_hebdomadaire"])
            if employee.get("duree_hebdomadaire") is not None
            else None
        ),
        is_forfait_jour=bool(employee.get("is_forfait_jour")),
        quotite_forfait_jours=(settings or DsnSettings()).quotite_forfait_jours,
        jours_forfait_salarie=jours_forfait_salarie,
    )
    # Un mois antérieur au changement de temps de travail se déclare avec les anciennes valeurs.
    unite, q_ref, quotite, modalite = temps_du_mois(
        _classification(employee), period, (unite, q_ref, quotite, modalite)
    )
    nature = map_contract_nature_to_dsn(employee.get("contract_type"))
    # Un mois antérieur au passage en CDI se déclare avec l'ancienne nature.
    nature, _, _ = contrat_du_mois(_classification(employee), period, nature, "", "")
    statut = map_statut_to_dsn(employee.get("statut"), is_cadre=_is_cadre(employee))
    date_debut = iso_to_dsn_date(debut_du_contrat(employee))
    if not date_debut:
        raise DsnBuildError(f"Date d'embauche manquante pour NIR {nir_dsn}")

    # Embauché en cours de mois : les périodes des rémunérations (51.001), des
    # bases assujetties (78.002) et du net social (58.001) démarrent au premier
    # jour du contrat, pas au premier du mois — c'est ce que déclare le cabinet
    # et ce que le validateur attend (CCH-11 sur 51.001, SIG-17 sur 78.003).
    try:
        if datetime.strptime(date_debut, "%d%m%Y") > datetime.strptime(
            period_start, "%d%m%Y"
        ):
            period_start = date_debut
    except ValueError:
        pass
    # Sortie en cours de mois : les périodes s'arrêtent au dernier jour du
    # contrat (CCH-13 sur 51.002). Le versement reste daté de la fin du mois.
    debut_mois = date_dsn(period_bounds(period)[0])
    fin_mois = date_dsn(period_bounds(period)[1])
    date_versement = period_end
    fin_du_contrat = date_de_fin(employee, debut_mois, fin_mois) if debut_mois else None
    if fin_du_contrat and fin_du_contrat < fin_mois:
        period_end = en_date_dsn(fin_du_contrat)

    brut = float(payslip_data.get("salaire_brut") or 0)
    if brut <= 0:
        raise DsnBuildError(f"Brut ≤ 0 pour NIR {nir_dsn}")

    net_fiscal = _net_imposable(payslip_data)
    pas_montant, pas_taux, pas_assiette = _pas_details(payslip_data)

    # Données de reprise DSN : affiliations prévoyance/santé du salarié, type
    # et identifiant du taux PAS, SMIC retenu, naissance hors de France — tout
    # ce qui ne se déduit ni du bulletin ni du contrat. Posées au niveau racine
    # par les jeux de conformité, dans specificites_paie par le loader
    # (scripts/dsn_reprise_loader.py) pour la base réelle.
    specs = employee.get("specificites_paie") or {}
    if not isinstance(specs, dict):
        specs = {}
    reprise = _reprise_dsn(employee)
    affiliations_psc = [
        a
        for a in (
            employee.get("affiliations_psc") or specs.get("affiliations_psc") or []
        )
        if isinstance(a, dict)
    ]

    synthese_net = payslip_data.get("synthese_net") or {}

    extract_cotisations_from_payslip, _ = _extracteurs_bulletin()
    cot_sal, cot_pat, cot_lines, meta = extract_cotisations_from_payslip(payslip_data)
    warnings.extend(meta.get("warnings") or [])
    net_verse = _net_verse(net_fiscal, cot_lines)
    smic_retenu = _smic_reduction_generale(cot_lines, synthese_net, payslip_data, employee)
    if smic_retenu is None and any(
        str(l.get("coti_id") or "") == "reduction_generale" for l in cot_lines
    ):
        warnings.append(
            f"SMIC retenu pour la réduction générale inconnu pour le NIR {nir_dsn} : "
            "composant 79 type 01 absent (CCH-17), bulletin à recalculer"
        )
    if affiliations_psc and employee.get("affiliations_psc_deduites"):
        warnings.append(
            f"Affiliations prévoyance / santé (bloc 70) du NIR {nir_dsn} déduites des "
            "collègues de même statut et même situation face à la mutuelle : "
            "à confirmer auprès de l'organisme"
        )
    if not affiliations_psc and any(
        _famille_psc(l) and (float(l.get("montant_salarial") or 0) or float(l.get("montant_patronal") or 0))
        for l in cot_lines
    ):
        warnings.append(
            f"Cotisations prévoyance / santé sans affiliation (bloc 70) pour le NIR "
            f"{nir_dsn} : base 31 refusée (CCH-11 / CCH-12), affiliations à reprendre"
        )
    dispositif = _dispositif_du_contrat(employee, defauts)
    bases, cotisations, map_warnings = build_bases_and_cotisations(
        cot_lines,
        brut=brut,
        period_start=period_start,
        period_end=period_end,
        require_codes=require_cotisation_codes,
        default_ops=default_ops,
        smic_retenu=smic_retenu,
        affiliation_ids=[
            str(a.get("id_affiliation") or "") for a in affiliations_psc
        ]
        or None,
        code_exoneration_apprenti=CODE_EXONERATION_APPRENTI_PAR_DISPOSITIF.get(dispositif),
        norme=norme,
        periode=period,
    )
    warnings.extend(map_warnings)

    classification = _classification(employee)
    numero = numero_du_contrat(employee)
    # Événements du contrat : arrêts (60), autres suspensions (65), fin (62)
    # et indemnités de rupture (52), qui sortent du salaire brut chômage.
    absences = [a for a in (employee.get("absences_dsn") or []) if isinstance(a, dict)]
    compte = next(
        (
            (str(v.get("iban") or ""), str(v.get("bic") or ""))
            for v in (settings.versements if settings else [])
            if v.get("iban")
        ),
        None,
    )
    subrogation_paie = synthese_net.get("subrogation_active")
    blocs_60 = (
        blocs_arret(
            absences,
            debut_mois,
            fin_mois,
            date_dsn(date_debut),
            compte_employeur=compte,
            subrogation_paie=subrogation_paie if isinstance(subrogation_paie, bool) else None,
            jours_reportes=_jours_d_arret_reportes(payslip_data),
        )
        if debut_mois
        else []
    )
    if any(b.get("S21.G00.60.004") == "01" and "S21.G00.60.007" not in b for b in blocs_60):
        warnings.append(
            f"Arrêt subrogé sans IBAN / BIC de l'employeur pour le NIR {nir_dsn} "
            "(60.007 / 60.008 obligatoires) : paramétrer les versements"
        )
    blocs_65 = blocs_suspension(payslip_data)
    debut_periode, fin_periode = date_dsn(period_start), date_dsn(period_end)
    blocs_66: List[Dict[str, str]] = []
    activite_partielle = None
    if debut_periode and fin_periode:
        blocs_602, activite_partielle, avertissements_ap = declaration_activite_partielle(
            payslip_data,
            debut_periode,
            fin_periode,
            _jours_chomes_du_contrat(employee, debut_mois, fin_mois),
        )
        blocs_65 += blocs_602
        warnings.extend(f"{a} (NIR {nir_dsn})" for a in avertissements_ap)
    if debut_mois:
        blocs_66, perte_introuvable = blocs_temps_partiel_therapeutique(
            absences, payslip_data, debut_mois, fin_mois
        )
        if perte_introuvable:
            warnings.append(
                f"Temps partiel thérapeutique sans ligne de perte au bulletin pour le NIR "
                f"{nir_dsn} : 66.003 déclaré à 0,00"
            )
    dispositif_contrat = str(classification.get("dispositif_politique_publique") or "")
    apprentissage = dispositif_contrat in {"64", "65", "66"} or "apprenti" in str(
        employee.get("contract_type") or ""
    ).lower()
    bloc_62, avertissements_fin = (
        bloc_fin_contrat(employee, debut_mois, fin_mois, apprentissage=apprentissage)
        if debut_mois
        else (None, [])
    )
    warnings.extend(f"NIR {nir_dsn} : {a}" for a in avertissements_fin)
    indemnites = indemnites_de_rupture(payslip_data, sortie=bool(bloc_62))
    indemnites_dans_le_brut = round(sum(m for _, m, dans in indemnites if dans), 2)
    duree_hebdo = employee.get("duree_hebdomadaire")
    heures_contrat_mois = (
        round(float(duree_hebdo) * 52 / 12, 2) if duree_hebdo not in (None, "") else None
    )
    mois_incomplet = period_start != period_bounds(period)[0] or (
        period_end != period_bounds(period)[1]
    )
    mesure_activite = (
        _jours_forfait(payslip_data, period_start, period_end, absences)
        if employee.get("is_forfait_jour")
        else None
    )

    rem_build = build_remunerations_from_payslip(
        payslip_data,
        brut=brut,
        period_start=period_start,
        period_end=period_end,
        period=period,
        contrat_ref=numero,
        jours_plafond=_jours_plafond(
            payslip_data, period, period_start, period_end, absences
        ),
        indemnites_rupture=indemnites_dans_le_brut,
        heures_contrat_mois=heures_contrat_mois,
        mois_incomplet=mois_incomplet,
        mesure_activite=mesure_activite,
        activite_partielle=activite_partielle,
    )

    # Composants de la base 03 : parts patronales santé (04) et retraite
    # supplémentaire (05), après le SMIC de la réduction (01) — ce que déclare
    # l'ancien logiciel sur 146 salariés-mois sur 146.
    sante_pat, _ = _parts_patronales_psc(cot_lines)
    retraite_sup_pat = round(
        sum(
            float(l.get("montant_patronal") or 0)
            for l in cot_lines
            if str(l.get("coti_id") or "") == "retraite_sup"
        ),
        2,
    )
    for base in bases:
        if (base.rubriques or {}).get("S21.G00.78.001") != "03":
            continue
        if (base.rubriques or {}).get("_rattachement"):
            # Base d'un mois passé régularisé : les composants sont ceux du mois déclaré.
            continue
        composants = list(base.rubriques.get("_composants_79") or [])
        for type_79, montant in (("04", sante_pat), ("05", retraite_sup_pat)):
            if montant > 0:
                composants.append({"type": type_79, "montant": f"{montant:.2f}"})
        if composants:
            base.rubriques["_composants_79"] = composants

    # Type et identifiant du taux PAS : « 01 - taux transmis par la DGFiP »
    # exige l'identifiant du compte rendu (50.008) ; sans lui, le type honnête
    # est « 13 - barème ». L'identifiant vient de la reprise des DSN du cabinet
    # aujourd'hui, du CRM via Cegid demain.
    pas_type = str(employee.get("pas_type_taux") or reprise.get("pas_type") or "")
    pas_identifiant = str(
        employee.get("pas_identifiant_taux") or reprise.get("pas_identifiant") or ""
    )
    if not pas_type:
        pas_type = "01" if pas_identifiant else "13"
    if pas_type == "01" and _pas_a_la_grille(payslip_data, employee, period):
        # Dernier taux reçu de plus de deux mois : le bulletin a pris la grille. Le
        # déclarer « transmis par la DGFiP » avec l'ancien identifiant serait faux.
        pas_type, pas_identifiant = "13", ""
    if pas_type == "01" and not pas_identifiant:
        # CCH-11 de 50.008 (CT 2026.1, p. 244) : le type 01 exige l'identifiant du
        # CRM. Une saisie manuelle n'en a pas : barème, comme le cabinet pour ces cas.
        pas_type = "13"
        warnings.append(MESSAGE_TAUX_SANS_IDENTIFIANT.format(nir=nir_dsn))
    if pas_type != "01" and not pas_identifiant and _cdd_court_ou_imprecis(
        nature, employee
    ):
        # CT 50.008 : CDD de deux mois au plus, ou à terme imprécis : « -1 ».
        pas_identifiant = "-1"

    # Net fiscal négatif (fiche DSN-info n° 1810) : 50.002 se déclare signé ;
    # l'assiette (50.013) et le prélèvement (50.009), au format non signé du
    # CT 2026.1, valent alors 0.00 (audit du 03/11/2026, D 4a).
    rubriques_versement = {
        "S21.G00.50.001": date_versement,
        "S21.G00.50.002": _montant_signe(net_fiscal),
        "S21.G00.50.003": "01",
        "S21.G00.50.004": f"{net_verse:.2f}",
        "S21.G00.50.006": f"{pas_taux:.2f}",
        "S21.G00.50.007": pas_type,
        "S21.G00.50.009": _montant_positif(pas_montant),
        "S21.G00.50.013": _montant_positif(net_fiscal if pas_assiette is None else pas_assiette),
        "activites": rem_build.activites,
    }
    if pas_identifiant and (pas_type == "01" or pas_identifiant == "-1"):
        rubriques_versement["S21.G00.50.008"] = pas_identifiant

    # Éléments de revenu calculés en net (bloc 58) : les heures sup exonérées
    # (type 01, loi MUES), puis le montant net social (type 03, obligatoire,
    # CCH-14). La paie calcule les deux.
    blocs_58: List[Dict[str, str]] = []
    hs_exonerees = float(synthese_net.get("montant_net_hs_exonerees") or 0)
    if hs_exonerees > 0:
        blocs_58.append(
            {
                "debut": period_start,
                "fin": period_end,
                "type": "01",
                "montant": f"{hs_exonerees:.2f}",
            }
        )
    montant_net_social = synthese_net.get("montant_net_social")
    if montant_net_social is not None:
        blocs_58.append(
            {
                "debut": period_start,
                "fin": period_end,
                "type": "03",
                "montant": f"{float(montant_net_social):.2f}",
            }
        )
    if blocs_58:
        rubriques_versement["_blocs_58"] = blocs_58

    # Autres éléments de revenu brut (bloc 54) : parts patronales santé (92),
    # prévoyance et retraite supplémentaire (93), datées de la période.
    sante, prevoyance = _parts_patronales_psc(cot_lines)
    # Participation et intéressement versés (11, 12, 37), datés de l'exercice.
    blocs_54 = [
        {
            "type": type_54,
            "montant": f"{montant:.2f}",
            "debut": f"0101{exercice}",
            "fin": f"3112{exercice}",
            "contrat": numero,
        }
        for type_54, montant, exercice in _epargne_salariale(payslip_data, period)
    ]
    blocs_54 += [
        {
            "type": type_54,
            "montant": f"{montant:.2f}",
            "debut": period_start,
            "fin": period_end,
            "contrat": numero,
        }
        for type_54, montant in (("92", sante), ("93", prevoyance))
        if montant > 0
    ]
    if blocs_54:
        rubriques_versement["_blocs_54"] = blocs_54

    # Régularisation de PAS d'un mois passé (bloc 56), sans toucher au mois courant.
    blocs_56, refus_56 = blocs_regularisation_pas(payslip_data.get("regularisations_pas"), period)
    warnings.extend(refus_56)
    if blocs_56:
        rubriques_versement["_blocs_56"] = blocs_56
        warnings.append(avis_versement_dgfip(blocs_56))

    # Indemnités de rupture (bloc 52, codes 001 à 025), rattachées au contrat.
    primes = [
        PrimeBlock(
            code=code,
            montant=montant,
            rubriques={
                "S21.G00.52.001": code,
                "S21.G00.52.002": f"{montant:.2f}",
                "S21.G00.52.006": numero,
            },
        )
        for code, montant, _ in indemnites
    ]
    # Prime de partage de la valeur (52.904 / 905), hors brut.
    primes += [
        PrimeBlock(
            code=code,
            montant=montant,
            rubriques={
                "S21.G00.52.001": code,
                "S21.G00.52.002": f"{montant:.2f}",
                "S21.G00.52.006": numero,
            },
        )
        for code, montant in primes_partage_valeur(payslip_data)
    ]

    versement = VersementBlock(
        date_versement=date_versement,
        net_fiscal=round(net_fiscal, 2),
        net_verse=round(net_verse, 2),
        pas=round(pas_montant, 2),
        pas_taux=round(pas_taux, 2),
        pas_type=pas_type,
        pas_identifiant=pas_identifiant,
        montant_soumis_pas=round(net_fiscal if pas_assiette is None else pas_assiette, 2),
        remunerations=rem_build.remunerations,
        bases_assujetties=bases,
        cotisations_individuelles=cotisations,
        primes=primes,
        rubriques=rubriques_versement,
    )

    # Affiliations prévoyance / santé (bloc S21.G00.70). Source première : la
    # reprise des DSN du cabinet (`affiliations_psc`), qui référence les
    # contrats du bloc 15 par leur ordre (70.013) et porte l'identifiant
    # technique (70.012) que les bases 31 citent en 78.005. À défaut, l'ancien
    # chemin `specificites_paie.mutuelle` reste lu.
    affiliations: List[AffiliationBlock] = []
    for entree in affiliations_psc:
        rubriques_aff = {
            "S21.G00.70.004": str(entree.get("option") or ""),
            "S21.G00.70.005": str(entree.get("population") or ""),
            "S21.G00.70.012": str(entree.get("id_affiliation") or ""),
            "S21.G00.70.013": str(entree.get("id_contrat") or ""),
        }
        affiliations.append(
            AffiliationBlock(
                code_option=rubriques_aff["S21.G00.70.004"],
                code_population=rubriques_aff["S21.G00.70.005"],
                identifiant_affiliation=rubriques_aff["S21.G00.70.012"],
                rubriques={k: v for k, v in rubriques_aff.items() if v},
            )
        )
    if not affiliations and isinstance(specs, dict):
        mutuelle = specs.get("mutuelle") or {}
        if isinstance(mutuelle, dict) and mutuelle.get("adhesion"):
            ref = str(mutuelle.get("reference_contrat") or mutuelle.get("contrat") or "")
            org = str(mutuelle.get("code_organisme") or "")
            affiliations.append(
                AffiliationBlock(
                    reference_contrat=ref,
                    code_organisme=org,
                    code_option=str(mutuelle.get("option") or ""),
                    code_population=str(mutuelle.get("population") or ""),
                    rubriques={
                        "S21.G00.70.001": ref,
                        "S21.G00.70.002": org,
                        "S21.G00.70.004": str(mutuelle.get("option") or ""),
                        "S21.G00.70.005": str(mutuelle.get("population") or ""),
                    },
                )
            )

    pcs = str(classification.get("pcs") or employee.get("pcs") or employee.get("code_pcs") or "")
    # Un mois antérieur au changement de code se déclare avec l'ancien code.
    pcs = pcs_du_mois(classification, pcs, period)
    if not pcs:
        warnings.append(
            f"Code PCS-ESE (S21.G00.40.004) manquant pour le NIR {nir_dsn} : "
            "rubrique obligatoire, fiche à compléter"
        )
    idcc = normaliser_idcc(
        classification.get("idcc") or employee.get("idcc") or defauts.get("idcc") or ""
    )
    # Un mois antérieur au changement de convention se déclare avec l'ancienne.
    idcc = idcc_du_mois(classification, idcc, period)
    if not idcc:
        warnings.append(
            f"Code convention collective (IDCC) manquant pour le NIR {nir_dsn}"
        )
    libelle_emploi = str(
        classification.get("libelle_emploi")
        or employee.get("job_title")
        or employee.get("poste")
        or ""
    )
    statut_dsn = str(classification.get("code_statut_dsn") or statut)
    position = str(classification.get("position") or "")

    rubriques_contrat = {
        "S21.G00.40.001": date_debut,
        "S21.G00.40.002": statut_dsn,
        "S21.G00.40.003": map_statut_categoriel_rc(statut_dsn, fiche_cadre=_is_cadre(employee)),
        "S21.G00.40.004": pcs,
        "S21.G00.40.006": libelle_emploi,
        "S21.G00.40.007": nature,
        "S21.G00.40.008": dispositif,
        "S21.G00.40.009": numero,
        "S21.G00.40.011": unite,
        "S21.G00.40.012": q_ref,
        "S21.G00.40.013": quotite,
        "S21.G00.40.014": modalite,
        "S21.G00.40.019": company_siret.replace(" ", "")[:14],
    }
    temps_plein = salarie_cotisant_a_temps_plein(
        employee.get("specificites_paie"),
        period,
        cot_lines,
        norme=norme,
        unite=unite,
        modalite=modalite,
    )
    if temps_plein.code:
        rubriques_contrat[temps_plein.rubrique] = temps_plein.code
    if temps_plein.avertissement:
        warnings.append(f"NIR {nir_dsn} : {temps_plein.avertissement}")
    # CDD et contrats à terme : la date de fin prévisionnelle est obligatoire
    # (CCH-12), le motif de recours attendu (SIG-11). La date vit déjà sur la
    # fiche ; le motif vient du contrat quand il y est, sinon de la reprise.
    # Celle d'un apprenti, saisie à l'écran dans la reprise, arrive en
    # AAAA-MM-JJ ; celle du cabinet en JJMMAAAA : les deux se convertissent.
    # Une fin reprise antérieure au début décrit un contrat rangé par « Nouveau
    # contrat », pas celui-ci (CCH-11 : la fin ne précède pas le début).
    date_fin_prev = iso_to_dsn_date(
        employee.get("contract_end_date") or employee.get("date_fin_contrat")
    ) or fin_reprise_du_contrat(reprise, date_debut)
    motif_recours = str(
        classification.get("motif_recours")
        or employee.get("motif_recours_cdd")
        or reprise.get("motif_recours")
        or ""
    )
    # Avant un passage en CDI : la fin prévue et le motif du CDD ; un CDI n'en déclare pas.
    _, date_fin_prev, motif_recours = contrat_du_mois(
        classification, period, nature, date_fin_prev, motif_recours
    )
    if date_fin_prev:
        rubriques_contrat["S21.G00.40.010"] = date_fin_prev
    if motif_recours:
        rubriques_contrat["S21.G00.40.021"] = motif_recours
    if idcc:
        rubriques_contrat["S21.G00.40.017"] = idcc
    # Codes régime de base maladie, vieillesse et accident du travail : ceux
    # de la fiche (importés sous « position »), le régime général sinon.
    for rubrique in ("S21.G00.40.018", "S21.G00.40.020", "S21.G00.40.039"):
        rubriques_contrat[rubrique] = position or REGIME_GENERAL
    # Code risque et taux AT : ceux de la fiche, ceux de l'établissement sinon.
    code_risque = str(
        classification.get("classification_dsn") or defauts.get("code_risque_at") or ""
    )
    if code_risque:
        rubriques_contrat["S21.G00.40.040"] = code_risque
    else:
        warnings.append(
            f"Code risque accident du travail (S21.G00.40.040) inconnu pour le NIR "
            f"{nir_dsn} : ni sur la fiche, ni commun à l'établissement"
        )
    # Positionnement dans la convention : niveau DSN de la fiche, à défaut son
    # coefficient (plasturgie : 700, 710, 720… sont les deux à la fois).
    niveau = classification.get("niveau_dsn") or classification.get("coefficient")
    if niveau not in (None, ""):
        rubriques_contrat["S21.G00.40.041"] = str(niveau)
    taux_at = str(classification.get("taux_at_individuel_dsn") or defauts.get("taux_at") or "")
    if taux_at:
        rubriques_contrat["S21.G00.40.043"] = taux_at
    rubriques_contrat.update(CONSTANTES_CONTRAT)

    ctr = ContratBlock(
        nature=nature,
        statut=statut,
        pcs=pcs,
        date_debut=date_debut,
        idcc=idcc,
        modalite_temps=modalite,
        quotite=quotite,
        quotite_reference=q_ref,
        unite_quotite=unite,
        dispositif=dispositif,
        numero_contrat=numero,
        libelle_emploi=libelle_emploi,
        affiliations=affiliations,
        versements=[versement],
        rubriques=rubriques_contrat,
    )
    ctr.arrets = [ArretTravailBlock(rubriques=bloc) for bloc in blocs_60]
    ctr.suspensions = [SuspensionContratBlock(rubriques=bloc) for bloc in blocs_65]
    ctr.temps_partiels_therapeutiques = [
        TempsPartielTherapeutiqueBlock(rubriques=bloc) for bloc in blocs_66
    ]
    if porte_les_amenagements(norme):
        annee, mois = map(int, period.split("-"))
        bloc_75, avertissement_75 = bloc_retraite_progressive(
            employee.get("specificites_paie"),
            annee=annee,
            mois=mois,
            debut_contrat=date_dsn(date_debut),
            fin_contrat=fin_du_contrat,
        )
        if bloc_75:
            ctr.amenagements = [AmenagementTempsTravailBlock(rubriques=bloc_75)]
        if avertissement_75:
            warnings.append(f"NIR {nir_dsn} : {avertissement_75}")
    if bloc_62:
        ctr.fin_contrat = FinContratBlock(rubriques=bloc_62)
    # Régime de retraite complémentaire : RUAA, le régime unifié AGIRC-ARRCO,
    # celui de tout le secteur privé. Le cabinet ne déclare rien d'autre sur les
    # sept sociétés, cadres compris.
    ctr.rubriques["_regime_retraite_complementaire"] = "RUAA"

    # Ancienneté dans l'entreprise depuis la date d'entrée : en mois révolus,
    # ou en jours pour un embauché du mois (zéro mois est refusé, CCH-12).
    anciennete = anciennete_entreprise(date_debut, period_end)
    if anciennete is not None:
        unite_anciennete, valeur_anciennete = anciennete
        ctr.rubriques["_anciennete_entreprise"] = {
            "unite": unite_anciennete,
            "valeur": valeur_anciennete,
            "contrat": numero,
        }

    # BOETH éventuel
    boeth = employee.get("boeth_code") or employee.get("statut_boeth")
    if boeth:
        ctr.rubriques["S21.G00.40.072"] = str(boeth)

    if porte_la_proratisation_du_plafond(norme):
        proratisation = proratisation_du_plafond(
            is_temps_partiel=employee.get("is_temps_partiel"),
            duree_hebdo=employee.get("duree_hebdomadaire"),
            is_forfait_jour=bool(employee.get("is_forfait_jour")),
            jours_forfait_salarie=jours_forfait_salarie,
        )
        if proratisation:
            ctr.rubriques["S21.G00.40.084"] = proratisation

    lieu_naissance, departement_naissance, pays_naissance, avertissements = _naissance(
        employee, nir
    )
    warnings.extend(avertissements)
    sexe, avertissements = _sexe_declare(employee, nir)
    warnings.extend(avertissements)
    nom = str(employee.get("last_name") or "").upper()
    prenom = str(employee.get("first_name") or "").strip()
    matricule = str(
        employee.get("matricule") or employee.get("time_tracking_id") or ""
    )

    rubriques_individu = {
        "S21.G00.30.001": nir_dsn,
        "S21.G00.30.002": nom,
        "S21.G00.30.004": prenom,
        "S21.G00.30.005": sexe,
        "S21.G00.30.006": iso_to_dsn_date(
            employee.get("date_naissance") or employee.get("birth_date")
        ),
        "S21.G00.30.007": lieu_naissance,
        "S21.G00.30.008": addr["rue"],
        "S21.G00.30.009": addr["code_postal"],
        "S21.G00.30.010": addr["ville"],
        "S21.G00.30.013": map_codification_ue(
            employee.get("nationality") or employee.get("nationalite")
        ),
        "S21.G00.30.019": matricule,
    }
    if employee.get("nom_usage"):
        rubriques_individu["S21.G00.30.003"] = str(employee["nom_usage"]).upper()
    # Niveau de diplôme préparé (30.025), exigé avec un dispositif de politique
    # publique alternance (40.008 = 64/65/66). Donnée par salarié, reprise du
    # cabinet à défaut de saisie.
    niveau_diplome = str(
        employee.get("niveau_diplome_prepare")
        or reprise.get("niveau_diplome_prepare")
        or ""
    )
    if niveau_diplome:
        rubriques_individu["S21.G00.30.025"] = niveau_diplome
    elif dispositif in {"64", "65", "66"}:
        warnings.append(
            f"Niveau de diplôme préparé (S21.G00.30.025) manquant pour l'apprenti "
            f"NIR {nir_dsn} : obligatoire en apprentissage, fiche à compléter"
        )
    if departement_naissance:
        rubriques_individu["S21.G00.30.014"] = departement_naissance
    if pays_naissance:
        rubriques_individu["S21.G00.30.015"] = pays_naissance
    complement = (employee.get("adresse") or employee.get("address") or {})
    if isinstance(complement, dict) and complement.get("complement"):
        rubriques_individu["S21.G00.30.016"] = _texte_dsn(complement["complement"])
    rubriques_individu.update(CONSTANTES_INDIVIDU)

    ind = IndividuBlock(
        nom=nom,
        prenom=prenom,
        sexe=sexe,
        nir=nir_dsn,
        matricule=matricule,
        ntt=str(employee.get("ntt") or ""),
        date_naissance=iso_to_dsn_date(employee.get("date_naissance") or employee.get("birth_date")),
        lieu_naissance=lieu_naissance,
        adresse_rue=addr["rue"],
        adresse_cp=addr["code_postal"],
        adresse_ville=addr["ville"],
        contrats=[ctr],
        rubriques=rubriques_individu,
    )
    # Totaux cotisations stockés pour contrôles
    ind.rubriques["_cot_sal"] = f"{cot_sal:.2f}"
    ind.rubriques["_cot_pat"] = f"{cot_pat:.2f}"
    return ind, warnings


def _cotisations_du_salarie(ind: IndividuBlock) -> List[Dict[str, Any]]:
    """Cotisations individuelles d'un salarié, à plat pour les agrégats."""
    lignes: List[Dict[str, Any]] = []
    for contrat in ind.contrats:
        for versement in contrat.versements:
            for cotisation in versement.cotisations_individuelles:
                rubriques = cotisation.rubriques or {}
                lignes.append(
                    {
                        "code": rubriques.get("S21.G00.81.001") or cotisation.code,
                        "base": str(rubriques.get("_base") or "").split("#")[0].split("@")[0],
                        "assiette": float(rubriques.get("S21.G00.81.003") or 0),
                        "montant": float(rubriques.get("S21.G00.81.004") or 0),
                        "taux": float(rubriques.get("S21.G00.81.007") or 0),
                        "ops": rubriques.get("S21.G00.81.002") or "",
                        "apprenti": str(rubriques.get("_apprenti") or ""),
                    }
                )
    return lignes


def _paiements(
    etab: EtablissementBlock,
    period: str,
    ops_urssaf: str,
    parametres: DsnSettings,
    cotisations_complementaires_avant: Optional[Dict[str, Decimal]] = None,
) -> List[str]:
    """Bordereau Urssaf (22 / 23), versements (20) et assujettissements (44).

    Les montants viennent des cotisations individuelles déclarées ; les
    organismes, l'entité d'affectation et les coordonnées bancaires du
    paramétrage repris du cabinet. Un organisme complémentaire (prévoyance,
    santé) est payé au dernier mois du trimestre, pour les cotisations des
    trois mois, ventilées par contrat (blocs 55) : celles des deux mois
    d'avant viennent de l'appelant (`cotisations_complementaires_avant`).
    """
    avertissements: List[str] = []
    debut, fin = period_bounds(period)
    salaries = [_cotisations_du_salarie(ind) for ind in etab.individus]
    urssaf = [[l for l in lignes if ops_urssaf and l["ops"] == ops_urssaf] for lignes in salaries]
    ppv = round(
        sum(
            prime.montant
            for individu in etab.individus
            for contrat in individu.contrats
            for versement in contrat.versements
            for prime in versement.primes
            if prime.code in CODES_PRIME_PARTAGE_VALEUR
        ),
        2,
    )
    commune_vm = commune_versement_mobilite(parametres)
    lignes_23, total_urssaf, inconnus = bordereau_urssaf(
        urssaf, prime_partage_valeur=ppv, commune_vm=commune_vm
    )
    if not commune_vm and any(l["ctp"] == "900" for l in lignes_23):
        avertissements.append(
            "Versement mobilité déclaré au bordereau sans code INSEE de la commune "
            "(S21.G00.23.006) : à reprendre du paramétrage DSN du cabinet"
        )
    for code in inconnus:
        avertissements.append(
            f"Cotisation {code} sans code type de personnel connu : absente du bordereau Urssaf"
        )
    if ops_urssaf and lignes_23:
        etab.bordereaux.append(
            BordereauBlock(
                identifiant=ops_urssaf,
                date_debut=debut,
                date_fin=fin,
                montant=float(total_urssaf),
                rubriques={
                    "S21.G00.22.001": ops_urssaf,
                    "S21.G00.22.003": debut,
                    "S21.G00.22.004": fin,
                    "S21.G00.22.005": f"{total_urssaf:.2f}",
                    "_cotisations_agregees": lignes_23,
                },
            )
        )

    pas = sum(
        float(v.pas or 0)
        for ind in etab.individus
        for contrat in ind.contrats
        for v in contrat.versements
    )
    montants = {
        "DGFIP": float(int(Decimal(str(round(pas, 6))).quantize(Decimal("1"), rounding=ROUND_HALF_UP))),
        ops_urssaf: float(total_urssaf),
    }
    retraite = montant_retraite_complementaire(salaries)
    fin_de_trimestre = est_fin_de_trimestre(period)
    montants_oc: Optional[Dict[str, Decimal]] = None
    if fin_de_trimestre and cotisations_complementaires_avant is not None:
        montants_oc = dict(cotisations_complementaires_avant)
        for ordre, montant in cotisations_par_contrat(etab).items():
            montants_oc[ordre] = montants_oc.get(ordre, Decimal("0")) + montant
    oc_ignores = []
    for versement in parametres.versements:
        organisme = str(versement.get("organisme") or "")
        if organisme in montants and organisme:
            montant = montants[organisme]
        elif organisme.isdigit() and len(organisme) == 14:
            montant = retraite  # caisse de retraite complémentaire (Agirc-Arrco)
        else:
            # Organisme complémentaire : rien hors fin de trimestre.
            if montants_oc is not None:
                etab.versements_organismes.append(
                    bloc_versement_complementaire(
                        versement, parametres.organismes_complementaires, montants_oc, period
                    )
                )
            elif fin_de_trimestre:
                oc_ignores.append(organisme)
            continue
        rubriques = {
            "S21.G00.20.001": organisme,
            "S21.G00.20.002": str(versement.get("entite") or ""),
            "S21.G00.20.003": str(versement.get("bic") or ""),
            "S21.G00.20.004": str(versement.get("iban") or ""),
            "S21.G00.20.005": f"{montant:.2f}",
            "S21.G00.20.006": debut,
            "S21.G00.20.007": fin,
            "S21.G00.20.010": str(versement.get("mode") or "05"),
        }
        etab.versements_organismes.append(
            VersementOrganismeBlock(
                identifiant=organisme,
                montant=montant,
                rubriques={k: v for k, v in rubriques.items() if v},
            )
        )
    if not parametres.versements:
        avertissements.append(
            "Versements aux organismes non paramétrés (bloc S21.G00.20) : "
            "reprendre le paramétrage DSN du cabinet"
        )
    if oc_ignores:
        avertissements.append(
            "Versements trimestriels aux organismes complémentaires non produits ("
            + ", ".join(oc_ignores)
            + ") : les cotisations des mois précédents du trimestre ne sont pas "
            "connues (mois payés par l'ancien logiciel) ; à déclarer à la main"
        )
    annee = period[:4]
    etab.rubriques["_blocs_44"] = [
        {"S21.G00.44.001": code, "S21.G00.44.002": "0.00", "S21.G00.44.003": annee}
        for code in parametres.assujettissements_fiscaux
    ]
    return avertissements


def build_parsed_dsn_from_payroll(
    company: Dict[str, Any],
    employees_data: List[Dict[str, Any]],
    period: str,
    *,
    dsn_type: str = "dsn_mensuelle_normale",
    essai: bool = False,
    file_name: str = "dsn_mensuelle.dsn",
    require_cotisation_codes: bool = False,
    settings: Optional[DsnSettings] = None,
    cotisations_complementaires_avant: Optional[Dict[str, Decimal]] = None,
    periodes_declarees: AbstractSet[str] = frozenset(),
    remplace: Optional[DeclarationRemplacee] = None,
    norme: Optional[str] = None,
) -> Tuple[DsnFile, List[str]]:
    """Construit un DsnFile P26 à partir de données déjà chargées (sans DB).

    ``employees_data`` : liste de dicts
    ``{employee: {...}, payslip_data: {...}}`` ou format ``get_dsn_employees_data``.
    ``periodes_declarees`` : mois (« AAAA-MM ») dont une DSN mensuelle est partie ; un
    changement de code PCS-ESE déjà déclaré un mois précédent n'est pas redéclaré.
    ``remplace`` : seulement sur demande explicite, fait de ce fichier un annule et
    remplace intégral de la déclaration désignée (R-174).
    ``norme`` : seulement pour la matière d'un signalement, dont la norme suit la date
    d'envoi ; sans elle, celle du mois déclaré.
    """
    warnings: List[str] = []
    parametres = settings or DsnSettings()
    norme = norme or norme_de_la_periode(period)
    # Société de test : fichier d'essai, quel que soit le choix de l'appelant.
    essai = essai_impose(company, essai)
    envoi = build_envoi(dsn_type=dsn_type, essai=essai, settings=parametres, norme=norme)
    declaration = build_declaration(period, settings=parametres, remplace=remplace)
    entreprise = build_entreprise(company, settings=parametres, norme=norme)
    etab = build_etablissement(company, entreprise, settings=parametres, norme=norme)
    warnings.extend(
        f"Paramétrage DSN incomplet : {manque}" for manque in parametres.manques()
    )
    default_ops = identifiant_urssaf(company, parametres)
    if require_cotisation_codes and not default_ops:
        raise DsnBuildError(MESSAGE_URSSAF_MANQUANT)
    defauts_contrat = _defauts_contrat(company, employees_data, parametres, int(period[:4]))
    refus: List[str] = []

    for row in employees_data:
        employee = row.get("employee") or row
        payslip_data = row.get("payslip_data")
        if payslip_data is None:
            payslip = row.get("payslip") or {}
            payslip_data = (
                payslip.get("payslip_data")
                if isinstance(payslip, dict)
                else {}
            ) or {}
        if not isinstance(payslip_data, dict):
            payslip_data = {}
        # Enrichir depuis totaux pré-calculés si présents
        if row.get("brut") and not payslip_data.get("salaire_brut"):
            payslip_data = {**payslip_data, "salaire_brut": row["brut"]}
        if row.get("net_imposable") is not None:
            synthese = dict(payslip_data.get("synthese_net") or {})
            synthese.setdefault("net_imposable", row["net_imposable"])
            if row.get("pas") is not None and "impot_prelevement_a_la_source" not in synthese:
                synthese["impot_prelevement_a_la_source"] = {
                    "montant": row["pas"],
                    "taux": 0,
                    "base": row.get("net_imposable") or 0,
                }
            payslip_data = {**payslip_data, "synthese_net": synthese}
        if row.get("cotisations_detail") and not (
            isinstance(payslip_data.get("structure_cotisations"), dict)
            and (
                payslip_data["structure_cotisations"].get("cotisations")
                or payslip_data["structure_cotisations"].get("bloc_principales")
            )
        ):
            payslip_data = {
                **payslip_data,
                "structure_cotisations": {
                    "cotisations": row["cotisations_detail"],
                    "total_salarial": row.get("cotisations_salariales") or 0,
                    "total_patronal": row.get("cotisations_patronales") or 0,
                },
            }

        # Bulletins à brut ≤ 0 (régularisations) : on saute sans bloquer le fichier.
        brut_preview = float(payslip_data.get("salaire_brut") or row.get("brut") or 0)
        if brut_preview <= 0:
            nir = str((employee or {}).get("nir") or "")[:13]
            warnings.append(
                f"Salarié exclu de la DSN (brut ≤ 0) NIR={nir or '?'} brut={brut_preview}"
            )
            continue

        warnings.extend(
            avertissements_du_bulletin(payslip_data, str((employee or {}).get("nir") or "")[:13])
        )

        options = {
            "period": period,
            "company_siret": etab.siret,
            "require_cotisation_codes": require_cotisation_codes,
            "default_ops": default_ops,
            "settings": parametres,
            "defauts_contrat": defauts_contrat,
            "norme": norme,
        }
        try:
            ind, w = build_individu_from_payroll(employee, payslip_data, **options)
            warnings.extend(w)
            if ind.contrats:
                changement = bloc_changement_pcs(
                    _classification(employee),
                    ind.contrats[0].pcs,
                    period,
                    periodes_declarees,
                    debut_du_contrat(employee),
                )
                changements = [changement] if changement else []
                convention = bloc_changement_convention(
                    _classification(employee), period, periodes_declarees, debut_du_contrat(employee)
                )
                if convention:
                    changements.append(convention)
                changements.extend(
                    blocs_changement_temps_travail(
                        _classification(employee),
                        period,
                        periodes_declarees,
                        debut_du_contrat(employee),
                    )
                )
                nature_changee = bloc_changement_nature(
                    _classification(employee), period, periodes_declarees, debut_du_contrat(employee)
                )
                if nature_changee:
                    changements.append(nature_changee)
                if changements:
                    ind.contrats[0].changements = changements
            precedent = row.get("contrat_precedent")
            if isinstance(precedent, dict):
                # Mois à deux contrats (D3.2) : le bulletin du contrat rangé, sur
                # sa fiche rangée, déclaré avant celui du contrat de la fiche.
                ancien, w = build_individu_from_payroll(
                    precedent.get("employee") or {},
                    precedent.get("payslip_data")
                    or (precedent.get("payslip") or {}).get("payslip_data")
                    or {},
                    **options,
                )
                warnings.extend(w)
                try:
                    ind = fusionner(ancien, ind)
                except ValueError as exc:
                    raise DsnBuildError(str(exc)) from exc
            etab.individus.append(ind)
        except DsnBuildError as exc:
            # Erreurs bloquantes individuelles (NIR, embauche…) : skip + warning
            warnings.append(f"Salarié absent de la DSN : {exc}")
            refus.append(str(exc))
            continue

    if not etab.individus:
        raise DsnBuildError("Aucun salarié avec bulletin pour la période", tuple(refus))

    warnings.append(AVERTISSEMENT_EMPLOYEURS_MULTIPLES)
    hors_bulletin = avertissement_cotisations_hors_bulletin(period)
    if hors_bulletin:
        warnings.append(hors_bulletin)

    warnings.extend(
        _paiements(etab, period, default_ops, parametres, cotisations_complementaires_avant)
    )

    return (
        DsnFile(
            file_name=file_name,
            envoi=envoi,
            declaration=declaration,
            entreprise=entreprise,
            etablissement=etab,
            dsn_format="modern",
            parse_warnings=list(warnings),
        ),
        warnings,
    )
