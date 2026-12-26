import { describe, expect, it } from 'vitest';

import { reglageDepuis, saisieDepuis } from './arrondiPointages';

const REGLAGE = {
  actif: true,
  debuts: ['06:00', '07:00'],
  debuts_par_jour: { mercredi: ['05:00'] },
  pauses: { lundi: 30, mardi: 30 },
  seuil_retard: 4,
  pas_depart: 15,
};

describe('réglage de l’arrondi des pointages', () => {
  it('sans réglage, la carte est éteinte et n’en crée pas', () => {
    const saisie = saisieDepuis(undefined);
    expect(saisie.actif).toBe(false);
    expect(reglageDepuis(saisie)).toEqual({ reglage: null });
  });

  it('relit et renvoie le même réglage', () => {
    expect(reglageDepuis(saisieDepuis(REGLAGE))).toEqual({ reglage: REGLAGE });
  });

  it('range les heures comme on les tape', () => {
    const saisie = { ...saisieDepuis(REGLAGE), debuts: '7h 5h30; 6, 6h' };
    expect(reglageDepuis(saisie)).toMatchObject({ reglage: { debuts: ['05:30', '06:00', '07:00'] } });
  });

  it('éteint, le réglage est gardé pour plus tard', () => {
    expect(reglageDepuis({ ...saisieDepuis(REGLAGE), actif: false })).toMatchObject({
      reglage: { actif: false, debuts: ['06:00', '07:00'] },
    });
  });

  it.each([
    [{ debuts: '' }, /au moins une heure de début/],
    [{ debuts: '6h, matin' }, /« matin »/],
    [{ pauses: { lundi: 'trente' } }, /Pause du lundi/],
    [{ seuilRetard: '90' }, /Retard/],
    [{ debutsParJour: { mercredi: '5:99' } }, /mercredi/],
  ])('dit quoi corriger : %o', (change, attendu) => {
    const resultat = reglageDepuis({ ...saisieDepuis(REGLAGE), ...change });
    expect('refus' in resultat && resultat.refus).toMatch(attendu);
  });
  it('l’arrivée en avance comptée en heures sup se range seulement cochée', () => {
    const avec = { ...REGLAGE, avance_en_heures_sup: true };
    expect(saisieDepuis(avec).avanceEnHeuresSup).toBe(true);
    expect(reglageDepuis(saisieDepuis(avec))).toEqual({ reglage: avec });
    expect(reglageDepuis({ ...saisieDepuis(avec), avanceEnHeuresSup: false })).toEqual({ reglage: REGLAGE });
  });
});
