import { useEffect, useState, type FormEvent } from 'react';
import { CheckCircle2, Loader2 } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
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
import { useAuth } from '@/contexts/AuthContext';
import { useCompany } from '@/contexts/CompanyContext';
import { creerSocieteDeTest, type SocieteDeTestCreee } from '@/api/societesDeTest';
import { getUserErrorMessage } from '@/lib/errorMessages';
import { queryKeys } from '@/lib/queryKeys';
import {
  LIMITE_SOCIETES_DE_TEST,
  LONGUEUR_MAX_NOM,
  erreurNomSocieteDeTest,
  nomSocieteDeTest,
  societesDeTestCreeesPar,
} from '@/lib/societesDeTest';

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
};

/**
 * « Créer une société de test » : un nom, puis la proposition d'y passer.
 * La société est vierge, visible de son seul créateur ; aucun e-mail n'est envoyé.
 */
export function CreerSocieteDeTestDialog({ open, onOpenChange }: Props) {
  const { accessibleCompanies, setActiveCompany } = useCompany();
  const { user } = useAuth();
  const dejaCreees = societesDeTestCreeesPar(accessibleCompanies, user?.id);
  const queryClient = useQueryClient();
  const [nom, setNom] = useState('');
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const [creee, setCreee] = useState<SocieteDeTestCreee | null>(null);
  const [listeNonRelue, setListeNonRelue] = useState(false);

  useEffect(() => {
    if (!open) {
      setNom('');
      setErreur(null);
      setCreee(null);
      setEnCours(false);
      setListeNonRelue(false);
    }
  }, [open]);

  const erreurNom = nom.trim() ? erreurNomSocieteDeTest(nom) : null;
  const peutEnvoyer = !enCours && nom.trim().length > 0 && !erreurNom;
  // « Y aller » attend que la liste des sociétés la connaisse.
  const prete = Boolean(
    creee && accessibleCompanies.some((c) => c.company_id === creee.company_id),
  );

  const envoyer = async (e: FormEvent) => {
    e.preventDefault();
    if (!peutEnvoyer) return;
    setEnCours(true);
    setErreur(null);
    let resultat: SocieteDeTestCreee;
    try {
      resultat = await creerSocieteDeTest(nom);
    } catch (err) {
      setErreur(getUserErrorMessage(err, "La société de test n'a pas pu être créée."));
      setEnCours(false);
      return;
    }
    setCreee(resultat);
    try {
      await queryClient.refetchQueries(
        { queryKey: queryKeys.myCompanies() },
        { throwOnError: true },
      );
    } catch {
      setListeNonRelue(true);
    } finally {
      setEnCours(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={(suivant) => !enCours && onOpenChange(suivant)}>
      <DialogContent className="sm:max-w-md">
        {creee ? (
          <>
            <DialogHeader>
              <DialogTitle className="flex items-center gap-2">
                <CheckCircle2 className="h-5 w-5 text-success" aria-hidden />
                Société de test créée
              </DialogTitle>
              <DialogDescription>
                « {creee.company_name} » est prête, vide. Vous seul y avez accès.
                {creee.restantes > 0
                  ? ` Vous pouvez encore en créer ${creee.restantes}.`
                  : ' Vous avez atteint le maximum de sociétés de test.'}
              </DialogDescription>
            </DialogHeader>
            {listeNonRelue ? (
              <p role="alert" className="text-sm text-muted-foreground">
                La liste de vos sociétés n'a pas pu être relue : rechargez la page pour y passer.
              </p>
            ) : null}
            <DialogFooter className="gap-2 sm:gap-0">
              <Button variant="outline" onClick={() => onOpenChange(false)}>
                Rester ici
              </Button>
              <Button
                disabled={!prete}
                onClick={() => setActiveCompany(creee.company_id)}
              >
                {prete || listeNonRelue ? (
                  'Passer dans cette société'
                ) : (
                  <>
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden />
                    Préparation…
                  </>
                )}
              </Button>
            </DialogFooter>
          </>
        ) : (
          <form onSubmit={(e) => void envoyer(e)} className="space-y-4">
            <DialogHeader>
              <DialogTitle>Créer une société de test</DialogTitle>
              <DialogDescription>
                Une société vierge, sans salarié ni réglage, pour y déposer des DSN et lancer des
                paies d'essai. Vous seul la verrez. {LIMITE_SOCIETES_DE_TEST} sociétés de test au
                plus par compte
                {dejaCreees > 0 ? ` : vous en avez déjà créé ${dejaCreees}.` : '.'}
              </DialogDescription>
            </DialogHeader>
            <div className="space-y-1.5">
              <Label htmlFor="societe-de-test-nom">Nom</Label>
              <Input
                id="societe-de-test-nom"
                value={nom}
                onChange={(e) => setNom(e.target.value)}
                placeholder="Plasturgie"
                maxLength={LONGUEUR_MAX_NOM + 10}
                autoComplete="off"
                autoFocus
                disabled={enCours}
              />
              {erreurNom ? (
                <p className="text-sm text-destructive">{erreurNom}</p>
              ) : nom.trim() ? (
                <p className="text-sm text-muted-foreground">
                  Elle s'appellera « {nomSocieteDeTest(nom)} ».
                </p>
              ) : null}
            </div>
            {erreur ? (
              <p role="alert" className="text-sm text-destructive">
                {erreur}
              </p>
            ) : null}
            <DialogFooter className="gap-2 sm:gap-0">
              <Button
                type="button"
                variant="outline"
                disabled={enCours}
                onClick={() => onOpenChange(false)}
              >
                Annuler
              </Button>
              <Button type="submit" disabled={!peutEnvoyer}>
                {enCours ? (
                  <>
                    <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden />
                    Création…
                  </>
                ) : (
                  'Créer'
                )}
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
