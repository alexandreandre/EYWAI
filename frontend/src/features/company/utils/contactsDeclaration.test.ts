import { describe, expect, it } from 'vitest';
import type { ContactDeclaration } from '@/api/dsnParametrage';
import {
  casesDuContact,
  cocherDestinataire,
  degrouperContacts,
  DESTINATAIRES,
  grouperContacts,
  nouveauContact,
  sansDestinataire,
} from './contactsDeclaration';

const contact = (nom: string, code: string): ContactDeclaration => ({
  nom,
  telephone: '0100000000',
  email: `${nom.toLowerCase()}@exemple.fr`,
  code_destinataire: code,
});

describe('grouperContacts', () => {
  it('ramène huit fois la même personne à une ligne et huit cases', () => {
    const liste = ['01', '02', '03', '04', '05', '06', '07', '08'].map((c) => contact('Paie', c));
    const groupes = grouperContacts(liste);
    expect(groupes).toHaveLength(1);
    expect(groupes[0].destinataires.map((d) => d.code)).toEqual(['01', '02', '03', '04', '05', '06', '07', '08']);
  });

  it('sépare deux personnes, et la même personne avec un autre téléphone', () => {
    const autre = { ...contact('Paie', '04'), telephone: '0200000000' };
    expect(grouperContacts([contact('Paie', '01'), contact('Compta', '02'), autre])).toHaveLength(3);
  });
});

describe('aller-retour sans changement', () => {
  it.each<[string, ContactDeclaration[]]>([
    ['liste vide', []],
    ['une personne, tous les codes', DESTINATAIRES.map((d) => contact('Paie', d.code))],
    ['deux personnes entrelacées', [contact('Paie', '04'), contact('Compta', '01'), contact('Paie', '02'), contact('Compta', '08')]],
    ['codes hors liste, code vide et doublon', [contact('Paie', '13'), contact('Paie', ''), contact('Paie', '01'), contact('Paie', '01')]],
  ])('%s : même liste, même ordre', (_nom, liste) => {
    expect(degrouperContacts(grouperContacts(liste))).toEqual(liste);
  });
});

describe('changements à l’écran', () => {
  const depart = [contact('Paie', '01'), contact('Compta', '04'), contact('Paie', '02')];

  it('un changement de nom suit sur chaque destinataire, à la même place', () => {
    const groupes = grouperContacts(depart).map((g) => (g.nom === 'Paie' ? { ...g, nom: 'Accueil' } : g));
    expect(degrouperContacts(groupes).map((c) => [c.nom, c.code_destinataire])).toEqual([
      ['Accueil', '01'],
      ['Compta', '04'],
      ['Accueil', '02'],
    ]);
  });

  it('une case cochée s’ajoute à la fin, une case décochée part, le reste ne bouge pas', () => {
    const [paie, compta] = grouperContacts(depart);
    const modifie = cocherDestinataire(cocherDestinataire(paie, '03', true), '01', false);
    expect(degrouperContacts([modifie, compta]).map((c) => [c.nom, c.code_destinataire])).toEqual([
      ['Compta', '04'],
      ['Paie', '02'],
      ['Paie', '03'],
    ]);
  });

  it('cocher ce qui l’est déjà ne change rien', () => {
    const [paie] = grouperContacts(depart);
    expect(cocherDestinataire(paie, '01', true)).toBe(paie);
  });

  it('un code hors liste garde sa case', () => {
    const [groupe] = grouperContacts([contact('Paie', '13')]);
    expect(casesDuContact(groupe).map((c) => c.code)).toEqual([...DESTINATAIRES.map((d) => d.code), '13']);
  });

  it('une ligne ajoutée prend les IJ si elles sont libres, et se signale sans destinataire', () => {
    expect(nouveauContact([]).destinataires.map((d) => d.code)).toEqual(['01']);
    const ajoute = nouveauContact(grouperContacts(depart));
    expect(ajoute.destinataires).toEqual([]);
    expect(sansDestinataire(ajoute)).toBe(false);
    expect(sansDestinataire({ ...ajoute, nom: 'Accueil' })).toBe(true);
  });
});
