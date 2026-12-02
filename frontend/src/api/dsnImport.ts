import apiClient from './apiClient';
import type { RepriseDesCumuls } from '@/features/dsn-import/lib/importRh';

export type WorkforceGap = {
  gap_id: string;
  employee_id: string;
  employee_name: string;
  nir_masked: string;
  gap_type: 'missing_from_dsn' | 'new_hire_not_in_dsn' | 'contract_end_in_dsn';
  hire_date?: string | null;
  period?: string | null;
  likely_scenario?: 'new_hire' | 'departure' | 'unknown' | null;
  suggested_last_working_day?: string | null;
  contract_end_date?: string | null;
  resolution?: WorkforceResolution | null;
};

export type WorkforceReconciliationSummary = {
  enabled: boolean;
  company_id?: string | null;
  period?: string | null;
  gaps: WorkforceGap[];
  unresolved_count: number;
  resolved_count: number;
  active_without_nir_count?: number;
  dsn_employee_count?: number;
  active_db_count?: number;
  excluded_out_of_scope_count?: number;
  gap_counts_by_type?: {
    new_hire_not_in_dsn?: number;
    missing_from_dsn?: number;
    contract_end_in_dsn?: number;
  };
  resolutions?: Record<string, WorkforceResolution>;
};

export type WorkforceResolution = {
  gap_id: string;
  employee_id: string;
  action:
    | 'open_exit'
    | 'close_departure'
    | 'ignore'
    | 'acknowledge_new_hire'
    | 'delete_permanently';
  exit_type?: string | null;
  last_working_day?: string | null;
  exit_reason?: string | null;
  ignore_reason?: string | null;
  hire_date?: string | null;
};

export type WorkforceReconciliationReport = {
  closed: Array<{ gap_id: string; employee_id: string; exit_id?: string }>;
  ignored: Array<{ gap_id: string; employee_id: string; ignore_reason?: string | null }>;
  open_exit_deferred: Array<{
    gap_id: string;
    employee_id: string;
    exit_type?: string;
    last_working_day?: string;
  }>;
  acknowledged_new_hires?: Array<{
    gap_id: string;
    employee_id: string;
    hire_date?: string | null;
  }>;
  deleted?: Array<{ gap_id: string; employee_id: string }>;
  failed?: Array<{ gap_id: string; employee_id: string; error: string }>;
};

export type DsnImportIssue = {
  code: string;
  message: string;
  hint?: string | null;
  severity: string;
  source_ref?: string | null;
  item_label?: string | null;
  meta?: Record<string, unknown>;
};

export type DsnImportAnomaly = DsnImportIssue & {
  type: string;
};

export type DsnImportItemPreview = {
  item_type: string;
  source_ref: string;
  action: string;
  mapped_payload: Record<string, unknown>;
  label?: string | null;
  needs_review?: boolean | null;
  review_reasons?: string[] | null;
  preview_columns?: Record<string, unknown> | null;
  employee_count?: number | null;
  editable_fields?: Record<string, string> | null;
  is_scaffold?: boolean | null;
  is_existing?: boolean | null;
  existing_employee_id?: string | null;
  existing_company_id?: string | null;
  existing_company_name?: string | null;
  boeth_conflict?: { dsn_code: string; profile_code: string } | null;
  payroll_conflicts?: Record<string, { existing: unknown; dsn: unknown }> | null;
  payroll_extract?: Record<string, unknown> | null;
};

export type DsnImportCompany = {
  id: string;
  company_name: string;
  siret?: string | null;
  siren?: string | null;
  group_id?: string | null;
  group_name?: string | null;
  is_active?: boolean;
};

export type DsnImportActionsSummary = {
  totals: { create: number; update: number; skip: number };
  by_type: Record<string, { create: number; update: number; skip: number }>;
};

export type DsnImportRevalidateResponse = {
  anomalies: DsnImportAnomaly[];
  can_commit: boolean;
  summary: Record<string, unknown>;
  items: DsnImportItemPreview[];
};

export type DsnImportParseResponse = {
  batch_id: string;
  summary: Record<string, unknown>;
  anomalies: DsnImportAnomaly[];
  items: DsnImportItemPreview[];
  can_commit: boolean;
};

export type DsnImportBatchSummary = {
  id: string;
  uploaded_by: string;
  file_names: string[];
  siren?: string | null;
  period_min?: string | null;
  period_max?: string | null;
  status: string;
  summary: Record<string, unknown>;
  created_at?: string | null;
  updated_at?: string | null;
  /** « Annuler ce dépôt » proposé : le serveur le décide, l'écran ne devine pas. */
  annulable?: boolean;
  /** Pourquoi il ne s'annule pas (ordre des dépôts, validé avant la photo…). */
  annulable_raison?: string | null;
  /** Annulation en cours, ou arrêtée sans finir (serveur coupé compris) : la phrase du serveur. */
  annulation_en_suspens?: string | null;
};

export type DsnImportBatchDetail = {
  batch: DsnImportBatchSummary;
  items: Record<string, unknown>[];
  preview: Record<string, unknown>;
  summary: Record<string, unknown>;
};

export type ImportedEmployeeSummary = {
  employee_id: string;
  company_id: string;
  full_name: string;
  placeholder_email?: string | null;
  employment_status?: string | null;
};

export type DsnImportCommitError = DsnImportIssue;

export type DsnReimportOrphans = {
  count: number;
  employees: Array<{
    employee_id: string;
    employee_name: string;
    nir_masked: string;
  }>;
};

export type DsnImportOrphanRemovalReport = {
  requested_count?: number;
  removed_count?: number;
  removed?: Array<{ employee_id: string; employee_name: string }>;
  failed?: Array<{ employee_id: string; employee_name: string; error: string }>;
};

export type DsnImportCommitResponse = {
  stats: Record<string, number>;
  errors: DsnImportCommitError[];
  error_messages?: string[];
  group_id?: string | null;
  companies: Record<string, string>;
  imported_employees: ImportedEmployeeSummary[];
  workforce_reconciliation?: WorkforceReconciliationReport;
  orphan_removal?: DsnImportOrphanRemovalReport;
  /** Reprise des cumuls du cabinet, société par société (une phrase chacune). */
  reprise_des_cumuls?: RepriseDesCumuls[];
  /** Dépôt dans une société vierge (01/12) : la société remplie, son nom avant et après. */
  societe_remplie?: { company_id: string; avant?: string | null; apres?: string | null } | null;
  /** Compteurs du lot : sorties, absences, fiches créées (employees_created), champs de paie. */
  dsn_import_stats?: Record<string, number>;
};

export type DsnImportCommitStartResponse = {
  status: string;
  batch_id: string;
};

export type DsnImportBatchStatus =
  | 'parsed'
  | 'previewed'
  | 'committing'
  | 'committed'
  | 'failed';

export type DsnImportMode = 'onboarding' | 'monthly';

export type DsnSyncMode = 'external' | 'native' | 'transition';

export type DsnCoverageStatus =
  | 'ok'
  | 'late'
  | 'missing'
  | 'never'
  | 'not_applicable';

export type DsnCoverageTimelineMonth = {
  period: string;
  month: number;
  state: 'covered' | 'missing' | 'future' | 'native';
};

export type DsnCoverage = {
  company_id: string;
  dsn_sync_mode: DsnSyncMode;
  status: DsnCoverageStatus;
  expected_last_period: string;
  import_cutoff_period?: string | null;
  next_import_period?: string | null;
  last_period?: string | null;
  last_import_at?: string | null;
  months_covered: string[];
  gaps: string[];
  timeline: DsnCoverageTimelineMonth[];
  batch_count: number;
  recent_batches: Array<{
    batch_id: string;
    created_at?: string | null;
    period_min?: string | null;
    period_max?: string | null;
    import_mode?: string | null;
    periods: string[];
  }>;
  alerts: Array<{ code: string; severity: string; label: string; [key: string]: unknown }>;
};

export type DsnCoverageAdminSummary = {
  late_count: number;
  companies: Array<{
    company_id: string;
    company_name?: string;
    status: DsnCoverageStatus;
    expected_last_period?: string;
    last_period?: string | null;
    gaps_count?: number;
  }>;
  all_companies?: Array<{
    company_id: string;
    company_name?: string;
    status: DsnCoverageStatus;
    dsn_sync_mode?: DsnSyncMode;
  }>;
};

export type DsnCoverageMatrixCompany = {
  company_id: string;
  company_name?: string | null;
  group_name?: string | null;
  siret?: string | null;
  dsn_sync_mode: DsnSyncMode;
  status: DsnCoverageStatus;
  expected_last_period: string;
  import_cutoff_period?: string | null;
  last_period?: string | null;
  last_import_at?: string | null;
  gaps_count: number;
  months_covered: string[];
  timeline: DsnCoverageTimelineMonth[];
  at_mp_configured?: boolean;
  payroll_calendar_configured?: boolean;
};

export type DsnCoverageAdminMatrixResponse = {
  year: number;
  companies: DsnCoverageMatrixCompany[];
};

export type DsnImportLaunchConfig = {
  mode: DsnImportMode;
  targetCompanyId?: string | null;
  resumeBatchId?: string | null;
  suggestedPeriod?: string | null;
  /** true si clic sur un mois déjà importé (case verte) */
  reimport?: boolean;
};

export type ActivateImportedEmployeeResponse = {
  employee_id: string;
  user_id: string;
  email: string;
  generated_password: string;
};

export async function parseDsnImportFiles(
  files: File[],
  options?: {
    importMode?: DsnImportMode;
    targetCompanyId?: string | null;
    intendedPeriod?: string | null;
  },
): Promise<DsnImportParseResponse> {
  const form = new FormData();
  files.forEach((file) => form.append('files', file));
  const params: Record<string, string> = {};
  if (options?.importMode) params.import_mode = options.importMode;
  if (options?.targetCompanyId) params.target_company_id = options.targetCompanyId;
  if (options?.intendedPeriod) params.intended_period = options.intendedPeriod;
  const { data } = await apiClient.post<DsnImportParseResponse>('/api/dsn-import/parse', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
    params,
  });
  return data;
}

export async function listDsnImportBatches(limit = 50): Promise<DsnImportBatchSummary[]> {
  const { data } = await apiClient.get<{ batches: DsnImportBatchSummary[] }>(
    '/api/dsn-import/batches',
    { params: { limit } },
  );
  return data.batches;
}

export async function fetchDsnCoverage(companyId: string): Promise<DsnCoverage> {
  const { data } = await apiClient.get<DsnCoverage>('/api/dsn-import/coverage', {
    params: { company_id: companyId },
  });
  return data;
}

export async function fetchDsnAdminLateSummary(): Promise<DsnCoverageAdminSummary> {
  const { data } = await apiClient.get<DsnCoverageAdminSummary>(
    '/api/dsn-import/coverage/admin-summary',
  );
  return data;
}

export async function fetchDsnAdminCoverageMatrix(
  year: number,
): Promise<DsnCoverageAdminMatrixResponse> {
  const { data } = await apiClient.get<DsnCoverageAdminMatrixResponse>(
    '/api/dsn-import/coverage/admin-matrix',
    { params: { year } },
  );
  return data;
}

export async function getDsnImportBatch(batchId: string): Promise<DsnImportBatchDetail> {
  const { data } = await apiClient.get<DsnImportBatchDetail>(`/api/dsn-import/batches/${batchId}`);
  return data;
}

export async function commitDsnImportBatch(
  batchId: string,
  overrides: Record<string, string> = {},
  payloadEdits: Record<string, Record<string, unknown>> = {},
  targetCompanyId: string | null = null,
  options?: {
    importMode?: DsnImportMode | null;
    replaceExistingPeriods?: boolean;
    workforceResolutions?: WorkforceResolution[];
    removeOrphanImportedEmployees?: boolean;
    /** Faux : l'équipe Martine valide sans poser la reprise des cumuls. */
    reprendreLesCumuls?: boolean;
  },
): Promise<DsnImportCommitStartResponse> {
  const { data } = await apiClient.post<DsnImportCommitStartResponse>(
    `/api/dsn-import/batches/${batchId}/commit`,
    {
      overrides,
      payload_edits: payloadEdits,
      target_company_id: targetCompanyId,
      import_mode: options?.importMode ?? null,
      replace_existing_periods: options?.replaceExistingPeriods ?? false,
      workforce_resolutions: options?.workforceResolutions ?? [],
      remove_orphan_imported_employees: options?.removeOrphanImportedEmployees ?? false,
      reprendre_les_cumuls: options?.reprendreLesCumuls ?? false,
    },
  );
  return data;
}

export async function saveDsnWorkforceResolutions(
  batchId: string,
  resolutions: WorkforceResolution[],
): Promise<{ summary: Record<string, unknown>; workforce_reconciliation: WorkforceReconciliationSummary }> {
  const { data } = await apiClient.patch<{
    summary: Record<string, unknown>;
    workforce_reconciliation: WorkforceReconciliationSummary;
  }>(`/api/dsn-import/batches/${batchId}/workforce-resolutions`, {
    resolutions,
  });
  return data;
}

export async function revalidateDsnImportBatch(
  batchId: string,
  payloadEdits: Record<string, Record<string, unknown>> = {},
  targetCompanyId: string | null = null,
): Promise<DsnImportRevalidateResponse> {
  const { data } = await apiClient.post<DsnImportRevalidateResponse>(
    `/api/dsn-import/batches/${batchId}/revalidate`,
    { payload_edits: payloadEdits, target_company_id: targetCompanyId },
  );
  return data;
}

export async function listDsnImportCompanies(): Promise<DsnImportCompany[]> {
  const { data } = await apiClient.get<{ companies: DsnImportCompany[] }>(
    '/api/dsn-import/companies',
  );
  return data.companies;
}

export async function activateImportedEmployee(
  employeeId: string,
  companyId: string,
  email: string,
): Promise<ActivateImportedEmployeeResponse> {
  const { data } = await apiClient.post<ActivateImportedEmployeeResponse>(
    '/api/dsn-import/employees/activate',
    { employee_id: employeeId, company_id: companyId, email },
  );
  return data;
}

export type DsnImportRevokePeriodResponse = {
  company_id: string;
  period: string;
  cumuls_deleted: number;
};

export async function revokeDsnPeriodImport(
  companyId: string,
  period: string,
): Promise<DsnImportRevokePeriodResponse> {
  const { data } = await apiClient.post<DsnImportRevokePeriodResponse>(
    '/api/dsn-import/coverage/revoke-period',
    { company_id: companyId, period },
  );
  return data;
}

/** Ce que « Annuler ce dépôt » retirerait, ou pourquoi c'est refusé (V2, 02/12). */
export type DsnImportAnnulationApercu = {
  batch_id: string;
  possible: boolean;
  refus?: string | null;
  company_id?: string | null;
  /** Le nom de la société aujourd'hui, celui de la DSN : à taper pour confirmer. */
  nom_actuel?: string | null;
  /** Le nom qu'elle reprend. */
  nom_avant?: string | null;
  salaries: number;
  /** Bulletins en brouillon des salariés du dépôt : supprimés avec eux. */
  brouillons?: number;
  /** Refus dans une société de test : l'écran propose « Réinitialiser cette société de test ». */
  reinitialisable?: boolean;
  comptes: number;
  /** Les autres comptes (RH, expert-comptable) dont l'accès reste. */
  acces_gardes: number;
  /** Mois de la reprise de la paie posée par le dépôt (AAAA-MM), retirée. */
  bascule?: string | null;
  periode_min?: string | null;
  periode_max?: string | null;
  avec_photo: boolean;
  /** Ce qui sera retiré, table par table : pour l'équipe Martine, jamais affiché. */
  lignes_a_retirer: Record<string, number>;
  /** En clair : les données de la DSN au niveau de la société (convention, totaux…). */
  donnees_dsn: string[];
  /** En clair : ce qui a été créé après le dépôt et part aussi (« 2 services »…). */
  crees_apres: string[];
  /** Lignes de journaux et d'historiques retirées, dites à part. */
  journaux: number;
  /** Réglages de la société changés après le dépôt : ils restent tels quels. */
  reglages_gardes: number;
  /** Comptes du dépôt qui ont un accès à une autre société : gardés. */
  comptes_gardes_ailleurs: number;
  /** Équipes gardées : elles portent les droits d'autres comptes. */
  equipes_gardees: number;
  /** En clair : ce que la société avait avant le dépôt et qui reste tel quel. */
  laissees: string[];
  /** Une annulation arrêtée en route : ce qu'elle a déjà retiré, et « Relancez ». */
  annulation_en_suspens?: string | null;
};

/** Ce que l'annulation a retiré, et la phrase à montrer. */
export type DsnImportAnnulationResultat = {
  batch_id: string;
  company_id: string;
  nom_avant_annulation?: string | null;
  nom_apres_annulation?: string | null;
  salaries_retires: number;
  brouillons_retires?: number;
  comptes_retires: number;
  comptes_gardes_ailleurs: number;
  comptes_gardes_adresse_reelle: number;
  acces_gardes: number;
  reglages_gardes: number;
  fichiers_retires: number;
  cumuls_effaces: number;
  dossiers_partages: number;
  lignes_retirees: Record<string, number>;
  bascule_retiree: boolean;
  tables_laissees: string[];
  equipes_gardees: number;
  vierge: boolean;
  message: string;
};

export async function fetchDsnImportAnnulation(batchId: string): Promise<DsnImportAnnulationApercu> {
  const { data } = await apiClient.get<DsnImportAnnulationApercu>(
    `/api/dsn-import/batches/${batchId}/annulation`,
  );
  return data;
}

/** Annule le dépôt ; `confirmation` : le nom actuel de la société, tapé. */
export async function annulerDsnImportBatch(
  batchId: string,
  confirmation: string,
): Promise<DsnImportAnnulationResultat> {
  const { data } = await apiClient.post<DsnImportAnnulationResultat>(
    `/api/dsn-import/batches/${batchId}/annuler`,
    { confirmation },
    // Une société de 100 salariés : plusieurs centaines d'écritures.
    { timeout: 300_000 },
  );
  return data;
}

export const DSN_IMPORT_REVIEW_REASON_LABELS: Record<string, string> = {
  brut_absent: 'Brut non extrait de la DSN',
  salaire_a_verifier: 'Salaire de base à vérifier (mois incomplet ou estimé)',
  versement_apres_depart: 'Ancien salarié : seulement une prime versée après son départ (dates à vérifier, ou ignorer)',
  duree_a_verifier: 'Durée du travail que Martine ne lit pas dans la DSN : 35 h retenues, à vérifier',
  anciennete_a_verifier: "Ancienneté déclarée à l'année près ou invraisemblable : à vérifier",
  nir_incomplet: 'NIR absent (NTT ou matricule utilisé)',
  identifiant_absent: 'NIR / matricule absent',
  temps_partiel_incoherent: 'Temps partiel détecté sans durée hebdo (< 35 h)',
  boeth_conflict: 'Conflit BOETH',
};

export const DSN_IMPORT_ACTION_LABELS: Record<string, string> = {
  create: 'Créer',
  update: 'Mettre à jour',
  skip: 'Ignorer',
};

export const DSN_IMPORT_ITEM_TYPE_LABELS: Record<string, string> = {
  group: 'Conteneur groupe (SIREN)',
  establishment: 'Entreprise (SIRET)',
  employee: 'Salarié',
  cumul: 'Cumuls',
  collective_agreement: 'Convention collective',
};

// --- « Réinitialiser cette société de test » (02/12/2026) ------------------------

/** L'action s'affiche-t-elle pour cette société ? */
export async function fetchSocieteDeTest(companyId: string): Promise<boolean> {
  const { data } = await apiClient.get<{ company_id: string; societe_de_test: boolean }>(
    `/api/dsn-import/societes/${companyId}/societe-de-test`,
  );
  return Boolean(data?.societe_de_test);
}

/** Ce que la réinitialisation retirerait, compté et en clair, ou le refus. */
export type ReinitialisationApercu = {
  company_id: string;
  possible: boolean;
  refus?: string | null;
  /** Le nom d'aujourd'hui : il se tape pour confirmer. */
  nom?: string | null;
  /** Le nom que la société reprend : celui d'avant son premier dépôt, sinon le même. */
  nom_rendu?: string | null;
  societe_de_test: boolean;
  salaries?: number;
  bulletins?: number;
  bulletins_valides?: number;
  bulletins_brouillons?: number;
  dsn?: number;
  fichiers?: number;
  lots?: number;
  /** Ce qui sera retiré, une phrase par point. */
  retire: string[];
  /** Ce qui reste, une phrase par point. */
  garde: string[];
  /** Une réinitialisation arrêtée en route : ce qu'elle a déjà retiré, et « Relancez ». */
  reinitialisation_en_suspens?: string | null;
};

/** Ce que la réinitialisation a retiré, et la phrase à montrer. */
export type ReinitialisationResultat = {
  company_id: string;
  nom?: string | null;
  nom_rendu?: string | null;
  salaries: number;
  bulletins: number;
  retire: string[];
  garde: string[];
  vierge: boolean;
  message: string;
};

export async function fetchReinitialisation(companyId: string): Promise<ReinitialisationApercu> {
  const { data } = await apiClient.get<ReinitialisationApercu>(
    `/api/dsn-import/societes/${companyId}/reinitialisation`,
  );
  return data;
}

/** Remet la société de test à vide ; `confirmation` : son nom, tapé. */
export async function reinitialiserSociete(
  companyId: string,
  confirmation: string,
): Promise<ReinitialisationResultat> {
  const { data } = await apiClient.post<ReinitialisationResultat>(
    `/api/dsn-import/societes/${companyId}/reinitialiser`,
    { confirmation },
    // Une société pleine : plusieurs centaines d'écritures et de fichiers.
    { timeout: 300_000 },
  );
  return data;
}
