// Lot NOMS : le choix du salarié (imports, saisie assistée) range les salariés
// sur le nom affiché, puis le prénom, et montre le nom d'usage, le nom de
// naissance restant visible. Rendu statique, liste ouverte. Données fictives.
import { createElement, type ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it, vi } from 'vitest';

const { boite } = vi.hoisted(() => ({
  boite:
    (testid?: string) =>
    ({ children }: { children?: ReactNode }) =>
      createElement('div', testid ? { 'data-testid': testid } : null, children),
}));

vi.mock('@/components/ui/popover', () => ({
  Popover: boite(),
  PopoverTrigger: boite(),
  PopoverContent: boite('liste'),
}));
vi.mock('@/components/ui/command', () => ({
  Command: boite(),
  CommandInput: () => null,
  CommandList: boite(),
  CommandEmpty: () => null,
  CommandGroup: ({ heading, children }: { heading?: string; children?: ReactNode }) =>
    createElement('section', { 'data-heading': heading ?? '' }, children),
  CommandItem: ({ children }: { children?: ReactNode }) => createElement('div', { 'data-item': '' }, children),
}));

import { EmployeeAssociateCombobox } from './EmployeeAssociateCombobox';
import type { RosterEmployee } from '@/api/calendar';

const ROSTER: RosterEmployee[] = [
  { id: 'a', first_name: 'Marie', last_name: 'ALBERT', nom_usage: 'VIDAL' },
  { id: 'b', first_name: 'Zoé', last_name: 'écrin' },
  { id: 'c', first_name: 'Anne', last_name: 'Écrin', time_tracking_id: '042' },
  { id: 'd', first_name: 'Luc', last_name: 'BLANC' },
];

function libelles(html: string): string[] {
  return [...html.matchAll(/<span class="truncate">([^<]*)<\/span>/g)].map((m) => m[1]);
}

describe('EmployeeAssociateCombobox', () => {
  it('range les salariés sur le nom affiché puis le prénom', () => {
    const html = renderToStaticMarkup(
      createElement(EmployeeAssociateCombobox, { roster: ROSTER, value: null, onSelect: () => {} }),
    );
    // Le premier libellé est celui du bouton (aucun choix).
    expect(libelles(html).slice(1)).toEqual(['BLANC Luc', 'Écrin Anne', 'écrin Zoé', 'VIDAL Marie']);
  });

  it("montre le nom de naissance sous le nom d'usage", () => {
    const html = renderToStaticMarkup(
      createElement(EmployeeAssociateCombobox, { roster: ROSTER, value: 'a', onSelect: () => {} }),
    );
    expect(libelles(html)[0]).toBe('VIDAL Marie');
    expect(html).toContain('Naissance : ALBERT');
    expect(html.match(/Naissance :/g)).toHaveLength(1);
  });

  it('les suggestions restent en tête, les autres suivent dans l’ordre des listes', () => {
    const html = renderToStaticMarkup(
      createElement(EmployeeAssociateCombobox, {
        roster: ROSTER,
        value: null,
        onSelect: () => {},
        preferredEmployeeIds: ['a'],
      }),
    );
    expect(libelles(html).slice(1)).toEqual(['VIDAL Marie', 'BLANC Luc', 'Écrin Anne', 'écrin Zoé']);
  });
});
