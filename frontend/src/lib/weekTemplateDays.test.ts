import { describe, expect, it } from 'vitest';

import {
  JOURS_MODELE_SEMAINE,
  MESSAGE_MOIS_EN_CHARGEMENT,
  MESSAGE_MOIS_NON_CHARGE,
  cleModeleDuJour,
  etatDesBoutonsDuModele,
  heuresDeLaCase,
  jourDuModeleAvecHeures,
  jourPrevuDuModele,
  modeleVide,
  nettoyerSaisieHeures,
  prevuAvecLeModele,
  prevuDuModeleEnRepassantEnTravail,
  semaineDuModele,
  valeurModelePourLeJour,
} from './weekTemplateDays';

describe('modèle de semaine type', () => {
  it('propose les sept jours, du lundi au dimanche', () => {
    expect(JOURS_MODELE_SEMAINE.map((j) => j.label)).toEqual([
      'Lundi', 'Mardi', 'Mercredi', 'Jeudi', 'Vendredi', 'Samedi', 'Dimanche',
    ]);
  });

  it('range le dimanche sous la clé 7 (getDay() = 0)', () => {
    expect(cleModeleDuJour(0)).toBe(7);
    expect(cleModeleDuJour(6)).toBe(6);
    expect(cleModeleDuJour(3)).toBe(3);
  });

  it('laisse le week-end tel quel tant que le modèle y est vide', () => {
    expect(valeurModelePourLeJour({ 1: '7' }, 6)).toBeUndefined();
    expect(valeurModelePourLeJour({ 6: '' }, 6)).toBeUndefined();
    expect(valeurModelePourLeJour({ 6: '4' }, 6)).toBe('4');
    expect(valeurModelePourLeJour({ 7: '3' }, 0)).toBe('3');
  });

  it('applique toujours un jour de semaine, même vide', () => {
    expect(valeurModelePourLeJour({}, 2)).toBe('');
  });
});

describe('jour prévu posé par le modèle (retour du 10/11)', () => {
  it('une case vide vaut 0 h, jour non travaillé', () => {
    expect(jourPrevuDuModele('', false)).toEqual({ type: 'weekend', heures_prevues: 0 });
    expect(jourPrevuDuModele('  ', false)).toEqual({ type: 'weekend', heures_prevues: 0 });
    expect(jourPrevuDuModele('0', false)).toEqual({ type: 'weekend', heures_prevues: 0 });
  });

  it('reprend exactement les heures saisies', () => {
    expect(jourPrevuDuModele('7', false)).toEqual({ type: 'travail', heures_prevues: 7 });
    expect(jourPrevuDuModele('3,5', false)).toEqual({ type: 'travail', heures_prevues: 3.5 });
  });

  it('au forfait jours, un jour coché vaut 1, sinon 0', () => {
    expect(jourPrevuDuModele('1', true)).toEqual({ type: 'travail', heures_prevues: 1 });
    expect(jourPrevuDuModele('', true)).toEqual({ type: 'weekend', heures_prevues: 0 });
  });
});

describe('semaine du modèle enregistré (retour du 10/11)', () => {
  it('un jour absent du modèle vaut 0 h, jamais 8 h', () => {
    // « FEMME MENAGE » (MAJI) : mercredi et samedi 3 h, rien d'autre.
    const semaine = semaineDuModele({ 3: '3', 6: '3' });
    expect(semaine.monday).toEqual({ type: 'weekend', hours: 0 });
    expect(semaine.wednesday).toEqual({ type: 'travail', hours: 3 });
    expect(semaine.saturday).toEqual({ type: 'travail', hours: 3 });
    expect(Object.values(semaine).reduce((s, j) => s + j.hours, 0)).toBe(6);
  });

  it('un modèle à 7 h/jour reste à 7 h', () => {
    const semaine = semaineDuModele({ 1: '7', 2: '7', 3: '7', 4: '7', 5: '7', 6: '0', 7: '0' });
    expect(semaine.friday).toEqual({ type: 'travail', hours: 7 });
    expect(semaine.sunday).toEqual({ type: 'weekend', hours: 0 });
  });
});

describe('jour repassé en Travail : le prévu du modèle (A6, 18/11)', () => {
  // Lundi 9 novembre 2026, samedi 14 novembre 2026.
  const lundi = new Date(2026, 10, 9);
  const samedi = new Date(2026, 10, 14);

  it('reprend les heures du modèle pour ce jour', () => {
    expect(prevuDuModeleEnRepassantEnTravail({ 1: '7' }, lundi, false)).toBe(7);
  });
  it('au forfait jours, un jour coché vaut 1', () => {
    expect(prevuDuModeleEnRepassantEnTravail({ 1: '7' }, lundi, true)).toBe(1);
  });
  it('le modèle ne dit rien : le prévu ne bouge pas', () => {
    expect(prevuDuModeleEnRepassantEnTravail({ 1: '' }, lundi, false)).toBeUndefined();
    expect(prevuDuModeleEnRepassantEnTravail({ 1: '7' }, samedi, false)).toBeUndefined();
  });
});

/** Décembre 2026 : le 1er est un mardi ; tous les jours « travail » sans heures. */
function decembreVierge() {
  return Array.from({ length: 31 }, (_, i) => {
    const jour = i + 1;
    const js = new Date(2026, 11, jour).getDay();
    return { jour, type: js === 0 || js === 6 ? 'weekend' : 'travail', heures_prevues: null as number | null };
  });
}

describe('semaine type : ce que la cliente n’arrivait pas à faire (04/12)', () => {
  it('« ça s’est mis en week-end » : un modèle vide ne s’applique pas et ne change rien', () => {
    const prevu = decembreVierge();
    const resultat = prevuAvecLeModele({
      prevu,
      template: { 1: '', 2: '', 3: '', 4: '', 5: '' },
      year: 2026,
      month: 12,
      forfaitJours: false,
    });
    expect(resultat.vide).toBe(true);
    expect(resultat.prevu).toEqual(prevu);
    expect(resultat.prevu.filter((j) => j.type === 'weekend')).toHaveLength(8);
  });

  it('« 8 le mercredi et 7 le lundi » : chaque jour prend sa case', () => {
    const { prevu, vide } = prevuAvecLeModele({
      prevu: decembreVierge(),
      template: { 1: '7', 2: '7', 3: '8', 4: '7', 5: '' },
      year: 2026,
      month: 12,
      forfaitJours: false,
    });
    expect(vide).toBe(false);
    const jour = (n: number) => prevu.find((j) => j.jour === n);
    expect(jour(7)).toMatchObject({ type: 'travail', heures_prevues: 7 }); // lundi 7
    expect(jour(9)).toMatchObject({ type: 'travail', heures_prevues: 8 }); // mercredi 9
    expect(jour(11)).toMatchObject({ type: 'weekend', heures_prevues: 0 }); // vendredi vide
    expect(jour(12)).toMatchObject({ type: 'weekend', heures_prevues: null }); // samedi intouché
  });

  it('« 7,5 » tapé à la française compte 7,5 h, pas un jour non travaillé', () => {
    expect(nettoyerSaisieHeures('7,5 h')).toBe('7,5');
    expect(heuresDeLaCase('7,5')).toBe(7.5);
    const { prevu } = prevuAvecLeModele({
      prevu: decembreVierge(),
      template: { 1: '7,5', 2: '7,5', 3: '7,5', 4: '7,5', 5: '7,5' },
      year: 2026,
      month: 12,
      forfaitJours: false,
    });
    expect(prevu.find((j) => j.jour === 1)).toMatchObject({ type: 'travail', heures_prevues: 7.5 });
  });

  it('un congé, un férié ou un arrêt restent tels quels', () => {
    const base = decembreVierge();
    base[24] = { jour: 25, type: 'ferie', heures_prevues: 0 };
    base[1] = { jour: 2, type: 'arret_maladie', heures_prevues: 0 };
    const { prevu } = prevuAvecLeModele({
      prevu: base,
      template: { 1: '7', 2: '7', 3: '7', 4: '7', 5: '7' },
      year: 2026,
      month: 12,
      forfaitJours: false,
    });
    expect(prevu[24].type).toBe('ferie');
    expect(prevu[1].type).toBe('arret_maladie');
  });

  it('un samedi rempli s’applique ; un modèle à 0 partout est vide', () => {
    const { prevu } = prevuAvecLeModele({
      prevu: decembreVierge(),
      template: { 1: '7', 6: '4' },
      year: 2026,
      month: 12,
      forfaitJours: false,
    });
    expect(prevu.find((j) => j.jour === 5)).toMatchObject({ type: 'travail', heures_prevues: 4 });
    expect(modeleVide({ 1: '0', 2: '0', 3: '', 6: '0' })).toBe(true);
    expect(modeleVide({ 7: '3' })).toBe(false);
  });

  it('un mercredi absent d’un modèle de la bibliothèque est non travaillé, et 8 h tapées en font un jour travaillé', () => {
    const semaine = semaineDuModele({ 1: '7', 2: '7', 4: '7', 5: '7' });
    expect(semaine.wednesday).toEqual({ type: 'weekend', hours: 0 });
    expect(jourDuModeleAvecHeures(semaine.wednesday, 8)).toEqual({ type: 'travail', hours: 8 });
    expect(jourDuModeleAvecHeures({ type: 'travail', hours: 7 }, 0)).toEqual({ type: 'weekend', hours: 0 });
    expect(jourDuModeleAvecHeures({ type: 'repos', hours: 0 }, 0)).toEqual({ type: 'repos', hours: 0 });
  });
});

describe('boutons du modèle juste après un changement de mois (e2e du 04/12)', () => {
  const base = { moisPret: true, moisEnErreur: false, enregistrement: false, vide: false };

  it('le mois se charge encore : boutons grisés, « Chargement du mois… »', () => {
    expect(etatDesBoutonsDuModele({ ...base, moisPret: false })).toEqual({
      actifs: false,
      message: MESSAGE_MOIS_EN_CHARGEMENT,
    });
  });

  it('le mois n’a pas pu être lu : boutons grisés et la raison', () => {
    expect(etatDesBoutonsDuModele({ ...base, moisPret: false, moisEnErreur: true })).toEqual({
      actifs: false,
      message: MESSAGE_MOIS_NON_CHARGE,
    });
  });

  it('le mois chargé et un modèle rempli : boutons actifs, aucun message', () => {
    expect(etatDesBoutonsDuModele(base)).toEqual({ actifs: true, message: null });
  });

  it('un enregistrement en cours grise les boutons ; un modèle vide le dit', () => {
    expect(etatDesBoutonsDuModele({ ...base, enregistrement: true }).actifs).toBe(false);
    const vide = etatDesBoutonsDuModele({ ...base, vide: true });
    expect(vide.actifs).toBe(false);
    expect(vide.message).toMatch(/^Le modèle est vide/);
  });
});
