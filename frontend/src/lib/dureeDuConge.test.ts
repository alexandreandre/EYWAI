import { describe, expect, it } from 'vitest';
import { demiJourneesDesJours, dureesDuConge } from './dureeDuConge';

const JOURS = ['2026-12-14', '2026-12-15', '2026-12-16'];

describe('Durée d’un congé', () => {
  it('« Journée » n’envoie aucune demi-journée', () => {
    expect(demiJourneesDesJours(JOURS, 'journee', {})).toEqual({});
  });

  it('« Matin » vaut pour tous les jours, sauf celui changé dans sa ligne', () => {
    expect(
      demiJourneesDesJours(JOURS, 'matin', { '2026-12-15': 'journee', '2026-12-16': 'apres_midi' }),
    ).toEqual({ '2026-12-14': 'matin', '2026-12-16': 'apres_midi' });
  });

  it('un jour retiré n’envoie rien', () => {
    expect(demiJourneesDesJours(['2026-12-14'], 'journee', { '2026-12-15': 'matin' })).toEqual({});
  });

  it('un congé à modifier rouvre sur sa durée', () => {
    expect(
      dureesDuConge({ selected_days: ['2026-12-14'], demi_journees: { '2026-12-14': 'apres_midi' } }),
    ).toEqual({ duree: 'apres_midi', exceptions: {} });
    expect(
      dureesDuConge({ selected_days: JOURS, demi_journees: { '2026-12-16': 'matin' } }),
    ).toEqual({ duree: 'journee', exceptions: { '2026-12-16': 'matin' } });
    expect(dureesDuConge({ selected_days: JOURS, demi_journees: null })).toEqual({
      duree: 'journee',
      exceptions: {},
    });
  });
});
