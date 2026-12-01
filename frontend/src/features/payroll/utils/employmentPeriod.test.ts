import { describe, expect, it } from 'vitest';
import {
  isEmployeePresentForPayrollMonth,
  payrollEmploymentBlockReason,
  payrollGenerationBlockReason,
  libelleDuBlocage,
} from './employmentPeriod';

describe('employmentPeriod', () => {
  const aurelien = { hire_date: '2026-03-23', contract_end_date: null };

  it.each([1, 2])('bloque le mois %s avant l’embauche', (month) => {
    expect(isEmployeePresentForPayrollMonth(aurelien, 2026, month)).toBe(false);
  });

  it('autorise le mois de l’embauche même si elle intervient en cours de mois', () => {
    expect(isEmployeePresentForPayrollMonth(aurelien, 2026, 3)).toBe(true);
  });

  it('bloque les mois postérieurs à la sortie', () => {
    const employee = { hire_date: '2025-01-01', contract_end_date: '2026-04-10' };
    expect(isEmployeePresentForPayrollMonth(employee, 2026, 5)).toBe(false);
    expect(payrollEmploymentBlockReason(employee, 2026, 5)).toContain('10/04/2026');
  });
});

describe('payrollGenerationBlockReason', () => {
  const nouveau = {
    hire_date: '2026-09-14',
    employment_status: 'en_onboarding',
    missing_payroll_fields: ['Numéro de sécurité sociale', 'Coordonnées bancaires (RIB)'],
  };

  it('une fiche à compléter bloque le bulletin, avec ce qui manque au calcul', () => {
    expect(payrollGenerationBlockReason(nouveau, 2026, 9)).toBe(
      'Fiche à compléter : Numéro de sécurité sociale'
    );
  });

  it("un RIB absent ne bloque pas le bulletin : la DSN n'en porte aucun (01/12/2026)", () => {
    expect(
      payrollGenerationBlockReason(
        { ...nouveau, employment_status: 'actif', missing_payroll_fields: ['Coordonnées bancaires (RIB)'] },
        2026,
        9
      )
    ).toBeNull();
  });

  it("avant l'embauche, c'est la date qui compte", () => {
    expect(payrollGenerationBlockReason(nouveau, 2026, 8)).toContain('14/09/2026');
  });

  it('une fiche complète, ou un départ, ne bloque pas', () => {
    expect(payrollGenerationBlockReason({ ...nouveau, missing_payroll_fields: [] }, 2026, 9)).toBeNull();
    expect(payrollGenerationBlockReason({ ...nouveau, employment_status: 'parti' }, 2026, 9)).toBeNull();
  });
});

describe('libelleDuBlocage', () => {
  it('une fiche à compléter n’est pas hors période d’emploi', () => {
    expect(libelleDuBlocage('Fiche à compléter : RIB')).toBe('Fiche à compléter');
  });

  it('avant l’entrée ou après la sortie, hors période d’emploi', () => {
    expect(libelleDuBlocage("Entrée dans l'entreprise le 14/09/2026")).toBe('Hors période d’emploi');
    expect(libelleDuBlocage("Sortie de l'entreprise le 15/09/2026")).toBe('Hors période d’emploi');
  });
});
