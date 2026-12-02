import { useMemo, useState, type ComponentProps } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { getAbsencesForEmployee, type AbsenceBalance, type AbsenceRequest } from '@/api/absences';
import { useEmployeeAbsenceBalancesQuery } from '@/hooks/queries/useEmployeeAbsenceBalancesQuery';
import type { AbsenceRequestModal } from '@/components/AbsenceRequestModal';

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

/**
 * Même règle que le serveur : la ligne « Récupération / modulation » des
 * soldes n'existe que si la société met des heures au compteur, ou si le
 * salarié en a déjà (une société qui paie ses heures sup n'en a pas).
 */
export function aUnCompteurDeRecuperation(soldes: readonly AbsenceBalance[] | undefined): boolean {
  return (soldes ?? []).some((b) => b.type === LIGNE_SOLDE_RECUPERATION);
}

/**
 * Jours du mois pris en récupération pour une journée entière (demande
 * validée) : une récupération en heures laisse la journée travaillée.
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
        a.status === 'validated' &&
        !(a.heures_par_jour && Object.keys(a.heures_par_jour).length > 0),
    )
    .flatMap((a) => a.selected_days ?? [])
    .map((d) => String(d).slice(0, 10))
    .filter((iso) => iso.startsWith(prefixe))
    .map((iso) => Number(iso.slice(8, 10)));
}

export interface EtatDeLaRecuperation {
  /** L'option est montrée (société avec compteur, salarié hors forfait jours). */
  proposee: boolean;
  /** Montrée mais grisée : la raison, à afficher. `null` quand elle est ouverte. */
  indisponible: string | null;
}

/**
 * Garde de la fiche salarié : pas de compteur, ou salarié au forfait jours
 * (pas d'heures, donc pas de compteur) : l'option n'existe pas. Calendrier non
 * enregistré : elle reste visible, grisée, avec sa raison.
 */
export function etatDeLaRecuperation({
  compteur,
  isForfaitJour,
  calendrierNonEnregistre = false,
  calendrierIllisible = false,
}: {
  compteur: boolean;
  isForfaitJour: boolean;
  calendrierNonEnregistre?: boolean;
  calendrierIllisible?: boolean;
}): EtatDeLaRecuperation {
  if (!compteur || isForfaitJour) return { proposee: false, indisponible: null };
  if (calendrierIllisible) return { proposee: true, indisponible: RAISON_RECUP_CALENDRIER_ILLISIBLE };
  if (calendrierNonEnregistre) {
    return { proposee: true, indisponible: RAISON_RECUP_CALENDRIER_NON_ENREGISTRE };
  }
  return { proposee: true, indisponible: null };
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
>;

/** Récupération en cours de pose : le salarié et les jours pré-remplis de la fenêtre. */
export interface PoseDeRecuperation {
  employeeId: string;
  jours: Date[];
}

/**
 * Pose demandée depuis le calendrier : refusée (`null`) quand l'option n'est
 * pas proposée ou qu'elle est grisée, comme le bouton.
 */
export function poseDeRecuperation({
  employeeId,
  etat,
  annee,
  mois,
  jours,
}: {
  employeeId: string | undefined;
  etat: EtatDeLaRecuperation;
  annee: number;
  mois: number;
  jours: readonly number[];
}): PoseDeRecuperation | null {
  if (!employeeId || !etat.proposee || etat.indisponible) return null;
  return { employeeId, jours: jours.map((j) => new Date(annee, mois - 1, j)) };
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
  const { data: soldes } = useEmployeeAbsenceBalancesQuery(employeeId || undefined);
  const { data: absences } = useQuery({
    queryKey: cleAbsencesDuCalendrier(employeeId),
    queryFn: async () => {
      const res = await getAbsencesForEmployee(employeeId!);
      return res.data;
    },
    enabled: Boolean(employeeId),
    staleTime: 60_000,
  });

  const etat = etatDeLaRecuperation({
    compteur: Boolean(employeeId) && aUnCompteurDeRecuperation(soldes),
    isForfaitJour,
    calendrierNonEnregistre,
    calendrierIllisible,
  });
  const joursRecup = useMemo(
    () => joursDeRecuperationDuMois(absences, annee, mois),
    [absences, annee, mois],
  );

  // Le salarié est gardé avec la pose : la vue Planning ferme la saisie du
  // jour (et change de salarié lu) pendant que la fenêtre reste ouverte.
  const [pose, setPose] = useState<PoseDeRecuperation | null>(null);

  const poser = (jours: number[]) => {
    const demandee = poseDeRecuperation({ employeeId, etat, annee, mois, jours });
    if (demandee) setPose(demandee);
  };

  const modale = propsModaleRecuperation(pose, {
    onClose: () => setPose(null),
    onSuccess: () => {
      const salarie = pose?.employeeId;
      setPose(null);
      void queryClient.invalidateQueries({ queryKey: cleAbsencesDuCalendrier(salarie) });
      void queryClient.invalidateQueries({ queryKey: ['absences'] });
      onPosee?.();
    },
  });

  const { proposee, indisponible } = etat;
  return { proposee, indisponible, joursRecup, poser, modale };
}
