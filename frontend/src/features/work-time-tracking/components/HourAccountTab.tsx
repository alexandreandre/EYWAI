import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  createModulationAdjustment,
  createOpeningBalance,
  getEmployeeModulationMovements,
  getModulationOverview,
  getOpeningBalances,
  getModulationSettings,
} from '@/api/modulation';
import { compteurUneHeurePourUne } from '@/features/company/lib/compteurRecuperation';
import { useCompany } from '@/contexts/CompanyContext';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import {
  detailMouvement,
  libelleStatutMouvement,
} from '@/features/work-time-tracking/lib/hourAccountLabels';
import {
  anneeParDefaut,
  anneesProposees,
  lireHeuresSaisies,
  messageApresEnregistrement,
  messageSoldeInitial,
} from '@/features/work-time-tracking/lib/soldeInitial';
import { workTimeHubPath } from '@/features/work-time-tracking/lib/workTimeTabRouting';
import { apiErrorDetail } from '@/lib/badgeuseApiUtils';
import { useToast } from '@/hooks/use-toast';
import { queryKeys } from '@/lib/queryKeys';
import { ArrowRight } from 'lucide-react';

const MOVEMENT_LABELS: Record<string, string> = {
  credit_hs: 'Heures sup au compteur',
  debit_recovery: 'Récupération',
  debit_payout: 'Paiement du solde',
  adjustment: 'Ajustement RH',
  opening_balance: 'Solde initial',
};

export interface HourAccountTabProps {
  initialEmployeeId?: string | null;
  onEmployeeSelect?: (employeeId: string | null) => void;
}

export function HourAccountTab({
  initialEmployeeId = null,
  onEmployeeSelect,
}: HourAccountTabProps) {
  const { activeCompany } = useCompany();
  const companyId = activeCompany?.company_id ?? '';
  const year = new Date().getFullYear();
  const { toast } = useToast();
  const queryClient = useQueryClient();

  const [activeTab, setActiveTab] = useState(
    initialEmployeeId ? 'history' : 'overview',
  );
  const [selectedEmployeeId, setSelectedEmployeeId] = useState<string | null>(
    initialEmployeeId,
  );
  const [openingHours, setOpeningHours] = useState('');
  const [openingYear, setOpeningYear] = useState<number | null>(null);
  const [openingNote, setOpeningNote] = useState('');
  const [openingSaving, setOpeningSaving] = useState(false);
  const [openingDialogOpen, setOpeningDialogOpen] = useState(false);
  const [adjustmentHours, setAdjustmentHours] = useState('');
  const [adjustmentNote, setAdjustmentNote] = useState('');
  const [adjustmentDialogOpen, setAdjustmentDialogOpen] = useState(false);

  useEffect(() => {
    setSelectedEmployeeId(initialEmployeeId);
    if (initialEmployeeId) {
      setActiveTab('history');
    }
  }, [initialEmployeeId]);

  const {
    data: overview = [],
    isLoading,
    isError: erreurVue,
    refetch: refetchVue,
  } = useQuery({
    queryKey: queryKeys.modulationOverview(companyId, year),
    queryFn: () => getModulationOverview(year),
    enabled: Boolean(companyId),
  });

  const { data: reglages } = useQuery({
    queryKey: queryKeys.modulationSettings(companyId),
    queryFn: getModulationSettings,
    enabled: Boolean(companyId),
  });

  const {
    data: movements = [],
    isLoading: chargementMouvements,
    isError: erreurMouvements,
    refetch: refetchMovements,
  } = useQuery({
    queryKey: queryKeys.modulationMovements(companyId, selectedEmployeeId ?? '', year),
    queryFn: () => getEmployeeModulationMovements(selectedEmployeeId!, year),
    enabled: Boolean(companyId && selectedEmployeeId),
  });

  // « Solde initial » remplace le solde repris de l'année : l'écran le lit
  // pour le dire avant d'enregistrer (lot SOLDES).
  const {
    data: soldesRepris = [],
    isLoading: chargementSoldesRepris,
    isError: erreurSoldesRepris,
  } = useQuery({
    queryKey: queryKeys.modulationOpeningBalances(companyId, selectedEmployeeId ?? ''),
    queryFn: () => getOpeningBalances(selectedEmployeeId!),
    enabled: Boolean(companyId && selectedEmployeeId && openingDialogOpen),
  });
  const anneeSolde = openingYear ?? anneeParDefaut(soldesRepris, year);
  const heuresSaisies = lireHeuresSaisies(openingHours);

  // Sans annualisation, Théorique, Réalisé et Écart restent à 0 : des colonnes
  // vides qui faisaient croire à un compteur faux (retour d'Elsa du 16/11).
  const avecAnnualisation = useMemo(
    () =>
      overview.some(
        (r) =>
          !r.estimated &&
          (Math.abs(r.theoretical_hours) > 0.004 ||
            Math.abs(r.actual_hours) > 0.004 ||
            Math.abs(r.balance_hours) > 0.004),
      ),
    [overview],
  );

  const selectedRow = useMemo(
    () => overview.find((r) => r.employee_id === selectedEmployeeId),
    [overview, selectedEmployeeId],
  );

  const selectEmployee = (employeeId: string) => {
    setSelectedEmployeeId(employeeId);
    onEmployeeSelect?.(employeeId);
    setActiveTab('history');
  };

  const ouvrirSoldeInitial = () => {
    setOpeningYear(null);
    setOpeningHours('');
    setOpeningNote('');
    setOpeningDialogOpen(true);
  };

  const handleOpeningBalance = async () => {
    if (!selectedEmployeeId || heuresSaisies === null || openingSaving) return;
    setOpeningSaving(true);
    try {
      const mouvement = await createOpeningBalance(selectedEmployeeId, heuresSaisies, {
        year: anneeSolde,
        note: openingNote.trim() || undefined,
      });
      toast({
        title: 'Solde initial enregistré',
        description: messageApresEnregistrement(anneeSolde, mouvement.hours, mouvement.metadata),
      });
      setOpeningDialogOpen(false);
      setOpeningHours('');
      setOpeningNote('');
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: queryKeys.modulationOverview(companyId, year) }),
        queryClient.invalidateQueries({
          queryKey: queryKeys.modulationOpeningBalances(companyId, selectedEmployeeId),
        }),
      ]);
      refetchMovements();
    } catch (erreur) {
      // Le serveur dit l'état laissé (rien n'a changé, ou compté deux fois) :
      // jamais un « rien n'a changé » inventé par l'écran.
      toast({
        title: 'Solde initial non enregistré',
        description: apiErrorDetail(
          erreur,
          'Le serveur n’a pas répondu : ouvrez le détail du compteur pour voir où en est le solde.',
        ),
        variant: 'destructive',
      });
      await queryClient.invalidateQueries({
        queryKey: queryKeys.modulationOpeningBalances(companyId, selectedEmployeeId),
      });
      refetchMovements();
    } finally {
      setOpeningSaving(false);
    }
  };

  const handleAdjustment = async () => {
    if (!selectedEmployeeId || adjustmentHours === '') return;
    try {
      await createModulationAdjustment(
        selectedEmployeeId,
        Number(adjustmentHours),
        adjustmentNote || undefined,
      );
      toast({ title: 'Ajustement enregistré' });
      setAdjustmentDialogOpen(false);
      setAdjustmentHours('');
      setAdjustmentNote('');
      await queryClient.invalidateQueries({
        queryKey: queryKeys.modulationOverview(companyId, year),
      });
      refetchMovements();
    } catch {
      toast({
        title: 'Erreur',
        description: 'Impossible d\'enregistrer l\'ajustement.',
        variant: 'destructive',
      });
    }
  };

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Le compteur de récupération de chaque salarié en {year} : les heures sup mises au compteur,
        moins les récupérations prises. Le repos compensateur obligatoire (au-delà du contingent) est
        dans l&apos;onglet « Plafond annuel ».
      </p>
      <p className="text-sm text-muted-foreground">
        {compteurUneHeurePourUne(reglages)
          ? 'Une heure en plus donne une heure au compteur, jusqu’au plafond ; au-delà, les heures sont payées majorées. Quand le salarié récupère, son salaire est maintenu sur ces heures.'
          : 'Une heure sup à 25 % donne 1 h 15 au compteur, à 50 % 1 h 30 : quand le salarié récupère, son salaire est maintenu sur ces heures. Il reçoit donc exactement ce que l’heure sup payée lui aurait rapporté (1 h à 25 % payée = 1 h 15 de salaire).'}{' '}
        Pour poser une récupération : calendrier du salarié, « Poser une récupération ».
      </p>
      <p className="text-sm text-muted-foreground" data-testid="compteur-quand">
        Le compteur se remplit au calcul du bulletin : les heures sup de la période de paie y
        passent quand le bulletin du mois est calculé, pas au pointage. Les heures sup payées avant
        Martine (ancien logiciel) n&apos;y sont pas ; un reste d&apos;avant se saisit en « Solde
        initial ».
      </p>

      <Tabs value={activeTab} onValueChange={setActiveTab}>
        <TabsList>
          <TabsTrigger value="overview">Vue d&apos;ensemble</TabsTrigger>
          <TabsTrigger value="history" disabled={!selectedEmployeeId}>
            Détail du compteur
          </TabsTrigger>
        </TabsList>

        <TabsContent value="overview">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Effectif</CardTitle>
            </CardHeader>
            <CardContent>
              {isLoading ? (
                <p className="text-sm text-muted-foreground">Chargement…</p>
              ) : erreurVue ? (
                <p className="text-sm text-destructive">
                  Les compteurs n&apos;ont pas pu être chargés.{' '}
                  <Button variant="link" size="sm" className="h-auto p-0" onClick={() => void refetchVue()}>
                    Réessayer
                  </Button>
                </p>
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>Salarié</TableHead>
                      {avecAnnualisation && (
                        <>
                          <TableHead>Théorique (h)</TableHead>
                          <TableHead>Réalisé (h)</TableHead>
                          <TableHead>Écart annuel (h)</TableHead>
                        </>
                      )}
                      <TableHead>Solde du compteur (h)</TableHead>
                      <TableHead />
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {overview.map((row) => (
                      <TableRow key={row.employee_id}>
                        <TableCell>
                          {row.first_name} {row.last_name}
                        </TableCell>
                        {avecAnnualisation && (
                        <>
                        <TableCell>
                          {row.estimated ? (
                            <span title="Estimation (durée hebdomadaire × 52) : aucun compteur n'existe encore pour ce salarié.">
                              ≈ {row.theoretical_hours.toFixed(2)} (estimé)
                            </span>
                          ) : (
                            row.theoretical_hours.toFixed(2)
                          )}
                        </TableCell>
                        <TableCell>{row.estimated ? '—' : row.actual_hours.toFixed(2)}</TableCell>
                        <TableCell
                          className={
                            row.balance_hours < 0
                              ? 'text-destructive font-medium'
                              : row.balance_hours > 0
                                ? 'text-amber-700 font-medium'
                                : ''
                          }
                        >
                          {row.estimated ? (
                            '—'
                          ) : (
                            <>
                              {row.balance_hours > 0 ? '+' : ''}
                              {row.balance_hours.toFixed(2)}
                            </>
                          )}
                        </TableCell>
                        </>
                        )}
                        <TableCell className="font-medium">
                          {row.estimated && row.has_movements === false ? (
                            <span
                              className="font-normal text-muted-foreground"
                              title="Aucun mouvement : rien n'est encore passé au compteur par un bulletin calculé."
                            >
                              0.00 (aucun mouvement)
                            </span>
                          ) : row.estimated ? (
                            <span title={`Solde reporté des années d'avant : aucun mouvement encore en ${year}.`}>
                              {row.account_balance_hours.toFixed(2)} (report)
                            </span>
                          ) : (
                            row.account_balance_hours.toFixed(2)
                          )}
                        </TableCell>
                        <TableCell>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => selectEmployee(row.employee_id)}
                          >
                            Détail du compteur
                          </Button>
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </CardContent>
          </Card>
        </TabsContent>

        <TabsContent value="history">
          <Card>
            <CardHeader className="flex flex-row items-center justify-between">
              <CardTitle className="text-base">
                {selectedRow
                  ? `${selectedRow.first_name} ${selectedRow.last_name}`
                  : 'Détail du compteur'}
              </CardTitle>
              {selectedEmployeeId && (
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="outline" onClick={ouvrirSoldeInitial}>
                    Solde initial
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => setAdjustmentDialogOpen(true)}>
                    Ajustement RH
                  </Button>
                </div>
              )}
            </CardHeader>
            <CardContent>
              {!selectedEmployeeId ? (
                <p className="text-sm text-muted-foreground">
                  Sélectionnez un salarié dans la vue d&apos;ensemble.
                </p>
              ) : (
                <>
                  <Button variant="outline" size="sm" className="mb-4" asChild>
                    <Link
                      to={workTimeHubPath({
                        tab: 'contingent',
                        employee: selectedEmployeeId,
                      })}
                    >
                      Voir le plafond annuel
                      <ArrowRight className="ml-2 h-4 w-4" />
                    </Link>
                  </Button>
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Mois</TableHead>
                        <TableHead>Mouvement</TableHead>
                        <TableHead>Heures de repos</TableHead>
                        <TableHead>Détail</TableHead>
                        <TableHead>Statut</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {erreurMouvements && (
                        <TableRow>
                          <TableCell colSpan={5} className="text-sm text-destructive">
                            Les mouvements du compteur n&apos;ont pas pu être chargés.{' '}
                            <Button variant="link" size="sm" className="h-auto p-0" onClick={() => void refetchMovements()}>
                              Réessayer
                            </Button>
                          </TableCell>
                        </TableRow>
                      )}
                      {!chargementMouvements && !erreurMouvements && movements.length === 0 && (
                        <TableRow>
                          <TableCell
                            colSpan={5}
                            className="text-sm text-muted-foreground"
                            data-testid="compteur-vide"
                          >
                            Aucun mouvement en {year}. Les heures sup mises au compteur y
                            passent au calcul du bulletin du mois.
                          </TableCell>
                        </TableRow>
                      )}
                      {movements.map((m) => (
                        <TableRow
                          key={m.id}
                          data-testid="mouvement-du-compteur"
                          className={m.status === 'cancelled' ? 'text-muted-foreground' : undefined}
                        >
                          <TableCell>
                            {m.month
                              ? `${String(m.month).padStart(2, '0')}/${m.year}`
                              : m.created_at
                                ? new Date(m.created_at).toLocaleDateString('fr-FR')
                                : '—'}
                          </TableCell>
                          <TableCell>
                            {MOVEMENT_LABELS[m.movement_type] ?? m.movement_type}
                          </TableCell>
                          <TableCell className={m.status === 'cancelled' ? 'line-through' : undefined}>
                            {m.hours.toFixed(2)}
                          </TableCell>
                          <TableCell className="text-xs text-muted-foreground">
                            {detailMouvement(m)}
                          </TableCell>
                          <TableCell>{libelleStatutMouvement(m.status, m.metadata)}</TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </>
              )}
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>

      <Dialog open={openingDialogOpen} onOpenChange={setOpeningDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Solde initial (reprise)</DialogTitle>
          </DialogHeader>
          <p className="text-sm text-muted-foreground">
            Le solde repris de l&apos;ancien logiciel (relevé ou tableau de suivi). Il remplace le
            solde repris de l&apos;année choisie, pas les autres mouvements du compteur.
          </p>
          <div className="space-y-3">
            <div className="space-y-2">
              <Label htmlFor="solde-initial-annee">Année</Label>
              <select
                id="solde-initial-annee"
                className="flex h-10 w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                value={anneeSolde}
                onChange={(e) => setOpeningYear(Number(e.target.value))}
              >
                {anneesProposees(soldesRepris, year).map((a) => (
                  <option key={a} value={a}>
                    {a}
                  </option>
                ))}
              </select>
            </div>
            <p className="text-sm font-medium" data-testid="solde-initial-remplace">
              {chargementSoldesRepris
                ? 'Lecture du solde repris…'
                : erreurSoldesRepris
                  ? 'Le solde repris n’a pas pu être lu : réessayez avant d’enregistrer.'
                  : messageSoldeInitial(soldesRepris, anneeSolde)}
            </p>
            <div className="space-y-2">
              <Label htmlFor="solde-initial-heures">Heures de repos</Label>
              <Input
                id="solde-initial-heures"
                type="text"
                inputMode="decimal"
                placeholder="ex. 54,55"
                value={openingHours}
                onChange={(e) => setOpeningHours(e.target.value)}
              />
              {openingHours.trim() !== '' && heuresSaisies === null && (
                <p className="text-xs text-destructive">Tapez un nombre d&apos;heures, par exemple 54,55.</p>
              )}
            </div>
            <div className="space-y-2">
              <Label htmlFor="solde-initial-note">Note (optionnel)</Label>
              <Input
                id="solde-initial-note"
                value={openingNote}
                onChange={(e) => setOpeningNote(e.target.value)}
                placeholder="D'où vient ce solde"
              />
            </div>
            <p className="text-xs text-muted-foreground">
              Les bulletins déjà calculés gardent l&apos;ancien solde : recalculez ceux qui ne sont
              pas validés pour qu&apos;ils prennent le nouveau.
            </p>
          </div>
          <DialogFooter>
            <Button
              onClick={handleOpeningBalance}
              disabled={
                heuresSaisies === null || openingSaving || chargementSoldesRepris || erreurSoldesRepris
              }
            >
              {soldesRepris.some((s) => s.year === anneeSolde) ? 'Remplacer le solde' : 'Enregistrer'}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <Dialog open={adjustmentDialogOpen} onOpenChange={setAdjustmentDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Ajustement manuel du compte</DialogTitle>
          </DialogHeader>
          <p className="text-sm text-muted-foreground">
            Valeur positive = crédit, négative = débit (correction RH).
          </p>
          <div className="space-y-3">
            <div className="space-y-2">
              <Label>Heures (+ / −)</Label>
              <Input
                type="number"
                step={0.5}
                value={adjustmentHours}
                onChange={(e) => setAdjustmentHours(e.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label>Note (optionnel)</Label>
              <Input
                value={adjustmentNote}
                onChange={(e) => setAdjustmentNote(e.target.value)}
                placeholder="Motif de l'ajustement"
              />
            </div>
          </div>
          <DialogFooter>
            <Button onClick={handleAdjustment}>Enregistrer</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
