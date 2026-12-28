import { describe, expect, it } from 'vitest';

import { partisEnBas } from './partisEnBas';

const LE_28 = new Date(2026, 11, 28);

describe('collaborateurs partis en bas de la liste (28/12)', () => {
  it('les met après tous les autres, sans changer l’ordre de chaque groupe', () => {
    const liste = [
      { id: 'a', employment_status: 'parti' },
      { id: 'b', employment_status: 'actif' },
      { id: 'c', employment_status: null },
      { id: 'd', employment_status: 'parti' },
      { id: 'e', employment_status: 'en_onboarding' },
    ];
    expect(partisEnBas(liste, LE_28).map((s) => s.id)).toEqual(['b', 'c', 'e', 'a', 'd']);
  });

  it('un départ en cours reste en haut jusqu’à son dernier jour', () => {
    const liste = [
      { id: 'passe', employment_status: 'en_sortie', exit_last_working_day: '2026-11-09' },
      { id: 'jour', employment_status: 'en_sortie', exit_last_working_day: '2026-12-28' },
      { id: 'sans-date', employment_status: 'en_sortie' },
    ];
    expect(partisEnBas(liste, LE_28).map((s) => s.id)).toEqual(['jour', 'sans-date', 'passe']);
  });
});
