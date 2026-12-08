import { describe, expect, it } from 'vitest';

import {
  heuresAEnvoyer,
  heuresDeLaJournee,
  heuresDesJours,
  heuresTapees,
  moisDesJours,
  phraseTotal,
  refusDePrise,
} from './poseDeRecuperation';

// Un 31 h : 7 h par jour, 3 h le mercredi 16/12.
const PLANNING = {
  '2026-12': [
    { jour: 15, type: 'travail', heures_prevues: 7 },
    { jour: 16, type: 'travail', heures_prevues: 3 },
    { jour: 17, type: 'conges_payes', heures_prevues: 0 },
  ],
};
const journee = (iso: string) => heuresDeLaJournee(iso, PLANNING, 31);

describe('une journée vaut les heures prévues ce jour-là', () => {
  it('pas un cinquième de la semaine', () => {
    expect(journee('2026-12-15')).toBe(7);
    expect(journee('2026-12-16')).toBe(3);
  });

  it('sinon, sans heures au planning, un cinquième de la semaine', () => {
    expect(journee('2026-12-17')).toBe(6.2);
    expect(heuresDeLaJournee('2027-01-04', PLANNING, null)).toBe(7);
  });
});

describe('journée, demi-journée ou heures', () => {
  const jours = ['2026-12-15', '2026-12-16'];

  it('journée : rien à taper, le serveur lit le planning', () => {
    const heures = heuresDesJours('journee', jours, {}, journee);
    expect(heures).toEqual({ '2026-12-15': 7, '2026-12-16': 3 });
    expect(refusDePrise(heures)).toBeNull();
    expect(heuresAEnvoyer('journee', heures)).toBeUndefined();
    expect(phraseTotal('journee', heures)).toBe('Total : 10 h (2 jours).');
  });

  it('demi-journée : la moitié des heures prévues, jamais 0,5 h', () => {
    const heures = heuresDesJours('demi', ['2026-12-15'], { '2026-12-15': '0.5' }, journee);
    expect(heuresAEnvoyer('demi', heures)).toEqual({ '2026-12-15': 3.5 });
    expect(phraseTotal('demi', heures)).toBe('Total : 3,50 h (1 demi-journée).');
  });

  it('heures : 1 h en fin de journée', () => {
    const heures = heuresDesJours('heures', ['2026-12-15'], { '2026-12-15': '1' }, journee);
    expect(heuresAEnvoyer('heures', heures)).toEqual({ '2026-12-15': 1 });
    expect(phraseTotal('heures', heures)).toBe('Total : 1 h.');
  });

  it('heures : une case vide ne devient plus une journée, elle se complète', () => {
    const heures = heuresDesJours('heures', jours, { '2026-12-15': '1,5' }, journee);
    expect(heures).toEqual({ '2026-12-15': 1.5, '2026-12-16': null });
    expect(refusDePrise(heures)).toBe('Indiquez le nombre d’heures de chaque jour.');
    expect(refusDePrise({ '2026-12-15': 13 })).toBe('Pas plus de 12 heures par jour.');
  });
});

it('lit les heures tapées et les mois à lire', () => {
  expect([heuresTapees('1,5'), heuresTapees('0'), heuresTapees(''), heuresTapees(undefined)]).toEqual([1.5, null, null, null]);
  expect(moisDesJours(['2027-01-04', '2026-12-31', '2026-12-30'])).toEqual(['2026-12', '2027-01']);
});
