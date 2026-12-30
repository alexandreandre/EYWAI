import { Clock } from 'lucide-react';
import type { DelegationCredit } from '@/api/cse';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Progress } from '@/components/ui/progress';
import { formatHeures, partPrise } from '@/lib/delegation';
import { formatMonthYearLabel } from '@/lib/employeeCseUtils';
import { cn } from '@/lib/utils';

interface EmployeeCseDelegationBannerProps {
  credit: DelegationCredit | undefined;
  onSaisirHeure: () => void;
  compact?: boolean;
}

export function EmployeeCseDelegationBanner({
  credit,
  onSaisirHeure,
  compact = false,
}: EmployeeCseDelegationBannerProps) {
  const depasse = credit?.is_over_limit === true;
  const presque = credit?.is_near_limit === true && !depasse;

  return (
    <Card
      className={cn(
        'border-blue-200/80 bg-blue-50/80 dark:border-blue-900/50 dark:bg-blue-950/20',
        compact && 'shadow-none'
      )}
    >
      <CardHeader className={cn(compact && 'pb-2')}>
        <CardTitle className="flex items-center gap-2 text-base">
          <Clock className="h-5 w-5 text-blue-600 dark:text-blue-400" />
          Mes heures de délégation : {formatMonthYearLabel(new Date())}
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {credit && (
          <>
            <div className="space-y-2">
              <p
                className={cn(
                  'text-2xl font-bold',
                  depasse && 'text-destructive',
                  presque && 'text-amber-600'
                )}
              >
                {depasse
                  ? `Dépassé de ${formatHeures(credit.overrun_hours)}`
                  : `Il reste ${formatHeures(credit.remaining_hours)}`}
              </p>
              <Progress
                value={partPrise(credit)}
                className={cn(
                  'h-2',
                  depasse && '[&>div]:bg-destructive',
                  presque && '[&>div]:bg-amber-500'
                )}
              />
              <p className="text-sm text-muted-foreground">
                {formatHeures(credit.consumed_hours)} prises sur{' '}
                {formatHeures(credit.available_hours)} disponibles
                {(credit.exceptional_hours ?? 0) > 0 &&
                  `, et ${formatHeures(credit.exceptional_hours)} en plus du crédit`}
              </p>
            </div>

            <dl className="grid grid-cols-2 gap-3 text-center sm:grid-cols-4 sm:gap-4">
              {[
                ['Crédit du mois', credit.credit_base],
                ['Report', credit.reported_available],
                ['Reçu', credit.transfers_in],
                ['Donné', credit.transfers_out],
              ].map(([nom, valeur]) => (
                <div key={nom}>
                  <dt className="text-xs text-muted-foreground">{nom}</dt>
                  <dd className="text-lg font-bold">{formatHeures(valeur as number)}</dd>
                </div>
              ))}
            </dl>

            {depasse &&
              credit.warnings.map((phrase) => (
                <p
                  key={phrase}
                  className="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100"
                >
                  {phrase}
                </p>
              ))}
          </>
        )}

        <Button onClick={onSaisirHeure} className="w-full sm:w-auto">
          Saisir des heures
        </Button>
      </CardContent>
    </Card>
  );
}
