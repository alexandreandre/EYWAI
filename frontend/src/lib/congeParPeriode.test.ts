import { describe, expect, it } from 'vitest';

import {
  joursOuvresDeLaPeriode,
  resumeDeLaPeriode,
  retirerUnJour,
  seSaisitDuAu,
} from './congeParPeriode';

const j = (jour: number, mois: number, annee = 2026) => new Date(annee, mois - 1, jour);
const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;

describe('ABS-PER : congé saisi « Du … au … »', () => {
  it('propose la période aux congés payés, RTT et sans solde seulement', () => {
    expect(seSaisitDuAu('conge_paye')).toBe(true);
    expect(seSaisitDuAu('rtt')).toBe(true);
    expect(seSaisitDuAu('sans_solde')).toBe(true);
    expect(seSaisitDuAu('evenement_familial')).toBe(false);
    expect(seSaisitDuAu('arret_maladie')).toBe(false);
  });

  it('garde les jours du lundi au vendredi, sans les fériés (11/11/2026, un mercredi)', () => {
    const jours = joursOuvresDeLaPeriode(j(6, 11), j(17, 11));
    expect(jours.map(iso)).toEqual([
      '2026-11-06',
      '2026-11-09',
      '2026-11-10',
      '2026-11-12',
      '2026-11-13',
      '2026-11-16',
      '2026-11-17',
    ]);
  });

  it('accepte des bornes inversées et une période d’un jour', () => {
    expect(joursOuvresDeLaPeriode(j(13, 11), j(12, 11)).map(iso)).toEqual(['2026-11-12', '2026-11-13']);
    expect(joursOuvresDeLaPeriode(j(12, 11), j(12, 11)).map(iso)).toEqual(['2026-11-12']);
    expect(joursOuvresDeLaPeriode(j(14, 11), j(15, 11))).toEqual([]);
  });

  it('ignore l’heure des bornes (sélecteur à midi, changement d’heure)', () => {
    const jours = joursOuvresDeLaPeriode(new Date(2026, 9, 23, 12), new Date(2026, 9, 26, 0, 30));
    expect(jours.map(iso)).toEqual(['2026-10-23', '2026-10-26']);
  });

  it('retire un jour coché par erreur, et seulement lui', () => {
    const jours = joursOuvresDeLaPeriode(j(9, 11), j(13, 11));
    expect(retirerUnJour(jours, new Date(2026, 10, 10, 15)).map(iso)).toEqual([
      '2026-11-09',
      '2026-11-12',
      '2026-11-13',
    ]);
    expect(retirerUnJour(undefined, j(9, 11))).toEqual([]);
  });

  it('résume la période en une phrase', () => {
    expect(resumeDeLaPeriode(j(9, 11), j(13, 11), 4)).toBe(
      'Du 09/11 au 13/11 : 4 jours, du lundi au vendredi, fériés exclus. Retirez un jour avec sa croix.',
    );
    expect(resumeDeLaPeriode(j(12, 11), j(12, 11), 1)).toBe(
      'Le 12/11 : 1 jour, du lundi au vendredi, fériés exclus. Retirez un jour avec sa croix.',
    );
  });
});
