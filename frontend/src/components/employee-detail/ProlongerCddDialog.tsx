import { useEffect, useState, type FormEvent } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Check, Loader2 } from 'lucide-react';

import { prolongerCdd, type GesteContratResult } from '@/api/contractPeriods';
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
  RENOUVELLEMENTS_MAX,
  debutDuContrat,
  jjmmaaaa,
  libelleDuree,
  nombreDeRenouvellements,
  recapProlongation,
} from '@/features/employee-detail/contratEnCours';
import type { Employee } from '@/features/employee-detail/types';
import { aujourdhuiLocal } from '@/features/employee-exits/utils/dateDeDemande';
import { extractDetail, getUserErrorMessage, sanitizeBackendMessage } from '@/lib/errorMessages';

function messageDEchec(erreur: unknown): string {
  return (
    sanitizeBackendMessage(extractDetail(erreur)) ??
    getUserErrorMessage(erreur, 'La prolongation n’a pas été enregistrée.')
  );
}

interface ProlongerCddDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  employee: Employee;
  onEnregistre: (resultat: GesteContratResult<Employee>) => void;
  /** Ouvre « Passer en CDI » (avenant daté après la fin). */
  onPasserEnCdi: () => void;
}

export function ProlongerCddDialog({
  open,
  onOpenChange,
  employee,
  onEnregistre,
  onPasserEnCdi,
}: ProlongerCddDialogProps) {
  const [nouvelleFin, setNouvelleFin] = useState('');
  const [dateAvenant, setDateAvenant] = useState(aujourdhuiLocal());
  const [erreur, setErreur] = useState<string | null>(null);

  useEffect(() => {
    if (open) {
      setNouvelleFin('');
      setDateAvenant(aujourdhuiLocal());
      setErreur(null);
    }
  }, [open]);

  const enregistrer = useMutation({
    mutationFn: () =>
      prolongerCdd<Employee>(employee.id, { nouvelle_fin: nouvelleFin, date_avenant: dateAvenant }),
    onSuccess: (resultat) => {
      onEnregistre(resultat);
      onOpenChange(false);
    },
    onError: (e) => setErreur(messageDEchec(e)),
  });

  const recap = recapProlongation(employee, nouvelleFin, dateAvenant);
  const dejaRenouvele = nombreDeRenouvellements(employee);
  const saisieComplete = Boolean(nouvelleFin && dateAvenant);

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
          <DialogTitle>Prolonger le CDD</DialogTitle>
          <DialogDescription>
            CDD du {jjmmaaaa(debutDuContrat(employee))} au {jjmmaaaa(employee.contract_end_date)},{' '}
            {dejaRenouvele === 0
              ? 'aucun renouvellement.'
              : `${dejaRenouvele} renouvellement${dejaRenouvele > 1 ? 's' : ''} déjà.`}
          </DialogDescription>
        </DialogHeader>

        <form id="prolonger-cdd" noValidate onSubmit={soumettre} className="space-y-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div className="space-y-1">
              <Label htmlFor="pc-fin">Nouvelle date de fin</Label>
              <Input
                id="pc-fin"
                type="date"
                value={nouvelleFin}
                onChange={(e) => {
                  setErreur(null);
                  setNouvelleFin(e.target.value);
                }}
              />
            </div>
            <div className="space-y-1">
              <Label htmlFor="pc-avenant">Avenant signé le</Label>
              <Input
                id="pc-avenant"
                type="date"
                value={dateAvenant}
                onChange={(e) => {
                  setErreur(null);
                  setDateAvenant(e.target.value);
                }}
              />
            </div>
          </div>

          {saisieComplete && !recap.refus ? (
            <div className="space-y-1 rounded-lg border bg-muted/40 px-3 py-2 text-sm" data-testid="recap-prolongation">
              <p className="flex items-center gap-2">
                <Check className="h-4 w-4 text-emerald-600" />
                Renouvellement {recap.rang} sur {RENOUVELLEMENTS_MAX}
              </p>
              {recap.duree ? (
                <p className="flex items-center gap-2">
                  <Check className="h-4 w-4 text-emerald-600" />
                  Durée totale : {libelleDuree(recap.duree)}
                  {recap.plafond !== null ? ` sur ${recap.plafond}` : ''}
                </p>
              ) : null}
              {dateAvenant <= (employee.contract_end_date ?? '').slice(0, 10) ? (
                <p className="flex items-center gap-2">
                  <Check className="h-4 w-4 text-emerald-600" />
                  Avenant signé avant la fin du contrat
                </p>
              ) : null}
            </div>
          ) : null}

          {!recap.refus && recap.avertissements.length > 0 ? (
            <div className="space-y-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-900">
              {recap.avertissements.map((a) => (
                <p key={a}>{a}</p>
              ))}
              {dateAvenant > (employee.contract_end_date ?? '').slice(0, 10) ? (
                <Button
                  type="button"
                  variant="link"
                  className="h-auto p-0 text-amber-900 underline"
                  onClick={() => {
                    onOpenChange(false);
                    onPasserEnCdi();
                  }}
                >
                  Passer en CDI
                </Button>
              ) : null}
            </div>
          ) : null}

          <p className="text-xs text-muted-foreground">
            Même contrat, même ancienneté. Pas de prime de précarité maintenant : elle sera
            calculée à la vraie fin, sur tout le contrat. La DSN du mois portera la nouvelle date
            de fin.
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
          <Button type="submit" form="prolonger-cdd" disabled={enregistrer.isPending}>
            {enregistrer.isPending ? (
              <>
                <Loader2 className="mr-2 h-4 w-4 animate-spin" /> Enregistrement…
              </>
            ) : (
              'Enregistrer la prolongation'
            )}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
