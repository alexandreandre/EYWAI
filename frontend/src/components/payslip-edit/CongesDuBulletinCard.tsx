/**
 * Onglet « Corriger » : les congés payés N-1 et N que le bulletin imprime, et
 * leur correction (retour du 04/12/2026 : « les compteurs de congés, à l'écran
 * […] On l'utilise beaucoup »).
 *
 * Les soldes se lisent sur le même détail que l'onglet « Détail » (bulletin
 * enregistré, rien de recalculé). Leur correction passe par le recalage
 * existant (fiche du salarié > Soldes de congés), ouvert ici sur le mois du
 * bulletin et prérempli ; puis le bulletin se recalcule pour les imprimer.
 */

import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Pencil } from 'lucide-react';

import { getDetailDuBulletin } from '@/api/payslips';
import type { CpRecalageResponse } from '@/api/leaveSettings';
import { Chargement } from '@/components/Chargement';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table';
import { RecalageCpDialog } from '@/components/employee-detail/RecalageCpDialog';
import {
  explicationDuRecalage,
  messageRecalageCp,
  moisTermine,
} from '@/components/employee-detail/recalageCp';
import RegeneratePayslipButton from '@/components/payslip-edit/RegeneratePayslipButton';
import { TAB_SOLDE_CONGES } from '@/features/employee-detail/utils/tabs';
import { queryKeys } from '@/lib/queryKeys';
import { valeurAvecUnite } from '@/features/payroll/utils/detailDuBulletin';

const MOIS = [
  'janvier', 'février', 'mars', 'avril', 'mai', 'juin',
  'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre',
];

interface Props {
  payslipId: string;
  companyId: string;
  version: string | null;
  employeeId: string;
  year: number;
  month: number;
  contractPeriodId?: string | null;
  manuallyEdited: boolean;
  modificationsNonEnregistrees: boolean;
  employeeName?: string | null;
  disabled?: boolean;
  /** Les soldes sont recalés : l'écran relit le bulletin (« À recalculer »). */
  onRecale: () => void;
  onRegenerated: () => Promise<void> | void;
}

export function CongesDuBulletinCard({
  payslipId,
  companyId,
  version,
  employeeId,
  year,
  month,
  contractPeriodId,
  manuallyEdited,
  modificationsNonEnregistrees,
  employeeName,
  disabled,
  onRecale,
  onRegenerated,
}: Props) {
  const [ouvert, setOuvert] = useState(false);
  const [recale, setRecale] = useState<CpRecalageResponse | null>(null);
  const lecture = useQuery({
    queryKey: queryKeys.detailDuBulletin(companyId, payslipId, version),
    queryFn: () => getDetailDuBulletin(payslipId, companyId),
    staleTime: 30_000,
    meta: { erreurAffichee: true },
  });
  const termine = useMemo(() => moisTermine(year, month, new Date()), [year, month]);
  const colonnes = (lecture.data?.compteurs?.colonnes ?? []).filter((c) => c.titre === 'CP N-1' || c.titre === 'CP N');
  const n1 = colonnes.find((c) => c.titre === 'CP N-1');
  const n = colonnes.find((c) => c.titre === 'CP N');
  const lienSoldes = `/employees/${encodeURIComponent(employeeId)}?tab=${TAB_SOLDE_CONGES}`;
  const explication = explicationDuRecalage(year, month);

  return (
    <Card data-testid="conges-du-bulletin">
      <CardHeader className="pb-2">
        <CardTitle className="text-base">Congés payés du bulletin</CardTitle>
        <CardDescription>
          Les compteurs N-1 et N que ce bulletin imprime
          {lecture.data?.compteurs?.date_reference ? ` au ${lecture.data.compteurs.date_reference}` : ''}. S’ils
          sont faux, corrigez-les ici.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        {lecture.isLoading ? (
          <Chargement variant="compact" label="Lecture des congés du bulletin…" />
        ) : lecture.isError ? (
          <Alert variant="destructive">
            <AlertDescription className="flex flex-wrap items-center gap-2">
              Les congés du bulletin n’ont pas pu être lus.
              <Button type="button" size="sm" variant="outline" onClick={() => void lecture.refetch()}>
                Réessayer
              </Button>
            </AlertDescription>
          </Alert>
        ) : colonnes.length === 0 ? (
          <p className="text-sm text-muted-foreground">Ce bulletin n’imprime pas de compteur de congés payés.</p>
        ) : (
          <div className="overflow-x-auto rounded-md border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Compteur</TableHead>
                  <TableHead className="text-right">Acquis</TableHead>
                  <TableHead className="text-right">Pris</TableHead>
                  <TableHead className="text-right">Solde</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {colonnes.map((c) => (
                  <TableRow key={c.titre}>
                    <TableCell className="font-medium">
                      {c.titre}
                      {c.periode ? <span className="block text-xs font-normal text-muted-foreground">{c.periode}</span> : null}
                    </TableCell>
                    <TableCell className="text-right tabular-nums">{valeurAvecUnite(c.acquis, c.unite)}</TableCell>
                    <TableCell className="text-right tabular-nums">{valeurAvecUnite(c.pris, c.unite)}</TableCell>
                    <TableCell className="text-right font-semibold tabular-nums" data-testid={`conges-solde:${c.titre}`}>
                      {valeurAvecUnite(c.solde, c.unite)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}

        <p className="text-xs text-muted-foreground">{explication}</p>

        {termine ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => setOuvert(true)}
            disabled={disabled}
            data-testid="corriger-conges-du-bulletin"
          >
            <Pencil className="mr-2 h-4 w-4" aria-hidden />
            Corriger les congés payés
          </Button>
        ) : (
          <p className="text-sm text-amber-700 dark:text-amber-400" data-testid="conges-mois-en-cours">
            Le mois de {MOIS[month - 1]} {year} n’est pas terminé : les congés se recalent à la fin d’un mois
            écoulé. Pour partir de soldes justes, recalez la fin du mois précédent depuis la{' '}
            <Link to={lienSoldes} className="underline">
              fiche du salarié
            </Link>
            .
          </p>
        )}

        {recale ? (
          <Alert data-testid="conges-recales">
            <AlertTitle>Congés payés recalés</AlertTitle>
            <AlertDescription className="space-y-2">
              <p>{messageRecalageCp(recale)}</p>
              <p>Recalculez ce bulletin pour qu’il imprime ces soldes.</p>
              <RegeneratePayslipButton
                employeeId={employeeId}
                payslipId={payslipId}
                year={year}
                month={month}
                contractPeriodId={contractPeriodId}
                manuallyEdited={manuallyEdited}
                modificationsNonEnregistrees={modificationsNonEnregistrees}
                employeeName={employeeName}
                disabled={disabled}
                companyId={companyId}
                onRegenerated={async () => {
                  setRecale(null);
                  await onRegenerated();
                }}
              />
            </AlertDescription>
          </Alert>
        ) : null}
      </CardContent>

      <RecalageCpDialog
        open={ouvert}
        onOpenChange={setOuvert}
        employeeId={employeeId}
        moisInitial={{ year, month }}
        soldesInitiaux={{ n1: n1?.solde ?? null, n: n?.solde ?? null }}
        explication={explication}
        onRecale={(reponse) => {
          setOuvert(false);
          setRecale(reponse);
          onRecale();
        }}
      />
    </Card>
  );
}
