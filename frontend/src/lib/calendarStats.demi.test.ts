import { describe, expect, it } from 'vitest';
import { computeMonthStats } from './calendarStats';
import type { PlannedEventData } from '@/api/calendar';

const PREVU = [
  { jour: 1, type: 'travail', heures_prevues: 1 },
  { jour: 2, type: 'rtt', heures_prevues: 0, quotite_absence: 0.5, demi_journee: 'matin' },
  { jour: 5, type: 'rtt', heures_prevues: 0 },
] as PlannedEventData[];

describe('Forfait jours : la demi-journée de congé ou de RTT', () => {
  it.each([null, 0, 1])('compte 0,5 jour prévu et travaillé (réel du jour : %s)', (reel) => {
    const stats = computeMonthStats(
      PREVU,
      [
        { jour: 1, heures_faites: 1 },
        { jour: 2, heures_faites: reel },
      ],
      true,
    );
    expect([stats.joursPrevus, stats.joursTravaillesForfait, stats.ecartJours]).toEqual([1.5, 1.5, 0]);
  });

  it('ne compte rien de travaillé tant que le mois n’est pas saisi', () => {
    expect(computeMonthStats(PREVU, [], true).joursTravaillesForfait).toBe(0);
  });
});
