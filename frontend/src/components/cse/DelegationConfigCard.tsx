import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useToast } from '@/components/ui/use-toast';
import {
  getDelegationConfig,
  updateDelegationConfig,
  type DelegationConfig,
  type DelegationConfigUpdate,
} from '@/api/cse';
import { formatHeures } from '@/lib/delegation';
import { formatCseDate } from '@/lib/employeeCseUtils';
import { showErrorToast } from '@/lib/errorMessages';
import { Loader2, Settings2 } from 'lucide-react';

/** Le crédit d'un titulaire dépend de l'effectif : on dit lequel, et ce qu'il donne. */
export function DelegationConfigCard() {
  const { data: config, isLoading, isError } = useQuery({
    queryKey: ['cse', 'delegation-config'],
    queryFn: getDelegationConfig,
  });
  const [ouvert, setOuvert] = useState(false);

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          <Settings2 className="h-5 w-5" />
          Crédit d&apos;heures d&apos;un titulaire
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {isLoading ? (
          <Loader2 className="h-5 w-5 animate-spin" />
        ) : isError || !config ? (
          <p className="text-sm text-destructive">Impossible de lire l&apos;effectif retenu.</p>
        ) : (
          <>
            <PhraseDuCredit config={config} />
            {ouvert ? (
              <FormulaireEffectif config={config} onTermine={() => setOuvert(false)} />
            ) : (
              <Button variant="outline" size="sm" onClick={() => setOuvert(true)}>
                Modifier l&apos;effectif retenu
              </Button>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function PhraseDuCredit({ config }: { config: DelegationConfig }) {
  const effectif = config.reference_headcount;
  const salaries = `${effectif} salarié${effectif > 1 ? 's' : ''}`;
  return (
    <div className="space-y-1 text-sm">
      {config.credit_titulaire > 0 ? (
        <p>
          <strong>{formatHeures(config.credit_titulaire)} par mois</strong> pour chaque titulaire,
          avec un effectif de {salaries} (article R. 2314-1 du Code du travail).
        </p>
      ) : (
        <p>
          Aucun crédit : l&apos;effectif retenu est de {salaries}, et le CSE commence à 11 salariés.
        </p>
      )}
      <p className="text-muted-foreground">
        {config.is_configured
          ? `Effectif retenu au ${formatCseDate(config.reference_date)}. Aujourd'hui : ${config.current_headcount}.`
          : "C'est l'effectif d'aujourd'hui, tant qu'aucun autre n'est enregistré. Enregistrez celui des dernières élections."}
      </p>
    </div>
  );
}

function FormulaireEffectif({
  config,
  onTermine,
}: {
  config: DelegationConfig;
  onTermine: () => void;
}) {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [effectif, setEffectif] = useState(String(config.reference_headcount));
  const [date, setDate] = useState(config.is_configured ? config.reference_date.slice(0, 10) : '');

  const mutation = useMutation({
    mutationFn: (payload: DelegationConfigUpdate) => updateDelegationConfig(payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['cse'] });
      toast({ title: 'Effectif enregistré', description: 'Les compteurs sont recalculés.' });
      onTermine();
    },
    onError: (error: unknown) => showErrorToast(error, { title: 'Effectif non enregistré' }),
  });

  const pret = /^\d+$/.test(effectif) && !!date;

  return (
    <div className="space-y-4 rounded-md border p-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <Label htmlFor="ref-headcount">Effectif aux dernières élections</Label>
          <Input
            id="ref-headcount"
            type="number"
            min={0}
            value={effectif}
            onChange={(e) => setEffectif(e.target.value)}
          />
        </div>
        <div>
          <Label htmlFor="ref-date">Date de ces élections</Label>
          <Input id="ref-date" type="date" value={date} onChange={(e) => setDate(e.target.value)} />
        </div>
      </div>
      <div className="flex flex-wrap gap-2">
        <Button
          onClick={() =>
            mutation.mutate({ reference_headcount: Number(effectif), reference_date: date })
          }
          disabled={!pret || mutation.isPending}
        >
          {mutation.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
          Enregistrer
        </Button>
        <Button variant="outline" onClick={onTermine}>
          Annuler
        </Button>
      </div>
    </div>
  );
}
