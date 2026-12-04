// Lot NOMS : la liste « Employé » de l'astreinte, de bout en bout — la source
// du planning (ordre du serveur sur le nom de naissance) jusqu'aux options
// affichées : nom affiché (nom d'usage), puis prénom. Rendu statique, fenêtre
// et liste ouvertes. Données fictives.
import { createElement, type ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

const { boite, get } = vi.hoisted(() => ({
  boite: ({ children }: { children?: ReactNode }) => createElement('div', null, children),
  get: vi.fn(),
}));

vi.mock('@/api/apiClient', () => ({ default: { get: (...args: unknown[]) => get(...args) } }));
vi.mock('@/components/ui/dialog', () => ({
  Dialog: boite,
  DialogContent: boite,
  DialogFooter: boite,
  DialogHeader: boite,
  DialogTitle: boite,
}));
vi.mock('@/components/ui/select', () => ({
  Select: boite,
  SelectContent: boite,
  SelectTrigger: boite,
  SelectValue: () => null,
  SelectItem: ({ value, children }: { value: string; children?: ReactNode }) =>
    createElement('option', { value }, children),
}));

import { OnCallDialog } from './OnCallDialog';
import { getEmployeesForPlanning } from '@/api/planning';

describe('astreinte : liste des salariés', () => {
  it('ordre et libellés des listes, nom d’usage compris', async () => {
    get.mockResolvedValue({
      data: [
        { id: 'a', first_name: 'Marie', last_name: 'ALBERT', nom_usage: 'VIDAL', employment_status: 'actif' },
        { id: 'b', first_name: 'Luc', last_name: 'BLANC', employment_status: 'actif' },
        { id: 'c', first_name: 'Ève', last_name: 'éLIE', employment_status: 'actif' },
      ],
    });
    const employees = await getEmployeesForPlanning();
    const html = renderToStaticMarkup(
      createElement(OnCallDialog, {
        open: true,
        onOpenChange: () => {},
        employees,
        employeeId: '',
        onEmployeeIdChange: () => {},
        date: '2026-12-04',
        onDateChange: () => {},
        start: '08:00',
        onStartChange: () => {},
        end: '18:00',
        onEndChange: () => {},
        onSubmit: () => {},
        isPending: false,
      }),
    );
    const options = [...html.matchAll(/<option value="([^"]*)">([^<]*)<\/option>/g)].map((m) => [m[1], m[2]]);
    expect(options).toEqual([
      ['b', 'BLANC Luc'],
      ['c', 'éLIE Ève'],
      ['a', 'VIDAL Marie'],
    ]);
  });
});
