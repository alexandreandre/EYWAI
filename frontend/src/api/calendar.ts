// src/api/calendar.ts

import apiClient from './apiClient';

// --- INTERFACES POUR LE CALENDRIER ---
// Ces types décrivent la forme des données échangées avec l'API.
// Ils correspondent exactement aux modèles Pydantic du backend.

export interface PlannedEventData {
  jour: number;
  type: string;
  heures_prevues: number | null;
  /**
   * Marqueur de provenance posé par le serveur sur un jour issu d'une
   * absence validée (`origine === 'absence'`). Jamais envoyé par le client ;
   * peut être absent tant que le backend ne l'expose pas en lecture.
   */
  origine?: string | null;
  /** Demi-journée de CP posée par le serveur : 0.5 (absent = jour plein). */
  quotite_absence?: number | null;
  /** 'matin' | 'apres_midi' pour une demi-journée de CP. */
  demi_journee?: string | null;
  /** 'conge_parental_education' sur un jour de congé parental (lecture seule). */
  motif_absence?: string | null;
}

/** Arrondi d'un relevé importé, posé par le serveur (`lib/arrondiDuJour.ts`). */
export interface ArrondiDuJour {
  /** Arrivée et départ arrondis (« HH:MM »). */
  debut?: string | null;
  fin?: string | null;
  /** Pause retirée, en minutes. */
  pause?: number | null;
  /** Total lu au relevé, puis heures écrites à l'import. */
  releve?: number | null;
  heures?: number | null;
  /** Minutes de retard ; `true` / `false` quand il est marqué ou retiré à la main. */
  retard?: number | boolean | null;
  /** Pourquoi les heures du relevé sont restées. */
  motif?: string | null;
  tolerance?: boolean | null;
  /** Un badge manque : la sortie est le dernier badge du jour. */
  badge_oublie?: boolean | null;
  a_la_main?: boolean | null;
  /** Arrivée en avance comptée en heures sup : d'où les heures se comptent, et l'avance en minutes. */
  debut_compte?: string | null;
  avance?: number | null;
}

export interface ActualHoursData {
  jour: number;
  type: string | null;
  heures_faites: number | null;
  /**
   * Heure d'arrivée (« HH:MM »), pointée ou saisie à la main : elle déclenche
   * les paniers liés à la prise de poste. Envoyée `null`, elle est effacée ;
   * absente, le serveur garde celle qu'il a.
   */
  debut?: string | null;
  /** Heure de départ (« HH:MM »), mêmes règles que `debut`. */
  fin?: string | null;
  /** Arrondi du relevé importé, en lecture seule. */
  arrondi?: ArrondiDuJour | null;
  /** Retard marqué ou retiré à l'écran ; absent, le serveur garde le sien. */
  retard?: boolean | null;
}

/** Bilan de l'arrondi d'un relevé enregistré (`summary.commit_arrondis`). */
export interface BilanArrondis {
  /** Jours comptés entre l'arrivée et le départ arrondis. */
  jours: number;
  /** Dont les jours où un badge manquait, comptés jusqu'au dernier badge. */
  badges_oublies?: number;
  retards: { employee_id: string; annee: number; mois: number; jour: number; retard: number }[];
  /** Jours laissés aux heures du relevé, et pourquoi. */
  gardes: { employee_id: string; annee: number; mois: number; jour: number; motif: string }[];
}

// --- FONCTIONS D'API ---

/** Conserver la société d'une opération, même si la RH change de contexte. */
export interface CalendarRequestContext {
  companyId?: string;
  expectedRevision?: string | null;
}

function calendarRequestConfig(context?: CalendarRequestContext) {
  return context?.companyId
    ? { headers: { 'X-Active-Company': context.companyId } }
    : {};
}

export interface CalendarSnapshot extends ActualHoursResponse {
  revision: string | null;
  busy: boolean;
  calendrier_prevu: PlannedEventData[];
}

export interface CalendarSaveData {
  expected_revision: string | null;
  calendrier_prevu?: PlannedEventData[];
  calendrier_reel?: ActualHoursData[];
  recalculate_payroll?: boolean;
}

export interface CalendarSaveResult extends CalendarSnapshot {
  revision: string;
  warnings: PlannedCalendarWarning[];
  payroll_recalculated: boolean;
}

export const getCalendarSnapshot = (employeeId: string, year: number, month: number, context?: CalendarRequestContext) =>
  apiClient.get<CalendarSnapshot>(`/api/employees/${employeeId}/calendar-snapshot`, {
    ...calendarRequestConfig(context), params: { year, month },
  });

export const saveCalendar = (employeeId: string, year: number, month: number, data: CalendarSaveData, context?: CalendarRequestContext) => {
  if (data.expected_revision === undefined) return Promise.reject(new Error('Rechargez le calendrier avant de l’enregistrer.'));
  return apiClient.post<CalendarSaveResult>(`/api/employees/${employeeId}/calendar-save`, {
    year, month, ...data,
  }, calendarRequestConfig(context));
};

function expectedRevision(context?: CalendarRequestContext): string | null {
  if (context?.expectedRevision === undefined) throw new Error('Rechargez le calendrier avant de l’enregistrer.');
  return context.expectedRevision;
}

/**
 * Récupère le calendrier prévu pour un employé.
 */
export const getPlannedCalendar = (employeeId: string, year: number, month: number, context?: CalendarRequestContext) => {
  return apiClient.get(`/api/employees/${employeeId}/planned-calendar`, {
    ...calendarRequestConfig(context),
    params: { year, month }
  });
};

/** Avertissement renvoyé par POST /planned-calendar (fusion serveur). */
export interface PlannedCalendarWarning {
  jour: number;
  /** ex. "absence_validee_requalifiee" */
  code: string;
  type_avant?: string | null;
  type_apres?: string | null;
  type_refuse?: string | null;
}

export interface UpdatePlannedCalendarResponse {
  status: string;
  message: string;
  /** Absent tant que le backend ne le renvoie pas — traiter comme liste vide. */
  warnings?: PlannedCalendarWarning[];
}

/**
 * Met à jour le calendrier prévu pour un employé.
 */
export const updatePlannedCalendar = async (employeeId: string, year: number, month: number, data: PlannedEventData[], context?: CalendarRequestContext) => {
  return saveCalendar(employeeId, year, month, { expected_revision: expectedRevision(context), calendrier_prevu: data }, context);
};

/**
 * Récupère les heures réelles saisies pour un employé.
 */
export interface ActualHoursResponse {
  year: number;
  month: number;
  calendrier_reel: ActualHoursData[];
  /**
   * Jours du mois où des heures sont saisies alors que le prévu est un arrêt ou
   * une absence (règle du backend). Absent d'un backend plus ancien : liste vide.
   */
  jours_en_conflit?: number[];
}

export const getActualHours = (employeeId: string, year: number, month: number, context?: CalendarRequestContext) => {
  return apiClient.get<ActualHoursResponse>(`/api/employees/${employeeId}/actual-hours`, {
    ...calendarRequestConfig(context),
    params: { year, month }
  });
};

/**
 * Met à jour les heures réelles saisies pour un employé.
 */
export const updateActualHours = async (employeeId: string, year: number, month: number, data: ActualHoursData[], context?: CalendarRequestContext) => {
  return saveCalendar(employeeId, year, month, { expected_revision: expectedRevision(context), calendrier_reel: data }, context);
};

export interface EffacerJoursResponse {
  status: string;
  year: number;
  month: number;
  jours: number[];
  message: string;
}

/**
 * Efface les heures saisies sur des jours d'arrêt ou d'absence (0 h, type du
 * prévu). Un mois par appel ; en cas de refus (422/503), `detail` est un texte
 * qui dit pourquoi et rien n'est modifié.
 */
export const effacerHeuresDesJours = async (
  employeeId: string,
  year: number,
  month: number,
  jours: number[],
) => {
  const { data } = await apiClient.post<EffacerJoursResponse>(
    `/api/employees/${employeeId}/actual-hours/effacer-jours`,
    { year, month, jours },
  );
  return data;
};

export interface ViderMoisResultat {
  year: number;
  month: number;
  apercu: boolean;
  jours_vides: number[];
  jours_gardes_absence: number[];
  jours_gardes_bulletin: number[];
  revision: string | null;
  message: string;
}

/**
 * Vide le prévu et le réel du mois d'un salarié (modèle appliqué par erreur),
 * sans les arrêts, congés et absences posés ni les jours d'un bulletin validé.
 * `apercu` : rien n'est écrit, la réponse dit ce qui serait vidé et gardé.
 */
export const viderMoisDuCalendrier = async (
  employeeId: string,
  year: number,
  month: number,
  options: { apercu: boolean; expectedRevision?: string | null },
  context?: CalendarRequestContext,
) => {
  const { data } = await apiClient.post<ViderMoisResultat>(
    `/api/employees/${employeeId}/calendar/vider-mois`,
    { year, month, apercu: options.apercu, expected_revision: options.expectedRevision ?? null },
    calendarRequestConfig(context),
  );
  return data;
};

export const calculatePayrollEvents = (employeeId: string, year: number, month: number, context?: CalendarRequestContext) => {
  return apiClient.post(`/api/employees/${employeeId}/calculate-payroll-events`, {
    year,
    month,
  }, calendarRequestConfig(context));
};

export interface ImportBadgeuseResult {
  status: string;
  employee_id: string;
  year: number;
  month: number;
  days_updated: number;
  days_with_anomaly_warnings: number[];
  warnings: string[];
  payroll_recalculated: boolean;
}

export const importActualHoursFromBadgeuse = (
  employeeId: string,
  year: number,
  month: number,
  options?: { recalculatePayroll?: boolean }
) => {
  return apiClient.post<ImportBadgeuseResult>(
    `/api/employees/${employeeId}/actual-hours/import-badgeuse`,
    {
      year,
      month,
      recalculate_payroll: options?.recalculatePayroll ?? false,
    }
  );
};

export interface ImportBadgeuseBulkResult {
  year: number;
  month: number;
  employees_processed: number;
  total_days_updated: number;
  results: Array<{
    employee_id: string;
    days_updated: number;
    warnings: string[];
    days_with_anomaly_warnings: number[];
    payroll_recalculated: boolean;
  }>;
  errors: Array<{ employee_id: string; message: string }>;
}

export const importBadgeuseActualHoursBulk = (
  companyId: string,
  employeeIds: string[],
  year: number,
  month: number,
  options?: { recalculatePayroll?: boolean }
) => {
  return apiClient.post<ImportBadgeuseBulkResult>(
    '/api/schedules/import-badgeuse-actual-hours',
    {
      company_id: companyId,
      employee_ids: employeeIds,
      year,
      month,
      recalculate_payroll: options?.recalculatePayroll ?? false,
    }
  );
};

// --- SAISIE ASSISTÉE PAR IA (page Calendriers RH) ---

export interface RosterEmployee {
  id: string;
  first_name: string;
  last_name: string;
  /** Nom d'usage (affichage prioritaire) — absent des listes d'import. */
  nom_usage?: string | null;
  time_tracking_id?: string | null;
}

export type DayNature = 'prevu' | 'reel';

export interface AiDayEntry {
  jour: number;
  heures: number | null;
  type: string;
  nature: DayNature;
  punch_entry_raw?: string | null;
  punch_exit_raw?: string | null;
  /** Première entrée et dernière sortie lues sur un relevé PDF (« HH:MM ») :
   * gardées au calendrier pour les primes liées à l'heure de prise de poste. */
  heure_debut?: string | null;
  heure_fin?: string | null;
  /** Dernier badge d'un jour où il en manque un. */
  heure_dernier_badge?: string | null;
  shift_code?: string | null;
  // Mois/année réels du jour si différents du (year, month) de la proposition
  // (semaine hebdomadaire à cheval sur deux mois). Absent = mois de la proposition.
  year?: number | null;
  month?: number | null;
  /** Heures décidées par le client dans son fichier (colonne des heures
   * retenues) : le calcul des badges ne les a pas réécrites. */
  heures_fixees_par_fichier?: boolean;
  /** Relevés fusionnés : le jour vient d'un fichier refait (relecture). */
  releve_refait?: boolean | null;
}

export type AiMatchConfidence = 'high' | 'medium' | 'none';
export type ReviewStatus = 'ok' | 'warning' | 'error' | 'empty';
export type MatchMethod = 'matricule' | 'name_exact' | 'name_fuzzy' | 'none';
export type QualityLevel = 'ok' | 'warning' | 'error' | 'info';

export interface TimesheetQualityCheck {
  level: QualityLevel;
  code: string;
  message: string;
  employee_raw_name?: string | null;
  matricule?: string | null;
}

export interface AffectedMonth {
  year: number;
  month: number;
  days: number[];
}

export interface AiEmployeeProposal {
  raw_name: string;
  employee_id: string | null;
  matched_name: string | null;
  match_confidence: AiMatchConfidence;
  match_method?: MatchMethod;
  time_tracking_id?: string | null;
  review_status?: ReviewStatus;
  days: AiDayEntry[];
  warnings: string[];
  weekly_total_pdf?: number | null;
  weekly_total_imported?: number | null;
  weekly_total_gap?: number | null;
  days_expected_count?: number | null;
  days_imported_count?: number | null;
  coverage_ratio?: number | null;
  quality_issue?: string | null;
  /** Annotations du relevé, jour par jour : dites à la revue, jamais appliquées aux heures. */
  sheet_annotations?: string[];
}

export type TimesheetScope = 'weekly' | 'monthly' | 'unknown';
export type TimesheetConfidence = 'high' | 'medium' | 'low';
export type DocumentScopeInput = 'auto' | 'weekly' | 'monthly';

export interface AiCalendarProposal {
  year: number;
  month: number;
  source: string;
  employees: AiEmployeeProposal[];
  warnings: string[];
  detected_scope?: TimesheetScope;
  detected_period_start?: string | null;
  detected_period_end?: string | null;
  /** Relevés fusionnés : les plages réellement couvertes, une par fichier
   * (fusionnées quand elles se touchent). Absent : la période ci-dessus. */
  detected_periods?: { start: string; end: string }[] | null;
  period_confidence?: TimesheetConfidence;
  period_warnings?: string[];
  detected_days_count?: number;
  suggested_year?: number | null;
  suggested_month?: number | null;
  month_auto_corrected?: boolean;
  requested_year?: number | null;
  requested_month?: number | null;
  month_correction_message?: string | null;
  quality_checks?: TimesheetQualityCheck[];
  detected_format?: string | null;
  parse_confidence?: number | null;
  focus_week_index?: number | null;
  affected_months?: AffectedMonth[];
  roster_not_in_document_count?: number;
  review_summary?: {
    ready: number;
    warning: number;
    error: number;
    empty: number;
    incomplete?: number;
    gap?: number;
    total: number;
  } | null;
  extraction_method?: string | null;
  extraction_warnings?: string[];
  extraction_pages_total?: number | null;
  extraction_pages_processed?: number | null;
  extraction_truncated?: boolean;
  extraction_mode?: string | null;
  consensus_conflicts?: number | null;
  /** Relecture d'un fichier déjà importé : lot précédent et corrections à la main. */
  reimport?: ReimportInfo | null;
}

/** Heures et type d'un jour, tels qu'écrits ou relus. */
export interface ValeurJourImport {
  heures: number | null;
  type: string | null;
}

/**
 * Jour corrigé à la main depuis le premier import, que le fichier relu
 * contredit. `import_precedent` null : l'import n'avait rien écrit ce jour-là ;
 * `calendrier` null : le jour est vide au calendrier.
 */
export interface CorrectionALaMain {
  employee_id: string;
  annee: number;
  mois: number;
  jour: number;
  import_precedent: ValeurJourImport | null;
  calendrier: ValeurJourImport | null;
  fichier: ValeurJourImport;
}

/** Le lot validé qui avait déjà importé ce fichier. */
export interface LotPrecedent {
  batch_id: string;
  /** Le fichier déposé aujourd'hui. */
  fichier?: string | null;
  /** Le nom du lot précédent (« S39.pdf », « 3 fichiers »). */
  filename?: string | null;
  valide_le?: string | null;
  valide_par?: string | null;
  jours_ecrits?: number | null;
}

export interface ReimportInfo {
  lots_precedents: LotPrecedent[];
  corrections_a_la_main: CorrectionALaMain[];
  /** Noms lus dont l'association manuelle du lot précédent est reprise. */
  associations_reprises?: string[];
}

/** Corps du refus 409 « déjà importé » (`detail`). */
export interface RefusDejaImporte {
  code: 'deja_importe';
  message: string;
  fichiers: { filename: string; lot_precedent: LotPrecedent }[];
}

export type TimesheetExtractJobStatus =
  | 'queued'
  | 'extracting'
  | 'completed'
  | 'failed'
  | 'cancelled';

export interface TimesheetExtractProgress {
  phase: string;
  pages_total: number;
  pages_done: number;
  current_page: number;
  batch_id?: string;
  files_total?: number;
  files_done?: number;
  /** Fichier en cours d'un lot, nommé par sa semaine (« S28 · feuille.pdf »). */
  current_file?: string;
}

export interface TimesheetExtractStartResponse {
  job_id: string;
  status: 'queued' | 'extracting';
}

export interface TimesheetExtractJobResponse {
  job_id: string;
  status: TimesheetExtractJobStatus;
  progress: TimesheetExtractProgress;
  proposal?: AiCalendarProposal | null;
  error_message?: string | null;
  extraction_warnings?: string[];
}

export interface PersistTimesheetEmployeePayload {
  employee_id: string;
  days: AiDayEntry[];
  /** Nom lu sur le relevé : rattache un salarié associé à la main à sa ligne du lot. */
  raw_name?: string;
}

/**
 * Avertissement d'écriture d'un import de pointages : jour du relevé refusé
 * parce qu'une absence validée occupe déjà le planning
 * (code "absence_validee_preservee").
 */
export interface TimesheetCommitWarning {
  employee_id?: string | null;
  jour: number;
  code: string;
  message?: string | null;
  type_avant?: string | null;
  type_refuse?: string | null;
}

export interface PersistTimesheetResponse {
  year: number;
  month: number;
  employees_processed: number;
  total_days_written: number;
  results: Array<{
    employee_id: string;
    days_written: number;
    success: boolean;
    error?: string | null;
  }>;
  errors: Array<{ employee_id: string; message: string }>;
  /** Absent tant que le backend ne le renvoie pas — traiter comme liste vide. */
  warnings?: TimesheetCommitWarning[];
  /**
   * Jours où le relevé porte des heures sur un arrêt ou une absence (chemin
   * direct). Avec un `batch_id`, la liste est vide ici : elle se lit dans
   * `summary.commit_jours_en_conflit` du lot (voir `fusionnerJoursEnConflitImport`).
   */
  jours_en_conflit?: Array<{
    employee_id: string;
    jours: Array<{ annee: number; mois: number; jour: number; heures: number }>;
  }>;
}

export interface ExtractTimesheetOptions {
  singleEmployee?: boolean;
  documentScope?: DocumentScopeInput;
  weekAnchorDate?: string | null;
  /** Import groupé : une semaine par fichier, dans l'ordre des fichiers (null = non précisée). */
  weekAnchorDates?: (string | null)[];
  /** « Refaire l'import » : relire un fichier déjà importé (sinon refus 409). */
  refaireImport?: boolean;
  onProgress?: (progress: TimesheetExtractProgress) => void;
  signal?: AbortSignal;
}

/** État courant de la revue, envoyé pour une correction en delta. */
export interface ParseCurrentProposal {
  employees: {
    name: string;
    days: { jour: number; heures: number | null; type: string; nature: DayNature }[];
  }[];
}

/**
 * Analyse une instruction en langage naturel (texte ou dictée transcrite)
 * et renvoie une proposition d'heures réelles (non persistée).
 *
 * Avec `currentProposal`, la consigne est appliquée comme une correction de
 * la proposition affichée (le backend saute ses raccourcis de régénération).
 */
export const parseScheduleInstruction = async (
  year: number,
  month: number,
  instruction: string,
  employees: RosterEmployee[],
  singleEmployee = false,
  broadcast = false,
  currentProposal?: ParseCurrentProposal,
): Promise<AiCalendarProposal> => {
  const { data } = await apiClient.post<AiCalendarProposal>(
    '/api/schedules/assisted-fill/parse-text',
    {
      year,
      month,
      instruction,
      employees,
      single_employee: singleEmployee,
      broadcast,
      ...(currentProposal ? { current_proposal: currentProposal } : {}),
    },
  );
  return data;
};

/**
 * Lance l'extraction hybride IA en arrière-plan (vision + OCR par page).
 */
export const startTimesheetExtract = async (
  file: File,
  year: number,
  month: number,
  employees: RosterEmployee[],
  options: ExtractTimesheetOptions = {},
): Promise<TimesheetExtractStartResponse> => {
  const {
    singleEmployee = false,
    documentScope = 'auto',
    weekAnchorDate = null,
  } = options;
  const formData = new FormData();
  formData.append('file', file);
  formData.append('year', String(year));
  formData.append('month', String(month));
  formData.append('employees', JSON.stringify(employees));
  formData.append('single_employee', String(singleEmployee));
  formData.append('document_scope', documentScope);
  if (weekAnchorDate) {
    formData.append('week_anchor_date', weekAnchorDate);
  }
  if (options.refaireImport) {
    formData.append('refaire_import', 'true');
  }
  const { data } = await apiClient.post<TimesheetExtractStartResponse>(
    '/api/schedules/assisted-fill/extract-timesheet/start',
    formData,
    { headers: { 'Content-Type': 'multipart/form-data' } },
  );
  return data;
};

export const getTimesheetExtractJob = async (
  jobId: string,
): Promise<TimesheetExtractJobResponse> => {
  const { data } = await apiClient.get<TimesheetExtractJobResponse>(
    `/api/schedules/assisted-fill/extract-timesheet/jobs/${jobId}`,
  );
  return data;
};

export const cancelTimesheetExtractJob = async (
  jobId: string,
): Promise<{ status: string; job_id: string }> => {
  const { data } = await apiClient.delete<{ status: string; job_id: string }>(
    `/api/schedules/assisted-fill/extract-timesheet/jobs/${jobId}`,
  );
  return data;
};

const POLL_INTERVAL_MS = 2000;
const POLL_MAX_ATTEMPTS = 300;

export interface WaitForTimesheetExtractOptions {
  signal?: AbortSignal;
}

/**
 * Attend la fin d'un job d'extraction (polling ~2 s).
 */
export const waitForTimesheetExtractJob = async (
  jobId: string,
  onProgress?: (progress: TimesheetExtractProgress) => void,
  options: WaitForTimesheetExtractOptions = {},
): Promise<AiCalendarProposal> => {
  const { signal } = options;
  for (let attempt = 0; attempt < POLL_MAX_ATTEMPTS; attempt += 1) {
    if (signal?.aborted) {
      throw new DOMException("Import annulé.", "AbortError");
    }
    const job = await getTimesheetExtractJob(jobId);
    onProgress?.(job.progress);
    if (job.status === 'completed' && job.proposal) {
      return job.proposal;
    }
    if (job.status === 'failed') {
      throw new Error(job.error_message ?? "L'analyse du relevé a échoué.");
    }
    if (job.status === 'cancelled') {
      throw new Error("L'import a été annulé.");
    }
    await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
  }
  throw new Error("Délai d'attente dépassé (extraction trop longue).");
};

export const persistTimesheetBatch = async (
  year: number,
  month: number,
  employees: PersistTimesheetEmployeePayload[],
  options?: {
    batchId?: string;
    /** Relevés importés ensemble : le lot de chaque fichier (27/11). */
    batchIds?: string[];
    allowPartial?: boolean;
    recalculatePayroll?: boolean;
  },
): Promise<PersistTimesheetResponse> => {
  const { data } = await apiClient.post<PersistTimesheetResponse>(
    '/api/schedules/assisted-fill/persist-timesheet',
    {
      year,
      month,
      employees,
      batch_id: options?.batchId ?? null,
      batch_ids: options?.batchIds ?? [],
      allow_partial: options?.allowPartial ?? false,
      recalculate_payroll: options?.recalculatePayroll ?? false,
    },
  );
  return data;
};

export interface TimesheetImportParseResult {
  batch_id: string;
  status: string;
  preview: AiCalendarProposal;
  parser_key?: string | null;
  file_hash?: string | null;
}

export const parseStructuredTimesheet = async (
  file: File,
  year: number,
  month: number,
  employees: RosterEmployee[],
  columnMapping?: Record<string, string>,
  options: { refaireImport?: boolean } = {},
): Promise<TimesheetImportParseResult> => {
  const formData = new FormData();
  formData.append('file', file);
  formData.append('year', String(year));
  formData.append('month', String(month));
  formData.append('employees', JSON.stringify(employees));
  formData.append('column_mapping', JSON.stringify(columnMapping ?? {}));
  if (options.refaireImport) {
    formData.append('refaire_import', 'true');
  }
  const { data } = await apiClient.post<TimesheetImportParseResult>(
    '/api/schedules/timesheet-import/parse',
    formData,
    { headers: { 'Content-Type': 'multipart/form-data' } },
  );
  return data;
};

export type TimesheetImportBatchStatus =
  | 'parsed'
  | 'previewed'
  | 'committing'
  | 'committed'
  | 'failed'
  | 'cancelled';

export interface TimesheetImportBatchSummary {
  committed_days?: number;
  employees_processed?: number;
  /**
   * Jours refusés au commit (absence validée préservée…). Champ défensif :
   * absent tant que le schéma de réponse backend ne l'expose pas.
   */
  commit_warnings?: TimesheetCommitWarning[];
  /** Jours du relevé tombés sur un arrêt ou une absence (import par lot), même forme que `jours_en_conflit`. */
  commit_jours_en_conflit?: PersistTimesheetResponse['jours_en_conflit'];
  /** Arrondi des arrivées et des départs, si la société l'a réglé. */
  commit_arrondis?: BilanArrondis | null;
  /** Relecture d'un fichier déjà importé : lien vers le lot précédent. */
  reimport?: boolean | null;
  previous_committed_batch_id?: string | null;
  /** Corrections à la main gardées : jours non réécrits, la valeur du calendrier reste. */
  corrections_gardees?: CorrectionALaMain[] | null;
}

export interface TimesheetImportBatchResponse {
  batch_id: string;
  status: TimesheetImportBatchStatus;
  preview?: AiCalendarProposal | null;
  summary?: TimesheetImportBatchSummary | null;
  parser_key?: string | null;
  error_message?: string | null;
}

export const getTimesheetImportBatch = async (
  batchId: string,
): Promise<TimesheetImportBatchResponse> => {
  const { data } = await apiClient.get<TimesheetImportBatchResponse>(
    `/api/schedules/timesheet-import/batches/${batchId}`,
  );
  return data;
};

const BATCH_POLL_MS = 1500;
const BATCH_POLL_MAX = 120;

export const waitForTimesheetImportBatchCommitted = async (
  batchId: string,
): Promise<TimesheetImportBatchResponse> => {
  for (let i = 0; i < BATCH_POLL_MAX; i += 1) {
    const batch = await getTimesheetImportBatch(batchId);
    if (batch.status === 'committed') return batch;
    if (batch.status === 'failed') {
      throw new Error(batch.error_message ?? "L'enregistrement a échoué.");
    }
    await new Promise((r) => setTimeout(r, BATCH_POLL_MS));
  }
  throw new Error("Délai d'attente dépassé (commit import).");
};

export const startTimesheetExtractBatch = async (
  files: File[],
  year: number,
  month: number,
  employees: RosterEmployee[],
  options: ExtractTimesheetOptions = {},
): Promise<{ job_id: string; file_count: number }> => {
  const formData = new FormData();
  files.forEach((f) => formData.append('files', f));
  formData.append('year', String(year));
  formData.append('month', String(month));
  formData.append('employees', JSON.stringify(employees));
  formData.append('single_employee', String(options.singleEmployee ?? false));
  formData.append('document_scope', options.documentScope ?? 'auto');
  if (options.weekAnchorDates) {
    formData.append('week_anchor_dates', JSON.stringify(options.weekAnchorDates));
  }
  if (options.refaireImport) {
    formData.append('refaire_import', 'true');
  }
  const { data } = await apiClient.post<{ job_id: string; file_count: number }>(
    '/api/schedules/timesheet-import/extract-timesheet/start-batch',
    formData,
    { headers: { 'Content-Type': 'multipart/form-data' } },
  );
  return data;
};

export interface TimesheetImportProfile {
  id?: string;
  profile_name: string;
  source_type: string;
  parser_key: string;
  column_mapping: Record<string, string>;
  options: Record<string, unknown>;
}

export const getTimesheetImportProfiles = () =>
  apiClient.get<TimesheetImportProfile[]>('/api/schedules/timesheet-import/profiles');

export const saveTimesheetImportProfile = (profile: Omit<TimesheetImportProfile, 'id'>) =>
  apiClient.put<TimesheetImportProfile>('/api/schedules/timesheet-import/profiles', profile);
