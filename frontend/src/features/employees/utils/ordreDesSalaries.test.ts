import { describe, expect, it } from 'vitest';

import { partisEnBas } from './ordreDesSalaries';

describe('liste des collaborateurs', () => {
  it('met les partis en bas et garde l’ordre des autres', () => {
    const liste = [
      { id: 'a', employment_status: 'parti' },
      { id: 'b', employment_status: 'actif' },
      { id: 'c', employment_status: null },
      { id: 'd', employment_status: 'parti' },
      { id: 'e', employment_status: 'en_sortie' },
    ];
    expect(partisEnBas(liste).map((s) => s.id)).toEqual(['b', 'c', 'e', 'a', 'd']);
  });

  it('ne change rien sans départ', () => {
    expect(partisEnBas([{ id: 'a' }, { id: 'b' }] as { id: string; employment_status?: string }[])).toHaveLength(2);
  });
});
