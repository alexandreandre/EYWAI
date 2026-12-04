import { describe, expect, it } from 'vitest';

import {
  anneeCivile,
  douzeDerniersMois,
  messagePeriode,
  nomDeRepli,
  optionsParDefaut,
  periodeParDefaut,
} from './ficheIndividuelle';

describe('fiche individuelle : la période (lot L18)', () => {
  it('par défaut, les 12 derniers mois, le mois en cours compris', () => {
    expect(periodeParDefaut(new Date(2026, 11, 4))).toEqual({ debut: '2026-01', fin: '2026-12' });
    expect(periodeParDefaut(new Date(2026, 10, 27))).toEqual({ debut: '2025-12', fin: '2026-11' });
    expect(douzeDerniersMois(new Date(2027, 0, 15))).toEqual({ debut: '2026-02', fin: '2027-01' });
  });

  it('l’année civile reste proposée', () => {
    expect(anneeCivile(new Date(2026, 10, 27))).toEqual({ debut: '2026-01', fin: '2026-12' });
  });

  it('une période valide n’a pas de message', () => {
    expect(messagePeriode({ debut: '2025-11', fin: '2026-10' })).toBeNull();
  });

  it('dit pourquoi une période est refusée', () => {
    expect(messagePeriode({ debut: '', fin: '2026-12' })).toMatch(/premier mois/);
    expect(messagePeriode({ debut: '2026-12', fin: '2026-01' })).toMatch(/après le dernier/);
    expect(messagePeriode({ debut: '2022-01', fin: '2026-12' })).toMatch(/36 mois/);
  });
});

describe('fiche individuelle : mode, format et brouillons (04/12)', () => {
  it('par défaut : simple, Excel, brouillons comptés', () => {
    expect(optionsParDefaut(new Date(2026, 11, 4))).toEqual({
      debut: '2026-01',
      fin: '2026-12',
      mode: 'simple',
      format: 'xlsx',
      brouillons: true,
    });
  });

  it('nom de repli selon le mode et le format', () => {
    const options = { ...optionsParDefaut(new Date(2026, 11, 4)), mode: 'detaille' as const, format: 'pdf' as const };
    expect(nomDeRepli(options)).toBe('fiche-individuelle-detaillee-2026-01-2026-12.pdf');
  });
});
