import { describe, expect, it } from 'vitest';
import { PAYROLL_REQUIRED_FIELD_LABELS } from './constants';

describe('PAYROLL_REQUIRED_FIELD_LABELS', () => {
  it('reprend les champs exigés par le serveur pour le calcul, type de contrat compris, sans le RIB', () => {
    // Même liste et même ordre que missing_payslip_fields (backend onboarding/profile) :
    // le RIB sert au virement, pas au calcul (01/12/2026).
    expect(PAYROLL_REQUIRED_FIELD_LABELS).toEqual([
      'Numéro de sécurité sociale',
      'Date de naissance',
      'Adresse postale',
      'Rémunération',
      'Type de contrat',
    ]);
  });
});
