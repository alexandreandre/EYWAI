import { useMemo, useState, type ComponentProps } from 'react';
import { invaliderApresAbsence } from '@/lib/invalidationsAbsences';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { getAbsencesForEmployee, type AbsenceBalance, type AbsenceRequest } from '@/api/absences';
import { useEmployeeAbsenceBalancesQuery } from '@/hooks/queries/useEmployeeAbsenceBalancesQuery';
import type { AbsenceRequestModal } from '@/components/AbsenceRequestModal';
import { accord, pluriel } from '@/lib/pluriel';

/**
 * « Récupération (compteur) » posée depuis un calendrier (retour d'Elsa du
 * 16/11, puis de l'équipe RH le 02/12) : la fiche salarié, le tiroir du
 * calendrier commun et la saisie d'un jour de la vue Planning partagent la
 * même pose et la même garde.
 *
 * La récupération passe par une demande validée, qui retire les heures du
 * compteur ; le jour est ensuite projeté au planning comme un congé, et la
 * case dit « Récupération ».
 */

/** Ligne des soldes qui porte le compteur de récupération. */
export const LIGNE_SOLDE_RECUPERATION = 'Récupération / modulation';

/** Raison affichée quand le calendrier du mois a des changements non enregistrés. */
export const RAISON_RECUP_CALENDRIER_NON_ENREGISTRE =
  'Enregistrez d’abord le calendrier : la pose de la récupération le recharge.';

/** Raison affichée quand le calendrier du salarié n'a pas pu être enregistré ou relu (vue Planning). */
export const RAISON_RECUP_CALENDRIER_ILLISIBLE =
  'Calendrier de ce salarié non enregistré : rechargez la page, puis réessayez.';

/** Raison affichée sur un jour déjà pris en récupération. */
export const RAISON_RECUP_DEJA_POSEE = 'Récupération déjà posée ce jour.';

/** Raison affichée quand tous les jours sélectionnés sont déjà pris en récupération. */
export const RAISON_RECUP_DEJA_POSEE_CES_JOURS = 'Récupération déjà posée ces jours-là.';

/**
 * Raison affichée tant que les absences du salarié ne sont pas lues : sans
 * elles, un jour déjà pris en récupération ne se reconnaît pas (le serveur
 * accepte une seconde récupération sur le même jour, décomptée deux fois).
 */
export const RAISON_RECUP_CHARGEMENT_ABSENCES = 'Chargement des absences…';

/** Raison affichée quand la lecture des absences du salarié a échoué. */
export const RAISON_RECUP_ABSENCES_ILLISIBLES =
  'Absences du salarié illisibles : rechargez la page, puis réessayez.';

/** Raison affichée quand la lecture des soldes a échoué : on ne sait pas s'il y a un compteur. */
export const RAISON_RECUP_SOLDES_ILLISIBLES =
  'Compteur de récupération illisible : rechargez la page, puis réessayez.';

/**
 * Même règle que le serveur : la ligne « Récupération / modulation » des
 * soldes n'existe que si la société met des heures au compteur, ou si le
 * salarié en a déjà (une société qui paie ses heures sup n'en a pas).
 */
export function aUnCompteurDeRecuperation(soldes: readonly AbsenceBalance[] | undefined): boolean {
  return (soldes ?? []).some((b) => b.type === LIGNE_SOLDE_RECUPERATION);
}

/**
 * Jours du mois pris en récupération pour une journée entière (demande en
 * attente ou validée) : un jour en heures laisse le reste de la journée.
 * Même règle que le serveur (`_refus_recuperation_deja_posee`).
 */
export function joursDeRecuperationDuMois(
  absences: readonly AbsenceRequest[] | undefined,
  annee: number,
  mois: number,
): number[] {
  const prefixe = `${annee}-${String(mois).padStart(2, '0')}-`;
  return (absences ?? [])
    .filter(
      (a) =>
        a.type === 'recuperation_modulation' &&
        (a.status === 'validated' || a.status === 'pending'),
    )
    .flatMap((a) => {
      const enHeures = new Set(Object.keys(a.heures_par_jour ?? {}).map((k) => String(k).slice(0, 10)));
      return (a.selected_days ?? [])
        .map((d) => String(d).slice(0, 10))
        .filter((iso) => !enHeures.has(iso));
    })
    .filter((iso) => iso.startsWith(prefixe))
    .map((iso) => Number(iso.slice(8, 10)));
}

/**
 * Heures de récupération validées du mois, par jour (« 1 h en fin de journée ») :
 * la journée reste travaillée au calendrier, la case le dit quand même.
 */
export function heuresDeRecuperationDuMois(
  absences: readonly AbsenceRequest[] | undefined,
  annee: number,
  mois: number,
): Record<number, number> {
  const prefixe = `${annee}-${String(mois).padStart(2, '0')}-`;
  const heures: Record<number, number> = {};
  for (const a of absences ?? []) {
    if (a.type !== 'recuperation_modulation' || a.status !== 'validated') continue;
    for (const [cle, h] of Object.entries(a.heures_par_jour ?? {})) {
      if (!cle.startsWith(prefixe)) continue;
      const jour = Number(cle.slice(8, 10));
      heures[jour] = (heures[jour] ?? 0) + Number(h);
    }
  }
  return heures;
}

export interface EtatDeLaRecuperation {
  /** L'option est montrée (société avec compteur, salarié hors forfait jours). */
  proposee: boolean;
  /** Montrée mais grisée : la raison, à afficher. `null` quand elle est ouverte. */
  indisponible: string | null;
}

/** Lecture des absences du salarié : sans elles, les jours déjà pris ne se voient pas. */
export type LectureDesAbsences = 'lues' | 'chargement' | 'illisibles';

/**
 * Garde de la fiche salarié : pas de compteur, ou salarié au forfait jours
 * (pas d'heures, donc pas de compteur) : l'option n'existe pas. Soldes
 * illisibles : elle reste, grisée, avec la raison (jamais en silence).
 * Calendrier non enregistré, absences pas encore lues ou illisibles : elle
 * reste visible, grisée, avec sa raison.
 */
export function etatDeLaRecuperation({
  compteur,
  soldesIllisibles = false,
  isForfaitJour,
  calendrierNonEnregistre = false,
  calendrierIllisible = false,
  absences = 'lues',
}: {
  compteur: boolean;
  soldesIllisibles?: boolean;
  isForfaitJour: boolean;
  calendrierNonEnregistre?: boolean;
  calendrierIllisible?: boolean;
  absences?: LectureDesAbsences;
}): EtatDeLaRecuperation {
  if (isForfaitJour) return { proposee: false, indisponible: null };
  if (!compteur) {
    return soldesIllisibles
      ? { proposee: true, indisponible: RAISON_RECUP_SOLDES_ILLISIBLES }
      : { proposee: false, indisponible: null };
  }
  if (calendrierIllisible) return { proposee: true, indisponible: RAISON_RECUP_CALENDRIER_ILLISIBLE };
  if (calendrierNonEnregistre) {
    return { proposee: true, indisponible: RAISON_RECUP_CALENDRIER_NON_ENREGISTRE };
  }
  if (absences === 'illisibles') return { proposee: true, indisponible: RAISON_RECUP_ABSENCES_ILLISIBLES };
  if (absences === 'chargement') return { proposee: true, indisponible: RAISON_RECUP_CHARGEMENT_ABSENCES };
  return { proposee: true, indisponible: null };
}

/**
 * Raison de griser la pose de ces jours : celle de l'option, ou des jours
 * tous déjà pris en récupération. Une sélection vide ouvre la fenêtre vide.
 */
export function raisonPourCesJours(
  etat: EtatDeLaRecuperation,
  jours: readonly number[],
  joursDejaPris: readonly number[],
): string | null {
  if (etat.indisponible) return etat.indisponible;
  if (jours.length > 0 && jours.every((j) => joursDejaPris.includes(j))) {
    return new Set(jours).size > 1 ? RAISON_RECUP_DEJA_POSEE_CES_JOURS : RAISON_RECUP_DEJA_POSEE;
  }
  return null;
}

/** Clé partagée avec la fiche salarié (tuiles, vue année) : React Query dédoublonne. */
export const cleAbsencesDuCalendrier = (employeeId: string | undefined) =>
  ['employee-absences-calendar', employeeId] as const;

export type PropsModaleRecuperation = Pick<
  ComponentProps<typeof AbsenceRequestModal>,
  | 'isOpen'
  | 'onClose'
  | 'onSuccess'
  | 'showEmployeeSelector'
  | 'mode'
  | 'salarieInitial'
  | 'typeInitial'
  | 'joursInitiaux'
  | 'remarqueJoursInitiaux'
>;

/** Récupération en cours de pose : le salarié et les jours pré-remplis de la fenêtre. */
export interface PoseDeRecuperation {
  employeeId: string;
  jours: Date[];
  /** Jours sélectionnés retirés parce que déjà pris en récupération. */
  retires: number[];
  /** Mois des jours, pour les nommer. */
  mois: number;
}

/**
 * Pose demandée depuis le calendrier : les jours déjà pris en récupération
 * sont retirés (le serveur ne refuse pas une seconde récupération le même
 * jour). Refusée (`null`) quand l'option n'est pas proposée, qu'elle est
 * grisée, ou que tous les jours sont déjà pris, comme le bouton.
 */
export function poseDeRecuperation({
  employeeId,
  etat,
  annee,
  mois,
  jours,
  joursDejaPris = [],
}: {
  employeeId: string | undefined;
  etat: EtatDeLaRecuperation;
  annee: number;
  mois: number;
  jours: readonly number[];
  joursDejaPris?: readonly number[];
}): PoseDeRecuperation | null {
  if (!employeeId || !etat.proposee || raisonPourCesJours(etat, jours, joursDejaPris)) return null;
  const uniques = [...new Set(jours)].sort((a, b) => a - b);
  const retires = uniques.filter((j) => joursDejaPris.includes(j));
  const gardes = uniques.filter((j) => !joursDejaPris.includes(j));
  return {
    employeeId,
    jours: gardes.map((j) => new Date(annee, mois - 1, j)),
    retires,
    mois,
  };
}

/** « 1 jour déjà en récupération retiré de la sélection (05/11). » ; `null` sans retrait. */
export function phraseJoursRetires(retires: readonly number[], mois: number): string | null {
  if (retires.length === 0) return null;
  const mm = String(mois).padStart(2, '0');
  const dates = retires.map((j) => `${String(j).padStart(2, '0')}/${mm}`);
  const liste = dates.length > 1 ? `${dates.slice(0, -1).join(', ')} et ${dates[dates.length - 1]}` : dates[0];
  const n = retires.length;
  return `${pluriel(n, 'jour')} déjà en récupération ${accord(n, 'retiré')} de la sélection (${liste}).`;
}

/** La fenêtre de pose : un congé RH « Récupération / modulation », salarié et jours remplis. */
export function propsModaleRecuperation(
  pose: PoseDeRecuperation | null,
  { onClose, onSuccess }: { onClose: () => void; onSuccess: () => void },
): PropsModaleRecuperation {
  return {
    isOpen: pose !== null,
    onClose,
    onSuccess,
    showEmployeeSelector: true,
    mode: 'rh_leave',
    salarieInitial: pose?.employeeId,
    typeInitial: 'recuperation_modulation',
    joursInitiaux: pose?.jours ?? [],
    remarqueJoursInitiaux: pose ? phraseJoursRetires(pose.retires, pose.mois) : null,
  };
}

interface Options {
  /** Salarié dont on lit le compteur ; vide : rien n'est proposé. */
  employeeId: string | undefined;
  annee: number;
  mois: number;
  isForfaitJour: boolean;
  /** Changements du calendrier pas encore enregistrés (fiche, tiroir). */
  calendrierNonEnregistre?: boolean;
  /** Calendrier du salarié non enregistré ou illisible (vue Planning). */
  calendrierIllisible?: boolean;
  /** La récupération est posée : recharger le calendrier. */
  onPosee?: () => void;
}

export function useRecuperationAuCalendrier({
  employeeId,
  annee,
  mois,
  isForfaitJour,
  calendrierNonEnregistre = false,
  calendrierIllisible = false,
  onPosee,
}: Options) {
  const queryClient = useQueryClient();
  const soldesQuery = useEmployeeAbsenceBalancesQuery(employeeId || undefined);
  const absencesQuery = useQuery({
    queryKey: cleAbsencesDuCalendrier(employeeId),
    queryFn: async () => {
      const res = await getAbsencesForEmployee(employeeId!);
      return res.data;
    },
    enabled: Boolean(employeeId),
    staleTime: 60_000,
  });
  const absences = absencesQuery.data;
  // Une relecture en échec garde l'ancienne liste, peut-être sans la
  // dernière récupération posée : grisée aussi.
  const lectureAbsences: LectureDesAbsences = absencesQuery.isError
    ? 'illisibles'
    : absences === undefined
      ? 'chargement'
      : 'lues';

  const etat = etatDeLaRecuperation({
    compteur: Boolean(employeeId) && aUnCompteurDeRecuperation(soldesQuery.data),
    soldesIllisibles: Boolean(employeeId) && soldesQuery.isError && soldesQuery.data === undefined,
    isForfaitJour,
    calendrierNonEnregistre,
    calendrierIllisible,
    absences: lectureAbsences,
  });
  const joursRecup = useMemo(
    () => joursDeRecuperationDuMois(absences, annee, mois),
    [absences, annee, mois],
  );

  const heuresRecup = useMemo(
    () => heuresDeRecuperationDuMois(absences, annee, mois),
    [absences, annee, mois],
  );

  // Le salarié est gardé avec la pose : la vue Planning ferme la saisie du
  // jour (et change de salarié lu) pendant que la fenêtre reste ouverte.
  const [pose, setPose] = useState<PoseDeRecuperation | null>(null);

  const poser = (jours: number[]) => {
    const demandee = poseDeRecuperation({ employeeId, etat, annee, mois, jours, joursDejaPris: joursRecup });
    if (demandee) setPose(demandee);
  };
  /** Raison de griser le bouton pour ces jours (sélection du calendrier, jour ouvert). */
  const indisponiblePour = (jours: readonly number[]) => raisonPourCesJours(etat, jours, joursRecup);

  const modale = propsModaleRecuperation(pose, {
    onClose: () => setPose(null),
    onSuccess: () => {
      const salarie = pose?.employeeId;
      setPose(null);
      void queryClient.invalidateQueries({ queryKey: cleAbsencesDuCalendrier(salarie) });
      void invaliderApresAbsence(queryClient);
      onPosee?.();
    },
  });

  const { proposee, indisponible } = etat;
  return { proposee, indisponible, indisponiblePour, joursRecup, heuresRecup, poser, modale };
}
