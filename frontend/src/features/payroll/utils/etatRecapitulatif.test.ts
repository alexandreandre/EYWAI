import { describe, expect, it } from 'vitest';

import { messageMoisEtat, moisDeLEtat } from './etatRecapitulatif';

describe('état récapitulatif : le mois', () => {
  it('écrit le mois en AAAA-MM', () => {
    expect(moisDeLEtat(2026, 3)).toBe('2026-03');
    expect(moisDeLEtat(2026, 11)).toBe('2026-11');
  });

  it('dit quand le mois manque', () => {
    expect(messageMoisEtat('')).toBe('Choisissez le mois.');
    expect(messageMoisEtat('2026-13')).toBe('Choisissez le mois.');
    expect(messageMoisEtat('2026-11')).toBeNull();
  });
});
