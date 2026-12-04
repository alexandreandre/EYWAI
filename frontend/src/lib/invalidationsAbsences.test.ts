import { describe, expect, it } from 'vitest';
import { QueryClient } from '@tanstack/react-query';
import { estToucheeParUneAbsence, invaliderApresAbsence } from './invalidationsAbsences';
import { queryKeys } from './queryKeys';
import { isPersistableQueryKey } from './queryCachePersistence';

describe('absences : ce qu’un congé posé ou annulé rend périmé (04/12)', () => {
  const societe = 'societe-1';
  const listesRh = [
    [...queryKeys.absences(societe), 'pending'],
    [...queryKeys.absences(societe), 'validated'],
    [...queryKeys.absences(societe), 'rejected'],
  ];

  it('les listes de la RH sont touchées (`[\'absences\']` ne les touchait pas)', () => {
    for (const cle of listesRh) expect(estToucheeParUneAbsence(cle)).toBe(true);
    expect(estToucheeParUneAbsence(['employee-absences-calendar', 'e1'])).toBe(true);
    expect(estToucheeParUneAbsence(queryKeys.employeeAbsenceBalances(societe, 'e1'))).toBe(true);
    expect(estToucheeParUneAbsence(['absences', 'pending-manager-approval', societe])).toBe(true);
    expect(estToucheeParUneAbsence(queryKeys.employees(societe))).toBe(false);
  });

  it('les demandes ne sont plus gardées dans le navigateur', () => {
    for (const cle of listesRh) expect(isPersistableQueryKey(cle)).toBe(false);
    expect(isPersistableQueryKey([...queryKeys.employeeDashboard('u1'), 'absences'])).toBe(false);
  });

  it('invalide les listes de la RH et laisse le reste', async () => {
    const client = new QueryClient();
    for (const cle of listesRh) client.setQueryData(cle, []);
    client.setQueryData(queryKeys.employees(societe), []);
    await invaliderApresAbsence(client);
    for (const cle of listesRh) expect(client.getQueryState(cle)?.isInvalidated).toBe(true);
    expect(client.getQueryState(queryKeys.employees(societe))?.isInvalidated).toBe(false);
  });
});
