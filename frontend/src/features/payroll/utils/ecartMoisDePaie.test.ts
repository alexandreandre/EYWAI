import { describe, expect, it } from 'vitest';
import { phrasesMoisDePaie } from './ecartMoisDePaie';

describe('phrasesMoisDePaie (séance du 04/12)', () => {
  it('sur le mois de la paie en cours : l’étiquette seule', () => {
    expect(phrasesMoisDePaie({ year: 2026, month: 11 }, { year: 2026, month: 11 })).toEqual({
      etiquette: 'Paie de novembre 2026',
      ecart: null,
      revenir: null,
    });
  });

  it('un autre mois se voit, avec de quoi revenir', () => {
    expect(phrasesMoisDePaie({ year: 2026, month: 12 }, { year: 2026, month: 11 })).toEqual({
      etiquette: 'Paie de novembre 2026',
      ecart: 'Vous êtes sur décembre, la paie en cours est novembre.',
      revenir: 'Revenir à novembre',
    });
  });

  it('d’une année à l’autre, l’année est dite', () => {
    const p = phrasesMoisDePaie({ year: 2027, month: 1 }, { year: 2026, month: 12 });
    expect(p.ecart).toBe('Vous êtes sur janvier 2027, la paie en cours est décembre 2026.');
    expect(p.revenir).toBe('Revenir à décembre 2026');
  });
});
