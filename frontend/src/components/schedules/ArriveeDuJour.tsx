import type { ActualHoursData } from '@/api/calendar';
import { affichageArrondi } from '@/lib/arrondiDuJour';
import { libelleArrivee } from '@/lib/horairesDuJour';
import { cn } from '@/lib/utils';

/**
 * Sous les heures d'un jour : l'arrivée ; pour un relevé arrondi, les heures
 * pointées, dessous les heures arrondies, et le retard (demande d'Elsa, 03/12).
 */
export function ArriveeDuJour({
  jour,
  className,
}: {
  jour: ActualHoursData | undefined;
  className?: string;
}) {
  const arrondi = affichageArrondi(jour);
  const classes = cn('text-[10px] tabular-nums leading-tight text-muted-foreground', className);
  if (!arrondi) {
    const arrivee = libelleArrivee(jour);
    return arrivee ? (
      <p className={classes} data-testid="arrivee-du-jour">
        {arrivee}
      </p>
    ) : null;
  }
  return (
    <div className={classes} title={arrondi.detail} data-testid="arrivee-du-jour">
      {arrondi.pointe && <p data-testid="heures-pointees">Pointé {arrondi.pointe}</p>}
      {arrondi.arrondi && (
        <p className="font-medium text-foreground" data-testid="heures-arrondies">
          Arrondi {arrondi.arrondi}
        </p>
      )}
      {arrondi.garde && <p data-testid="heures-non-arrondies">{arrondi.garde}</p>}
      {arrondi.retard && (
        <p
          className="mt-0.5 inline-block rounded bg-red-100 px-1 font-semibold text-red-800"
          data-testid="retard"
        >
          {arrondi.retard}
        </p>
      )}
    </div>
  );
}
