"""Les tables qui portent une colonne `company_id` (relevé du schéma au 02/12/2026).

Sert à l'annulation d'un dépôt de DSN (`application/annulation_depot.py`) : la
photo prise à la validation note, table par table, les lignes que la société
avait déjà ; l'annulation retire les autres. Une table créée après ce relevé
n'est ni photographiée ni vidée (limite connue : l'ajouter ici).

Relevé : `information_schema.columns` (schéma public, tables de base ayant une
colonne `company_id`), 166 tables.
"""

from __future__ import annotations

TABLES_DE_LA_SOCIETE: tuple[str, ...] = (
    "absence_request_justificatifs", "absence_requests", "accounting_mappings",
    "accounting_transmissions", "annual_reviews", "audit_logs", "badgeuse_terminal_devices",
    "certification_referential", "company_accounting_config", "company_activite_partielle",
    "company_bonus_types", "company_cet_settings", "company_collective_agreements",
    "company_cp_fractionnement_settings", "company_cp_seniority_settings", "company_cse_settings",
    "company_dsn_payroll_totals", "company_dsn_settings", "company_ijss_import_profiles",
    "company_interview_settings", "company_jei_exonerations", "company_jei_settings",
    "company_leave_notification_settings", "company_leave_settings", "company_maintenance_settings",
    "company_modulation_settings", "company_mutuelle_types", "company_net_entreprises_config",
    "company_oeth_annual_reviews", "company_oeth_boeth_externes", "company_oeth_deductions",
    "company_oeth_ecap_positions", "company_oeth_settings", "company_overtime_contingent_settings",
    "company_payroll_special_days", "company_payroll_takeover", "company_payroll_variable_rules",
    "company_planning_settings", "company_prevoyance_formules", "company_psc_settings",
    "company_punch_accounting_settings", "company_punch_shift_slots", "company_schedule_plans",
    "company_services", "company_timesheet_import_profiles", "company_variable_periods",
    "company_week_schedule_templates", "company_work_medal_settings", "company_work_time_periods",
    "competency_referential", "contracts", "copilot_interactions", "cse_bdes_documents",
    "cse_delegation_config", "cse_delegation_hours", "cse_delegation_payroll_entries",
    "cse_delegation_quotas", "cse_delegation_requests", "cse_delegation_transfers",
    "cse_elected_members", "cse_election_cycles", "cse_meetings", "document_templates",
    "dsn_import_period_revocations", "dsn_transmissions", "employee_activation_tokens",
    "employee_badge_credentials", "employee_boeth_profiles", "employee_boeth_status_history",
    "employee_certifications", "employee_cet_movements", "employee_competencies",
    "employee_contract_periods", "employee_cp_fractionnement_grants",
    "employee_cp_fractionnement_inputs", "employee_cp_seniority_grants", "employee_documents",
    "employee_exits", "employee_leave_adjustments", "employee_loans",
    "employee_modulation_counters", "employee_modulation_movements", "employee_objectives",
    "employee_overtime_adjustments", "employee_overtime_routing_decisions", "employee_pas_rates",
    "employee_punch_overtime_reviews", "employee_schedules", "employee_time_day_accounting",
    "employee_time_entries", "employee_time_entries_validations", "employee_work_medal_cases",
    "employees", "exit_checklist_items", "exit_document_publications", "exit_documents",
    "exit_notifications", "expense_reports", "export_dispatches", "exports_history",
    "generated_documents", "hr_deadline_reminder_logs", "ijss_expected_lines",
    "ijss_import_batches", "ijss_received_lines", "ijss_reconciliation_notes",
    "ijss_tracking_periods", "interview_templates", "legal_obligation_overrides",
    "medical_follow_up_obligations", "monthly_inputs", "notifications", "onboarding_checklists",
    "onboarding_tasks", "participation_bulletins", "participation_campaigns",
    "participation_simulations", "payroll_anomaly_resolutions", "payroll_backtest_campaigns",
    "payroll_config", "payroll_preflight_acknowledgements", "payslips", "planning_day_status",
    "planning_lock_history", "planning_week_status", "profiles", "promotions",
    "recruitment_candidate_documents", "recruitment_candidates", "recruitment_interviews",
    "recruitment_jobs", "recruitment_notes", "recruitment_opinions",
    "recruitment_pipeline_stages", "recruitment_timeline_events", "relecture_ia_regles",
    "relectures_ia_bulletins", "relectures_ia_vus", "repos_compensateur_credits", "rib_alerts",
    "role_templates", "salary_advance_payments", "salary_advances", "salary_certificates",
    "salary_history", "salary_seizures", "schedule_import_batches", "schedule_import_jobs",
    "schedule_import_runs", "scheduled_exports", "shift_types", "shifts", "simulations",
    "support_tickets", "teams", "timesheet_import_associations", "training_budget",
    "training_catalog", "training_enrollments", "trial_periods", "user_company_accesses",
    "user_permission_targets", "user_permission_targets_legacy_pre_scopes",
    "user_permission_team_scopes", "user_permissions", "webhook_configs",
)

#: Tables sans colonne `id` (une ligne par société, ou par société et mois) : la
#: photo n'en garde que le nombre de lignes.
TABLES_SANS_ID: frozenset[str] = frozenset(
    {
        "company_accounting_config",
        "company_activite_partielle",
        "company_cse_settings",
        "company_dsn_payroll_totals",
        "company_dsn_settings",
        "company_interview_settings",
        "company_leave_notification_settings",
        "company_psc_settings",
        "company_punch_accounting_settings",
        "relecture_ia_regles",
    }
)


# --- Ce que l'écran dit des lignes retirées (décision d'Alexandre du 02/12) ---------
# L'annulation rend la société telle qu'avant le dépôt, réglages créés après compris :
# l'aperçu l'annonce en clair, sans nom de table.

#: Ce que le dépôt écrit lui-même au niveau des salariés : l'aperçu le résume par
#: « N salariés retirés, avec leurs absences, sorties, cumuls et soldes d'ouverture ».
TABLES_DES_SALARIES_DU_DEPOT: frozenset[str] = frozenset(
    {
        "employees",
        "employee_schedules",
        "absence_requests",
        "employee_exits",
        "exit_checklist_items",
        "exit_documents",
        "exit_notifications",
        "exit_document_publications",
        "employee_pas_rates",
        "employee_boeth_profiles",
        "employee_boeth_status_history",
        "employee_contract_periods",
        "employee_activation_tokens",
        "salary_history",
        "trial_periods",
        "medical_follow_up_obligations",
        "notifications",
    }
)

#: Ce que le dépôt écrit au niveau de la société : (singulier, pluriel) ou phrase.
DONNEES_DE_LA_DSN: dict[str, tuple[str, str]] = {
    "company_collective_agreements": ("la convention collective", "les conventions collectives"),
    "company_dsn_payroll_totals": ("les totaux DSN d'un mois", "les totaux DSN de {n} mois"),
    "company_leave_settings": ("les réglages des congés", "les réglages des congés"),
    "company_oeth_annual_reviews": ("le bilan OETH", "les bilans OETH"),
    "company_mutuelle_types": ("une formule de mutuelle", "{n} formules de mutuelle"),
    "company_prevoyance_formules": ("une formule de prévoyance", "{n} formules de prévoyance"),
    "company_psc_settings": ("les réglages de protection sociale", "les réglages de protection sociale"),
    "dsn_import_period_revocations": ("une révocation de mois DSN", "{n} révocations de mois DSN"),
}

#: Ce qui ne vient pas du dépôt, créé après lui : (singulier, pluriel avec {n}).
LIBELLES_CREES_APRES: dict[str, tuple[str, str]] = {
    "company_services": ("1 service", "{n} services"),
    "teams": ("1 équipe", "{n} équipes"),
    "document_templates": ("1 modèle de document", "{n} modèles de document"),
    "generated_documents": ("1 document généré", "{n} documents générés"),
    "employee_documents": ("1 document de salarié", "{n} documents de salariés"),
    "company_net_entreprises_config": ("les réglages Net-Entreprises", "les réglages Net-Entreprises"),
    "company_dsn_settings": ("les réglages DSN", "les réglages DSN"),
    "payroll_config": ("les réglages de paie", "les réglages de paie"),
    "company_planning_settings": ("les réglages du planning", "les réglages du planning"),
    "company_leave_notification_settings": ("les réglages des alertes de congés", "les réglages des alertes de congés"),
    "company_accounting_config": ("les réglages comptables", "les réglages comptables"),
    "accounting_mappings": ("1 correspondance comptable", "{n} correspondances comptables"),
    "company_bonus_types": ("1 type de prime", "{n} types de prime"),
    "company_payroll_variable_rules": ("1 règle de variable de paie", "{n} règles de variables de paie"),
    "company_variable_periods": ("1 période de variables", "{n} périodes de variables"),
    "company_payroll_special_days": ("1 jour particulier de paie", "{n} jours particuliers de paie"),
    "company_schedule_plans": ("1 plan horaire", "{n} plans horaires"),
    "company_week_schedule_templates": ("1 modèle de semaine", "{n} modèles de semaine"),
    "company_work_time_periods": ("1 période de travail", "{n} périodes de travail"),
    "shift_types": ("1 type de créneau", "{n} types de créneau"),
    "shifts": ("1 créneau de planning", "{n} créneaux de planning"),
    "planning_week_status": ("1 semaine de planning", "{n} semaines de planning"),
    "planning_day_status": ("1 journée de planning", "{n} journées de planning"),
    "employee_time_entries": ("1 pointage", "{n} pointages"),
    "monthly_inputs": ("1 saisie du mois", "{n} saisies du mois"),
    "expense_reports": ("1 note de frais", "{n} notes de frais"),
    "annual_reviews": ("1 entretien", "{n} entretiens"),
    "interview_templates": ("1 modèle d'entretien", "{n} modèles d'entretien"),
    "recruitment_jobs": ("1 offre d'emploi", "{n} offres d'emploi"),
    "recruitment_candidates": ("1 candidat", "{n} candidats"),
    "training_catalog": ("1 formation au catalogue", "{n} formations au catalogue"),
    "training_enrollments": ("1 inscription à une formation", "{n} inscriptions à des formations"),
    "onboarding_checklists": ("1 parcours d'arrivée", "{n} parcours d'arrivée"),
    "onboarding_tasks": ("1 tâche d'arrivée", "{n} tâches d'arrivée"),
    "employee_leave_adjustments": ("1 ajustement de congés", "{n} ajustements de congés"),
    "promotions": ("1 promotion", "{n} promotions"),
    "badgeuse_terminal_devices": ("1 badgeuse", "{n} badgeuses"),
    "cse_elected_members": ("1 élu du CSE", "{n} élus du CSE"),
    "cse_meetings": ("1 réunion du CSE", "{n} réunions du CSE"),
    "webhook_configs": ("1 webhook", "{n} webhooks"),
    "scheduled_exports": ("1 export programmé", "{n} exports programmés"),
}
