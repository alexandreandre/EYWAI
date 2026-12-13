import { describe, expect, it } from 'vitest';
import {
  buildActualEntriesFromWeekConfig,
  buildPlannedEntriesFromWeekConfig,
  weekNumberForMonthDay,
  type ApplyModelWeekConfig,
} from './applyWeekModel';
import { computePlanningWeeks, planningWeekDays } from './planningWeeks';

const work = { type: 'travail' as const, hours: 7 };
const weekend = { type: 'weekend' as const, hours: 0 };
const week: ApplyModelWeekConfig = {
  monday: work,
  tuesday: work,
  wednesday: work,
  thursday: work,
  friday: work,
  saturday: weekend,
  sunday: weekend,
};

describe('weekNumberForMonthDay', () => {
  it('aligne août 2026 sur la même numérotation que apply-model serveur', () => {
    expect(weekNumberForMonthDay(2026, 8, 1)).toBe(1);
    expect(weekNumberForMonthDay(2026, 8, 2)).toBe(1);
    expect(weekNumberForMonthDay(2026, 8, 3)).toBe(2);
    expect(weekNumberForMonthDay(2026, 8, 31)).toBe(5);
  });
});

describe('buildActualEntriesFromWeekConfig', () => {
  it('pose les heures faites du lundi au vendredi, rien le week-end', () => {
    const days = buildActualEntriesFromWeekConfig(2026, 8, week, false);
    expect(days.find((d) => d.jour === 3)).toEqual({
      jour: 3,
      type: 'travail',
      heures_faites: 7,
    });
    // Rejeu C1 du 12/10 : « 0h / – » au lieu de « – / – » le week-end.
    expect(days.find((d) => d.jour === 1)).toEqual({
      jour: 1,
      type: 'weekend',
      heures_faites: null,
    });
    expect(days.find((d) => d.jour === 31)).toEqual({
      jour: 31,
      type: 'travail',
      heures_faites: 7,
    });
    expect(days).toHaveLength(31);
  });

  it('normalise le forfait jour : 1 un jour travaillé, rien un jour non travaillé', () => {
    const days = buildActualEntriesFromWeekConfig(2026, 8, week, true);
    expect(days.find((d) => d.jour === 3)?.heures_faites).toBe(1);
    expect(days.find((d) => d.jour === 1)?.heures_faites).toBeNull();
  });

  it('n’écrit rien sur un jour non travaillé, même si le champ heures est rempli', () => {
    const congeWeek: ApplyModelWeekConfig = {
      ...week,
      monday: { type: 'conge', hours: 8 },
    };
    const days = buildActualEntriesFromWeekConfig(2026, 8, congeWeek, false);
    expect(days.find((d) => d.jour === 3)).toEqual({
      jour: 3,
      type: 'conge',
      heures_faites: null,
    });
  });

  it('garde tel quel le réel déjà saisi un jour non travaillé', () => {
    const existing = [{ jour: 1, type: 'weekend', heures_faites: 4 }];
    const days = buildActualEntriesFromWeekConfig(2026, 8, week, false, { existing });
    expect(days.find((d) => d.jour === 1)).toEqual({
      jour: 1,
      type: 'weekend',
      heures_faites: 4,
    });
  });

  it('conserve les jours d’absence validée déjà saisis', () => {
    const existing = [{ jour: 3, type: 'arret_maladie', heures_faites: 0 }];
    const planned = [
      { jour: 3, type: 'arret_maladie', heures_prevues: 0, origine: 'absence' },
    ];
    const days = buildActualEntriesFromWeekConfig(2026, 8, week, false, {
      existing,
      planned,
    });
    expect(days.find((d) => d.jour === 3)).toEqual({
      jour: 3,
      type: 'arret_maladie',
      heures_faites: 0,
    });
  });

  it('n’écrit que la semaine demandée et conserve le reste du mois', () => {
    const weekDays = planningWeekDays(computePlanningWeeks(2026, 8)[1]);
    const existing = [
      { jour: 1, type: 'weekend', heures_faites: 4 },
      { jour: 10, type: 'travail', heures_faites: 9 },
    ];
    const days = buildActualEntriesFromWeekConfig(2026, 8, week, false, {
      existing,
      onlyDays: weekDays,
    });
    expect(weekDays).toEqual([3, 4, 5, 6, 7, 8, 9]);
    expect(days.find((d) => d.jour === 1)?.heures_faites).toBe(4);
    expect(days.find((d) => d.jour === 3)?.heures_faites).toBe(7);
    expect(days.find((d) => d.jour === 10)?.heures_faites).toBe(9);
  });
});

describe('buildPlannedEntriesFromWeekConfig', () => {
  it('n’écrit que la semaine demandée sur le prévu', () => {
    const weekDays = planningWeekDays(computePlanningWeeks(2026, 8)[1]);
    const existing = [
      { jour: 1, type: 'weekend', heures_prevues: 0 },
      { jour: 10, type: 'travail', heures_prevues: 8 },
    ];
    const days = buildPlannedEntriesFromWeekConfig(2026, 8, week, false, {
      existing,
      onlyDays: weekDays,
    });
    expect(days.find((d) => d.jour === 1)?.heures_prevues).toBe(0);
    expect(days.find((d) => d.jour === 3)).toEqual({
      jour: 3,
      type: 'travail',
      heures_prevues: 7,
    });
    expect(days.find((d) => d.jour === 10)?.heures_prevues).toBe(8);
  });
});

describe('modèle appliqué à un salarié sorti (retour du 10/11)', () => {
  it('ne pose rien après le dernier jour du contrat', () => {
    const existant = [{ jour: 20, type: 'travail', heures_prevues: 7 }];
    const prevu = buildPlannedEntriesFromWeekConfig(2026, 10, week, false, {
      existing: existant,
      dernierJour: 2,
    });
    expect(prevu.find((d) => d.jour === 2)).toEqual({ jour: 2, type: 'travail', heures_prevues: 7 });
    expect(prevu.find((d) => d.jour === 5)).toEqual({ jour: 5, type: 'repos', heures_prevues: 0 });
    expect(prevu.find((d) => d.jour === 20)).toEqual({ jour: 20, type: 'repos', heures_prevues: 0 });

    const reel = buildActualEntriesFromWeekConfig(2026, 10, week, false, { dernierJour: 2 });
    expect(reel.find((d) => d.jour === 5)?.heures_faites).toBeNull();
  });
});

describe('modèle appliqué à un salarié entré en cours de mois (relecture L17)', () => {
  it('ne pose rien avant l’entrée', () => {
    const prevu = buildPlannedEntriesFromWeekConfig(2026, 10, week, false, { premierJour: 5 });
    // 01/10/2026 : jeudi, avant l'entrée le 05/10.
    expect(prevu.find((d) => d.jour === 1)).toEqual({ jour: 1, type: 'travail', heures_prevues: null });
    expect(prevu.find((d) => d.jour === 5)?.heures_prevues).toBe(7);

    const reel = buildActualEntriesFromWeekConfig(2026, 10, week, false, { premierJour: 5 });
    expect(reel.find((d) => d.jour === 2)?.heures_faites).toBeNull();
    expect(reel.find((d) => d.jour === 6)?.heures_faites).toBe(7);
  });
});

describe('modèle permanent (relecture du 13/12)', () => {
  it('garde l’activité partielle et l’école, que « Mois entier » remplace', () => {
    const existing = [
      { jour: 7, type: 'activite_partielle', heures_prevues: 0 },
      { jour: 8, type: 'ecole', heures_prevues: 7 },
      { jour: 9, type: 'repos', heures_prevues: 0 },
    ];
    const types = (garderLesJoursPoses: boolean) =>
      buildPlannedEntriesFromWeekConfig(2026, 12, week, false, { existing, garderLesJoursPoses })
        .filter((e) => [7, 8, 9].includes(e.jour))
        .map((e) => e.type);
    expect(types(true)).toEqual(['activite_partielle', 'ecole', 'travail']);
    expect(types(false)).toEqual(['travail', 'travail', 'travail']);
  });
});
