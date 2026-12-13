import { useEffect, useMemo, useState } from 'react';
import { pourEmployes } from '@/lib/messagesSaisie';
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
import { Input } from '@/components/ui/input';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group';
import { ToastAction } from '@/components/ui/toast';
import { Loader2, Undo2 } from 'lucide-react';
import * as calendarApi from '@/api/calendar';
import { poserModelePermanent } from '@/api/schedulePlans';
import { dateFr, debutDeLaSuite, premierDuMois } from '@/lib/planningPermanent';
import { useToast } from '@/components/ui/use-toast';
import { runCalendarBatch } from '@/lib/calendarBatch';
import { restoreCalendarSnapshots, type CalendarUndoSnapshot } from '@/lib/calendarBulkUndo';
import {
  buildActualEntriesFromWeekConfig,
  buildPlannedEntriesFromWeekConfig,
  type ApplyModelTarget,
  type ApplyModelWeekConfig,
} from '@/lib/applyWeekModel';
import {
  computePlanningWeeks,
  planningWeekDays,
  planningWeekLabel,
  planningWeekIsoNumber,
} from '@/lib/planningWeeks';
import type { EmployeeCalendarOverviewRow } from '@/lib/schedulesOverview';
import { loadSavedWeekTemplates, saveWeekTemplate, type SavedWeekTemplate } from '@/lib/weekTemplateStorage';
import { useCompany } from '@/contexts/CompanyContext';
import type { WeekTemplate } from '@/hooks/useCalendar';
import type { DayConfig, WeekConfig } from './types';
import { MESSAGE_MODELE_VIDE, jourDuModeleAvecHeures, semaineDuModele } from '@/lib/weekTemplateDays';
import { ChampHeuresNombre } from './ChampHeures';
import { calendarSaveFailureMessage } from '@/lib/calendarSaveFeedback';
import { typesDUnModeleDeSemaine } from '@/lib/calendarTypes';
import { accord, pluriel } from '@/lib/pluriel';

const TIER_LABELS: Record<string, string> = {
  high: '37h',
  low: '32h',
  neutral: 'Neutre',
};

const INITIAL_DAY: DayConfig = { type: 'travail', hours: 8 };
const WEEKEND_DAY: DayConfig = { type: 'weekend', hours: 0 };
const MONTH_SCOPE = 'month';
const PERMANENT_SCOPE = 'permanent';

const createInitialWeek = (): WeekConfig => ({
  monday: { ...INITIAL_DAY },
  tuesday: { ...INITIAL_DAY },
  wednesday: { ...INITIAL_DAY },
  thursday: { ...INITIAL_DAY },
  friday: { ...INITIAL_DAY },
  saturday: { ...WEEKEND_DAY },
  sunday: { ...WEEKEND_DAY },
});

/** Un jour absent du modèle vaut 0 h (retour du 10/11), jamais les 8 h de l'écran. */
function weekTemplateToWeekConfig(template: WeekTemplate): WeekConfig {
  return semaineDuModele(template);
}

function totalSemaine(week: WeekConfig): number {
  const total = Object.values(week).reduce(
    (somme, jour) => somme + (jour.type === 'travail' ? Number(jour.hours) || 0 : 0),
    0,
  );
  return Math.round(total * 100) / 100;
}

type SavedWeekTemplateWithConfig = SavedWeekTemplate & { weekConfig: WeekConfig };

interface ApplyModelDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  selectedEmployeeIds: string[];
  /** Équipe commune des salariés sélectionnés (filtre modèles par équipe). */
  employeeTeamId?: string | null;
  year: number;
  month: number;
  /** Semaine affichée dans la vue planning (0-based). */
  viewWeekIndex: number;
  overviewRows: EmployeeCalendarOverviewRow[];
  onApplied: () => void;
}

export function ApplyModelDialog({
  open,
  onOpenChange,
  selectedEmployeeIds,
  employeeTeamId,
  year,
  month,
  viewWeekIndex,
  overviewRows,
  onApplied,
}: ApplyModelDialogProps) {
  const { toast } = useToast();
  const { activeCompany } = useCompany();
  const companyId = activeCompany?.company_id ?? '';
  const weeks = useMemo(() => computePlanningWeeks(year, month), [year, month]);
  const clampedViewWeek = Math.min(Math.max(viewWeekIndex, 0), Math.max(weeks.length - 1, 0));

  const [weekConfig, setWeekConfig] = useState<WeekConfig>(createInitialWeek);
  // Le mois entier par défaut (séance du 04/12) : « cette semaine » obligeait
  // à repasser semaine par semaine.
  const [applyScope, setApplyScope] = useState(MONTH_SCOPE);
  const [isApplying, setIsApplying] = useState(false);
  const [applyTarget, setApplyTarget] = useState<ApplyModelTarget>('planned');
  const [savedTemplates, setSavedTemplates] = useState<SavedWeekTemplateWithConfig[]>([]);
  // Modèle choisi : dit à l'écran, pour ne jamais appliquer en croyant
  // appliquer un modèle la semaine par défaut (8 h/jour).
  const [modeleChoisi, setModeleChoisi] = useState<string | null>(null);
  const [templateName, setTemplateName] = useState('');

  useEffect(() => {
    if (!open) return;
    setApplyScope(MONTH_SCOPE);
  }, [open]);

  useEffect(() => {
    if (!open) return;
    setWeekConfig(createInitialWeek());
    setModeleChoisi(null);
  }, [open]);

  useEffect(() => {
    if (!open || !companyId) return;
    let cancelled = false;
    loadSavedWeekTemplates(companyId, employeeTeamId)
      .then((rows) => {
        if (cancelled) return;
        setSavedTemplates(
          rows.map((t) => ({
            ...t,
            weekConfig: weekTemplateToWeekConfig(t.template),
          })),
        );
      })
      .catch(() => {
        if (!cancelled) setSavedTemplates([]);
      });
    return () => {
      cancelled = true;
    };
  }, [open, companyId, employeeTeamId]);

  const permanent = applyScope === PERMANENT_SCOPE;
  const isMonthScope = applyScope === MONTH_SCOPE || permanent;
  const scopeWeekIndex = isMonthScope
    ? clampedViewWeek
    : Number(applyScope.replace('week-', ''));
  const scopedDays = isMonthScope
    ? undefined
    : planningWeekDays(weeks[scopeWeekIndex] ?? []);
  const scopeLabel = isMonthScope
    ? 'le mois entier'
    : `la semaine ${planningWeekLabel(weeks[scopeWeekIndex] ?? [])}`;

  const updateDayConfig = (
    day: keyof WeekConfig,
    field: 'type' | 'hours',
    value: string | number,
  ) => {
    setWeekConfig((prev) => ({
      ...prev,
      // Des heures font un jour travaillé ; 0, un jour non travaillé (04/12 :
      // la case d'un jour « Week-end » était grisée, impossible d'y mettre 8).
      [day]:
        field === 'hours'
          ? jourDuModeleAvecHeures(prev[day], Number(value) || 0)
          : { ...prev[day], type: String(value) },
    }));
    setModeleChoisi(null);
  };
  const semaineVide = totalSemaine(weekConfig) <= 0;
  // Un planning permanent suit un modèle de la bibliothèque : changer le modèle
  // plus tard doit changer la suite.
  const modelePermanent = savedTemplates.find((t) => t.id && t.id === modeleChoisi);
  const permanentSansModele = permanent && !modelePermanent;
  const suite = debutDeLaSuite(year, month, new Date());

  const restoreModel = async (snapshots: CalendarUndoSnapshot[]) => {
    try {
      await restoreCalendarSnapshots(snapshots, year, month);
      toast({ title: 'Action annulée', description: 'L’état précédent a été restauré.' });
      onApplied();
    } catch (error) {
      toast({ title: 'Annulation non confirmée', description: calendarSaveFailureMessage(error), variant: 'destructive' });
      onApplied();
    }
  };

  const handleApply = async () => {
    if (selectedEmployeeIds.length === 0) return;
    setIsApplying(true);
    try {
      const writePlanned = applyTarget === 'planned' || applyTarget === 'both';
      const writeActual = applyTarget === 'actual' || applyTarget === 'both';

      const snapshots: CalendarUndoSnapshot[] = [];
      const tasks = selectedEmployeeIds.map((id) => async () => {
        const before = (await calendarApi.getCalendarSnapshot(id, year, month, { companyId })).data;
        const line = overviewRows.find((row) => row.employee.id === id);
        const planned = writePlanned ? buildPlannedEntriesFromWeekConfig(year, month, weekConfig, line?.isForfaitJour ?? false, {
          existing: before.calendrier_prevu, onlyDays: scopedDays, dernierJour: line?.dernierJourContrat ?? null,
          premierJour: line?.premierJourContrat ?? null, garderLesJoursPoses: permanent,
        }) : undefined;
        const actual = writeActual ? buildActualEntriesFromWeekConfig(year, month, weekConfig, line?.isForfaitJour ?? false, {
          existing: before.calendrier_reel, planned: planned ?? before.calendrier_prevu,
          onlyDays: scopedDays, dernierJour: line?.dernierJourContrat ?? null,
          premierJour: line?.premierJourContrat ?? null,
        }) : undefined;
        const saved = await calendarApi.saveCalendar(id, year, month, {
          expected_revision: before.revision, calendrier_prevu: planned, calendrier_reel: actual,
        }, { companyId });
        snapshots.push({ id, companyId, expectedRevision: saved.data.revision,
          planned: writePlanned ? before.calendrier_prevu : undefined,
          actual: writeActual ? before.calendrier_reel : undefined,
        });
      });
      await runCalendarBatch(tasks);
      const count = selectedEmployeeIds.length;
      if (permanent && modelePermanent?.id) {
        const pose = await poserModelePermanent({
          employee_ids: selectedEmployeeIds,
          template_id: modelePermanent.id,
          depuis: premierDuMois(year, month),
        });
        toast({
          title: 'Modèle assigné, sans fin',
          description: `« ${modelePermanent.name} » pour ${pourEmployes(count)} : ce mois, puis chaque mois (posé jusqu’au ${dateFr(pose.end_date)}, prolongé tout seul ensuite).${pose.plans_dates_gardes?.length ? ` Gardé : ${pose.plans_dates_gardes.join(', ')}.` : ''} Pour en changer, appliquez un autre modèle de la même façon.`,
        });
        onApplied();
        onOpenChange(false);
        return;
      }
      const toastCopy =
        applyTarget === 'actual'
          ? {
              title: 'Heures faites appliquées',
              description: `Heures faites posées sur ${scopeLabel} pour ${pourEmployes(count)}.`,
            }
          : applyTarget === 'both'
            ? {
                title: 'Modèle appliqué',
                description: `Heures prévues et faites posées sur ${scopeLabel} pour ${pourEmployes(count)}.`,
              }
            : {
                title: 'Modèle appliqué',
                description: `Planning prévu appliqué sur ${scopeLabel} pour ${pourEmployes(count)}.`,
              };

      toast({
        ...toastCopy,
        action: (
          <ToastAction
            altText="Annuler l'application du modèle"
            onClick={() => void restoreModel(snapshots)}
          >
            <Undo2 className="mr-1 h-3.5 w-3.5" />
            Annuler
          </ToastAction>
        ),
      });
      onApplied();
      onOpenChange(false);
    } catch (err: unknown) {
      toast({ title: 'Application non confirmée', description: calendarSaveFailureMessage(err), variant: 'destructive' });
      onApplied();
    } finally {
      setIsApplying(false);
    }
  };

  const dayKeys = [
    'monday',
    'tuesday',
    'wednesday',
    'thursday',
    'friday',
    'saturday',
    'sunday',
  ] as const;
  const dayLabels: Record<(typeof dayKeys)[number], string> = {
    monday: 'Lundi',
    tuesday: 'Mardi',
    wednesday: 'Mercredi',
    thursday: 'Jeudi',
    friday: 'Vendredi',
    saturday: 'Samedi',
    sunday: 'Dimanche',
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>Appliquer un modèle de semaine</DialogTitle>
          <DialogDescription>
            {pluriel(selectedEmployeeIds.length, 'employé')} {accord(selectedEmployeeIds.length, 'sélectionné')} —{' '}
            {new Date(year, month - 1).toLocaleString('fr-FR', {
              month: 'long',
              year: 'numeric',
            })}
            . Les absences validées restent intactes.
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-4 py-2">
          <div className="space-y-2">
            <Label className="text-xs text-muted-foreground">Écrire dans</Label>
            <ToggleGroup
              type="single"
              value={applyTarget}
              onValueChange={(v) => {
                if (!v) return;
                setApplyTarget(v as ApplyModelTarget);
                // Les heures faites ne se posent pas d'avance.
                if (v === 'actual' && permanent) setApplyScope(MONTH_SCOPE);
              }}
              className="grid w-full grid-cols-3 border rounded-md"
            >
              <ToggleGroupItem value="planned" className="h-8 px-2 text-xs">
                Heures prévues
              </ToggleGroupItem>
              <ToggleGroupItem value="actual" className="h-8 px-2 text-xs">
                Heures faites
              </ToggleGroupItem>
              <ToggleGroupItem value="both" className="h-8 px-2 text-xs">
                Les deux
              </ToggleGroupItem>
            </ToggleGroup>
          </div>

          <div className="space-y-2">
            <Label className="text-xs text-muted-foreground">Appliquer à</Label>
            <Select
              value={applyScope}
              onValueChange={(v) => {
                setApplyScope(v);
                if (v === PERMANENT_SCOPE && applyTarget === 'actual') setApplyTarget('planned');
              }}
            >
              <SelectTrigger className="h-8">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {weeks.map((week, index) => {
                  const label = planningWeekLabel(week);
                  const isCurrent = index === clampedViewWeek;
                  const iso = planningWeekIsoNumber(year, month, week);
                  const nom = iso ? `S${iso}` : `Sem. ${index + 1}`;
                  return (
                    <SelectItem key={index} value={`week-${index}`}>
                      {isCurrent
                        ? `Cette semaine · ${label}`
                        : `${nom} · ${label}`}
                    </SelectItem>
                  );
                })}
                <SelectItem value={MONTH_SCOPE}>Mois entier</SelectItem>
                <SelectItem value={PERMANENT_SCOPE}>Ce mois et tous les suivants</SelectItem>
              </SelectContent>
            </Select>
            {permanent && (
              <p className="text-xs text-muted-foreground" data-testid="modele-permanent">
                {permanentSansModele
                  ? 'Choisissez un modèle de la bibliothèque ci-dessous (ou mémorisez cette semaine, en bas).'
                  : `À partir du ${dateFr(suite)}, les heures prévues suivent ce modèle chaque mois, sans le réassigner, jusqu’à la fin du contrat. Elles remplacent celles déjà posées. Les absences, l’activité partielle, l’école et les mois au bulletin validé ne changent pas.`}
              </p>
            )}
          </div>

          {savedTemplates.length > 0 && (
            <div className="space-y-2">
              <Label className="text-xs text-muted-foreground">
                Modèles entreprise (bibliothèque)
              </Label>
              <div className="flex flex-wrap gap-1">
                {savedTemplates.map((tpl) => (
                  <Button
                    key={tpl.id ?? tpl.name}
                    type="button"
                    variant={modeleChoisi === (tpl.id ?? tpl.name) ? 'default' : 'outline'}
                    size="sm"
                    className="h-7 text-xs"
                    aria-pressed={modeleChoisi === (tpl.id ?? tpl.name)}
                    onClick={() => {
                      setWeekConfig(tpl.weekConfig);
                      setModeleChoisi(tpl.id ?? tpl.name);
                    }}
                  >
                    {tpl.name}
                    {tpl.modulation_tier && tpl.modulation_tier !== 'neutral' && (
                      <span className="ml-1 text-muted-foreground">
                        ({TIER_LABELS[tpl.modulation_tier] ?? tpl.modulation_tier})
                      </span>
                    )}
                  </Button>
                ))}
              </div>
            </div>
          )}

          <p className="text-xs text-muted-foreground" data-testid="total-semaine-modele">
            {modeleChoisi
              ? `Modèle « ${savedTemplates.find((t) => (t.id ?? t.name) === modeleChoisi)?.name ?? ''} »`
              : 'Semaine saisie ci-dessous'}{' '}
            : {totalSemaine(weekConfig).toLocaleString('fr-FR')} h par semaine. Une case à 0 est un
            jour non travaillé ; des heures dans une case en font un jour travaillé.
          </p>
          {semaineVide && (
            <p className="text-xs font-medium text-amber-800 dark:text-amber-200" data-testid="modele-vide">
              {MESSAGE_MODELE_VIDE.replace(' Rien n’a été changé.', '')}
            </p>
          )}

          <div className="space-y-2 max-h-[40vh] overflow-y-auto pr-1">
            {dayKeys.map((day) => {
              const conf = weekConfig[day];
              return (
                <div
                  key={day}
                  className="grid grid-cols-[5rem_1fr_4rem] gap-2 items-center"
                >
                  <Label className="text-xs">{dayLabels[day]}</Label>
                  <Select
                    value={conf.type}
                    onValueChange={(v) => updateDayConfig(day, 'type', v)}
                  >
                    <SelectTrigger className="h-8">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {typesDUnModeleDeSemaine(conf.type).map((choix) => (
                        <SelectItem key={choix.value} value={choix.value}>
                          {choix.label}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <ChampHeuresNombre
                    aria-label={`Heures du ${dayLabels[day].toLowerCase()}`}
                    heures={conf.type === 'travail' ? conf.hours : 0}
                    onHeures={(heures) => updateDayConfig(day, 'hours', heures)}
                    className="h-8"
                  />
                </div>
              );
            })}
          </div>

          <div className="flex flex-wrap items-center gap-2 border-t pt-3">
            <Input
              className="h-8 w-40 text-xs"
              placeholder="Nom du modèle"
              value={templateName}
              onChange={(e) => setTemplateName(e.target.value)}
            />
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-8 text-xs"
              disabled={!templateName.trim()}
              onClick={async () => {
                // WeekTemplate stocke des chaînes ; saveWeekTemplate relit chaque
                // valeur par parseFloat(String(...)), le total et les jours
                // enregistrés sont donc identiques.
                // Les sept jours : un samedi travaillé n'est plus perdu.
                const heures = (j: DayConfig) => String(j.type === 'travail' ? j.hours : 0);
                const template = {
                  1: heures(weekConfig.monday),
                  2: heures(weekConfig.tuesday),
                  3: heures(weekConfig.wednesday),
                  4: heures(weekConfig.thursday),
                  5: heures(weekConfig.friday),
                  6: heures(weekConfig.saturday),
                  7: heures(weekConfig.sunday),
                };
                const next = await saveWeekTemplate(companyId, templateName, template);
                setSavedTemplates(
                  next.map((t) => ({
                    ...t,
                    weekConfig: weekTemplateToWeekConfig(t.template),
                  })),
                );
                const enregistre = next.find((t) => t.name === templateName.trim().slice(0, 40));
                if (enregistre?.id) setModeleChoisi(enregistre.id);
                setTemplateName('');
                toast({ title: 'Modèle enregistré' });
              }}
            >
              Mémoriser en bibliothèque
            </Button>
          </div>
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={isApplying}>
            Annuler
          </Button>
          <Button onClick={() => void handleApply()} disabled={isApplying || semaineVide || permanentSansModele}>
            {isApplying && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
            {permanent ? 'Appliquer chaque mois' : isMonthScope ? 'Appliquer au mois' : 'Appliquer à la semaine'}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
