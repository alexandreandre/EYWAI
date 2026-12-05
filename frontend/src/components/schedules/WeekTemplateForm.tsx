import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import { Checkbox } from '@/components/ui/checkbox';
import { Loader2, Save, ArrowRight } from 'lucide-react';
import type { WeekTemplate } from '@/hooks/useCalendar';
import { JOURS_MODELE_SEMAINE, etatDesBoutonsDuModele, modeleVide } from '@/lib/weekTemplateDays';
import { ChampHeuresTexte } from '@/components/schedules/ChampHeures';

interface WeekTemplateFormProps {
  template: WeekTemplate;
  setTemplate: React.Dispatch<React.SetStateAction<WeekTemplate>>;
  onApply: () => void;
  onApplyAndSave: () => void;
  isSaving: boolean;
  /** Le mois affiché est chargé : avant, rien ne peut s'y appliquer. */
  moisPret: boolean;
  /** Le mois n'a pas pu être lu. */
  moisEnErreur?: boolean;
  isForfaitJour?: boolean;
}

export function WeekTemplateForm({
  template,
  setTemplate,
  onApply,
  onApplyAndSave,
  isSaving,
  moisPret,
  moisEnErreur = false,
  isForfaitJour = false,
}: WeekTemplateFormProps) {
  const days = JOURS_MODELE_SEMAINE;
  // Un modèle vide passait tout le mois en « Week-end » (04/12) : il ne
  // s'applique pas, et l'écran dit quoi faire.
  const vide = modeleVide(template);
  // Juste après un changement de mois, les boutons étaient cliquables et ne
  // faisaient rien (e2e du 04/12) : grisés, avec la raison, tant que le mois
  // n'est pas chargé.
  const boutons = etatDesBoutonsDuModele({ moisPret, moisEnErreur, enregistrement: isSaving, vide });

  const handleInputChange = (dayKey: number, value: string) => {
    setTemplate((prev) => ({ ...prev, [dayKey]: value }));
  };

  const handleCheckboxChange = (dayKey: number, checked: boolean) => {
    setTemplate((prev) => ({ ...prev, [dayKey]: checked ? '1' : '0' }));
  };

  return (
    <Card className="mb-4 bg-muted/40">
      <CardHeader className="pb-2">
        <CardTitle className="text-base">Modèle de semaine type</CardTitle>
        <CardDescription className="text-xs">
          {isForfaitJour
            ? 'Cochez les jours prévus, puis appliquez-les à tout le mois.'
            : 'Définissez les heures prévues, puis appliquez-les à tout le mois.'}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col md:flex-row items-center gap-4">
        <div className="grid grid-cols-4 sm:grid-cols-7 gap-3 flex-grow">
          {days.map((day) => (
            <div key={day.key} className="grid gap-1.5">
              <Label htmlFor={`template-day-${day.key}`} className="text-xs">
                {day.label}
              </Label>
              {isForfaitJour ? (
                <div className="flex items-center gap-2 h-9 px-3 border rounded-md bg-background">
                  <Checkbox
                    id={`template-day-${day.key}`}
                    checked={template[day.key] === '1'}
                    onCheckedChange={(checked) =>
                      handleCheckboxChange(day.key, checked === true)
                    }
                    className="h-4 w-4"
                  />
                  <label
                    htmlFor={`template-day-${day.key}`}
                    className="text-xs cursor-pointer flex-1"
                  >
                    Jour prévu
                  </label>
                </div>
              ) : (
                <ChampHeuresTexte
                  id={`template-day-${day.key}`}
                  placeholder="h"
                  aria-label={`Heures du ${day.label.toLowerCase()}`}
                  valeur={template[day.key] || ''}
                  onValeur={(texte) => handleInputChange(day.key, texte)}
                  className="h-9"
                />
              )}
            </div>
          ))}
        </div>

        {boutons.message && (
          <p
            className="max-w-[16rem] text-xs text-amber-800 dark:text-amber-200"
            data-testid={moisPret ? 'modele-vide' : 'modele-mois-pas-pret'}
            role="status"
          >
            {!moisPret && !moisEnErreur && <Loader2 className="mr-1 inline h-3 w-3 animate-spin" />}
            {boutons.message}
          </p>
        )}
        <Button
          onClick={onApplyAndSave}
          disabled={!boutons.actifs}
          className="w-full md:w-auto mt-4 md:mt-0"
        >
          {isSaving ? (
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          ) : (
            <Save className="mr-2 h-4 w-4" />
          )}
          Appliquer et enregistrer
        </Button>
        <Button
          onClick={onApply}
          disabled={!boutons.actifs}
          variant="outline"
          className="w-full md:w-auto mt-4 md:mt-0"
        >
          <ArrowRight className="mr-2 h-4 w-4" />
          Appliquer au mois
        </Button>
      </CardContent>
    </Card>
  );
}
