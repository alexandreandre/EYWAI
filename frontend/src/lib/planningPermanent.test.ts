import { describe, expect, it } from 'vitest';
import {
  debutDeLaSuite,
  depuisPourLaGeneration,
  periodeDuPlan,
  premierDuMoisSuivant,
} from './planningPermanent';

describe('planningPermanent', () => {
  it('le mois suivant passe l’année', () => {
    expect(premierDuMoisSuivant(2026, 12)).toBe('2027-01-01');
    expect(premierDuMoisSuivant(2026, 9)).toBe('2026-10-01');
  });

  it('la suite part du mois d’après, jamais d’un mois passé', () => {
    expect(debutDeLaSuite(2026, 12, new Date(2026, 11, 13))).toBe('2027-01-01');
    expect(debutDeLaSuite(2026, 9, new Date(2026, 11, 13))).toBe('2026-12-01');
  });

  it('dit la période d’un plan, sans fin compris', () => {
    expect(periodeDuPlan('2026-12-01', '2026-12-31')).toBe('01/12/2026 → 31/12/2026');
    expect(periodeDuPlan('2026-12-01', null)).toBe('depuis le 01/12/2026, sans fin');
  });

  it('générer la suite part du mois en cours, quelle que soit l’année', () => {
    expect(depuisPourLaGeneration('suite', new Date(2027, 0, 15))).toEqual({ depuis: '2027-01-01' });
    expect(depuisPourLaGeneration('tout', new Date(2027, 0, 15))).toEqual({});
  });
});
