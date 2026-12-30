import { describe, expect, it } from 'vitest';

import { lireHeures, lireNombre } from './nombreSaisi';

describe('lireNombre', () => {
  it('accepte le point et la virgule', () => {
    expect(lireNombre('12,5')).toBe(12.5);
    expect(lireNombre('12.5')).toBe(12.5);
    expect(lireNombre('-3,25')).toBe(-3.25);
    expect(lireNombre('0,5')).toBe(0.5);
    expect(lireNombre(',5')).toBe(0.5);
    expect(lireNombre('3,')).toBe(3);
  });

  it('ignore les espaces, l’euro et les séparateurs de milliers', () => {
    expect(lireNombre('1 234,56')).toBe(1234.56);
    expect(lireNombre('1 234,56 €')).toBe(1234.56);
    expect(lireNombre('1.234,56')).toBe(1234.56);
    expect(lireNombre('1,234.56')).toBe(1234.56);
  });

  it('rend null sur un texte illisible, jamais zéro', () => {
    expect(lireNombre('')).toBeNull();
    expect(lireNombre('-')).toBeNull();
    expect(lireNombre('abc')).toBeNull();
    expect(lireNombre('1,2,3')).toBeNull();
    expect(lireNombre(null)).toBeNull();
    expect(lireNombre(7)).toBe(7);
  });
});

describe('lireHeures', () => {
  it('lit les heures décimales et les heures et minutes', () => {
    expect(lireHeures('2,5')).toBe(2.5);
    expect(lireHeures('2h30')).toBe(2.5);
    expect(lireHeures('2 h 30')).toBe(2.5);
    expect(lireHeures('1:45')).toBe(1.75);
    expect(lireHeures('2h')).toBe(2);
    expect(lireHeures('3 heures')).toBe(3);
    expect(lireHeures('45 min')).toBe(0.75);
  });

  it('rend null plutôt qu’une partie du nombre', () => {
    for (const texte of ['2h75', '2h3x', '2 et demie', 'h30', '', null]) expect(lireHeures(texte), String(texte)).toBeNull();
  });
});
