// Case du jour d'un relevé arrondi (demande d'Elsa, 03/12) : les heures pointées,
// dessous les heures arrondies, et le retard. Rendu statique, la liste des types
// (popover) rendue ouverte. Données fictives.
import { createElement, type ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/hooks/useActivitePartielleActive', () => ({ useActivitePartielleActive: () => false }));
vi.mock('@/hooks/useObservedPublicHolidays', () => ({
  useObservedPublicHolidays: () => ({ observedHolidayIds: new Set<string>() }),
}));
vi.mock('@/components/ui/popover', () => ({
  Popover: ({ children }: { children: ReactNode }) => createElement('div', null, children),
  PopoverTrigger: ({ children }: { children: ReactNode }) => createElement('div', null, children),
  PopoverContent: ({ children }: { children: ReactNode }) => createElement('div', null, children),
}));

import { CalendarDayCell } from './CalendarDayCell';

type Props = Parameters<typeof CalendarDayCell>[0];

const JOUR = { jour: 5, type: 'travail', heures_faites: 8, debut: '06:12', fin: '14:36' };
const NOTE = { debut: '06:00', fin: '14:30', pause: 30, releve: 7.9, heures: 8, retard: 12 };

function rendre(reel: Props['actualHours'], extra: Partial<Props> = {}) {
  const props: Props = {
    arg: { date: new Date(2026, 9, 5), dayNumberText: '5', isToday: false },
    plannedCalendar: [{ jour: 5, type: 'travail', heures_prevues: 8 }] as Props['plannedCalendar'],
    actualHours: reel,
    updateDayData: () => {},
    selectedDate: { year: 2026, month: 10 },
    ...extra,
  };
  return renderToStaticMarkup(createElement(CalendarDayCell, props));
}

const textes = (html: string) => html.split(/<[^>]+>/).filter(Boolean);

describe('case d’un jour arrondi', () => {
  it('montre le pointé, l’arrondi et le retard, et propose de le retirer', () => {
    const vu = textes(rendre([{ ...JOUR, arrondi: NOTE }]));
    expect(vu).toContain('Pointé 06:12 – 14:36');
    expect(vu.indexOf('Arrondi 06:00 – 14:30')).toBe(vu.indexOf('Pointé 06:12 – 14:36') + 1);
    expect(vu).toContain('Retard 12 min');
    expect(vu).toContain('Retirer le retard');
  });

  it('propose « Marquer en retard » sur un jour à l’heure', () => {
    const vu = textes(rendre([{ ...JOUR, arrondi: { ...NOTE, retard: 0 } }]));
    expect(vu).toContain('Marquer en retard');
    expect(vu).not.toContain('Retard 12 min');
  });

  it('dans une société qui n’arrondit pas, rien ne change', () => {
    const vu = textes(rendre([JOUR]));
    expect(vu).toContain('Arrivée 06:12');
    expect(vu.join(' ')).not.toMatch(/Arrondi|etard/);
  });

  it('au forfait jours, rien', () => {
    const vu = textes(rendre([{ ...JOUR, heures_faites: 1, arrondi: NOTE }], { isForfaitJour: true }));
    expect(vu.join(' ')).not.toMatch(/Arrondi|etard/);
  });
});
