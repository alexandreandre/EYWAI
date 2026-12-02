import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

const etat = vi.hoisted(() => ({ activitePartielle: false }));

vi.mock('@/features/payroll/hooks/usePeriodeVariables', () => ({
  usePeriodeVariables: () => ({ data: { debut: '2026-09-21', fin: '2026-10-25' } }),
}));
vi.mock('@/hooks/useActivitePartielleActive', () => ({
  useActivitePartielleActive: () => etat.activitePartielle,
}));

import { LignePeriodeDuBulletin } from './LignePeriodeDuBulletin';

function rendu(activitePartielle: boolean): string {
  etat.activitePartielle = activitePartielle;
  return renderToStaticMarkup(createElement(LignePeriodeDuBulletin, { year: 2026, month: 10 }));
}

describe('la ligne de période du bulletin (lot A1, 02/12/2026)', () => {
  it("ne range plus l'activité partielle dans la fenêtre des variables", () => {
    const html = rendu(true);
    expect(html).toContain('jours du 21/09 au 25/10 (absences non rémunérées, heures sup).');
    expect(html).not.toContain('activité partielle, heures sup');
  });

  it("dit le mois civil, jusqu'à la sortie, quand la société a l'activité partielle", () => {
    expect(rendu(true)).toContain('Activité partielle : le mois civil, jusqu’à la sortie.');
  });

  it("n'en parle pas quand la société ne l'a pas activée", () => {
    expect(rendu(false)).not.toContain('Activité partielle');
  });
});
