"""Parité des deux générateurs de bulletins : heures et forfait jours.

Le 17/11/2026, à Lyon, l'activité partielle était branchée dans le générateur des
heures et pas dans celui du forfait jours : jours chômés payés en entier, sans
alerte. Rien n'obligeait à tenir les deux chemins ensemble. Ce test le fait.

Il lit les appels de chaque générateur (sans les exécuter) et range chaque
étape de l'un des deux dans une liste :

- `COMMUNES` : appelée par les deux ; elle doit le rester ;
- `TROUS_DU_FORFAIT` : appelée côté heures seulement alors qu'elle concerne aussi
  le forfait jours ; en échec attendu strict tant que le trou existe ;
- `HEURES_SEULEMENT` / `FORFAIT_SEULEMENT` : propre à un chemin, avec sa raison.

Une étape nouvelle, ajoutée à un seul générateur, fait échouer
`test_toute_etape_d_un_seul_generateur_est_rangee` : il faut la brancher dans
l'autre, ou écrire ici en une phrase pourquoi elle ne le concerne pas.
Une ligne par étape, une phrase par ligne : quelques secondes par lot.

Congé parental d'éducation (26/11/2026) : même retenue et même ligne aux deux
générateurs, mais pas la même période. Aux heures, il est retenu au mois civil
alors que le sans solde suit la fenêtre des variables ; au forfait jours, qui n'a
qu'une période (celle du forfait), il la suit comme l'arrêt. D'où les deux étapes
propres aux heures ci-dessous (régularisations antérieures, jours entre deux
bulletins).
"""

from __future__ import annotations

import ast
import inspect
from types import ModuleType

import pytest

from app.modules.payroll.documents import (
    payslip_generator,
    payslip_generator_forfait,
    payslip_run_forfait,
    payslip_run_heures,
)

pytestmark = pytest.mark.unit


#: Fonctions du module qui regroupent des étapes d'un générateur, pour qu'un
#: autre écran lise les mêmes (10/12/2026 : l'écran d'avant paie prévoit le
#: compteur de modulation sur les jours du bulletin). Le test les lit comme
#: leurs étapes : une étape déplacée dans un regroupement reste gardée.
REGROUPEMENTS = {
    "jours_du_bulletin": "le calendrier des trois mois, tel que le bulletin le lit",
    "heures_sup_saisies_du_mois": "les heures sup saisies au mois, sous les clés du moteur",
    "mois_lus_par_le_bulletin": "les trois mois lus autour du bulletin",
}


def _appels_metier(module: ModuleType, fonction: str) -> set[str]:
    """Noms des fonctions de l'application appelées par `fonction`.

    Seuls comptent les appels à une fonction importée d'un module `app.` ou
    définie au niveau du module ; la plomberie (dict, json, Path, supabase…)
    et les petites fonctions locales sont ignorées.
    """
    arbre = ast.parse(inspect.getsource(module))
    importees: set[str] = set()
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.ImportFrom) and (noeud.module or "").startswith("app."):
            importees.update(alias.asname or alias.name for alias in noeud.names)
        if isinstance(noeud, ast.ImportFrom) and noeud.level and noeud.module:
            importees.update(alias.asname or alias.name for alias in noeud.names)
    du_module = {n.name for n in arbre.body if isinstance(n, ast.FunctionDef)}
    definitions = {n.name: n for n in arbre.body if isinstance(n, ast.FunctionDef)}

    def appels_de(cible: ast.FunctionDef, deja: set[str]) -> set[str]:
        trouves: set[str] = set()
        for noeud in ast.walk(cible):
            if not isinstance(noeud, ast.Call):
                continue
            f = noeud.func
            if isinstance(f, ast.Name) and f.id in REGROUPEMENTS and f.id in definitions:
                # Un regroupement d'étapes se lit comme ses étapes.
                if f.id not in deja:
                    trouves |= appels_de(definitions[f.id], deja | {f.id})
            elif isinstance(f, ast.Name) and (f.id in importees or f.id in du_module):
                trouves.add(f.id)
            elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in importees:
                # `planning_apres_sortie.ecarter_apres_la_sortie(...)`
                trouves.add(f.attr)
        return trouves

    cible = next(
        n for n in ast.walk(arbre) if isinstance(n, ast.FunctionDef) and n.name == fonction
    )
    appels = appels_de(cible, set())
    # Les classes (BacASable, FenetreVariables…) sont des données, pas des étapes.
    return {a for a in appels if not a[:1].isupper()} - {fonction}


CHEMINS = {
    "generateur": (
        (payslip_generator, "process_payslip_generation"),
        (payslip_generator_forfait, "process_payslip_generation_forfait"),
    ),
    "moteur": (
        (payslip_run_heures, "run_payslip_generation_heures"),
        (payslip_run_forfait, "run_payslip_generation_forfait"),
    ),
}

COMMUNES: dict[str, dict[str, str]] = {
    "generateur": {
        "fiche_du_mois": "la fiche du contrat du mois, et celle d'un contrat rangé",
        "resolve_date_sortie": "la date de sortie retenue (fin de contrat ou départ)",
        "payslip_employment_period_block_reason": "pas de bulletin hors du contrat",
        "variables_du_bulletin": "les saisies du mois du bulletin",
        "saisies_du_mois": "les saisies en mémoire du bac à sable",
        "alertes_plafond_transport": "plafond annuel des frais de transport : alerte (17/11)",
        "ranger_les_saisies": "primes, frais, participations, IJSS et acomptes saisis : une seule fonction (17/11)",
        "_stamp_source_absence_conges": "les absences validées du calendrier",
        "_report_des_arrets": "arrêt arrivé après la validation du bulletin précédent : repris à ses dates (Elsa, 26/11)",
        "_heures_sup_conjoncturelles_from_monthly_inputs": "les heures sup saisies au mois",
        "notes_de_frais_dans_le_mns": "le réglage des notes de frais",
        "entree_de_note_de_frais": "les notes de frais validées",
        "donnees_ppv_du_mois": "la prime de partage de la valeur",
        "raison_de_cumul_manquant": "un cumul absent ne vaut pas zéro",
        "detail_du_refus": "le refus structuré d'un cumul manquant",
        "alerte_depart_a_zero": "« générer quand même » depuis zéro",
        "cumuls_de_depart": "les cumuls du bac à sable",
        "cumuls_precedents_du_contrat": "premier mois d'un contrat : ses cumuls",
        "preparer_cumuls_dixieme": "la base du dixième des congés",
        "base_precarite_du_bulletin": "la base de l'indemnité de fin de CDD",
        "prepare_salary_evolution_for_payslip": "le salaire daté du mois",
        "fiche_au_salaire_du_mois": "la retenue d'activité partielle au salaire du mois (F6, 05/12)",
        "inject_loan_benefit_in_kind": "l'avantage d'un prêt",
        "normalize_classification_for_payroll": "la classification",
        "build_convention_collective_payload": "la convention collective",
        "resolve_monthly_specificites": "les spécificités de paie du mois",
        "get_jei_settings_raw": "le réglage JEI",
        "get_prime_anciennete_overrides_for_payslip": "le réglage de prime d'ancienneté",
        "effectif_retenu": "l'effectif des seuils de l'année",
        "alerte_effectif": "l'alerte d'effectif",
        "alerte_franchissement_seuil": "l'alerte de franchissement de seuil",
        "resoudre_fenetre_variables": "la fenêtre des variables de la société",
        "payroll_engine_root": "le dossier du moteur",
        "nouveau_dossier_de_travail": "un dossier par génération",
        "supprimer_dossier_de_travail": "le dossier effacé après",
        "ouvrir_collecte": "les replis notés pendant le calcul",
        "fermer_collecte": "fin de la collecte des replis",
        "fusionner_replis": "les replis sur le bulletin",
        "alertes_de_doublon_de_prime": "une prime saisie deux fois",
        "alertes_d_entree_courantes": "ce que la fiche oublie (prévoyance, mutuelle)",
        "poser_empreinte_depuis_lectures": "l'empreinte des entrées",
        "empreinte_cumuls": "l'empreinte des cumuls lus",
        "poser_empreinte_cumuls": "l'empreinte des cumuls sur le bulletin",
        "poser_empreinte_complementaire_depuis_lectures": "l'empreinte complémentaire",
        "alerte_mois_passe_fiche_du_jour": "un mois passé relu sur la fiche du jour",
        "avertissements_de_generation": "les avertissements rendus à l'écran",
        "montants_du_bulletin": "les montants rendus à l'écran",
        "suffixe_du_pdf": "le nom du PDF d'un contrat rangé",
        "chemin_enregistre": "le PDF remplacé",
        "chemin_horodate": "le chemin du nouveau PDF",
        "exiger_le_pdf_imprime": "pas de PDF imprimé : rien n'est enregistré (A3, 18/11)",
        "retirer_pdf_remplace": "l'ancien PDF retiré",
        "html_imprime": "le HTML imprimé gardé",
        "enrich_payslip_after_upsert": "prêts et avances après l'enregistrement",
        "ecrire_colonnes_paie_du_mois": "les cumuls du mois écrits",
        "noter_repli": "un repli de calcul noté",
        "_parse_if_json_string": "les colonnes JSON lues en texte",
        "is_forfait_jour": "la lecture du forfait jours",
        "lignes_du_calendrier": "l'activité partielle posée au calendrier (Lyon, 17/11)",
        "bornes_du_bulletin": "les jours d'activité partielle du bulletin : le mois civil, jusqu'à la sortie (02/12)",
        "alerte_arret_sans_demande": "arrêt posé au calendrier sans demande, ou sans type : alerte",
        "alerte_arrets_contradictoires": "subrogation contradictoire entre deux arrêts : alerte",
        "alerte_mi_temps_paye": "mi-temps thérapeutique : ce qui a été payé et retenu (TPT-b)",
        "alerte_mi_temps_sans_saisie": "mi-temps thérapeutique : jours sans rien au réel, 50 % retenus par défaut (06/12)",
        "ecarter_apres_la_sortie": "rien après la sortie (au forfait : pour l'activité partielle)",
        "date_de_sortie": "la date de sortie du planning",
        "alerte_planning_apres_sortie": "le planning laissé après la sortie est dit (17/11)",
        "variables_automatiques_avant_bulletin": "variables automatiques avant le bulletin, réglage de la société (17/11)",
        # CP-MAINT (06/12) : le réglage « maintien chaque mois » se lit aux deux générateurs.
        "parametres_de_valorisation": "réglage de valorisation des congés dans parametres_paie",
    },
    "moteur": {
        "baremes_de_l_annee": "les barèmes de l'année du bulletin",
        "controler_annee_des_baremes": "barèmes d'une autre année : alerte",
        "controler_baremes_sans_annee": "barèmes sans année : alerte",
        "controler_jour_solidarite": "la journée de solidarité",
        "definir_periode_de_paie": "la période de paie de la société",
        "bornes_mois_civil": "le mois civil du bulletin",
        "creer_calendrier_etendu": "le calendrier de la période",
        "frais_et_reintegration": "les frais professionnels au net, et leur part réintégrée",
        "panier_non_soumis_plafonne": "le panier non soumis au-delà du plafond Urssaf",
        "heures_et_taux": "indemnité d'activité partielle : heures et taux sur la ligne",
        "indemnite_au_net_horaire": "activité partielle d'un temps partiel : au plus le net horaire habituel (R5122-18, 07/12)",
        "net_horaire_habituel": "le net horaire d'un mois sans chômage, borne du temps partiel (R5122-18, relecture du 07/12)",
        "alerte_smic_de_l_activite_partielle": "SMIC des barèmes autre que celui de la table : ce qu'il a calculé, quoi faire (07/12)",
        "build_rappel_ijss_net_prime": "le rappel d'IJSS au net",
        "appliquer_exoneration_note_frais": "le plafond d'une note de frais",
        "lier_a_la_saisie": "la ligne liée à sa saisie",
        "est_une_ppv": "la PPV reconnue",
        "classer_ppv": "la PPV rangée (exonérée, imposable, cotisée)",
        "alerte_prime_soumise_imposee": "prime cotisée non imposable : alerte",
        "compute_participation_csg": "la CSG de la participation",
        "_extraire_arret_pour_maintien": "l'arrêt du mois pour le maintien",
        "poser_les_arrets_connus": "les arrêts enregistrés",
        "prefetch_jours_maintien_prime": "les jours maintenus des primes",
        "get_maintenance_settings": "le réglage du maintien",
        "poser_salaires_de_reference": "les salaires de référence des IJSS",
        "calculer_maintien": "le maintien de salaire",
        "signaler_repli": "un repli signalé sur le bulletin",
        "_appliquer_maintien_arret_maladie": "maintien et IJSS dans le brut et le net",
        "corriger_les_lignes_de_gain": "corrections des lignes de gain",
        "synchroniser_le_maintien": "maintien corrigé à la main",
        "ratio_plafond_periode": "le plafond de la sécurité sociale au prorata",
        "jours_maintenus_du_mois": "jours maintenus dans le plafond",
        "poser_la_mutuelle_du_conge_parental": "mutuelle d'un mois entier de congé parental (L22)",
        "calculer_cotisations": "les cotisations",
        "heures_retablies_par_les_rappels_de_maintien": "rappels de maintien et SMIC de référence",
        "signaler_rappels_de_maintien_en_prime_libre": "rappel de maintien saisi en prime : alerte",
        "calculer_exoneration_jei": "l'exonération JEI",
        "jei_applicable": "JEI ou réduction générale",
        "calculer_reduction_generale": "la réduction générale",
        "signaler_ecart_d_ouverture_au_premier_mois": "écart d'ouverture de la réduction",
        "corriger_les_lignes_de_cotisation": "corrections des cotisations",
        "ajouter_regularisations": "régularisations de cotisation",
        "calculer_net_et_impot": "le net et l'impôt",
        "comparer_taux_vm_entreprise": "le versement mobilité de la commune",
        "commune_entreprise_depuis_donnees": "la commune de la société",
        "creer_bulletin_final": "le bulletin",
        "creer_bulletin_sortie": "le bulletin de sortie",
        "poser_les_corrections_en_attente": "correction sans ligne : reste sur le bulletin",
        "mettre_a_jour_cumuls": "les cumuls du mois",
        "imprimer_le_bulletin": "le PDF",
        "fin_de_la_reprise_au_premier_mois": "premier mois après une reprise : absences déjà traitées (17/11)",
        "arrets_de_l_annee": "carence payée N jours par an : les arrêts de l'année (17/11)",
        "appliquer_les_arrets_reportes": "maintien et IJ de l'arrêt repris du bulletin précédent, sur ses seules dates, un bloc par arrêt (26/11)",
        "jours_reportes_maintenus": "les jours reportés maintenus gardent la prime d'ancienneté, les autres la retirent, à leur date (05/12)",
        "poser_la_trace": "les jours d'arrêt traités par le bulletin, pour le bulletin suivant (26/11)",
    },
}

TROUS_DU_FORFAIT: dict[str, dict[str, str]] = {
    # Tous comblés le 17/11 au soir. Une étape ajoutée aux heures seulement, qui
    # concerne aussi le forfait, s'inscrit ici en attendant d'être branchée.
    "generateur": {},
    "moteur": {},
}

HEURES_SEULEMENT: dict[str, dict[str, str]] = {
    "generateur": {
        "seuils_dates_du_mois": (
            "horaire daté (26/12) : seuils d'heures des semaines, le forfait jours n'en "
            "a pas (sa fiche du mois lit quand même la durée datée)"
        ),
        "marquer_les_jours_payes": "mi-temps thérapeutique : jours payés comptés couverts contre l'« absence intégrale du mois », qui n'existe qu'aux heures (calcul_brut)",
        "ecarter_heures_sur_arret": "heures pointées sur un arrêt : le forfait ne paie pas d'heures",
        "alerte_heures_ecartees": "idem, l'alerte des heures écartées",
        "appliquer_repli_sans_pointage_par_mois": "mois sans pointage : le forfait ne pointe pas",
        "alerte_mois_sans_pointage": "idem",
        "resolve_effective_weekly_hours_map": "modulation des heures hebdomadaires",
        "payroll_analyzer_analyser": "analyse des heures ; le forfait analyse ses jours dans le moteur",
        "regularisation_events_from_calendar": "régularisations d'heures d'un mois passé",
        "appliquer_le_report_aux_evenements": "arrêts repris du bulletin précédent : aux événements analysés ; au forfait, dans le moteur qui analyse ses jours",
        "marquer_les_regularisations_du_conge_parental": "idem : le forfait n'a pas de régularisation antérieure",
        "bulletin_precedent_pour_le_moteur": "fenêtre des variables du bulletin précédent : le forfait n'en a pas",
        "fin_au_depart": (
            "mois de sortie : la fenêtre des variables va jusqu'au départ ; le forfait n'a pas "
            "de fenêtre, sa période y va dans le moteur (A9, 18/11)"
        ),
        "absence_non_remuneree_avant_le_mois": "idem",
        "alertes_conge_parental_entre_bulletins": (
            "fenêtre des variables : le forfait n'en a pas, son congé parental suit "
            "la période du forfait comme l'arrêt, sans trou entre deux bulletins"
        ),
        "option_active": "compensation des heures entre semaines",
        "s_applique_au_contrat": "idem",
        "bornes_du_contrat": "idem",
        "debut_du_contrat_en_cours": "idem",
        "alerte_semaines_a_zero": "idem",
        "appliquer_aux_mois": "idem",
        "aggregate_shift_payroll_metrics": "heures de nuit et pauses du planning d'équipe",
        "est_declaration_bulletin": "heures sup déclarées depuis le bulletin",
        "enrich_payroll_events_metadata": "compteur de modulation",
        "est_au_compteur_reporte": (
            "sans solde retenu en entier au compteur de modulation reporté : heures "
            "seulement, le forfait jours n'a pas de compteur d'heures"
        ),
        "bilan_du_compteur_reporte": (
            "compteur de modulation reporté : heures seulement, le forfait jours "
            "n'a pas de compteur d'heures"
        ),
        "temps_partiel_du_mois": (
            "heures complémentaires d'un temps partiel au compteur de modulation : "
            "heures seulement, le forfait jours n'a pas de compteur d'heures"
        ),
        "repos_de_modulation_non_comptes": (
            "repos de modulation non comptés (10/12) : heures seulement, le forfait "
            "jours n'a pas de compteur d'heures"
        ),
        "recalculer_credits_repos_employe": "repos compensateur des heures sup",
        "avec_repli": "repli du repos compensateur",
        "_build_temps_travail_payload": "temps de travail en heures (le forfait a le sien)",
        "log_payroll_debug": "traces de mise au point",
        "run_payslip_generation_heures": "le moteur des heures",
    },
    "moteur": {
        "jour_couvert": "mi-temps thérapeutique : jours payés comptés couverts contre l'« absence intégrale du mois », qui n'existe qu'aux heures (calcul_brut)",
        "apply_modulation_hour_account_to_calendar": "compteur de récupération des heures sup",
        "finalize_modulation_payroll_application": "idem",
        "compute_pay_smoothing_gain": "lissage de la modulation",
        "etat_recuperation_du_bulletin": "pied du bulletin : compteur de récupération",
        "apply_cet_deposits_to_calendar": "CET en heures",
        "apply_cet_withdrawals_to_calendar": "idem",
        "apply_cet_cp_debits_for_payroll": "idem",
        "finalize_cet_payroll_application": "idem",
        "get_cet_settings_row": "idem",
        "etat_cet_du_bulletin": "idem",
        "get_company_planning_settings": "pauses payées du planning",
        "calculer_salaire_brut": "le brut en heures (le forfait a le sien)",
        "evenements_de_la_periode": "idem",
        "jours_prevus_autour_du_mois": "horaire d'un mois d'entrée ou de sortie",
        "poser_le_depart_du_mois": "le forfait passe par poser_le_depart_du_forfait",
        "heures_sup_saisies": "heures sup saisies",
        "heures_complementaires_declarees": "heures complémentaires d'un temps partiel au compteur",
        "_taux_majoration_hs": "majoration des heures sup",
        "_get_salaire_horaire_base": "taux horaire",
        "salaire_du_mois_complet": "complément d'absence intégrale en heures",
        "heures_remunerees_pour_la_reduction": (
            "SMIC de référence en heures ; le forfait le compte en jours (D. 241-7, IV), "
            "sans retenue jour par jour à rapprocher des heures du contrat"
        ),
        "saisie_paiement_solde": "paiement du solde du compteur",
        "date_de_sortie": (
            "mois de sortie : pas d'alerte de période du compteur de modulation reporté "
            "(heures seulement, le forfait jours n'a pas de compteur d'heures)"
        ),
        "alerte_periode_en_semaines": (
            "période du compteur de modulation reporté : heures seulement, le forfait "
            "jours n'a pas de compteur d'heures"
        ),
        "alerte_repos_non_comptes": (
            "repos de modulation non comptés (10/12) : heures seulement, le forfait "
            "jours n'a pas de compteur d'heures"
        ),
        "alerte_fin_de_periode": (
            "fin de la période de modulation (26/12) : heures seulement, le forfait "
            "jours n'a pas de compteur d'heures"
        ),
        "heures_en_texte": (
            "solde du compteur de modulation reporté : heures seulement, le forfait "
            "jours n'a pas de compteur d'heures"
        ),
    },
}

FORFAIT_SEULEMENT: dict[str, dict[str, str]] = {
    "generateur": {
        "_periode_de_paie_company": "période de paie de la société",
        "message_pas_forfait_jour": "refus d'un salarié qui n'est pas au forfait",
        "run_payslip_generation_forfait": "le moteur du forfait jours",
        # CCN métallurgie art. 103.5.1 : le maintien du net en activité
        # partielle ne vise que les conventions de forfait en jours.
        "s_applique": "maintien du net en activité partielle, forfait jours en métallurgie",
        "complement_qui_garde_le_net": "maintien du net en activité partielle, forfait jours en métallurgie",
        "avec_complement": "maintien du net en activité partielle, forfait jours en métallurgie",
        "net_avant_impot": "maintien du net en activité partielle, forfait jours en métallurgie",
    },
    "moteur": {
        "analyser_jours_forfait_du_mois": "les jours du forfait",
        "calculer_salaire_brut_forfait": "le brut du forfait",
        "bornes_de_la_sortie": "prorata de sortie au forfait",
        # Jours de repos rachetés, dépassement du forfait (L3121-59) : forfait jours seulement.
        "colonnes_du_rachat": "jours de repos rachetés : forfait jours seulement",
        "rachat_du_mois": "jours de repos rachetés : forfait jours seulement",
        "alertes_du_forfait": "dépassement du forfait annuel en jours",
        "_forfait_de_la_fiche_pour_l_alerte": (
            "forfait réduit au planning plein : le forfait jours seulement (10/12)"
        ),
        "_diviseur_jour_absence": "la valeur d'un jour de forfait",
        "get_forfait_annual_days_adjusted": "forfait réduit des congés d'ancienneté",
        "jours_du_forfait_pour_reduction": "jours du forfait pour la réduction générale",
        "jours_du_forfait_de_la_societe": "forfait à temps plein de la société, pour la retraite progressive ; "
        "aux heures, le temps plein vient du rapport des heures",
        "lire_reglage": "retraite progressive : ne sert ici qu'à lire le forfait de la société ; la surcotisation "
        "elle-même est dans calculer_cotisations, commune aux deux",
        "heures_reduction_du_mois": "SMIC de référence du forfait",
        "heures_reduction_forfait_jours": "idem",
        "poser_le_depart_du_forfait": "le départ au mois civil",
        "message_pas_forfait_jour": "refus d'un salarié qui n'est pas au forfait",
        "absences_hors_reprise": "la période du forfait déborde sur le mois repris : ses absences en sortent (aux heures : dans calcul_brut)",
        "debut_apres_la_reprise": "idem, le maintien commence après la bascule (aux heures : mois civil)",
        "fin_au_depart": "mois de sortie après la fin de la période décalée : la période va jusqu'au départ (A9 ; aux heures, dans le générateur, sur la fenêtre des variables)",
        "appliquer_le_report_aux_evenements": "arrêts repris du bulletin précédent : le moteur du forfait analyse ses jours (aux heures, dans le générateur)",
        "depuis_les_saisies": "idem, le report passé par le générateur du forfait dans les saisies du mois (aux heures, lu par la trace et les lignes du report)",
        "jours_payes_a_presenter_au_forfait": "congés et événements familiaux posés à 0 jour au planning du forfait : imprimés en jours, brut inchangé (FJ-LIGNES ; aux heures, ils arrivent par le calendrier)",
        "appliquer_mi_temps_therapeutique": "mi-temps thérapeutique payé (TPT-b) : le moteur du forfait analyse ses jours (aux heures, dans le générateur, avant l'analyse des heures)",
    },
}


def _cas(listes: dict[str, dict[str, str]]):
    return [
        pytest.param(chemin, etape, id=f"{chemin}:{etape}")
        for chemin, etapes in listes.items()
        for etape in etapes
    ]


def _appels(chemin: str) -> tuple[set[str], set[str]]:
    (mod_h, fn_h), (mod_f, fn_f) = CHEMINS[chemin]
    return _appels_metier(mod_h, fn_h), _appels_metier(mod_f, fn_f)


@pytest.mark.parametrize(("chemin", "etape"), _cas(COMMUNES))
def test_une_etape_commune_est_appelee_des_deux_cotes(chemin, etape):
    heures, forfait = _appels(chemin)
    assert etape in heures, f"{etape} n'est plus appelée côté heures ({chemin})"
    assert etape in forfait, f"{etape} n'est plus appelée côté forfait jours ({chemin})"


@pytest.mark.parametrize(
    ("chemin", "etape"),
    [
        pytest.param(
            *p.values,
            id=p.id,
            marks=pytest.mark.xfail(strict=True, reason="trou connu du forfait jours (audit du 17/11)"),
        )
        for p in _cas(TROUS_DU_FORFAIT)
    ],
)
def test_un_trou_du_forfait_est_comble(chemin, etape):
    """XPASS = le trou est comblé : passer l'étape dans `COMMUNES`."""
    heures, forfait = _appels(chemin)
    assert etape in heures
    assert etape in forfait


@pytest.mark.parametrize("chemin", list(CHEMINS))
def test_toute_etape_d_un_seul_generateur_est_rangee(chemin):
    heures, forfait = _appels(chemin)
    rangees_heures = set(TROUS_DU_FORFAIT[chemin]) | set(HEURES_SEULEMENT[chemin])
    non_rangees = sorted((heures - forfait) - rangees_heures)
    assert not non_rangees, (
        f"Étapes appelées côté heures seulement, sans décision ({chemin}) : {non_rangees}. "
        "Branchez-les aussi au forfait jours, ou ajoutez-les à HEURES_SEULEMENT avec leur raison."
    )
    non_rangees = sorted((forfait - heures) - set(FORFAIT_SEULEMENT[chemin]))
    assert not non_rangees, (
        f"Étapes appelées côté forfait jours seulement, sans décision ({chemin}) : {non_rangees}. "
        "Branchez-les aussi aux heures, ou ajoutez-les à FORFAIT_SEULEMENT avec leur raison."
    )


@pytest.mark.parametrize("chemin", list(CHEMINS))
def test_les_listes_ne_portent_que_des_etapes_reelles(chemin):
    """Une étape renommée ou retirée sort des listes : elles restent vraies."""
    heures, forfait = _appels(chemin)
    tout = heures | forfait
    for nom, liste in (
        ("COMMUNES", COMMUNES),
        ("TROUS_DU_FORFAIT", TROUS_DU_FORFAIT),
        ("HEURES_SEULEMENT", HEURES_SEULEMENT),
        ("FORFAIT_SEULEMENT", FORFAIT_SEULEMENT),
    ):
        fantomes = sorted(set(liste[chemin]) - tout)
        assert not fantomes, f"{nom}[{chemin}] cite des étapes qui n'existent plus : {fantomes}"
