import { describe, expect, it } from 'vitest';

import { estARevoir } from './revueDuMois';
import { alertesDeLaLigne } from './motifsAlertes';

describe('une ligne à revoir dit toutes ses alertes', () => {
  const alertes = [
    'Heures supplémentaires élevées : 21,33 h (> 20 h).',
    'Le net à payer a varié de 14,0 % (seuil critique > 10 %).',
  ];

  it('deux alertes : les deux sont dites, chacune avec son code', () => {
    expect(alertesDeLaLigne(alertes, { [alertes[1]]: 'R03' })).toEqual([
      { message: alertes[0], code: null },
      { message: alertes[1], code: 'R03' },
    ]);
  });

  it('« Net > Brut » reste à côté du nom et ne se répète pas parmi les alertes', () => {
    expect(alertesDeLaLigne(['Net > Brut', alertes[0]], undefined)).toEqual([
      { message: alertes[0], code: null },
    ]);
  });

  it('sans alerte, rien', () => {
    expect(alertesDeLaLigne([], null)).toEqual([]);
  });

  it('la ligne est à revoir dès une alerte', () => {
    expect(
      estARevoir({
        statut: 'success',
        bulletin: { status: 'brouillon' } as never,
        alertes,
        ecart: null,
      })
    ).toBe(true);
  });
});
