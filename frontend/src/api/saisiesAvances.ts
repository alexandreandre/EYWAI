/**
 * API saisies sur salaire et avances (module backend saisies_avances).
 * Ne pas confondre avec `saisies.ts` (primes / monthly-inputs paie).
 */
import apiClient from './apiClient';

// =====================================================================
// TYPES
// =====================================================================

export type SalarySeizureType = 'saisie_arret' | 'pension_alimentaire' | 'atd' | 'satd';
export type SalarySeizureStatus = 'active' | 'suspended' | 'closed';
export type CalculationMode = 'fixe' | 'pourcentage' | 'barème_legal';
export type SalaryAdvanceStatus = 'pending' | 'approved' | 'rejected' | 'paid';
export type AdvanceType = 'avance_salaire' | 'acompte_salaire' | 'acompte_prime';
export type RepaymentMode = 'single' | 'multiple';
export type PaymentMethod = 'virement' | 'cheque' | 'especes';

type EmployeeLite = {
  id: string;
  first_name: string;
  last_name: string;
};

export interface SalarySeizure {
  id: string;
  company_id: string;
  employee_id: string;
  type: SalarySeizureType;
  reference_legale?: string;
  creditor_name: string;
  creditor_iban?: string;
  amount?: number;
  calculation_mode: CalculationMode;
  percentage?: number;
  start_date: string;
  end_date?: string;
  status: SalarySeizureStatus;
  priority: number;
  document_url?: string;
  notes?: string;
  /** Personnes à charge : relèvent les seuils du barème légal. */
  dependents_count?: number;
  /** Montant total de la dette ; vide : la saisie court sans fin. */
  montant_total?: number | null;
  /** Déjà retenu sur les bulletins, et reste dû (vides sans montant total). */
  total_retenu?: number | null;
  reste_du?: number | null;
  /** Nom complet joint à la liste RH. */
  employee_name?: string;
  created_at: string;
  updated_at: string;
  created_by?: string;
}

export interface SalarySeizureCreate {
  employee_id: string;
  type: SalarySeizureType;
  reference_legale?: string;
  creditor_name: string;
  creditor_iban?: string;
  amount?: number;
  calculation_mode?: CalculationMode;
  percentage?: number;
  start_date: string;
  end_date?: string;
  priority?: number;
  document_url?: string;
  notes?: string;
  dependents_count?: number;
  montant_total?: number;
}

export interface SalarySeizureUpdate {
  status?: SalarySeizureStatus;
  /** null efface la mensualité (saisie au barème légal : la quotité du mois). */
  amount?: number | null;
  calculation_mode?: CalculationMode;
  percentage?: number;
  end_date?: string;
  notes?: string;
  dependents_count?: number;
  /** null efface le montant total. */
  montant_total?: number | null;
}

export interface SalaryAdvance {
  id: string;
  company_id: string;
  employee_id: string;
  employee_name?: string;
  advance_type?: AdvanceType;
  accounting_account?: string;
  requested_amount: number;
  approved_amount?: number;
  requested_date: string;
  payment_date?: string;
  payment_method?: PaymentMethod;
  status: SalaryAdvanceStatus;
  repayment_mode: RepaymentMode;
  repayment_months: number;
  remaining_amount: number;
  remaining_to_pay?: number;
  request_comment?: string;
  rejection_reason?: string;
  prime_label?: string;
  prime_id?: string;
  prime_expected_amount?: number;
  prime_final_amount?: number;
  prime_reconciled_at?: string;
  prime_reconciled_payslip_id?: string;
  created_at: string;
  updated_at: string;
  approved_by?: string;
  approved_at?: string;
  plafond_net_override?: boolean;
  plafond_net_override_reason?: string;
  /** Le jour qui fixe le premier bulletin qui retient l'avance (premier
   * versement, sinon date de versement, sinon date demandée). */
  date_de_versement?: string | null;
  nb_versements?: number | null;
  /** Retenues de l'avance sur des bulletins encore en brouillon. */
  retenues_brouillon?: RetenueDeBrouillon[] | null;
  /** Pourquoi « Modifier » / « Annuler l'avance » est impossible ; vide : possible. */
  motif_non_modifiable?: string | null;
  motif_non_annulable?: string | null;
  /** Après une modification ou une annulation : les brouillons à régénérer. */
  a_regenerer?: string | null;
  /** Les brouillons que Martine a recalculés tout seuls juste après le geste. */
  bulletins_recalcules?: string | null;
}

export interface RetenueDeBrouillon {
  year: number;
  month: number;
  montant: number;
}

/** Correction d'une avance : un champ absent ne change pas. */
export interface SalaryAdvanceUpdate {
  requested_amount?: number;
  /** AAAA-MM-JJ */
  date_de_versement?: string;
}

export interface SalaryAdvanceCreate {
  employee_id?: string;
  requested_amount: number;
  requested_date: string;
  advance_type?: AdvanceType;
  repayment_mode?: RepaymentMode;
  repayment_months?: number;
  request_comment?: string;
  prime_label?: string;
  prime_id?: string;
  prime_expected_amount?: number;
  plafond_net_override?: boolean;
  plafond_net_override_reason?: string;
  /** Case « Déjà versé le … » (RH) : AAAA-MM-JJ du versement, créé avec l'avance. */
  deja_verse_le?: string;
  mode_de_versement?: 'virement' | 'cheque' | 'especes';
}

export interface AcomptePrimeReconcile {
  prime_final_amount: number;
  year: number;
  month: number;
}

export interface SalaryAdvanceApprove {
  approved_amount?: number;
  payment_method?: PaymentMethod;
  repayment_mode?: RepaymentMode;
  repayment_months?: number;
}

export interface SalaryAdvanceReject {
  rejection_reason: string;
}

export interface AdvanceAvailableAmount {
  advance_type?: AdvanceType;
  daily_salary: number;
  days_worked: number;
  outstanding_advances: number;
  available_amount: number;
  max_advance_days: number;
  reference_net_salary: number;
  reference_payslip_year?: number | null;
  reference_payslip_month?: number | null;
  /** Aucun bulletin : la référence est le brut de la fiche, pas un net. */
  reference_depuis_fiche?: boolean;
  max_advance_from_net: number;
  max_advance_net_ratio: number;
  is_employee_right?: boolean;
  /** Acompte d'un mois passé : disponible calculé sur le mois entier. */
  mois_complet?: boolean;
}

// =====================================================================
// API FUNCTIONS - SAISIES
// =====================================================================

export async function createSalarySeizure(data: SalarySeizureCreate): Promise<SalarySeizure> {
  const response = await apiClient.post('/api/saisies-avances/salary-seizures', data);
  return response.data;
}

export async function getSalarySeizures(params?: {
  employee_id?: string;
  status?: SalarySeizureStatus;
}): Promise<SalarySeizure[]> {
  const response = await apiClient.get('/api/saisies-avances/salary-seizures', { params });
  return response.data;
}

export async function updateSalarySeizure(
  id: string,
  data: SalarySeizureUpdate
): Promise<SalarySeizure> {
  const response = await apiClient.patch(`/api/saisies-avances/salary-seizures/${id}`, data);
  return response.data;
}

export async function deleteSalarySeizure(id: string): Promise<void> {
  await apiClient.delete(`/api/saisies-avances/salary-seizures/${id}`);
}

// =====================================================================
// API FUNCTIONS - AVANCES
// =====================================================================

export async function createSalaryAdvance(data: SalaryAdvanceCreate): Promise<SalaryAdvance> {
  const response = await apiClient.post('/api/saisies-avances/salary-advances', data);
  return response.data;
}

async function getEmployeesLite(): Promise<EmployeeLite[]> {
  // IMPORTANT: adapte l'URL à TON endpoint réel qui liste les employés
  // Exemples possibles chez toi : '/api/employees', '/api/company/employees', etc.
  const response = await apiClient.get('/api/employees');
  return response.data;
}

export async function getSalaryAdvances(params?: {
  employee_id?: string;
  status?: SalaryAdvanceStatus;
  advance_type?: AdvanceType;
}): Promise<SalaryAdvance[]> {
  const [advancesRes, employees] = await Promise.all([
    apiClient.get('/api/saisies-avances/salary-advances', { params }),
    getEmployeesLite(),
  ]);

  const employeesById = new Map(
    (employees ?? []).map((e) => [e.id, `${e.first_name} ${e.last_name}`] as const)
  );

  const advances: SalaryAdvance[] = advancesRes.data ?? [];

  return advances.map((a) => ({
    ...a,
    employee_name: a.employee_name ?? employeesById.get(a.employee_id) ?? undefined,
  }));
}

export async function approveSalaryAdvance(
  id: string
): Promise<SalaryAdvance> {
  const response = await apiClient.patch(`/api/saisies-avances/salary-advances/${id}/approve`);
  return response.data;
}

export async function rejectSalaryAdvance(
  id: string,
  data: SalaryAdvanceReject
): Promise<SalaryAdvance> {
  const response = await apiClient.patch(`/api/saisies-avances/salary-advances/${id}/reject`, data);
  return response.data;
}

/** Corrige le montant ou la date de versement d'une avance (RH). Refusé (400)
 * si un bulletin validé l'a déjà retenue. */
export async function updateSalaryAdvance(
  id: string,
  data: SalaryAdvanceUpdate
): Promise<SalaryAdvance> {
  const response = await apiClient.patch(`/api/saisies-avances/salary-advances/${id}`, data);
  return response.data;
}

/** Annule une avance, quel que soit son statut, avec ses versements et ses
 * retenues de brouillon (RH). Refusé (400) si un bulletin validé l'a retenue. */
export async function cancelSalaryAdvance(
  id: string,
  motif?: string
): Promise<SalaryAdvance> {
  const response = await apiClient.patch(
    `/api/saisies-avances/salary-advances/${id}/cancel`,
    motif && motif.trim() ? { motif: motif.trim() } : {}
  );
  return response.data;
}

export async function getMySalaryAdvances(): Promise<SalaryAdvance[]> {
  const response = await apiClient.get('/api/saisies-avances/employees/me/salary-advances');
  return response.data;
}

export async function getMyAdvanceAvailable(
  advanceType: AdvanceType = 'avance_salaire'
): Promise<AdvanceAvailableAmount> {
  const response = await apiClient.get('/api/saisies-avances/employees/me/advance-available', {
    params: { advance_type: advanceType },
  });
  return response.data;
}

export async function getEmployeeAdvanceAvailable(
  employeeId: string,
  params?: { year?: number; month?: number; advance_type?: AdvanceType },
): Promise<AdvanceAvailableAmount> {
  const response = await apiClient.get(
    `/api/saisies-avances/employees/${employeeId}/advance-available`,
    { params },
  );
  return response.data;
}

export async function reconcileAcomptePrime(
  id: string,
  data: AcomptePrimeReconcile
): Promise<SalaryAdvance> {
  const response = await apiClient.patch(
    `/api/saisies-avances/salary-advances/${id}/reconcile-prime`,
    data
  );
  return response.data;
}

// =====================================================================
// API FUNCTIONS - PAIEMENTS D'AVANCES
// =====================================================================

export interface SalaryAdvancePayment {
  id: string;
  advance_id: string;
  company_id: string;
  payment_amount: number;
  payment_date: string;
  payment_method?: 'virement' | 'cheque' | 'especes';
  proof_file_path?: string;
  proof_file_name?: string;
  proof_file_type?: string;
  notes?: string;
  created_at: string;
  created_by?: string;
  /** Les brouillons à régénérer après ce versement. */
  a_regenerer?: string | null;
  /** Les brouillons recalculés tout seuls juste après. */
  bulletins_recalcules?: string | null;
}

export interface SalaryAdvancePaymentCreate {
  advance_id: string;
  payment_amount: number;
  payment_date: string;
  payment_method?: 'virement' | 'cheque' | 'especes';
  proof_file_path?: string;
  proof_file_name?: string;
  proof_file_type?: string;
  notes?: string;
}

export interface SignedUploadURL {
  path: string;
  signedURL: string;
}

export async function getPaymentUploadUrl(filename: string): Promise<SignedUploadURL> {
  const response = await apiClient.post('/api/saisies-avances/advance-payments/upload-url', { filename });
  return response.data;
}

export async function uploadPaymentFile(signedURL: string, file: File): Promise<void> {
  const secureUrl = signedURL.replace(/^http:\/\//i, 'https://');
  const response = await fetch(secureUrl, {
    method: 'PUT',
    headers: {
      'Content-Type': file.type,
    },
    body: file,
  });

  if (!response.ok) {
    const errorBody = await response.text();
    throw new Error(`Échec de l'upload vers Supabase Storage. Statut: ${response.status}`);
  }
}

export async function createAdvancePayment(data: SalaryAdvancePaymentCreate): Promise<SalaryAdvancePayment> {
  const response = await apiClient.post('/api/saisies-avances/advance-payments', data);
  return response.data;
}

export async function getAdvancePayments(advance_id: string): Promise<SalaryAdvancePayment[]> {
  const response = await apiClient.get(`/api/saisies-avances/advances/${advance_id}/payments`);
  return response.data;
}

export async function getPaymentProofUrl(payment_id: string): Promise<{ url: string }> {
  const response = await apiClient.get(`/api/saisies-avances/advance-payments/${payment_id}/proof-url`);
  return response.data;
}

export async function deleteAdvancePayment(
  payment_id: string
): Promise<{ success: boolean; a_regenerer?: string | null; bulletins_recalcules?: string | null }> {
  const response = await apiClient.delete(`/api/saisies-avances/advance-payments/${payment_id}`);
  return response.data ?? { success: true };
}
