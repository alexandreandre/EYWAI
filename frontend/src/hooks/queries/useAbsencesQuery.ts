import { useQuery } from '@tanstack/react-query';
import apiClient from '@/api/apiClient';
import { queryKeys } from '@/lib/queryKeys';
import { useActiveCompanyId } from './useCompanyId';
import type { AbsenceRequestWithEmployee } from '@/api/absences';

/** Ligne de GET /api/absences/?status=… : la demande et son salarié. */
export type AbsenceRequest = AbsenceRequestWithEmployee;

async function fetchAbsencesByStatus(status: string) {
  const res = await apiClient.get<AbsenceRequest[]>(`/api/absences/?status=${status}`);
  return res.data ?? [];
}

/**
 * Les demandes se relisent à chaque arrivée sur l'écran et au retour dans
 * l'onglet : une demande posée par un salarié depuis son espace apparaît sans
 * attendre (séance du 04/12 : « introuvable »).
 */
const TOUJOURS_RELUES = { refetchOnMount: 'always', refetchOnWindowFocus: true } as const;

export function useAbsencesQueries(enabled = true) {
  const companyId = useActiveCompanyId();
  const baseEnabled = enabled && Boolean(companyId);

  const pending = useQuery({
    queryKey: [...queryKeys.absences(companyId), 'pending'],
    queryFn: () => fetchAbsencesByStatus('pending'),
    enabled: baseEnabled,
    ...TOUJOURS_RELUES,
  });

  const validated = useQuery({
    queryKey: [...queryKeys.absences(companyId), 'validated'],
    queryFn: () => fetchAbsencesByStatus('validated'),
    enabled: baseEnabled,
    ...TOUJOURS_RELUES,
  });

  const rejected = useQuery({
    queryKey: [...queryKeys.absences(companyId), 'rejected'],
    queryFn: () => fetchAbsencesByStatus('rejected'),
    enabled: baseEnabled,
    ...TOUJOURS_RELUES,
  });

  const isLoading =
    (pending.isLoading && !pending.data) ||
    (validated.isLoading && !validated.data) ||
    (rejected.isLoading && !rejected.data);

  const isFetching =
    pending.isFetching || validated.isFetching || rejected.isFetching;

  const isError = pending.isError || validated.isError || rejected.isError;

  return {
    pending: pending.data ?? [],
    validated: validated.data ?? [],
    rejected: rejected.data ?? [],
    isLoading,
    isFetching,
    isError,
    refetch: async () => {
      await Promise.all([pending.refetch(), validated.refetch(), rejected.refetch()]);
    },
  };
}
