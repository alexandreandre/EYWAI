/**
 * Champs indispensables au calcul d'un bulletin (aligné backend onboarding/profile,
 * `missing_payslip_fields`). Le RIB n'y est plus (01/12/2026) : il sert au virement.
 */
export const PAYROLL_REQUIRED_FIELD_LABELS = [
  'Numéro de sécurité sociale',
  'Date de naissance',
  'Adresse postale',
  'Rémunération',
  'Type de contrat',
] as const;
