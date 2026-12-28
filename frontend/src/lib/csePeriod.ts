/**
 * Jour local au format YYYY-MM-DD. `toISOString()` passe par l'heure universelle :
 * à Paris, minuit y tombe la veille, et un mois perdait son dernier jour.
 */
export function jourLocal(date: Date = new Date()): string {
  const mois = String(date.getMonth() + 1).padStart(2, "0");
  const jour = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${mois}-${jour}`;
}

/** Bornes ISO (YYYY-MM-DD) du mois calendaire. */
export function getMonthPeriod(year: number, monthIndex: number): {
  periodStart: string;
  periodEnd: string;
  label: string;
} {
  const periodStart = jourLocal(new Date(year, monthIndex, 1));
  const periodEnd = jourLocal(new Date(year, monthIndex + 1, 0));
  const label = new Date(year, monthIndex, 1).toLocaleDateString("fr-FR", {
    month: "long",
    year: "numeric",
  });
  return { periodStart, periodEnd, label: label.charAt(0).toUpperCase() + label.slice(1) };
}

export function getCurrentMonthPeriod(): ReturnType<typeof getMonthPeriod> {
  const now = new Date();
  return getMonthPeriod(now.getFullYear(), now.getMonth());
}
