import type { LucideIcon } from 'lucide-react';
import {
  Award,
  CalendarCheck,
  CalendarDays,
  Clock,
  CreditCard,
  FileWarning,
  Landmark,
  Mail,
  PiggyBank,
  Stethoscope,
  TrendingUp,
  UserPlus,
  UserRoundPlus,
} from 'lucide-react';

import { ANNUAL_REVIEW_PRIORITY_WINDOW_DAYS } from '@/api/annualReviews';
import { RIB_ALERTS_UI_ENABLED } from '@/lib/productFeatureFlags';
import { isPayrollFocusAllowed } from '@/lib/payrollFocus';
import { MONTH_NAMES_FR } from '@/lib/analyticsPeriod';
import { accord } from '@/lib/pluriel';

const nomDuMois = (mois: number) => (MONTH_NAMES_FR[mois - 1] ?? '').toLowerCase();
/** « de novembre », « d'octobre » : élision devant une voyelle. */
const duMois = (mois: number) => {
  const nom = nomDuMois(mois);
  return /^[aeiouyâàéèêîôû]/.test(nom) ? `d'${nom}` : `de ${nom}`;
};

export type RhPendingTaskId =
  | 'leaves'
  | 'expenses'
  | 'rib'
  | 'iban'
  | 'medical'
  | 'residence'
  | 'contracts'
  | 'annualReviews'
  | 'recruitment'
  | 'schedules'
  | 'onboardingProfiles'
  | 'pendingSignatures'
  | 'rates'
  | 'workMedals'
  | 'modulation'
  | 'cet';

export interface RhPendingTaskItem {
  id: RhPendingTaskId;
  label: string;
  count: number;
  href: string;
  icon: LucideIcon;
  hint: string;
  /** Route sidebar associée (agrégation des pastilles nav). */
  sidebarPath?: string;
  /**
   * Ce que compte la tâche, après le nombre : « calendriers de novembre à
   * compléter » (séance du 04/12 : « 13 actions en attente » ne disait pas
   * que c'étaient 13 calendriers).
   */
  detail?: string;
  /**
   * Tâche « Titres de séjour » : ses titres expirés ou à renouveler, repris par
   * « Échéances » quand le mode paie retire la tâche ([D6-6]).
   */
  titresAEcheance?: number;
}

export interface RhPendingTasksInput {
  pendingAbsences: number;
  pendingExpenses: number;
  obsoleteRates: number;
  expiringContracts: number;
  endOfTrialPeriods: number;
  residenceExpire: number;
  residenceRenew: number;
  residenceMissing: number;
  medicalEnabled: boolean;
  medicalOverdue: number;
  medicalDue30: number;
  ribTotal: number;
  /** Salariés présents dont l'IBAN est faux : virement bloqué (04/12/2026). */
  ibanAVerifier?: number;
  annualReviewsUpcoming: number;
  recruitmentEnabled: boolean;
  recruitmentPending: number;
  schedulesDue: number;
  /** Mois de paie que compte la pastille des calendriers (1-12), pour le nommer. */
  schedulesMonth?: number;
  workMedalsAwaiting: number;
  rttClosable: number;
  modulationAlerts: number;
  cetPending: number;
  incompleteProfiles: number;
  pendingSignatures: number;
  recruitmentPreview?: string | null;
  onboardingPreview?: string | null;
  onboardingHref?: string;
}

const PRIORITY_ORDER: RhPendingTaskId[] = [
  'leaves',
  'expenses',
  'rib',
  'iban',
  'medical',
  'residence',
  'contracts',
  'annualReviews',
  'recruitment',
  'schedules',
  'onboardingProfiles',
  'pendingSignatures',
  'rates',
  'workMedals',
  'modulation',
  'cet',
];

function itemOrNull(
  id: RhPendingTaskId,
  count: number,
  label: string,
  href: string,
  icon: LucideIcon,
  hint: string,
  sidebarPath?: string,
): RhPendingTaskItem | null {
  if (count <= 0) return null;
  return { id, label, count, href, icon, hint, sidebarPath };
}

const LIBELLE_TACHE_ECHEANCES = 'Échéances';

function avecTitresAEcheance(
  item: RhPendingTaskItem | null,
  titres: number,
): RhPendingTaskItem | null {
  return item && titres > 0 ? { ...item, titresAEcheance: titres } : item;
}

/** Construit la file des actions RH à traiter (alignée sur les pastilles sidebar). */
export function buildRhPendingTasks(input: RhPendingTasksInput): RhPendingTaskItem[] {
  const leavesCount = input.pendingAbsences + input.rttClosable;
  const residenceTotal =
    input.residenceExpire + input.residenceRenew + input.residenceMissing;
  const medicalTotal = input.medicalEnabled
    ? input.medicalOverdue + input.medicalDue30
    : 0;
  const contractsTotal = input.expiringContracts + input.endOfTrialPeriods;

  const byId: Record<RhPendingTaskId, RhPendingTaskItem | null> = {
    leaves: itemOrNull(
      'leaves',
      leavesCount,
      "Demandes d'absences",
      '/leaves',
      CalendarCheck,
      input.rttClosable > 0 && input.pendingAbsences > 0
        ? 'Validations et clôtures RTT en attente'
        : input.rttClosable > 0
          ? 'Clôtures RTT fin de période'
          : "À valider aujourd'hui",
      '/leaves',
    ),
    expenses: itemOrNull(
      'expenses',
      input.pendingExpenses,
      'Notes de frais',
      '/expenses',
      CreditCard,
      'En attente de traitement',
      '/expenses',
    ),
    rib:
      RIB_ALERTS_UI_ENABLED && input.ribTotal > 0
        ? itemOrNull(
            'rib',
            input.ribTotal,
            'Alertes RIB',
            '/employees',
            Landmark,
            'Modification ou doublon à examiner',
          )
        : null,
    iban: itemOrNull(
      'iban',
      input.ibanAVerifier ?? 0,
      'IBAN à vérifier',
      '/employees?alert=iban',
      Landmark,
      'IBAN faux sur la fiche : le virement des salaires reste bloqué',
      '/employees',
    ),
    medical: itemOrNull(
      'medical',
      medicalTotal,
      'Suivi médical',
      '/medical-follow-up',
      Stethoscope,
      'Visites à planifier ou en retard',
      '/medical-follow-up',
    ),
    residence: avecTitresAEcheance(
      itemOrNull(
        'residence',
        residenceTotal,
        'Titres de séjour',
        '/residence-permits',
        FileWarning,
        'Échéances à surveiller',
        '/residence-permits',
      ),
      input.residenceExpire + input.residenceRenew,
    ),
    // « Échéances », comme le bandeau qu'elle ouvre ([D6-6], 12/10/2026).
    contracts: itemOrNull(
      'contracts',
      contractsTotal,
      LIBELLE_TACHE_ECHEANCES,
      '/employees?alert=deadlines',
      UserPlus,
      "Fin de CDD ou période d'essai sous 15 jours",
      '/employees',
    ),
    annualReviews: itemOrNull(
      'annualReviews',
      input.annualReviewsUpcoming,
      'Entretiens planifiés',
      '/annual-reviews?focus=upcoming',
      CalendarCheck,
      `Planifiés dans ${ANNUAL_REVIEW_PRIORITY_WINDOW_DAYS} jours`,
      '/annual-reviews',
    ),
    recruitment:
      input.recruitmentEnabled && input.recruitmentPending > 0
        ? itemOrNull(
            'recruitment',
            input.recruitmentPending,
            'Recrutement',
            '/recruitment',
            UserPlus,
            input.recruitmentPreview
              ? `Candidats : ${input.recruitmentPreview}`
              : 'Candidatures en cours',
            '/recruitment',
          )
        : null,
    schedules: itemOrNull(
      'schedules',
      input.schedulesDue,
      // Le mois compté est nommé (retour d'Elsa du 17/11 : « calendrier en
      // rouge » le 17/11, quand la pastille comptait déjà novembre).
      input.schedulesMonth ? `Calendriers ${duMois(input.schedulesMonth)}` : 'Plannings du mois',
      '/schedules',
      CalendarDays,
      input.schedulesMonth
        ? `Horaires ${duMois(input.schedulesMonth)} à saisir ou valider`
        : 'Horaires à saisir ou valider',
      '/schedules',
    ),
    onboardingProfiles: itemOrNull(
      'onboardingProfiles',
      input.incompleteProfiles,
      'Nouveaux salariés à compléter',
      input.onboardingHref ?? '/onboarding',
      UserRoundPlus,
      input.onboardingPreview
        ? `Fiches paie : ${input.onboardingPreview}`
        : 'Fiches paie à finaliser',
    ),
    pendingSignatures: itemOrNull(
      'pendingSignatures',
      input.pendingSignatures,
      'Signatures en attente',
      '/annual-reviews?signature_status=pending',
      Mail,
      'Procédures à relancer',
    ),
    rates: itemOrNull(
      'rates',
      input.obsoleteRates,
      'Taux de cotisations',
      '/rates',
      TrendingUp,
      'Mises à jour nécessaires',
      '/rates',
    ),
    workMedals: itemOrNull(
      'workMedals',
      input.workMedalsAwaiting,
      'Médailles du travail',
      '/company',
      Award,
      'Demandes à valider côté RH',
      '/company',
    ),
    modulation: itemOrNull(
      'modulation',
      input.modulationAlerts,
      'Modulation du temps',
      '/suivi-temps-travail',
      Clock,
      'Alertes de suivi à traiter',
      '/suivi-temps-travail',
    ),
    cet: itemOrNull(
      'cet',
      input.cetPending,
      'Compte épargne temps',
      '/suivi-cet',
      PiggyBank,
      'Demandes CET en attente',
      '/suivi-cet',
    ),
  };

  return PRIORITY_ORDER.map((id) => byId[id])
    .filter((t): t is RhPendingTaskItem => t != null)
    .map((t) => ({ ...t, detail: detailDeLaTache(t.id, t.count, input.schedulesMonth) }));
}

/** Ce que compte une tâche, accordé au nombre, sans le nombre. */
export function detailDeLaTache(id: RhPendingTaskId, n: number, moisDesCalendriers?: number): string {
  switch (id) {
    case 'schedules':
      return `${accord(n, 'calendrier')} ${moisDesCalendriers ? `${duMois(moisDesCalendriers)} ` : ''}à compléter`;
    case 'leaves':
      return `${accord(n, "demande d'absence", "demandes d'absence")} à traiter`;
    case 'expenses':
      return `${accord(n, 'note de frais', 'notes de frais')} à traiter`;
    case 'rib':
      return `${accord(n, 'alerte RIB', 'alertes RIB')} à examiner`;
    case 'medical':
      return `${accord(n, 'visite médicale', 'visites médicales')} à planifier`;
    case 'residence':
      return `${accord(n, 'titre de séjour', 'titres de séjour')} à surveiller`;
    case 'contracts':
      return `${accord(n, 'échéance')} : fin de CDD ou de période d'essai`;
    case 'annualReviews':
      return `${accord(n, 'entretien planifié', 'entretiens planifiés')}`;
    case 'recruitment':
      return `${accord(n, 'candidature')} en cours`;
    case 'onboardingProfiles':
      return `${accord(n, 'fiche')} de nouveau salarié à compléter`;
    case 'pendingSignatures':
      return `${accord(n, 'signature')} en attente`;
    case 'rates':
      return `${accord(n, 'taux', 'taux')} de cotisation à mettre à jour`;
    case 'workMedals':
      return `${accord(n, 'médaille')} du travail à valider`;
    case 'modulation':
      return `${accord(n, 'alerte')} de modulation du temps`;
    case 'cet':
      return `${accord(n, 'demande')} de CET en attente`;
    default:
      return accord(n, 'action', 'actions') + ' en attente';
  }
}

/**
 * Le titre du tableau de bord après le nombre : une seule sorte de tâche se
 * nomme (« calendriers de novembre à compléter ») ; plusieurs se détaillent
 * (« dont 13 calendriers de novembre à compléter, 2 demandes d'absence à
 * traiter »).
 */
export function titreDesActions(
  items: readonly RhPendingTaskItem[],
  total: number,
): { apresLeNombre: string; detail: string | null } {
  if (items.length === 1 && items[0].count === total) {
    return {
      apresLeNombre: items[0].detail ?? detailDeLaTache(items[0].id, total),
      detail: null,
    };
  }
  const parties = items.map((t) => `${t.count} ${t.detail ?? detailDeLaTache(t.id, t.count)}`);
  return {
    apresLeNombre: `${accord(total, 'action', 'actions')} en attente`,
    detail: parties.length > 0 ? `dont ${parties.join(', ')}` : null,
  };
}

export function sumRhPendingActions(items: RhPendingTaskItem[]): number {
  return items.reduce((acc, item) => acc + item.count, 0);
}

/**
 * Mode paie : ne conserve que les alertes dont la destination reste
 * atteignable. Une alerte qui mène vers un écran retiré est incohérente, et une
 * alerte sur laquelle on ne peut pas agir est pire qu'une absence d'alerte.
 */
const DETAIL_ECHEANCES_ET_TITRES = (n: number) =>
  `${accord(n, 'échéance')} : fin de CDD, période d'essai ou titre de séjour`;

export function filterTasksToPayrollFocus(
  items: RhPendingTaskItem[],
): RhPendingTaskItem[] {
  // La tâche « Titres de séjour » mène à un écran retiré du mode paie : ses
  // titres expirés ou à renouveler passent dans « Échéances », dont le bandeau
  // les liste. Sinon un titre expiré n'allumait rien à l'accueil ([D6-6]).
  const titres = items
    .filter((item) => !isPayrollFocusAllowed(item.href))
    .reduce((acc, item) => acc + (item.titresAEcheance ?? 0), 0);
  const gardes = items.filter((item) => isPayrollFocusAllowed(item.href));
  if (titres <= 0) return gardes;
  const hint = "Fins de CDD, périodes d'essai, titres de séjour à renouveler ou expirés";
  const echeances = gardes.find((item) => item.id === 'contracts');
  if (echeances) {
    return gardes.map((item) =>
      item.id === 'contracts'
        ? { ...item, count: item.count + titres, hint, detail: DETAIL_ECHEANCES_ET_TITRES(item.count + titres) }
        : item,
    );
  }
  const position = items.findIndex((item) => item.titresAEcheance);
  const avant = items.slice(0, position).filter((item) => isPayrollFocusAllowed(item.href)).length;
  const tache: RhPendingTaskItem = {
    id: 'contracts',
    label: LIBELLE_TACHE_ECHEANCES,
    count: titres,
    href: '/employees?alert=deadlines',
    icon: UserPlus,
    hint,
    sidebarPath: '/employees',
    detail: DETAIL_ECHEANCES_ET_TITRES(titres),
  };
  return [...gardes.slice(0, avant), tache, ...gardes.slice(avant)];
}

/** Mappe les items vers les compteurs sidebar (par route). */
export function rhPendingTasksToSidebarCounts(
  items: RhPendingTaskItem[],
): Record<string, number> {
  const out: Record<string, number> = {};
  for (const item of items) {
    if (!item.sidebarPath) continue;
    out[item.sidebarPath] = (out[item.sidebarPath] ?? 0) + item.count;
  }
  return out;
}

/**
 * Lien « Calendrier » du menu : quand sa pastille rouge compte des calendriers,
 * le libellé nomme le mois compté (« Calendrier · novembre ») et l'infobulle
 * le dit en clair. Sans calendrier à saisir, le libellé reste tel quel.
 */
export function lienCalendrierDuMois(
  titre: string,
  count: number,
  mois?: number,
): { title: string; tooltip?: string } {
  if (count <= 0 || !mois || !nomDuMois(mois)) return { title: titre };
  return {
    title: `${titre} · ${nomDuMois(mois)}`,
    tooltip: `${count} calendrier${count > 1 ? 's' : ''} ${duMois(mois)} à saisir`,
  };
}
