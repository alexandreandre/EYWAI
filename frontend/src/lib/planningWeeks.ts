/**
 * Semaines du calendrier planning : chunks lundi–dimanche,
 * identiques aux onglets « Sem. 1 (3–9) » de la vue équipe.
 */
import { getISOWeekInfo } from './analyticsPeriod';

export function computePlanningWeeks(year: number, month: number): number[][] {
  const daysInMonth = new Date(year, month, 0).getDate();
  const firstDow = (new Date(year, month - 1, 1).getDay() + 6) % 7;
  const weeks: number[][] = [];
  let current: number[] = Array(firstDow).fill(0);

  for (let day = 1; day <= daysInMonth; day += 1) {
    current.push(day);
    if (current.length === 7) {
      weeks.push(current);
      current = [];
    }
  }
  if (current.length > 0) {
    while (current.length < 7) current.push(0);
    weeks.push(current);
  }
  return weeks;
}

export function planningWeekDays(week: number[]): number[] {
  return week.filter((day) => day > 0);
}

export function planningWeekLabel(week: number[]): string {
  const days = planningWeekDays(week);
  if (days.length === 0) return '';
  if (days.length === 1) return String(days[0]);
  return `${days[0]}–${days[days.length - 1]}`;
}

export function defaultPlanningWeekIndex(
  year: number,
  month: number,
  today: Date = new Date(),
): number {
  const weeks = computePlanningWeeks(year, month);
  if (today.getFullYear() !== year || today.getMonth() + 1 !== month) {
    // Hors du mois en cours : la première semaine qui a un jour ouvré (lundi à
    // vendredi). Novembre 2026 ne s'ouvre plus sur le seul dimanche 1er (01/12).
    const ouvree = weeks.findIndex((week) => week.slice(0, 5).some((d) => d > 0));
    return ouvree >= 0 ? ouvree : 0;
  }
  const day = today.getDate();
  const index = weeks.findIndex((week) => week.includes(day));
  return index >= 0 ? index : 0;
}

/** Numéro de semaine ISO (S27, S28…) d'un chunk du mois — celui du premier
 * jour renseigné (les onglets « Sem. 1, 2, 3 » ne parlaient à personne en
 * paie, cf. retour Gaëlle 03/09). Délègue au calcul ISO déjà testé
 * d'analyticsPeriod — une seule implémentation dans le repo. */
export function planningWeekIsoNumber(
  year: number,
  month: number,
  week: number[],
): number | null {
  const days = planningWeekDays(week);
  if (days.length === 0) return null;
  return getISOWeekInfo(new Date(year, month - 1, days[0])).week;
}
