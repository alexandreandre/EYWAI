// « Modifier » et « Annuler l'avance » sur l'écran des avances (lot AV1, 02/12/2026).
import { useState } from 'react';
import { AlertTriangle, Loader2 } from 'lucide-react';
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { ChampDecimal } from '@/components/ui/champ-decimal';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { cancelSalaryAdvance, updateSalaryAdvance } from '@/api/saisiesAvances';
import type { SalaryAdvance } from '@/api/saisiesAvances';
import { getAdvanceTypeLabel } from '@/lib/employeeSalaryAdvancesUtils';
import {
  changementsAvance,
  dateDeVersement,
  descriptionAnnulation,
  etatAnnuler,
  etatModifier,
  messageDErreur,
  montantDeLAvance,
  phraseBrouillons,
  refusMontant,
} from './correctionAvance';

/** Les deux boutons d'une ligne ; grisés, ils disent pourquoi au survol. */
export function ActionsCorrectionAvance({
  advance,
  onModifier,
  onAnnuler,
}: {
  advance: SalaryAdvance;
  onModifier: () => void;
  onAnnuler: () => void;
}) {
  const modifier = etatModifier(advance);
  const annuler = etatAnnuler(advance);
  return (
    <>
      <span title={modifier.raison ?? 'Corriger le montant ou la date de versement'}>
        <Button
          variant="outline"
          size="sm"
          disabled={!modifier.possible}
          onClick={onModifier}
          aria-label={modifier.raison ? `Modifier (impossible : ${modifier.raison})` : 'Modifier'}
        >
          Modifier
        </Button>
      </span>
      <span title={annuler.raison ?? "Annuler l'avance : elle ne sera plus retenue"}>
        <Button
          variant="outline"
          size="sm"
          disabled={!annuler.possible}
          onClick={onAnnuler}
          className="text-red-600 hover:text-red-700"
          aria-label={annuler.raison ? `Annuler l'avance (impossible : ${annuler.raison})` : "Annuler l'avance"}
        >
          Annuler l'avance
        </Button>
      </span>
    </>
  );
}

/** Le contenu du formulaire « Modifier », sans la fenêtre (rendu testable). */
export function FormulaireModifierAvance({
  advance,
  montant,
  onMontant,
  date,
  onDate,
  erreur,
}: {
  advance: SalaryAdvance;
  montant: number | null;
  onMontant: (valeur: number | null) => void;
  date: string;
  onDate: (valeur: string) => void;
  erreur: string | null;
}) {
  const versements = Number(advance.nb_versements ?? 0);
  const plusieursVersements = versements > 1;
  const brouillons = phraseBrouillons(advance.retenues_brouillon, 'la modification');
  const refus = refusMontant(montant);
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        {advance.employee_name ? `${advance.employee_name} — ` : ''}
        {getAdvanceTypeLabel(advance.advance_type, advance.prime_label)}
      </p>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor="avance-montant-edit">Montant (€)</Label>
          <ChampDecimal
            id="avance-montant-edit"
            value={montant}
            onValueChange={onMontant}
            placeholder="300,00"
          />
          {refus && <p className="text-xs text-destructive">{refus}</p>}
        </div>
        <div className="space-y-1">
          <Label htmlFor="avance-date-edit">Date de versement</Label>
          <Input
            id="avance-date-edit"
            type="date"
            value={date}
            disabled={plusieursVersements}
            onChange={(e) => onDate(e.target.value)}
          />
          <p className="text-xs text-muted-foreground">
            {plusieursVersements
              ? 'Versée en plusieurs fois : la date se corrige versement par versement, dans le détail de l’avance.'
              : 'Elle fixe le premier bulletin qui retient l’avance.'}
          </p>
        </div>
      </div>
      <p className="text-sm text-muted-foreground">
        Après l’enregistrement, le bulletin en brouillon du mois de versement, s’il existe déjà, ne se
        validera plus avant d’être régénéré.
      </p>
      {versements === 1 && (
        <p className="text-sm text-muted-foreground">
          Le versement enregistré suit : s’il couvrait toute l’avance, il prend le nouveau montant ; il prend la
          nouvelle date.
        </p>
      )}
      {brouillons && (
        <Alert className="border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-700 dark:bg-amber-950 dark:text-amber-100">
          <AlertTriangle className="h-4 w-4" />
          <AlertDescription>{brouillons}</AlertDescription>
        </Alert>
      )}
      {erreur && (
        <Alert variant="destructive">
          <AlertTriangle className="h-4 w-4" />
          <AlertDescription>{erreur}</AlertDescription>
        </Alert>
      )}
    </div>
  );
}

export function ModifierAvanceDialog({
  advance,
  onClose,
  onSuccess,
}: {
  advance: SalaryAdvance;
  onClose: () => void;
  onSuccess: (resultat: SalaryAdvance) => void;
}) {
  const [montant, setMontant] = useState<number | null>(montantDeLAvance(advance));
  const [date, setDate] = useState<string>(dateDeVersement(advance) ?? '');
  const [erreur, setErreur] = useState<string | null>(null);
  const [enCours, setEnCours] = useState(false);
  const changements = changementsAvance(advance, montant, date);
  const refus = refusMontant(montant);

  const enregistrer = async () => {
    if (!changements || refus) return;
    setEnCours(true);
    setErreur(null);
    try {
      onSuccess(await updateSalaryAdvance(advance.id, changements));
    } catch (e) {
      setErreur(messageDErreur(e, "La modification n'a pas été enregistrée. Réessayez."));
    } finally {
      setEnCours(false);
    }
  };

  return (
    <Dialog open={true} onOpenChange={onClose}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Modifier l’avance</DialogTitle>
        </DialogHeader>
        <FormulaireModifierAvance
          advance={advance}
          montant={montant}
          onMontant={setMontant}
          date={date}
          onDate={setDate}
          erreur={erreur}
        />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            Fermer
          </Button>
          <Button type="button" onClick={enregistrer} disabled={enCours || !changements || Boolean(refus)}>
            {enCours && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            Enregistrer
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Le contenu de la confirmation « Annuler l'avance », sans la fenêtre. */
export function ContenuAnnulerAvance({
  advance,
  motif,
  onMotif,
  erreur,
}: {
  advance: SalaryAdvance;
  motif: string;
  onMotif: (valeur: string) => void;
  erreur: string | null;
}) {
  return (
    <div className="space-y-4">
      <div className="space-y-2 text-sm">
        {descriptionAnnulation(advance).map((ligne) => (
          <p key={ligne}>{ligne}</p>
        ))}
      </div>
      <div className="space-y-1">
        <Label htmlFor="avance-motif-annulation">Motif (facultatif)</Label>
        <Textarea
          id="avance-motif-annulation"
          value={motif}
          onChange={(e) => onMotif(e.target.value)}
          placeholder="Saisie par erreur, déjà remboursée chez l’ancien logiciel…"
          rows={2}
        />
      </div>
      {erreur && (
        <Alert variant="destructive">
          <AlertTriangle className="h-4 w-4" />
          <AlertDescription>{erreur}</AlertDescription>
        </Alert>
      )}
    </div>
  );
}

export function AnnulerAvanceDialog({
  advance,
  onClose,
  onSuccess,
}: {
  advance: SalaryAdvance;
  onClose: () => void;
  onSuccess: (resultat: SalaryAdvance) => void;
}) {
  const [motif, setMotif] = useState('');
  const [erreur, setErreur] = useState<string | null>(null);
  const [enCours, setEnCours] = useState(false);

  const annuler = async () => {
    setEnCours(true);
    setErreur(null);
    try {
      onSuccess(await cancelSalaryAdvance(advance.id, motif));
    } catch (e) {
      setErreur(messageDErreur(e, "L'annulation n'a pas été enregistrée. Réessayez."));
    } finally {
      setEnCours(false);
    }
  };

  return (
    <Dialog open={true} onOpenChange={onClose}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Annuler cette avance ?</DialogTitle>
        </DialogHeader>
        <ContenuAnnulerAvance advance={advance} motif={motif} onMotif={setMotif} erreur={erreur} />
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onClose}>
            Garder l’avance
          </Button>
          <Button type="button" variant="destructive" onClick={annuler} disabled={enCours}>
            {enCours && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            Annuler l’avance
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
