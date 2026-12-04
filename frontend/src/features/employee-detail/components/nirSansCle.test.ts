import { describe, expect, it } from 'vitest';

import type { Employee } from '@/features/employee-detail/types';

import { employeeProfileEditSchema } from './employeeProfileEditSchema';
import { buildDefaultValues, buildUpdatePayload } from './employeeProfileFormUtils';

// Retour de l'expert-comptable du 04/12/2026 : la DSN ne donne que 13 caractères,
// et la fiche refusait de s'enregistrer tant que la clé manquait.
function fiche(champs: Record<string, unknown>): Employee {
  return {
    id: 'e1',
    first_name: 'Jeanne',
    last_name: 'Essai',
    statut: 'Non-Cadre',
    contract_type: 'CDI',
    specificites_paie: {},
    ...champs,
  } as unknown as Employee;
}

function erreursNir(valeurs: unknown): string[] {
  const resultat = employeeProfileEditSchema.safeParse(valeurs);
  return resultat.success
    ? []
    : resultat.error.issues.filter((i) => i.path.join('.') === 'nir').map((i) => i.message);
}

describe('fiche reprise de la DSN : NIR sans clé', () => {
  it.each(['1841276451089', '184127645108912', '29005730080', ''])(
    'le NIR « %s » ne bloque pas l’enregistrement',
    (nir) => {
      expect(erreursNir(buildDefaultValues(fiche({ nir })))).toEqual([]);
    },
  );

  it('la clé est ajoutée à l’enregistrement', () => {
    const employe = fiche({ nir: '1841276451089' });
    const envoi = buildUpdatePayload(buildDefaultValues(employe), employe);
    expect(envoi.nir).toBe('184127645108946');
  });

  it('un NIR complet est envoyé tel quel', () => {
    const employe = fiche({ nir: '184127645108946' });
    expect(buildUpdatePayload(buildDefaultValues(employe), employe).nir).toBe('184127645108946');
  });
});
