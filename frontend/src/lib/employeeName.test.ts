import { describe, expect, it } from 'vitest';

import {
  compareSalaries,
  displayLastName,
  displayNameNomPrenom,
  nomAffiche,
  searchableName,
  trierSalaries,
} from './employeeName';

// Données fictives.
describe('employeeName', () => {
  it("préfère le nom d'usage quand il existe", () => {
    const salariee = { first_name: 'Marie', last_name: 'EXEMPLE', nom_usage: 'MODELE' };
    expect(displayLastName(salariee)).toBe('MODELE');
    expect(displayNameNomPrenom(salariee)).toBe('MODELE Marie');
    expect(nomAffiche(salariee)).toBe('MODELE Marie');
  });

  it('replie sur le nom de naissance sinon', () => {
    expect(displayLastName({ last_name: 'BERNARD', nom_usage: null })).toBe('BERNARD');
    expect(displayLastName({ last_name: 'BERNARD', nom_usage: '  ' })).toBe('BERNARD');
    expect(nomAffiche({ first_name: 'Paul', last_name: 'BERNARD' })).toBe('BERNARD Paul');
  });

  it('la recherche couvre les deux noms', () => {
    const s = searchableName({ first_name: 'Marie', last_name: 'EXEMPLE', nom_usage: 'MODELE' });
    expect(s).toContain('EXEMPLE');
    expect(s).toContain('MODELE');
  });

  it('la recherche trouve chaque nom dans les deux ordres', () => {
    const s = searchableName({ first_name: 'Marie', last_name: 'EXEMPLE', nom_usage: 'MODELE' });
    for (const cherche of ['MODELE Marie', 'Marie MODELE', 'EXEMPLE Marie', 'Marie EXEMPLE']) {
      expect(s).toContain(cherche);
    }
    const sansUsage = searchableName({ first_name: 'Paul', last_name: 'BERNARD', nom_usage: null });
    expect(sansUsage).toBe('Paul BERNARD Paul');
    expect(searchableName({ last_name: 'BERNARD' })).toBe('BERNARD');
  });
});

describe('ordre des listes de salariés', () => {
  it("classe sur le nom affiché : le nom d'usage remplace le nom de naissance", () => {
    const liste = [
      { id: 'a', first_name: 'Marie', last_name: 'ALBERT', nom_usage: 'VIDAL' },
      { id: 'b', first_name: 'Paul', last_name: 'MOREAU' },
      { id: 'c', first_name: 'Luc', last_name: 'BLANC' },
    ];
    expect(trierSalaries(liste).map((e) => e.id)).toEqual(['c', 'b', 'a']);
  });

  it('puis le prénom, sans tenir compte des accents ni de la casse', () => {
    const liste = [
      { id: '1', first_name: 'Zoé', last_name: 'écrin' },
      { id: '2', first_name: 'Émile', last_name: 'ECRIN' },
      { id: '3', first_name: 'anne', last_name: 'Écrin' },
      { id: '4', first_name: 'Bruno', last_name: 'Dupont' },
    ];
    expect(trierSalaries(liste).map((e) => e.id)).toEqual(['4', '3', '2', '1']);
  });

  it('un nom composé ou à particule reste à sa place alphabétique', () => {
    const liste = [
      { id: 'x', first_name: 'Ana', last_name: 'DE LA FONTAINE' },
      { id: 'y', first_name: 'Ana', last_name: 'DELAGE' },
      { id: 'z', first_name: 'Ana', last_name: 'DAVID' },
    ];
    expect(trierSalaries(liste).map((e) => e.id)).toEqual(['z', 'x', 'y']);
  });

  it('ne modifie pas la liste reçue et tolère une liste absente', () => {
    const liste = [
      { first_name: 'B', last_name: 'Z' },
      { first_name: 'A', last_name: 'A' },
    ];
    const copie = [...liste];
    trierSalaries(liste);
    expect(liste).toEqual(copie);
    expect(trierSalaries(undefined)).toEqual([]);
    expect(trierSalaries(null)).toEqual([]);
  });

  it('compareSalaries sert directement à Array.sort', () => {
    const a = { first_name: 'Marie', last_name: 'ALBERT', nom_usage: 'VIDAL' };
    const b = { first_name: 'Marie', last_name: 'VIDAL' };
    // Même nom affiché et même prénom : le nom de naissance départage.
    expect(compareSalaries(a, b)).toBeLessThan(0);
    expect(compareSalaries(b, a)).toBeGreaterThan(0);
    expect(compareSalaries(a, { ...a })).toBe(0);
  });
});
