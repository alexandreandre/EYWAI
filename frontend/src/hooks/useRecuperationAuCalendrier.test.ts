// « Récupération (compteur) » posée depuis un calendrier (équipe RH, 02/12) :
// la garde et la pose partagées par la fiche salarié, le tiroir du calendrier
// commun et la saisie d'un jour de la vue Planning. Rendu statique (vitest en
// environnement node, sans bibliothèque DOM), données fictives.
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/api/absences', () => ({
  getAbsencesForEmployee: vi.fn(),
  getEmployeeAbsenceBalances: vi.fn(),
}));
vi.mock('@/contexts/CompanyContext', () => ({
  useCompany: () => ({ activeCompany: { company_id: 'societe-exemple' } }),
  useCompanyOptional: () => ({ activeCompany: { company_id: 'societe-exemple' } }),
}));

import type { AbsenceBalance, AbsenceRequest } from '@/api/absences';
import { queryKeys } from '@/lib/queryKeys';
import {
  RAISON_RECUP_CALENDRIER_ILLISIBLE,
  RAISON_RECUP_CALENDRIER_NON_ENREGISTRE,
  aUnCompteurDeRecuperation,
  cleAbsencesDuCalendrier,
  etatDeLaRecuperation,
  joursDeRecuperationDuMois,
  poseDeRecuperation,
  propsModaleRecuperation,
  useRecuperationAuCalendrier,
} from './useRecuperationAuCalendrier';

const solde = (type: string): AbsenceBalance => ({ type, acquired: 0, taken: 0, remaining: 7 });
const COMPTEUR = [solde('Congés Payés'), solde('Récupération / modulation')];
const SANS_COMPTEUR = [solde('Congés Payés'), solde('RTT')];

const demande = (partiel: Partial<AbsenceRequest>): AbsenceRequest =>
  ({
    id: 'a-1',
    created_at: '2026-11-01',
    employee_id: 'e-1',
    type: 'recuperation_modulation',
    status: 'validated',
    selected_days: [],
    comment: null,
    manager_id: null,
    attachment_url: null,
    filename: null,
    ...partiel,
  }) as AbsenceRequest;

describe('garde de la récupération (règle de la fiche salarié)', () => {
  it('le compteur existe quand la ligne « Récupération / modulation » est dans les soldes', () => {
    expect(aUnCompteurDeRecuperation(COMPTEUR)).toBe(true);
    expect(aUnCompteurDeRecuperation(SANS_COMPTEUR)).toBe(false);
    expect(aUnCompteurDeRecuperation(undefined)).toBe(false);
  });

  it('société sans compteur ou salarié au forfait jours : pas d’option', () => {
    expect(etatDeLaRecuperation({ compteur: false, isForfaitJour: false })).toEqual({
      proposee: false,
      indisponible: null,
    });
    expect(etatDeLaRecuperation({ compteur: true, isForfaitJour: true, calendrierNonEnregistre: true })).toEqual({
      proposee: false,
      indisponible: null,
    });
  });

  it('calendrier non enregistré : l’option reste, grisée, avec sa raison', () => {
    expect(etatDeLaRecuperation({ compteur: true, isForfaitJour: false, calendrierNonEnregistre: true })).toEqual({
      proposee: true,
      indisponible: RAISON_RECUP_CALENDRIER_NON_ENREGISTRE,
    });
    expect(RAISON_RECUP_CALENDRIER_NON_ENREGISTRE).toBe(
      'Enregistrez d’abord le calendrier : la pose de la récupération le recharge.',
    );
    expect(etatDeLaRecuperation({ compteur: true, isForfaitJour: false, calendrierIllisible: true }).indisponible).toBe(
      RAISON_RECUP_CALENDRIER_ILLISIBLE,
    );
    expect(etatDeLaRecuperation({ compteur: true, isForfaitJour: false })).toEqual({
      proposee: true,
      indisponible: null,
    });
  });
});

describe('jours du mois pris en récupération', () => {
  it('journées entières validées du mois seulement', () => {
    const absences = [
      demande({ selected_days: ['2026-11-03', '2026-11-04', '2026-12-01'] }),
      // En heures : la journée reste travaillée.
      demande({ selected_days: ['2026-11-10'], heures_par_jour: { '2026-11-10': 3.5 } }),
      demande({ selected_days: ['2026-11-12'], status: 'pending' }),
      demande({ selected_days: ['2026-11-13'], type: 'conge_paye' }),
      demande({ selected_days: ['2026-11-20T00:00:00'] }),
    ];
    expect(joursDeRecuperationDuMois(absences, 2026, 11)).toEqual([3, 4, 20]);
    expect(joursDeRecuperationDuMois(absences, 2026, 12)).toEqual([1]);
    expect(joursDeRecuperationDuMois(undefined, 2026, 11)).toEqual([]);
  });
});

describe('la pose : même fenêtre partout', () => {
  const ouverte = { proposee: true, indisponible: null };

  it('les jours cochés deviennent les dates du mois, le salarié est gardé avec la pose', () => {
    const pose = poseDeRecuperation({ employeeId: 'e-1', etat: ouverte, annee: 2026, mois: 11, jours: [5, 6] });
    expect(pose?.employeeId).toBe('e-1');
    expect(pose?.jours.map((d) => [d.getFullYear(), d.getMonth() + 1, d.getDate()])).toEqual([
      [2026, 11, 5],
      [2026, 11, 6],
    ]);
  });

  it('grisée, absente ou sans salarié : rien ne s’ouvre', () => {
    const base = { annee: 2026, mois: 11, jours: [5] };
    expect(
      poseDeRecuperation({ ...base, employeeId: 'e-1', etat: { proposee: true, indisponible: 'raison' } }),
    ).toBeNull();
    expect(poseDeRecuperation({ ...base, employeeId: 'e-1', etat: { proposee: false, indisponible: null } })).toBeNull();
    expect(poseDeRecuperation({ ...base, employeeId: undefined, etat: ouverte })).toBeNull();
  });

  it('la fenêtre est un congé RH « Récupération / modulation », salarié et jours remplis', () => {
    const rappels = { onClose: vi.fn(), onSuccess: vi.fn() };
    const jours = [new Date(2026, 10, 5)];
    expect(propsModaleRecuperation({ employeeId: 'e-1', jours }, rappels)).toEqual({
      isOpen: true,
      ...rappels,
      showEmployeeSelector: true,
      mode: 'rh_leave',
      salarieInitial: 'e-1',
      typeInitial: 'recuperation_modulation',
      joursInitiaux: jours,
    });
    expect(propsModaleRecuperation(null, rappels)).toMatchObject({ isOpen: false, joursInitiaux: [] });
  });
});

describe('useRecuperationAuCalendrier (rendu statique)', () => {
  type Options = Parameters<typeof useRecuperationAuCalendrier>[0];

  function lire(options: Partial<Options>, soldes: AbsenceBalance[] | null, absences: AbsenceRequest[] = []) {
    const client = new QueryClient();
    if (soldes) client.setQueryData(queryKeys.employeeAbsenceBalances('societe-exemple', 'e-1'), soldes);
    client.setQueryData(cleAbsencesDuCalendrier('e-1'), absences);
    let lu: ReturnType<typeof useRecuperationAuCalendrier> | null = null;
    function Sonde() {
      lu = useRecuperationAuCalendrier({ employeeId: 'e-1', annee: 2026, mois: 11, isForfaitJour: false, ...options });
      return null;
    }
    renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(Sonde)));
    return lu!;
  }

  it('compteur présent : proposée, ouverte, jours déjà pris lus', () => {
    const r = lire({}, COMPTEUR, [demande({ selected_days: ['2026-11-03'] })]);
    expect(r.proposee).toBe(true);
    expect(r.indisponible).toBeNull();
    expect(r.joursRecup).toEqual([3]);
    expect(r.modale).toMatchObject({
      isOpen: false,
      mode: 'rh_leave',
      typeInitial: 'recuperation_modulation',
      showEmployeeSelector: true,
    });
  });

  it('calendrier non enregistré : proposée mais grisée, avec la raison', () => {
    const r = lire({ calendrierNonEnregistre: true }, COMPTEUR);
    expect(r.proposee).toBe(true);
    expect(r.indisponible).toBe(RAISON_RECUP_CALENDRIER_NON_ENREGISTRE);
  });

  it('forfait jours, société sans compteur, soldes pas encore lus ou pas de salarié : rien', () => {
    expect(lire({ isForfaitJour: true }, COMPTEUR).proposee).toBe(false);
    expect(lire({}, SANS_COMPTEUR).proposee).toBe(false);
    expect(lire({}, null).proposee).toBe(false);
    expect(lire({ employeeId: undefined }, COMPTEUR).proposee).toBe(false);
  });
});
