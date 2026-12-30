import { useState } from 'react';

import { definirSoldeCet, type CetOverviewRow } from '@/api/cet';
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
import { useToast } from '@/hooks/use-toast';
import { getUserErrorMessage } from '@/lib/errorMessages';
import { lireNombre } from '@/lib/nombreSaisi';

type Props = {
  salarie: CetOverviewRow | null;
  onClose: () => void;
  onEnregistre: () => Promise<void> | void;
};

function moisCourant(aujourdhui = new Date()): string {
  return `${aujourdhui.getFullYear()}-${String(aujourdhui.getMonth() + 1).padStart(2, '0')}`;
}

/** Solde du CET saisi par la RH, solde de reprise compris (retour d'Elsa du 28/12). */
export function ModifierSoldeCetDialog({ salarie, onClose, onEnregistre }: Props) {
  const { toast } = useToast();
  const [jours, setJours] = useState(salarie ? String(salarie.balance_days).replace('.', ',') : '');
  const [mois, setMois] = useState(moisCourant());
  const [note, setNote] = useState('');
  const [enCours, setEnCours] = useState(false);

  const valeur = lireNombre(jours);
  const manque = !jours.trim()
    ? 'Indiquez le solde en jours, 0 s’il est vide.'
    : valeur === null
      ? 'Écrivez le solde en chiffres : 12 ou 12,5.'
      : valeur < 0
        ? 'Le solde ne peut pas être négatif.'
        : !/^\d{4}-\d{2}$/.test(mois)
          ? 'Choisissez le mois.'
          : mois > moisCourant()
            ? 'Le mois ne peut pas être à venir.'
            : null;

  const enregistrer = async () => {
    if (!salarie || valeur === null || manque) return;
    setEnCours(true);
    try {
      const [annee, m] = mois.split('-').map(Number);
      const res = await definirSoldeCet({
        employee_id: salarie.employee_id,
        jours: valeur,
        annee,
        mois: m,
        note: note.trim() || undefined,
      });
      toast({
        title: res.modifie ? 'Solde enregistré' : 'Solde inchangé',
        description: res.modifie
          ? `${salarie.first_name} ${salarie.last_name} : ${String(valeur).replace('.', ',')} j à fin ${String(m).padStart(2, '0')}/${annee}.`
          : 'Le compte avait déjà ce solde.',
      });
      await onEnregistre();
      onClose();
    } catch (e) {
      toast({
        title: 'Solde non enregistré',
        description: getUserErrorMessage(e, 'Réessayez.'),
        variant: 'destructive',
      });
    } finally {
      setEnCours(false);
    }
  };

  return (
    <Dialog open={salarie !== null} onOpenChange={(ouvert) => !ouvert && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            Modifier le solde{salarie ? ` de ${salarie.first_name} ${salarie.last_name}` : ''}
          </DialogTitle>
          <DialogDescription>
            Le solde saisi remplace l&apos;ancien. Il sert aussi au solde de départ du compte.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="cet-solde-jours">Solde en jours</Label>
            <Input
              id="cet-solde-jours"
              inputMode="decimal"
              value={jours}
              onChange={(e) => setJours(e.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="cet-solde-mois">À la fin du mois de</Label>
            <Input
              id="cet-solde-mois"
              type="month"
              max={moisCourant()}
              value={mois}
              onChange={(e) => setMois(e.target.value)}
            />
          </div>
          <div className="space-y-2 sm:col-span-2">
            <Label htmlFor="cet-solde-note">Motif (facultatif)</Label>
            <Input
              id="cet-solde-note"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="Ex. : solde repris de l’ancien logiciel"
            />
          </div>
        </div>
        <DialogFooter className="items-center gap-2">
          {manque ? <span className="text-sm text-muted-foreground sm:mr-auto">{manque}</span> : null}
          <Button variant="ghost" onClick={onClose}>
            Annuler
          </Button>
          <Button onClick={() => void enregistrer()} disabled={manque !== null || enCours}>
            Enregistrer
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
