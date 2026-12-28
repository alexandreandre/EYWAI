// frontend/src/pages/SalaryAdvances.tsx

import { RhPageHeader } from '@/components/layout';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { queryKeys } from '@/lib/queryKeys';
import { useActiveCompanyId } from '@/hooks/queries/useCompanyId';
import { TableSkeleton } from '@/components/skeletons/TableSkeleton';
import { PageFetchIndicator } from '@/components/skeletons/PageFetchIndicator';
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { useToast } from "@/components/ui/use-toast";
import { Plus, Loader2, Check, X, Eye, Wallet, Clock, CheckCircle, XCircle, CreditCard, Scale, Download, Lock, RefreshCw } from "lucide-react";
import { getSalaryAdvances, approveSalaryAdvance, rejectSalaryAdvance } from '@/api/saisiesAvances';
import type { AdvanceType, SalaryAdvance, SalaryAdvanceStatus } from '@/api/saisiesAvances';
import { generateExport } from '@/api/exports';
import { SalaryAdvanceRequestForm } from '@/components/saisies-avances/SalaryAdvanceRequestForm';
import { SalaryAdvanceDetail } from '@/components/saisies-avances/SalaryAdvanceDetail';
import { AdvancePaymentModal } from '@/components/saisies-avances/AdvancePaymentModal';
import { AcomptePrimeReconcileModal } from '@/components/saisies-avances/AcomptePrimeReconcileModal';
import { getAdvanceTypeLabel } from '@/lib/employeeSalaryAdvancesUtils';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import {
  ActionsCorrectionAvance,
  AnnulerAvanceDialog,
  ModifierAvanceDialog,
} from '@/components/saisies-avances/AvanceCorrection';
import {
  dateDeVersement,
  estAnnulee,
  filtrerAvances,
  phraseApresLeGeste,
  indiceVerrou,
  libelleStatutAvance,
  type FiltreStatutAvance,
} from '@/components/saisies-avances/correctionAvance';

function currentPeriod(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
}

const STATUS_COLORS: Record<SalaryAdvanceStatus, string> = {
  'pending': 'bg-yellow-500',
  'approved': 'bg-blue-500',
  'rejected': 'bg-red-500',
  'paid': 'bg-green-500',
};

export default function SalaryAdvances() {
  const { toast } = useToast();
  const companyId = useActiveCompanyId();
  const queryClient = useQueryClient();
  const advancesQuery = useQuery({
    queryKey: queryKeys.salaryAdvances(companyId),
    queryFn: () => getSalaryAdvances(),
    enabled: Boolean(companyId),
  });
  const advances = advancesQuery.data ?? [];
  const isLoading = advancesQuery.isLoading && !advancesQuery.data;
  const [showForm, setShowForm] = useState(false);
  const [selectedAdvance, setSelectedAdvance] = useState<SalaryAdvance | null>(null);
  const [paymentAdvance, setPaymentAdvance] = useState<SalaryAdvance | null>(null);
  const [reconcileAdvance, setReconcileAdvance] = useState<SalaryAdvance | null>(null);
  const [modifyAdvance, setModifyAdvance] = useState<SalaryAdvance | null>(null);
  const [cancelAdvance, setCancelAdvance] = useState<SalaryAdvance | null>(null);
  // Brouillons qui retiennent encore l'ancienne version d'une avance corrigée ou
  // annulée : la phrase reste à l'écran jusqu'à ce que la RH la ferme.
  const [aRegenerer, setARegenerer] = useState<string[]>([]);
  const [filterStatus, setFilterStatus] = useState<FiltreStatutAvance>('all');
  // Les annulées quittent la liste ; elles restent en base, avec leur motif.
  const [afficherAnnulees, setAfficherAnnulees] = useState(false);
  const [filterType, setFilterType] = useState<AdvanceType | 'all'>('all');
  const [filterMonth, setFilterMonth] = useState('');
  const [exportPeriod, setExportPeriod] = useState(currentPeriod);
  const [isExporting, setIsExporting] = useState(false);

  const fetchAdvances = async () => {
    await queryClient.invalidateQueries({ queryKey: queryKeys.salaryAdvances(companyId) });
  };

  const handleApprove = async (id: string) => {
    try {
      await approveSalaryAdvance(id);
      toast({
        title: "Succès",
        description: "Avance approuvée.",
      });
      fetchAdvances();
    } catch (error) {
      toast({
        title: "Erreur",
        description: "Impossible d'approuver l'avance.",
        variant: "destructive",
      });
    }
  };

  const handleReject = async (id: string) => {
    const reason = prompt('Raison du rejet :');
    if (!reason) return;

    try {
      await rejectSalaryAdvance(id, { rejection_reason: reason });
      toast({
        title: "Succès",
        description: "Avance rejetée.",
      });
      fetchAdvances();
    } catch (error) {
      toast({
        title: "Erreur",
        description: "Impossible de rejeter l'avance.",
        variant: "destructive",
      });
    }
  };

  const noterARegenerer = (phrase: string | null | undefined, nom?: string | null) => {
    if (!phrase) return;
    setARegenerer((avant) => [...avant, nom ? `${nom} : ${phrase}` : phrase]);
  };

  const apresCorrection = (resultat: SalaryAdvance, titre: string) => {
    const nom = resultat.employee_name ?? modifyAdvance?.employee_name ?? cancelAdvance?.employee_name;
    noterARegenerer(resultat.a_regenerer, nom);
    toast({ title: titre, description: phraseApresLeGeste(resultat) ?? undefined });
    setModifyAdvance(null);
    setCancelAdvance(null);
    fetchAdvances();
  };

  const filteredAdvances = filtrerAvances(advances, {
    statut: filterStatus,
    nature: filterType,
    mois: filterMonth,
    afficherAnnulees,
  });

  const stats = {
    total: advances.filter((a) => !estAnnulee(a)).length,
    pending: advances.filter(a => a.status === 'pending').length,
    approved: advances.filter(a => a.status === 'approved').length,
    paid: advances.filter(a => a.status === 'paid').length,
    rejected: advances.filter(a => a.status === 'rejected').length,
  };

  const totalPendingAmount = advances
    .filter(a => a.status === 'pending')
    .reduce((sum, a) => sum + Number(a.requested_amount || 0), 0);

  const totalOutstandingAmount = advances
    .filter(a => a.status === 'paid')
    .reduce((sum, a) => sum + Number(a.remaining_amount || 0), 0);

  const handleExportAcomptes = async () => {
    setIsExporting(true);
    try {
      const result = await generateExport({
        export_type: 'acomptes',
        period: exportPeriod,
        format: 'xlsx',
      });
      Object.entries(result.download_urls).forEach(([filename, url]) => {
        const link = document.createElement('a');
        link.href = url;
        link.download = filename;
        link.target = '_blank';
        link.rel = 'noopener noreferrer';
        link.click();
      });
      toast({
        title: 'Export généré',
        description: `Acomptes & avances — ${exportPeriod} (${result.files.length} fichier(s)).`,
      });
    } catch {
      toast({
        title: 'Erreur',
        description: "Impossible de générer l'export acomptes.",
        variant: 'destructive',
      });
    } finally {
      setIsExporting(false);
    }
  };

  return (
    <div className="space-y-6">
      <PageFetchIndicator isFetching={advancesQuery.isFetching} />
      <RhPageHeader
        title="Avances & acomptes"
        icon={<Wallet />}
        description="Avances sur salaire, acomptes sur salaire et acomptes sur prime"
      />

      {/* Statistiques */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 md:grid-cols-2 lg:grid-cols-6">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium">Total</CardTitle>
            <Wallet className="h-4 w-4 text-muted-foreground" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold">{stats.total}</div>
            <p className="text-xs text-muted-foreground">hors annulées ou refusées</p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium">En attente</CardTitle>
            <Clock className="h-4 w-4 text-yellow-500" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-yellow-600">{stats.pending}</div>
            <p className="text-xs text-muted-foreground">
              {totalPendingAmount > 0 && `${totalPendingAmount.toFixed(2)}€`}
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium">À verser</CardTitle>
            <CheckCircle className="h-4 w-4 text-blue-500" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-blue-600">{stats.approved}</div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium">Versées</CardTitle>
            <CheckCircle className="h-4 w-4 text-green-500" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-green-600">{stats.paid}</div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader className="flex flex-row items-center justify-between space-y-0 pb-2">
            <CardTitle className="text-sm font-medium">Annulées ou refusées</CardTitle>
            <XCircle className="h-4 w-4 text-red-500" />
          </CardHeader>
          <CardContent>
            <div className="text-2xl font-bold text-red-600">{stats.rejected}</div>
            <p className="text-xs text-muted-foreground">plus retenues</p>
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardContent className="flex flex-col gap-4 py-4 sm:flex-row sm:items-end sm:justify-between">
          <div className="space-y-2">
            <Label htmlFor="export-period">Export comptable acomptes</Label>
            <p className="text-sm text-muted-foreground">
              Liste détaillée et écritures OD (comptes 425x) pour la période sélectionnée.
            </p>
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <div className="space-y-1">
              <Label htmlFor="export-period" className="text-xs text-muted-foreground">
                Période
              </Label>
              <Input
                id="export-period"
                type="month"
                value={exportPeriod}
                onChange={(e) => setExportPeriod(e.target.value)}
                className="w-[180px]"
              />
            </div>
            <Button onClick={handleExportAcomptes} disabled={isExporting} variant="outline">
              {isExporting ? (
                <Loader2 className="h-4 w-4 mr-2 animate-spin" />
              ) : (
                <Download className="h-4 w-4 mr-2" />
              )}
              Exporter
            </Button>
          </div>
        </CardContent>
      </Card>

      {aRegenerer.length > 0 && (
        <Alert className="border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100">
          <RefreshCw className="h-4 w-4" />
          <AlertTitle>Bulletins à régénérer</AlertTitle>
          <AlertDescription className="space-y-1">
            {aRegenerer.map((phrase, i) => (
              <p key={`${i}-${phrase}`}>{phrase}</p>
            ))}
            <Button variant="outline" size="sm" className="mt-2" onClick={() => setARegenerer([])}>
              C'est noté
            </Button>
          </AlertDescription>
        </Alert>
      )}

      {/* Filtres et actions */}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="flex gap-2 flex-wrap">
          <Button
            variant={filterStatus === 'all' ? 'default' : 'outline'}
            size="sm"
            onClick={() => setFilterStatus('all')}
            title="Toutes, sauf les annulées ou refusées"
          >
            Toutes ({stats.total})
          </Button>
          <Button
            variant={filterStatus === 'pending' ? 'default' : 'outline'}
            size="sm"
            onClick={() => setFilterStatus('pending')}
          >
            En attente ({stats.pending})
          </Button>
          <Button
            variant={filterStatus === 'approved' ? 'default' : 'outline'}
            size="sm"
            onClick={() => setFilterStatus('approved')}
          >
            À verser ({stats.approved})
          </Button>
          <Button
            variant={filterStatus === 'paid' ? 'default' : 'outline'}
            size="sm"
            onClick={() => setFilterStatus('paid')}
          >
            Versées ({stats.paid})
          </Button>
          <Button
            variant={afficherAnnulees ? 'secondary' : 'ghost'}
            size="sm"
            aria-pressed={afficherAnnulees}
            onClick={() => {
              setAfficherAnnulees((avant) => !avant);
              if (filterStatus === 'rejected') setFilterStatus('all');
            }}
            title="Les avances annulées ou refusées restent gardées : ce bouton les remontre dans la liste."
          >
            {afficherAnnulees ? 'Masquer les annulées' : `Afficher les annulées (${stats.rejected})`}
          </Button>
        </div>
        <div className="flex items-end gap-2">
          <div className="space-y-1">
            <Label htmlFor="filtre-mois-versement" className="text-xs text-muted-foreground">
              Mois de versement
            </Label>
            <Input
              id="filtre-mois-versement"
              type="month"
              value={filterMonth}
              onChange={(e) => setFilterMonth(e.target.value)}
              className="w-[180px]"
            />
          </div>
          {filterMonth && (
            <Button variant="ghost" size="sm" onClick={() => setFilterMonth('')}>
              Tous les mois
            </Button>
          )}
        </div>
        <div className="flex gap-2 flex-wrap">
          <Button
            variant={filterType === 'all' ? 'default' : 'outline'}
            size="sm"
            onClick={() => setFilterType('all')}
          >
            Toutes natures
          </Button>
          <Button
            variant={filterType === 'avance_salaire' ? 'default' : 'outline'}
            size="sm"
            onClick={() => setFilterType('avance_salaire')}
          >
            Avances
          </Button>
          <Button
            variant={filterType === 'acompte_salaire' ? 'default' : 'outline'}
            size="sm"
            onClick={() => setFilterType('acompte_salaire')}
          >
            Acomptes salaire
          </Button>
          <Button
            variant={filterType === 'acompte_prime' ? 'default' : 'outline'}
            size="sm"
            onClick={() => setFilterType('acompte_prime')}
          >
            Acomptes prime
          </Button>
        </div>
        <Button onClick={() => setShowForm(true)}>
          <Plus className="h-4 w-4 mr-2" />
          Nouvelle avance ou acompte
        </Button>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Liste des avances et acomptes</CardTitle>
        </CardHeader>
        <CardContent>
          {isLoading ? (
            <div className="py-4">
              <TableSkeleton rows={6} columns={6} />
            </div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                      <TableHead>Employé</TableHead>
                      <TableHead>Nature</TableHead>
                      <TableHead>Compte compta</TableHead>
                      <TableHead>Montant demandé</TableHead>
                      <TableHead>Montant restant à verser</TableHead>
                      <TableHead>Date de versement</TableHead>
                      <TableHead>Statut</TableHead>
                      <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {filteredAdvances.length === 0 ? (
                  <TableRow>
                    <TableCell colSpan={8} className="text-center text-muted-foreground py-8">
                      {filterMonth || filterStatus !== 'all' || filterType !== 'all'
                        ? 'Aucune avance pour ces filtres.'
                        : !afficherAnnulees && stats.rejected > 0
                          ? 'Aucune avance en cours. Les annulées se voient avec « Afficher les annulées ».'
                          : 'Aucune avance ni acompte.'}
                    </TableCell>
                  </TableRow>
                ) : (
                  filteredAdvances.map((advance) => (
                    <TableRow key={advance.id}>
                      <TableCell className="font-medium">
                        {advance.employee_name || advance.employee_id || 'Employé inconnu'}
                      </TableCell>
                      <TableCell className="text-sm">
                        {getAdvanceTypeLabel(advance.advance_type, advance.prime_label)}
                      </TableCell>
                      <TableCell>
                        {advance.accounting_account ? (
                          <Badge variant="outline" className="font-mono">
                            {advance.accounting_account}
                          </Badge>
                        ) : (
                          <span className="text-muted-foreground">—</span>
                        )}
                      </TableCell>
                      <TableCell>
                        <span className="font-semibold">{Number(advance.requested_amount || 0).toFixed(2)}€</span>
                      </TableCell>
                      <TableCell>
                        {(() => {
                          // Si le statut est "pending", afficher "-"
                          if (advance.status === 'pending') {
                            return <span className="text-muted-foreground">-</span>;
                          }
                          
                          // Utiliser remaining_to_pay si disponible (basé sur les paiements réels)
                          const remainingToPay = (advance as any).remaining_to_pay;
                          if (remainingToPay !== undefined && remainingToPay !== null) {
                            const remaining = Number(remainingToPay);
                            if (remaining > 0) {
                              return <span className="text-orange-600 font-semibold">{remaining.toFixed(2)}€</span>;
                            } else {
                              return <span className="text-green-600 font-semibold">0.00€</span>;
                            }
                          }
                          
                          // Fallback : si remaining_to_pay n'est pas disponible, utiliser approved_amount
                          if (advance.approved_amount) {
                            return <span className="text-green-600 font-semibold">{Number(advance.approved_amount).toFixed(2)}€</span>;
                          }
                          
                          return <span className="text-muted-foreground">-</span>;
                        })()}
                      </TableCell>
                      <TableCell>
                        {new Date(dateDeVersement(advance) ?? advance.requested_date).toLocaleDateString('fr-FR')}
                      </TableCell>
                      <TableCell>
                        <Badge className={STATUS_COLORS[advance.status]}>
                          {libelleStatutAvance(advance)}
                        </Badge>
                        {estAnnulee(advance) && advance.rejection_reason && (
                          <p className="mt-1 max-w-[220px] text-xs text-muted-foreground">
                            {advance.rejection_reason}
                          </p>
                        )}
                        {indiceVerrou(advance) && (
                          <p
                            className="mt-1 flex max-w-[220px] items-center gap-1 text-xs text-muted-foreground"
                            title={advance.motif_non_annulable ?? undefined}
                          >
                            <Lock className="h-3 w-3 shrink-0" />
                            {indiceVerrou(advance)}
                          </p>
                        )}
                      </TableCell>
                      <TableCell className="text-right">
                        <div className="flex gap-2 justify-end">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => setSelectedAdvance(advance)}
                            title="Voir détails"
                          >
                            <Eye className="h-4 w-4" />
                          </Button>
                          {advance.status === 'pending' && (
                            <>
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => handleApprove(advance.id)}
                                title="Approuver"
                                className="text-green-600 hover:text-green-700"
                              >
                                <Check className="h-4 w-4" />
                              </Button>
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => handleReject(advance.id)}
                                title="Rejeter"
                                className="text-red-600 hover:text-red-700"
                              >
                                <X className="h-4 w-4" />
                              </Button>
                            </>
                          )}
                          {(advance.status === 'approved' || advance.status === 'paid') && (
                            <Button
                              variant="ghost"
                              size="sm"
                              onClick={() => setPaymentAdvance(advance)}
                              title="Enregistrer un paiement"
                              className="text-primary hover:text-primary/80"
                            >
                              <CreditCard className="h-4 w-4" />
                            </Button>
                          )}
                          <ActionsCorrectionAvance
                            advance={advance}
                            onModifier={() => setModifyAdvance(advance)}
                            onAnnuler={() => setCancelAdvance(advance)}
                          />
                          {advance.advance_type === 'acompte_prime' &&
                            advance.status === 'paid' &&
                            !advance.prime_reconciled_at && (
                              <Button
                                variant="ghost"
                                size="sm"
                                onClick={() => setReconcileAdvance(advance)}
                                title="Solder la prime"
                                className="text-purple-600 hover:text-purple-700"
                              >
                                <Scale className="h-4 w-4" />
                              </Button>
                            )}
                        </div>
                      </TableCell>
                    </TableRow>
                  ))
                )}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      {/* Modals */}
      {showForm && (
        <SalaryAdvanceRequestForm
          onClose={() => setShowForm(false)}
          onSuccess={(creee) => {
            setShowForm(false);
            noterARegenerer(creee?.a_regenerer, creee?.employee_name);
            fetchAdvances();
          }}
        />
      )}


      {selectedAdvance && (
        <SalaryAdvanceDetail
          advance={selectedAdvance}
          onClose={() => setSelectedAdvance(null)}
          onUpdate={(phrase) => {
            noterARegenerer(phrase, selectedAdvance.employee_name);
            fetchAdvances();
          }}
        />
      )}

      {paymentAdvance && (
        <AdvancePaymentModal
          advance={paymentAdvance}
          onClose={() => setPaymentAdvance(null)}
          onSuccess={(paiement) => {
            noterARegenerer(paiement?.a_regenerer, paymentAdvance.employee_name);
            setPaymentAdvance(null);
            fetchAdvances();
          }}
        />
      )}

      {modifyAdvance && (
        <ModifierAvanceDialog
          advance={modifyAdvance}
          onClose={() => setModifyAdvance(null)}
          onSuccess={(resultat) => apresCorrection(resultat, 'Avance modifiée')}
        />
      )}

      {cancelAdvance && (
        <AnnulerAvanceDialog
          advance={cancelAdvance}
          onClose={() => setCancelAdvance(null)}
          onSuccess={(resultat) => apresCorrection(resultat, 'Avance annulée')}
        />
      )}

      {reconcileAdvance && (
        <AcomptePrimeReconcileModal
          advance={reconcileAdvance}
          onClose={() => setReconcileAdvance(null)}
          onSuccess={() => {
            setReconcileAdvance(null);
            fetchAdvances();
          }}
        />
      )}
    </div>
  );
}
