import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

const etat = vi.hoisted(() => ({
  activitePartielle: false,
  periodeBulletin: 'mois_civil' as 'mois_civil' | 'periode_des_variables',
}));

vi.mock('@/features/payroll/hooks/usePeriodeVariables', () => ({
  usePeriodeVariables: () => ({ data: { debut: '2026-09-21', fin: '2026-10-25' } }),
}));
vi.mock('@/hooks/useActivitePartielleActive', () => ({
  useActivitePartielleActive: () => etat.activitePartielle,
  useReglageActivitePartielle: () => ({
    active: etat.activitePartielle,
    periodeBulletin: etat.periodeBulletin,
  }),
}));

import { LignePeriodeDuBulletin } from './LignePeriodeDuBulletin';

function rendu(
  activitePartielle: boolean,
  periodeBulletin: 'mois_civil' | 'periode_des_variables' = 'mois_civil',
): string {
  etat.activitePartielle = activitePartielle;
  etat.periodeBulletin = periodeBulletin;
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

  it('dit les mêmes jours quand la société a réglé la période des variables (AP-PERIODE, 04/12)', () => {
    expect(rendu(true, 'periode_des_variables')).toContain(
      'Activité partielle : les mêmes jours, jusqu’à la sortie.',
    );
  });

  it("n'en parle pas quand la société ne l'a pas activée", () => {
    expect(rendu(false)).not.toContain('Activité partielle');
  });
});
