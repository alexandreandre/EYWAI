// Le tiroir du calendrier commun propose « Récupération (compteur) » comme la
// fiche salarié (équipe RH, 02/12) : bouton « Poser une récupération », choix
// dans la case du jour, même fenêtre. Rendu statique (vitest en environnement
// node, sans bibliothèque DOM) ; les cases et la fenêtre sont remplacées par
// des témoins qui écrivent ce qu'elles reçoivent. Données fictives.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const etat = vi.hoisted(() => ({ isDirty: false, isForfaitJour: false, selectedDays: [] as number[] }));

vi.mock('@/api/absences', () => ({
  getAbsencesForEmployee: vi.fn(),
  getEmployeeAbsenceBalances: vi.fn(),
}));
vi.mock('@/api/periodeVariables', () => ({ getPeriodeVariables: vi.fn() }));
vi.mock('@/contexts/CompanyContext', () => ({
  useCompany: () => ({ activeCompany: { company_id: 'societe-exemple' } }),
  useCompanyOptional: () => ({ activeCompany: { company_id: 'societe-exemple' } }),
}));
vi.mock('@/hooks/useBasculeDeLaSociete', () => ({ useBasculeDeLaSociete: () => null }));
vi.mock('@/components/schedules/useCasesVoisines', () => ({
  useCasesVoisines: () => ({ avant: [], apres: [] }),
}));
vi.mock('@/hooks/useCalendar', () => ({
  useCalendar: () => ({
    selectedDate: { year: 2026, month: 11 },
    setSelectedDate: () => {},
    plannedCalendar: [],
    actualHours: [],
    joursEnConflit: [],
    isLoading: false,
    isSaving: false,
    saveAllCalendarData: async () => true,
    updateDayData: () => {},
    weekTemplate: {},
    setWeekTemplate: () => {},
    applyWeekTemplate: () => {},
    applyWeekTemplateAndSave: () => {},
    selectedDays: etat.selectedDays,
    handleDaySelection: () => {},
    bulkUpdateDays: () => {},
    bulkUpdateDaysAndSave: () => {},
    updateSelection: () => {},
    isDirty: etat.isDirty,
    isForfaitJour: etat.isForfaitJour,
    monthCompletionStatus: 'saisi',
    pointe: true,
    copyPlannedToActualForDay: () => {},
    loadError: false,
    saveError: null,
    refetch: async () => {},
  }),
}));
// Témoins : seule la case du 5 parle, pour garder le rendu court.
vi.mock('@/components/CalendarDayCell', () => ({
  CalendarDayCell: (p: {
    arg: { date: Date };
    onPoserRecup?: unknown;
    poserRecupIndisponible?: string | null;
    joursRecup?: number[];
  }) =>
    p.arg.date.getDate() === 5
      ? createElement('i', {
          'data-testid': 'case-5',
          'data-recup': p.onPoserRecup ? 'oui' : 'non',
          'data-recup-raison': p.poserRecupIndisponible ?? '',
          'data-jours-recup': (p.joursRecup ?? []).join(','),
        })
      : null,
}));
vi.mock('@/components/AbsenceRequestModal', () => ({
  AbsenceRequestModal: (p: { mode?: string; typeInitial?: string; isOpen: boolean; showEmployeeSelector?: boolean }) =>
    createElement('i', {
      'data-testid': 'fenetre',
      'data-mode': p.mode,
      'data-type': p.typeInitial,
      'data-ouverte': String(p.isOpen),
      'data-choix-salarie': String(Boolean(p.showEmployeeSelector)),
    }),
}));
vi.mock('@/components/employee-detail/CalendarAbsencesHint', () => ({ CalendarAbsencesHint: () => null }));
vi.mock('@/components/employee-detail/CalendarKpiBand', () => ({ CalendarKpiBand: () => null }));
vi.mock('@/components/schedules/WeekTemplateForm', () => ({ WeekTemplateForm: () => null }));
vi.mock('@/components/schedules/YearCalendarView', () => ({ YearCalendarView: () => null }));
vi.mock('@/components/schedules/BulkDayActionPanel', () => ({ BulkDayActionPanel: () => null }));
vi.mock('@/components/schedules/ViderCalendrierDialog', () => ({ ViderCalendrierDialog: () => null }));

import { EmployeeCalendarPanel } from './EmployeeCalendarPanel';
import { queryKeys } from '@/lib/queryKeys';
import {
  RAISON_RECUP_CALENDRIER_NON_ENREGISTRE,
  RAISON_RECUP_CHARGEMENT_ABSENCES,
  RAISON_RECUP_DEJA_POSEE,
  cleAbsencesDuCalendrier,
} from '@/hooks/useRecuperationAuCalendrier';

function rendre(soldes: { type: string }[], { absencesLues = true } = {}) {
  const client = new QueryClient();
  client.setQueryData(
    queryKeys.employeeAbsenceBalances('societe-exemple', 'e-1'),
    soldes.map((s) => ({ ...s, acquired: 0, taken: 0, remaining: 7 })),
  );
  if (absencesLues) client.setQueryData(cleAbsencesDuCalendrier('e-1'), [
    {
      id: 'a-1',
      type: 'recuperation_modulation',
      status: 'validated',
      selected_days: ['2026-11-03'],
    },
  ]);
  return renderToStaticMarkup(
    createElement(
      QueryClientProvider,
      { client },
      createElement(EmployeeCalendarPanel, { employeeId: 'e-1', employeeName: 'Salarié Exemple' }),
    ),
  );
}

const COMPTEUR = [{ type: 'Congés Payés' }, { type: 'Récupération / modulation' }];
const attribut = (html: string, testid: string, nom: string) =>
  html.match(new RegExp(`data-testid="${testid}"[^>]*\\s${nom}="([^"]*)"`))?.[1] ??
  html.match(new RegExp(`\\s${nom}="([^"]*)"[^>]*data-testid="${testid}"`))?.[1];

describe('tiroir du calendrier commun : « Récupération (compteur) »', () => {
  beforeEach(() => {
    etat.isDirty = false;
    etat.isForfaitJour = false;
    etat.selectedDays = [];
  });

  it('société avec compteur : bouton « Poser une récupération », choix dans la case, même fenêtre que la fiche', () => {
    const html = rendre(COMPTEUR);
    expect(html).toContain('data-testid="poser-recuperation"');
    expect(html).toMatch(/<button[^>]*data-testid="poser-recuperation"(?![^>]*disabled)[^>]*>/);
    expect(attribut(html, 'case-5', 'data-recup')).toBe('oui');
    expect(attribut(html, 'case-5', 'data-recup-raison')).toBe('');
    // Les jours déjà pris disent « Récupération » dans la case, comme dans la fiche.
    expect(attribut(html, 'case-5', 'data-jours-recup')).toBe('3');
    expect(html).toMatch(
      /data-testid="fenetre" data-mode="rh_leave" data-type="recuperation_modulation" data-ouverte="false" data-choix-salarie="true"/,
    );
  });

  it('calendrier non enregistré : le bouton et le choix restent, grisés, avec la raison', () => {
    etat.isDirty = true;
    const html = rendre(COMPTEUR);
    expect(html).toMatch(/<button[^>]*data-testid="poser-recuperation"[^>]*disabled=""/);
    expect(html).toContain(`title="${RAISON_RECUP_CALENDRIER_NON_ENREGISTRE}"`);
    expect(attribut(html, 'case-5', 'data-recup')).toBe('oui');
    expect(attribut(html, 'case-5', 'data-recup-raison')).toBe(RAISON_RECUP_CALENDRIER_NON_ENREGISTRE);
  });

  it('absences du salarié pas encore lues : bouton et choix grisés, « Chargement des absences… »', () => {
    const html = rendre(COMPTEUR, { absencesLues: false });
    expect(html).toMatch(/<button[^>]*data-testid="poser-recuperation"[^>]*disabled=""/);
    expect(html).toContain(`title="${RAISON_RECUP_CHARGEMENT_ABSENCES}"`);
    expect(attribut(html, 'case-5', 'data-recup-raison')).toBe('Chargement des absences…');
  });

  it('sélection faite seulement de jours déjà en récupération : bouton grisé, dit', () => {
    etat.selectedDays = [3];
    const html = rendre(COMPTEUR);
    expect(html).toMatch(/<button[^>]*data-testid="poser-recuperation"[^>]*disabled=""/);
    expect(html).toContain(`title="${RAISON_RECUP_DEJA_POSEE}"`);
    etat.selectedDays = [3, 4];
    expect(rendre(COMPTEUR)).toMatch(/<button[^>]*data-testid="poser-recuperation"(?![^>]*disabled)[^>]*>/);
  });

  it('société sans compteur : ni bouton ni choix', () => {
    const html = rendre([{ type: 'Congés Payés' }]);
    // L'aide, elle, reste : elle dit pourquoi le choix n'existe pas.
    expect(html).not.toContain('data-testid="poser-recuperation"');
    expect(html).toContain('n’existent que si la société tient un compteur de récupération');
    expect(attribut(html, 'case-5', 'data-recup')).toBe('non');
  });

  it('salarié au forfait jours : ni bouton ni choix', () => {
    etat.isForfaitJour = true;
    const html = rendre(COMPTEUR);
    expect(html).not.toContain('data-testid="poser-recuperation"');
    expect(attribut(html, 'case-5', 'data-recup')).toBe('non');
  });
});
