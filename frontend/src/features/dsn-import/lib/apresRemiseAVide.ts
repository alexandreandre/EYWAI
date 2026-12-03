import type { QueryClient } from '@tanstack/react-query';

/** Les lectures qui ne portent pas l'identifiant de la société mais montrent ses bulletins. */
const LECTURES_DES_BULLETINS = new Set(['payslips-anomalies', 'relecture-ia', 'payslip-comparison']);

/**
 * Après « Annuler ce dépôt » ou « Réinitialiser cette société de test » : tout ce
 * que l'écran a gardé de la société (`['company', id, …]`) et des bulletins est
 * relu, pour ne jamais montrer un salarié ou un bulletin retiré.
 */
export function invaliderApresRemiseAVide(queryClient: QueryClient, companyId: string | null | undefined): void {
  void queryClient.invalidateQueries({
    predicate: (query) => {
      const cle = query.queryKey;
      if (!Array.isArray(cle)) return false;
      if (cle[0] === 'company' && (!companyId || cle[1] === companyId)) return true;
      return cle.some((partie) => typeof partie === 'string' && LECTURES_DES_BULLETINS.has(partie));
    },
  });
}
