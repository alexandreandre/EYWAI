import { useMemo, useState, type ReactNode } from "react";
import { useCasesVoisines } from "@/components/schedules/useCasesVoisines";
import { LignePeriodeDuBulletin } from '@/features/payroll/components/LignePeriodeDuBulletin';
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { getAbsencesForEmployee } from "@/api/absences";
import { CalendarDays, ChevronLeft, ChevronRight, Grid3x3, Loader2, Save, Sparkles, Trash2, Upload } from "lucide-react";
import { ViderCalendrierDialog } from "@/components/schedules/ViderCalendrierDialog";
import { CopierUnMoisDialog } from "@/components/schedules/CopierUnMoisDialog";
import { invaliderApresAbsence } from "@/lib/invalidationsAbsences";
import { AbsenceRequestModal } from "@/components/AbsenceRequestModal";
import { useRecuperationAuCalendrier } from "@/hooks/useRecuperationAuCalendrier";
import { BoutonPoserRecuperation } from "@/components/schedules/BoutonPoserRecuperation";
import { CalendarDayCell } from "@/components/CalendarDayCell";
import { CalendarAbsencesHint } from "@/components/employee-detail/CalendarAbsencesHint";
import { CalendarEntryHelp } from '@/components/schedules/CalendarEntryHelp';
import { CalendarSyncNotice } from '@/components/schedules/CalendarSyncNotice';
import { CalendarKpiBand } from "@/components/employee-detail/CalendarKpiBand";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { BulkActionPanel } from "@/features/employee-detail/components/calendar/BulkActionPanel";
import { WeekTemplateForm } from "@/features/employee-detail/components/calendar/WeekTemplateForm";
import { YearCalendarView } from "@/features/employee-detail/components/calendar/YearCalendarView";
import { AssistedFillDialog } from "@/components/schedules/assisted-fill/AssistedFillDialog";
import { PointageImportDialog } from "@/components/schedules/assisted-fill/PointageImportDialog";
import { PointageImportBanner } from "@/components/schedules/assisted-fill/PointageImportBanner";
import { usePointageImportJobs, type PointageImportJob } from "@/hooks/usePointageImportJobs";
import type { Employee } from "@/features/employee-detail/types";
import type { WeekTemplate, useCalendar } from "@/hooks/useCalendar";
import type { SaisieGroupee } from "@/components/ScheduleModal";
import { useMoisDePaieEnCours } from "@/features/payroll/hooks/useMoisDePaie";
import { phrasesMoisDePaie } from "@/features/payroll/utils/ecartMoisDePaie";

/** Valeurs fournies par useCalendar, relayées telles quelles par la fiche salarié. */
type CalendarHook = ReturnType<typeof useCalendar>;

interface CalendarTabProps {
  employee: Employee;
  employeeId: string;
  activeCompanyId: string;
  isForfaitJour: boolean;
  calendarView: "month" | "year";
  setCalendarView: (v: "month" | "year") => void;
  selectedDate: { year: number; month: number };
  setSelectedDate: (d: { year: number; month: number }) => void;
  plannedCalendar: CalendarHook["plannedCalendar"];
  actualHours: CalendarHook["actualHours"];
  joursEnConflit: CalendarHook["joursEnConflit"];
  isCalendarLoading: boolean;
  /** Le mois affiché est chargé (`useCalendar`) : avant, le modèle ne s'applique pas. */
  isMonthDataReady: boolean;
  isSaving: boolean;
  saveAllCalendarData: () => void;
  updateDayData: CalendarHook["updateDayData"];
  weekTemplate: WeekTemplate;
  setWeekTemplate: React.Dispatch<React.SetStateAction<WeekTemplate>>;
  applyWeekTemplate: () => void;
  applyWeekTemplateAndSave: () => void;
  selectedDays: number[];
  handleDaySelection: CalendarHook["handleDaySelection"];
  bulkUpdateDays: (data: SaisieGroupee) => void;
  bulkUpdateDaysAndSave: (data: SaisieGroupee) => void;
  updateSelection: (mode: "all" | "weekdays" | "none") => void;
  isDirty: boolean;
  monthCompletionStatus: string;
  /** Le salarié pointe sur la période (`useCalendar`) ; absent : règle stricte. */
  pointe?: boolean;
  /** Entrée dans le mois : avant, les cases sont « Hors contrat ». */
  premierJourContrat?: number | null;
  /** Premier jour jugé (entrée ou début de la paie Martine) : avant, rien n'est « à saisir ». */
  premierJourJuge?: number | null;
  /** « Jours avant le 21/09/2026 : payés par l'ancien logiciel… », si la bascule touche le mois. */
  phraseBascule?: string | null;
  /** Sortie dans le mois : après, les cases sont grisées. */
  dernierJourContrat?: number | null;
  copyMonthPlanned: CalendarHook["copyMonthPlanned"];
  apercuCopieDuMois: CalendarHook["apercuCopieDuMois"];
  copyPlannedToActualForDay: (day: number) => void;
  bulkCopyPlannedToActual: () => void;
  isCopyingPrevMonth: boolean;
  reloadCalendar: () => void;
  calendarLoadError?: boolean;
  calendarSaveError?: string | null;
}

export function EmployeeDetailCalendarTab(props: CalendarTabProps) {
  const {
    employee,
    employeeId,
    activeCompanyId,
    isForfaitJour,
    calendarView,
    setCalendarView,
    selectedDate,
    setSelectedDate,
    plannedCalendar,
    actualHours,
    joursEnConflit,
    isCalendarLoading,
    isMonthDataReady,
    isSaving,
    saveAllCalendarData,
    updateDayData,
    weekTemplate,
    setWeekTemplate,
    applyWeekTemplate,
    applyWeekTemplateAndSave,
    selectedDays,
    handleDaySelection,
    bulkUpdateDays,
    bulkUpdateDaysAndSave,
    updateSelection,
    isDirty,
    monthCompletionStatus,
    pointe = true,
    premierJourContrat = null,
    premierJourJuge = null,
    phraseBascule = null,
    dernierJourContrat = null,
    copyMonthPlanned,
    apercuCopieDuMois,
    copyPlannedToActualForDay,
    bulkCopyPlannedToActual,
    isCopyingPrevMonth,
    reloadCalendar,
    calendarLoadError,
    calendarSaveError,
  } = props;
  const [copieOuverte, setCopieOuverte] = useState(false);
  // La paie en cours, en tête du calendrier ; un autre mois affiché se voit.
  const paieEnCours = useMoisDePaieEnCours();
  const moisDePaie = phrasesMoisDePaie(selectedDate, paieEnCours);

  const casesVoisines = useCasesVoisines({
    employeeId,
    annee: selectedDate.year,
    mois: selectedDate.month,
    actif: calendarView === 'month',
    isForfaitJour,
    isDirty,
    ouvrirMois: setSelectedDate,
  });

  // Absences validées du salarié : mêmes clé/donnée que CalendarAbsencesHint
  // (React Query dédoublonne) — alimente les compteurs calendaires
  // (tuile Arrêts, vue année, JTC).
  const { data: employeeAbsences } = useQuery({
    queryKey: ['employee-absences-calendar', employeeId],
    queryFn: async () => {
      const res = await getAbsencesForEmployee(employeeId);
      return res.data;
    },
    enabled: Boolean(employeeId),
    staleTime: 60_000,
  });

  // « Récup » au calendrier (retour d'Elsa du 16/11) : même pose et même garde
  // que le tiroir du calendrier commun et la vue Planning (crochet partagé).
  const queryClient = useQueryClient();
  const recup = useRecuperationAuCalendrier({
    employeeId,
    annee: selectedDate.year,
    mois: selectedDate.month,
    isForfaitJour,
    calendrierNonEnregistre: isDirty,
    onPosee: reloadCalendar,
  });

  const [assistedFillOpen, setAssistedFillOpen] = useState(false);
  const [viderOuvert, setViderOuvert] = useState(false);
  const [debutArret, setDebutArret] = useState<Date | null>(null);
  const [pointageImportOpen, setPointageImportOpen] = useState(false);
  const [pointageReviewJob, setPointageReviewJob] = useState<PointageImportJob | null>(null);
  const {
    activeJobs: pointageActiveJobs,
    reviewJobs: pointageReviewJobs,
    cancelJob: cancelPointageJob,
    dismissReview: dismissPointageReview,
  } = usePointageImportJobs();

  const roster = useMemo(
    () => [
      {
        id: employeeId,
        first_name: employee.first_name,
        last_name: employee.last_name,
      },
    ],
    [employeeId, employee.first_name, employee.last_name],
  );

  return (
    <>
          <CalendarSyncNotice loadError={calendarLoadError} saveError={calendarSaveError} isDirty={isDirty} onReload={reloadCalendar} />
          {isForfaitJour && employee && (
            <div className="mb-2 rounded-md border border-amber-200/80 bg-amber-50/90 px-3 py-2 text-sm text-amber-950 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100">
              <span className="font-medium">Forfait jours</span>
              {employee.statut ? (
                <span className="text-muted-foreground"> — calendrier sans horaires</span>
              ) : null}
            </div>
          )}
          {!isForfaitJour && (
            <div className="mb-2 rounded-md border bg-muted/40 px-3 py-1.5 text-xs text-muted-foreground">
              Saisie en heures
            </div>
          )}
          <PointageImportBanner
            className="mb-2"
            jobs={[...pointageActiveJobs, ...pointageReviewJobs]}
            onReview={(job) => {
              setPointageReviewJob(job);
              setPointageImportOpen(true);
            }}
            onCancel={(job) => void cancelPointageJob(job.localId)}
            onDismiss={(job) => dismissPointageReview(job.localId)}
          />
          <Card className="mt-3">
             <CardHeader className="flex flex-row justify-between items-center">
                <div className="flex items-center gap-4">
                  <div>
                    <CardTitle className="text-xl font-semibold text-foreground flex flex-wrap items-center gap-2">
                      Calendrier de {employee.first_name} {employee.last_name}
                      {calendarView === 'month' && (
                        <Badge
                          variant={monthCompletionStatus === 'saisi' ? 'secondary' : 'outline'}
                          className="text-xs font-normal"
                        >
                          {monthCompletionStatus === 'saisi' ? 'Saisi' : 'À saisir'}
                        </Badge>
                      )}
                    </CardTitle>
                    {calendarView === 'month' && (
                      <div className="mt-1 flex flex-wrap items-center gap-2" data-testid="mois-de-paie-fiche">
                        <Badge className="text-xs font-semibold">{moisDePaie.etiquette}</Badge>
                        {moisDePaie.ecart && (
                          <span className="flex flex-wrap items-center gap-1 rounded-md border border-amber-200 bg-amber-50 px-2 py-0.5 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100" data-testid="autre-mois-que-la-paie">
                            {moisDePaie.ecart}
                            <Button
                              variant="link"
                              size="sm"
                              className="h-auto p-0 text-xs"
                              onClick={() => setSelectedDate(paieEnCours)}
                            >
                              {moisDePaie.revenir}
                            </Button>
                          </span>
                        )}
                      </div>
                    )}
                    {calendarView === 'month' && (
                      <LignePeriodeDuBulletin year={selectedDate.year} month={selectedDate.month} />
                    )}
                    {calendarView === 'month' && phraseBascule && (
                      <p className="text-xs text-muted-foreground" data-testid="jours-avant-bascule">
                        {phraseBascule}
                      </p>
                    )}

                    <CardDescription className="flex items-center gap-3 mt-0">
                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 text-gray-600 hover:text-primary transition"
                        onClick={() => {
                          if (calendarView === 'month') {
                            const newMonth = selectedDate.month === 1 ? 12 : selectedDate.month - 1;
                            const newYear = selectedDate.month === 1 ? selectedDate.year - 1 : selectedDate.year;
                            setSelectedDate({ month: newMonth, year: newYear });
                          } else {
                            setSelectedDate({ month: selectedDate.month, year: selectedDate.year - 1 });
                          }
                        }}
                      >
                        <ChevronLeft className="h-4 w-4" />
                      </Button>

                      <span className="text-base font-medium capitalize text-foreground/90 tracking-wide">
                        {calendarView === 'month'
                          ? new Date(selectedDate.year, selectedDate.month - 1).toLocaleString("fr-FR", {
                              month: "long",
                              year: "numeric",
                            })
                          : selectedDate.year
                        }
                      </span>

                      <Button
                        variant="ghost"
                        size="icon"
                        className="h-7 w-7 text-gray-600 hover:text-primary transition"
                        onClick={() => {
                          if (calendarView === 'month') {
                            const newMonth = selectedDate.month === 12 ? 1 : selectedDate.month + 1;
                            const newYear = selectedDate.month === 12 ? selectedDate.year + 1 : selectedDate.year;
                            setSelectedDate({ month: newMonth, year: newYear });
                          } else {
                            setSelectedDate({ month: selectedDate.month, year: selectedDate.year + 1 });
                          }
                        }}
                      >
                        <ChevronRight className="h-4 w-4" />
                      </Button>
                    </CardDescription>

                  </div>

                  {/* ✅ NOUVEAU : Toggle pour basculer entre vue mensuelle et annuelle (calendrier) */}
                  <ToggleGroup
                    type="single"
                    value={calendarView}
                    onValueChange={(value) => value && setCalendarView(value as 'month' | 'year')}
                    className="border rounded-lg p-1"
                  >
                    <ToggleGroupItem value="month" aria-label="Vue mensuelle" className="gap-2">
                      <CalendarDays className="h-4 w-4" />
                      <span className="hidden sm:inline">Mois</span>
                    </ToggleGroupItem>
                    <ToggleGroupItem value="year" aria-label="Vue annuelle (calendrier)" className="gap-2">
                      <Grid3x3 className="h-4 w-4" />
                      <span className="hidden sm:inline">Année</span>
                    </ToggleGroupItem>
                  </ToggleGroup>
                </div>

                {/* ✅ MODIFIÉ : Le bouton principal, avec la parenthèse manquante corrigée */}
                <div className="flex flex-wrap items-center gap-2">
                  {!isDirty && !isSaving && (
                    <Badge variant="outline" className="text-xs font-normal text-muted-foreground">
                      À jour
                    </Badge>
                  )}
                  {recup.proposee && (
                    <BoutonPoserRecuperation
                      indisponible={recup.indisponiblePour(selectedDays)}
                      enregistrementEnCours={isSaving}
                      onPoser={() => recup.poser(selectedDays)}
                    />
                  )}
                  <Button
                    variant="outline"
                    onClick={() => setAssistedFillOpen(true)}
                    title="Remplir le calendrier de ce collaborateur par IA (texte ou dictée)"
                  >
                    <Sparkles className="mr-2 h-4 w-4" />
                    <span className="hidden sm:inline">Remplir par IA</span>
                    <span className="sm:hidden">IA</span>
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() => setPointageImportOpen(true)}
                    title="Importer un relevé de pointeuse pour ce collaborateur"
                  >
                    <Upload className="mr-2 h-4 w-4" />
                    <span className="hidden sm:inline">Importer un relevé</span>
                    <span className="sm:hidden">Import</span>
                  </Button>
                  {calendarView === 'month' && (
                    <Button
                      variant="destructive"
                      onClick={() => setViderOuvert(true)}
                      disabled={isSaving || isDirty || isCalendarLoading || Boolean(calendarLoadError)}
                      title={
                        isDirty
                          ? "Enregistrez ou annulez d'abord vos changements"
                          : "Annule un modèle appliqué par erreur : prévu et réel du mois remis à vide, sauf arrêts, congés, absences et jours d'un bulletin validé"
                      }
                    >
                      <Trash2 className="mr-2 h-4 w-4" />
                      <span className="hidden sm:inline">Vider le calendrier du mois</span>
                      <span className="sm:hidden">Vider</span>
                    </Button>
                  )}
                  <Button
                    onClick={saveAllCalendarData}
                    disabled={isSaving || !isDirty}
                  >
                    {isSaving ? (
                      <Loader2 className="mr-2 h-4 w-4 animate-spin" />
                    ) : (
                      <Save className="mr-2 h-4 w-4" />
                    )}
                    {isSaving ? "Enregistrement..." : "Enregistrer"}
                  </Button>
                </div>
             </CardHeader>
             {calendarView === 'month' && (
               <CardDescription className="mt-1 ml-6 text-sm text-muted-foreground">
                  Cliquez sur un jour pour éditer le planning et les heures réalisées.
                </CardDescription>
             )}


             <CardContent className="p-0 md:p-2 pb-48">
                {calendarView === 'month' && !isForfaitJour && <CalendarEntryHelp />}
                {calendarView === 'month' && employeeId && (
                  <CalendarAbsencesHint
                    employeeId={employeeId}
                    year={selectedDate.year}
                    month={selectedDate.month}
                  />
                )}
                {calendarView === 'month' && !isCalendarLoading && (
                  <CalendarKpiBand
                    plannedCalendar={plannedCalendar}
                    actualHours={actualHours}
                    isForfaitJour={isForfaitJour}
                    absences={employeeAbsences}
                    year={selectedDate.year}
                    month={selectedDate.month}
                  />
                )}
                {calendarView === 'month' && (
                  <WeekTemplateForm
                    template={weekTemplate}
                    setTemplate={setWeekTemplate}
                    onApply={applyWeekTemplate}
                    onApplyAndSave={applyWeekTemplateAndSave}
                    onCopyMonth={() => setCopieOuverte(true)}
                    isSaving={isSaving}
                    moisPret={isMonthDataReady && !isCalendarLoading && !calendarLoadError}
                    moisEnErreur={Boolean(calendarLoadError)}
                    isCopyingPrevMonth={isCopyingPrevMonth}
                    isForfaitJour={isForfaitJour}
                    companyId={activeCompanyId}
                    daysInMonth={new Date(selectedDate.year, selectedDate.month, 0).getDate()}
                  />
                )}
                {calendarLoadError ? null : isCalendarLoading ? <div className="flex h-full items-center justify-center"><Loader2 className="h-8 w-8 animate-spin" /></div> : (
                  <>
                    {calendarView === 'month' ? (
                      // Le mois défile dans son cadre : la page défile au niveau
                      // de la fenêtre, où un en-tête collant ne tient pas (le
                      // conteneur principal a son propre défilement). La ligne
                      // des jours reste ainsi en haut du cadre (retour d'Elsa).
                      <div
                        className="flex max-h-[calc(100vh-7rem)] min-h-[20rem] flex-col gap-4 overflow-y-auto px-2 pb-2"
                        data-testid="grille-du-mois"
                      >
                    {/* Noms des jours */}
                    <div className="sticky top-0 z-20 -mx-2 grid grid-cols-7 bg-background/95 px-2 py-1.5 text-center backdrop-blur border-b text-sm font-medium text-muted-foreground" data-testid="entete-jours-du-mois">
                      {["Lun", "Mar", "Mer", "Jeu", "Ven", "Sam", "Dim"].map((d) => (
                        <div key={d}>{d}</div>
                      ))}
                    </div>

                    {/* Cases des jours */}
                    <div className="grid grid-cols-7 gap-2 sm:gap-3">
                      {(() => {
                        const year = selectedDate.year;
                        const month = selectedDate.month - 1;
                        const lastDay = new Date(year, month + 1, 0);
                        const daysInMonth = lastDay.getDate();

                        const days: ReactNode[] = [...casesVoisines.avant];
                        for (let day = 1; day <= daysInMonth; day++) {
                          const date = new Date(year, month, day);
                          const isToday = date.toDateString() === new Date().toDateString();
                          const arg = { date, dayNumberText: String(day), isToday } as any;

                          days.push(
                            <div
                              key={day}
                              className="min-h-[8.5rem] rounded-2xl bg-white dark:bg-slate-900/40 shadow-sm hover:shadow-md transition-all"
                            >
                              <CalendarDayCell
                                arg={arg}
                                plannedCalendar={plannedCalendar}
                                actualHours={actualHours}
                                joursEnConflit={joursEnConflit}
                                updateDayData={updateDayData}
                                selectedDays={selectedDays}
                                onDaySelect={handleDaySelection}
                                selectedDate={selectedDate}
                                isForfaitJour={isForfaitJour}
                                pointe={pointe}
                                onCopyPlannedToActual={copyPlannedToActualForDay}
                                premierJourContrat={premierJourContrat}
                                premierJourJuge={premierJourJuge ?? premierJourContrat}
                                dernierJourContrat={dernierJourContrat}
                                dernierJourJuge={dernierJourContrat}
                                joursRecup={recup.joursRecup}
                                heuresRecup={recup.heuresRecup}
                                onSignalerArret={(jour) =>
                                  setDebutArret(new Date(selectedDate.year, selectedDate.month - 1, jour))
                                }
                                signalerArretIndisponible={isDirty ? "Enregistrez d’abord le calendrier : la saisie de l’arrêt le recharge." : null}
                                onPoserRecup={recup.proposee ? (jour) => recup.poser([jour]) : undefined}
                                poserRecupIndisponible={recup.indisponible}
                              />
                            </div>
                          );
                        }
                        days.push(...casesVoisines.apres);
                        return days;
                      })()}
                    </div>
                      </div>
                    ) : (
                      <YearCalendarView
                        year={selectedDate.year}
                        employeeId={employeeId!}
                        isForfaitJour={isForfaitJour}
                        absences={employeeAbsences}
                        onMonthClick={(month) => {
                          setSelectedDate({ year: selectedDate.year, month });
                          setCalendarView('month');
                        }}
                      />
                    )}
                  </>
                )}
             </CardContent>
           </Card>

      {selectedDays.length > 0 && (
        <BulkActionPanel
          selectedCount={selectedDays.length}
          onBulkUpdate={bulkUpdateDays}
          updateSelection={updateSelection}
          onBulkUpdateAndSave={bulkUpdateDaysAndSave}
          onBulkCopyPlannedToActual={bulkCopyPlannedToActual}
          isSaving={isSaving}
          isForfaitJour={isForfaitJour}
        />
      )}

      <AbsenceRequestModal {...recup.modale} />
      <AbsenceRequestModal
        isOpen={debutArret !== null}
        onClose={() => setDebutArret(null)}
        onSuccess={() => {
          setDebutArret(null);
          reloadCalendar();
          void invaliderApresAbsence(queryClient);
        }}
        mode="rh_arret"
        salarieInitial={employeeId}
        typeInitial="arret_maladie"
        debutArretInitial={debutArret ?? undefined}
      />
      <CopierUnMoisDialog
        open={copieOuverte}
        onOpenChange={setCopieOuverte}
        cible={selectedDate}
        pourQui={`le calendrier de ${employee.first_name} ${employee.last_name}`}
        enregistrementImmediat={false}
        chargerApercu={apercuCopieDuMois}
        enCours={isCopyingPrevMonth}
        onConfirmer={async (source) => {
          setCopieOuverte(false);
          await copyMonthPlanned(source);
        }}
      />
      <ViderCalendrierDialog
        open={viderOuvert}
        onOpenChange={setViderOuvert}
        salaries={[{ id: employeeId, nom: `${employee.first_name} ${employee.last_name}` }]}
        year={selectedDate.year}
        month={selectedDate.month}
        companyId={activeCompanyId || undefined}
        onDone={reloadCalendar}
      />
      <AssistedFillDialog
        open={assistedFillOpen}
        onOpenChange={setAssistedFillOpen}
        year={selectedDate.year}
        month={selectedDate.month}
        roster={roster}
        singleEmployee
        onApplied={reloadCalendar}
      />

      <PointageImportDialog
        open={pointageImportOpen}
        onOpenChange={setPointageImportOpen}
        year={selectedDate.year}
        month={selectedDate.month}
        roster={roster}
        singleEmployee
        pendingReview={pointageReviewJob}
        onPendingReviewConsumed={() => setPointageReviewJob(null)}
        onApplied={reloadCalendar}
        onNavigateToMonth={(y, m) => setSelectedDate({ year: y, month: m })}
      />
    </>
  );
}
