// Lot NOMS : les listes de salariés arrivent du serveur triées sur le nom de
// naissance ; les fonctions qui les servent aux écrans les rangent sur le nom
// affiché (nom d'usage) et gardent le nom d'usage. Données fictives.
import { beforeEach, describe, expect, it, vi } from 'vitest';

const get = vi.fn();
vi.mock('@/api/apiClient', () => ({ default: { get: (...args: unknown[]) => get(...args) } }));

import {
  fetchEmployees,
  fetchEmployeesSummary,
  getEmployeesForFormationSelect,
  getEmployeesLite,
} from './employees';
import { getEmployeesForPlanning } from './planning';

// Ordre du serveur (nom de naissance) : ALBERT, BLANC, MOREAU.
const DU_SERVEUR = [
  { id: 'a', first_name: 'Marie', last_name: 'ALBERT', nom_usage: 'VIDAL', employment_status: 'actif' },
  { id: 'b', first_name: 'Luc', last_name: 'BLANC', nom_usage: null, employment_status: 'actif' },
  { id: 'c', first_name: 'Paul', last_name: 'MOREAU', nom_usage: null, employment_status: 'actif' },
];

beforeEach(() => {
  get.mockReset();
  get.mockResolvedValue({ data: DU_SERVEUR.map((e) => ({ ...e })) });
});

describe('sources des listes de salariés', () => {
  it('fetchEmployeesSummary range sur le nom affiché', async () => {
    const rows = await fetchEmployeesSummary('all');
    expect(rows.map((e) => e.id)).toEqual(['b', 'c', 'a']);
  });

  it('fetchEmployees range sur le nom affiché', async () => {
    const rows = await fetchEmployees();
    expect(rows.map((e) => e.id)).toEqual(['b', 'c', 'a']);
  });

  it('getEmployeesLite (formation, droits, plans de planning) garde le nom d’usage', async () => {
    const rows = await getEmployeesLite();
    expect(rows.map((e) => e.id)).toEqual(['b', 'c', 'a']);
    expect(rows[2].nom_usage).toBe('VIDAL');
  });

  it('getEmployeesForFormationSelect (compétences) garde le nom d’usage', async () => {
    const rows = await getEmployeesForFormationSelect();
    expect(rows.find((e) => e.id === 'a')?.nom_usage).toBe('VIDAL');
  });

  it('getEmployeesForPlanning (remplacements, astreintes, équipes) garde le nom d’usage et l’ordre', async () => {
    const rows = await getEmployeesForPlanning();
    expect(rows.map((e) => e.id)).toEqual(['b', 'c', 'a']);
    expect(rows[2].nom_usage).toBe('VIDAL');
  });

  it('une réponse vide donne une liste vide', async () => {
    get.mockResolvedValue({ data: null });
    expect(await fetchEmployeesSummary('active')).toEqual([]);
  });
});
