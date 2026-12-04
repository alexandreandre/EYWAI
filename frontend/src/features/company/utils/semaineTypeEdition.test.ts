import { describe, expect, it } from 'vitest';
import { buildEditDays, jourAvecHeures, serializeDays, weeklyTotal } from './semaineTypeEdition';

describe('modèle de semaine de la bibliothèque (04/12)', () => {
  it('enregistre les sept jours : un jour non travaillé est « repos » à 0 h', () => {
    const jours = buildEditDays([
      { day: 1, type: 'travail', hours: 7 },
      { day: 2, type: 'travail', hours: 7 },
      { day: 4, type: 'travail', hours: 7 },
      { day: 5, type: 'travail', hours: 7 },
      { day: 6, type: 'travail', hours: 4 },
    ]);
    const enregistres = serializeDays(jours);
    expect(enregistres).toHaveLength(7);
    expect(enregistres[2]).toEqual({ day: 3, type: 'repos', hours: 0 });
    expect(enregistres[5]).toMatchObject({ day: 6, type: 'travail', hours: 4 });
    expect(enregistres[6]).toEqual({ day: 7, type: 'repos', hours: 0 });
    expect(weeklyTotal(jours)).toBe(32);
  });

  it('relu, un jour « repos » reste non travaillé', () => {
    const jours = buildEditDays([
      { day: 1, type: 'travail', hours: 7 },
      { day: 3, type: 'repos', hours: 0 },
    ]);
    expect(jours[2]).toMatchObject({ day: 3, worked: false });
    // Coché plus tard, il propose 7 h plutôt que 0.
    expect(jours[2].hours).toBe(7);
  });

  it('« 8 le mercredi » : des heures cochent le jour, 0 le décoche', () => {
    const [, , mercredi] = buildEditDays([{ day: 1, type: 'travail', hours: 7 }]);
    expect(mercredi.worked).toBe(false);
    expect(jourAvecHeures(mercredi, 8)).toEqual({ hours: 8, worked: true });
    expect(jourAvecHeures({ ...mercredi, worked: true }, 0)).toEqual({ hours: 0, worked: false });
  });
});
