import { useEffect, useState } from 'react';
import { Copy, Loader2 } from 'lucide-react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  cleDuMois,
  moisDeLaCle,
  moisProposesPourLaCopie,
  moisSourceParDefaut,
  nomDuMois,
  type ApercuCopie,
  type MoisCalendrier,
} from '@/lib/copieMoisPrecedent';
import { accord, pluriel } from '@/lib/pluriel';

type EtatApercu =
  | { etat: 'lecture' }
  | { etat: 'pret'; apercu: ApercuCopie }
  | { etat: 'erreur' };

interface CopierUnMoisDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Le mois affiché, qui reçoit la copie. */
  cible: MoisCalendrier;
  /** « le calendrier de Jeanne Martin » ou « 3 salariés ». */
  pourQui: string;
  /** Fiche salarié : la copie reste à enregistrer ; en masse : écrite tout de suite. */
  enregistrementImmediat: boolean;
  /** Lit le mois source et dit ce qui sera copié (un seul salarié). */
  chargerApercu?: (source: MoisCalendrier) => Promise<ApercuCopie>;
  onConfirmer: (source: MoisCalendrier) => void | Promise<void>;
  enCours?: boolean;
}

/**
 * Copier un mois vers le mois affiché (séance du 04/12) : n'importe quel mois
 * source, en avant comme en arrière (novembre → octobre). Ce qui est copié est
 * dit avant de confirmer ; fériés et absences du mois affiché restent.
 */
export function CopierUnMoisDialog({
  open,
  onOpenChange,
  cible,
  pourQui,
  enregistrementImmediat,
  chargerApercu,
  onConfirmer,
  enCours = false,
}: CopierUnMoisDialogProps) {
  const [cleSource, setCleSource] = useState(() => cleDuMois(moisSourceParDefaut(cible)));
  const [apercu, setApercu] = useState<EtatApercu>({ etat: 'lecture' });
  const cleCible = cleDuMois(cible);

  useEffect(() => {
    if (open) setCleSource(cleDuMois(moisSourceParDefaut(moisDeLaCle(cleCible) ?? cible)));
    // Au moment d'ouvrir, et quand le mois affiché change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, cleCible]);

  const source = moisDeLaCle(cleSource) ?? moisSourceParDefaut(cible);
  const nomSource = nomDuMois(source);
  const nomCible = nomDuMois(cible);

  useEffect(() => {
    if (!open || !chargerApercu) return;
    let annule = false;
    setApercu({ etat: 'lecture' });
    const mois = moisDeLaCle(cleSource);
    if (!mois) return;
    chargerApercu(mois)
      .then((resultat) => {
        if (!annule) setApercu({ etat: 'pret', apercu: resultat });
      })
      .catch(() => {
        if (!annule) setApercu({ etat: 'erreur' });
      });
    return () => {
      annule = true;
    };
    // chargerApercu change à chaque rendu de l'écran : on relit au changement de mois.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, cleSource, cleCible]);

  const sourceVide = apercu.etat === 'pret' && apercu.apercu.sourceVide;
  const confirmable = !enCours && (!chargerApercu || (apercu.etat === 'pret' && !sourceVide));

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Copier un mois</DialogTitle>
          <DialogDescription>
            Vers <span className="font-medium text-foreground">{nomCible}</span> (le mois affiché), pour {pourQui}.
            Pour copier vers un autre mois, ouvrez d’abord ce mois.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4 py-1 text-sm">
          <div className="space-y-1.5">
            <Label htmlFor="copier-depuis" className="text-xs text-muted-foreground">
              Copier depuis
            </Label>
            <Select value={cleSource} onValueChange={setCleSource}>
              <SelectTrigger id="copier-depuis" className="h-9" data-testid="copier-depuis">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {moisProposesPourLaCopie(cible).map((mois) => (
                  <SelectItem key={cleDuMois(mois)} value={cleDuMois(mois)}>
                    <span className="capitalize">{nomDuMois(mois)}</span>
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          <div className="rounded-md border bg-muted/30 p-3 space-y-2" data-testid="ce-qui-est-copie">
            <p>
              Chaque jour de {nomCible} reçoit le type et les heures prévues du même jour de la
              semaine en {nomSource} (le lundi type, le mardi type…).
            </p>
            <p className="text-muted-foreground">
              Les jours fériés et les absences déjà posés en {nomCible} (congés, arrêts) ne bougent
              pas. Les congés payés et RTT de {nomSource} ne sont pas recopiés. Les heures faites ne
              sont pas touchées.
            </p>
            {chargerApercu && apercu.etat === 'lecture' && (
              <p className="flex items-center gap-2 text-muted-foreground">
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> Lecture de {nomSource}…
              </p>
            )}
            {chargerApercu && apercu.etat === 'erreur' && (
              <p className="text-destructive">
                {nomSource} n’a pas pu être lu. Réessayez, ou choisissez un autre mois.
              </p>
            )}
            {apercu.etat === 'pret' && chargerApercu && (
              sourceVide ? (
                <p className="font-medium text-amber-800 dark:text-amber-200">
                  {nomSource} n’a aucun planning enregistré : il n’y a rien à copier. Choisissez un
                  autre mois.
                </p>
              ) : (
                <>
                  <ul className="grid grid-cols-1 gap-x-4 gap-y-0.5 sm:grid-cols-2" data-testid="semaine-copiee">
                    {apercu.apercu.semaine.map((j) => (
                      <li key={j.jour}>
                        <span className="font-medium">{j.jour}</span> : {j.texte}
                      </li>
                    ))}
                  </ul>
                  <p>
                    {apercu.apercu.joursModifies === 0
                      ? `Aucun jour de ${nomCible} ne change : il est déjà comme ${nomSource}.`
                      : `${pluriel(apercu.apercu.joursModifies, 'jour')} de ${nomCible} ${accord(apercu.apercu.joursModifies, 'change', 'changent')}.`}
                    {apercu.apercu.feriesGardes > 0 &&
                      ` ${pluriel(apercu.apercu.feriesGardes, 'jour férié', 'jours fériés')} ${accord(apercu.apercu.feriesGardes, 'gardé')}.`}
                    {apercu.apercu.absencesGardees > 0 &&
                      ` ${pluriel(apercu.apercu.absencesGardees, 'jour')} d’absence ${accord(apercu.apercu.absencesGardees, 'gardé')}.`}
                  </p>
                </>
              )
            )}
            <p className="text-xs text-muted-foreground">
              {enregistrementImmediat
                ? 'La copie est enregistrée tout de suite ; le message qui suit propose « Annuler ».'
                : 'Rien n’est enregistré avant « Enregistrer » ; le message qui suit propose aussi « Annuler ».'}
            </p>
          </div>
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={enCours}>
            Annuler
          </Button>
          <Button onClick={() => void onConfirmer(source)} disabled={!confirmable} data-testid="confirmer-copie-mois">
            {enCours ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <Copy className="mr-2 h-4 w-4" />}
            <span>
              Copier <span className="capitalize">{nomSource}</span>
            </span>
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
