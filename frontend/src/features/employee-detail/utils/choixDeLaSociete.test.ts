import { describe, expect, it } from 'vitest';

import {
  ajouterUnChoix,
  choixDeLaSociete,
  dateDuChoix,
  retirerUnChoix,
} from '@/features/employee-detail/utils/choixDeLaSociete';

describe('choix de la société sur la fiche', () => {
  it('lit la liste et écarte les notes vides', () => {
    expect(
      choixDeLaSociete({ choix_societe: [{ texte: 'Forfait jours sans accord' }, { texte: ' ' }, null] }),
    ).toEqual([{ texte: 'Forfait jours sans accord' }]);
    expect(choixDeLaSociete({})).toEqual([]);
    expect(choixDeLaSociete(undefined)).toEqual([]);
  });

  it("dit quand, jamais qui (Elsa, 28/12)", () => {
    expect(dateDuChoix({ texte: 'x', dit_par: 'Elsa', le: '2026-12-26' })).toBe('Noté le 26/12/2026');
    expect(dateDuChoix({ texte: 'x', dit_par: 'Elsa' })).toBe('');
  });

  it('ajoute une note datée du jour et en retire une', () => {
    const liste = ajouterUnChoix([], '  28 h sans avenant ', 'Elsa', new Date(2026, 11, 26));
    expect(liste).toEqual([{ texte: '28 h sans avenant', dit_par: 'Elsa', le: '2026-12-26' }]);
    expect(ajouterUnChoix(liste, '   ', 'Elsa')).toBe(liste);
    expect(retirerUnChoix(liste, 0)).toEqual([]);
  });
});
