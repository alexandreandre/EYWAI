/**
 * « État récapitulatif du mois » (retour du 04/12/2026 : « édition
 * récapitulative de tous les salariés (horaires, salaire, primes) ») : une
 * ligne par salarié, ses heures, son salaire de base, chaque prime, le brut,
 * les cotisations, le net et l'impôt, lus sur les bulletins du mois.
 */

import { useEffect, useState } from 'react';
import { Loader2, Table2 } from 'lucide-react';

import { telechargerEtatRecapitulatif } from '@/api/exports';
import { residencePermitsExportErrorMessage as messageDuServeur } from '@/api/residencePermits';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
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
import { RadioGroup, RadioGroupItem } from '@/components/ui/radio-group';
import { messageMoisEtat, moisDeLEtat } from '@/features/payroll/utils/etatRecapitulatif';

interface DialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Mois proposé à l'ouverture (AAAA-MM). */
  moisInitial: string;
}

export function EtatRecapitulatifDialog({ open, onOpenChange, moisInitial }: DialogProps) {
  const [mois, setMois] = useState(moisInitial);
  const [format, setFormat] = useState<'xlsx' | 'pdf'>('xlsx');
  const [brouillons, setBrouillons] = useState(true);
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const refus = messageMoisEtat(mois);

  useEffect(() => {
    if (!open) return;
    setMois(moisInitial);
    setErreur(null);
  }, [open, moisInitial]);

  const telecharger = async () => {
    if (refus) return;
    setEnCours(true);
    setErreur(null);
    try {
      await telechargerEtatRecapitulatif(mois, { format, brouillons });
      onOpenChange(false);
    } catch (e) {
      setErreur(await messageDuServeur(e, 'L’état n’a pas pu être préparé. Réessayez dans un instant.'));
    } finally {
      setEnCours(false);
    }
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg" data-testid="etat-recapitulatif-fenetre">
        <DialogHeader>
          <DialogTitle>État récapitulatif du mois</DialogTitle>
          <DialogDescription>
            Une ligne par salarié : heures du mois (contrat, travaillées, sup., absences, congés), salaire de
            base, chaque prime, brut, cotisations, net imposable, impôt prélevé et net à payer, avec le total.
            Lu sur les bulletins du mois ; rien n’est recalculé.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="space-y-1">
            <Label htmlFor="etat-mois">Mois</Label>
            <Input id="etat-mois" type="month" value={mois} onChange={(e) => setMois(e.target.value)} />
          </div>
          <div className="space-y-2">
            <span className="text-sm font-medium">Format</span>
            <RadioGroup
              value={format}
              onValueChange={(valeur) => setFormat(valeur as 'xlsx' | 'pdf')}
              className="flex gap-4"
            >
              <label className="flex items-center gap-2 text-sm">
                <RadioGroupItem value="xlsx" id="etat-xlsx" />
                Excel (une colonne par prime)
              </label>
              <label className="flex items-center gap-2 text-sm">
                <RadioGroupItem value="pdf" id="etat-pdf" data-testid="etat-format-pdf" />
                PDF (primes totalisées, détail à la suite)
              </label>
            </RadioGroup>
          </div>
          <label className="flex items-start gap-2 text-sm">
            <Checkbox
              checked={brouillons}
              onCheckedChange={(coche) => setBrouillons(coche === true)}
              className="mt-0.5"
              data-testid="etat-brouillons"
            />
            <span>
              Compter les bulletins en brouillon (non validés)
              <span className="block text-xs text-muted-foreground">
                {brouillons
                  ? 'La colonne « Bulletin » dit lesquels sont encore en brouillon.'
                  : 'Seuls les bulletins validés sont comptés ; les notes disent combien sont laissés de côté.'}
              </span>
            </span>
          </label>
        </div>

        {refus ? <p className="text-sm text-amber-700">{refus}</p> : null}
        {erreur ? (
          <p role="alert" className="text-sm text-destructive">
            {erreur}
          </p>
        ) : null}
        <DialogFooter>
          <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
            Annuler
          </Button>
          <Button
            type="button"
            onClick={() => void telecharger()}
            disabled={Boolean(refus) || enCours}
            data-testid="etat-telecharger"
          >
            {enCours ? <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden /> : null}
            Télécharger
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Bouton de l'écran de paie : l'état du mois affiché. */
export function EtatRecapitulatifBouton({ annee, mois, disabled }: { annee: number; mois: number; disabled?: boolean }) {
  const [ouvert, setOuvert] = useState(false);
  return (
    <>
      <Button
        size="sm"
        variant="outline"
        className="gap-1.5"
        disabled={disabled}
        onClick={() => setOuvert(true)}
        data-testid="etat-recapitulatif"
        title="Heures, salaire de base, primes, brut, cotisations et net de chaque salarié"
      >
        <Table2 className="h-3.5 w-3.5" />
        État récapitulatif
      </Button>
      <EtatRecapitulatifDialog open={ouvert} onOpenChange={setOuvert} moisInitial={moisDeLEtat(annee, mois)} />
    </>
  );
}
