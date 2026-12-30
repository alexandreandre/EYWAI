import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Trash2 } from 'lucide-react';
import { deleteDelegationHour, type DelegationHour } from '@/api/cse';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { useToast } from '@/components/ui/use-toast';
import { useConfirmation } from '@/hooks/useConfirmation';
import { formatHeures } from '@/lib/delegation';
import { formatCseDate } from '@/lib/employeeCseUtils';
import { showErrorToast } from '@/lib/errorMessages';
import { Chargement } from '@/components/Chargement';

interface EmployeeCseDelegationTabProps {
  hours: DelegationHour[];
  isLoading: boolean;
  isError?: boolean;
}

export function EmployeeCseDelegationTab({
  hours,
  isLoading,
  isError,
}: EmployeeCseDelegationTabProps) {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const { demander, fenetre } = useConfirmation();
  const suppression = useMutation({
    mutationFn: deleteDelegationHour,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['cse'] });
      toast({ title: 'Ligne supprimée', description: 'Le compteur est à jour.' });
    },
    onError: (error: unknown) => showErrorToast(error, { title: 'Ligne non supprimée' }),
  });

  const supprimer = async (hour: DelegationHour) => {
    const ok = await demander({
      titre: 'Supprimer ces heures ?',
      description: `${formatHeures(hour.duration_hours)} du ${formatCseDate(hour.date)}. Votre compteur sera recalculé.`,
      confirmer: 'Supprimer',
      destructif: true,
    });
    if (ok) suppression.mutate(hour.id);
  };

  if (isError) {
    return (
      <Card className="border-destructive/50">
        <CardContent className="pt-6 text-sm text-destructive">
          Impossible de charger vos heures de délégation.
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      {fenetre}
      <CardHeader>
        <CardTitle>Heures saisies ce mois-ci</CardTitle>
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <Chargement label="Chargement des heures de délégation…" />
        ) : hours.length === 0 ? (
          <p className="py-8 text-center text-muted-foreground">
            Aucune heure saisie ce mois-ci.
          </p>
        ) : (
          <ul className="space-y-2">
            {hours.map((hour) => (
              <li
                key={hour.id}
                className="flex items-center justify-between gap-3 rounded-md border p-3"
              >
                <div>
                  <p className="font-medium">{formatCseDate(hour.date)}</p>
                  {hour.reason && <p className="text-sm text-muted-foreground">{hour.reason}</p>}
                  {hour.source === 'exceptionnelle' && (
                    <p className="text-xs text-muted-foreground">En plus du crédit</p>
                  )}
                </div>
                <div className="flex items-center gap-1">
                  <p className="font-semibold">{formatHeures(hour.duration_hours)}</p>
                  <Button
                    variant="ghost"
                    size="sm"
                    aria-label={`Supprimer les heures du ${formatCseDate(hour.date)}`}
                    disabled={suppression.isPending}
                    onClick={() => void supprimer(hour)}
                  >
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
