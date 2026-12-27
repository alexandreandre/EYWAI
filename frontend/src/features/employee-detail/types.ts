import type { DispenseFiche } from '@/features/employee-detail/components/dispenseMutuelle';

export interface Employee {
  id: string; 
  first_name: string; 
  last_name: string; 
  nom_usage?: string | null;
  job_title: string; 
  contract_type: string; 
  statut: string; 
  is_forfait_jour?: boolean | null;
  hire_date: string;
  contract_end_date?: string | null;
  is_temps_partiel?: boolean | null;
  classification_conventionnelle?: {
    groupe_emploi?: string;
    classe_emploi?: number;
    coefficient?: number;
    /** Statut conventionnel repris de l'ancienne DSN (« 04 » cadre…). */
    code_statut_dsn?: string | null;
    /** « Non-Cadre » : non-cadre pour la prévoyance, même au statut cadre (serveur). */
    statut_categoriel?: string | null;
  } | null;
  prior_service_months?: number | null;
  seniority_reference_date?: string | null;
  email?: string | null;
  phone_number?: string | null;
  salary_payment_method?: 'virement' | 'cheque' | 'especes' | null;
  username?: string | null;
  nir?: string | null;
  date_naissance?: string | null;
  lieu_naissance?: string | null;
  nationalite?: string | null;
  adresse?: {
    rue?: string;
    voie?: string;
    code_postal?: string;
    ville?: string;
  } | null;
  coordonnees_bancaires?: {
    iban?: string;
    bic?: string;
  } | null;
  employment_status?: string | null;
  current_exit_id?: string | null;
  exit_last_working_day?: string | null;
  exit_type?: string | null;
  exit_status?: string | null;
  profile_complete?: boolean | null;
  missing_payroll_fields?: string[] | null;
  /** Ce que la loi impose et que la fiche n'a pas (prévoyance des cadres), dit par le serveur. */
  alertes_paie?: { code: string; message: string }[] | null;
  time_tracking_id?: string | null;
  // Titre de séjour (données calculées par le backend)
  is_subject_to_residence_permit?: boolean | null;
  residence_permit_status?: "valid" | "to_renew" | "expired" | "to_complete" | null;
  residence_permit_expiry_date?: string | null;
  residence_permit_days_remaining?: number | null;
  residence_permit_data_complete?: boolean | null;
  residence_permit_type?: string | null;
  residence_permit_number?: string | null;
  // Entretien courant (données calculées par le backend)
  annual_review_current_status?: string | null;
  annual_review_current_year?: number | null;
  annual_review_current_planned_date?: string | null;
  annual_review_current_completed_date?: string | null;
  collective_agreement_id?: string | null;
  college_electoral?: string | null;
  statut_cse?: string | null;
  heures_delegation_mensuelles?: number | null;
  salaire_de_base?: {
    valeur?: number;
    montant?: number;
  } | null;
  duree_hebdomadaire?: number | null;
  lieu_travail?: unknown;
  workplace?: unknown;
  poste?: string | null;
  weekly_hours?: unknown;
  team_id?: string | null;
  /** Période d'essai active, jointe depuis la table trial_periods. */
  trial_period?: {
    id: string;
    start_date: string;
    end_date: string;
    status: "en_cours" | "confirmee" | "rompue";
    duration_value: number;
    duration_unit: "jours" | "semaines" | "mois";
    renewal_allowed: boolean;
    renewed_at: string | null;
    renewal_duration_value: number | null;
    renewal_duration_unit: "jours" | "semaines" | "mois" | null;
    confirmed_at: string | null;
  } | null;
  trial_period_applicable?: boolean | null;
  trial_period_status?:
    | "in_progress"
    | "ending_soon"
    | "ended"
    | "confirmed"
    | "to_complete"
    | null;
  trial_period_end_date?: string | null;
  trial_period_days_remaining?: number | null;
  trial_period_renewal_possible?: boolean | null;
  specificites_paie?: {
    /** Salaire saisi = base à 35 h, heures structurelles payées en plus (moteur). */
    salaire_hors_hs_structurelles?: boolean;
    /** Forfait jours réduit : jours par an du contrat ; absent, le forfait de la société. */
    forfait_annual_days?: number | string | null;
    /** CDD commencé avant la reprise : brut des années d'avant (prime de précarité). */
    brut_contrat_avant_reprise?: number | string | null;
    prelevement_a_la_source?: {
      is_personnalise?: boolean;
      taux?: number | null;
      /** Nomenclature DSN : 01 taux DGFiP, 13 taux barème. */
      type_taux?: string | null;
      identifiant_taux?: string | null;
      /** Période (AAAA-MM) du fichier dont vient le taux. */
      periode?: string | null;
    };
    transport?: {
      abonnement_mensuel_total?: number;
      indemnite_mensuelle_nette?: number;
      indemnite_date_effet?: string | null;
    };
    titres_restaurant?: { beneficie?: boolean; nombre_par_mois?: number; valeur_faciale?: number; part_patronale?: number };
    personnel_rd_eligible_jei?: boolean;
    mandataire_rd?: boolean;
    mutuelle?: {
      adhesion?: boolean;
      mutuelle_type_ids?: string[];
      lignes_specifiques?: Array<{ libelle?: string; montant_salarial?: number }>;
      /** Posée par la RH ; null quand une formule est choisie. */
      dispense?: DispenseFiche | null;
    };
    prevoyance?: {
      adhesion?: boolean;
      formule_id?: string | null;
      lignes_specifiques?: Array<{ libelle?: string; salarial?: number }>;
    };
    [key: string]: unknown;
  } | null;
}
