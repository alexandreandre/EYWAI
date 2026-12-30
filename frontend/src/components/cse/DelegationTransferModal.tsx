import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { useToast } from '@/components/ui/use-toast';
import {
  createDelegationTransfer,
  type DelegationSummary,
  type DelegationTransferCreate,
} from '@/api/cse';
import { Loader2 } from 'lucide-react';
import { getMonthPeriod } from '@/lib/csePeriod';
import { estTitulaire, libelleRole } from '@/lib/delegation';
import { nomAffiche } from '@/lib/employeeName';
import { showErrorToast } from '@/lib/errorMessages';
import { lireHeures } from '@/lib/nombreSaisi';

interface DelegationTransferModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Les élus en mandat ce mois-là. */
  elus: DelegationSummary[];
  year: number;
  monthIndex: number;
}

export function DelegationTransferModal({
  open,
  onOpenChange,
  elus,
  year,
  monthIndex,
}: DelegationTransferModalProps) {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [fromId, setFromId] = useState('');
  const [toId, setToId] = useState('');
  const [hours, setHours] = useState('');
  const [notifiedAt, setNotifiedAt] = useState('');

  const mutation = useMutation({
    mutationFn: (data: DelegationTransferCreate) => createDelegationTransfer(data),
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: ['cse'] });
      toast({
        title: result.warnings?.length ? 'Partage enregistré, à vérifier' : 'Partage enregistré',
        description: result.warnings?.join(' ') || 'Les deux compteurs sont à jour.',
      });
      onOpenChange(false);
    },
    onError: (error: unknown) => showErrorToast(error, { title: 'Partage non enregistré' }),
  });

  const heures = lireHeures(hours) ?? 0;
  const manque = !fromId
    ? "Choisissez l'élu qui donne."
    : !toId
      ? "Choisissez l'élu qui reçoit."
      : !(heures > 0)
        ? hours.trim()
          ? 'Écrivez les heures ainsi : 2,5 ou 2h30.'
          : "Indiquez le nombre d'heures."
        : null;

  const handleSubmit = () => {
    if (manque) return;
    mutation.mutate({
      from_employee_id: fromId,
      to_employee_id: toId,
      period_year: year,
      period_month: monthIndex + 1,
      hours: heures,
      employer_notified_at: notifiedAt || null,
    });
  };

  const { label: mois } = getMonthPeriod(year, monthIndex);

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Partager des heures entre élus : {mois}</DialogTitle>
          <DialogDescription>
            Un titulaire peut donner une partie de son crédit du mois à un autre élu, titulaire ou
            suppléant. Les heures reçues ne valent que pour ce mois.
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div>
            <Label htmlFor="partage-de">Élu qui donne</Label>
            <Select
              value={fromId}
              onValueChange={(id) => {
                setFromId(id);
                if (id === toId) setToId('');
              }}
            >
              <SelectTrigger id="partage-de">
                <SelectValue placeholder="Choisir un titulaire" />
              </SelectTrigger>
              <SelectContent>
                {elus
                  .filter((elu) => estTitulaire(elu.role))
                  .map((elu) => (
                    <SelectItem key={elu.employee_id} value={elu.employee_id}>
                      {nomAffiche(elu)}
                    </SelectItem>
                  ))}
              </SelectContent>
            </Select>
          </div>
          <div>
            <Label htmlFor="partage-a">Élu qui reçoit</Label>
            <Select value={toId} onValueChange={setToId}>
              <SelectTrigger id="partage-a">
                <SelectValue placeholder="Choisir un élu" />
              </SelectTrigger>
              <SelectContent>
                {elus
                  .filter((elu) => elu.employee_id !== fromId)
                  .map((elu) => (
                    <SelectItem key={elu.employee_id} value={elu.employee_id}>
                      {nomAffiche(elu)} ({libelleRole(elu.role)})
                    </SelectItem>
                  ))}
              </SelectContent>
            </Select>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div>
              <Label htmlFor="partage-heures">Nombre d&apos;heures</Label>
              <Input
                id="partage-heures"
                value={hours}
                onChange={(e) => setHours(e.target.value)}
                placeholder="Ex. : 4"
              />
            </div>
            <div>
              <Label htmlFor="partage-information">Employeur informé le</Label>
              <Input
                id="partage-information"
                type="date"
                value={notifiedAt}
                onChange={(e) => setNotifiedAt(e.target.value)}
              />
            </div>
          </div>
          <p className="text-sm text-muted-foreground">
            Les élus informent l&apos;employeur par écrit au moins 8 jours avant d&apos;utiliser ces
            heures.
          </p>
        </div>
        <DialogFooter className="items-center gap-2">
          {manque && <span className="text-sm text-muted-foreground sm:mr-auto">{manque}</span>}
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Annuler
          </Button>
          <Button onClick={handleSubmit} disabled={!!manque || mutation.isPending}>
            {mutation.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            Enregistrer
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
