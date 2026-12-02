import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle2, Loader2, RotateCcw, Undo2 } from 'lucide-react';
import {
  annulerDsnImportBatch,
  fetchDsnImportAnnulation,
  type DsnImportAnnulationResultat,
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
import { confirmationValide, phrasesDeLApercu } from '../lib/importRh';
import { ReinitialiserSocieteDialog } from './ReinitialiserSocieteDialog';

type Props = {
  batchId: string | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
};

/** Le refus ou l'arrêt dit par le serveur, en entier (il est écrit pour l'écran). */
function messageDuServeur(error: unknown): string {
  const detail = extractDetail(error);
  if (detail && !looksTechnical(detail)) return detail;
  return getUserErrorMessage(error, "Le dépôt n'a pas pu être annulé. Réessayez.");
}

/**
 * « Annuler ce dépôt » (V2, 02/12/2026) : ce qui sera retiré, le nom de la
 * société à taper, puis ce qui a été retiré. Un refus s'affiche avec sa raison ;
 * dans une société de test, il propose « Réinitialiser cette société de test ».
 */
export function AnnulerDepotDialog({ batchId, open, onOpenChange }: Props) {
  const queryClient = useQueryClient();
  const { toast } = useToast();
  const rafraichirLesSocietes = useCompanyOptional()?.refreshCompanies;
  const [tape, setTape] = useState('');
  const [resultat, setResultat] = useState<DsnImportAnnulationResultat | null>(null);
  // Le message d'un arrêt (refus tardif, étape qui a échoué) reste affiché tant que
  // la boîte est ouverte, même quand l'aperçu relu dit autre chose.
  const [arret, setArret] = useState<string | null>(null);
  // La société de test à réinitialiser, proposée par un refus (gardée à la fermeture).
  const [aReinitialiser, setAReinitialiser] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      setTape('');
      setResultat(null);
      setArret(null);
    }
  }, [open]);

  const apercu = useQuery({
    queryKey: ['dsn-import-annulation', batchId],
    queryFn: () => fetchDsnImportAnnulation(batchId as string),
    enabled: open && Boolean(batchId) && resultat === null,
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });

  const annulation = useMutation({
    mutationFn: () => annulerDsnImportBatch(batchId as string, tape),
    onSuccess: (data) => {
      setResultat(data);
      toast({ title: 'Dépôt annulé', description: data.message });
      void queryClient.invalidateQueries({ queryKey: ['dsn-import-batches'] });
      void queryClient.invalidateQueries({ queryKey: ['dsn-import-companies'] });
      invalidateDsnCoverageForCompany(queryClient, data.company_id);
      void queryClient.invalidateQueries({
        predicate: (query) =>
          Array.isArray(query.queryKey)
          && query.queryKey[0] === 'company'
          && (query.queryKey.includes('employees') || query.queryKey.includes('onboarding')),
      });
      // La société reprend son nom d'avant : le sélecteur de société suit.
      void rafraichirLesSocietes?.();
    },
    onError: (error: unknown) => {
      setArret(messageDuServeur(error));
      // L'aperçu est relu : ce qui reste à retirer, ou le nouveau refus.
      void apercu.refetch();
    },
  });

  const donnees = apercu.data;
  const nom = donnees?.nom_actuel ?? '';
  const peutConfirmer =
    Boolean(donnees?.possible) && confirmationValide(tape, nom) && !annulation.isPending;

  const reinitialisable = Boolean(donnees && !donnees.possible && donnees.reinitialisable && donnees.company_id);

  return (
    <>
      <Dialog open={open} onOpenChange={(o) => !annulation.isPending && onOpenChange(o)}>
        <DialogContent className="sm:max-w-lg">
          <DialogHeader>
            <DialogTitle className="flex items-center gap-2">
              <Undo2 className="h-4 w-4" />
              Annuler ce dépôt
            </DialogTitle>
            <DialogDescription>
              La société est remise telle qu&apos;avant le dépôt, pour recommencer. Les bulletins en
              brouillon de ses salariés partent avec eux ; un bulletin validé ou une DSN faite dans
              Martine n&apos;est jamais défait.
            </DialogDescription>
          </DialogHeader>

          {arret && !resultat && (
            <Alert variant="destructive">
              <AlertTriangle className="h-4 w-4" />
              <AlertTitle>L&apos;annulation n&apos;a pas abouti</AlertTitle>
              <AlertDescription>{arret}</AlertDescription>
            </Alert>
          )}
          {!arret && !resultat && donnees?.annulation_en_suspens && (
            <Alert variant="destructive">
              <AlertTriangle className="h-4 w-4" />
              <AlertTitle>Annulation commencée, pas finie</AlertTitle>
              <AlertDescription>{donnees.annulation_en_suspens}</AlertDescription>
            </Alert>
          )}
          {resultat ? (
            <Alert>
              <CheckCircle2 className="h-4 w-4" />
              <AlertTitle>Dépôt annulé</AlertTitle>
              <AlertDescription>{resultat.message}</AlertDescription>
            </Alert>
          ) : apercu.isLoading ? (
            <div className="flex items-center gap-2 py-4 text-sm text-muted-foreground">
              <Loader2 className="h-4 w-4 animate-spin" />
              Martine vérifie ce que ce dépôt a créé…
            </div>
          ) : apercu.isError ? (
            <Alert variant="destructive">
              <AlertTriangle className="h-4 w-4" />
              <AlertTitle>Annulation impossible</AlertTitle>
              <AlertDescription>{messageDuServeur(apercu.error)}</AlertDescription>
            </Alert>
          ) : donnees && !donnees.possible ? (
            <Alert variant="destructive">
              <AlertTriangle className="h-4 w-4" />
              <AlertTitle>Annulation refusée</AlertTitle>
              <AlertDescription>{donnees.refus}</AlertDescription>
            </Alert>
          ) : donnees ? (
            <div className="space-y-4">
              <div className="space-y-1">
                <p className="text-sm font-medium">Ce qui sera retiré</p>
                <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
                  {phrasesDeLApercu(donnees).map((phrase) => (
                    <li key={phrase}>{phrase}</li>
                  ))}
                </ul>
              </div>
              <div className="space-y-2">
                <Label htmlFor="annuler-depot-confirmation">
                  Pour confirmer, tapez le nom de la société : <strong>{nom}</strong>
                </Label>
                <Input
                  id="annuler-depot-confirmation"
                  value={tape}
                  onChange={(e) => setTape(e.target.value)}
                  placeholder={nom}
                  autoComplete="off"
                  disabled={annulation.isPending}
                />
              </div>
              {annulation.isPending && (
                <p className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Annulation en cours : cela peut prendre une minute pour une grande société.
                </p>
              )}
            </div>
          ) : null}

          <DialogFooter>
            {reinitialisable && !resultat ? (
              <>
                <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
                  Fermer
                </Button>
                <Button
                  type="button"
                  variant="destructive"
                  className="gap-1"
                  onClick={() => {
                    setAReinitialiser(donnees?.company_id ?? null);
                    onOpenChange(false);
                  }}
                >
                  <RotateCcw className="h-4 w-4" />
                  Réinitialiser cette société de test
                </Button>
              </>
            ) : resultat || (donnees && !donnees.possible) || apercu.isError ? (
              <Button type="button" onClick={() => onOpenChange(false)}>
                Fermer
              </Button>
            ) : (
              <>
                <Button
                  type="button"
                  variant="outline"
                  disabled={annulation.isPending}
                  onClick={() => onOpenChange(false)}
                >
                  Garder le dépôt
                </Button>
                <Button
                  type="button"
                  variant="destructive"
                  disabled={!peutConfirmer}
                  onClick={() => annulation.mutate()}
                >
                  {annulation.isPending && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                  Annuler ce dépôt
                </Button>
              </>
            )}
          </DialogFooter>
        </DialogContent>
      </Dialog>
      <ReinitialiserSocieteDialog
        companyId={aReinitialiser}
        open={aReinitialiser !== null}
        onOpenChange={(o) => {
          if (!o) setAReinitialiser(null);
        }}
      />
    </>
  );
}
