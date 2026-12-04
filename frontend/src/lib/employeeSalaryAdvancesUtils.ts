import { CheckCircle, CircleX, Clock, CreditCard } from 'lucide-react';
import type { AdvanceType, SalaryAdvance, SalaryAdvanceStatus } from '@/api/saisiesAvances';
import type { AdvanceAvailableAmount } from '@/api/saisiesAvances';
import { deDevant } from '@/features/payroll/utils/elision';

export const ADVANCE_TYPE_LABELS: Record<AdvanceType, string> = {
  avance_salaire: 'Avance sur salaire',
  acompte_salaire: 'Acompte sur salaire',
  acompte_prime: 'Acompte sur prime',
};

export const ADVANCE_TYPE_DESCRIPTIONS: Record<AdvanceType, string> = {
  avance_salaire:
    'Versement avant que le travail soit effectué. L’employeur peut refuser (sauf accord).',
  acompte_salaire:
    'Versement du salaire déjà gagné. C’est un droit pour le salarié mensualisé.',
  acompte_prime:
    'Versement anticipé d’une prime. Soldé au calcul définitif de la prime.',
};

export function getAdvanceTypeLabel(
  advanceType?: AdvanceType,
  primeLabel?: string
): string {
  const type = advanceType ?? 'avance_salaire';
  const base = ADVANCE_TYPE_LABELS[type] ?? 'Avance';
  if (type === 'acompte_prime' && primeLabel) {
    return `${base} (${primeLabel})`;
  }
  return base;
}

export function formatAccountingAccount(account?: string): string | null {
  if (!account) return null;
  return `Compte ${account}`;
}

export const STATUS_LABELS: Record<SalaryAdvanceStatus, string> = {
  pending: 'En attente',
  approved: 'À verser',
  // Sans l'avance sous les yeux, on ne sait pas laquelle des deux : voir
  // `libelleStatutAvance`.
  rejected: 'Annulée ou refusée',
  paid: 'Versée',
};

/** Début du motif de toute avance annulée par la RH (« Annuler l'avance »). */
export const PREFIXE_MOTIF_ANNULATION = 'Annulée par la RH';

/** « rejected » couvre deux gestes : la RH annule une avance (motif qui commence
 * par « Annulée par la RH », ou avance déjà accordée), ou refuse une demande. */
export function estAnnuleeParLaRh(
  advance: Pick<SalaryAdvance, 'status' | 'approved_at' | 'approved_amount' | 'rejection_reason'>
): boolean {
  if (advance.status !== 'rejected') return false;
  return Boolean(
    advance.approved_at ||
      advance.approved_amount != null ||
      (advance.rejection_reason ?? '').startsWith(PREFIXE_MOTIF_ANNULATION)
  );
}

/** Le libellé du statut d'une avance : « Annulée » ou « Refusée » pour « rejected ». */
export function libelleStatutAvance(
  advance: Pick<SalaryAdvance, 'status' | 'approved_at' | 'approved_amount' | 'rejection_reason'>
): string {
  if (advance.status === 'rejected') return estAnnuleeParLaRh(advance) ? 'Annulée' : 'Refusée';
  return STATUS_LABELS[advance.status] ?? advance.status;
}

export type SalaryAdvanceStatusFilter = SalaryAdvanceStatus | 'all';

export const VALID_STATUS_FILTERS = new Set<SalaryAdvanceStatusFilter>([
  'all',
  'pending',
  'approved',
  'paid',
  'rejected',
]);

export function filterAdvancesByStatus(
  advances: SalaryAdvance[],
  filter: SalaryAdvanceStatusFilter
): SalaryAdvance[] {
  if (filter === 'all') return advances;
  return advances.filter((a) => a.status === filter);
}

export function hasApprovedAmountDiff(advance: SalaryAdvance): boolean {
  if (advance.approved_amount == null) return false;
  return Number(advance.approved_amount) !== Number(advance.requested_amount);
}

export function showRemainingRepayment(advance: SalaryAdvance): boolean {
  if (advance.status !== 'paid' && advance.status !== 'approved') return false;
  return Number(advance.remaining_amount || 0) > 0;
}

export function formatAdvanceDate(iso: string): string {
  return new Date(iso).toLocaleDateString('fr-FR');
}

export function formatAdvanceDateTime(iso: string): string {
  return new Date(iso).toLocaleString('fr-FR');
}

export type StatusBadgeConfig = {
  variant: 'secondary' | 'success' | 'destructive' | 'warning' | 'default';
  icon: typeof Clock;
  label: string;
};

export function getStatusBadgeConfig(
  status: SalaryAdvanceStatus,
  advance?: Pick<SalaryAdvance, 'status' | 'approved_at' | 'approved_amount' | 'rejection_reason'>
): StatusBadgeConfig {
  switch (status) {
    case 'paid':
      return { variant: 'success', icon: CheckCircle, label: STATUS_LABELS.paid };
    case 'pending':
      return { variant: 'secondary', icon: Clock, label: STATUS_LABELS.pending };
    case 'approved':
      return { variant: 'warning', icon: CreditCard, label: STATUS_LABELS.approved };
    case 'rejected':
      return {
        variant: 'destructive',
        icon: CircleX,
        label: advance ? libelleStatutAvance(advance) : STATUS_LABELS.rejected,
      };
    default:
      return { variant: 'default', icon: Clock, label: status };
  }
}

export function formatAdvanceNetRatio(data: AdvanceAvailableAmount): string {
  const ratio = Number(data.max_advance_net_ratio || 0.5);
  return `${Math.round(ratio * 100)} %`;
}

export function formatReferencePayslipMonth(
  year?: number | null,
  month?: number | null
): string | null {
  if (!year || !month) return null;
  return new Date(year, month - 1, 1).toLocaleDateString('fr-FR', {
    month: 'long',
    year: 'numeric',
  });
}

/** Ligne courte : plafond selon la nature de la demande. */
export function formatAdvancePlafondSummary(data: AdvanceAvailableAmount): string {
  const advanceType = data.advance_type ?? 'avance_salaire';
  const ratio = formatAdvanceNetRatio(data);
  const monthLabel = formatReferencePayslipMonth(
    data.reference_payslip_year,
    data.reference_payslip_month
  );

  if (advanceType === 'acompte_salaire' && data.mois_complet) {
    return monthLabel
      ? `Mois passé : tout le salaire du mois est gagné (net de référence : ${monthLabel})`
      : 'Mois passé : tout le salaire du mois est gagné (net de référence)';
  }

  if (advanceType === 'acompte_salaire') {
    const days = Number(data.days_worked || 0);
    const base = monthLabel
      ? `Salaire gagné au ${days}e jour (${monthLabel})`
      : `Salaire gagné (${days} jours travaillés)`;
    return `${base} — plafond ${ratio} du net`;
  }

  if (advanceType === 'avance_salaire') {
    if (monthLabel) {
      return `${ratio} du net ${deDevant(monthLabel)}`;
    }
    return data.reference_depuis_fiche
      ? `${ratio} du salaire brut de la fiche (aucun bulletin encore)`
      : `${ratio} du salaire net de référence`;
  }

  return 'Montant libre (pas de plafond automatique)';
}
