import { useEffect, useRef, useState } from 'react';
import { ChampDecimal } from '@/components/ChampDecimal';
import { Label } from '@/components/ui/label';
import * as saisiesApi from '@/api/saisies';
import { formaterEuros } from '@/lib/brutDureeHebdo';
import { MAJORATION_PAR_DEFAUT, montantDuRachat, type ValeurDuJourRachete } from './rachatDeJours';

interface Props {
  /** Le salarié choisi ; null : aucun, ou plusieurs. */
  employeeId: string | null;
  jours: number | '';
  onJours: (jours: number | '') => void;
  onMontant: (montant: number) => void;
  /** Vrai ou faux une fois la fiche lue ; null avant, ou si elle n'a pas pu l'être. */
  onAuForfaitJours: (auForfait: boolean | null) => void;
}

/** Nombre de jours et majoration : le montant se calcule, et reste modifiable. */
export function BlocRachatDeJours({ employeeId, jours, onJours, onMontant, onAuForfaitJours }: Props) {
  const [majoration, setMajoration] = useState<number | ''>(MAJORATION_PAR_DEFAUT);
  const [valeur, setValeur] = useState<ValeurDuJourRachete | null>(null);
  const [echec, setEchec] = useState(false);
  const rappels = useRef({ onMontant, onAuForfaitJours });
  rappels.current = { onMontant, onAuForfaitJours };

  useEffect(() => {
    setValeur(null);
    setEchec(false);
    rappels.current.onAuForfaitJours(null);
    if (!employeeId) return;
    let actif = true;
    saisiesApi
      .getValeurDuJourRachete(employeeId)
      .then(({ data }) => {
        if (!actif) return;
        setValeur(data);
        rappels.current.onAuForfaitJours(data.au_forfait_jours);
      })
      .catch(() => actif && setEchec(true));
    return () => {
      actif = false;
    };
  }, [employeeId]);

  useEffect(() => {
    const montant = montantDuRachat(jours, valeur?.valeur_jour, majoration);
    if (montant != null) rappels.current.onMontant(montant);
  }, [jours, majoration, valeur]);

  return (
    <div className="grid gap-1.5 rounded-md border p-3" data-testid="rachat-de-jours">
      <div className="grid grid-cols-2 gap-3">
        <div className="grid gap-1.5">
          <Label htmlFor="jours_rachetes">Nombre de jours</Label>
          <ChampDecimal id="jours_rachetes" value={jours} onValeur={onJours} placeholder="Ex. 3" />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="majoration_rachat">Majoration (%)</Label>
          <ChampDecimal id="majoration_rachat" value={majoration} onValeur={setMajoration} placeholder="10" />
        </div>
      </div>
      {!employeeId && <p className="text-xs text-muted-foreground">Choisissez un seul salarié : le montant se calcule sur son salaire.</p>}
      {valeur && !valeur.au_forfait_jours && (
        <p className="text-xs text-destructive" role="alert">
          Ce salarié n’est pas au forfait jours : il n’a pas de jours à racheter.
        </p>
      )}
      {valeur?.valeur_jour != null && (
        <p className="text-xs text-muted-foreground">
          Un jour vaut {formaterEuros(valeur.valeur_jour)} € avant majoration. Le montant reste modifiable.
        </p>
      )}
      {(echec || (valeur?.au_forfait_jours && valeur.valeur_jour == null)) && (
        <p className="text-xs text-muted-foreground">Prix d’un jour introuvable : tapez le montant, majoration comprise.</p>
      )}
      {majoration !== '' && majoration < MAJORATION_PAR_DEFAUT && (
        <p className="text-xs text-destructive">La loi veut une majoration d’au moins {MAJORATION_PAR_DEFAUT} %.</p>
      )}
      <p className="text-xs text-muted-foreground">
        Il faut un avenant signé avec le salarié, à refaire chaque année.
      </p>
    </div>
  );
}
