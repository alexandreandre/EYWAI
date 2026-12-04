import { useEffect, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useLocation } from 'react-router-dom';
import { AlertCircle, CalendarDays, Loader2, Palmtree, Pencil } from 'lucide-react';
import {
  updateEmployeeLeaveSolde,
  type CpRecalageResponse,
} from '@/api/leaveSettings';
import { getModulationSettings } from '@/api/modulation';
import { useCompany } from '@/contexts/CompanyContext';
import {
  LIEN_REGLAGE_COMPTEUR,
  phraseCompteurCoupe,
} from '@/features/company/lib/compteurRecuperation';
import { useEmployeeAbsenceBalancesQuery } from '@/hooks/queries/useEmployeeAbsenceBalancesQuery';
import { EvenementFamilialBalanceDialog } from '@/components/dashboard/EvenementFamilialBalanceDialog';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { Chargement } from '@/components/Chargement';
import { phraseDateDesSoldes } from '@/features/employee-detail/utils/dateDesSoldes';
import { dateDuJourAParis } from '@/features/payroll/utils/remiseALaValidation';
import { useToast } from '@/hooks/use-toast';
import { companyQueryKey, queryKeys } from '@/lib/queryKeys';
import {
  balanceUsesHours,
  formatBalanceRemaining,
  formatQuantiteFr,
  getRhLeaveBalanceShortLabel,
  isRhLeaveBalanceVisible,
} from '@/lib/employeeAbsencesUtils';
import { cn } from '@/lib/utils';

import { compteurAjustable } from './compteursAjustables';
import { RecalageCpDialog } from './RecalageCpDialog';
import { estLigneCp, messageRecalageCp } from './recalageCp';

const EVENEMENT_FAMILIAL_TYPE = 'Événement familial';

/** Compteurs dont le solde AFFICHÉ est ajustable par la RH (converti en
 * écart d'ouverture côté serveur, même mécanique que la reprise). */

interface EmployeeDetailLeaveBalancesTabProps {
  employeeId: string;
  hireDate?: string | null;
}

function formatAmount(value: number | string | undefined, unit: string): string {
  if (value === undefined || value === 'N/A') return '—';
  if (value === 'selon événement') return 'Selon événement';
  if (typeof value === 'number') return formatQuantiteFr(value, unit as 'j' | 'h');
  return String(value);
}

function formatSoldeDraft(value: number | null): string {
  // Au centième : un compteur en heures (7,75 h) ne s'arrondit pas en silence.
  return value == null ? '' : String(Math.round(value * 100) / 100);
}

export function EmployeeDetailLeaveBalancesTab({
  employeeId,
  hireDate,
}: EmployeeDetailLeaveBalancesTabProps) {
  const location = useLocation();
  const { activeCompany } = useCompany();
  const companyId = activeCompany?.company_id;
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const balancesQuery = useEmployeeAbsenceBalancesQuery(employeeId);
  const visibleBalances =
    balancesQuery.data?.filter(isRhLeaveBalanceVisible) ?? [];
  const currentYear = new Date().getFullYear();
  // Compteur de récupération coupé : la ligne manque, on dit où l'allumer.
  const modulationQuery = useQuery({
    queryKey: queryKeys.modulationSettings(companyId ?? ''),
    queryFn: getModulationSettings,
    enabled: Boolean(companyId),
  });
  const phraseCompteur = phraseCompteurCoupe(modulationQuery.data);

  // Dialogue générique « Ajuster le solde » (RTT, JTC, repos compensateur) ; les CP ont le leur.
  const [adjustType, setAdjustType] = useState<string | null>(null);
  const [recalageCpOpen, setRecalageCpOpen] = useState(false);
  const [adjustSolde, setAdjustSolde] = useState('');
  const [adjustNote, setAdjustNote] = useState('');

  const adjustBalance = adjustType
    ? visibleBalances.find((balance) => balance.type === adjustType)
    : undefined;
  const ajustement = adjustType ? compteurAjustable(adjustType) : undefined;
  const adjustCompteur = ajustement?.compteur;
  const adjustUnite = ajustement?.unite ?? 'j';

  useEffect(() => {
    if (!adjustType) return;
    const current = visibleBalances.find((balance) => balance.type === adjustType);
    setAdjustSolde(
      formatSoldeDraft(
        typeof current?.remaining === 'number' ? current.remaining : null,
      ),
    );
    setAdjustNote('');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [adjustType, currentYear]);

  const rafraichirSoldes = () => {
    void queryClient.invalidateQueries({
      queryKey: queryKeys.employeeAbsenceBalances(companyId, employeeId),
    });
    void queryClient.invalidateQueries({
      queryKey: companyQueryKey(companyId, 'leave-balances-overview'),
    });
  };

  const handleCpRecales = (reponse: CpRecalageResponse) => {
    setRecalageCpOpen(false);
    rafraichirSoldes();
    toast({ title: 'Congés payés recalés', description: messageRecalageCp(reponse) });
  };

  const adjustMutation = useMutation({
    mutationFn: () => {
      const parsed = Number.parseFloat(adjustSolde.replace(',', '.'));
      if (!adjustCompteur) throw new Error('Compteur non ajustable.');
      // Toujours l'année civile courante : écrire une autre année écraserait
      // silencieusement une reprise historique (les bulletins passés relisent
      // l'ajustement de LEUR année).
      return updateEmployeeLeaveSolde(employeeId, currentYear, {
        compteur: adjustCompteur,
        solde_cible: parsed,
        note: adjustNote.trim() || null,
      });
    },
    onSuccess: () => {
      setAdjustType(null);
      rafraichirSoldes();
      toast({
        title: 'Solde enregistré',
        description: 'Les soldes du salarié ont été recalculés.',
      });
    },
    onError: () => {
      toast({
        title: 'Solde non enregistré',
        description:
          'Vérifiez l’éligibilité du salarié à ce compteur et réessayez.',
        variant: 'destructive',
      });
    },
  });

  // Le calendrier s'ouvre sur le mois affiché dans la fiche (?month=AAAA-MM).
  const moisAffiche = new URLSearchParams(location.search).get('month');
  const calendarHref = {
    pathname: location.pathname,
    search: moisAffiche
      ? `?tab=calendrier&month=${encodeURIComponent(moisAffiche)}`
      : '?tab=calendrier',
  };

  const parsedSolde = Number.parseFloat(adjustSolde.replace(',', '.'));
  const soldeInvalid = Number.isNaN(parsedSolde) || parsedSolde < 0;
  const adjustActionDisabled = balancesQuery.isLoading || !hireDate;

  const handleSubmitAdjust = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (soldeInvalid || adjustMutation.isPending) return;
    adjustMutation.mutate();
  };

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex flex-row flex-wrap items-start justify-between gap-3 space-y-0">
          <div className="space-y-1">
            <CardTitle className="flex items-center gap-2 text-lg">
              <Palmtree className="h-5 w-5 shrink-0 text-primary" aria-hidden />
              Soldes de congés
            </CardTitle>
            {/* SOLDES-DATE (retour d'Elsa du 03/12, M20) : la date des soldes, en rouge et en gras. */}
            <p className="text-sm font-bold text-red-600 dark:text-red-400" data-testid="soldes-date">
              {phraseDateDesSoldes(dateDuJourAParis())}
            </p>
            <CardDescription>
              Droits acquis, jours pris et soldes restants. Le crayon d’une ligne
              corrige son solde : congés payés (N-1 et N à la fin d’un mois), RTT,
              JTC, repos compensateur.
            </CardDescription>
          </div>
          <Button variant="outline" size="sm" asChild className="shrink-0">
            <Link to={calendarHref}>
              <CalendarDays className="mr-2 h-4 w-4" aria-hidden />
              Calendrier
            </Link>
          </Button>
        </CardHeader>

        <CardContent>
          {balancesQuery.isLoading ? (
            <div className="flex min-h-[120px] items-center justify-center">
              <Chargement variant="compact" label="" />
            </div>
          ) : balancesQuery.isError ? (
            <Alert variant="destructive">
              <AlertCircle className="h-4 w-4" />
              <AlertTitle>Soldes indisponibles</AlertTitle>
              <AlertDescription>
                {!hireDate
                  ? 'Renseignez la date d’entrée du collaborateur pour calculer les soldes.'
                  : 'Impossible de charger les soldes. Vérifiez les paramètres congés de la société.'}
              </AlertDescription>
            </Alert>
          ) : visibleBalances.length === 0 ? (
            <Alert>
              <AlertCircle className="h-4 w-4" />
              <AlertTitle>Aucun solde affiché</AlertTitle>
              <AlertDescription>
                {!hireDate
                  ? 'Renseignez la date d’entrée du collaborateur pour calculer les soldes.'
                  : 'Vérifiez les paramètres congés de la société ou l’import des soldes CP initiaux.'}
              </AlertDescription>
            </Alert>
          ) : (
            <div className="overflow-x-auto rounded-md border">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Type</TableHead>
                    <TableHead className="text-right">Acquis</TableHead>
                    <TableHead className="text-right">Pris</TableHead>
                    <TableHead className="text-right">Restant</TableHead>
                    <TableHead className="w-10" aria-label="Actions" />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {visibleBalances.map((balance) => {
                    const unit = balanceUsesHours(balance.type) ? 'h' : 'j';
                    const isFamilial = balance.type === EVENEMENT_FAMILIAL_TYPE;
                    const remainingDisplay = formatBalanceRemaining(balance.remaining, unit);
                    const ajustable = compteurAjustable(balance.type) !== undefined;
                    const recalable = estLigneCp(balance.type);

                    return (
                      <TableRow key={balance.type}>
                        <TableCell className="font-medium">
                          <span title={balance.type}>
                            {getRhLeaveBalanceShortLabel(balance.type)}
                          </span>
                          {balance.suit_bulletin ? (
                            <p className="text-xs font-normal text-amber-700 dark:text-amber-400">
                              Suit les bulletins importés : Martine n’ajoute plus d’acquisition
                              et le recalage à la main est refusé.
                            </p>
                          ) : null}
                          {balance.alerte ? (
                            <p className="text-xs font-normal text-amber-700 dark:text-amber-400">
                              {balance.alerte}
                            </p>
                          ) : null}
                          {balance.type !== getRhLeaveBalanceShortLabel(balance.type) ? (
                            <p className="text-xs font-normal text-muted-foreground">
                              {balance.type}
                            </p>
                          ) : null}
                        </TableCell>
                        <TableCell className="text-right tabular-nums text-muted-foreground">
                          {isFamilial ? '—' : formatAmount(balance.acquired, unit)}
                        </TableCell>
                        <TableCell className="text-right tabular-nums text-muted-foreground">
                          {formatAmount(balance.taken, unit)}
                        </TableCell>
                        <TableCell className="text-right tabular-nums">
                          {isFamilial ? (
                            <EvenementFamilialBalanceDialog triggerLabel="Voir le détail" />
                          ) : (
                            <span
                              className={cn(
                                'font-semibold',
                                balance.remaining === 'N/A'
                                  ? 'text-muted-foreground'
                                  : 'text-primary',
                              )}
                            >
                              {remainingDisplay}
                            </span>
                          )}
                        </TableCell>
                        <TableCell className="text-right">
                          {ajustable || recalable ? (
                            <Button
                              type="button"
                              variant="ghost"
                              size="icon"
                              className="h-8 w-8"
                              disabled={adjustActionDisabled}
                              onClick={() =>
                                recalable ? setRecalageCpOpen(true) : setAdjustType(balance.type)
                              }
                              aria-label={
                                recalable
                                  ? 'Recaler les congés payés'
                                  : `Ajuster le solde ${getRhLeaveBalanceShortLabel(balance.type)}`
                              }
                            >
                              <Pencil className="h-4 w-4" aria-hidden />
                            </Button>
                          ) : null}
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </div>
          )}
          {phraseCompteur && !balancesQuery.isLoading ? (
            <p className="mt-3 text-xs text-muted-foreground" data-testid="compteur-recuperation-coupe">
              {phraseCompteur}{' '}
              <Link to={LIEN_REGLAGE_COMPTEUR} className="underline">
                Ouvrir le réglage
              </Link>
            </p>
          ) : null}
        </CardContent>
      </Card>

      <RecalageCpDialog
        open={recalageCpOpen}
        onOpenChange={setRecalageCpOpen}
        employeeId={employeeId}
        suitBulletin={visibleBalances.some((b) => b.suit_bulletin)}
        onRecale={handleCpRecales}
      />

      <Dialog
        open={adjustType != null}
        onOpenChange={(open) => !open && setAdjustType(null)}
      >
        <DialogContent className="sm:max-w-md">
          <form onSubmit={handleSubmitAdjust} className="space-y-4">
            <DialogHeader>
              <DialogTitle>
                Ajuster le solde {adjustType ? getRhLeaveBalanceShortLabel(adjustType) : ''}
              </DialogTitle>
              <DialogDescription>
                Saisissez le solde restant souhaité : l’outil enregistre
                l’écart avec le calcul théorique (même mécanique que la
                reprise).
              </DialogDescription>
            </DialogHeader>

            <div className="grid gap-4">
              <div className="space-y-2">
                <Label htmlFor="employee-solde-cible">
                  Solde restant souhaité ({adjustUnite})
                </Label>
                <Input
                  id="employee-solde-cible"
                  type="number"
                  min={0}
                  step={adjustUnite === 'h' ? 0.25 : 0.5}
                  inputMode="decimal"
                  value={adjustSolde}
                  onChange={(event) => setAdjustSolde(event.target.value)}
                  className="text-right tabular-nums"
                  autoFocus
                />
                {typeof adjustBalance?.remaining === 'number' ? (
                  <p className="text-xs text-muted-foreground">
                    Solde affiché actuellement :{' '}
                    {formatQuantiteFr(adjustBalance.remaining, adjustUnite)}
                  </p>
                ) : null}
              </div>
            </div>

            <div className="space-y-2">
              <Label htmlFor="employee-solde-note">Motif</Label>
              <Textarea
                id="employee-solde-note"
                value={adjustNote}
                onChange={(event) => setAdjustNote(event.target.value)}
                placeholder="Ex. recalage sur les compteurs du bulletin d’août"
                rows={3}
              />
            </div>

            {soldeInvalid ? (
              <p className="text-sm text-destructive">
                Saisissez un nombre {adjustUnite === 'h' ? 'd’heures' : 'de jours'} positif ou nul.
              </p>
            ) : null}

            <DialogFooter>
              <Button
                type="button"
                variant="outline"
                onClick={() => setAdjustType(null)}
              >
                Annuler
              </Button>
              <Button type="submit" disabled={soldeInvalid || adjustMutation.isPending}>
                {adjustMutation.isPending ? (
                  <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden />
                ) : null}
                Enregistrer
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </div>
  );
}
