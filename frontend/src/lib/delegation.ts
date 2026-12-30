import type { DelegationCredit, DelegationSummary, ElectedMemberRole } from '@/api/cse';
import { ROLE_LABELS } from '@/lib/cseLabels';

/** « 2,5 h », « 10 h ». */
export function formatHeures(heures: number | null | undefined): string {
  return `${(heures ?? 0).toLocaleString('fr-FR', { maximumFractionDigits: 2 })} h`;
}

export function libelleRole(role: string | null | undefined): string {
  return ROLE_LABELS[role as ElectedMemberRole] ?? '';
}

const ROLES_TITULAIRES = ['titulaire', 'secretaire', 'tresorier'];

/** Les élus qui ont un crédit d'heures, donc qui peuvent en céder. */
export function estTitulaire(role: string | null | undefined): boolean {
  return ROLES_TITULAIRES.includes(role ?? '');
}

/** Part du disponible déjà prise, de 0 à 100. */
export function partPrise(ligne: Pick<DelegationSummary, 'available_hours' | 'consumed_hours'>): number {
  const disponible = ligne.available_hours ?? 0;
  if (disponible <= 0) return ligne.consumed_hours > 0 ? 100 : 0;
  return Math.min(100, (ligne.consumed_hours / disponible) * 100);
}

/** Ce que le compteur deviendra si la saisie est enregistrée. */
export function effetDeLaSaisie(
  credit: Pick<DelegationCredit, 'available_hours' | 'consumed_hours'>,
  heures: number,
  enPlusDuCredit: boolean,
): { reste: number; depassement: number } {
  const pris = credit.consumed_hours + (enPlusDuCredit ? 0 : heures);
  return {
    reste: Math.max(0, credit.available_hours - pris),
    depassement: Math.max(0, pris - credit.available_hours),
  };
}
