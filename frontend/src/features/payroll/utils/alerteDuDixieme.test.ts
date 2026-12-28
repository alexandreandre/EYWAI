import { describe, expect, it } from 'vitest';
import { alerteDuDixiemeMasquee } from './alerteDuDixieme';

describe('alerte du dixième des congés', () => {
  it('se tait quand la société paie le maintien, avec ou sans régularisation', () => {
    for (const mode of ['maintien', 'maintien_regularisation']) {
      expect(alerteDuDixiemeMasquee('dixieme_conges_a_verifier', { valorisation_conges: { mode } })).toBe(true);
    }
  });

  it('reste au plus favorable, et ne touche pas aux autres alertes', () => {
    expect(alerteDuDixiemeMasquee('dixieme_conges_a_verifier', {})).toBe(false);
    expect(
      alerteDuDixiemeMasquee('dixieme_conges_a_verifier', { valorisation_conges: { mode: 'plus_favorable' } }),
    ).toBe(false);
    expect(
      alerteDuDixiemeMasquee('mutuelle_absente', { valorisation_conges: { mode: 'maintien' } }),
    ).toBe(false);
  });
});
