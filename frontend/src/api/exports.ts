// frontend/src/api/exports.ts
// API pour les exports

import apiClient from './apiClient';
import { downloadBlob, parseContentDispositionFilename } from '@/lib/downloadBlob';

export type ExportType = 
  | "journal_paie"
  | "charges_sociales"
  | "conges_absences"
  | "provision_cp"
  | "notes_frais"
  | "acomptes"
  | "saisies"
  | "prets_employeur"
  | "paiement_organismes"
  | "attestations_annexes"
  | "fec"
  | "od_salaires"
  | "od_charges_sociales"
  | "od_pas"
  | "od_globale"
  | "export_cabinet_generique"
  | "export_cabinet_quadra"
  | "export_cabinet_sage"
  | "dsn_mensuelle"
  | "virement_salaires"
  | "virement_acomptes"
  | "recapitulatif_montants"
  // Marque à la main de la liste de contrôle : DSN déposée depuis l'ancien logiciel.
  | "dsn_hors_martine"
  | "dsn_signalement_arret";

export type ExportStatus = "previewed" | "generated" | "cancelled" | "replaced";

export interface ExportPreviewRequest {
  export_type: ExportType;
  period: string; // Format: YYYY-MM
  company_id?: string;
  employee_ids?: string[];
  filters?: Record<string, any>;
  excluded_employee_ids?: string[]; // Pour exclure manuellement des collaborateurs
  execution_date?: string; // Date d'exécution souhaitée
  payment_label?: string; // Libellé de virement
}

export interface ExportAnomaly {
  type: "error" | "warning";
  message: string;
  severity: "blocking" | "warning";
  employee_id?: string;
  employee_name?: string;
  /** « dsn_non_deposable » : blocage voulu, affiché à part des anomalies. */
  code?: string;
}

export interface ExportTotals {
  employees_count: number;
  total_brut?: number;
  total_cotisations_salariales?: number;
  total_cotisations_patronales?: number;
  total_net_imposable?: number;
  total_net_a_payer?: number;
  total_amount?: number;
  total_versements?: number;
  total_remboursements?: number;
  total_prelevements?: number;
  operations_count?: number;
}

export interface ExportPreviewResponse {
  export_type: ExportType;
  period: string;
  employees_count: number;
  totals: ExportTotals;
  anomalies: ExportAnomaly[];
  warnings: string[];
  can_generate: boolean;
  details?: {
    organismes?: Array<{
      organisme: string;
      nombre_salaries: number;
      total_cotisations_salariales: number;
      total_cotisations_patronales: number;
      total_cotisations: number;
    }>;
    lines?: Array<Record<string, string | number>>;
    include_consolidated?: boolean;
    /** Export notes de frais. */
    lines_count?: number;
    expenses_count?: number;
    /** Export congés et absences. */
    absences_count?: number;
    total_days?: number;
  };
}

export interface ExportGenerateRequest {
  export_type: ExportType;
  period: string;
  company_id?: string;
  employee_ids?: string[];
  filters?: Record<string, any>;
  format: "csv" | "xlsx" | "xml" | "pdf";
  excluded_employee_ids?: string[]; // Pour exclure manuellement des collaborateurs
  execution_date?: string; // Date d'exécution souhaitée
  payment_label?: string; // Libellé de virement
}

export interface ExportFileInfo {
  filename: string;
  path: string;
  size: number;
  format: "csv" | "xlsx" | "zip" | "xml" | "txt" | "dsn" | "pdf";
}

export interface ExportReport {
  export_type: ExportType;
  period: string;
  generated_at: string;
  generated_by: string;
  employees_count: number;
  totals: ExportTotals;
  anomalies: ExportAnomaly[];
  warnings: string[];
  parameters: Record<string, any>;
}

export interface ExportGenerateResponse {
  export_id: string;
  export_type: ExportType;
  period: string;
  status: ExportStatus;
  files: ExportFileInfo[];
  report: ExportReport;
  download_urls: Record<string, string>;
}

export interface ExportHistoryEntry {
  id: string;
  export_type: ExportType;
  period: string;
  status: ExportStatus;
  generated_at: string;
  generated_by: string;
  generated_by_name?: string;
  files_count: number;
  totals?: ExportTotals;
  /** Un bulletin du mois a été recalculé, supprimé ou ajouté depuis cet export. */
  a_refaire?: boolean;
}

export interface ExportHistoryResponse {
  exports: ExportHistoryEntry[];
  total: number;
}

// Prévisualiser un export
export async function previewExport(
  request: ExportPreviewRequest
): Promise<ExportPreviewResponse> {
  const response = await apiClient.post('/api/exports/preview', request);
  return response.data;
}

// Générer un export
export async function generateExport(
  request: ExportGenerateRequest
): Promise<ExportGenerateResponse> {
  const response = await apiClient.post('/api/exports/generate', request);
  return response.data;
}

// Récupérer l'historique des exports
export async function getExportHistory(
  exportType?: ExportType,
  period?: string
): Promise<ExportHistoryResponse> {
  const params = new URLSearchParams();
  if (exportType) params.append('export_type', exportType);
  if (period) params.append('period', period);
  
  const response = await apiClient.get(`/api/exports/history?${params.toString()}`);
  return response.data;
}

/**
 * Marque faite à la main l'étape « DSN et export comptable faits » du mois : la
 * DSN est déposée hors de Martine (décision du 12/10). L'historique des exports
 * garde qui et quand ; aucun fichier.
 */
/** Signalement DSN d'arrêt (04) ou de reprise anticipée (05) à déposer. */
export interface SignalementLigne {
  employee_id: string;
  salarie?: string;
  nature: string;
  motif: string;
  debut: string;
  fin_prevue: string;
  subrogation: boolean;
  connu_le: string;
  a_deposer_avant: string;
  date_reprise: string | null;
  en_retard: boolean;
  /** Raison de vérifier avant de déposer (arrêt qui ressemble à une prolongation). */
  a_verifier?: string | null;
  avis?: string | null;
  /** Accident ou maladie professionnelle : la date saisie (60.012). */
  date_accident?: string | null;
  absence_id?: string | null;
}

export interface SignalementFait {
  employee_id: string;
  salarie: string;
  nature: string;
  motif: string;
  debut: string;
  fin_prevue: string;
  essai: boolean;
  genere_le: string;
}

export interface SignalementsResponse {
  a_faire: SignalementLigne[];
  faits: SignalementFait[];
}

export interface SignalementGenere {
  export_id: string;
  filename: string;
  download_url: string;
  message: string;
}

export async function listerSignalements(): Promise<SignalementsResponse> {
  const response = await apiClient.get('/api/exports/dsn-signalements');
  return response.data;
}

export async function genererSignalement(body: {
  employee_id: string;
  nature: string;
  debut: string;
  essai: boolean;
}): Promise<SignalementGenere> {
  const response = await apiClient.post('/api/exports/dsn-signalements', body);
  return response.data;
}

/** Partie de l'aperçu où se range un bloc du fichier. */
export type SignalementApercuPartie =
  | "envoi"
  | "declarant"
  | "entreprise"
  | "salarie"
  | "contrat"
  | "evenement"
  | "remuneration"
  | "autre";

export interface SignalementApercuRubrique {
  /** Rubrique du cahier technique, ex. « S21.G00.60.001 ». */
  code: string;
  libelle: string;
  valeur: string;
  /** Sens du code quand la valeur en est un (motif d'arrêt, de rupture…). */
  traduction: string | null;
}

export interface SignalementApercuBloc {
  /** Bloc du cahier technique, ex. « S21.G00.60 ». */
  code: string;
  libelle: string;
  partie: SignalementApercuPartie;
  rubriques: SignalementApercuRubrique[];
}

/** Aperçu d'un signalement avant tout envoi : rien n'est écrit ni déposé. */
export interface SignalementApercu {
  nature: string;
  libelle_nature: string;
  essai: boolean;
  nir_masque: boolean;
  blocs: SignalementApercuBloc[];
  /** Texte du fichier tel qu'il serait déposé (NIR masqué). */
  brut: string;
}

/** Lecture seule : le fichier est construit pour être lu, jamais enregistré. */
export async function apercuSignalement(params: {
  employee_id: string;
  nature: string;
  debut: string;
}): Promise<SignalementApercu> {
  const response = await apiClient.get('/api/exports/dsn-signalements/apercu', { params });
  return response.data;
}

/** Motif du signalement d'amorçage (nature 08) : embauche, ou changement de logiciel. */
export type MotifAmorcage = '01' | '07';

/** Un salarié que le signalement écarte ou commente, et pourquoi. */
export interface RemarqueAmorcage {
  nom: string;
  prenom: string;
  raison: string;
}

/** Signalements d'amorçage. Sans signalement possible, `contenu_base64` est vide. */
export interface AmorcageGenere {
  nom_fichier: string;
  contenu_base64: string;
  essai: boolean;
  salaries: { nom: string; prenom: string }[];
  exclus: RemarqueAmorcage[];
  avis: RemarqueAmorcage[];
  message: string;
}

/** Le fichier tel que rendu par le serveur (ISO-8859-15), prêt à télécharger. */
export function fichierAmorcage(amorcage: AmorcageGenere): Blob {
  const brut = atob(amorcage.contenu_base64);
  const octets = new Uint8Array(brut.length);
  for (let i = 0; i < brut.length; i += 1) octets[i] = brut.charCodeAt(i);
  return new Blob([octets], { type: 'text/plain;charset=iso-8859-15' });
}

export async function genererAmorcage(
  period: string,
  motif: MotifAmorcage,
  essai = true,
): Promise<AmorcageGenere> {
  const response = await apiClient.post('/api/exports/dsn-amorcage', { period, motif, essai });
  return response.data;
}

export async function marquerDsnHorsMartine(period: string, note?: string): Promise<void> {
  await apiClient.post('/api/exports/dsn-hors-martine', { period, note: note ?? null });
}

export interface ExportFileDownloadInfo {
  index: string;
  filename: string;
  download_url: string;
}

// Télécharger un export depuis l'historique (un fichier par index, ou liste complète)
export async function downloadExport(
  exportId: string,
  fileIndex?: number,
): Promise<{ download_url: string } | { files: ExportFileDownloadInfo[] }> {
  const params =
    fileIndex !== undefined ? `?file_index=${encodeURIComponent(String(fileIndex))}` : "";
  const response = await apiClient.get(`/api/exports/download/${exportId}${params}`);
  return response.data;
}

export async function listExportDownloadFiles(
  exportId: string,
): Promise<ExportFileDownloadInfo[]> {
  const data = await downloadExport(exportId);
  if ("files" in data && Array.isArray(data.files)) {
    return data.files;
  }
  if ("download_url" in data) {
    return [{ index: "0", filename: "export", download_url: data.download_url }];
  }
  return [];
}

/** Types alignés sur EXPORT_TYPES_GENERATE (backend) — exports planifiés */
export const SCHEDULABLE_EXPORT_TYPES: ExportType[] = [
  "journal_paie",
  "virement_salaires",
  "virement_acomptes",
  "od_globale",
  "fec",
  "export_cabinet_generique",
  "export_cabinet_quadra",
  "export_cabinet_sage",
  "acomptes",
  "saisies",
  "prets_employeur",
  "paiement_organismes",
  "dsn_mensuelle",
];

export const SCHEDULED_EXPORT_TYPE_LABELS: Partial<Record<ExportType, string>> = {
  journal_paie: "Journal de paie",
  virement_salaires: "Paiement des salaires (virement)",
  virement_acomptes: "Paiement des acomptes (virement)",
  od_globale: "OD globale de paie",
  fec: "FEC (fichier des écritures comptables)",
  export_cabinet_generique: "Export comptable (générique)",
  export_cabinet_quadra: "Export comptable Quadra",
  export_cabinet_sage: "Export comptable Sage",
  acomptes: "Acomptes & avances",
  saisies: "Saisies sur salaire",
  prets_employeur: "Prêts employeur",
  paiement_organismes: "Paiement organismes",
  dsn_mensuelle: "DSN mensuelle",
};

export type ScheduledExportFrequency = "daily" | "weekly" | "monthly";

export interface ScheduledExport {
  id: string;
  company_id: string;
  name: string;
  export_type: string;
  export_type_label: string;
  frequency: ScheduledExportFrequency;
  frequency_label: string;
  day_of_week: number | null;
  day_of_month: number | null;
  hour_utc: number;
  recipients: string[];
  is_active: boolean;
  last_run_at: string | null;
  next_run_at: string | null;
  created_at: string;
}

export interface ScheduledExportCreate {
  name: string;
  export_type: string;
  frequency: ScheduledExportFrequency;
  day_of_week?: number;
  day_of_month?: number;
  hour_utc?: number;
  recipients?: string[];
}

export type ScheduledExportUpdate = Partial<
  Pick<
    ScheduledExportCreate,
    "name" | "export_type" | "frequency" | "day_of_week" | "day_of_month" | "hour_utc" | "recipients"
  >
> & { is_active?: boolean };

function scheduledHeaders(companyId?: string | null): Record<string, string> | undefined {
  if (!companyId) return undefined;
  return { "X-Active-Company": companyId };
}

export async function getScheduledExports(
  companyId: string | null | undefined,
): Promise<ScheduledExport[]> {
  const { data } = await apiClient.get<ScheduledExport[]>("/api/exports/scheduled", {
    headers: scheduledHeaders(companyId),
  });
  return data;
}

export async function createScheduledExport(
  companyId: string | null | undefined,
  body: ScheduledExportCreate,
): Promise<ScheduledExport> {
  const { data } = await apiClient.post<ScheduledExport>(
    "/api/exports/scheduled",
    body,
    { headers: scheduledHeaders(companyId) },
  );
  return data;
}

export async function updateScheduledExport(
  scheduleId: string,
  companyId: string | null | undefined,
  body: ScheduledExportUpdate,
): Promise<ScheduledExport> {
  const { data } = await apiClient.patch<ScheduledExport>(
    `/api/exports/scheduled/${scheduleId}`,
    body,
    { headers: scheduledHeaders(companyId) },
  );
  return data;
}

export async function deleteScheduledExport(
  scheduleId: string,
  companyId: string | null | undefined,
): Promise<void> {
  await apiClient.delete(`/api/exports/scheduled/${scheduleId}`, {
    headers: scheduledHeaders(companyId),
  });
}

export async function runScheduledExportNow(
  scheduleId: string,
  companyId: string | null | undefined,
): Promise<{
  export_id: string;
  message: string;
  email_status?: string | null;
  email_message?: string | null;
}> {
  const { data } = await apiClient.post<{
    export_id: string;
    message: string;
    email_status?: string | null;
    email_message?: string | null;
  }>(
    `/api/exports/scheduled/${scheduleId}/run-now`,
    {},
    { headers: scheduledHeaders(companyId) },
  );
  return data;
}

export interface AccountingMapping {
  id: string;
  company_id?: string | null;
  rubrique_code: string;
  rubrique_libelle: string;
  compte_comptable: string;
  coti_id?: string | null;
  /** Compte de classe 6 débité pour la part patronale. */
  compte_charge?: string | null;
  /** Compte de classe 4 crédité (dette organisme ou salarié). */
  compte_tiers?: string | null;
  organisme?: string | null;
  journal: string;
  sens: "debit" | "credit";
  type_rubrique: string;
  analytique?: string | null;
  is_active: boolean;
  is_global_default: boolean;
}

export interface AccountingMappingsResponse {
  mappings: AccountingMapping[];
  company_overrides_count: number;
}

export async function getAccountingMappings(
  companyId: string | null | undefined,
): Promise<AccountingMappingsResponse> {
  const { data } = await apiClient.get<AccountingMappingsResponse>(
    "/api/exports/accounting-mappings",
    { headers: scheduledHeaders(companyId) },
  );
  return data;
}

export async function upsertAccountingMapping(
  companyId: string | null | undefined,
  body: Omit<AccountingMapping, "id" | "company_id" | "is_global_default">,
): Promise<AccountingMapping> {
  const { data } = await apiClient.put<AccountingMapping>(
    "/api/exports/accounting-mappings",
    body,
    { headers: scheduledHeaders(companyId) },
  );
  return data;
}

// --- Envois compta / banque (dispatch) ---

export type DispatchChannel = "compta" | "banque";
export type DispatchStatus = "pending" | "generated" | "transmitted" | "failed";

export interface DispatchBlockingAnomaly {
  source_key: string;
  source_label: string;
  message: string;
  employee_id?: string | null;
  employee_name?: string | null;
  action_label: string;
  action_path: string;
  context_note?: string | null;
  balance_debug?: OdBalanceDebug | null;
}

export interface OdBalanceDebug {
  period?: string;
  formula?: string;
  total_debit?: number;
  total_credit?: number;
  ecart?: number;
  heavier_side?: "debit" | "credit" | "balanced";
  interpretation?: string;
  payslips_included?: number;
  ecritures_lines?: number;
  debit_by_component?: Record<string, number>;
  credit_by_component?: Record<string, number>;
  payslip_source_totals?: Record<string, number>;
  reconciliation?: Record<string, number>;
  skipped_entries?: string[];
}

export interface DispatchChannelStatus {
  channel: DispatchChannel;
  period: string;
  status: DispatchStatus;
  dispatch_id: string | null;
  export_ids: string[];
  files_count: number;
  totals?: ExportTotals;
  generated_at: string | null;
  transmitted_at: string | null;
  transmission_note: string | null;
  can_generate: boolean;
  blocking_anomalies_count: number;
  blocking_anomalies?: DispatchBlockingAnomaly[];
}

export interface DispatchStatusResponse {
  period: string;
  compta: DispatchChannelStatus;
  banque: DispatchChannelStatus;
}

export interface DispatchFileDownload {
  export_id: string;
  export_type: string;
  filename: string;
  download_url: string;
}

export interface DispatchResultResponse {
  dispatch_id: string;
  channel: DispatchChannel;
  period: string;
  status: DispatchStatus;
  export_ids: string[];
  files: ExportFileInfo[];
  downloads: DispatchFileDownload[];
  message: string;
  transmission_id?: string | null;
  transmission_status?: string | null;
  transmission_provider?: string | null;
  transmission_manual_fallback?: boolean;
}

export interface DispatchHistoryEntry {
  id: string;
  channel: DispatchChannel;
  period: string;
  status: DispatchStatus;
  export_ids: string[];
  generated_at: string;
  transmitted_at: string | null;
  transmission_note: string | null;
  created_by_name: string | null;
}

export interface DispatchHistoryListResponse {
  dispatches: DispatchHistoryEntry[];
  total: number;
}

export interface DispatchSchedule {
  channel: DispatchChannel;
  schedule_id: string | null;
  name: string;
  export_type: string;
  is_active: boolean;
  day_of_month: number;
  hour_utc: number;
  recipients: string[];
  last_run_at: string | null;
  next_run_at: string | null;
}

export interface DispatchScheduleUpsert {
  is_active: boolean;
  day_of_month: number;
  hour_utc: number;
  recipients?: string[];
}

export const DISPATCH_STATUS_LABELS: Record<DispatchStatus, string> = {
  pending: "À faire",
  generated: "Fichiers générés",
  transmitted: "Transmis",
  failed: "Échec",
};

function dispatchHeaders(companyId?: string | null): Record<string, string> | undefined {
  return scheduledHeaders(companyId);
}

export async function getDispatchStatus(
  companyId: string | null | undefined,
  period: string,
): Promise<DispatchStatusResponse> {
  const { data } = await apiClient.get<DispatchStatusResponse>(
    `/api/exports/dispatch/status?period=${encodeURIComponent(period)}`,
    { headers: dispatchHeaders(companyId) },
  );
  return data;
}

export async function dispatchCompta(
  companyId: string | null | undefined,
  period: string,
  format: "csv" | "xlsx" = "csv",
  options?: { force_manual?: boolean },
): Promise<DispatchResultResponse> {
  const { data } = await apiClient.post<DispatchResultResponse>(
    "/api/exports/dispatch/compta",
    { period, format, force_manual: options?.force_manual ?? false },
    { headers: dispatchHeaders(companyId) },
  );
  return data;
}

export async function dispatchBanque(
  companyId: string | null | undefined,
  body: {
    period: string;
    format?: "csv" | "xlsx";
    execution_date?: string;
    payment_label?: string;
  },
): Promise<DispatchResultResponse> {
  const { data } = await apiClient.post<DispatchResultResponse>(
    "/api/exports/dispatch/banque",
    body,
    { headers: dispatchHeaders(companyId) },
  );
  return data;
}

export async function markDispatchTransmitted(
  companyId: string | null | undefined,
  dispatchId: string,
  note?: string,
): Promise<{ dispatch_id: string; status: DispatchStatus; transmitted_at: string; message: string }> {
  const { data } = await apiClient.post(
    `/api/exports/dispatch/${dispatchId}/mark-transmitted`,
    { note },
    { headers: dispatchHeaders(companyId) },
  );
  return data;
}

export async function getDispatchHistory(
  companyId: string | null | undefined,
  channel?: DispatchChannel,
  limit = 10,
): Promise<DispatchHistoryListResponse> {
  const params = new URLSearchParams({ limit: String(limit) });
  if (channel) params.append("channel", channel);
  const { data } = await apiClient.get<DispatchHistoryListResponse>(
    `/api/exports/dispatch/history?${params.toString()}`,
    { headers: dispatchHeaders(companyId) },
  );
  return data;
}

export async function getDispatchSchedules(
  companyId: string | null | undefined,
): Promise<{ schedules: DispatchSchedule[] }> {
  const { data } = await apiClient.get<{ schedules: DispatchSchedule[] }>(
    "/api/exports/dispatch/schedules",
    { headers: dispatchHeaders(companyId) },
  );
  return data;
}

export async function upsertDispatchSchedule(
  companyId: string | null | undefined,
  channel: DispatchChannel,
  body: DispatchScheduleUpsert,
): Promise<DispatchSchedule> {
  const { data } = await apiClient.put<DispatchSchedule>(
    `/api/exports/dispatch/schedules/${channel}`,
    body,
    { headers: dispatchHeaders(companyId) },
  );
  return data;
}

export async function runDispatchScheduleNow(
  companyId: string | null | undefined,
  channel: DispatchChannel,
  period?: string,
): Promise<{ dispatch_id: string | null; export_id: string | null; message: string }> {
  const params = period ? `?period=${encodeURIComponent(period)}` : "";
  const { data } = await apiClient.post(
    `/api/exports/dispatch/schedules/${channel}/run-now${params}`,
    {},
    { headers: dispatchHeaders(companyId) },
  );
  return data;
}

/**
 * Fiche individuelle d'un salarié : ses cumuls mois par mois, de `debut` à
 * `fin` (AAAA-MM), simple ou détaillée, en Excel ou en PDF, brouillons comptés
 * ou non. Lecture seule, rien n'est enregistré.
 */
export async function telechargerFicheIndividuelle(
  employeeId: string,
  options: {
    debut: string;
    fin: string;
    mode?: 'simple' | 'detaille';
    format?: 'xlsx' | 'pdf';
    brouillons?: boolean;
  },
): Promise<void> {
  const { debut, fin, mode = 'simple', format = 'xlsx', brouillons = true } = options;
  const res = await apiClient.get<Blob>(
    `/api/exports/fiche-individuelle/${encodeURIComponent(employeeId)}`,
    { params: { debut, fin, mode, format, brouillons }, responseType: 'blob' },
  );
  const suffixe = mode === 'detaille' ? '-detaillee' : '';
  const nom = parseContentDispositionFilename(
    res.headers['content-disposition'],
    `fiche-individuelle${suffixe}-${debut}-${fin}.${format}`,
  );
  downloadBlob(res.data as Blob, nom);
}

/**
 * État récapitulatif du mois (AAAA-MM) : une ligne par salarié avec ses heures,
 * son salaire de base, chaque prime, le brut, les cotisations, le net
 * imposable, l'impôt et le net à payer. Lecture seule, rien n'est enregistré.
 */
export async function telechargerEtatRecapitulatif(
  period: string,
  options: { format?: 'xlsx' | 'pdf'; brouillons?: boolean } = {},
): Promise<void> {
  const { format = 'xlsx', brouillons = true } = options;
  const res = await apiClient.get<Blob>('/api/exports/etat-recapitulatif', {
    params: { period, format, brouillons },
    responseType: 'blob',
  });
  const nom = parseContentDispositionFilename(
    res.headers['content-disposition'],
    `etat-recapitulatif-${period}.${format}`,
  );
  downloadBlob(res.data as Blob, nom);
}
