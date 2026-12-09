// La carte « Contrats » part de la décision à prendre (retour du 09/12/2026) : rendu
// statique, le 09/12/2026, de ses états. Données fictives.
import { createElement, type ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';

const { boite } = vi.hoisted(() => ({
  boite: ({ children }: { children?: ReactNode }) => createElement('div', null, children),
}));

vi.mock('@/api/apiClient', () => ({ default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }));
vi.mock('@/hooks/queries/useCompanyId', () => ({ useActiveCompanyId: () => 'societe-1' }));
vi.mock('@/features/employee-exits/utils/dateDeDemande', async (original) => ({
  ...(await original<typeof import('@/features/employee-exits/utils/dateDeDemande')>()),
  aujourdhuiLocal: () => '2026-12-09',
}));
vi.mock('@/components/ui/dialog', () => ({
  Dialog: ({ open, children }: { open?: boolean; children?: ReactNode }) =>
    open ? createElement('div', { 'data-dialog': true }, children) : null,
  DialogContent: boite,
  DialogDescription: boite,
  DialogFooter: boite,
  DialogHeader: boite,
  DialogTitle: boite,
}));

import { EmployeeContractPeriodsCard } from './EmployeeContractPeriodsCard';
import { ProlongerCddDialog } from './ProlongerCddDialog';
import { PasserEnCdiDialog } from './PasserEnCdiDialog';
import type { Employee } from '@/features/employee-detail/types';

const salarie = (champs: Record<string, unknown> = {}): Employee =>
  ({
    id: 'e-1',
    first_name: 'Lucie',
    last_name: 'Fictive',
    job_title: 'Opératrice',
    contract_type: 'CDD',
    statut: 'Non-Cadre',
    hire_date: '2026-09-21',
    contract_end_date: '2026-12-23',
    employment_status: 'actif',
    specificites_paie: {},
    ...champs,
  }) as unknown as Employee;

function rendre(employee: Employee, onCorriger?: () => void): string {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return renderToStaticMarkup(
    createElement(
      QueryClientProvider,
      { client },
      createElement(EmployeeContractPeriodsCard, { employee, onCorriger }),
    ),
  );
}

function texte(html: string): string {
  return html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
}

describe('carte « Contrats »', () => {
  it('fin dans moins de 30 jours : pastille, question et trois gestes', () => {
    const t = texte(rendre(salarie(), () => undefined));
    expect(t).toContain('Ancienneté depuis le 21/09/2026.');
    expect(t).toContain('Fin dans 14 jours');
    expect(t).toContain('CDD · 21/09/2026 → 23/12/2026');
    expect(t).toContain('Corriger');
    expect(t).toContain('Que se passe-t-il le 23/12/2026 ?');
    expect(t).toContain('Prolonger le CDD');
    expect(t).toContain('Passer en CDI');
    expect(t).toContain('Préparer la sortie');
    expect(t).toContain('Contrats passés : aucun');
    expect(t).toContain('+ Ajouter un contrat passé');
    // L'ajout d'un contrat passé est replié, « Nouveau contrat » réservé au salarié parti.
    expect(t).not.toContain('Ajouter ce contrat passé');
    expect(t).not.toContain('Nouveau contrat');
  });

  it('fin lointaine : pas de question ni de pastille, les gestes restent', () => {
    const t = texte(rendre(salarie({ contract_end_date: '2027-03-31' })));
    expect(t).not.toContain('Que se passe-t-il');
    expect(t).not.toContain('Fin dans');
    expect(t).toContain('Prolonger le CDD');
    expect(t).not.toContain('Corriger');
  });

  it('fin dépassée sans départ : la règle, en rouge, et les trois sorties', () => {
    const html = rendre(salarie({ contract_end_date: '2026-12-01' }));
    const t = texte(html);
    expect(t).toContain('Fin dépassée');
    expect(t).toContain('Le CDD a pris fin le 01/12/2026 et le salarié est toujours actif.');
    expect(t).toContain('L1243-11');
    expect(t).toContain('Prolonger (avenant signé avant le 01/12)');
    expect(html).toContain('role="alert"');
  });

  it('après une prolongation : l’historique du contrat', () => {
    const t = texte(
      rendre(
        salarie({
          contract_end_date: '2027-03-31',
          specificites_paie: {
            historique_contrat: [
              {
                evenement: 'renouvellement',
                rang: 1,
                date_avenant: '2026-12-15',
                ancienne_fin: '2026-12-23',
                nouvelle_fin: '2027-03-31',
              },
            ],
          },
        }),
      ),
    );
    expect(t).toContain('21/09/2026 Début du CDD, fin prévue le 23/12/2026');
    expect(t).toContain('15/12/2026 Renouvellement 1 : fin repoussée au 31/03/2027');
  });

  it('un CDD déjà renouvelé avant Martine : l’historique le dit, sans date', () => {
    const t = texte(
      rendre(salarie({ specificites_paie: { dsn_reprise: { motif_recours: '02', date_fin_contrat: '31102026' } } })),
    );
    expect(t).toContain('21/09/2026 Début du CDD, fin prévue le 31/10/2026');
    expect(t).toContain('— Renouvellement 1, fait avant Martine : fin repoussée du 31/10/2026 au 23/12/2026');
  });

  it('après le passage en CDI : CDI depuis sa date, sans geste', () => {
    const t = texte(
      rendre(
        salarie({
          contract_type: 'CDI',
          contract_end_date: null,
          specificites_paie: {
            historique_contrat: [
              { evenement: 'passage_cdi', date_effet: '2026-12-24', ancien_type: 'CDD', ancienne_fin: '2026-12-23' },
            ],
          },
        }),
      ),
    );
    expect(t).toContain('CDI · depuis le 24/12/2026');
    expect(t).toContain('Début du CDD, fin prévue le 23/12/2026');
    expect(t).toContain('24/12/2026 Passage en CDI, sans interruption ni prime de précarité');
    expect(t).not.toContain('Prolonger');
    expect(t).not.toContain('Préparer la sortie');
  });

  it('un départ en cours : pas de geste, renvoi vers Départs', () => {
    const t = texte(rendre(salarie({ employment_status: 'en_sortie' })));
    expect(t).toContain('Un départ est en cours : il se suit dans Départs.');
    expect(t).not.toContain('Prolonger');
  });

  it('un salarié parti garde « Nouveau contrat »', () => {
    const t = texte(rendre(salarie({ employment_status: 'parti', contract_end_date: '2026-06-30' })));
    expect(t).toContain('Nouveau contrat');
    expect(t).toContain('Dernier contrat');
    expect(t).not.toContain('Passer en CDI');
  });
});

function rendreFenetre(element: ReturnType<typeof createElement>): string {
  const client = new QueryClient();
  return texte(renderToStaticMarkup(createElement(QueryClientProvider, { client }, element)));
}

describe('fenêtres', () => {
  it('« Prolonger le CDD » : les deux dates et ce que fait Martine', () => {
    const t = rendreFenetre(
      createElement(ProlongerCddDialog, {
        open: true,
        onOpenChange: () => undefined,
        employee: salarie(),
        onEnregistre: () => undefined,
        onPasserEnCdi: () => undefined,
      }),
    );
    expect(t).toContain('CDD du 21/09/2026 au 23/12/2026, aucun renouvellement.');
    expect(t).toContain('Nouvelle date de fin');
    expect(t).toContain('Avenant signé le');
    expect(t).toContain('Pas de prime de précarité maintenant');
    expect(t).toContain('Enregistrer la prolongation');
  });

  it('« Prolonger le CDD » compte le renouvellement d’avant Martine', () => {
    const t = rendreFenetre(
      createElement(ProlongerCddDialog, {
        open: true,
        onOpenChange: () => undefined,
        employee: salarie({ specificites_paie: { dsn_reprise: { date_fin_contrat: '31102026' } } }),
        onEnregistre: () => undefined,
        onPasserEnCdi: () => undefined,
      }),
    );
    expect(t).toContain('CDD du 21/09/2026 au 23/12/2026, 1 renouvellement déjà.');
  });

  it('« Passer en CDI » : le lendemain de la fin proposé', () => {
    const html = renderToStaticMarkup(
      createElement(
        QueryClientProvider,
        { client: new QueryClient() },
        createElement(PasserEnCdiDialog, {
          open: true,
          onOpenChange: () => undefined,
          employee: salarie(),
          onEnregistre: () => undefined,
        }),
      ),
    );
    expect(html).toContain('value="2026-12-24"');
    expect(texte(html)).toContain('l’ancienneté depuis le 21/09/2026 est gardée');
  });
});
