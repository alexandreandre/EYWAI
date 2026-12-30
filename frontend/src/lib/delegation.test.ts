import { describe, expect, it } from 'vitest';
import { getMonthPeriod, jourLocal } from './csePeriod';
import { effetDeLaSaisie, estTitulaire, formatHeures, libelleRole, partPrise } from './delegation';

describe('mois du compteur', () => {
  it('va du premier au dernier jour du mois, sans glisser à la veille', () => {
    expect(getMonthPeriod(2026, 11)).toMatchObject({
      periodStart: '2026-12-01',
      periodEnd: '2026-12-31',
      label: 'Décembre 2026',
    });
    expect(getMonthPeriod(2028, 1).periodEnd).toBe('2028-02-29');
  });

  it('garde le jour local juste après minuit', () => {
    expect(jourLocal(new Date(2026, 6, 1, 0, 30))).toBe('2026-07-01');
  });
});

describe('compteur des heures de délégation', () => {
  it('écrit les heures à la française', () => {
    expect(formatHeures(2.5)).toBe('2,5 h');
    expect(formatHeures(10)).toBe('10 h');
    expect(formatHeures(undefined)).toBe('0 h');
  });

  it('nomme les rôles et reconnaît les titulaires', () => {
    expect(libelleRole('suppleant')).toBe('Suppléant');
    expect(estTitulaire('secretaire')).toBe(true);
    expect(estTitulaire('suppleant')).toBe(false);
  });

  it('mesure la part prise sur le disponible', () => {
    expect(partPrise({ available_hours: 15, consumed_hours: 6 })).toBe(40);
    expect(partPrise({ available_hours: 10, consumed_hours: 12 })).toBe(100);
    expect(partPrise({ available_hours: 0, consumed_hours: 0 })).toBe(0);
  });

  it('annonce le reste ou le dépassement avant la saisie', () => {
    const credit = { available_hours: 10, consumed_hours: 7 };
    expect(effetDeLaSaisie(credit, 2, false)).toEqual({ reste: 1, depassement: 0 });
    expect(effetDeLaSaisie(credit, 5, false)).toEqual({ reste: 0, depassement: 2 });
    expect(effetDeLaSaisie(credit, 5, true)).toEqual({ reste: 3, depassement: 0 });
  });
});
