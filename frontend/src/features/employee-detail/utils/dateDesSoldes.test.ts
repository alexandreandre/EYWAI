import { describe, expect, it } from 'vitest';

import { phraseDateDesSoldes } from './dateDesSoldes';

describe('SOLDES-DATE : la fiche date ses soldes de congés', () => {
  it('dit le jour, le mois, et ce que montre le bulletin', () => {
    expect(phraseDateDesSoldes('2026-12-03')).toBe(
      'Soldes au 03/12/2026 (décembre) : acquis jusqu’à la fin du mois, pris jusqu’à aujourd’hui ; le bulletin montre les soldes à la fin de son mois.'
    );
  });

  it('le mois suit la date', () => {
    expect(phraseDateDesSoldes('2027-01-15')).toMatch(/^Soldes au 15\/01\/2027 \(janvier\)/);
  });
});
