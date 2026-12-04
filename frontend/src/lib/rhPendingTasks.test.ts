import { describe, expect, it } from 'vitest';

import { buildRhPendingTasks, sumRhPendingActions, titreDesActions } from './rhPendingTasks';

const emptyInput = {
  pendingAbsences: 0,
  pendingExpenses: 0,
  obsoleteRates: 0,
  expiringContracts: 0,
  endOfTrialPeriods: 0,
  residenceExpire: 0,
  residenceRenew: 0,
  residenceMissing: 0,
  medicalEnabled: false,
  medicalOverdue: 0,
  medicalDue30: 0,
  ribTotal: 0,
  annualReviewsUpcoming: 0,
  recruitmentEnabled: false,
  recruitmentPending: 0,
  schedulesDue: 0,
  workMedalsAwaiting: 0,
  rttClosable: 0,
  modulationAlerts: 0,
  cetPending: 0,
  incompleteProfiles: 0,
  pendingSignatures: 0,
};

describe('buildRhPendingTasks', () => {
  it('agrège les actions en attente sur plusieurs modules', () => {
    const items = buildRhPendingTasks({
      ...emptyInput,
      residenceExpire: 1,
      residenceRenew: 1,
      pendingAbsences: 3,
      schedulesDue: 2,
      cetPending: 1,
    });

    expect(items.map((i) => i.id)).toEqual(['leaves', 'residence', 'schedules', 'cet']);
    expect(sumRhPendingActions(items)).toBe(8);
  });

  it('nomme le mois que comptent les calendriers à saisir', () => {
    const [item] = buildRhPendingTasks({ ...emptyInput, schedulesDue: 5, schedulesMonth: 11 });
    expect(item.label).toBe('Calendriers de novembre');
    expect(item.hint).toBe('Horaires de novembre à saisir ou valider');
    const [octobre] = buildRhPendingTasks({ ...emptyInput, schedulesDue: 1, schedulesMonth: 10 });
    expect(octobre.label).toBe("Calendriers d'octobre");
    const [aout] = buildRhPendingTasks({ ...emptyInput, schedulesDue: 1, schedulesMonth: 8 });
    expect(aout.hint).toBe("Horaires d'août à saisir ou valider");
  });

  it('fusionne absences et clôtures RTT', () => {
    const items = buildRhPendingTasks({
      ...emptyInput,
      pendingAbsences: 2,
      rttClosable: 1,
    });

    expect(items).toHaveLength(1);
    expect(items[0].id).toBe('leaves');
    expect(items[0].count).toBe(3);
  });
});

import { filterTasksToPayrollFocus } from './rhPendingTasks';
import type { RhPendingTaskItem } from './rhPendingTasks';
import { CalendarCheck } from 'lucide-react';

const task = (id: string, href: string): RhPendingTaskItem =>
  ({ id, label: id, count: 1, href, icon: CalendarCheck, hint: '' }) as RhPendingTaskItem;

describe('filterTasksToPayrollFocus', () => {
  it('garde les tâches dont la destination est dans le périmètre', () => {
    const kept = filterTasksToPayrollFocus([
      task('leaves', '/leaves'),
      task('expenses', '/expenses'),
      task('contracts', '/employees?alert=deadlines'),
      task('rates', '/rates'),
    ]);
    expect(kept.map((t) => t.id)).toEqual(['leaves', 'expenses', 'contracts', 'rates']);
  });

  it('retire les tâches menant vers un écran retiré', () => {
    const kept = filterTasksToPayrollFocus([
      task('medical', '/medical-follow-up'),
      task('residence', '/residence-permits'),
      task('reviews', '/annual-reviews?focus=upcoming'),
      task('recruitment', '/recruitment'),
      task('onboarding', '/onboarding'),
      // La page Entreprise est restée accessible en mode paie (11/09) :
      // sa tâche est conservée, les autres retirées.
      task('company', '/company'),
    ]);
    expect(kept.map((t) => t.id)).toEqual(['company']);
  });

  it('ne modifie pas la liste reçue', () => {
    const input = [task('leaves', '/leaves'), task('medical', '/medical-follow-up')];
    filterTasksToPayrollFocus(input);
    expect(input).toHaveLength(2);
  });
});

describe('tâche « Échéances » ([D6-6], 12/10/2026)', () => {
  // La tâche menait au bandeau qui cite les titres de séjour, sans les compter ;
  // en mode paie, la tâche « Titres de séjour » est retirée : un titre expiré
  // n'allumait rien à l'accueil.
  it('s’appelle « Échéances »', () => {
    const items = buildRhPendingTasks({ ...emptyInput, expiringContracts: 1 });
    expect(items.find((i) => i.id === 'contracts')?.label).toBe('Échéances');
  });

  it('en mode paie, compte les titres expirés ou à renouveler', () => {
    const items = filterTasksToPayrollFocus(
      buildRhPendingTasks({ ...emptyInput, expiringContracts: 1, residenceExpire: 2, residenceRenew: 1, residenceMissing: 4 }),
    );
    const echeances = items.find((i) => i.id === 'contracts');
    expect(echeances?.count).toBe(4);
    expect(items.some((i) => i.id === 'residence')).toBe(false);
  });

  it('en mode paie, un titre expiré seul allume la tâche', () => {
    const items = filterTasksToPayrollFocus(buildRhPendingTasks({ ...emptyInput, residenceExpire: 1 }));
    expect(items.find((i) => i.id === 'contracts')?.count).toBe(1);
  });

  it('hors mode paie, la tâche « Titres de séjour » garde les titres : rien n’est compté deux fois', () => {
    const items = buildRhPendingTasks({ ...emptyInput, expiringContracts: 1, residenceExpire: 2 });
    expect(items.find((i) => i.id === 'contracts')?.count).toBe(1);
    expect(items.find((i) => i.id === 'residence')?.count).toBe(2);
  });
});

import { lienCalendrierDuMois } from './rhPendingTasks';

describe('lien « Calendrier » du menu au nom du mois (20/11)', () => {
  it('nomme le mois compté quand la pastille est rouge', () => {
    expect(lienCalendrierDuMois('Calendrier', 3, 11)).toEqual({
      title: 'Calendrier · novembre',
      tooltip: '3 calendriers de novembre à saisir',
    });
  });

  it('élide devant une voyelle et accorde au singulier', () => {
    expect(lienCalendrierDuMois('Calendrier', 1, 10)).toEqual({
      title: 'Calendrier · octobre',
      tooltip: "1 calendrier d'octobre à saisir",
    });
  });

  it('libellé inchangé sans calendrier à saisir ou sans mois connu', () => {
    expect(lienCalendrierDuMois('Calendrier', 0, 11)).toEqual({ title: 'Calendrier' });
    expect(lienCalendrierDuMois('Calendrier', 4, undefined)).toEqual({ title: 'Calendrier' });
  });
});

describe('tableau de bord : le titre dit ce qui est en attente (04/12)', () => {
  it('13 calendriers de novembre : le titre les nomme', () => {
    const items = buildRhPendingTasks({ ...emptyInput, schedulesDue: 13, schedulesMonth: 11 });
    expect(titreDesActions(items, sumRhPendingActions(items))).toEqual({
      apresLeNombre: 'calendriers de novembre à compléter',
      detail: null,
    });
  });

  it('un seul calendrier d’octobre : au singulier, avec l’élision', () => {
    const items = buildRhPendingTasks({ ...emptyInput, schedulesDue: 1, schedulesMonth: 10 });
    expect(titreDesActions(items, 1).apresLeNombre).toBe('calendrier d\'octobre à compléter');
  });

  it('plusieurs sortes : « actions en attente », puis le détail', () => {
    const items = buildRhPendingTasks({ ...emptyInput, schedulesDue: 13, schedulesMonth: 11, pendingAbsences: 2 });
    expect(titreDesActions(items, sumRhPendingActions(items))).toEqual({
      apresLeNombre: 'actions en attente',
      detail: "dont 2 demandes d'absence à traiter, 13 calendriers de novembre à compléter",
    });
  });
});
