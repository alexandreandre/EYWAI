// Case du jour (fiche salarié, tiroir du calendrier commun) : « Récupération
// (compteur)… » ne disparaît plus quand le calendrier n'est pas enregistré ;
// elle reste, grisée, avec sa raison (équipe RH, 02/12). Rendu statique, la
// liste des types (popover) rendue ouverte. Données fictives.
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
  PopoverContent: ({ children }: { children: ReactNode }) =>
    createElement('div', { 'data-testid': 'liste-des-types' }, children),
}));

import { CalendarDayCell } from './CalendarDayCell';
import { RAISON_RECUP_CALENDRIER_NON_ENREGISTRE } from '@/hooks/useRecuperationAuCalendrier';

type Props = Parameters<typeof CalendarDayCell>[0];

function rendre(extra: Partial<Props>) {
  const props: Props = {
    arg: { date: new Date(2026, 10, 5), dayNumberText: '5', isToday: false },
    plannedCalendar: [{ jour: 5, type: 'travail', heures_prevues: 7 }] as Props['plannedCalendar'],
    actualHours: [{ jour: 5, heures_faites: null }] as Props['actualHours'],
    updateDayData: () => {},
    selectedDate: { year: 2026, month: 11 },
    ...extra,
  };
  return renderToStaticMarkup(createElement(CalendarDayCell, props));
}

const choix = (html: string) =>
  html.match(/<button[^>]*data-testid="choisir-recuperation"[^>]*>.*?<\/button>/)?.[0] ?? null;

describe('case du jour : « Récupération (compteur)… »', () => {
  it('calendrier enregistré : le choix est ouvert', () => {
    const html = rendre({ onPoserRecup: () => {} });
    expect(choix(html)).toContain('Récupération (compteur)…');
    expect(choix(html)).not.toMatch(/\sdisabled=""/);
    expect(html).not.toContain('data-testid="recuperation-indisponible"');
  });

  it('calendrier non enregistré : le choix reste, grisé, et la raison est écrite', () => {
    const html = rendre({ onPoserRecup: () => {}, poserRecupIndisponible: RAISON_RECUP_CALENDRIER_NON_ENREGISTRE });
    expect(choix(html)).toMatch(/\sdisabled=""/);
    expect(html).toMatch(
      new RegExp(`data-testid="recuperation-indisponible"[^>]*>${RAISON_RECUP_CALENDRIER_NON_ENREGISTRE}<`),
    );
  });

  it('jour déjà pris en récupération : la case le dit, le choix n’est pas reproposé', () => {
    const html = rendre({
      onPoserRecup: () => {},
      joursRecup: [5],
      plannedCalendar: [{ jour: 5, type: 'conges_payes', heures_prevues: 0 }] as Props['plannedCalendar'],
    });
    expect(choix(html)).toBeNull();
    expect(html).toContain('Récupération (compteur)');
  });

  it('sans compteur ou au forfait jours (pas de rappel) : pas de choix', () => {
    expect(choix(rendre({}))).toBeNull();
  });
});
