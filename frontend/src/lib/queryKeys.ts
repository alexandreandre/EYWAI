/** Préfixe commun pour isoler le cache par entreprise active */
export function companyQueryKey(companyId: string | undefined, ...parts: unknown[]) {
  return ['company', companyId ?? 'none', ...parts] as const;
}

export const queryKeys = {
  myCompanies: () => ['my-companies'] as const,
  adminGlobalStats: () => ['admin', 'global-stats'] as const,
  adminCompanies: () => ['admin', 'companies'] as const,
  employees: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'employees'),
  employee: (companyId: string | undefined, employeeId: string | undefined) =>
    companyQueryKey(companyId, 'employee', employeeId ?? 'none'),
  /** Départs de la société active : une lecture groupée, pas une par salarié. */
  employeeExits: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'employee-exits'),

  employeePayslips: (companyId: string | undefined, employeeId: string | undefined) =>
    companyQueryKey(companyId, 'employee', employeeId ?? 'none', 'payslips'),
  /** Onglets d'un bulletin. Sans société : l'identifiant du bulletin suffit. */
  payslipComparison: (payslipId: string) => ['payslip-comparison', payslipId] as const,
  payslipComparisonTous: () => ['payslip-comparison'] as const,
  payslipTrend: (payslipId: string) => ['payslip-trend', payslipId] as const,
  payslipTrendTous: () => ['payslip-trend'] as const,
  /** Report d'un net négatif sur le mois suivant (segment « payslips » : jamais persisté). */
  reportNetNegatif: (companyId: string | undefined, payslipId: string) =>
    companyQueryKey(companyId, 'payslips', 'report-net-negatif', payslipId),
  reportsNetNegatifDuMois: (companyId: string | undefined, year: number, month: number) =>
    companyQueryKey(companyId, 'payslips', 'report-net-negatif', 'mois', year, month),
  revueDuMois: (companyId: string | undefined, year: number, month: number) =>
    companyQueryKey(companyId, 'payslips', 'revue-du-mois', year, month),
  relectureIaDroits: () => ['relecture-ia', 'droits'] as const,
  relectureIaPreparation: (year: number, month: number) =>
    ['relecture-ia', 'preparation', year, month] as const,
  relectureIaEtat: () => ['relecture-ia', 'etat'] as const,
  relectureIaARegarder: (companyId: string | undefined, year: number, month: number) =>
    companyQueryKey(companyId, 'relecture-ia', 'a-regarder', year, month),
  /** Onglet « Détail » d'un bulletin (segment « payslips » : jamais persisté). */
  detailDuBulletin: (companyId: string | undefined, payslipId: string, version: string | null | undefined) =>
    companyQueryKey(companyId, 'payslips', 'detail', payslipId, version ?? ''),
  lignesCorrigeables: (companyId: string | undefined, payslipId: string, version: string | null | undefined) =>
    companyQueryKey(companyId, 'payslips', 'lignes-corrigeables', payslipId, version ?? ''),
  reportNetNegatifTous: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'payslips', 'report-net-negatif'),
  payslipsAnomalies: (companyId: string | null | undefined, year: number, month: number) =>
    ['payslips-anomalies', companyId ?? 'none', year, month] as const,
  payslipsAnomaliesTousMois: (companyId: string | null | undefined) =>
    ['payslips-anomalies', companyId ?? 'none'] as const,
  employeeAbsenceBalances: (
    companyId: string | undefined,
    employeeId: string | undefined,
  ) => companyQueryKey(companyId, 'employee', employeeId ?? 'none', 'absence-balances'),
  collectiveAgreements: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'collective-agreements'),
  dashboardAll: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'dashboard', 'all'),
  hrDeadlineCandidates: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'hr-deadline-candidates'),
  residencePermitStats: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'dashboard', 'residence-permit-stats'),
  ribAlerts: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'rib-alerts', { unread: true }),
  medicalSettings: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'medical', 'settings'),
  medicalKpis: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'medical', 'kpis'),
  annualReviews: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'annual-reviews'),
  recruitmentSettings: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'recruitment', 'settings'),
  recruitmentCandidates: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'recruitment', 'candidates'),
  pendingSignaturesRh: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'signatures', 'pending-rh'),
  onboardingHubDashboard: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'onboarding', 'hub', 'dashboard'),
  absences: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'absences'),
  leaveSettings: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'leave-settings'),
  leaveBalancesOverview: (companyId: string | undefined, year?: number) =>
    companyQueryKey(companyId, 'leave-balances-overview', year ?? 'current'),
  rttYearEndOverview: (companyId: string | undefined, year?: number) =>
    companyQueryKey(companyId, 'rtt-year-end-overview', year ?? 'current'),
  overtimeContingentSettings: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'overtime-contingent', 'settings'),
  overtimeContingentOverview: (
    companyId: string | undefined,
    year: number,
    referenceDate: string,
  ) => companyQueryKey(companyId, 'overtime-contingent', 'overview', year, referenceDate),
  overtimeContingentDetail: (
    companyId: string | undefined,
    employeeId: string,
    year: number,
    referenceDate: string,
  ) =>
    companyQueryKey(
      companyId,
      'overtime-contingent',
      'detail',
      employeeId,
      year,
      referenceDate,
    ),
  cetSettings: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'cet', 'settings'),
  cetOverview: (companyId: string | undefined, year: number) =>
    companyQueryKey(companyId, 'cet', 'overview', year),
  cetMovements: (
    companyId: string | undefined,
    employeeId: string,
    year?: number,
  ) => companyQueryKey(companyId, 'cet', 'movements', employeeId, year ?? 'all'),
  cetPendingQueue: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'cet', 'pending'),
  cetPendingManager: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'cet', 'pending-manager'),
  fractionnementSettings: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'fractionnement', 'settings'),
  fractionnementPreview: (companyId: string | undefined, grantYear: number) =>
    companyQueryKey(companyId, 'fractionnement', 'preview', grantYear),
  cpSenioritySettings: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'cpSeniority', 'settings'),
  interviewCampaignSettings: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'interviewCampaign', 'settings'),
  cpSeniorityPreview: (companyId: string | undefined, grantYear: number) =>
    companyQueryKey(companyId, 'cpSeniority', 'preview', grantYear),
  leaveCampaignDashboard: (companyId: string | undefined, grantYear: number) =>
    companyQueryKey(companyId, 'leaveCampaign', 'dashboard', grantYear),
  modulationSettings: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'modulation', 'settings'),
  regleHeuresSup: (companyId: string | undefined, employeeId: string | undefined) =>
    companyQueryKey(companyId, 'employee', employeeId ?? 'none', 'regle-heures-sup'),
  punchAccountingSettings: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'punch-accounting', 'settings'),
  punchShiftSlots: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'punch-accounting', 'slots'),
  punchOvertimeReviews: (companyId: string | undefined, year: number, month: number) =>
    companyQueryKey(companyId, 'punch-accounting', 'reviews', year, month),
  modulationOverview: (companyId: string | undefined, year: number) =>
    companyQueryKey(companyId, 'modulation', 'overview', year),
  modulationMovements: (
    companyId: string | undefined,
    employeeId: string,
    year: number,
  ) => companyQueryKey(companyId, 'modulation', 'movements', employeeId, year),
  modulationOpeningBalances: (companyId: string | undefined, employeeId: string) =>
    companyQueryKey(companyId, 'modulation', 'opening-balances', employeeId),
  modulationWorkflowStatus: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'modulation', 'workflow-status'),
  workTimePeriods: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'modulation', 'work-time-periods'),
  weekTemplates: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'modulation', 'week-templates'),
  payrollVariableRules: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'payroll-variables', 'rules'),
  payrollSpecialDays: (companyId: string | undefined, year: number) =>
    companyQueryKey(companyId, 'payroll-variables', 'special-days', year),
  planningSettings: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'planning', 'settings'),
  employeeCetSummary: (
    userId: string | undefined,
    year?: number,
    month?: number,
  ) => ['employee', userId ?? 'none', 'cet', 'summary', year ?? 'cur', month ?? 'cur'] as const,
  employeeCetRhSummary: (
    companyId: string | undefined,
    employeeId: string,
    year?: number,
    month?: number,
  ) =>
    companyQueryKey(
      companyId,
      'cet',
      'employee',
      employeeId,
      year ?? 'cur',
      month ?? 'cur',
    ),
  planning: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'planning'),
  planningWeek: (companyId: string | undefined, weekStart: string) =>
    companyQueryKey(companyId, 'planning', 'week', weekStart),
  employeesPlanning: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'planning', 'employees'),
  planningShiftTypes: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'planning', 'shift-types'),
  saisies: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'saisies'),
  rates: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'rates'),
  ratesMonthly: () => ['rates', 'monthly'] as const,
  schedules: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'schedules'),
  salaryAdvances: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'salary-advances'),
  employeeLoans: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'employee-loans'),
  employeeLoansSelf: (userId: string | undefined) =>
    ['employee', userId ?? 'none', 'employee-loans'] as const,
  documents: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'documents'),
  documentsExplorer: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'documents', 'explorer'),
  employeeDashboard: (userId: string | undefined) =>
    ['employee', userId ?? 'none', 'dashboard'] as const,
  employeeDashboardAbsences: (
    userId: string | undefined,
    year: number,
    month: number
  ) => ['employee', userId ?? 'none', 'dashboard', 'absences', year, month] as const,
  employeeBadgeuseToday: (userId: string | undefined) =>
    ['employee', userId ?? 'none', 'badgeuse', 'today'] as const,
  employeeSalaryAdvances: (userId: string | undefined) =>
    ['employee', userId ?? 'none', 'salary-advances'] as const,
  formationDashboardCerts: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'formation', 'dashboard', 'cert-counts'),
  formationDashboardOverdue: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'formation', 'dashboard', 'overdue'),
  formationDashboardBudget: (companyId: string | undefined, year: number) =>
    companyQueryKey(companyId, 'formation', 'dashboard', 'budget', year),
  formationDashboardAchievement: (companyId: string | undefined, year: number) =>
    companyQueryKey(companyId, 'formation', 'dashboard', 'achievement', year),
  payrollPreflight: (companyId: string | undefined, year: number, month: number) =>
    companyQueryKey(companyId, 'payroll', 'preflight-anomalies', year, month),
  /** Préfixe de `payrollPreflight` : tous les mois de la société. */
  payrollPreflightTousMois: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'payroll', 'preflight-anomalies'),
  periodeVariables: (companyId: string | undefined, year: number, month: number) =>
    companyQueryKey(companyId, 'payroll', 'periode-variables', year, month),
  surchargesPeriodeVariables: (companyId: string | undefined, year: number) =>
    companyQueryKey(companyId, 'payroll', 'periode-variables-surcharges', year),
  companySettings: (companyId: string | undefined) =>
    companyQueryKey(companyId, 'company-settings'),
} as const;
