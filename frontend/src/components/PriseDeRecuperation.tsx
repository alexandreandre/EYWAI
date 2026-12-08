import { format } from 'date-fns';
import { fr } from 'date-fns/locale';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { formatQuantiteFr } from '@/lib/employeeAbsencesUtils';
import { phraseTotal, type ModePrise } from '@/lib/poseDeRecuperation';

/** « Journée », « Demi-journée » ou « Heures » : le choix se voit avant les dates. */
export function ChoixDePrise<T extends string>({
  choix,
  mode,
  onChange,
}: {
  choix: readonly { valeur: T; libelle: string }[];
  mode: T;
  onChange: (m: T) => void;
}) {
  return (
    <div className="grid gap-2" data-testid="choix-de-prise">
      <Label id="choix-de-prise">Combien de temps par jour ?</Label>
      <div role="group" aria-labelledby="choix-de-prise" className="grid grid-cols-3 gap-2">
        {choix.map(({ valeur, libelle }) => (
          <Button
            key={valeur}
            type="button"
            variant={mode === valeur ? 'default' : 'outline'}
            aria-pressed={mode === valeur}
            onClick={() => onChange(valeur)}
          >
            {libelle}
          </Button>
        ))}
      </div>
    </div>
  );
}

/** Les jours choisis, les heures de chacun, et le total retiré du compteur. */
export function JoursDeRecuperation({
  mode,
  jours,
  heures,
  tapees,
  journeeEnHeures,
  onTaper,
  croix,
}: {
  mode: ModePrise;
  jours: readonly Date[];
  heures: Readonly<Record<string, number | null>>;
  tapees: Readonly<Record<string, string>>;
  /** Faux : une journée se compte au réglage de la société, on ne l'annonce pas en heures. */
  journeeEnHeures: boolean;
  onTaper: (iso: string, valeur: string) => void;
  croix: (jour: Date) => React.ReactNode;
}) {
  const heuresAffichees = mode !== 'journee' || journeeEnHeures;
  return (
    <div className="space-y-1 rounded-md border p-2" data-testid="jours-de-recuperation">
      {[...jours]
        .sort((a, b) => a.getTime() - b.getTime())
        .map((jour) => {
          const iso = format(jour, 'yyyy-MM-dd');
          const nom = format(jour, 'EEEE d MMMM', { locale: fr });
          return (
            <div key={iso} className="flex items-center justify-between gap-2">
              <span className="text-sm capitalize">{nom}</span>
              <span className="flex items-center gap-1">
                {mode === 'heures' ? (
                  <>
                    <Input
                      type="number"
                      min={0.25}
                      max={12}
                      step={0.25}
                      inputMode="decimal"
                      aria-label={`Heures du ${nom}`}
                      className="h-8 w-20 text-right tabular-nums"
                      value={tapees[iso] ?? ''}
                      onChange={(e) => onTaper(iso, e.target.value)}
                    />
                    <span className="text-sm text-muted-foreground">h</span>
                  </>
                ) : (
                  <span className="text-sm tabular-nums text-muted-foreground">
                    {heuresAffichees ? formatQuantiteFr(heures[iso] ?? 0, 'h') : 'Journée'}
                  </span>
                )}
                {croix(jour)}
              </span>
            </div>
          );
        })}
      {heuresAffichees && (
        <p className="text-sm font-medium" data-testid="total-de-recuperation">
          {phraseTotal(mode, heures)}
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        {mode === 'journee'
          ? 'Le jour est posé au planning et le salaire est maintenu.'
          : 'Ne touchez pas aux heures du calendrier : la journée reste entière, seules ces heures sont retirées du compteur.'}
      </p>
    </div>
  );
}
