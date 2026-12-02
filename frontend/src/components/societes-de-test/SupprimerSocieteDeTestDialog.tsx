import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useCompany, type CompanyAccess } from '@/contexts/CompanyContext';
import { supprimerSocieteDeTest } from '@/api/societesDeTest';
import { getUserErrorMessage } from '@/lib/errorMessages';
import {
  confirmationSuppressionValide,
  societeApresSuppression,
} from '@/lib/societesDeTest';

type Props = {
  societe: CompanyAccess;
  open: boolean;
  onOpenChange: (open: boolean) => void;
};

/**
 * « Supprimer cette société de test » : le nom tapé pour confirmer. Le serveur
 * refuse une société qui a des salariés ou des bulletins et renvoie vers
 * « Réinitialiser » ; son message s'affiche tel quel.
 */
export function SupprimerSocieteDeTestDialog({ societe, open, onOpenChange }: Props) {
  const { accessibleCompanies, setActiveCompany } = useCompany();
  const [saisie, setSaisie] = useState('');
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);

  useEffect(() => {
    if (!open) {
      setSaisie('');
      setErreur(null);
      setEnCours(false);
    }
  }, [open]);

  const nom = societe.company_name;
  const peutConfirmer = !enCours && confirmationSuppressionValide(saisie, nom);

  const supprimer = async () => {
    if (!peutConfirmer) return;
    setEnCours(true);
    setErreur(null);
    try {
      await supprimerSocieteDeTest(societe.company_id, saisie);
    } catch (err) {
      setErreur(getUserErrorMessage(err, "La société de test n'a pas pu être supprimée."));
      setEnCours(false);
      return;
    }
    // La société active n'existe plus : on passe dans une autre (rechargement).
    const suivante = societeApresSuppression(accessibleCompanies, societe.company_id);
    if (suivante) {
      setActiveCompany(suivante);
    } else {
      localStorage.removeItem('activeCompanyId');
      window.location.assign('/');
    }
  };

  return (
    <AlertDialog open={open} onOpenChange={(suivant) => !enCours && onOpenChange(suivant)}>
      <AlertDialogContent className="sm:max-w-md">
        <AlertDialogHeader>
          <AlertDialogTitle>Supprimer cette société de test ?</AlertDialogTitle>
          <AlertDialogDescription asChild>
            <div className="space-y-3 text-left text-sm text-muted-foreground">
              <p>
                <span className="font-medium text-foreground">{nom}</span> et ses réglages seront
                supprimés définitivement. Si elle a des salariés ou des bulletins, videz-la d'abord
                avec « Réinitialiser ».
              </p>
              <div className="space-y-1.5">
                <Label htmlFor="societe-de-test-confirmation" className="text-foreground">
                  Tapez <span className="font-medium">{nom}</span> pour confirmer
                </Label>
                <Input
                  id="societe-de-test-confirmation"
                  value={saisie}
                  onChange={(e) => setSaisie(e.target.value)}
                  placeholder={nom}
                  autoComplete="off"
                  disabled={enCours}
                />
              </div>
              {erreur ? (
                <p role="alert" className="text-sm text-destructive">
                  {erreur}
                </p>
              ) : null}
            </div>
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel disabled={enCours}>Annuler</AlertDialogCancel>
          <Button
            type="button"
            variant="destructive"
            disabled={!peutConfirmer}
            onClick={() => void supprimer()}
          >
            {enCours ? (
              <>
                <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden />
                Suppression…
              </>
            ) : (
              'Supprimer définitivement'
            )}
          </Button>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
