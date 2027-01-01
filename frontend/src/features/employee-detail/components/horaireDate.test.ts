import { describe, expect, it } from 'vitest';

import {
  buildDefaultValues,
  buildUpdatePayload,
  tempsDeTravailChange,
} from '@/features/employee-detail/components/employeeProfileFormUtils';
import type { Employee } from '@/features/employee-detail/types';

/** Horaire daté (26/12/2026) : 35 h → 28 h au 01/10, date d'effet envoyée au serveur. */
function fiche(): Employee {
  return {
    id: 'e-fictif',
    first_name: 'Lucie',
    last_name: 'Imaginaire',
    contract_type: 'CDI',
    statut: 'Non-Cadre',
    hire_date: '2020-01-01',
    duree_hebdomadaire: 35,
    is_temps_partiel: false,
    specificites_paie: {},
  } as unknown as Employee;
}

describe('date d\'effet d\'un changement de durée', () => {
  it('part avec la nouvelle durée', () => {
    const employe = fiche();
    const valeurs = buildDefaultValues(employe);
    valeurs.duree_hebdomadaire = 28;
    valeurs.is_temps_partiel = true;
    valeurs.temps_travail_a_partir_du = '2026-10-01';
    expect(tempsDeTravailChange(valeurs, employe)).toBe(true);
    expect(buildUpdatePayload(valeurs, employe).temps_travail_a_partir_du).toBe('2026-10-01');
  });

  it("ne part pas quand la durée ne change pas", () => {
    const employe = fiche();
    const valeurs = buildDefaultValues(employe);
    valeurs.temps_travail_a_partir_du = '2026-10-01';
    expect(tempsDeTravailChange(valeurs, employe)).toBe(false);
    expect(buildUpdatePayload(valeurs, employe).temps_travail_a_partir_du).toBeUndefined();
  });

  it('vide : rien n\'est envoyé, le serveur prend le 1er du mois', () => {
    const employe = fiche();
    const valeurs = buildDefaultValues(employe);
    valeurs.duree_hebdomadaire = 28;
    expect(buildUpdatePayload(valeurs, employe).temps_travail_a_partir_du).toBeUndefined();
  });

  it('une correction part à la date d\'embauche, aussi pour un forfait jours', () => {
    const employe = fiche();
    const valeurs = buildDefaultValues(employe);
    valeurs.is_forfait_jour = true;
    valeurs.temps_travail_a_partir_du = valeurs.hire_date;
    expect(tempsDeTravailChange(valeurs, employe)).toBe(true);
    expect(buildUpdatePayload(valeurs, employe).temps_travail_a_partir_du).toBe('2020-01-01');
  });

  it('le nombre de jours du forfait compte, pas son écriture', () => {
    const employe = { ...fiche(), is_forfait_jour: true, specificites_paie: { forfait_annual_days: 43 } } as unknown as Employee;
    const valeurs = buildDefaultValues(employe);
    expect(tempsDeTravailChange(valeurs, employe)).toBe(false);
    valeurs.specificites_paie.forfait_annual_days = '43,0';
    expect(tempsDeTravailChange(valeurs, employe)).toBe(false);
    valeurs.specificites_paie.forfait_annual_days = '86';
    expect(tempsDeTravailChange(valeurs, employe)).toBe(true);
  });
});
