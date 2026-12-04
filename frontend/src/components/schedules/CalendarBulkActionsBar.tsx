import { useState } from 'react';
import { messageBadgeuse, pourEmployes } from '@/lib/messagesSaisie';
import { Button } from '@/components/ui/button';
import { ToastAction } from '@/components/ui/toast';
import {
  Copy,
  LayoutTemplate,
  Loader2,
  CopyCheck,
  Sparkles,
  Undo2,
  ScanLine,
  Trash2,
} from 'lucide-react';
import { ViderCalendrierDialog } from './ViderCalendrierDialog';
import { displayNamePrenomNom } from '@/lib/employeeName';
import * as calendarApi from '@/api/calendar';
import type { PlannedEventData } from '@/api/calendar';
import { useCompany } from '@/contexts/CompanyContext';
import { runCalendarBatch } from '@/lib/calendarBatch';
import { useToast } from '@/components/ui/use-toast';
import type { EmployeeCalendarOverviewRow } from '@/lib/schedulesOverview';
import { restoreCalendarSnapshots, type CalendarUndoSnapshot } from '@/lib/calendarBulkUndo';
import { calendarSaveFailureMessage } from '@/lib/calendarSaveFeedback';
import { completerReelDepuisPrevu, messageReelDepuisPrevu } from '@/lib/reelDepuisPrevu';
import {
  copierMoisPrecedent,
  nomDuMois,
  noteJoursGardes,
  sourceSansRythme,
  type MoisCalendrier,
} from '@/lib/copieMoisPrecedent';
import { accord, pluriel } from '@/lib/pluriel';
import { CopierUnMoisDialog } from './CopierUnMoisDialog';

interface CalendarBulkActionsBarProps {
  selectedCount: number;
  selectedEmployeeIds: string[];
  year: number;
  month: number;
  overviewRows: EmployeeCalendarOverviewRow[];
  onClearSelection: () => void;
  onOpenApplyModel: () => void;
  onActionComplete: () => void;
  /** Ouvre le remplissage IA ciblé sur la sélection courante. */
  onFillWithAi: (ids: string[]) => void;
}

export function CalendarBulkActionsBar({
  selectedCount,
  selectedEmployeeIds,
  year,
  month,
  overviewRows,
  onClearSelection,
  onOpenApplyModel,
  onActionComplete,
  onFillWithAi,
}: CalendarBulkActionsBarProps) {
  const { toast } = useToast();
  const { activeCompany } = useCompany();
  const companyId = activeCompany?.company_id ?? '';
  const [busy, setBusy] = useState<string | null>(null);
  const [viderOuvert, setViderOuvert] = useState(false);
  const [copieOuverte, setCopieOuverte] = useState(false);

  const runUndo = async (restore: () => Promise<void>) => {
    setBusy('undo');
    try {
      await restore();
      toast({
        title: 'Action annulée',
        description: "L'état précédent a été restauré.",
      });
      onActionComplete();
    } catch (error) {
      toast({
        title: 'Erreur',
        description: calendarSaveFailureMessage(error),
        variant: 'destructive',
      });
      onActionComplete();
    } finally {
      setBusy(null);
    }
  };

  const undoToastAction = (restore: () => Promise<void>) => (
    <ToastAction
      altText="Annuler la dernière action"
      onClick={() => void runUndo(restore)}
    >
      <Undo2 className="mr-1 h-3.5 w-3.5" />
      Annuler
    </ToastAction>
  );

  /**
   * Copie un mois sur le mois affiché pour la sélection, en avant comme en
   * arrière (séance du 04/12 : novembre → octobre). Un salarié dont le mois
   * source est vide n'est pas touché, et le message le dit.
   */
  const copyMonth = async (source: MoisCalendrier) => {
    setBusy('copy');
    const nomSource = nomDuMois(source);
    const nomCible = nomDuMois({ year, month });

    try {
      const snapshots: CalendarUndoSnapshot[] = [];
      let feriesGardes = 0;
      let absencesGardees = 0;
      let requalifiedCount = 0;
      let sansRien = 0;
      const tasks = selectedEmployeeIds.map((id) => async () => {
        const [sourceRes, currentPlannedRes] = await Promise.all([
          calendarApi.getPlannedCalendar(id, source.year, source.month),
          calendarApi.getCalendarSnapshot(id, year, month, { companyId }),
        ]);
        const sourceData = sourceRes.data.calendrier_prevu ?? [];
        if (sourceSansRythme(sourceData, source.year, source.month)) {
          sansRien += 1;
          return;
        }
        const currentData: PlannedEventData[] = currentPlannedRes.data.calendrier_prevu ?? [];
        // Le mois copié tel que l'écran le montre : les jours enregistrés, et
        // pour les autres le planning par défaut (fériés de la société compris).
        const parDefaut = overviewRows.find((r) => r.employee.id === id)?.planned ?? [];
        const cible = [
          ...currentData,
          ...parDefaut.filter((p) => !currentData.some((c) => c.jour === p.jour)),
        ];
        // Chaque jour reçoit le jour type du même jour de la semaine ; les
        // fériés et les absences du mois copié restent tels quels (les CP/RTT
        // du mois source ne sont jamais recopiés : ce seraient de NOUVELLES
        // demandes validées).
        const copie = copierMoisPrecedent({
          source: sourceData,
          anneeSource: source.year,
          moisSource: source.month,
          cible,
          annee: year,
          mois: month,
        });
        feriesGardes += copie.feriesGardes;
        absencesGardees += copie.absencesGardees;

        const res = await calendarApi.updatePlannedCalendar(id, year, month, copie.jours, { companyId, expectedRevision: currentPlannedRes.data.revision });
        snapshots.push({ id, companyId, planned: currentData, expectedRevision: res.data.revision });
        // Défensif : `warnings` est absent tant que le backend ne le renvoie pas.
        requalifiedCount += (res.data?.warnings ?? []).filter(
          (w) => w.code === 'absence_validee_requalifiee'
        ).length;
      });

      await runCalendarBatch(tasks);
      setCopieOuverte(false);
      const noteGardes = noteJoursGardes(feriesGardes, absencesGardees);
      const copies = snapshots.length;
      const noteSansRien =
        sansRien > 0
          ? ` ${pluriel(sansRien, 'salarié')} sans planning en ${nomSource} : ${accord(sansRien, 'son', 'leur')} calendrier n’a pas changé.`
          : '';
      if (copies === 0) {
        toast({
          title: 'Rien à copier',
          description: `Aucun des salariés sélectionnés n’a de planning en ${nomSource} : rien n’a changé.`,
        });
      } else if (requalifiedCount > 0) {
        toast({
          title: `${nomSource} copié — absences requalifiées`,
          description: `Ce changement requalifie ${pluriel(requalifiedCount, 'jour')} d'absence validée.${noteGardes}${noteSansRien}`,
          variant: 'warning',
          action: undoToastAction(() =>
            restoreCalendarSnapshots(snapshots, year, month)
          ),
        });
      } else {
        toast({
          title: `${nomSource.charAt(0).toUpperCase()}${nomSource.slice(1)} copié vers ${nomCible}`,
          description: `Planning copié pour ${pourEmployes(copies)} : chaque jour reprend le même jour de la semaine de ${nomSource}.${noteGardes}${noteSansRien}`,
          action: undoToastAction(() =>
            restoreCalendarSnapshots(snapshots, year, month)
          ),
        });
      }
      onActionComplete();
    } catch (error) {
      toast({
        title: 'Erreur',
        description: calendarSaveFailureMessage(error),
        variant: 'destructive',
      });
      onActionComplete();
    } finally {
      setBusy(null);
    }
  };

  const copyPlannedToActual = async () => {
    setBusy('equal');
    try {
      const snapshots: CalendarUndoSnapshot[] = [];
      let completes = 0;
      let gardes = 0;
      const tasks = selectedEmployeeIds.map((id) => async () => {
        const row = overviewRows.find((r) => r.employee.id === id);
        if (!row) return;
        const prevActualRes = await calendarApi.getCalendarSnapshot(id, year, month, { companyId });
        const avant = prevActualRes.data.calendrier_reel ?? [];
        // Seuls les jours de travail prévus SANS heures réelles sont remplis :
        // les heures déjà saisies (à la main ou importées) sont gardées, et un
        // jour sans prévu (week-end) n'est pas écrit.
        const currentPlanned = [...prevActualRes.data.calendrier_prevu,
          ...row.planned.filter((d) => !prevActualRes.data.calendrier_prevu.some((stored) => stored.jour === d.jour))];
        const resultat = completerReelDepuisPrevu(currentPlanned, avant, {
          forfaitJours: row.isForfaitJour,
          dernierJour: row.dernierJourContrat ?? null,
        });
        completes += resultat.completes;
        gardes += resultat.gardes;
        if (resultat.completes > 0) {
          const saved = await calendarApi.updateActualHours(id, year, month, resultat.actual, { companyId, expectedRevision: prevActualRes.data.revision });
          snapshots.push({ id, companyId, actual: avant, expectedRevision: saved.data.revision });
        }
      });
      await runCalendarBatch(tasks);
      toast({
        title: 'Heures réelles mises à jour',
        description: messageReelDepuisPrevu(selectedEmployeeIds.length, completes, gardes),
        action: undoToastAction(() =>
          restoreCalendarSnapshots(snapshots, year, month)
        ),
      });
      onActionComplete();
    } catch (error) {
      toast({
        title: 'Erreur',
        description: calendarSaveFailureMessage(error),
        variant: 'destructive',
      });
      onActionComplete();
    } finally {
      setBusy(null);
    }
  };

  const importFromBadgeuse = async () => {
    if (!companyId) {
      toast({
        title: 'Erreur',
        description: 'Aucune entreprise active.',
        variant: 'destructive',
      });
      return;
    }
    setBusy('badgeuse');
    try {
      const res = await calendarApi.importBadgeuseActualHoursBulk(
        companyId,
        selectedEmployeeIds,
        year,
        month
      );
      const payload = res.data;
      toast({
        title: payload.total_days_updated === 0 ? 'Rien à importer' : 'Badgeuse importée',
        description: messageBadgeuse(payload),
      });
      if (payload.errors?.length) {
        toast({
          title: 'Certains employés ignorés',
          description: payload.errors.map((e) => e.message).join(' '),
          variant: 'destructive',
        });
      }
      onActionComplete();
    } catch (error) {
      toast({
        title: 'Erreur',
        description: "Impossible d'importer depuis la badgeuse.",
        variant: 'destructive',
      });
    } finally {
      setBusy(null);
    }
  };

  if (selectedCount === 0) return null;

  const outlineAction =
    'shrink-0 whitespace-nowrap border-2 border-foreground/25 bg-background shadow-none';

  return (
    <div
      role="toolbar"
      aria-label="Saisie rapide"
      className="fixed bottom-4 left-1/2 z-50 flex w-max max-w-[min(94vw,1100px)] -translate-x-1/2 flex-wrap items-center justify-center gap-1.5 rounded-xl border-2 border-foreground/40 bg-background px-3 py-2.5 shadow-[0_12px_36px_-8px_hsl(215_25%_15%_/_0.35)]"
    >
      <p className="shrink-0 whitespace-nowrap rounded-md bg-primary px-2.5 py-1 text-sm font-semibold tabular-nums text-primary-foreground">
        {selectedCount} sélectionné{selectedCount > 1 ? 's' : ''}
      </p>
      <span aria-hidden className="mx-0.5 h-7 w-px shrink-0 bg-foreground/20" />

      <Button
        size="sm"
        variant="outline"
        onClick={onOpenApplyModel}
        disabled={!!busy}
        className={outlineAction}
        title="Rythme de semaine : heures prévues, heures faites, ou les deux"
      >
        <LayoutTemplate className="mr-1.5 h-4 w-4" />
        Appliquer modèle
      </Button>
      <Button
        size="sm"
        variant="outline"
        onClick={() => setCopieOuverte(true)}
        disabled={!!busy}
        className={outlineAction}
        title="Copier le planning d’un autre mois (le précédent, ou n’importe quel autre) sur ce mois"
      >
        {busy === 'copy' ? (
          <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />
        ) : (
          <Copy className="mr-1.5 h-4 w-4" />
        )}
        Copier un mois…
      </Button>
      <Button
        size="sm"
        variant="outline"
        onClick={() => void copyPlannedToActual()}
        title="Complète les jours prévus sans heures réelles. Les heures déjà saisies sont gardées."
        disabled={!!busy}
        className={outlineAction}
      >
        {busy === 'equal' ? (
          <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />
        ) : (
          <CopyCheck className="mr-1.5 h-4 w-4" />
        )}
        Réel = prévu
      </Button>
      <Button
        size="sm"
        variant="outline"
        onClick={() => void importFromBadgeuse()}
        disabled={!!busy || !companyId}
        className={outlineAction}
      >
        {busy === 'badgeuse' ? (
          <Loader2 className="mr-1.5 h-4 w-4 animate-spin" />
        ) : (
          <ScanLine className="mr-1.5 h-4 w-4" />
        )}
        Réel depuis badgeuse
      </Button>
      <Button
        size="sm"
        onClick={() => onFillWithAi(selectedEmployeeIds)}
        disabled={!!busy}
        className="shrink-0 whitespace-nowrap"
      >
        <Sparkles className="mr-1.5 h-4 w-4" />
        Remplir par l&apos;IA ({selectedCount})
      </Button>
      <Button
        size="sm"
        variant="destructive"
        onClick={() => setViderOuvert(true)}
        disabled={!!busy}
        className="shrink-0 whitespace-nowrap"
        title="Annule un modèle appliqué par erreur : prévu et réel du mois remis à vide, sauf arrêts, congés, absences et jours d'un bulletin validé"
      >
        <Trash2 className="mr-1.5 h-4 w-4" />
        Vider le calendrier du mois
      </Button>
      <Button
        size="sm"
        variant="outline"
        onClick={onClearSelection}
        className="shrink-0 whitespace-nowrap border-2 border-foreground/20 text-muted-foreground"
      >
        Annuler
      </Button>
      <CopierUnMoisDialog
        open={copieOuverte}
        onOpenChange={setCopieOuverte}
        cible={{ year, month }}
        pourQui={pourEmployes(selectedEmployeeIds.length)}
        enregistrementImmediat
        enCours={busy === 'copy'}
        onConfirmer={copyMonth}
      />
      <ViderCalendrierDialog
        open={viderOuvert}
        onOpenChange={setViderOuvert}
        salaries={selectedEmployeeIds.map((id) => {
          const ligne = overviewRows.find((r) => r.employee.id === id);
          return { id, nom: ligne ? displayNamePrenomNom(ligne.employee) : 'salarié' };
        })}
        year={year}
        month={month}
        companyId={companyId || undefined}
        onDone={onActionComplete}
      />
    </div>
  );
}
