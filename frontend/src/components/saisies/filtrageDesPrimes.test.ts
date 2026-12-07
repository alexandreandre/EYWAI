import { describe, expect, it } from 'vitest';

import {
  filtrerSaisies,
  messageAucuneSaisieFiltree,
  salariesDesSaisies,
  texteDuFiltre,
  typeDeLaSaisie,
  typesDesSaisies,
} from './filtrageDesPrimes';

const SALARIES = [
  { id: 'a', first_name: 'Anne', last_name: 'Zola' },
  { id: 'b', first_name: 'Bruno', last_name: 'Abel' },
];
const SAISIES = [
  { id: '1', employee_id: 'a', name: 'Prime de panier' },
  { id: '2', employee_id: 'a', name: 'Prime de nuit' },
  { id: '3', employee_id: 'b', name: 'Prime de panier ' },
  { id: '4', employee_id: 'x', name: 'Prime de panier' },
];

describe('filtres de la liste des primes (04/12/2026)', () => {
  it('liste les salariés du mois par nom, avec leur nombre de saisies', () => {
    expect(salariesDesSaisies(SAISIES, SALARIES)).toMatchObject([
      { id: 'b', nom: 'Abel Bruno', nombre: 1 },
      { id: 'x', nom: 'Salarié inconnu', nombre: 1 },
      { id: 'a', nom: 'Zola Anne', nombre: 2 },
    ]);
  });

  it("affiche et range sur le nom d'usage ; la recherche trouve aussi le nom de naissance", () => {
    const salaries = [{ ...SALARIES[0], nom_usage: 'Aubry' }, { ...SALARIES[1], nom_usage: 'Morel' }];
    const liste = salariesDesSaisies(SAISIES, salaries);
    expect(liste.map((s) => s.nom)).toEqual(['Aubry Anne', 'Morel Bruno', 'Salarié inconnu']);
    expect(liste[0].recherche).toContain('Zola Anne');
    expect(liste[0].recherche).toContain('Aubry Anne');
  });

  it('liste les types de prime du mois, espaces de fin compris', () => {
    expect(typesDesSaisies(SAISIES)).toEqual([
      { type: 'Prime de nuit', nombre: 1 },
      { type: 'Prime de panier', nombre: 3 },
    ]);
  });

  it('filtre par salarié, par type, ou les deux', () => {
    expect(filtrerSaisies(SAISIES, { salarieId: 'a' }).map((s) => s.id)).toEqual(['1', '2']);
    expect(filtrerSaisies(SAISIES, { type: 'Prime de panier' }).map((s) => s.id)).toEqual(['1', '3', '4']);
    expect(filtrerSaisies(SAISIES, { salarieId: 'a', type: 'Prime de panier' }).map((s) => s.id)).toEqual(['1']);
    expect(filtrerSaisies(SAISIES, {})).toHaveLength(4);
  });

  it('le type est le nom de la saisie, sans espace de fin', () => {
    expect(typeDeLaSaisie({ employee_id: 'a', name: 'Prime de panier ' })).toBe('Prime de panier');
  });

  it('dit ce qui est montré et pourquoi la liste est vide', () => {
    expect(texteDuFiltre(4, 4)).toBeNull();
    expect(texteDuFiltre(1, 40)).toBe('1 saisie affichée sur 40 ce mois-ci.');
    expect(messageAucuneSaisieFiltree({ type: 'Prime de nuit' })).toBe('Aucune saisie « Prime de nuit » sur ce mois.');
    expect(messageAucuneSaisieFiltree({ salarie: 'Anne Zola', type: 'Prime de nuit' })).toBe(
      'Aucune saisie « Prime de nuit » pour Anne Zola sur ce mois.',
    );
  });
});
