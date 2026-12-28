import { describe, expect, it } from 'vitest';
import {
  DEFAULT_WORK_TIME_TAB,
  parseWorkTimeTab,
  workTimeHubPath,
} from './workTimeTabRouting';

describe('workTimeTabRouting', () => {
  it('parseWorkTimeTab returns default for invalid values', () => {
    expect(parseWorkTimeTab(null)).toBe(DEFAULT_WORK_TIME_TAB);
    expect(parseWorkTimeTab(undefined)).toBe(DEFAULT_WORK_TIME_TAB);
    expect(parseWorkTimeTab('invalid')).toBe(DEFAULT_WORK_TIME_TAB);
  });

  it('ouvre le compteur de récup par défaut (Elsa, 28/12)', () => {
    expect(DEFAULT_WORK_TIME_TAB).toBe('compte-heures');
  });

  it('parseWorkTimeTab accepts valid tabs', () => {
    expect(parseWorkTimeTab('contingent')).toBe('contingent');
    expect(parseWorkTimeTab('compte-heures')).toBe('compte-heures');
  });

  it('workTimeHubPath builds canonical and query URLs', () => {
    expect(workTimeHubPath()).toBe('/suivi-temps-travail');
    expect(workTimeHubPath({ tab: 'contingent' })).toBe('/suivi-temps-travail?tab=contingent');
    expect(workTimeHubPath({ tab: 'compte-heures', employee: 'emp-1' })).toBe(
      '/suivi-temps-travail?employee=emp-1',
    );
    expect(workTimeHubPath({ tab: 'contingent', employee: 'emp-1' })).toBe(
      '/suivi-temps-travail?tab=contingent&employee=emp-1',
    );
  });
});
