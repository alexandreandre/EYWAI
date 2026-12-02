// La grille « Type » de la saisie d'un jour (vue Planning) propose
// « Récup. (compteur) » comme la fiche salarié (équipe RH, 02/12). Rendu
// statique (vitest en environnement node, sans bibliothèque DOM).
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/api/activitePartielle', () => ({ lireReglageActivitePartielle: vi.fn() }));
vi.mock('@/contexts/CompanyContext', () => ({
  useCompany: () => ({ activeCompany: { company_id: 'societe-exemple' } }),
  useCompanyOptional: () => ({ activeCompany: { company_id: 'societe-exemple' } }),
}));

import { PlanningDayEditor } from './PlanningDayEditor';
import { RAISON_RECUP_CALENDRIER_ILLISIBLE, RAISON_RECUP_DEJA_POSEE } from '@/hooks/useRecuperationAuCalendrier';

type Props = Parameters<typeof PlanningDayEditor>[0];

function rendre(extra: Partial<Props>) {
  const props: Props = {
    employeeName: 'Salarié Exemple',
    employeeId: 'e-1',
    day: 5,
    year: 2026,
    month: 11,
    isForfaitJour: false,
    planned: { jour: 5, type: 'travail', heures_prevues: 7 } as Props['planned'],
    actual: undefined,
    hasAbsenceConflict: false,
    onApply: async () => true,
    onClose: () => {},
    onOpenFullCalendar: () => {},
    ...extra,
  };
  return renderToStaticMarkup(
    createElement(QueryClientProvider, { client: new QueryClient() }, createElement(PlanningDayEditor, props)),
  );
}

/** Le bouton « Récup. (compteur) » de la grille, balise ouvrante comprise. */
function boutonRecup(html: string): string | null {
  const m = html.match(/<button[^>]*data-testid="choisir-recuperation-jour"[^>]*>.*?<\/button>/);
  return m ? m[0] : null;
}

describe('saisie du jour, vue Planning : « Récup. (compteur) »', () => {
  it('compteur présent et calendrier enregistré : le choix est dans la grille Type, ouvert', () => {
    const html = rendre({ recuperation: { indisponible: null, onPoser: () => {} } });
    const bouton = boutonRecup(html);
    expect(bouton).not.toBeNull();
    expect(bouton).toContain('Récup. (compteur)');
    expect(bouton).not.toMatch(/\sdisabled=""/);
    expect(html).not.toContain('data-testid="recuperation-indisponible"');
  });

  it('calendrier non enregistré : grisé, et la raison est écrite sous la grille', () => {
    const html = rendre({ recuperation: { indisponible: RAISON_RECUP_CALENDRIER_ILLISIBLE, onPoser: () => {} } });
    const bouton = boutonRecup(html);
    expect(bouton).toMatch(/\sdisabled=""/);
    expect(bouton).toContain(`title="${RAISON_RECUP_CALENDRIER_ILLISIBLE}"`);
    expect(html).toContain('data-testid="recuperation-indisponible"');
    expect(html).toContain(RAISON_RECUP_CALENDRIER_ILLISIBLE);
  });

  it('jour déjà pris en récupération : grisé, dit', () => {
    const html = rendre({ recuperation: { indisponible: RAISON_RECUP_DEJA_POSEE, onPoser: () => {} } });
    expect(boutonRecup(html)).toMatch(/\sdisabled=""/);
    expect(html).toContain('Récupération déjà posée ce jour.');
  });

  it('société sans compteur ou forfait jours (pas de prop) : pas de choix', () => {
    const html = rendre({});
    expect(boutonRecup(html)).toBeNull();
    expect(html).not.toContain('Récup. (compteur)');
  });

  it('« Repos » reste retiré de la grille (30/11) : aucun bouton ne commence par « Repos »', () => {
    const html = rendre({ recuperation: { indisponible: null, onPoser: () => {} } });
    const libelles = [...html.matchAll(/<button[^>]*>(.*?)<\/button>/g)].map((m) =>
      m[1].replace(/<[^>]+>/g, '').trim(),
    );
    expect(libelles.length).toBeGreaterThan(5);
    expect(libelles.filter((l) => /^Repos/.test(l))).toEqual([]);
    expect(html).not.toMatch(/externe/i);
  });
});
