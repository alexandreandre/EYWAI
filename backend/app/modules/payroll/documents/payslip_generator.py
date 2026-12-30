# app/modules/payroll/documents/payslip_generator.py
# Migré depuis services/payslip_generator.py. Comportement identique.
# Imports : app.core.*, payroll.analyzer, saisies_avances (queries + enrich_payslip), repos_compensateur.service.
# Génération in-process via app.modules.payroll.documents.payslip_run_heures (plus de subprocess).

import calendar
import json
import re
from app.modules.payroll.engine.valorisation_conges import parametres_de_valorisation
from app.modules.payroll.engine.methode_retenue_absence import parametres_de_retenue
from app.modules.payroll.documents.alertes_d_entree import alertes_d_entree_courantes
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from dataclasses import dataclass
from typing import Any

from fastapi import HTTPException

from app.shared.domain.effectif_seuils import (
    alerte_effectif,
    alerte_franchissement_seuil,
    effectif_retenu,
)
from app.shared.domain.periode_variables import FenetreVariables, fin_au_depart
from app.modules.collective_agreements.application.idcc_resolution import (
    build_convention_collective_payload,
)
from app.modules.collective_agreements.domain.convention_datee import fin_du_mois
from app.core.constants import MESSAGE_ERREUR_GENERATION
from app.core.database import supabase
from app.modules.payroll.engine.reference_remuneration import base_precarite_du_bulletin
from app.shared.domain.absence_calendar import ABSENCE_TYPE_TO_CALENDAR_TYPE
from app.shared.domain.conge_parental import (
    CLE_MOTIF_ABSENCE,
    CLE_PERIODE_ABSENCE,
    SOUS_TYPE_CONGE_PARENTAL,
    est_conge_parental,
    jours_d_anciennete_neutralises,
    periode_du_jour,
    periodes_chainees,
)
from app.shared.domain.suspension_non_indemnisee import (
    CLE_SUSPENSIONS_DU_SALARIE,
    periodes_de_suspension,
)
from app.shared.seniority_reference import CLE_JOURS_NEUTRALISES, depart_de_l_anciennete
from app.shared.reprise_paie import (
    CLE_DEPART_A_ZERO,
    RepriseNonPosee,
    alerte_depart_a_zero,
    detail_du_refus,
    raison_de_cumul_manquant,
)
from app.modules.payroll.application import arrets_reportes
from app.modules.payroll.application.compensation_semaines import (
    alerte_semaines_a_zero,
    appliquer_aux_mois,
    bornes_du_contrat,
    debut_du_contrat_en_cours,
    option_active,
    s_applique_au_contrat,
)
from app.modules.payroll.application.heures_sur_arret import (
    alerte_heures_ecartees,
    ecarter_heures_sur_arret,
)
from app.modules.schedules.domain.conflits_arret import (
    alerte_arret_sans_demande,
    alerte_arrets_contradictoires,
    est_un_arret,
)
from app.modules.payroll.engine.mi_temps_therapeutique import (
    alerte_mi_temps_paye,
    alerte_mi_temps_sans_saisie,
    appliquer_mi_temps_therapeutique,
    marquer_les_jours_payes,
)
from app.modules.payroll.domain.report_nap_negatif import (
    CLE_BULLETIN as CLE_REPORTS_NAP_NEGATIF,
)
from app.modules.payroll.engine.lectures import LectureIndispensable
from app.modules.payroll.engine.frais_professionnels import (
    entree_de_frais_professionnels,
    entree_de_note_de_frais,
    notes_de_frais_dans_le_mns,
)
from app.modules.payroll.engine.replis import (
    CODE_REPLI_REPOS_COMPENSATEUR,
    avec_repli,
    fermer_collecte,
    fusionner_replis,
    ouvrir_collecte,
)
from app.modules.payroll.documents.dossier_de_travail import (
    nouveau_dossier_de_travail,
    supprimer_dossier_de_travail,
)
from app.modules.payroll.documents.bac_a_sable import (
    BacASable,
    cumuls_de_depart,
    saisies_du_mois,
)
from app.modules.payroll.documents.absences_payees import CLE_ABSENCES_PAYEES, lire_absences_payees
from app.modules.payroll.documents.pdf_du_bulletin import (
    PdfNonImprime,
    exiger_le_pdf_imprime,
    chemin_enregistre,
    chemin_horodate,
    retirer_pdf_remplace,
)
from app.modules.payslips.domain.heures_sup import est_declaration_bulletin
from app.modules.monthly_inputs.domain.rules import alertes_de_doublon_de_prime, est_saisie_generee
from app.modules.payroll_variables.application.alertes_paniers import (
    alerte_paniers_non_verifiee,
    alertes_des_paniers_du_mois,
)
from app.modules.payroll.documents.saisies_du_bulletin import ranger_les_saisies
from app.modules.payroll.documents.variables_automatiques import (
    variables_automatiques_avant_bulletin,
)
from app.modules.payroll.documents.plafond_transport import alertes_plafond_transport
from app.core.logging import get_logger, log_payroll_debug
from app.core.paths import (
    payroll_engine_root,
)
from app.modules.jei_settings.application.queries import get_jei_settings_raw
from app.modules.payroll.application.analyzer import (
    analyser_horaires_du_mois as payroll_analyzer_analyser,
)
from app.modules.payroll.planning_repli import (
    alerte_mois_sans_pointage,
    appliquer_repli_sans_pointage_par_mois,
)
from app.shared.domain.employment_rules import (
    cumuls_precedents_du_contrat,
    is_forfait_jour,
    payslip_employment_period_block_reason,
)
from app.modules.employees.application.contrat_du_mois import (
    fiche_du_mois,
    seuils_dates_du_mois,
    temps_partiel_du_mois,
)
from app.modules.payroll.documents.bulletin_par_contrat import (
    suffixe_du_pdf,
    variables_du_bulletin,
)
from app.shared.cle_du_bulletin import CONFLIT_BULLETIN, du_contrat
from app.modules.payroll.application.salary_evolution_payroll import (
    fiche_au_salaire_du_mois,
    prepare_salary_evolution_for_payslip,
)
from app.modules.payroll.application.monthly_specificites import (
    resolve_monthly_specificites,
)
from app.modules.collective_agreements.domain.classification import (
    normalize_classification_for_payroll,
)
from app.modules.payroll.documents.payslip_run_common import (
    regularisation_events_from_calendar,
)

logger = get_logger("modules.payroll.documents.payslip_generator")


def _parse_if_json_string(value: Any) -> Any:
    """Tente de parser une chaîne en JSON ; si ça échoue, retourne la valeur telle quelle."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


def _is_heures_sup_conjoncturelle_input(row: dict) -> bool:
    """True si la saisie mensuelle porte une quantité d'HS conjoncturelles (pas une prime €).

    Jamais une saisie écrite par une règle de variables (« Auto: <code> ») : une
    règle de panier nommée « Panier supplémentaire » ou codée `prime_poste_hs`
    aurait été payée en heures sup (relecture L19, 27/11).
    """
    qty = row.get("payroll_quantity")
    if qty is None:
        return False
    if est_saisie_generee(row):
        return False
    label = " ".join(
        str(row.get(key) or "")
        for key in ("name", "export_code", "description", "catalog_prime_id")
    ).lower()
    if "struct" in label:
        return False
    return (
        ("heure" in label or label.strip().startswith("hs"))
        and ("sup" in label or "hs" in label or "conjonct" in label)
    )


def _is_heures_sup_50_label(row: dict) -> bool:
    """True si la saisie d'HS conjoncturelle précise une majoration à 50 % (sinon 25 % par défaut)."""
    label = " ".join(
        str(row.get(key) or "")
        for key in ("name", "export_code", "description", "catalog_prime_id")
    ).lower()
    return "50" in label


def _heures_sup_conjoncturelles_from_monthly_inputs(
    rows: list[dict],
) -> tuple[float | None, float | None]:
    """Extrait les HS conjoncturelles déclarées (payroll_quantity), scindées 25 %/50 %."""
    total_25 = 0.0
    total_50 = 0.0
    found = False
    for row in rows:
        if _is_heures_sup_conjoncturelle_input(row):
            found = True
            if _is_heures_sup_50_label(row):
                total_50 += float(row["payroll_quantity"])
            else:
                total_25 += float(row["payroll_quantity"])
    if not found:
        return None, None
    return total_25, total_50


def _is_participation_numeraire_input(row: dict) -> bool:
    """True si la saisie mensuelle est une somme de participation/intéressement.

    Le montant (`amount`) est alors traité comme le **brut** de la part numéraire :
    exonéré de cotisations, soumis à CSG/CRDS 9,7 % et imposable IR (régime géré
    par le moteur, cf. `payslip_run_heures`). La part PEE (placée, exonérée IR)
    est exclue ici.
    """
    # Seule une somme positive (le versement) est une part numéraire ; un montant
    # négatif est une retenue (acompte déjà versé), pas une participation à verser.
    if float(row.get("amount") or 0) <= 0:
        return False

    label = " ".join(
        str(row.get(key) or "")
        for key in ("name", "description", "catalog_prime_id", "export_code")
    ).lower()

    # Écarter les lignes connexes qui peuvent mentionner « participation » sans être
    # la somme versée elle-même (acompte/avance, remboursement de frais, PEE).
    exclusions = (
        "acompte",
        "avance",
        "note de frais",
        "remboursement",
        "frais",
        "pee",
        "plan d'épargne",
        "plan d'epargne",
    )
    if any(term in label for term in exclusions):
        return False

    return bool(
        row.get("participation_campaign_id")
        or row.get("participation_bulletin_id")
        or "participation" in label
        or "intéressement" in label
        or "interessement" in label
    )


def _is_net_a_payer_only_correction_input(row: dict) -> bool:
    """True si la saisie est une régularisation qui ne réduit que le NET À
    PAYER du mois (comme un acompte sur salaire), sans toucher au montant net
    social ni au net imposable.

    Deux cas rencontrés, absents de la DSN (vérifié : ni le montant ni le
    libellé n'apparaissent dans les blocs S21.G00.50/54/58 de la DSN réelle
    Colorplast 05/2026), donc purement des ajustements de trésorerie du
    cabinet, hors assiette sociale/fiscale déclarée :
    - « Report NAP négatif » (régularisation d'un trop-versé antérieur,
      cf. Cegid salarié 140 mai 2026 : -115,11 €).
    - « SMU2 GAN MUTUELLE FAMILLE » (cf. Cegid salarié 108/salarié 140/salarié 146
      mai 2026 : -98,12 € identique sur les 3, donc indépendant du salaire —
      probablement une régularisation de cotisation mutuelle famille).
    """
    # Choisi à la saisie (« Retenue sur le net », « Versement sur le net ») : la
    # case décide, pas le libellé. Les libellés ci-dessous restent reconnus pour
    # les saisies d'avant la case (29/09/2026).
    if row.get("sur_le_net"):
        return True
    label = " ".join(
        str(row.get(key) or "") for key in ("name", "description")
    ).lower()
    # « Avance sur salaire » : somme versée au salarié en plus du net (montant
    # positif, ex. Cegid salarié 303 MAJI 02/2026 pendant un arrêt maladie non
    # maintenu : 3 819,33 € versés, récupérés en « Acomptes » les mois suivants).
    # Comme l'acompte, c'est de la trésorerie hors assiette sociale et fiscale :
    # le canal net-only est signé, le montant positif devient un ajout au net.
    if "avance sur salaire" in label:
        return True
    if float(row.get("amount") or 0) >= 0:
        return False
    if "report" in label and "nap" in label:
        return True
    if "mutuelle" in label and "famille" in label:
        return True
    # « Acompte MM/AAAA » (avance sur salaire versée en cours de mois, cf. Cegid
    # MBC mai 2026 : salarié 010 300 €, salarié 147 500 €, etc.) : réduit uniquement le net
    # à payer, hors assiette sociale/fiscale. On exclut « acompte sur/de
    # participation » (SINT), qui lui réduit aussi le montant net social et suit
    # le mécanisme dédié de la participation.
    if "acompte" in label and "participation" not in label:
        return True
    # « Saisie » (saisie-arrêt sur salaire, ordonnée par tribunal/trésor
    # public) et « Virement salaire du DD/MM » (régularisation d'un virement
    # déjà effectué sur une période antérieure) : purs ajustements de
    # trésorerie, hors assiette sociale/fiscale (cf. Cegid salarié 224 mai 2026).
    if "saisie" in label:
        return True
    # « Contrat de prêt <nom> » (saisies d'avant la case, Mont Blanc 2026) : le
    # remboursement d'un prêt de l'employeur, retenu sur le net comme une saisie.
    # Les prêts du module sont déjà retenus après le calcul, hors montant net
    # social ; ceux saisis à la main le baissaient (audit du 02/11/2026).
    if "contrat de prêt" in label or "contrat de pret" in label:
        return True
    # « Trop-perçu MM/AAAA » : reprise d'une somme versée en trop sur un mois
    # antérieur. Comme l'acompte, c'est de la trésorerie — elle ne change ni
    # l'assiette sociale, ni l'assiette fiscale, ni le montant net social, qui
    # se définit hors retenues sur salaire. Cf. Cegid salarié 146 Colorplast avril
    # 2026 : 1,25 € repris au titre de mars, le montant net social reste à
    # 3 150,85 et seul le net à payer descend à 3 051,48.
    if "trop" in label and ("perçu" in label or "percu" in label):
        return True
    return "virement" in label and "salaire" in label


def _is_cantine_input(row: dict) -> bool:
    """True si la saisie est une retenue « Cantine » (participation salariale aux
    repas). N'entre pas dans l'assiette brute (le brut reste la base sans cantine)
    ni au net imposable, MAIS réduit le montant net social ET le net à payer
    (cf. Cegid salarié 145/salarié 238/salarié 039 Mont Blanc Composite mai 2026 : la retenue
    apparaît juste avant la ligne MONTANT NET SOCIAL, qui l'inclut). On la route
    donc comme une prime NON soumise (montant négatif) plutôt qu'un acompte pur
    (net à payer seulement), pour que le MNS la reflète comme chez Cegid."""
    if float(row.get("amount") or 0) >= 0:
        return False
    label = " ".join(str(row.get(key) or "") for key in ("name", "description")).lower()
    return "cantine" in label


def _is_frais_pro_non_soumis_input(row: dict) -> bool:
    """True si la saisie est un remboursement de frais professionnels non soumis
    (panier repas, indemnité de déplacement forfaitaire, etc.) : ajouté au net à
    payer, mais exclu du montant net social et du net imposable (frais pro, pas de
    la rémunération).

    Cf. Cegid salarié 008 Mont Blanc Composite mai 2026 : « Paniers Jours non soumis »
    120 € présent au net à payer (1781,38 €) mais absent du montant net social
    (1661,38 €) — écart de 120 € exactement. Même constat sur salarié 208 pour une
    « Indemnité forfaitaire dep. » (déplacement) de 100 €.
    """
    if float(row.get("amount") or 0) <= 0:
        return False
    if row.get("is_socially_taxed", True):
        return False
    label = " ".join(
        str(row.get(key) or "") for key in ("name", "description")
    ).lower()
    # "Remboursement de notes de frais" (dépenses réelles avec justificatif) reste
    # dans le net social normal (cf. Cegid salarié 044 mai 2026 : inclus dans le MNS) —
    # seules les indemnités forfaitaires (panier, déplacement forfaitaire) en sont
    # exclues. Exclusion explicite pour ne pas les confondre.
    # « Remboursement de notes de frais » (salarié 044 Colorplast) reste dans le MNS ;
    # « Rbst note de frais » (SNDF, salarié 174/salarié 029 MBC) est un frais pro hors MNS.
    if "remboursement de note" in label:
        return False
    return any(
        term in label
        for term in ("panier", "indemnité forfaitaire", "indemnite forfaitaire",
                     "déplacement", "deplacement", "rbst note de frais", "note de frais")
    )


def _is_panier_input(row: dict) -> bool:
    """True si la saisie est un panier repas (indemnité de panier)."""
    label = " ".join(
        str(row.get(key) or "") for key in ("name", "description")
    ).lower()
    return "panier" in label


def entree_de_frais_non_soumis(row: dict, company_data: dict) -> dict:
    """La ligne d'un frais non soumis, heures comme forfait.

    Convention (paramétrable) : selon la CCN, le panier repas non soumis est soit
    un remboursement de frais professionnels (exclu du montant net social — défaut,
    ex. CCN plasturgie SPAN), soit un complément de rémunération inclus au MNS et
    au net à payer (ex. CCN métallurgie panier équipe SPAJ). Piloté par le
    paramètre entreprise `paniers_non_soumis_dans_mns`.
    """
    if (company_data.get("settings") or {}).get("paniers_non_soumis_dans_mns") and _is_panier_input(row):
        entree = {
            "prime_id": row.get("catalog_prime_id") or row["name"].replace(" ", "_").lower(),
            "libelle": row["name"],
            "montant": float(row["amount"]),
            "soumise_a_cotisations": False,
            "soumise_a_impot": False,
        }
        # Le moteur exonère panier par panier : sans le nombre, un total du
        # mois comptait pour un seul repas (et l'excédent était réintégré).
        if row.get("payroll_quantity") is not None:
            entree["quantity"] = float(row["payroll_quantity"])
        if row.get("quantity_kind"):
            entree["quantity_kind"] = row["quantity_kind"]
        if row.get("situation_repas"):
            entree["situation_repas"] = row["situation_repas"]
        return entree
    # Ligne à son libellé, ajoutée au net à payer, hors brut, hors cotisations et
    # hors montant net social (vidéo G, 11/10/2026, D1).
    return entree_de_frais_professionnels(row)


def _is_ijss_override_input(row: dict) -> bool:
    """True si la saisie porte un override d'IJSS subrogées back-calculé depuis le
    bulletin (arrêt maladie avec maintien). Sa présence pilote le moteur maintien :
    - IJSS subrogées forcées au montant fourni (`ijss_brut_override`) ;
    - base de maintien calculée sur les jours ouvrés au salaire réel
      (`maintien_base_ouvree`), conforme au décompte Cegid.

    Cf. salarié 271/salarié 225 Mont Blanc Composite mai 2026 : IJSS = absence 100 % − maintien
    du bulletin (non dérivable des seules données CPAM). N'entre ni au brut ni aux
    primes : purement un paramètre du calcul de maintien."""
    label = " ".join(
        str(row.get(key) or "") for key in ("name", "description")
    ).lower()
    return "ijss" in label and "override" in label


def _is_participation_pee_input(row: dict) -> bool:
    """True si la saisie est la part participation/intéressement placée sur un PEE.

    Exonérée de cotisations ET d'IR (seule la CSG/CRDS 9,7 % s'applique) : traitée
    dans le même bucket `participations` que la part numéraire, mais avec
    `part_pee` = montant total (cf. calcul_net._participation_aggregats).
    """
    if float(row.get("amount") or 0) <= 0:
        return False
    label = " ".join(
        str(row.get(key) or "")
        for key in ("name", "description", "catalog_prime_id", "export_code")
    ).lower()
    is_participation = bool(
        row.get("participation_campaign_id")
        or row.get("participation_bulletin_id")
        or "participation" in label
        or "intéressement" in label
        or "interessement" in label
    )
    is_pee = "pee" in label or "plan d'épargne" in label or "plan d'epargne" in label
    return is_participation and is_pee


def _earliest_employment_end(contract_end: Any, exit_end: Any) -> Any:
    """Retient la première borne de fin connue du contrat."""
    values = [value for value in (contract_end, exit_end) if value]
    if len(values) < 2:
        return values[0] if values else None
    try:
        return min(values, key=lambda value: date.fromisoformat(str(value)[:10]))
    except (TypeError, ValueError):
        return contract_end or exit_end


def resolve_date_sortie(employee_data: dict) -> Any:
    """Date de sortie effective d'un employé pour le bulletin.

    Priorité : sortie effective (employee_exits.last_working_day du dossier de
    sortie en cours) puis fin de contrat planifiée (employees.contract_end_date).
    Tolérant aux erreurs réseau (retourne contract_end_date en repli).
    """
    contract_end = employee_data.get("contract_end_date")
    exit_id = employee_data.get("current_exit_id")
    if not exit_id:
        # Départ clôturé (`current_exit_id` effacé) : la sortie se lit sur le
        # départ du contrat en cours, sinon le dernier mois d'un CDI se payait
        # entier [D3].
        from app.modules.employees.application.contrat_du_mois import (
            sortie_du_contrat_en_cours,
        )

        sortie = sortie_du_contrat_en_cours(employee_data)
        return _earliest_employment_end(contract_end, sortie) if sortie else contract_end
    try:
        exit_res = (
            supabase.table("employee_exits")
            .select("last_working_day, status")
            .eq("id", exit_id)
            .maybe_single()
            .execute()
        )
        exit_row = exit_res.data if exit_res else None
        if exit_row and (exit_row.get("status") or "").lower() not in (
            "cancelled",
            "canceled",
            "annule",
            "annulee",
        ):
            return _earliest_employment_end(
                contract_end, exit_row.get("last_working_day")
            )
    except Exception as exc:  # pragma: no cover - réseau best-effort
        logger.warning(f"[Generator] Lecture employee_exits échouée: {exc}")
        from app.modules.payroll.engine.replis import CODE_REPLI_SORTIE, noter_repli

        noter_repli(CODE_REPLI_SORTIE)
    return contract_end


def _build_temps_travail_payload(employee_data: dict) -> dict[str, Any]:
    """Construit le bloc temps_travail du contrat.json paie depuis la fiche salarié."""
    from app.modules.employees.domain.rules import (
        DUREE_LEGALE_HEBDO,
        normalize_temps_travail_fields,
    )

    is_tp, duree = normalize_temps_travail_fields(
        employee_data.get("is_temps_partiel"),
        employee_data.get("duree_hebdomadaire"),
    )
    quotite = round(min(1.0, duree / DUREE_LEGALE_HEBDO), 4) if duree > 0 else 1.0
    return {
        "is_temps_partiel": is_tp,
        "duree_hebdomadaire": duree,
        "quotite": quotite,
    }


#: Types de demande que la validation d'absence projette au calendrier sous
#: `conges_payes` — dérivés de la table de correspondance partagée, pour que
#: l'ajout d'un type là-bas n'oublie pas la paie ici.
_TYPES_DEMANDE_PROJETES_EN_CONGES_PAYES: frozenset[str] = frozenset(
    type_demande
    for type_demande, type_calendrier in ABSENCE_TYPE_TO_CALENDAR_TYPE.items()
    if type_calendrier == "conges_payes"
)


def _source_conges_par_date(rows: list) -> dict:
    """{date ISO: 'conge_paye' | 'recuperation_modulation'} depuis les demandes
    validées. Un congé payé l'emporte si deux demandes couvrent le même jour."""
    source_par_date: dict = {}
    for row in rows or []:
        type_demande = row.get("type")
        for d in row.get("selected_days") or []:
            iso = str(d)[:10]
            if source_par_date.get(iso) != "conge_paye":
                source_par_date[iso] = type_demande
    return source_par_date


def _stamp_source_absence_conges(planned_entries: list, employee_id: str) -> list:
    """Étiquette chaque jour `conges_payes` avec le type de la demande validée
    d'origine. Congé payé et récupération modulation partagent le MÊME type
    calendrier, mais seuls les vrais CP produisent des lignes au bulletin
    (retenue + indemnité, arbitrage 1/10e) — cf. analyzer.
    _conserver_evenement_a_zero_heure. Lu en base à chaque génération : couvre
    aussi l'historique projeté avant l'introduction du marqueur.

    Le tri par type se fait EN PYTHON, jamais par un filtre SQL : filtrer sur
    l'enum PostgreSQL `absence_type` fait échouer TOUTE la requête dès qu'un
    libellé du code manque à l'enum (22P02). C'est arrivé du 07 au 08/09/2026
    avec `recuperation_modulation` — 67 jours de congés absents des bulletins
    d'août de Colorplast. Et l'échec n'est plus avalé : un bulletin sans ses
    congés est pire qu'un bulletin non produit.

    Rend toutes les demandes validées (maladie, RTT, arrêt…), pas seulement
    celles projetées en `conges_payes` : l'empreinte d'entrée et la liste
    doivent voir le même ensemble. Les jours d'arrêt reçoivent aussi la
    nature de leur demande (`_stamp_nature_des_arrets`).
    """
    if not employee_id:
        return []
    jours_cp = [e for e in planned_entries if e.get("type") == "conges_payes"]
    res = (
        supabase.table("absence_requests")
        # `arret_type` : l'alerte « arrêt sans type » le lit. L'empreinte ne garde
        # que le type et les jours : rien ne passe « à recalculer ».
        .select("type, arret_type, event_subtype, selected_days, subrogation_active")
        .eq("employee_id", employee_id)
        .eq("status", "validated")
        .execute()
    )
    toutes = list(res.data or [])
    rows = [
        r
        for r in toutes
        if r.get("type") in _TYPES_DEMANDE_PROJETES_EN_CONGES_PAYES
    ]
    if any(r.get("type") == "recuperation_modulation" for r in rows):
        # Lu à part, seulement s'il y en a : les demandes rendues ici nourrissent
        # l'empreinte d'entrée, qui ne doit pas changer. Une récupération prise en
        # heures n'a rien projeté : elle n'étiquette pas le congé du même jour.
        en_heures = (
            supabase.table("absence_requests")
            .select("selected_days, heures_par_jour")
            .eq("employee_id", employee_id)
            .eq("status", "validated")
            .eq("type", "recuperation_modulation")
            .execute()
        ).data or []
        jours_en_heures = {
            str(d)[:10]
            for r in en_heures
            if r.get("heures_par_jour")
            for d in r.get("selected_days") or []
        }
        rows = [
            r
            if r.get("type") != "recuperation_modulation"
            else {
                **r,
                "selected_days": [
                    d for d in r.get("selected_days") or [] if str(d)[:10] not in jours_en_heures
                ],
            }
            for r in rows
        ]
    source_par_date = _source_conges_par_date(rows)
    for e in jours_cp:
        try:
            iso = date(int(e["annee"]), int(e["mois"]), int(e["jour"])).isoformat()
        except (KeyError, TypeError, ValueError):
            continue
        src = source_par_date.get(iso)
        if src:
            e["source_absence"] = src
    _stamp_nature_des_arrets(planned_entries, toutes)
    _stamp_date_de_l_accident(planned_entries, toutes, employee_id)
    _stamp_feries_des_absences_retenues(planned_entries, toutes)
    _stamp_periodes_du_conge_parental(planned_entries, toutes)
    return toutes


def marquer_les_regularisations_du_conge_parental(evenements: list, demandes: list) -> list:
    """Une régularisation d'absence non rémunérée sur un jour de congé parental
    en prend le motif et les bornes : libellé « Absence congé parental » et
    DSN 632, comme les jours du mois. Les autres régularisations ne changent pas."""
    chaines = periodes_chainees(demandes)
    if not chaines:
        return evenements
    for ev in evenements:
        if ev.get("type") != "absence_non_remuneree":
            continue
        chaine = periode_du_jour(chaines, str(ev.get("date_complete") or ""))
        if chaine:
            ev[CLE_MOTIF_ABSENCE] = SOUS_TYPE_CONGE_PARENTAL
            ev[CLE_PERIODE_ABSENCE] = dict(chaine)
    return evenements


_LIGNE_CONGE_PARENTAL = re.compile(
    r"^Absence congé parental du (\d{2}/\d{2}/\d{2})(?: au (\d{2}/\d{2}/\d{2}))?"
)


_LIBELLES_DU_MOIS_ENTIER = (
    "Complément retenue absence intégrale du mois",
    "Retenue absence intégrale du mois limitée au salaire mensuel",
)
_LIGNE_NON_REMUNEREE = re.compile(r"^Absence non rémunérée du (\d{2}/\d{2}/\d{2})")


def _lignes_d_absence(bulletin: dict) -> list:
    return [
        ligne
        for cle in ("calcul_du_brut", "details_absences")
        for ligne in (bulletin.get(cle) or [])
        if isinstance(ligne, dict)
    ]


def jours_de_conge_parental_entre_deux_bulletins(
    bulletin_precedent: dict | None,
    year: int,
    month: int,
    demandes: list,
    planned_entries: list,
) -> list:
    """Les jours ouvrés de congé parental du mois précédent qu'aucun bulletin ne
    retient : le bulletin précédent suivait encore la fenêtre des variables (il
    s'arrêtait avant la fin du mois) et ne les porte pas, alors que celui-ci
    retient le congé au mois civil. Arrive au premier mois après le passage au
    mois civil, ou quand un sans solde déjà payé devient un congé parental.

    Rien quand le bulletin précédent retenait le mois entier (complément ou
    plafond de l'absence intégrale) : ces jours y étaient déjà compris."""
    if not isinstance(bulletin_precedent, dict):
        return []
    chaines = periodes_chainees(demandes)
    if not chaines:
        return []
    lignes = _lignes_d_absence(bulletin_precedent)
    if any(str(l.get("libelle") or "").startswith(_LIBELLES_DU_MOIS_ENTIER) for l in lignes):
        return []
    precedent = (year, month - 1) if month > 1 else (year - 1, 12)
    fin_mois_precedent = date(*precedent, calendar.monthrange(*precedent)[1])
    try:
        fin_fenetre = date.fromisoformat(
            str((bulletin_precedent.get("en_tete") or {}).get("date_fin_variables") or "")[:10]
        )
    except ValueError:
        return []
    if fin_fenetre >= fin_mois_precedent:
        return []
    couverts: set = set()
    for ligne in lignes:
        trouve = _LIGNE_CONGE_PARENTAL.match(str(ligne.get("libelle") or ""))
        if not trouve:
            continue
        debut = datetime.strptime(trouve.group(1), "%d/%m/%y").date()
        fin = datetime.strptime(trouve.group(2) or trouve.group(1), "%d/%m/%y").date()
        couverts |= {debut + timedelta(days=k) for k in range((fin - debut).days + 1)}
    jours = []
    for e in planned_entries or []:
        try:
            jour = date(int(e["annee"]), int(e["mois"]), int(e["jour"]))
        except (KeyError, TypeError, ValueError):
            continue
        if not (fin_fenetre < jour <= fin_mois_precedent) or jour in couverts:
            continue
        if e.get("type") != "absence_non_remuneree" or jour.weekday() >= 5:
            continue
        if periode_du_jour(chaines, jour.isoformat()):
            jours.append(jour)
    return sorted(jours)


def jours_de_conge_parental_deja_retenus_au_bulletin_suivant(
    bulletin_suivant: dict | None, year: int, month: int, demandes: list
) -> list:
    """Les jours de congé parental de ce mois que le bulletin du mois suivant a
    déjà retenus en « Absence non rémunérée » (fenêtre des variables, avant
    qu'ils ne deviennent un congé parental) : ce bulletin-ci les retient
    maintenant au mois civil ; sans recalcul du suivant, ils le seraient deux fois."""
    if not isinstance(bulletin_suivant, dict):
        return []
    chaines = periodes_chainees(demandes)
    if not chaines:
        return []
    jours = []
    for ligne in _lignes_d_absence(bulletin_suivant):
        trouve = _LIGNE_NON_REMUNEREE.match(str(ligne.get("libelle") or ""))
        if not trouve:
            continue
        jour = datetime.strptime(trouve.group(1), "%d/%m/%y").date()
        if (jour.year, jour.month) == (year, month) and periode_du_jour(chaines, jour.isoformat()):
            jours.append(jour)
    return sorted(set(jours))


def _bulletin_du_mois(employee_id: str, annee: int, mois: int) -> dict | None:
    """Le bulletin enregistré du contrat de la fiche pour ce mois, ou None."""
    requete = (
        supabase.table("payslips")
        .select("payslip_data")
        .eq("employee_id", employee_id)
        .eq("year", annee)
        .eq("month", mois)
    )
    lignes = getattr(du_contrat(requete, None).execute(), "data", None) or []
    return (lignes[0] or {}).get("payslip_data") if lignes else None


def alertes_conge_parental_entre_bulletins(
    employee_id: str,
    year: int,
    month: int,
    demandes: list,
    planned_entries: list,
    contract_period_id: str | None = None,
) -> list:
    """Les deux alertes du passage du congé parental au mois civil : des jours
    du mois précédent retenus nulle part, ou des jours de ce mois déjà retenus
    par le bulletin suivant. Lues seulement quand un congé parental touche le
    mois précédent ou celui-ci, pour le bulletin du contrat de la fiche."""
    chaines = periodes_chainees(demandes)
    if not chaines or contract_period_id:
        return []
    precedent = (year, month - 1) if month > 1 else (year - 1, 12)
    suivant = (year, month + 1) if month < 12 else (year + 1, 1)
    debut = date(*precedent, 1).isoformat()
    fin = date(year, month, calendar.monthrange(year, month)[1]).isoformat()
    if not any(c["debut"] <= fin and c["fin"] >= debut for c in chaines):
        return []
    alertes = []
    trou = jours_de_conge_parental_entre_deux_bulletins(
        _bulletin_du_mois(employee_id, *precedent), year, month, demandes, planned_entries
    )
    if trou:
        n = len(trou)
        alertes.append(
            {
                "code": "conge_parental_jours_entre_deux_bulletins",
                "message": (
                    f"Congé parental : {n} jour{'s' if n > 1 else ''} ouvré{'s' if n > 1 else ''} "
                    f"du {trou[0]:%d/%m/%Y} au {trou[-1]:%d/%m/%Y} retenu{'s' if n > 1 else ''} sur "
                    "aucun bulletin : le bulletin du mois précédent s'arrêtait à sa fenêtre des "
                    "variables, et le congé parental est retenu au mois civil. Ajoutez-les en "
                    "régularisation antérieure sur ce bulletin, ou recalculez le bulletin précédent."
                ),
            }
        )
    deja = jours_de_conge_parental_deja_retenus_au_bulletin_suivant(
        _bulletin_du_mois(employee_id, *suivant), year, month, demandes
    )
    if deja:
        n = len(deja)
        alertes.append(
            {
                "code": "conge_parental_jours_deja_retenus_au_bulletin_suivant",
                "message": (
                    f"Congé parental : {n} jour{'s' if n > 1 else ''} du {deja[0]:%d/%m/%Y} au "
                    f"{deja[-1]:%d/%m/%Y}, retenu{'s' if n > 1 else ''} ici au mois civil, "
                    f"{'sont' if n > 1 else 'est'} déjà retenu{'s' if n > 1 else ''} en absence non "
                    "rémunérée sur le bulletin du mois suivant : recalculez-le, sinon ces jours "
                    "sont retenus deux fois."
                ),
            }
        )
    return alertes


def absence_non_remuneree_avant_le_mois(
    planned_entries: list, debut_variables: date, year: int, month: int
) -> bool:
    """La fenêtre des variables porte-t-elle une absence non rémunérée du mois
    précédent (le seul cas où le bulletin précédent est à relire) ?"""
    premier = date(year, month, 1)
    if debut_variables >= premier:
        return False
    for e in planned_entries or []:
        if e.get("type") != "absence_non_remuneree":
            continue
        try:
            jour = date(int(e["annee"]), int(e["mois"]), int(e["jour"]))
        except (KeyError, TypeError, ValueError):
            continue
        if debut_variables <= jour < premier:
            return True
    return False


def bulletin_precedent_pour_le_moteur(
    employee_id: str,
    year: int,
    month: int,
    contract_period_id: str | None = None,
) -> dict:
    """Ce que le moteur doit savoir du bulletin du mois précédent pour les jours
    que la fenêtre des variables y repousse : s'il existe, où sa fenêtre
    s'arrêtait (None pour un bulletin repris de l'ancien logiciel, dont les
    retenues datées disent les jours : `jours_retenus`) et s'il retenait le mois
    entier (complément ou plafond de l'absence intégrale : ces jours y étaient
    compris)."""
    precedent = (year, month - 1) if month > 1 else (year - 1, 12)
    requete = (
        supabase.table("payslips")
        .select("payslip_data")
        .eq("employee_id", employee_id)
        .eq("year", precedent[0])
        .eq("month", precedent[1])
    )
    lignes = getattr(du_contrat(requete, contract_period_id).execute(), "data", None) or []
    if not lignes:
        return {"existe": False, "fin_variables": None, "mois_entier": False}
    donnees = (lignes[0] or {}).get("payslip_data") or {}
    if not isinstance(donnees, dict):
        donnees = {}
    fin = (donnees.get("en_tete") or {}).get("date_fin_variables")
    return {
        "existe": True,
        "fin_variables": str(fin)[:10] if fin else None,
        "mois_entier": any(
            str(l.get("libelle") or "").startswith(_LIBELLES_DU_MOIS_ENTIER)
            for l in _lignes_d_absence(donnees)
        ),
        "jours_retenus": None
        if fin
        else arrets_reportes.jours_d_absence_du_bulletin_repris(
            _lignes_d_absence(donnees), *precedent
        ),
    }


def neutralisation_de_l_anciennete(
    demandes: list, year: int, month: int, employee: dict | None = None
) -> dict:
    """Jours d'ancienneté que le congé parental à temps plein ne donne pas
    (C. trav. L1225-54, pour moitié), au dernier jour du mois du bulletin ;
    rien sans congé parental. Partagé par les deux générateurs."""
    jours = jours_d_anciennete_neutralises(
        demandes,
        date(year, month, calendar.monthrange(year, month)[1]),
        depart_de_l_anciennete(employee),
    )
    return {CLE_JOURS_NEUTRALISES: jours} if jours else {}


def _stamp_periodes_du_conge_parental(planned_entries: list, demandes: list) -> None:
    """Les bornes du congé parental, lues sur les demandes validées : une
    prolongation saisie à la suite repousse la fin du même congé (un seul bloc
    632). Le planning garde les bornes posées à la validation, en repli."""
    chaines = periodes_chainees(demandes)
    if not chaines:
        return
    # Les jours des demandes font foi : un sans solde requalifié en congé
    # parental (import d'un 632) l'est même si son planning n'a pas reçu le motif.
    jours_des_demandes = {
        str(j)[:10]
        for d in demandes or []
        if est_conge_parental(d)
        for j in d.get("selected_days") or []
    }
    for e in planned_entries:
        try:
            iso = date(int(e["annee"]), int(e["mois"]), int(e["jour"])).isoformat()
        except (KeyError, TypeError, ValueError):
            continue
        porte_le_motif = e.get(CLE_MOTIF_ABSENCE) == SOUS_TYPE_CONGE_PARENTAL
        if not porte_le_motif and not (
            e.get("type") == "absence_non_remuneree" and iso in jours_des_demandes
        ):
            continue
        chaine = periode_du_jour(chaines, iso)
        if chaine:
            e[CLE_MOTIF_ABSENCE] = SOUS_TYPE_CONGE_PARENTAL
            e[CLE_PERIODE_ABSENCE] = dict(chaine)


def _stamp_feries_des_absences_retenues(planned_entries: list, demandes: list) -> None:
    """Étiquette chaque férié couvert par une demande validée qui retient la
    journée (un congé sans solde), avec le type de la demande (`source_absence`).

    La validation ne retype pas les fériés et, hors arrêt, ne leur pose aucune
    borne : un sans solde du vendredi 1er mai 2026 au 31 mai laissait le
    1er mai hors de toute absence, donc payé, et le mois partiel. Le moteur
    lit ce marqueur (`calcul_brut._absence_de_la_demande_du_ferie`).

    Seulement si le planning porte la demande : une demande validée avant le
    01/10/2026 n'écrivait pas le planning, ses jours restent « travail », et
    son férié ne se retient pas seul (V.L., Comitech, avril 2026).
    """
    type_par_date: dict = {}
    for e in planned_entries:
        try:
            iso = date(int(e["annee"]), int(e["mois"]), int(e["jour"])).isoformat()
        except (KeyError, TypeError, ValueError):
            continue
        type_par_date[iso] = e.get("type")
    source_par_date: dict = {}
    # Un férié d'un congé parental d'éducation en prend aussi le motif et les
    # bornes : sa retenue rejoint la ligne « Absence congé parental ».
    conge_parental_par_date: dict = {}
    chaines = periodes_chainees(demandes)
    for row in demandes or []:
        type_jour = ABSENCE_TYPE_TO_CALENDAR_TYPE.get(str(row.get("type") or ""))
        if type_jour != "absence_non_remuneree":
            continue
        jours = [str(d)[:10] for d in row.get("selected_days") or []]
        if not any(type_par_date.get(iso) == type_jour for iso in jours):
            continue
        for iso in jours:
            source_par_date.setdefault(iso, row.get("type"))
        if est_conge_parental(row):
            for iso in jours:
                conge_parental_par_date.setdefault(iso, periode_du_jour(chaines, iso))
    if not source_par_date:
        return
    for e in planned_entries:
        if e.get("type") != "ferie":
            continue
        try:
            iso = date(int(e["annee"]), int(e["mois"]), int(e["jour"])).isoformat()
        except (KeyError, TypeError, ValueError):
            continue
        source = source_par_date.get(iso)
        if source:
            e["source_absence"] = source
        if iso in conge_parental_par_date:
            e[CLE_MOTIF_ABSENCE] = SOUS_TYPE_CONGE_PARENTAL
            if conge_parental_par_date[iso]:
                e[CLE_PERIODE_ABSENCE] = conge_parental_par_date[iso]


def _stamp_nature_des_arrets(planned_entries: list, demandes: list) -> None:
    """Étiquette chaque jour d'arrêt avec la nature de la demande validée qui
    le couvre (`source_absence` : arret_at, arret_maternite…).

    La validation pose tous les arrêts en `arret_maladie` au calendrier ; seule
    la demande dit un congé maternité ou paternité, qui n'a pas de type d'arrêt
    propre. Le moteur en tire le libellé de la ligne de retenue [F16]. Les
    jours copiés ici ne sont pas ceux de l'empreinte, lue sur les lignes de
    la base.
    """
    nature_par_date: dict = {}
    for row in demandes or []:
        if not est_un_arret(row.get("type")):
            continue
        for d in row.get("selected_days") or []:
            nature_par_date.setdefault(str(d)[:10], row.get("type"))
    if not nature_par_date:
        return
    for e in planned_entries:
        if not est_un_arret(e.get("type")):
            continue
        try:
            iso = date(int(e["annee"]), int(e["mois"]), int(e["jour"])).isoformat()
        except (KeyError, TypeError, ValueError):
            continue
        nature = nature_par_date.get(iso)
        if nature:
            e["source_absence"] = nature


def _stamp_date_de_l_accident(planned_entries: list, demandes: list, employee_id: str) -> None:
    """Pose la date de l'accident (rangée dans la demande, voir
    `absences.domain.date_accident`) sur les jours de l'arrêt : elle dit si le
    premier jour est celui de l'accident, payé par l'employeur et sans IJ, et
    choisit le plafond des IJ (décret n° 2026-909).

    Lue à part, seulement s'il y a un arrêt d'accident : la liste des demandes
    rendue au générateur nourrit l'empreinte d'entrée, qui ne doit pas changer.
    """
    from app.modules.absences.domain.date_accident import (
        TYPES_ARRET_ACCIDENT,
        date_accident_de,
    )

    if not employee_id or not any(
        str(r.get("type") or "") in TYPES_ARRET_ACCIDENT for r in demandes or []
    ):
        return
    lignes = (
        supabase.table("absence_requests")
        .select("type, selected_days, demi_journees")
        .eq("employee_id", employee_id)
        .eq("status", "validated")
        .execute()
    ).data or []
    date_par_jour: dict = {}
    for row in lignes:
        if str(row.get("type") or "") not in TYPES_ARRET_ACCIDENT:
            continue
        accident = date_accident_de(row)
        if accident is None:
            continue
        for d in row.get("selected_days") or []:
            date_par_jour[str(d)[:10]] = accident.isoformat()
    if not date_par_jour:
        return
    for e in planned_entries:
        if not est_un_arret(e.get("type")):
            continue
        try:
            iso = date(int(e["annee"]), int(e["mois"]), int(e["jour"])).isoformat()
        except (KeyError, TypeError, ValueError):
            continue
        if iso in date_par_jour:
            e["date_accident"] = date_par_jour[iso]


def heures_sup_saisies_du_mois(saisies: list | None) -> dict[str, Any]:
    """Les heures sup saisies à la main pour le mois, sous les clés que lit le
    moteur. Déclarées depuis le bulletin, elles font foi : elles seules
    comptent, une autre saisie d'heures du mois ne s'y ajoute pas. Lu aussi
    par la prévision du compteur de modulation de l'écran d'avant paie."""
    declarations_bulletin = [r for r in saisies or [] if est_declaration_bulletin(r)]
    hs_conj_25, hs_conj_50 = _heures_sup_conjoncturelles_from_monthly_inputs(
        declarations_bulletin or saisies or []
    )
    cles: dict[str, Any] = {}
    if hs_conj_25 is not None:
        cles["heures_supplementaires_conjoncturelles"] = hs_conj_25
    if hs_conj_50 is not None:
        cles["heures_supplementaires_conjoncturelles_50"] = hs_conj_50
    if declarations_bulletin:
        cles["heures_sup_declarees_au_bulletin"] = True
    return cles


def mois_lus_par_le_bulletin(year: int, month: int) -> list[dict[str, int]]:
    """Le mois d'avant, le mois du bulletin et le mois d'après : ceux dont le
    bulletin lit le calendrier (fenêtre des variables à cheval comprise)."""
    mois: list[dict[str, int]] = []
    for i in (-1, 0, 1):
        m_offset, y_offset = (month + i, year)
        if m_offset == 0:
            m_offset, y_offset = (12, y_offset - 1)
        elif m_offset == 13:
            m_offset, y_offset = (1, y_offset + 1)
        mois.append({"year": y_offset, "month": m_offset})
    return mois


@dataclass
class JoursDuBulletin:
    """Le calendrier des trois mois, prêt pour l'analyse du bulletin."""

    prevus: list
    reels: list
    sortie_du_contrat: Any
    jours_apres_sortie: Any
    absences_rows: list
    heures_sur_arret: Any


def jours_du_bulletin(
    employee_id: str,
    employee_data: dict,
    db_data_map: dict,
    dates_to_process: list[dict[str, int]],
) -> JoursDuBulletin:
    """Le calendrier prévu et réel des trois mois, tel que le bulletin le lit :
    jours après la sortie écartés, congés étiquetés par leur demande, heures
    d'un jour d'arrêt écartées, repli sur le planning d'un mois sans pointage.

    Une seule fonction pour le bulletin et pour la prévision du compteur de
    modulation de l'écran d'avant paie : les deux lisent les mêmes jours."""
    planned_data_all_months, actual_data_all_months = [], []
    for date_info in dates_to_process:
        y, m = date_info["year"], date_info["month"]
        db_row = db_data_map.get((y, m))
        planned_list = (
            (db_row.get("planned_calendar") or {}).get("calendrier_prevu", [])
            if db_row
            else []
        )
        actual_list = (
            (db_row.get("actual_hours") or {}).get("calendrier_reel", [])
            if db_row
            else []
        )
        for entry in planned_list:
            new_entry = entry.copy()
            new_entry.update({"annee": y, "mois": m})
            planned_data_all_months.append(new_entry)
        for entry in actual_list:
            new_entry = entry.copy()
            new_entry.update({"annee": y, "mois": m})
            actual_data_all_months.append(new_entry)

    # Rien après la sortie : le planning pré-rempli au-delà du dernier jour
    # du contrat n'est ni payé, ni retenu, ni compté (réunion du 10/11/2026).
    # Retiré ici, avant l'analyse des horaires et la compensation entre
    # semaines ; le bulletin dit ce qu'il a écarté de sa période.
    from app.modules.payroll.application import planning_apres_sortie

    sortie_du_contrat = planning_apres_sortie.date_de_sortie(
        employee_data.get("exit_last_working_day")
    )
    (
        planned_data_all_months,
        actual_data_all_months,
        jours_apres_sortie,
    ) = planning_apres_sortie.ecarter_apres_la_sortie(
        planned_data_all_months, actual_data_all_months, sortie_du_contrat
    )

    absences_rows = _stamp_source_absence_conges(planned_data_all_months, employee_id)

    # Filet : une heure saisie un jour d'arrêt ou d'absence non travaillée
    # ne compte ni comme heure travaillée ni comme heure sup. Elle est écartée
    # ici, une fois, pour les deux chemins qui la liraient (analyse des
    # horaires, compensation entre semaines), et avant le repli planning :
    # comme si elle avait été effacée du calendrier. Même règle que la garde
    # de génération, que le bac à sable et le suivi IJSS ne traversent pas.
    dernier_mois = dates_to_process[-1]
    heures_sur_arret = ecarter_heures_sur_arret(
        employee_id,
        planned_data_all_months,
        actual_data_all_months,
        date(dates_to_process[0]["year"], dates_to_process[0]["month"], 1),
        date(
            dernier_mois["year"],
            dernier_mois["month"],
            calendar.monthrange(dernier_mois["year"], dernier_mois["month"])[1],
        ),
        mi_temps_valides=[
            a for a in absences_rows if a.get("arret_type") == "mi_temps_therapeutique"
        ],
    )
    actual_data_all_months = heures_sur_arret.reel

    year_months = [(d["year"], d["month"]) for d in dates_to_process]
    actual_data_all_months = appliquer_repli_sans_pointage_par_mois(
        planned_data_all_months,
        actual_data_all_months,
        year_months,
        is_forfait_jour=is_forfait_jour(employee_data.get("statut")),
    )
    return JoursDuBulletin(
        prevus=planned_data_all_months,
        reels=actual_data_all_months,
        sortie_du_contrat=sortie_du_contrat,
        jours_apres_sortie=jours_apres_sortie,
        absences_rows=absences_rows,
        heures_sur_arret=heures_sur_arret,
    )


def _report_des_arrets(*args: Any, **kwargs: Any) -> arrets_reportes.Report:
    """`preparer_le_report`, ou un refus clair si le bulletin suivant est illisible."""
    try:
        return arrets_reportes.preparer_le_report(*args, **kwargs)
    except arrets_reportes.LectureDuBulletinSuivantImpossible as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


def process_payslip_generation(
    employee_id: str,
    year: int,
    month: int,
    *,
    ijss_brut_override: float | None = None,
    ijss_tracking_meta: dict | None = None,
    bac_a_sable: BacASable | None = None,
    depart_a_zero: dict | None = None,
    contract_period_id: str | None = None,
):
    """
    Workflow de génération de paie "juste à temps", 100% basé sur la BDD,
    avec une gestion propre des fichiers temporaires.

    En bac à sable (`bac_a_sable`), le passé vient de l'appelant et rien n'est
    persisté : le bulletin calculé et ses cumuls sont rendus dans le résultat.

    `depart_a_zero` (qui, quand) : la RH a choisi « Générer quand même, en
    partant de cumuls à zéro » pour une reprise non posée ([B12]) ; le bulletin
    part de zéro, porte une alerte et garde ce choix.

    `contract_period_id` : le bulletin du contrat rangé d'un mois partagé [D3].
    Il se calcule sur sa fiche rangée et ses seules variables, sans génération
    automatique des variables, et n'écrit rien dans le planning du mois.
    """
    alerte_depart_zero = None
    alerte_sans_pointage = None
    files_to_cleanup = []
    dirs_to_cleanup = []
    dossier_de_travail: Path | None = None
    # Replis de calcul notés pendant la génération (voir engine/replis.py).
    alertes_de_repli_generateur: list = []
    jeton_replis = ouvrir_collecte(alertes_de_repli_generateur)
    try:
        # --- ÉTAPE 1 : RÉCUPÉRER TOUTES LES DONNÉES DEPUIS SUPABASE ---

        employee_data = (
            supabase.table("employees")
            .select("*")
            .eq("id", employee_id)
            .single()
            .execute()
            .data
        )
        if not employee_data:
            raise HTTPException(status_code=404, detail="Employé non trouvé.")

        # Un mois d'un contrat rangé par « Nouveau contrat » se calcule sur la
        # fiche que ce contrat avait (type, entrée, fin, durée…) [D4] ; dans un
        # mois partagé, le bulletin de l'ancien contrat la demande par sa clé [D3].
        try:
            # Horaire daté : les semaines du bulletin dont la durée n'est pas celle
            # du mois (35 h jusqu'au 30/09, 28 h dès le 01/10), lues sur la fiche
            # entière avant que `fiche_du_mois` n'y pose la durée du mois.
            seuils_dates = seuils_dates_du_mois(employee_data, year, month, contract_period_id)
            fiche_entiere = employee_data
            employee_data = fiche_du_mois(employee_data, year, month, contract_period_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        employee_data = {
            **employee_data,
            "exit_last_working_day": resolve_date_sortie(employee_data),
        }
        period_block_reason = payslip_employment_period_block_reason(
            employee_data, year, month
        )
        if period_block_reason:
            raise HTTPException(status_code=400, detail=period_block_reason)

        company_id = employee_data.get("company_id")
        if not company_id:
            raise HTTPException(
                status_code=400,
                detail="Ce collaborateur n'est rattaché à aucune entreprise. Complétez sa fiche employé.",
            )

        # Variables automatiques avant le bulletin (réglage de la société) : même
        # fonction au forfait jours.
        variables_automatiques_avant_bulletin(
            str(company_id),
            str(employee_id),
            year,
            month,
            en_bac_a_sable=bac_a_sable is not None,
            contract_period_id=contract_period_id,
        )

        employee_folder_name = employee_data["employee_folder_name"]

        company_data = (
            supabase.table("companies")
            .select("*")
            .eq("id", company_id)
            .single()
            .execute()
            .data
        )
        if not company_data:
            raise HTTPException(
                status_code=404,
                detail="Les informations de l'entreprise sont introuvables. Contactez le support.",
            )

        log_payroll_debug(logger, '\n' + '=' * 25 + " DEBUG: Données de l'entreprise (BDD) " + '=' * 25)
        log_payroll_debug(logger, json.dumps(company_data, indent=2, default=str))
        log_payroll_debug(logger, '=' * 80 + '\n')

        duree_hebdo = employee_data.get("duree_hebdomadaire")
        if not duree_hebdo:
            raise HTTPException(
                status_code=400,
                detail="La durée hebdomadaire n'est pas renseignée sur la fiche du collaborateur.",
            )

        dates_to_process = mois_lus_par_le_bulletin(year, month)

        schedule_res = (
            supabase.table("employee_schedules")
            .select("year, month, planned_calendar, actual_hours, payroll_events")
            .eq("employee_id", employee_id)
            .in_("year", [d["year"] for d in dates_to_process])
            .in_("month", [d["month"] for d in dates_to_process])
            .execute()
        )

        prev_month, prev_year = (month - 1, year) if month > 1 else (12, year - 1)
        cumuls_res = (
            supabase.table("employee_schedules")
            .select("cumuls")
            .match({"employee_id": employee_id, "year": prev_year, "month": prev_month})
            .maybe_single()
            .execute()
        )
        saisies_res = variables_du_bulletin(
            supabase, employee_id, year, month, contract_period_id
        )
        # Bac à sable : des saisies qui n'existent qu'en mémoire s'ajoutent à
        # celles du mois (hors bac à sable, rien ne change).
        saisies_res.data = saisies_du_mois(saisies_res.data, bac_a_sable)

        # --- ÉTAPE 2 : PRÉPARATION ET CALCUL EN MÉMOIRE ---

        db_data_map = {(row["year"], row["month"]): row for row in schedule_res.data}
        # Le calendrier des trois mois, tel que le bulletin le lit : une seule
        # fonction, que la prévision du compteur de modulation lit aussi.
        from app.modules.payroll.application import planning_apres_sortie

        jours = jours_du_bulletin(employee_id, employee_data, db_data_map, dates_to_process)
        planned_data_all_months = jours.prevus
        actual_data_all_months = jours.reels
        sortie_du_contrat = jours.sortie_du_contrat
        jours_apres_sortie = jours.jours_apres_sortie
        absences_rows = jours.absences_rows
        heures_sur_arret = jours.heures_sur_arret

        alerte_sans_pointage = (
            None
            if is_forfait_jour(employee_data.get("statut"))
            else alerte_mois_sans_pointage(actual_data_all_months, annee=year, mois=month)
        )

        weekly_map = None
        if company_id:
            try:
                from app.modules.modulation.application.reference_resolution import (
                    resolve_effective_weekly_hours_map,
                )

                weekly_map = resolve_effective_weekly_hours_map(
                    str(company_id), year, float(duree_hebdo), seuils_dates
                )
            except Exception:
                logger.warning("Durées hebdomadaires de modulation non lues", exc_info=True)
                weekly_map = None
                from app.modules.payroll.engine.replis import CODE_REPLI_MODULATION, noter_repli

                noter_repli(CODE_REPLI_MODULATION)

        # Compteur de modulation reporté (Cartol) : un sans solde est retenu en
        # entier, les heures faites en plus dans sa semaine vont au compteur.
        from app.modules.modulation.application.payroll_hook import (
            est_au_compteur_reporte,
        )

        try:
            au_compteur_reporte = est_au_compteur_reporte(
                company_id,
                employee_id,
                float(duree_hebdo or 0.0),
                contract_period_id=contract_period_id,
            )
        except Exception:
            # Illisible : le bilan du compteur le redira (génération arrêtée).
            logger.warning("Règle du compteur de modulation non lue", exc_info=True)
            au_compteur_reporte = False

        # Mi-temps thérapeutique (TPT-b) : chaque jour du mi-temps retient le
        # prévu moins le fait, et les heures faites se paient. Sur des copies,
        # pour l'analyse seulement : le reste du bulletin lit le planning tel quel.
        prevu_a_analyser, reel_a_analyser, mi_temps_par_mois = appliquer_mi_temps_therapeutique(
            planned_data_all_months,
            actual_data_all_months,
            absences_rows,
            forfait=False,
            journee=(float(duree_hebdo) / 5.0) if duree_hebdo else 7.0,
        )
        payroll_events_list = payroll_analyzer_analyser(
            prevu_a_analyser,
            reel_a_analyser,
            duree_hebdo,
            year,
            month,
            employee_folder_name,
            modulation_weekly_hours=weekly_map,
            rattraper_les_sans_solde=not au_compteur_reporte,
        )
        # Régularisations antérieures (absence/arrêt d'un mois précédent dont la
        # retenue n'est rattachée qu'au bulletin du mois courant, cf. DSN
        # S21.G00.65 / pratique Cegid) : saisie ponctuelle sur le
        # planned_calendar DU MOIS COURANT (jamais sur le mois d'origine, déjà
        # clos/payé), voir `regularisation_events_from_calendar` docstring.
        current_month_row = db_data_map.get((year, month))
        if current_month_row:
            payroll_events_list = payroll_events_list + marquer_les_regularisations_du_conge_parental(
                regularisation_events_from_calendar(current_month_row.get("planned_calendar")),
                absences_rows,
            )
        payroll_events_json = {
            "periode": {"annee": year, "mois": month},
            "calendrier_analyse": payroll_events_list,
        }
        # M-1 : recalcul (pas le cache BDD) pour la portion de période chevauchante.
        payroll_events_prev_list = payroll_analyzer_analyser(
            prevu_a_analyser,
            reel_a_analyser,
            duree_hebdo,
            prev_year,
            prev_month,
            employee_folder_name,
            modulation_weekly_hours=weekly_map,
            rattraper_les_sans_solde=not au_compteur_reporte,
        )
        payroll_events_M_minus_1 = {
            "periode": {"annee": prev_year, "mois": prev_month},
            "calendrier_analyse": payroll_events_prev_list,
        }
        log_payroll_debug(logger, f'\nDEBUG [Generator]: Nombre de saisies trouvées en BDD pour ce mois : {len(saisies_res.data)}\n')

        last_day = calendar.monthrange(year, month)[1]

        expense_reports_res = (
            supabase.table("expense_reports")
            .select("type, amount, date")
            .match({"employee_id": employee_id, "status": "validated"})
            .gte("date", date(year, month, 1).isoformat())
            .lte("date", date(year, month, last_day).isoformat())
            .execute()
        )

        saisies_data = {"periode": {"mois": month, "annee": year}, "primes": []}
        # RTT, récupérations… : payés, sans ligne du moteur ; le bulletin les dit un par un.
        absences_payees = lire_absences_payees(
            supabase, employee_id, planned_data_all_months, absences_rows, year, month,
            contrat=bornes_du_contrat(employee_data.get("hire_date"), employee_data.get("exit_last_working_day")),
        )
        if absences_payees:
            saisies_data[CLE_ABSENCES_PAYEES] = absences_payees
        # Suspensions non indemnisées validées (sans solde, congé parental…) : le
        # moteur en tire la mutuelle du mois (métallurgie, annexe 9, art. 9.2.b).
        suspensions = periodes_de_suspension(absences_rows)
        if suspensions:
            saisies_data[CLE_SUSPENSIONS_DU_SALARIE] = suspensions
        if ijss_brut_override is not None:
            saisies_data["ijss_brut_override"] = float(ijss_brut_override)

        # Fenêtre des variables du mois : la surcharge de la gestionnaire de
        # paie si elle existe, sinon la règle société. Le moteur s'en sert pour
        # les heures sup, l'agrégateur de postes pour les paniers.
        from app.modules.payroll.application.periode_variables_service import (
            resoudre_fenetre_variables,
        )

        fenetre_societe = resoudre_fenetre_variables(
            str(company_id), year, month, societe=company_data
        )
        # Mois de sortie : la fenêtre va jusqu'au dernier jour du contrat, il
        # n'y aura pas de bulletin suivant pour reprendre ces jours.
        fenetre_variables = FenetreVariables(
            debut=fenetre_societe.debut,
            fin=fin_au_depart(
                fenetre_societe.fin, year, month, resolve_date_sortie(employee_data)
            ),
            origine=fenetre_societe.origine,
        )
        # Le salaire du mois (historique de salaire), lu une fois : celui de la
        # ligne « Salaire de base » et celui de la retenue d'activité partielle.
        # La fiche porte le salaire d'aujourd'hui : un mois passé, relu après
        # une hausse (SMIC du 01/12/2026), retenait ses heures chômées au
        # nouveau salaire (LEWIS, octobre, F6 du 05/12/2026).
        salary_evo = None
        try:
            salary_evo = prepare_salary_evolution_for_payslip(
                employee_id, str(company_id), year, month,
                persister=bac_a_sable is None,
            )
        except LectureIndispensable:
            # Salaire ou historique illisible : le bulletin n'est pas calculé,
            # plutôt que payé au salaire de la fiche sans prorata ni rappel.
            raise
        except Exception as evo_err:
            logger.warning(f"Erreur résolution évolution salaire: {evo_err}")
            from app.modules.payroll.engine.replis import CODE_REPLI_EVOLUTION_SALAIRE, noter_repli

            noter_repli(CODE_REPLI_EVOLUTION_SALAIRE)

        # Activité partielle posée au calendrier : les deux lignes du mois
        # (retenue, indemnité) en sont calculées et remplacent la saisie à la
        # main. En mémoire seulement : le calendrier fait foi. Les jours payés
        # sont ceux du mois civil, jusqu'à la sortie (`bornes_du_bulletin`,
        # même source qu'au forfait jours, R5122-14), hors jours payés avant la
        # reprise ; pas la fenêtre des variables, qui reste celle des heures
        # sup, des paniers et des absences non rémunérées.
        from app.modules.activite_partielle.application.service import (
            bornes_du_bulletin,
            lignes_du_calendrier,
        )

        # Les saisies telles que lues (base, et bac à sable s'il y en a un) :
        # l'empreinte d'entrée porte sur elles, pas sur la liste que le
        # calendrier complète. Les lignes d'activité partielle n'existent pas en
        # base : hachées, elles rendaient le bulletin « à recalculer » dès sa
        # génération (24/11/2026). Le calendrier, d'où elles sont tirées, est
        # déjà haché. Sans jour d'activité partielle, la liste est la même.
        saisies_lues = list(saisies_res.data or [])
        saisies_res.data, alerte_activite_partielle = lignes_du_calendrier(
            str(company_id),
            fiche_au_salaire_du_mois(employee_data, salary_evo),
            year,
            month,
            planned_data_all_months,
            actual_data_all_months,
            list(saisies_res.data or []),
            bornes=bornes_du_bulletin(year, month, sortie=sortie_du_contrat),
        )
        alerte_apres_sortie = planning_apres_sortie.alerte_planning_apres_sortie(
            jours_apres_sortie, sortie_du_contrat, year, month, fenetre_variables.fin
        )
        alerte_heures_sur_arret = alerte_heures_ecartees(
            heures_sur_arret.jours,
            min(date(year, month, 1), fenetre_variables.debut),
            max(date(year, month, last_day), fenetre_variables.fin),
        )
        alerte_subrogation = alerte_arrets_contradictoires(
            absences_rows, date(year, month, 1), date(year, month, last_day)
        )
        # Mi-temps thérapeutique : ce que le bulletin a payé et retenu (TPT-b).
        alerte_mi_temps = alerte_mi_temps_paye(mi_temps_par_mois.get((year, month)))
        # Jours du mi-temps sans rien au réel : 50 % retenus par défaut, nommés.
        alerte_mi_temps_non_saisi = alerte_mi_temps_sans_saisie(mi_temps_par_mois.get((year, month)))
        # Un « Arrêt maladie » posé au calendrier sans demande est retenu sans
        # maintien ni IJSS : on le dit, sans créer la demande à sa place.
        alerte_arret_sans_type = alerte_arret_sans_demande(
            planned_data_all_months,
            absences_rows,
            date(year, month, 1),
            date(year, month, last_day),
        )
        # L'effectif des seuils de l'année du bulletin, saisi par la
        # gestionnaire ; jamais le nombre de comptes sans le dire.
        effectif_de_l_annee = effectif_retenu(company_data, year)
        alerte_effectif_annee = alerte_effectif(effectif_de_l_annee)

        # Option société : les heures se compensent entre semaines sur la
        # fenêtre, comme Gaëlle le fait chez Colorplast — semaines négatives
        # comprises. Le manque que les heures sup ne couvrent pas est retenu
        # sur les derniers jours manqués (spec 2026-09-22, qui corrige celle
        # du 21/09 où rien n'était retenu). Jamais pour un temps partiel : ses
        # heures au-delà du contrat sont des heures complémentaires, que la
        # compensation payait une seconde fois en heures sup (10/10/2026).
        alerte_semaine_a_zero = None
        alertes_conge_parental = alertes_conge_parental_entre_bulletins(
            employee_id, year, month, absences_rows, planned_data_all_months, contract_period_id
        )
        if option_active(company_data) and s_applique_au_contrat(duree_hebdo):
            contrat_compensation = bornes_du_contrat(
                debut_du_contrat_en_cours(employee_data), resolve_date_sortie(employee_data)
            )
            alerte_semaine_a_zero = alerte_semaines_a_zero(
                planned_data_all_months,
                actual_data_all_months,
                (fenetre_variables.debut, fenetre_variables.fin),
                contrat=contrat_compensation,
            )
            evenements_compenses, compensation_semaines = appliquer_aux_mois(
                {
                    (year, month): payroll_events_list,
                    (prev_year, prev_month): payroll_events_prev_list,
                },
                planned_data_all_months,
                actual_data_all_months,
                duree_hebdo,
                (fenetre_variables.debut, fenetre_variables.fin),
                # Mêmes bornes que le bulletin : hors contrat, rien ne compte.
                contrat=contrat_compensation,
            )
            payroll_events_list = evenements_compenses[(year, month)]
            payroll_events_prev_list = evenements_compenses[(prev_year, prev_month)]
            payroll_events_json["calendrier_analyse"] = payroll_events_list
            payroll_events_M_minus_1["calendrier_analyse"] = payroll_events_prev_list
            saisies_data["compensation_semaines"] = compensation_semaines.resume()

        # Compteur de modulation reporté (réglage de la société, Cartol) : le
        # bilan des semaines de la fenêtre, lu par le compteur du moteur. Rien
        # pour les autres sociétés, ni pour un temps partiel.
        from app.modules.modulation.application.payroll_hook import (
            bilan_du_compteur_reporte,
        )
        from app.modules.modulation.domain.compteur_reporte import (
            CLE_BILAN_DES_SEMAINES,
        )

        try:
            contrat_en_cours = bornes_du_contrat(
                debut_du_contrat_en_cours(employee_data), resolve_date_sortie(employee_data)
            )
            bilan_modulation = bilan_du_compteur_reporte(
                company_id,
                employee_id,
                planned_data_all_months,
                actual_data_all_months,
                (fenetre_variables.debut, fenetre_variables.fin),
                float(duree_hebdo or 0.0),
                contrat=contrat_en_cours,
                duree_par_lundi=seuils_dates,
                temps_partiel=temps_partiel_du_mois(
                    fiche_entiere,
                    year,
                    month,
                    entree=contrat_en_cours[0],
                    sortie=contrat_en_cours[1],
                    contract_period_id=contract_period_id,
                ),
            )
        except Exception:
            # Réglage illisible : le compteur du moteur le relit ; s'il est au
            # compteur reporté, il refuse de calculer sans son bilan (réessayer).
            logger.warning("Bilan du compteur de modulation non calculé", exc_info=True)
            bilan_modulation = {"non_lu": True}
        if bilan_modulation is not None:
            if not bilan_modulation.get("non_lu"):
                from app.modules.modulation.domain.compteur_reporte import (
                    repos_de_modulation_non_comptes,
                )

                perdus = repos_de_modulation_non_comptes(
                    planned_data_all_months,
                    absences_rows or [],
                    (fenetre_variables.debut, fenetre_variables.fin),
                    contrat=bornes_du_contrat(
                        debut_du_contrat_en_cours(employee_data), resolve_date_sortie(employee_data)
                    ),
                )
                if perdus:
                    bilan_modulation["repos_non_comptes"] = [d.isoformat() for d in perdus]
            saisies_data[CLE_BILAN_DES_SEMAINES] = bilan_modulation

        # Arrêt arrivé après la validation du bulletin précédent : il passe sur
        # ce bulletin, avec ses vraies dates, comme chez Quadra et au cabinet
        # (retour d'Elsa du 26/11). Et l'inverse : un jour déjà repris par le
        # bulletin suivant n'est pas recompté si ce bulletin-ci est régénéré.
        report_des_arrets = _report_des_arrets(
            supabase,
            employee_id,
            year,
            month,
            forfait_jours=False,
            company_data=company_data,
            planned_calendar_du_mois=(db_data_map.get((year, month)) or {}).get(
                "planned_calendar"
            ),
            saisies=saisies_lues,
            heures_par_jour=float(duree_hebdo or 35.0) / 5.0,
        )
        payroll_events_list = arrets_reportes.appliquer_le_report_aux_evenements(
            payroll_events_list, payroll_events_prev_list, report_des_arrets, year, month
        )
        # Le moteur en lit les jours repris par le bulletin suivant (trace) et les alertes.
        saisies_data.update(report_des_arrets.vers_les_saisies())
        payroll_events_json["calendrier_analyse"] = payroll_events_list

        # Le cache posé à l'enregistrement du planning compte sur le mois
        # civil ; les paniers d'équipe suivent la fenêtre des variables. On
        # recalcule ici sur la bonne fenêtre plutôt que de relire le cache.
        from app.modules.planning.application.shift_payroll_aggregation import (
            aggregate_shift_payroll_metrics,
        )

        try:
            summary = aggregate_shift_payroll_metrics(
                str(employee_id),
                year,
                month,
                company_id=str(company_id),
                start=fenetre_variables.debut,
                end=fenetre_variables.fin,
            )
        except Exception as agg_exc:  # le bulletin ne tombe pas pour un panier
            logger.warning("Agrégation postes indisponible : %s", agg_exc)
            from app.modules.payroll.engine.replis import CODE_REPLI_PRIMES_POSTES, noter_repli

            noter_repli(CODE_REPLI_PRIMES_POSTES)
            current_schedule = db_data_map.get((year, month)) or {}
            payroll_events_raw = current_schedule.get("payroll_events") or {}
            summary = (
                payroll_events_raw.get("shift_payroll_summary")
                if isinstance(payroll_events_raw, dict)
                else None
            )
        if isinstance(summary, dict) and summary:
            saisies_data["shift_payroll_summary"] = summary

        # Une seule fonction range les saisies, pour les deux générateurs (audit du 17/11).
        net_a_payer_only_correction_total, reports_nap_negatif = ranger_les_saisies(
            saisies_res.data, saisies_data, company_data
        )

        # Déclarées depuis le bulletin, les heures sup font foi : elles seules
        # comptent, une autre saisie d'heures du mois ne s'y ajoute pas.
        saisies_data.update(heures_sup_saisies_du_mois(saisies_res.data))

        if expense_reports_res.data:
            log_payroll_debug(logger, f'DEBUG [Generator] - Ajout de {len(expense_reports_res.data)} note(s) de frais aux saisies.')
            # Hors montant net social, sauf réglage de la société (Colorplast, S27).
            notes_dans_mns = notes_de_frais_dans_le_mns(company_data)
            for expense in expense_reports_res.data:
                expense_entry = entree_de_note_de_frais(expense, dans_le_mns=notes_dans_mns)
                saisies_data["primes"].append(expense_entry)
                log_payroll_debug(logger, f'DEBUG [Generator] - Note de frais ajoutée: {expense_entry}')

        # Les avances et acomptes du module « Avances » (`salary_advances`) ne
        # passent pas par le moteur : l'enrichissement d'après enregistrement les
        # retient du net à payer, une fois, comme au forfait jours. Le moteur les
        # retirait aussi, en ligne « Remboursement prêt salarié » : 800 € d'avance
        # faisaient perdre 1 600 € au net (audit du 04/10/2026, vérifié en bac à
        # sable). Seuls les acomptes et corrections nettes saisis en variables du
        # mois restent ici.
        saisies_data["acompte"] = net_a_payer_only_correction_total
        # Jours repoussés du mois précédent : le moteur ne les dit « non retenus »
        # que si le bulletin du mois précédent ne les a pas retenus.
        saisies_data["bulletin_precedent"] = (
            bulletin_precedent_pour_le_moteur(employee_id, year, month, contract_period_id)
            if absence_non_remuneree_avant_le_mois(
                planned_data_all_months, fenetre_variables.debut, year, month
            )
            else None
        )
        if reports_nap_negatif:
            saisies_data[CLE_REPORTS_NAP_NEGATIF] = reports_nap_negatif

        # Prime de partage de la valeur : primes déjà versées dans l'année,
        # rémunération des 12 mois d'avant, accord d'intéressement. Lu seulement
        # quand le mois a une PPV (cf. `ppv_donnees`).
        from app.modules.payroll.documents.ppv_donnees import (
            CLE_SAISIES as CLE_SAISIES_PPV,
            donnees_ppv_du_mois,
        )

        donnees_ppv = donnees_ppv_du_mois(
            supabase, employee_id, year, month, company_data, saisies_res.data or []
        )
        if donnees_ppv is not None:
            saisies_data[CLE_SAISIES_PPV] = donnees_ppv

        previous_cumuls_data = (
            (cumuls_res.data or {}).get("cumuls") if cumuls_res else None
        )
        # Les cumuls du mois d'avant tels que lus : leur empreinte, posée sur le
        # bulletin, dira s'il a été recalculé depuis (voir empreinte_entrees.py).
        cumuls_lus_au_mois_precedent = (
            bac_a_sable.cumuls_precedents if bac_a_sable is not None else previous_cumuls_data
        )
        if bac_a_sable is not None:
            # Bac à sable : le passé vient de l'appelant, la chaîne de la base
            # n'est ni la source ni la destination.
            previous_cumuls_data = cumuls_de_depart(bac_a_sable, year)
        elif not previous_cumuls_data:
            # Absent ou vide (`{}` : ligne de planning créée sans bulletin).
            # Un cumul absent ne vaut pas zéro : il fausserait en silence la
            # régularisation progressive de la réduction générale, les tranches
            # Agirc-Arrco, le plafond d'exonération des heures sup et la base du
            # dixième des congés. Seul le tout premier bulletin d'un salarié a le
            # droit de partir de zéro.
            raison = raison_de_cumul_manquant(
                str(company_id), employee_id, year, month, cumul_trouve=False
            )
            if raison and not (isinstance(raison, RepriseNonPosee) and depart_a_zero):
                raise HTTPException(status_code=422, detail=detail_du_refus(raison))
            if raison:
                alerte_depart_zero = alerte_depart_a_zero(depart_a_zero)
            previous_cumuls_data = cumuls_de_depart(BacASable(), year)
        # Premier mois d'un contrat : les cumuls du mois d'avant sont ceux d'un
        # autre contrat (réembauche, CDD successifs). La réduction générale,
        # l'indemnité de fin de CDD et les congés repartent avec le contrat.
        previous_cumuls_data = cumuls_precedents_du_contrat(
            previous_cumuls_data,
            employee_data,
            year,
            month,
            cumuls_de_depart(BacASable(), year),
        )
        from app.modules.payroll.infrastructure.reference_dixieme import preparer_cumuls_dixieme

        previous_cumuls_data = preparer_cumuls_dixieme(
            supabase, employee_data, str(company_id), year, month, previous_cumuls_data,
            contract_period_id=contract_period_id,
        )

        # --- ÉTAPE 3 : ÉCRIRE LES FICHIERS TEMPORAIRES ET EXÉCUTER ---

        # Un dossier propre à cette génération (voir dossier_de_travail.py).
        employee_path = nouveau_dossier_de_travail(employee_folder_name)
        dossier_de_travail = employee_path
        sub_dirs = [
            "evenements_paie",
            "saisies",
            "cumuls",
            "bulletins",
            "calendriers",
            "horaires",
        ]
        for sub_dir in sub_dirs:
            (employee_path / sub_dir).mkdir(parents=True, exist_ok=True)
            dirs_to_cleanup.append(employee_path / sub_dir)
        dirs_to_cleanup.append(employee_path)

        def write_temp_json(path: Path, data: dict):
            path.write_text(
                json.dumps(data, indent=2, ensure_ascii=False, default=str),
                encoding="utf-8",
            )
            files_to_cleanup.append(path)

        contrat_json_content = {
            "employee_id": employee_id,
            "salarie": {
                # Nom d'usage prioritaire sur le bulletin (pratique paie) ; la DSN
                # garde le nom de naissance (dsn_export lit la base, pas ce fichier).
                "nom": employee_data.get("nom_usage") or employee_data.get("last_name"),
                "prenom": employee_data.get("first_name"),
                "nir": employee_data.get("nir"),
                "date_naissance": employee_data.get("date_naissance"),
                "lieu_naissance": employee_data.get("lieu_naissance"),
                "nationalite": employee_data.get("nationalite"),
                "sexe": employee_data.get("sexe"),
                "matricule": employee_data.get("matricule"),
                "mode_paiement": employee_data.get("salary_payment_method"),
                "adresse": _parse_if_json_string(employee_data.get("adresse")),
                "coordonnees_bancaires": _parse_if_json_string(
                    employee_data.get("coordonnees_bancaires")
                ),
            },
            "contrat": {
                "date_entree": employee_data.get("hire_date"),
                "seniority_reference_date": employee_data.get(
                    "seniority_reference_date"
                ),
                **neutralisation_de_l_anciennete(absences_rows, year, month, employee_data),
                "prior_service_months": employee_data.get("prior_service_months"),
                "type_contrat": employee_data.get("contract_type"),
                "date_conclusion_contrat": employee_data.get(
                    "date_conclusion_contrat"
                ),
                "date_debut_execution": employee_data.get("date_debut_execution"),
                "date_fin_contrat": employee_data.get("contract_end_date"),
                "date_sortie": resolve_date_sortie(employee_data),
                "statut": employee_data.get("statut"),
                "is_forfait_jour": bool(employee_data.get("is_forfait_jour")),
                "emploi": employee_data.get("job_title"),
                # Période d'essai active, jointe depuis trial_periods.
                "periode_essai": employee_data.get("trial_period"),
                "temps_travail": _build_temps_travail_payload(employee_data),
            },
            "remuneration": {
                "salaire_de_base": _parse_if_json_string(
                    employee_data.get("salaire_de_base")
                ),
                "classification_conventionnelle": normalize_classification_for_payroll(
                    _parse_if_json_string(
                        employee_data.get("classification_conventionnelle")
                    )
                ),
                "convention_collective": build_convention_collective_payload(
                    employee_data,
                    company_data,
                    # La convention de la société en vigueur à la fin du mois.
                    a_la_date=fin_du_mois(year, month),
                ),
                "elements_variables": _parse_if_json_string(
                    employee_data.get("elements_variables")
                ),
                "avantages_en_nature": _parse_if_json_string(
                    employee_data.get("avantages_en_nature")
                )
                or {},
            },
            "specificites_paie": resolve_monthly_specificites(
                _parse_if_json_string(employee_data.get("specificites_paie")) or {},
                year,
                month,
            ),
        }
        if not isinstance(contrat_json_content.get("contrat"), dict):
            raise HTTPException(
                status_code=400,
                detail=(
                    "Les données contractuelles du collaborateur sont incomplètes. "
                    "Complétez sa fiche employé (contrat, rémunération, temps de travail)."
                ),
            )
        # Dernier mois d'un CDD : ce qu'un contrat précédent a laissé dans le cumul
        # sort de la base de l'indemnité de fin de contrat (L1243-8 ; audit du
        # 03/11/2026, F 2).
        # Le bulletin d'un contrat rangé [D3] garde le cumul de son contrat.
        base_precarite = base_precarite_du_bulletin(
            {**employee_data, "id": employee_data.get("id") or employee_id},
            year,
            month,
            supabase,
            contrat_range=bool(contract_period_id),
        )
        if base_precarite is not None:
            contrat_json_content["contrat"]["cumul_avant_le_contrat"] = base_precarite
        log_payroll_debug(logger, '\n' + '=' * 30 + ' DEBUG contrat.json ' + '=' * 30)
        try:
            specificites = contrat_json_content.get("specificites_paie")
            log_payroll_debug(logger, f"DEBUG [Generator]: Type de 'specificites_paie' après parsing: {type(specificites)}")
            log_payroll_debug(logger, f"DEBUG [Generator]: Clé 'specificites_paie' (brut): {specificites}")
            log_payroll_debug(logger, 'DEBUG [Generator]: Contenu FINAL qui sera écrit dans contrat.json:')
            log_payroll_debug(logger, json.dumps(contrat_json_content, indent=2, ensure_ascii=False, default=str))
        except Exception as e:
            logger.warning(f'DEBUG [Generator]: ERREUR LORS DU DEBUG PRINT: {e}')
        log_payroll_debug(logger, '=' * 80 + '\n')

        from app.modules.employee_loans.application.payroll_integration import (
            inject_loan_benefit_in_kind,
        )

        contrat_json_content = inject_loan_benefit_in_kind(
            contrat_json_content, employee_id, year, month
        )

        # Le salaire du mois, lu avant l'activité partielle (voir plus haut).
        if salary_evo:
            remuneration = contrat_json_content.setdefault("remuneration", {})
            if salary_evo.get("salaire_de_base"):
                remuneration["salaire_de_base"] = salary_evo["salaire_de_base"]
            if salary_evo.get("evolution_salaire_mois"):
                remuneration["evolution_salaire_mois"] = salary_evo[
                    "evolution_salaire_mois"
                ]

        write_temp_json(employee_path / "contrat.json", contrat_json_content)

        # Isolation par génération : écrit dans le dossier de l'employé plutôt que
        # dans le fichier partagé data/entreprise.json (concurrence multi-tenant).
        jei_settings = get_jei_settings_raw(str(company_id))
        from app.modules.prime_anciennete_settings.application.queries import (
            get_prime_anciennete_overrides_for_payslip,
        )

        prime_anciennete_overrides = get_prime_anciennete_overrides_for_payslip(
            str(company_id)
        )
        jei_bloc = {
            "enabled": jei_settings.jei_enabled,
            "date_creation_etablissement": (
                jei_settings.date_creation_etablissement.isoformat()
                if jei_settings.date_creation_etablissement
                else None
            ),
            "taux_exoneration": jei_settings.taux_exoneration,
        }

        entreprise_json_path = employee_path / "entreprise.json"
        entreprise_json_content = {
            "_commentaire": "Ce fichier est généré dynamiquement à chaque cycle de paie.",
            "entreprise": {
                "identification": {
                    "raison_sociale": company_data.get("raison_sociale")
                    or company_data.get("company_name"),
                    "siren": company_data.get("siren"),
                    "nic": company_data.get("nic"),
                    "siret": company_data.get("siret"),
                    "naf_ape": company_data.get("naf_ape")
                    or company_data.get("code_naf"),
                    "forme_juridique": company_data.get("legal_form"),
                    "adresse": {
                        "rue": company_data.get("adresse_rue"),
                        "code_postal": company_data.get("adresse_code_postal"),
                        "ville": company_data.get("adresse_ville"),
                    },
                },
                "parametres_paie": {
                    "idcc": company_data.get("idcc"),
                    "effectif": effectif_de_l_annee.valeur,
                    "periode_de_paie": {
                        "jour_de_fin": company_data.get("paie_jour_de_fin", 4),
                        "occurrence": (
                            company_data.get("paie_occurrence")
                            if company_data.get("paie_occurrence") is not None
                            else -2
                        ),
                    },
                    # Fenêtre des variables réellement retenue pour ce mois
                    # (surcharge de la gestionnaire de paie, sinon la règle
                    # ci-dessus). Le moteur s'en sert pour les heures sup ; le
                    # reste du bulletin suit le mois civil.
                    "periode_variables": {
                        "debut": fenetre_variables.debut.isoformat(),
                        "fin": fenetre_variables.fin.isoformat(),
                        "origine": fenetre_variables.origine,
                        **(
                            {"fin_societe": fenetre_societe.fin.isoformat()}
                            if fenetre_variables.fin != fenetre_societe.fin
                            else {}
                        ),
                    },
                    "taux_specifiques": {
                        "taux_at_mp": company_data.get("taux_at_mp"),
                        "taux_versement_mobilite": company_data.get("taux_vm"),
                        "taux_fnal": company_data.get("taux_fnal"),
                        "taux_assurance_chomage": (company_data.get("settings") or {}).get(
                            "taux_assurance_chomage"
                        ),
                    },
                    "jei": jei_bloc,
                    "prime_anciennete": prime_anciennete_overrides or None,
                    "jour_solidarite": (company_data.get("settings") or {}).get(
                        "jour_solidarite"
                    ),
                    # CP-MAINT : posé seulement au réglage « maintien chaque mois ».
                    **parametres_de_valorisation(company_data),
                    **parametres_de_retenue(company_data),
                    # Quand payer — indépendant de la date à laquelle la
                    # gestionnaire de paie arrête les variables.
                    "date_paiement": (company_data.get("settings") or {}).get(
                        "date_paiement"
                    ),
                },
            },
        }
        logger.info('\n' + '=' * 20 + ' DEBUG: Contenu généré pour entreprise.json ' + '=' * 20)
        log_payroll_debug(logger, json.dumps(entreprise_json_content, indent=2, default=str))
        log_payroll_debug(logger, '=' * 80 + '\n')

        write_temp_json(entreprise_json_path, entreprise_json_content)
        # Le planning du mois, où les jours du mi-temps thérapeutique qui paient
        # du temps sont marqués : le moteur les compte comme couverts (un mois
        # entier de mi-temps n'est pas une absence intégrale, relecture du 06/12).
        write_temp_json(
            employee_path / "calendriers" / f"{month:02d}.json",
            marquer_les_jours_payes(
                (db_data_map.get((year, month)) or {}).get("planned_calendar"),
                prevu_a_analyser,
                year,
                month,
            ),
        )
        # Le planning des deux mois voisins, déjà lu : l'horaire d'un mois
        # d'entrée ou de sortie se lit parfois chez eux (entrée le 28 : le jeudi
        # et le vendredi de la semaine sont en octobre ; cf. `heures_prevues`).
        # Leurs jours du mi-temps qui ont payé du temps sont marqués aussi : un
        # mois précédent tout en mi-temps est un mois payé (jours repoussés,
        # `calcul_brut._mois_precedent_paye`, décision du 07/12).
        for voisin in dates_to_process:
            if (voisin["year"], voisin["month"]) == (year, month):
                continue
            write_temp_json(
                employee_path / "calendriers" / f"{voisin['month']:02d}.json",
                marquer_les_jours_payes(
                    (db_data_map.get((voisin["year"], voisin["month"])) or {}).get(
                        "planned_calendar"
                    ),
                    prevu_a_analyser,
                    voisin["year"],
                    voisin["month"],
                ),
            )
        # Réel BRUT, sans le filet des heures sur arrêt. `payslip_run_heures`
        # ne le relit que sous la clé `calendrier`, qu'aucune ligne n'a en base
        # (toutes ont `calendrier_reel`) : chemin mort aujourd'hui. La prime
        # d'ancienneté ne le lit plus (26/11, `temps_travail_mois`). S'il
        # revivait, il contournerait le filet : il faudrait lui passer le réel filtré.
        write_temp_json(
            employee_path / "horaires" / f"{month:02d}.json",
            (db_data_map.get((year, month)) or {}).get("actual_hours") or {},
        )

        write_temp_json(
            employee_path / "evenements_paie" / f"{month:02d}.json", payroll_events_json
        )
        write_temp_json(
            employee_path / "evenements_paie" / f"{prev_month:02d}.json",
            payroll_events_M_minus_1,
        )
        write_temp_json(employee_path / "saisies" / f"{month:02d}.json", saisies_data)
        write_temp_json(
            employee_path / "cumuls" / f"{prev_month:02d}.json", previous_cumuls_data
        )

        engine_root = payroll_engine_root()
        from app.modules.payroll.documents.payslip_run_heures import (
            run_payslip_generation_heures,
        )

        payslip_json_data = run_payslip_generation_heures(
            employee_path,
            year,
            month,
            engine_root,
            company_id=str(company_id),
            employee_id=str(employee_id),
            persister=bac_a_sable is None,
            contract_period_id=contract_period_id,
        )

        from app.modules.modulation.application.payroll_hook import (
            ModulationPayrollResult,
            enrich_payroll_events_metadata,
        )

        mod_block = payslip_json_data.get("modulation_account") if isinstance(
            payslip_json_data, dict
        ) else None
        mod_result = None
        if mod_block:
            mod_result = ModulationPayrollResult(
                hs_realisees=float(mod_block.get("hs_realisees") or 0),
                hs_credited=float(mod_block.get("hs_credited") or 0),
                hs_paid=float(mod_block.get("hs_paid") or 0),
            )
        payroll_events_json = enrich_payroll_events_metadata(
            payroll_events_json,
            payroll_events_list,
            mod_result,
        )

        if ijss_tracking_meta:
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["ijss_tracking"] = ijss_tracking_meta

        if alertes_de_repli_generateur and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = fusionner_replis(
                payslip_json_data.get("alertes_baremes"), alertes_de_repli_generateur
            )
        alertes_doublons = alertes_de_doublon_de_prime(saisies_res.data or [])
        # Paniers : jours sans heure d'arrivée relus au calendrier, montant changé
        # sans le nombre (L19, 27/11). Non bloquant.
        try:
            alertes_doublons += alertes_des_paniers_du_mois(
                str(company_id), str(employee_id), year, month, saisies_res.data or []
            )
        except Exception as exc_paniers:  # noqa: BLE001 — dit sur le bulletin, jamais bloquant
            logger.warning("Alertes de paniers non calculées : %s", exc_paniers)
            alertes_doublons.append(alerte_paniers_non_verifiee())
        if alertes_doublons and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                *alertes_doublons,
            ]
        if alerte_apres_sortie and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                alerte_apres_sortie,
            ]
        if alerte_heures_sur_arret and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                alerte_heures_sur_arret,
            ]
        if alerte_subrogation and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                alerte_subrogation,
            ]
        for alerte_du_mi_temps in (alerte_mi_temps, alerte_mi_temps_non_saisi):
            if alerte_du_mi_temps and isinstance(payslip_json_data, dict):
                payslip_json_data = dict(payslip_json_data)
                payslip_json_data["alertes_baremes"] = [
                    *(payslip_json_data.get("alertes_baremes") or []),
                    alerte_du_mi_temps,
                ]
        if alerte_arret_sans_type and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                alerte_arret_sans_type,
            ]
        if alerte_activite_partielle and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                alerte_activite_partielle,
            ]
        from app.modules.activite_partielle.application.service import (
            avec_les_jours_d_activite_partielle,
        )

        payslip_json_data = avec_les_jours_d_activite_partielle(payslip_json_data, saisies_res.data)
        if alerte_effectif_annee and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                alerte_effectif_annee,
            ]
        if alertes_conge_parental and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                *alertes_conge_parental,
            ]
        if alerte_semaine_a_zero and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                alerte_semaine_a_zero,
            ]
        alerte_franchissement = alerte_franchissement_seuil(company_data, year)
        if alerte_franchissement and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                alerte_franchissement,
            ]
        if alerte_depart_zero and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                alerte_depart_zero,
            ]
            payslip_json_data[CLE_DEPART_A_ZERO] = dict(depart_a_zero)
        if alerte_sans_pointage and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                alerte_sans_pointage,
            ]
        # Ce que la fiche oublie (prévoyance que la loi impose, mutuelle…) : le
        # bulletin le dit (posé par la commande, voir alertes_d_entree.py).
        alertes_fiche = [] if bac_a_sable else alertes_d_entree_courantes()
        if alertes_fiche and isinstance(payslip_json_data, dict):
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                *alertes_fiche,
            ]

        from app.modules.payroll.application.empreinte_entrees_service import (
            poser_empreinte_depuis_lectures,
        )

        # Les pièces lues pour ce calcul : l'empreinte d'entrée, puis
        # l'empreinte complémentaire du bulletin enregistré, partent d'elles.
        lectures_du_calcul = dict(
            year=year,
            month=month,
            calendriers=db_data_map,
            absences=absences_rows,
            saisies=saisies_lues,
            employee=employee_data,
            company=company_data,
            notes_de_frais=(expense_reports_res.data or []) if expense_reports_res else [],
            # Celle de la société : c'est elle que la relecture de l'empreinte
            # recalcule ; la date de sortie est déjà dans la fiche hachée.
            fenetre_variables={
                "debut": fenetre_societe.debut.isoformat(),
                "fin": fenetre_societe.fin.isoformat(),
            },
        )
        payslip_json_data = poser_empreinte_depuis_lectures(
            payslip_json_data if isinstance(payslip_json_data, dict) else {},
            **lectures_du_calcul,
        )
        from app.modules.payroll.domain.empreinte_entrees import (
            empreinte_cumuls,
            poser_empreinte_cumuls,
        )

        payslip_json_data = poser_empreinte_cumuls(
            payslip_json_data, empreinte_cumuls(cumuls_lus_au_mois_precedent)
        )

        new_cumuls_path = employee_path / "cumuls" / f"{month:02d}.json"
        new_cumuls_json = (
            json.loads(new_cumuls_path.read_text(encoding="utf-8"))
            if new_cumuls_path.exists()
            else {}
        )
        files_to_cleanup.append(new_cumuls_path)

        if bac_a_sable is not None:
            # Bac à sable : rien n'est persisté — ni storage, ni `payslips`, ni
            # cumuls, ni repos compensateur, ni prêts. Le bulletin et ses cumuls
            # sont rendus à l'appelant, qui chaîne lui-même ses mois.
            files_to_cleanup.append(employee_path / "bulletins" / f"Bulletin_{employee_folder_name}_{month:02d}-{year}.pdf")
            from app.modules.payroll.engine.controles_convention import (
                avertissements_de_generation,
            )
            from app.modules.payslips.infrastructure.payslip_list_meta import (
                montants_du_bulletin,
            )

            return {
                "status": "success",
                "message": "Bulletin calculé en bac à sable : rien n'a été écrit.",
                "download_url": None,
                "payslip_id": None,
                "payslip_data": payslip_json_data,
                "cumuls": new_cumuls_json,
                "warnings": avertissements_de_generation(payslip_json_data),
                **montants_du_bulletin(payslip_json_data),
            }

        # Un hash par partie (mutuelle, congés, départ, salaire daté…), lu après
        # le calcul : il dira ce qui a changé depuis. Pas en bac à sable.
        from app.modules.payroll.application.empreinte_entrees_service import (
            poser_empreinte_complementaire_depuis_lectures,
        )

        payslip_json_data = poser_empreinte_complementaire_depuis_lectures(
            payslip_json_data, **lectures_du_calcul
        )
        # Un mois passé relit la fiche d'aujourd'hui : on le dit quand elle a changé.
        from app.modules.payroll.application.empreinte_entrees_service import (
            alerte_mois_passe_fiche_du_jour,
        )

        alerte_mois_passe = (
            None
            if contract_period_id
            else alerte_mois_passe_fiche_du_jour(
                payslip_json_data, employee_id=str(employee_id), year=year, month=month
            )
        )
        if alerte_mois_passe:
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                alerte_mois_passe,
            ]
        # Plafond annuel d'exonération des trajets domicile-travail : une alerte,
        # jamais un changement du bulletin ; même fonction aux deux générateurs.
        # Posée avant l'enregistrement : elle restait dans la seule réponse (A8).
        alertes_transport = alertes_plafond_transport(
            supabase, employee_id, employee_data, year, month
        )
        if alertes_transport:
            payslip_json_data = dict(payslip_json_data)
            payslip_json_data["alertes_baremes"] = [
                *(payslip_json_data.get("alertes_baremes") or []),
                *alertes_transport,
            ]

        # Le moteur imprime sous le nom du mois ; le bulletin d'un contrat rangé
        # est publié sous un nom à lui, distinct de l'autre bulletin du mois [D3].
        suffixe = suffixe_du_pdf(contract_period_id)
        local_pdf_path = (
            employee_path / "bulletins" / f"Bulletin_{employee_folder_name}_{month:02d}-{year}.pdf"
        )
        pdf_name = f"{local_pdf_path.stem}{suffixe}.pdf"
        pdf_remplace = chemin_enregistre(
            supabase, str(company_id), employee_id, year, month, contract_period_id
        )
        storage_path = chemin_horodate(str(company_id), employee_id, pdf_name)
        files_to_cleanup.append(local_pdf_path)
        # Le HTML imprimé, gardé à côté du PDF par le moteur (lot 43).
        files_to_cleanup.append(local_pdf_path.with_suffix(".html"))

        exiger_le_pdf_imprime(local_pdf_path)
        with open(local_pdf_path, "rb") as f:
            supabase.storage.from_("payslips").upload(
                path=storage_path, file=f.read(), file_options={"x-upsert": "true"}
            )

        signed_url_response = supabase.storage.from_("payslips").create_signed_url(
            storage_path, 3600, options={"download": pdf_name}
        )
        pdf_url = signed_url_response["signedURL"]

        payslip_upsert_result = (
            supabase.table("payslips")
            .upsert(
                {
                    "employee_id": employee_id,
                    "month": month,
                    "year": year,
                    "name": pdf_name,
                    "payslip_data": payslip_json_data,
                    "pdf_storage_path": storage_path,
                    "url": pdf_url,
                    "company_id": company_id,
                    "contract_period_id": contract_period_id,
                    # Date du dernier calcul (l'upsert ne la reposait pas) : les
                    # exports déjà faits du mois deviennent « à refaire ».
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                },
                on_conflict=CONFLIT_BULLETIN,
            )
            .execute()
        )

        payslip_id = None
        final_payslip_data = payslip_json_data
        if payslip_upsert_result.data:
            payslip_id = payslip_upsert_result.data[0].get("id")

            from app.modules.employee_loans.application.payroll_integration import (
                PdfRegenConfig,
                enrich_payslip_after_upsert,
            )
            from app.modules.payroll.documents.pdf_du_bulletin import html_imprime

            final_payslip_data = enrich_payslip_after_upsert(
                payslip_json_data,
                employee_id,
                year,
                month,
                payslip_id,
                pdf_regen=PdfRegenConfig(
                    employee_id=employee_id,
                    employee_folder_name=employee_folder_name,
                    company_id=str(company_id),
                    month=month,
                    year=year,
                    storage_path=storage_path,
                    pdf_name_suffix=suffixe,
                    html_imprime=html_imprime(local_pdf_path),
                ),
            )
            retirer_pdf_remplace(supabase, pdf_remplace, storage_path)

        # Les cumuls et le calendrier du mois sont ceux du contrat qui continue :
        # le bulletin d'un contrat rangé garde les siens dans son contenu [D3].
        if not contract_period_id:
            from app.modules.payroll.infrastructure.colonnes_paie_du_mois import (
                ecrire_colonnes_paie_du_mois,
            )

            # Attend la fin d'un enregistrement de calendrier en cours (PT409) : le
            # bulletin est déjà en base, ses cumuls ne doivent pas se perdre.
            ecrire_colonnes_paie_du_mois(
                supabase, employee_id, year, month,
                {"cumuls": new_cumuls_json, "payroll_events": payroll_events_json},
            )

        try:
            from app.modules.repos_compensateur.application.service import (
                recalculer_credits_repos_employe,
            )

            repos_a_jour = bool(recalculer_credits_repos_employe(employee_id, company_id, year))
        except Exception as cor_err:
            repos_a_jour = False
            logger.warning(f'[WARNING] COR recalc après génération bulletin: {cor_err}')
        if not repos_a_jour:
            # Le recalcul lit les bulletins écrits : il vient après l'écriture. Le
            # bulletin est déjà en base, l'alerte s'y ajoute.
            final_payslip_data = avec_repli(final_payslip_data, CODE_REPLI_REPOS_COMPENSATEUR)
            if payslip_id:
                try:
                    supabase.table("payslips").update({"payslip_data": final_payslip_data}).eq(
                        "id", payslip_id
                    ).execute()
                except Exception:
                    logger.exception("Alerte de repos compensateur non enregistrée sur le bulletin %s", payslip_id)


        from app.modules.payroll.engine.controles_convention import (
            avertissements_de_generation,
        )
        from app.modules.payslips.infrastructure.payslip_list_meta import (
            montants_du_bulletin,
        )

        rh_warnings = avertissements_de_generation(final_payslip_data)

        return {
            "status": "success",
            "message": "Bulletin généré avec succès.",
            "download_url": pdf_url,
            "payslip_id": payslip_id,
            "warnings": rh_warnings,
            **montants_du_bulletin(final_payslip_data),
        }

    except HTTPException:
        raise
    except LectureIndispensable as e:
        # Une donnée du bulletin n'a pas été lue : rien n'est calculé, la phrase
        # dit de réessayer (503, pas une erreur du logiciel).
        raise HTTPException(status_code=503, detail=str(e)) from e
    except PdfNonImprime as e:
        # Rien n'est enregistré : la phrase le dit, plutôt qu'un ancien PDF gardé.
        logger.exception("PDF du bulletin non imprimé")
        raise HTTPException(status_code=500, detail=str(e)) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        logger.exception("Exception")
        raise HTTPException(status_code=500, detail=MESSAGE_ERREUR_GENERATION)
    finally:
        for path in files_to_cleanup:
            try:
                if path.exists():
                    path.unlink()
            except Exception as e:
                logger.warning(f'Erreur lors du nettoyage du fichier {path}: {e}')
        for _ in range(2):
            for d in reversed(dirs_to_cleanup):
                try:
                    if d.exists() and d.is_dir() and not any(d.iterdir()):
                        d.rmdir()
                except Exception as e:
                    logger.warning(f'Erreur lors du nettoyage du dossier {d}: {e}')
        supprimer_dossier_de_travail(dossier_de_travail)
        fermer_collecte(jeton_replis)
