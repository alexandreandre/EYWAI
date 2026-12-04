import { useQuery } from '@tanstack/react-query';

import { lireReglageActivitePartielle } from '@/api/activitePartielle';
import { useActiveCompanyId } from '@/hooks/queries/useCompanyId';

/**
 * La société a-t-elle l'activité partielle activée ? Le calendrier ne propose
 * le type « Activité partielle » qu'à cette condition. Une lecture refusée
 * (salarié, droits) vaut « non ».
 */
export function useActivitePartielleActive(): boolean {
  return useReglageActivitePartielle().active;
}

/** Activée ou non, et la période que le bulletin paie (mois civil par défaut). */
export function useReglageActivitePartielle(): {
  active: boolean;
  periodeBulletin: 'mois_civil' | 'periode_des_variables';
} {
  const companyId = useActiveCompanyId();
  const { data } = useQuery({
    queryKey: ['activite-partielle-reglage', companyId],
    queryFn: lireReglageActivitePartielle,
    enabled: Boolean(companyId),
    staleTime: 5 * 60_000,
    retry: false,
  });
  return {
    active: Boolean(data?.active),
    periodeBulletin: data?.periode_bulletin === 'periode_des_variables' ? 'periode_des_variables' : 'mois_civil',
  };
}
