import { useEffect, useState } from 'react';
import { Loader2 } from 'lucide-react';

import { telechargerFicheIndividuelle } from '@/api/exports';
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import {
  anneeCivile,
  douzeDerniersMois,
  messagePeriode,
  optionsParDefaut,
  type FormatFiche,
  type ModeFiche,
  type OptionsFiche,
} from '@/features/employee-detail/utils/ficheIndividuelle';
import { useEmployeesSummaryQuery } from '@/hooks/queries/useEmployeesQuery';

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Le salarié de la fiche ; absent (page Exports) : la fenêtre le fait choisir. */
  employeeId?: string | null;
}

/**
 * « Fiche individuelle » (lot L18 du 27/11/2026 ; modes, PDF et brouillons le
 * 04/12/2026, sur le modèle de Silae) : les 12 derniers mois ou une période
 * choisie, simple (brut, cotisations, net imposable, impôt, net payé, heures)
 * ou détaillée (chaque rubrique et chaque cotisation, base, taux, montants),
 * en Excel ou en PDF.
 */
export function FicheIndividuelleDialog({ open, onOpenChange, employeeId = null }: Props) {
  const [options, setOptions] = useState<OptionsFiche>(() => optionsParDefaut());
  const [salarie, setSalarie] = useState<string>(employeeId ?? '');
  const [enCours, setEnCours] = useState(false);
  const [erreur, setErreur] = useState<string | null>(null);
  const choisirLeSalarie = !employeeId;
  const salaries = useEmployeesSummaryQuery('all', open && choisirLeSalarie);

  useEffect(() => {
    if (!open) return;
    setErreur(null);
    setSalarie(employeeId ?? '');
  }, [open, employeeId]);

  const refus = choisirLeSalarie && !salarie ? 'Choisissez le salarié.' : messagePeriode(options);

  const telecharger = async () => {
    if (refus) return;
    setEnCours(true);
    setErreur(null);
    try {
      await telechargerFicheIndividuelle(salarie, options);
      onOpenChange(false);
    } catch (e) {
      setErreur(await messageDuServeur(e, 'La fiche n’a pas pu être préparée. Réessayez dans un instant.'));
    } finally {
      setEnCours(false);
    }
  };

  const listeDesSalaries = [...(salaries.data ?? [])].sort((a, b) =>
    `${a.last_name} ${a.first_name}`.localeCompare(`${b.last_name} ${b.first_name}`, 'fr'),
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg" data-testid="fiche-individuelle-fenetre">
        <DialogHeader>
          <DialogTitle>Fiche individuelle</DialogTitle>
          <DialogDescription>
            Les bulletins du salarié mois par mois et le total de la période, lus sur ses bulletins Martine.
            Les mois sans bulletin apparaissent vides, avec la mention « mois non payé dans Martine ».
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          {choisirLeSalarie ? (
            <div className="space-y-1">
              <Label htmlFor="fiche-salarie">Salarié</Label>
              <Select value={salarie} onValueChange={setSalarie}>
                <SelectTrigger id="fiche-salarie" data-testid="fiche-salarie">
                  <SelectValue placeholder={salaries.isLoading ? 'Chargement des salariés…' : 'Choisir un salarié'} />
                </SelectTrigger>
                <SelectContent>
                  {listeDesSalaries.map((e) => (
                    <SelectItem key={e.id} value={e.id}>
                      {e.last_name.toUpperCase()} {e.first_name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {salaries.isError ? (
                <p className="text-sm text-destructive">La liste des salariés n’a pas pu être chargée.</p>
              ) : null}
            </div>
          ) : null}

          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-sm font-medium">Période</span>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => setOptions((o) => ({ ...o, ...douzeDerniersMois() }))}
              >
                12 derniers mois
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => setOptions((o) => ({ ...o, ...anneeCivile() }))}
              >
                Année civile
              </Button>
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-1">
                <Label htmlFor="fiche-debut">Premier mois</Label>
                <Input
                  id="fiche-debut"
                  type="month"
                  value={options.debut}
                  onChange={(e) => setOptions((o) => ({ ...o, debut: e.target.value }))}
                />
              </div>
              <div className="space-y-1">
                <Label htmlFor="fiche-fin">Dernier mois</Label>
                <Input
                  id="fiche-fin"
                  type="month"
                  value={options.fin}
                  onChange={(e) => setOptions((o) => ({ ...o, fin: e.target.value }))}
                />
              </div>
            </div>
          </div>

          <div className="space-y-2">
            <span className="text-sm font-medium">Contenu</span>
            <RadioGroup
              value={options.mode}
              onValueChange={(mode) => setOptions((o) => ({ ...o, mode: mode as ModeFiche }))}
              className="space-y-1"
            >
              <label className="flex items-start gap-2 text-sm">
                <RadioGroupItem value="simple" id="fiche-simple" className="mt-0.5" />
                <span>
                  <strong>Simple</strong> : brut et ses rubriques, cotisations, net imposable, impôt, net payé,
                  heures, et le salaire de référence de l’indemnité de départ.
                </span>
              </label>
              <label className="flex items-start gap-2 text-sm">
                <RadioGroupItem value="detaille" id="fiche-detaille" className="mt-0.5" data-testid="fiche-mode-detaille" />
                <span>
                  <strong>Détaillé</strong> : en plus, chaque ligne du brut et chaque cotisation avec sa base, ses
                  taux et ses montants, mois par mois, et leur total sur la période (pour vérifier un solde de
                  tout compte).
                </span>
              </label>
            </RadioGroup>
          </div>

          <div className="space-y-2">
            <span className="text-sm font-medium">Format</span>
            <RadioGroup
              value={options.format}
              onValueChange={(format) => setOptions((o) => ({ ...o, format: format as FormatFiche }))}
              className="flex gap-4"
            >
              <label className="flex items-center gap-2 text-sm">
                <RadioGroupItem value="xlsx" id="fiche-xlsx" />
                Excel (pour refaire les calculs)
              </label>
              <label className="flex items-center gap-2 text-sm">
                <RadioGroupItem value="pdf" id="fiche-pdf" data-testid="fiche-format-pdf" />
                PDF
              </label>
            </RadioGroup>
          </div>

          <label className="flex items-start gap-2 text-sm">
            <Checkbox
              checked={options.brouillons}
              onCheckedChange={(coche) => setOptions((o) => ({ ...o, brouillons: coche === true }))}
              className="mt-0.5"
              data-testid="fiche-brouillons"
            />
            <span>
              Compter les bulletins en brouillon (non validés)
              <span className="block text-xs text-muted-foreground">
                {options.brouillons
                  ? 'Ils sont comptés et marqués « brouillon, non validé » : leurs montants peuvent encore changer.'
                  : 'Seuls les bulletins validés sont comptés ; un mois en brouillon est marqué « brouillon, non compté ».'}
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
            data-testid="fiche-telecharger"
          >
            {enCours ? <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden /> : null}
            Télécharger
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
