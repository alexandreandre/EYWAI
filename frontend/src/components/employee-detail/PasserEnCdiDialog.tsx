import { useEffect, useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Loader2 } from 'lucide-react';

import { passerEnCdi, type GesteContratResult } from '@/api/contractPeriods';
import { Button } from '@/components/ui/button';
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
import {
  debutDuContrat,
  jjmmaaaa,
  lendemain,
  recapPassageCdi,
} from '@/features/employee-detail/contratEnCours';
import type { Employee } from '@/features/employee-detail/types';
import { aujourdhuiLocal } from '@/features/employee-exits/utils/dateDeDemande';
import { extractDetail, getUserErrorMessage, sanitizeBackendMessage } from '@/lib/errorMessages';

function messageDEchec(erreur: unknown): string {
  return (
    sanitizeBackendMessage(extractDetail(erreur)) ??
    getUserErrorMessage(erreur, 'Le passage en CDI n’a pas été enregistré.')
  );
}

/** Le lendemain de la fin du CDD ; sans fin, aujourd'hui. */
function dateProposee(employee: Employee): string {
  const fin = (employee.contract_end_date ?? '').slice(0, 10);
  return fin ? lendemain(fin) : aujourdhuiLocal();
}

interface PasserEnCdiDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  employee: Employee;
  onEnregistre: (resultat: GesteContratResult<Employee>) => void;
}

export function PasserEnCdiDialog({ open, onOpenChange, employee, onEnregistre }: PasserEnCdiDialogProps) {
  const [dateEffet, setDateEffet] = useState(() => dateProposee(employee));
  const [erreur, setErreur] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setDateEffet(dateProposee(employee));
      setErreur(null);
    }
  }, [open, employee]);

  const enregistrer = useMutation({
    mutationFn: () => passerEnCdi<Employee>(employee.id, { date_effet: dateEffet }),
    onSuccess: (resultat) => {
      onEnregistre(resultat);
      onOpenChange(false);
    },
    onError: (e) => setErreur(messageDEchec(e)),
  });

  const recap = recapPassageCdi(employee, dateEffet);
  const fin = (employee.contract_end_date ?? '').slice(0, 10);

  function soumettre(event: FormEvent) {
    event.preventDefault();
    if (recap.refus) {
      setErreur(recap.refus);
      return;
    }
    enregistrer.mutate();
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Passer en CDI</DialogTitle>
          <DialogDescription>
            CDD du {jjmmaaaa(debutDuContrat(employee))}
            {fin ? ` au ${jjmmaaaa(fin)}` : ''}. Le salarié continue sans coupure.
          </DialogDescription>
        </DialogHeader>

        <form id="passer-en-cdi" noValidate onSubmit={soumettre} className="space-y-4">
          <div className="space-y-1 sm:w-1/2">
            <Label htmlFor="cdi-debut">CDI à partir du</Label>
            <Input
              id="cdi-debut"
              type="date"
              value={dateEffet}
              onChange={(e) => {
                setErreur(null);
                setDateEffet(e.target.value);
              }}
            />
          </div>

          {!recap.refus && recap.avertissements.length > 0 ? (
            <div className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
              {recap.avertissements.map((a) => (
                <p key={a}>{a}</p>
              ))}
            </div>
          ) : null}

          <p className="text-xs text-muted-foreground">
            Même contrat : l’ancienneté depuis le {jjmmaaaa(debutDuContrat(employee))} est gardée,
            pas de prime de précarité, et la durée du CDD se déduit d’une éventuelle période
            d’essai. Le CDD reste dans l’historique ; la DSN déclare le changement.
          </p>
        </form>

        {erreur ? (
          <p role="alert" className="text-sm text-destructive">
            {erreur}
          </p>
        ) : null}

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            Annuler
          </Button>
          <Button type="submit" form="passer-en-cdi" disabled={enregistrer.isPending}>
            {enregistrer.isPending ? (
              <>
                <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Enregistrement…
              </>
            ) : (
              'Enregistrer le passage en CDI'
            )}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
