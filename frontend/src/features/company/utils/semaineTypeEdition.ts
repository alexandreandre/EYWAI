/**
 * Édition d'un modèle de semaine de la bibliothèque, jour par jour
 * (lundi = 1 … dimanche = 7).
 */
import {
  resolveBreaks,
  syncLegacyBreakFields,
  type DayBreak,
} from '@/lib/breakPolicy';

export const DAY_LABELS = ['Lundi', 'Mardi', 'Mercredi', 'Jeudi', 'Vendredi', 'Samedi', 'Dimanche'];

export type EditDay = {
  day: number;
  worked: boolean;
  hours: number;
  start: string;
  end: string;
  break_minutes: number;
  break_paid: boolean;
  breaks: DayBreak[];
  comment: string;
};

type RawDay = {
  day?: number;
  type?: string;
  hours?: number;
  start?: string | null;
  end?: string | null;
  break_minutes?: number;
  break_paid?: boolean;
  breaks?: DayBreak[];
  comment?: string | null;
};

export function buildEditDays(dayConfigs: Record<string, unknown>[]): EditDay[] {
  const byDay = new Map<number, RawDay>();
  for (const raw of (dayConfigs ?? []) as RawDay[]) {
    if (raw && typeof raw.day === 'number') byDay.set(raw.day, raw);
  }
  return [1, 2, 3, 4, 5, 6, 7].map((day) => {
    const r = byDay.get(day);
    const worked = Boolean(r) && (r?.type ?? 'travail') === 'travail';
    const breaks = resolveBreaks({
      breaks: r?.breaks,
      break_minutes: r?.break_minutes,
      break_paid: r?.break_paid,
    });
    const legacy = syncLegacyBreakFields(breaks);
    return {
      day,
      worked,
      // Un jour non travaillé garde des heures par défaut pour le jour où on
      // le coche (7 h en semaine) ; elles ne sont ni affichées ni enregistrées.
      hours: worked
        ? (r?.hours ?? 0)
        : r?.hours && r.hours > 0
          ? r.hours
          : day <= 5
            ? 7
            : 0,
      start: r?.start ?? '',
      end: r?.end ?? '',
      break_minutes: legacy.break_minutes,
      break_paid: legacy.break_paid,
      breaks,
      comment: r?.comment ?? '',
    };
  });
}

/**
 * Les sept jours du modèle, travaillés ou non : un jour non travaillé est
 * enregistré « repos » à 0 h. Avant, seuls les jours travaillés l'étaient, et
 * un jour absent du modèle prenait 8 h à l'application (séance du 04/12).
 */
export function serializeDays(days: EditDay[]): Record<string, unknown>[] {
  return days.map((d) => {
    if (!d.worked) return { day: d.day, type: 'repos', hours: 0 };
    const legacy = syncLegacyBreakFields(d.breaks);
    const row: Record<string, unknown> = {
      day: d.day,
      type: 'travail',
      hours: Number(d.hours) || 0,
      start: d.start || null,
      end: d.end || null,
      break_minutes: legacy.break_minutes,
      break_paid: legacy.break_paid,
      comment: d.comment || null,
    };
    if (d.breaks.length > 0) {
      row.breaks = d.breaks;
    }
    return row;
  });
}

export function weeklyTotal(days: EditDay[]): number {
  const total = days.reduce((s, d) => (d.worked ? s + (Number(d.hours) || 0) : s), 0);
  return Math.round(total * 100) / 100;
}


/**
 * Des heures saisies dans la case d'un jour : un jour non coché devient
 * travaillé (la case était grisée, impossible d'y mettre 8 le mercredi) ;
 * 0 le décoche.
 */
export function jourAvecHeures(jour: EditDay, heures: number): Partial<EditDay> {
  if (heures > 0) return { hours: heures, worked: true };
  return { hours: 0, worked: false };
}
