import { useMemo, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { closeRttYearEnd, getRttYearEndOverview } from '@/api/leaveSettings';
import { useCompany } from '@/contexts/CompanyContext';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { useToast } from '@/hooks/use-toast';
import { getUserErrorMessage } from '@/lib/errorMessages';
import { queryKeys } from '@/lib/queryKeys';
import { AlertTriangle } from 'lucide-react';
import { pluriel } from '@/lib/pluriel';
import { anneeDeClotureRtt, anneeDesRttALire } from '../lib/clotureRtt';
import { nomAffiche, compareSalaries } from '@/lib/employeeName';

export function RttYearEndRhSection() {
  const { activeCompany } = useCompany();
  const companyId = activeCompany?.company_id ?? '';
  const year = anneeDesRttALire(new Date());
  const anneeFinie = new Date().getFullYear() > year;
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [selected, setSelected] = useState<Set<string>>(new Set());

  const { data, isLoading } = useQuery({
    queryKey: queryKeys.rttYearEndOverview(companyId, year),
    queryFn: () => getRttYearEndOverview(year),
    enabled: Boolean(companyId),
  });

  const closable = useMemo(
    () => (data?.employees ?? []).filter((e) => e.closure_required).sort(compareSalaries),
    [data],
  );

  const mutation = useMutation({
    mutationFn: (reporter: boolean) => closeRttYearEnd(year, Array.from(selected), reporter),
    onSuccess: (result, reporter) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.rttYearEndOverview(companyId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.leaveBalancesOverview(companyId) });
      setSelected(new Set());
      toast({
        title: 'Clôture RTT enregistrée',
        description: reporter
          ? `${pluriel(result.closed_count, 'salarié')} — ${result.total_days_carried} j reportés sur ${year + 1}`
          : `${pluriel(result.closed_count, 'salarié')} — ${result.total_days_forfeited} j perdus`,
      });
    },
    onError: (erreur) => {
      toast({
        title: 'Erreur lors de la clôture',
        description: getUserErrorMessage(erreur),
        variant: 'destructive',
      });
    },
  });

  const toggleAll = (checked: boolean) => {
    if (checked) {
      setSelected(new Set(closable.map((e) => e.employee_id)));
    } else {
      setSelected(new Set());
    }
  };

  const toggleOne = (id: string, checked: boolean) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  };

  if (anneeDeClotureRtt(data?.reminder_active, new Date()) === null) {
    return null;
  }

  if (!data?.reminder_active && closable.length === 0 && !isLoading) {
    return null;
  }

  return (
    <Card className="border-amber-200">
      <CardHeader>
        <CardTitle className="text-base">Clôture RTT — fin d&apos;année {year}</CardTitle>
        <CardDescription>
          {anneeFinie
            ? `RTT non posés au 31/12/${year} : reportez-les sur ${year + 1}, ou validez leur perte, selon votre accord. Sans choix, ils ne comptent plus en ${year + 1}.`
            : `RTT non posés au 31/12/${year}. Dès le 1er janvier, vous pourrez aussi les reporter sur ${year + 1}.`}
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        {data?.reminder_active ? (
          <Alert className="border-amber-200 bg-amber-50/80">
            <AlertTriangle className="h-4 w-4 text-amber-600" />
            <AlertTitle>Rappel fin d&apos;année</AlertTitle>
            <AlertDescription>
              {pluriel(closable.length, 'salarié')} {closable.length > 1 ? 'ont' : 'a'} encore des RTT à solder avant le 31/12.
            </AlertDescription>
          </Alert>
        ) : null}

        {isLoading ? (
          <p className="text-sm text-muted-foreground">Chargement…</p>
        ) : closable.length === 0 ? (
          <p className="text-sm text-muted-foreground">Aucun RTT restant à clôturer.</p>
        ) : (
          <>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="w-10">
                    <Checkbox
                      checked={
                        selected.size === closable.length && closable.length > 0
                      }
                      onCheckedChange={(v) => toggleAll(v === true)}
                    />
                  </TableHead>
                  <TableHead>Salarié</TableHead>
                  <TableHead className="text-right">RTT restants</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {closable.map((emp) => (
                  <TableRow key={emp.employee_id}>
                    <TableCell>
                      <Checkbox
                        checked={selected.has(emp.employee_id)}
                        onCheckedChange={(v) => toggleOne(emp.employee_id, v === true)}
                      />
                    </TableCell>
                    <TableCell>
                      {nomAffiche(emp)}
                      {emp.rtt_reporte ? (
                        <p className="text-xs text-amber-700">
                          {emp.rtt_reporte.toLocaleString('fr-FR')} j déjà reportés sur {year + 1} : le solde de{' '}
                          {year} a changé depuis. Cliquez sur « Reporter sur {year + 1} » pour le
                          mettre à jour, sans compter deux fois.
                        </p>
                      ) : null}
                    </TableCell>
                    <TableCell className="text-right">{emp.rtt_remaining.toFixed(1)} j</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            <div className="flex flex-wrap gap-2">
              {anneeFinie ? (
                <Button
                  disabled={selected.size === 0 || mutation.isPending}
                  onClick={() => mutation.mutate(true)}
                >
                  Reporter sur {year + 1}
                </Button>
              ) : null}
              <Button
                variant="destructive"
                disabled={selected.size === 0 || mutation.isPending}
                onClick={() => mutation.mutate(false)}
              >
                Valider la perte des RTT sélectionnés
              </Button>
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
