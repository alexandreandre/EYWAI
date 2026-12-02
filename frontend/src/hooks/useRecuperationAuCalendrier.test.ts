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
  RAISON_RECUP_ABSENCES_ILLISIBLES,
  RAISON_RECUP_CALENDRIER_ILLISIBLE,
  RAISON_RECUP_CALENDRIER_NON_ENREGISTRE,
  RAISON_RECUP_CHARGEMENT_ABSENCES,
  RAISON_RECUP_DEJA_POSEE,
  RAISON_RECUP_DEJA_POSEE_CES_JOURS,
  RAISON_RECUP_SOLDES_ILLISIBLES,
  aUnCompteurDeRecuperation,
  cleAbsencesDuCalendrier,
  etatDeLaRecuperation,
  joursDeRecuperationDuMois,
  phraseJoursRetires,
  poseDeRecuperation,
  propsModaleRecuperation,
  raisonPourCesJours,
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

  it('absences pas encore lues ou illisibles : grisée (un jour déjà pris ne se reconnaîtrait pas)', () => {
    const base = { compteur: true, isForfaitJour: false };
    expect(etatDeLaRecuperation({ ...base, absences: 'chargement' }).indisponible).toBe('Chargement des absences…');
    expect(etatDeLaRecuperation({ ...base, absences: 'illisibles' }).indisponible).toBe(
      'Absences du salarié illisibles : rechargez la page, puis réessayez.',
    );
    expect(etatDeLaRecuperation({ ...base, absences: 'lues' }).indisponible).toBeNull();
    // La raison qui demande un geste passe d'abord.
    expect(etatDeLaRecuperation({ ...base, absences: 'chargement', calendrierNonEnregistre: true }).indisponible).toBe(
      RAISON_RECUP_CALENDRIER_NON_ENREGISTRE,
    );
  });

  it('soldes illisibles : l’option reste, grisée, au lieu de disparaître ; jamais au forfait jours', () => {
    expect(etatDeLaRecuperation({ compteur: false, soldesIllisibles: true, isForfaitJour: false })).toEqual({
      proposee: true,
      indisponible: RAISON_RECUP_SOLDES_ILLISIBLES,
    });
    expect(RAISON_RECUP_SOLDES_ILLISIBLES).toBe(
      'Compteur de récupération illisible : rechargez la page, puis réessayez.',
    );
    expect(etatDeLaRecuperation({ compteur: false, soldesIllisibles: true, isForfaitJour: true }).proposee).toBe(false);
  });
});

describe('jours déjà pris en récupération : jamais décomptés deux fois', () => {
  const ouverte = { proposee: true, indisponible: null };

  it('tous les jours choisis déjà pris : grisée, avec la raison', () => {
    expect(raisonPourCesJours(ouverte, [5], [5])).toBe(RAISON_RECUP_DEJA_POSEE);
    expect(raisonPourCesJours(ouverte, [5, 6], [3, 5, 6])).toBe(RAISON_RECUP_DEJA_POSEE_CES_JOURS);
    expect(RAISON_RECUP_DEJA_POSEE_CES_JOURS).toBe('Récupération déjà posée ces jours-là.');
    expect(raisonPourCesJours(ouverte, [4, 5], [5])).toBeNull();
    // Sélection vide : la fenêtre s'ouvre vide, comme avant.
    expect(raisonPourCesJours(ouverte, [], [5])).toBeNull();
    expect(raisonPourCesJours({ proposee: true, indisponible: 'raison' }, [4], [])).toBe('raison');
  });

  it('du 3 au 7 avec le 5 déjà pris : la fenêtre reçoit 3, 4, 6, 7 et dit le retrait', () => {
    const pose = poseDeRecuperation({
      employeeId: 'e-1',
      etat: ouverte,
      annee: 2026,
      mois: 11,
      jours: [7, 3, 4, 5, 6],
      joursDejaPris: [5, 20],
    });
    expect(pose?.jours.map((d) => d.getDate())).toEqual([3, 4, 6, 7]);
    expect(pose?.retires).toEqual([5]);
    expect(propsModaleRecuperation(pose, { onClose: () => {}, onSuccess: () => {} }).remarqueJoursInitiaux).toBe(
      '1 jour déjà en récupération retiré de la sélection (05/11).',
    );
  });

  it('tous déjà pris : rien ne s’ouvre', () => {
    expect(
      poseDeRecuperation({ employeeId: 'e-1', etat: ouverte, annee: 2026, mois: 11, jours: [5, 6], joursDejaPris: [5, 6] }),
    ).toBeNull();
  });

  it('la phrase du retrait', () => {
    expect(phraseJoursRetires([], 11)).toBeNull();
    expect(phraseJoursRetires([5, 6], 11)).toBe('2 jours déjà en récupération retirés de la sélection (05/11 et 06/11).');
    expect(phraseJoursRetires([1, 5, 12], 3)).toBe(
      '3 jours déjà en récupération retirés de la sélection (01/03, 05/03 et 12/03).',
    );
  });
});

describe('jours du mois pris en récupération', () => {
  it('journées entières en attente ou validées du mois seulement (même règle que le serveur)', () => {
    const absences = [
      demande({ selected_days: ['2026-11-03', '2026-11-04', '2026-12-01'] }),
      // En heures : la journée reste travaillée.
      demande({ selected_days: ['2026-11-10'], heures_par_jour: { '2026-11-10': 3.5 } }),
      // En attente : le serveur la compte, le calendrier aussi.
      demande({ selected_days: ['2026-11-12'], status: 'pending' }),
      demande({ selected_days: ['2026-11-16'], status: 'cancelled' }),
      demande({ selected_days: ['2026-11-13'], type: 'conge_paye' }),
      demande({ selected_days: ['2026-11-20T00:00:00'] }),
    ];
    expect(joursDeRecuperationDuMois(absences, 2026, 11)).toEqual([3, 4, 12, 20]);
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
    expect(propsModaleRecuperation({ employeeId: 'e-1', jours, retires: [], mois: 11 }, rappels)).toEqual({
      isOpen: true,
      ...rappels,
      showEmployeeSelector: true,
      mode: 'rh_leave',
      salarieInitial: 'e-1',
      typeInitial: 'recuperation_modulation',
      joursInitiaux: jours,
      remarqueJoursInitiaux: null,
    });
    expect(propsModaleRecuperation(null, rappels)).toMatchObject({
      isOpen: false,
      joursInitiaux: [],
      remarqueJoursInitiaux: null,
    });
  });
});

describe('useRecuperationAuCalendrier (rendu statique)', () => {
  type Options = Parameters<typeof useRecuperationAuCalendrier>[0];

  /** Requête en échec dans le cache, sans données (lecture refusée ou réseau coupé). */
  function enEchec(client: QueryClient, queryKey: readonly unknown[]) {
    client
      .getQueryCache()
      .build(client, { queryKey })
      .setState({ status: 'error', error: new Error('lecture refusée'), data: undefined });
  }

  function lire(
    options: Partial<Options>,
    soldes: AbsenceBalance[] | null | 'echec',
    absences: AbsenceRequest[] | null | 'echec' = [],
  ) {
    // Une lecture en échec reste en échec au rendu (sinon React Query relance
    // la lecture au montage et rend « en cours »).
    const client = new QueryClient({ defaultOptions: { queries: { retryOnMount: false } } });
    const cleSoldes = queryKeys.employeeAbsenceBalances('societe-exemple', 'e-1');
    if (soldes === 'echec') enEchec(client, cleSoldes);
    else if (soldes) client.setQueryData(cleSoldes, soldes);
    if (absences === 'echec') enEchec(client, cleAbsencesDuCalendrier('e-1'));
    else if (absences) client.setQueryData(cleAbsencesDuCalendrier('e-1'), absences);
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

  it('jours déjà pris : la sélection qui n’a que ceux-là est grisée, les autres jours restent', () => {
    const r = lire({}, COMPTEUR, [demande({ selected_days: ['2026-11-05', '2026-11-06'] })]);
    expect(r.indisponiblePour([5])).toBe(RAISON_RECUP_DEJA_POSEE);
    expect(r.indisponiblePour([5, 6])).toBe(RAISON_RECUP_DEJA_POSEE_CES_JOURS);
    expect(r.indisponiblePour([3, 4, 5, 6, 7])).toBeNull();
  });

  it('absences pas encore lues : grisée « Chargement des absences… » ; lecture en échec : grisée, dit', () => {
    expect(lire({}, COMPTEUR, null).indisponible).toBe(RAISON_RECUP_CHARGEMENT_ABSENCES);
    expect(lire({}, COMPTEUR, null).indisponiblePour([5])).toBe(RAISON_RECUP_CHARGEMENT_ABSENCES);
    expect(lire({}, COMPTEUR, 'echec').indisponible).toBe(RAISON_RECUP_ABSENCES_ILLISIBLES);
  });

  it('soldes en échec : proposée, grisée, avec la raison (plus d’option absente en silence)', () => {
    const r = lire({}, 'echec');
    expect(r.proposee).toBe(true);
    expect(r.indisponible).toBe(RAISON_RECUP_SOLDES_ILLISIBLES);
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
