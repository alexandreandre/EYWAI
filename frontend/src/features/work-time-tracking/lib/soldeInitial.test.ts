import { describe, expect, it } from 'vitest';
import {
  anneeParDefaut,
  anneesProposees,
  heuresEnTexte,
  lireHeuresSaisies,
  messageApresEnregistrement,
  messageSoldeInitial,
  type SoldeRepris,
} from '@/features/work-time-tracking/lib/soldeInitial';

const REPRIS_2026: SoldeRepris = {
  year: 2026,
  month: 9,
  hours: 54.55,
  notes: ['Solde de récupération repris de Quadra au 30/09/2026'],
};

describe('« Solde initial » remplace le solde repris (lot SOLDES)', () => {
  it('le dit avant d’enregistrer, avec la date et le solde repris, sans rien promettre de plus', () => {
    expect(messageSoldeInitial([REPRIS_2026], 2026)).toBe(
      'Remplace le solde repris au 30/09/2026 (54,55 h) ; les autres mouvements du compteur restent.',
    );
    expect(messageSoldeInitial([{ ...REPRIS_2026, month: null }], 2026)).toBe(
      'Remplace le solde repris au 01/01/2026 (54,55 h) ; les autres mouvements du compteur restent.',
    );
  });

  it('compte les mouvements remplacés quand il y en a plusieurs, mois par mois', () => {
    const deuxMois: SoldeRepris = { ...REPRIS_2026, hours: 58.55, movement_count: 2, months: [9, 10] };
    expect(messageSoldeInitial([deuxMois], 2026)).toBe(
      'Remplace les 2 mouvements du solde repris (au 30/09/2026 et au 31/10/2026), 58,55 h en tout ; ' +
        'les autres mouvements du compteur restent.',
    );
    const memeMois: SoldeRepris = { ...REPRIS_2026, hours: 23.5, movement_count: 2, months: [9] };
    expect(messageSoldeInitial([memeMois], 2026)).toBe(
      'Remplace les 2 mouvements du solde repris (au 30/09/2026), 23,5 h en tout ; ' +
        'les autres mouvements du compteur restent.',
    );
    // Un seul : le message d’avant.
    expect(messageSoldeInitial([{ ...REPRIS_2026, movement_count: 1, months: [9] }], 2026)).toBe(
      'Remplace le solde repris au 30/09/2026 (54,55 h) ; les autres mouvements du compteur restent.',
    );
  });

  it('sans solde repris, dit où le solde s’enregistre, sans parler de solde de départ', () => {
    const texte = messageSoldeInitial([], 2026);
    expect(texte).toBe(
      'Aucun solde repris en 2026 : ce solde initial s’enregistre au 01/01/2026 ; ' +
        'les autres mouvements du compteur restent.',
    );
    expect(texte).not.toContain('solde de départ');
  });

  it('ne propose que les années d’un solde repris ; sans aucune, l’année en cours', () => {
    expect(anneeParDefaut([REPRIS_2026], 2027)).toBe(2026);
    expect(anneeParDefaut([], 2027)).toBe(2027);
    expect(anneesProposees([REPRIS_2026], 2027)).toEqual([2026]);
    expect(anneesProposees([REPRIS_2026, { ...REPRIS_2026, year: 2024 }], 2026)).toEqual([2026, 2024]);
    expect(anneesProposees([], 2026)).toEqual([2026]);
  });

  it('lit les heures tapées à la française, négatives et nulles comprises', () => {
    expect(lireHeuresSaisies('54,55')).toBe(54.55);
    expect(lireHeuresSaisies('60.25')).toBe(60.25);
    expect(lireHeuresSaisies('-3,5')).toBe(-3.5);
    expect(lireHeuresSaisies('0')).toBe(0);
    expect(lireHeuresSaisies('')).toBeNull();
    expect(lireHeuresSaisies('abc')).toBeNull();
  });

  it('écrit les heures à la française', () => {
    expect(heuresEnTexte(54.55)).toBe('54,55 h');
    expect(heuresEnTexte(-3.5)).toBe('-3,5 h');
    expect(heuresEnTexte(1234.5)).toBe('1 234,5 h');
  });

  it('après l’enregistrement, dit l’ancien et le nouveau solde', () => {
    expect(messageApresEnregistrement(2026, 60.25, { solde_repris_avant: 54.55 })).toBe(
      'Solde initial 2026 : 54,55 h remplacé par 60,25 h.',
    );
    expect(messageApresEnregistrement(2026, 8, {})).toBe('Solde initial 2026 enregistré : 8 h.');
  });
});
