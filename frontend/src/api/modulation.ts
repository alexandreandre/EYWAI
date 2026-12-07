import apiClient from '@/api/apiClient';

export type HsRoutingPolicy = 'pay_all' | 'account_all' | 'franchise' | 'manual';

export interface ModulationSettings {
  company_id: string;
  enabled: boolean;
  configured: boolean;
  reference_period_months: number;
  average_weekly_hours: number;
  weekly_high_hours: number;
  weekly_low_hours: number;
  high_weeks_per_cycle: number;
  low_weeks_per_cycle: number;
  cycle_start_week_iso: string | null;
  pay_smoothed: boolean;
  weekly_cap_hours: number;
  theoretical_annual_hours: number | null;
  hour_account_enabled: boolean;
  hs_franchise_hours_per_period: number | null;
  hs_franchise_period: 'month' | 'pay_period';
  max_account_balance_hours: number | null;
  account_credit_source: 'overtime_only' | 'surplus_over_modulated';
  recovery_absence_enabled: boolean;
  recovery_debit_timing: 'on_validation' | 'on_payroll';
  hs_routing_policy: HsRoutingPolicy;
  /** Salariés qui suivent leur propre règle d'heures sup (posée sur leur fiche). */
  salaries_regle_propre?: number;
  /** Dont « toujours au compteur » : le compteur ne se coupe pas sans eux. */
  salaries_toujours_au_compteur?: number;
}

export type ModulationSettingsUpdate = Partial<
  Omit<
    ModulationSettings,
    'company_id' | 'configured' | 'salaries_regle_propre' | 'salaries_toujours_au_compteur'
  >
>;

/** Règle d'heures sup propre au salarié ; null : celle de la société. */
export type RegleHeuresSupSalarie = 'pay_all' | 'account_all' | null;

export interface RegleHeuresSupDuSalarie {
  regle: RegleHeuresSupSalarie;
  regle_societe: HsRoutingPolicy;
  compteur_ouvert: boolean;
}

export interface WeekScheduleTemplate {
  id?: string;
  name: string;
  weekly_hours: number;
  day_configs: Record<string, unknown>[];
  modulation_tier: 'high' | 'low' | 'neutral';
  is_active: boolean;
  team_id?: string | null;
  description?: string | null;
}

export interface WorkTimePeriod {
  id?: string;
  label: string;
  start_date: string;
  end_date?: string | null;
  daily_reference_hours?: number | null;
  weekly_reference_hours?: number | null;
  affects_payroll: boolean;
  affects_planning: boolean;
  default_week_template_id?: string | null;
  is_active: boolean;
}

export interface OvertimeRoutingRow {
  employee_id: string;
  employee_name: string;
  total_hs_hours: number;
  hours_to_pay: number;
  hours_to_account: number;
  status: string;
  note?: string | null;
}

export interface ModulationOverviewRow {
  employee_id: string;
  first_name: string;
  last_name: string;
  theoretical_hours: number;
  actual_hours: number;
  balance_hours: number;
  account_balance_hours: number;
  period_credited_hours: number;
  period_paid_hours: number;
  /** Vrai quand aucun compteur n'existe : les heures sont un repli, pas un relevé. */
  estimated?: boolean;
  /** Faux quand le salarié n'a jamais eu de mouvement au compteur (toutes années). */
  has_movements?: boolean;
}

export interface ModulationMovement {
  id: string;
  employee_id: string;
  year: number;
  month: number | null;
  movement_type: string;
  hours: number;
  status: string;
  source: string;
  reference_id: string | null;
  metadata: Record<string, unknown>;
  note: string | null;
  created_at: string | null;
}

/** Le solde repris d'une année (solde initial, ajustement de reprise). */
export interface SoldeRepris {
  year: number;
  /** Mois du solde repris (9 : au 30/09) ; null : début d'année. */
  month: number | null;
  hours: number;
  notes: string[];
  /** Les mouvements que « Solde initial » remplace (toutes les reprises de l'année). */
  movement_count?: number;
  /** Leurs mois (null : début d'année). */
  months?: (number | null)[];
}

export interface ModulationWorkflowStatus {
  pending_movements: number;
  over_balance_employees: number;
  alert_count: number;
  hour_account_enabled: boolean;
  modulation_enabled: boolean;
}

export async function getModulationSettings(): Promise<ModulationSettings> {
  const { data } = await apiClient.get<ModulationSettings>('/api/modulation/settings');
  return data;
}

export async function updateModulationSettings(
  payload: ModulationSettingsUpdate,
): Promise<ModulationSettings> {
  const { data } = await apiClient.patch<ModulationSettings>(
    '/api/modulation/settings',
    payload,
  );
  return data;
}

export async function listWeekTemplates(): Promise<WeekScheduleTemplate[]> {
  const { data } = await apiClient.get<WeekScheduleTemplate[]>(
    '/api/modulation/week-templates',
  );
  return data;
}

export async function createWeekTemplate(
  payload: WeekScheduleTemplate,
): Promise<WeekScheduleTemplate> {
  const { data } = await apiClient.post<WeekScheduleTemplate>(
    '/api/modulation/week-templates',
    payload,
  );
  return data;
}

export async function deleteWeekTemplate(templateId: string): Promise<void> {
  await apiClient.delete(`/api/modulation/week-templates/${templateId}`);
}

export async function getModulationOverview(
  year?: number,
): Promise<ModulationOverviewRow[]> {
  const { data } = await apiClient.get<ModulationOverviewRow[]>(
    '/api/modulation/overview',
    { params: year ? { year } : undefined },
  );
  return data;
}

export async function getEmployeeModulationMovements(
  employeeId: string,
  year?: number,
): Promise<ModulationMovement[]> {
  const { data } = await apiClient.get<ModulationMovement[]>(
    `/api/modulation/employees/${employeeId}/movements`,
    { params: year ? { year } : undefined },
  );
  return data;
}

/**
 * « Solde initial » : REMPLACE le solde repris de l'année (l'ancien reste au
 * détail, « Remplacé »). Ne s'ajoute plus (lot SOLDES).
 */
export async function createOpeningBalance(
  employeeId: string,
  hours: number,
  options: { year: number; note?: string },
): Promise<ModulationMovement> {
  const { data } = await apiClient.post<ModulationMovement>(
    `/api/modulation/employees/${employeeId}/opening-balance`,
    { hours, year: options.year, note: options.note },
  );
  return data;
}

/** Le solde repris de chaque année : ce que « Solde initial » remplace. */
export async function getOpeningBalances(employeeId: string): Promise<SoldeRepris[]> {
  const { data } = await apiClient.get<SoldeRepris[]>(
    `/api/modulation/employees/${employeeId}/opening-balances`,
  );
  return data;
}

export async function getModulationWorkflowStatus(): Promise<ModulationWorkflowStatus> {
  const { data } = await apiClient.get<ModulationWorkflowStatus>(
    '/api/modulation/workflow-status',
  );
  return data;
}

export async function applyModulationPreset(
  preset: string,
): Promise<ModulationSettings> {
  const { data } = await apiClient.post<ModulationSettings>(
    `/api/modulation/settings/apply-preset/${preset}`,
  );
  return data;
}

export async function createModulationAdjustment(
  employeeId: string,
  hours: number,
  note?: string,
): Promise<ModulationMovement> {
  const { data } = await apiClient.post<ModulationMovement>(
    '/api/modulation/adjustments',
    { employee_id: employeeId, hours, note },
  );
  return data;
}

export async function updateWeekTemplate(
  templateId: string,
  payload: WeekScheduleTemplate,
): Promise<WeekScheduleTemplate> {
  const { data } = await apiClient.put<WeekScheduleTemplate>(
    `/api/modulation/week-templates/${templateId}`,
    payload,
  );
  return data;
}

export async function listWorkTimePeriods(): Promise<WorkTimePeriod[]> {
  const { data } = await apiClient.get<WorkTimePeriod[]>(
    '/api/modulation/work-time-periods',
  );
  return data;
}

export async function createWorkTimePeriod(
  payload: WorkTimePeriod,
): Promise<WorkTimePeriod> {
  const { data } = await apiClient.post<WorkTimePeriod>(
    '/api/modulation/work-time-periods',
    payload,
  );
  return data;
}

export async function updateWorkTimePeriod(
  periodId: string,
  payload: Partial<WorkTimePeriod>,
): Promise<WorkTimePeriod> {
  const { data } = await apiClient.patch<WorkTimePeriod>(
    `/api/modulation/work-time-periods/${periodId}`,
    payload,
  );
  return data;
}

export async function deleteWorkTimePeriod(periodId: string): Promise<void> {
  await apiClient.delete(`/api/modulation/work-time-periods/${periodId}`);
}

export async function listOvertimeRouting(
  year: number,
  month: number,
): Promise<OvertimeRoutingRow[]> {
  const { data } = await apiClient.get<OvertimeRoutingRow[]>(
    '/api/modulation/overtime-routing',
    { params: { year, month } },
  );
  return data;
}

export async function upsertOvertimeRouting(
  employeeId: string,
  year: number,
  month: number,
  payload: { hours_to_pay: number; hours_to_account: number; note?: string; submit_validated?: boolean },
): Promise<OvertimeRoutingRow> {
  const { data } = await apiClient.put<OvertimeRoutingRow>(
    `/api/modulation/overtime-routing/${employeeId}`,
    payload,
    { params: { year, month } },
  );
  return data;
}

/** Le choix du mois : payer, mettre au compteur, ou revenir à la règle de la société. */
export async function choisirLeMoisRecuperation(
  employeeId: string,
  year: number,
  month: number,
  payload: { choix: 'payer' | 'compteur' | 'regle'; heures_sup: number },
  companyId?: string | null,
): Promise<void> {
  await apiClient.put(`/api/modulation/recuperation/${employeeId}/mois`, payload, {
    params: { year, month, ...(companyId ? { company_id: companyId } : {}) },
  });
}

/** Payer des heures du compteur sur le bulletin du mois. */
export async function payerSoldeRecuperation(
  employeeId: string,
  year: number,
  month: number,
  heures: number,
  companyId?: string | null,
): Promise<void> {
  await apiClient.post(
    `/api/modulation/recuperation/${employeeId}/paiement`,
    { heures },
    { params: { year, month, ...(companyId ? { company_id: companyId } : {}) } },
  );
}

/** Les heures payées sur le bulletin du mois reviennent au compteur. */
export async function annulerPaiementRecuperation(
  employeeId: string,
  year: number,
  month: number,
  companyId?: string | null,
): Promise<void> {
  await apiClient.delete(`/api/modulation/recuperation/${employeeId}/paiement`, {
    params: { year, month, ...(companyId ? { company_id: companyId } : {}) },
  });
}

/** La règle des heures sup du salarié (fiche du salarié). */
export async function getRegleHeuresSup(employeeId: string): Promise<RegleHeuresSupDuSalarie> {
  const { data } = await apiClient.get<RegleHeuresSupDuSalarie>(
    `/api/modulation/employees/${employeeId}/regle-heures-sup`,
  );
  return data;
}

/** Pose la règle propre au salarié, ou le rend à la règle de la société (null). */
export async function setRegleHeuresSup(
  employeeId: string,
  regle: RegleHeuresSupSalarie,
): Promise<RegleHeuresSupDuSalarie> {
  const { data } = await apiClient.put<RegleHeuresSupDuSalarie>(
    `/api/modulation/employees/${employeeId}/regle-heures-sup`,
    { regle },
  );
  return data;
}
