import { describe, expect, it } from 'vitest';

import {
  ABSENT,
  lienDuDetail,
  montant,
  montantDeLigne,
  ongletDemande,
  statutDuBulletin,
  taux,
  valeurAvecUnite,
} from './detailDuBulletin';

describe('détail du bulletin : une valeur absente reste absente', () => {
  it('écrit « — » pour une valeur que le bulletin n’a pas, jamais 0', () => {
    expect(montant(null)).toBe(ABSENT);
    expect(montant(undefined)).toBe(ABSENT);
    expect(taux(null)).toBe(ABSENT);
    expect(valeurAvecUnite(null, 'h')).toBe(ABSENT);
  });

  it('garde un zéro enregistré', () => {
    expect(montant(0)).toBe('0,00');
    expect(valeurAvecUnite(0, 'j')).toBe('0,00 j');
  });

  it('écrit les montants et les taux à la française', () => {
    expect(montant(1234.5)).toBe('1 234,50');
    expect(montant(-654.19)).toBe('-654,19');
    expect(taux(6.9)).toBe('6,9');
    expect(taux(0.016)).toBe('0,016');
    expect(taux(12.5677)).toBe('12,5677');
    expect(valeurAvecUnite(151.67, 'h')).toBe('151,67 h');
    expect(valeurAvecUnite(15322.5, '€')).toBe('15 322,50 €');
  });

  it('laisse vide la colonne gain ou retenue que la ligne n’a pas', () => {
    expect(montantDeLigne(null)).toBe('');
    expect(montantDeLigne(87.97)).toBe('87,97');
  });
});

describe('statut et onglets', () => {
  it('dit si le bulletin est validé', () => {
    expect(statutDuBulletin('valide')).toBe('Validé');
    expect(statutDuBulletin('brouillon')).toBe('Brouillon, non validé');
    expect(statutDuBulletin(null)).toBe('Brouillon, non validé');
  });

  it('ouvre l’onglet demandé dans le lien, sinon celui par défaut', () => {
    expect(ongletDemande('corriger', 'detail')).toBe('corriger');
    expect(ongletDemande('inconnu', 'detail')).toBe('detail');
    expect(ongletDemande(null, 'detail')).toBe('detail');
  });

  it('le lien de la liste ouvre le détail', () => {
    expect(lienDuDetail('p-1')).toBe('/payslips/p-1/edit?onglet=detail');
  });
});
