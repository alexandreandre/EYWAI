/**
 * Au maintien, le dixième ne se compare pas le mois du congé : l'alerte que
 * portent les bulletins calculés avant le 28/12/2026 ne s'affiche plus. Même
 * règle que la liste (`alerte_du_dixieme_masquee`, valorisation_conges.py).
 */
export function alerteDuDixiemeMasquee(
  code: string,
  donnees: { valorisation_conges?: { mode?: string } | null } | null | undefined,
): boolean {
  if (code !== 'dixieme_conges_a_verifier') return false;
  const mode = donnees?.valorisation_conges?.mode;
  return mode === 'maintien' || mode === 'maintien_regularisation';
}
