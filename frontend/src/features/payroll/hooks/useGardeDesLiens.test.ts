import { describe, expect, it } from 'vitest';

import { adresseInterneDuClic } from './useGardeDesLiens';

const ICI = 'https://martine.exemple.fr';

function clic(href: string | null, plus: Record<string, unknown> = {}, lien: Record<string, unknown> = {}) {
  const a = href && { href, target: '', hasAttribute: () => false, ...lien };
  return { defaultPrevented: false, button: 0, target: { closest: () => a }, ...plus } as unknown as MouseEvent;
}

describe('corrections non enregistrées : quels clics demandent avant de partir', () => {
  it('un lien de la page ou du menu', () => {
    expect(adresseInterneDuClic(clic(`${ICI}/employees/e1?tab=calendrier&month=2026-10`), ICI)).toBe(
      '/employees/e1?tab=calendrier&month=2026-10',
    );
  });

  it('pas un nouvel onglet, un fichier, un autre site, ni un clic hors d’un lien', () => {
    expect(adresseInterneDuClic(clic(`${ICI}/payroll`, { metaKey: true }), ICI)).toBeNull();
    expect(adresseInterneDuClic(clic(`${ICI}/payroll`, {}, { target: '_blank' }), ICI)).toBeNull();
    expect(adresseInterneDuClic(clic(`${ICI}/a.pdf`, {}, { hasAttribute: () => true }), ICI)).toBeNull();
    expect(adresseInterneDuClic(clic('https://ailleurs.fr/x'), ICI)).toBeNull();
    expect(adresseInterneDuClic(clic(null), ICI)).toBeNull();
  });
});
