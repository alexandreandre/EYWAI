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
  it('le dit avant d’enregistrer, avec le solde repris et sa date', () => {
    expect(messageSoldeInitial([REPRIS_2026], 2026)).toBe(
      'Remplace le solde repris (54,55 h) au 30/09/2026. ' +
        "L'ancien reste dans le détail du compteur, marqué « Remplacé ».",
    );
    expect(messageSoldeInitial([{ ...REPRIS_2026, month: null }], 2026)).toContain(
      'Remplace le solde repris (54,55 h) au début de 2026.',
    );
  });

  it('sans solde repris pour l’année, le dit aussi', () => {
    expect(messageSoldeInitial([REPRIS_2026], 2025)).toBe(
      'Aucun solde repris pour 2025 : ce solde sera le solde de départ du compteur au début de 2025.',
    );
  });

  it('propose l’année du dernier solde repris, sinon l’année en cours', () => {
    expect(anneeParDefaut([REPRIS_2026], 2027)).toBe(2026);
    expect(anneeParDefaut([], 2027)).toBe(2027);
    expect(anneesProposees([REPRIS_2026], 2027)).toEqual([2027, 2026]);
    expect(anneesProposees([{ ...REPRIS_2026, year: 2024 }], 2026)).toEqual([2026, 2025, 2024]);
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
