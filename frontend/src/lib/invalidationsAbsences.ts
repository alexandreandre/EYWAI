/**
 * Ce qu'une absence posée, validée, refusée, modifiée ou annulée rend périmé.
 *
 * Séance du 04/12 : un congé posé n'apparaissait pas tout de suite (« il y
 * avait un délai ») et la demande d'un salarié semblait introuvable. Les
 * écrans invalidaient `['absences']`, qui ne touche pas les listes de la RH
 * (`['company', id, 'absences', …]`), et ces listes étaient gardées 24 h dans
 * le navigateur. Tous les gestes sur une absence passent désormais ici.
 */
import type { QueryClient, QueryKey } from '@tanstack/react-query';

/** Segments des requêtes qui montrent une absence, un congé, un solde ou un planning. */
export const SEGMENTS_TOUCHES_PAR_UNE_ABSENCE: ReadonlySet<string> = new Set([
  // Demandes : listes de la RH, demandes à valider du manager, absences du salarié.
  'absences',
  // Absences de la fiche salarié (calendrier, vue année, rappel du mois).
  'employee-absences-calendar',
  // Soldes du salarié et de la société.
  'absence-balances',
  'leave-balances-overview',
  'rtt-year-end-overview',
  'cumuls',
  // Plannings et calendriers qui posent les jours d'absence.
  'calendar-day',
  'employee-week-payroll',
  'planning',
  'planning-week',
  'planning-month',
  'my-planning',
  'my-planning-month',
  'schedules',
  // Pastilles du menu (demandes en attente, calendriers à compléter).
  'sidebar-badges',
]);

export function estToucheeParUneAbsence(queryKey: QueryKey): boolean {
  return queryKey.some(
    (segment) => typeof segment === 'string' && SEGMENTS_TOUCHES_PAR_UNE_ABSENCE.has(segment),
  );
}

/** Relit tout ce qui montre une absence ; les écrans fermés relisent à leur ouverture. */
export function invaliderApresAbsence(queryClient: QueryClient): Promise<void> {
  return queryClient.invalidateQueries({
    predicate: (query) => estToucheeParUneAbsence(query.queryKey),
  });
}
