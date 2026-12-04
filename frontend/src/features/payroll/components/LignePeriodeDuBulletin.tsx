import { formatFr } from '@/features/payroll/lib/fenetreVariables';
import { usePeriodeVariables } from '@/features/payroll/hooks/usePeriodeVariables';
import { monthYearLabel } from '@/features/payroll/utils/payrollMonth';
import { useReglageActivitePartielle } from '@/hooks/useActivitePartielleActive';

/**
 * Une ligne discrète au-dessus du calendrier d'un salarié : les jours que le
 * bulletin du mois retient (absences non rémunérées, heures sup), forfait
 * jours compris (Lyon, 17/11/2026 : on ne voyait pas que le bulletin d'octobre
 * lit la fin de septembre). Même source que « Période des variables ».
 * L'activité partielle, elle, est payée au mois civil, jusqu'à la sortie (lot
 * A1, 02/12/2026), sauf si la société a réglé la période des variables
 * (AP-PERIODE, 04/12) : dit seulement si la société l'a activée.
 */
export function LignePeriodeDuBulletin({ year, month }: { year: number; month: number }) {
  const { data: fenetre } = usePeriodeVariables(year, month);
  const { active: activitePartielle, periodeBulletin } = useReglageActivitePartielle();
  if (!fenetre?.debut || !fenetre?.fin) return null;
  return (
    <p className="text-xs text-muted-foreground" data-testid="periode-du-bulletin">
      Bulletin de {monthYearLabel(month, year).toLowerCase()} : jours du {formatFr(fenetre.debut).slice(0, 5)} au{' '}
      {formatFr(fenetre.fin).slice(0, 5)} (absences non rémunérées, heures sup).
      {activitePartielle &&
        (periodeBulletin === 'periode_des_variables'
          ? ' Activité partielle : les mêmes jours, jusqu’à la sortie.'
          : ' Activité partielle : le mois civil, jusqu’à la sortie.')}
    </p>
  );
}
