import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, Loader2, RotateCcw } from 'lucide-react';
import {
  fetchReinitialisation,
  reinitialiserSociete,
  type ReinitialisationResultat,
} from '@/api/dsnImport';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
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
import { useCompanyOptional } from '@/contexts/CompanyContext';
import { useToast } from '@/hooks/use-toast';
import { invalidateDsnCoverageForCompany } from '@/lib/dsnCoverageCache';
import { extractDetail, getUserErrorMessage, looksTechnical } from '@/lib/errorMessages';
import { confirmationValide } from '../lib/importRh';

type Props = {
  companyId: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
};

/** Le refus ou l'arrêt dit par le serveur, en entier (il est écrit pour l'écran). */
function messageDuServeur(error: unknown): string {
  const detail = extractDetail(error);
  if (detail && !looksTechnical(detail)) return detail;
  return getUserErrorMessage(error, "La société n'a pas pu être réinitialisée. Réessayez.");
}

/**
 * « Réinitialiser cette société de test » (02/12/2026) : ce qui sera retiré et ce
 * qui reste, comptés et en clair ; le nom de la société à taper ; puis le bilan.
 * Le serveur refuse une société qui n'est pas de test.
 */
export function ReinitialiserSocieteDialog({ companyId, open, onOpenChange }: Props) {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const rafraichirLesSocietes = useCompanyOptional()?.refreshCompanies;
  const [tape, setTape] = useState('');
  const [resultat, setResultat] = useState<ReinitialisationResultat | null>(null);
  const [arret, setArret] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      setTape('');
      setResultat(null);
      setArret(null);
    }
  }, [open]);

  const apercu = useQuery({
    queryKey: ['dsn-import-reinitialisation', companyId],
    queryFn: () => fetchReinitialisation(companyId as string),
    enabled: open && Boolean(companyId) && resultat === null,
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });

  const reinitialisation = useMutation({
    mutationFn: () => reinitialiserSociete(companyId as string, tape),
    onSuccess: (data) => {
      setResultat(data);
      toast({ title: 'Société réinitialisée', description: data.message });
      void queryClient.invalidateQueries({ queryKey: ['dsn-import-batches'] });
      void queryClient.invalidateQueries({ queryKey: ['dsn-import-companies'] });
      invalidateDsnCoverageForCompany(queryClient, data.company_id);
      void queryClient.invalidateQueries({
        predicate: (query) => Array.isArray(query.queryKey) && query.queryKey[0] === 'company',
      });
      void rafraichirLesSocietes?.();
    },
    onError: (error: unknown) => {
      setArret(messageDuServeur(error));
      void apercu.refetch();
    },
  });

  const donnees = apercu.data;
  const nom = donnees?.nom ?? '';
  const peutConfirmer =
    Boolean(donnees?.possible) && confirmationValide(tape, nom) && !reinitialisation.isPending;

  return (
    <Dialog open={open} onOpenChange={(o) => !reinitialisation.isPending && onOpenChange(o)}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <RotateCcw className="h-4 w-4" />
            Réinitialiser cette société de test
          </DialogTitle>
          <DialogDescription>
            La société redevient vide, comme à sa création, pour recommencer : salariés, bulletins
            (validés compris), DSN de test et dépôts partent. Réservé aux sociétés de test.
          </DialogDescription>
        </DialogHeader>

        {arret && !resultat && (
          <Alert variant="destructive">
            <AlertTriangle className="h-4 w-4" />
            <AlertTitle>La réinitialisation n&apos;a pas abouti</AlertTitle>
            <AlertDescription>{arret}</AlertDescription>
          </Alert>
        )}
        {!arret && !resultat && donnees?.reinitialisation_en_suspens && (
          <Alert variant="destructive">
            <AlertTriangle className="h-4 w-4" />
            <AlertTitle>Réinitialisation commencée, pas finie</AlertTitle>
            <AlertDescription>{donnees.reinitialisation_en_suspens}</AlertDescription>
          </Alert>
        )}
        {resultat ? (
          <Alert>
            <CheckCircle2 className="h-4 w-4" />
            <AlertTitle>Société réinitialisée</AlertTitle>
            <AlertDescription>{resultat.message}</AlertDescription>
          </Alert>
        ) : apercu.isLoading ? (
          <div className="flex items-center gap-2 py-4 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" />
            Martine compte ce que contient la société…
          </div>
        ) : apercu.isError ? (
          <Alert variant="destructive">
            <AlertTriangle className="h-4 w-4" />
            <AlertTitle>Réinitialisation impossible</AlertTitle>
            <AlertDescription>{messageDuServeur(apercu.error)}</AlertDescription>
          </Alert>
        ) : donnees && !donnees.possible ? (
          <Alert variant="destructive">
            <AlertTriangle className="h-4 w-4" />
            <AlertTitle>Réinitialisation refusée</AlertTitle>
            <AlertDescription>{donnees.refus}</AlertDescription>
          </Alert>
        ) : donnees ? (
          <div className="space-y-4">
            <div className="space-y-1">
              <p className="text-sm font-medium">Ce qui sera retiré</p>
              <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
                {donnees.retire.map((phrase) => (
                  <li key={phrase}>{phrase}</li>
                ))}
              </ul>
            </div>
            <div className="space-y-1">
              <p className="text-sm font-medium">Ce qui reste</p>
              <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
                {donnees.garde.map((phrase) => (
                  <li key={phrase}>{phrase}</li>
                ))}
              </ul>
            </div>
            <div className="space-y-2">
              <Label htmlFor="reinitialiser-societe-confirmation">
                Pour confirmer, tapez le nom de la société : <strong>{nom}</strong>
              </Label>
              <Input
                id="reinitialiser-societe-confirmation"
                value={tape}
                onChange={(e) => setTape(e.target.value)}
                placeholder={nom}
                autoComplete="off"
                disabled={reinitialisation.isPending}
              />
            </div>
            {reinitialisation.isPending && (
              <p className="flex items-center gap-2 text-sm text-muted-foreground">
                <Loader2 className="h-4 w-4 animate-spin" />
                Réinitialisation en cours : cela peut prendre une minute ou deux.
              </p>
            )}
          </div>
        ) : null}

        <DialogFooter>
          {resultat || (donnees && !donnees.possible) || apercu.isError ? (
            <Button type="button" onClick={() => onOpenChange(false)}>
              Fermer
            </Button>
          ) : (
            <>
              <Button
                type="button"
                variant="outline"
                disabled={reinitialisation.isPending}
                onClick={() => onOpenChange(false)}
              >
                Garder la société telle quelle
              </Button>
              <Button
                type="button"
                variant="destructive"
                disabled={!peutConfirmer}
                onClick={() => reinitialisation.mutate()}
              >
                {reinitialisation.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                Réinitialiser
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
