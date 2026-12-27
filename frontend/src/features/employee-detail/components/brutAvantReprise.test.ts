import { describe, expect, it } from 'vitest';

import {
  brutAvantRepriseSaisi,
  brutAvantRepriseUtile,
} from '@/features/employee-detail/components/brutAvantReprise';
import { employeeProfileEditSchema } from '@/features/employee-detail/components/employeeProfileEditSchema';
import {
  buildDefaultValues,
  buildUpdatePayload,
} from '@/features/employee-detail/components/employeeProfileFormUtils';
import type { Employee } from '@/features/employee-detail/types';

const cdd = {
  id: 'e-fictif',
  first_name: 'Lucie',
  last_name: 'Imaginaire',
  contract_type: 'CDD',
  statut: 'Non-Cadre',
  hire_date: '2025-09-01',
  contract_end_date: '2026-12-11',
  specificites_paie: { mutuelle: { adhesion: false }, prevoyance: { adhesion: false } },
} as unknown as Employee;

function envoi(saisie: string, fiche: Employee = cdd, surcharges: Record<string, unknown> = {}) {
  const valeurs = { ...buildDefaultValues(fiche), ...surcharges };
  valeurs.specificites_paie = { ...valeurs.specificites_paie, brut_contrat_avant_reprise: saisie };
  return buildUpdatePayload(valeurs, fiche).specificites_paie as Record<string, unknown>;
}

describe('brut du contrat payé avant Martine (27/12/2026)', () => {
  it('lit un montant écrit à la française', () => {
    expect(brutAvantRepriseSaisi('8 000,25 €')).toBe(8000.25);
    expect(brutAvantRepriseSaisi('0')).toBe(0);
    expect(brutAvantRepriseSaisi(' ')).toBeNull();
    expect(brutAvantRepriseSaisi('abc')).toBeNaN();
    expect(brutAvantRepriseSaisi('-3')).toBeNaN();
    // Point des milliers : jamais lu 8 €.
    for (const ambigu of ['8.000', '8,000', '8.000,50', '1e3']) expect(brutAvantRepriseSaisi(ambigu)).toBeNaN();
  });

  it('ne concerne qu’un CDD à cheval sur deux années', () => {
    expect(brutAvantRepriseUtile('CDD', '2025-09-01', '2026-12-11')).toBe(true);
    expect(brutAvantRepriseUtile('CDD', '2026-03-02', '2026-12-11')).toBe(false);
    expect(brutAvantRepriseUtile('CDI', '2025-09-01', '2026-12-11')).toBe(false);
    expect(brutAvantRepriseUtile('CDD', '2025-09-01', '')).toBe(false);
  });

  it('part en nombre, et se relit avec une virgule', () => {
    expect(envoi('8000,25').brut_contrat_avant_reprise).toBe(8000.25);
    expect(envoi('0').brut_contrat_avant_reprise).toBe(0);
    const fiche = { ...cdd, specificites_paie: { ...cdd.specificites_paie, brut_contrat_avant_reprise: 8000.25 } } as Employee;
    expect(buildDefaultValues(fiche).specificites_paie.brut_contrat_avant_reprise).toBe('8000,25');
  });

  it('rien de saisi : rien n’est envoyé ; case vidée ou passage en CDI : effacé', () => {
    expect(envoi('').brut_contrat_avant_reprise).toBeUndefined();
    const fiche = { ...cdd, specificites_paie: { ...cdd.specificites_paie, brut_contrat_avant_reprise: 8000.25 } } as Employee;
    expect(envoi('', fiche).brut_contrat_avant_reprise).toBeNull();
    expect(envoi('8000,25', fiche, { contract_type: 'CDI', contract_end_date: '' }).brut_contrat_avant_reprise).toBeNull();
  });

  it('une saisie illisible est refusée avec un message', () => {
    const valeurs = buildDefaultValues(cdd);
    valeurs.specificites_paie.brut_contrat_avant_reprise = 'abc';
    const lu = employeeProfileEditSchema.safeParse(valeurs);
    const chemins = lu.success ? [] : lu.error.issues.map((i) => i.path.join('.'));
    expect(chemins).toContain('specificites_paie.brut_contrat_avant_reprise');
  });
});
