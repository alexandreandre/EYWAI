import { describe, expect, it } from 'vitest';

import { avertissementNir, cleDuNir, nirAvecCle, nettoyerNir } from './nir';

// Numéros fictifs ; clés recalculées à part (97 − NIR mod 97, 2A → 19, 2B → 18).
describe('clé du NIR', () => {
  it('calcule la clé d’un NIR à 13 chiffres', () => {
    expect(cleDuNir('1841276451089')).toBe(46);
    expect(cleDuNir('2690549588157')).toBe(80);
    expect(cleDuNir('1850578006084')).toBe(91);
  });

  it('calcule la clé d’un NIR né en Corse (2A, 2B)', () => {
    expect(cleDuNir('293092A123456')).toBe(43);
    expect(cleDuNir('172042b048123')).toBe(63);
  });

  it('refuse de calculer sur un numéro non conforme', () => {
    expect(cleDuNir('184127645108')).toBeNull();
    expect(cleDuNir('9841276451089')).toBeNull();
    expect(cleDuNir('18412764510AB')).toBeNull();
  });

  it('ne garde que les caractères utiles', () => {
    expect(nettoyerNir(' 1 84 12-76.451 089 ')).toBe('1841276451089');
  });
});

describe('NIR repris de la DSN sans sa clé', () => {
  it('Martine ajoute la clé, sur deux chiffres', () => {
    expect(nirAvecCle('1 84 12 76 451 089')).toBe('184127645108946');
    expect(nirAvecCle('1010199123456')).toBe('101019912345682');
    expect(nirAvecCle('293092a123456')).toBe('293092A12345643');
  });

  it('un NIR complet, faux ou incomplet part tel quel', () => {
    expect(nirAvecCle('184127645108946')).toBe('184127645108946');
    expect(nirAvecCle('184127645108900')).toBe('184127645108900');
    expect(nirAvecCle('18412764')).toBe('18412764');
    expect(nirAvecCle('')).toBe('');
  });
});

describe('avertissement sous le champ, jamais bloquant', () => {
  it('rien à dire pour un NIR vide ou juste', () => {
    expect(avertissementNir('')).toBeNull();
    expect(avertissementNir(null)).toBeNull();
    expect(avertissementNir('184127645108946')).toBeNull();
    expect(avertissementNir('2 93 09 2A 123 456 43')).toBeNull();
  });

  it('clé absente : annonce la clé ajoutée', () => {
    expect(avertissementNir('1841276451089')).toBe('Clé absente : Martine l’ajoute à l’enregistrement (46).');
  });

  it('clé fausse : donne la bonne', () => {
    expect(avertissementNir('184127645108912')).toMatch(/^Clé incorrecte : la clé calculée est 46, pas 12\./);
  });

  it('numéro incomplet ou non conforme : le dit', () => {
    expect(avertissementNir('29005730080')).toMatch(/^Numéro de sécurité sociale incomplet/);
    expect(avertissementNir('9841276451089')).toMatch(/^Numéro de sécurité sociale non conforme/);
  });
});
