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
