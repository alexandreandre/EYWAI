import { describe, expect, it } from 'vitest';
import { primeDepuisSaisie } from '@/features/payroll/utils/correctionsBulletin';
import {
  PRIME_RACHAT_DE_JOURS,
  champsDuRachat,
  erreurDuRachat,
  libelleJoursRachetes,
  montantDuRachat,
} from './rachatDeJours';

describe('rachat de jours de repos (forfait jours)', () => {
  it('3 jours à 200 € majorés de 10 % font 660 €', () => {
    expect(montantDuRachat(3, 200, 10)).toBe(660);
    expect(montantDuRachat(2.5, 181.82, 25)).toBe(568.19);
  });

  it('rien tant qu’il manque un nombre', () => {
    expect(montantDuRachat('', 200, 10)).toBeNull();
    expect(montantDuRachat(3, null, 10)).toBeNull();
    expect(montantDuRachat(3, 200, '')).toBeNull();
  });

  it('dit ce qui manque', () => {
    expect(erreurDuRachat({ nombreDeSalaries: 2, jours: 3, auForfaitJours: true })).toMatch(/un seul salarié/);
    expect(erreurDuRachat({ nombreDeSalaries: 1, jours: 3, auForfaitJours: false })).toMatch(/pas au forfait jours/);
    expect(erreurDuRachat({ nombreDeSalaries: 1, jours: '', auForfaitJours: true })).toMatch(/nombre de jours/);
    // Valeur du jour non lue : la saisie reste possible, le montant se tape.
    expect(erreurDuRachat({ nombreDeSalaries: 1, jours: 3, auForfaitJours: null })).toBeNull();
  });

  it('le nombre de jours part avec le rachat, et seulement lui', () => {
    expect(champsDuRachat(PRIME_RACHAT_DE_JOURS, 3)).toEqual({ payroll_quantity: 3, quantity_kind: 'count' });
    expect(champsDuRachat('prime_partage_valeur', 3)).toEqual({});
    expect(champsDuRachat(null, 3)).toEqual({});
  });

  it('ajouté depuis le bulletin, il garde son nombre de jours', () => {
    const saisie = {
      employee_id: 'e', year: 2026, month: 12, name: 'Rachat de jours de repos (forfait jours)', amount: 660,
      is_socially_taxed: true, is_taxable: true, payroll_quantity: 3,
    };
    expect(primeDepuisSaisie({ ...saisie, catalog_prime_id: PRIME_RACHAT_DE_JOURS }).payroll_quantity).toBe(3);
    expect(primeDepuisSaisie({ ...saisie, catalog_prime_id: null })).not.toHaveProperty('payroll_quantity');
  });

  it('la liste des primes montre les jours', () => {
    expect(libelleJoursRachetes({ catalog_prime_id: PRIME_RACHAT_DE_JOURS, payroll_quantity: 2.5 })).toBe('2,5 jours');
    expect(libelleJoursRachetes({ catalog_prime_id: 'autre', payroll_quantity: 2 })).toBeNull();
  });
});
