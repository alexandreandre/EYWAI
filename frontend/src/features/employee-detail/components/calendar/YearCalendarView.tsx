import { useEffect, useMemo, useState } from "react";
import { Loader2 } from "lucide-react";
import * as calendarApi from "@/api/calendar";
import { log } from "@/lib/logger";
import { Card, CardTitle } from "@/components/ui/card";
import { formatQuotiteJours } from "@/lib/employeeAbsencesUtils";
import { cn } from "@/lib/utils";
import {
  computeMonthStats,
  joursArretCalendairesDeLAnnee,
  joursArretCalendairesDuMois,
  joursJtcDeLAnnee,
  type AbsenceLike,
} from "@/lib/calendarStats";

import { useObservedPublicHolidays } from '@/hooks/useObservedPublicHolidays';

type PlannedEventData = { jour: number; type: string | null; heures_prevues: number | null };
type ActualHoursData = { jour: number; heures_faites: number | null };

interface YearCalendarViewProps {
  year: number;
  employeeId: string;
  isForfaitJour?: boolean;
  onMonthClick?: (month: number) => void;
  /** Absences validées : les compteurs Arrêt passent en jours CALENDAIRES
   * (week-ends compris, décompte prévoyance) et le total JTC apparaît. */
  absences?: AbsenceLike[];
}

export function YearCalendarView({
  year,
  employeeId,
  isForfaitJour = false,
  onMonthClick,
  absences,
}: YearCalendarViewProps) {
  const { activeCompanyId } = useObservedPublicHolidays();
  const contextKey = JSON.stringify([activeCompanyId, employeeId, year]);
  const [loadedContextKey, setLoadedContextKey] = useState<string | null>(null);
  const [errorContextKey, setErrorContextKey] = useState<string | null>(null);
  const [yearData, setYearData] = useState<{
    [month: number]: {
      planned: PlannedEventData[];
      actual: ActualHoursData[];
    };
  }>({});
  const [isLoadingYear, setIsLoadingYear] = useState(true);

  const monthNames = [
    "Janvier", "Février", "Mars", "Avril", "Mai", "Juin",
    "Juillet", "Août", "Septembre", "Octobre", "Novembre", "Décembre"
  ];

  // Charger les données de tous les mois de l'année
  useEffect(() => {
    let cancelled = false;
    const loadYearData = async () => {
      setIsLoadingYear(true);
      setYearData({});
      setLoadedContextKey(null);
      setErrorContextKey(null);
      try {
        const promises = Array.from({ length: 12 }, async (_, monthIndex) => {
          const month = monthIndex + 1;
          const [plannedRes, actualRes] = await Promise.all([
            calendarApi.getPlannedCalendar(employeeId, year, month, { companyId: activeCompanyId }),
            calendarApi.getActualHours(employeeId, year, month, { companyId: activeCompanyId })
          ]);

          const plannedDataFromApi = plannedRes.data.calendrier_prevu || [];
          const actualDataFromApi = actualRes.data.calendrier_reel || [];

          const daysInMonth = new Date(year, month, 0).getDate();

          // Créer un calendrier de base complet pour le mois
          const baseCalendar: PlannedEventData[] = [];
          for (let i = 1; i <= daysInMonth; i++) {
            const date = new Date(year, month - 1, i);
            const isWeekend = date.getDay() === 0 || date.getDay() === 6;
            baseCalendar.push({
              jour: i,
              type: isWeekend ? 'weekend' : 'travail',
              heures_prevues: null
            });
          }

          const finalPlannedCalendar = baseCalendar.map(defaultDay => {
            const apiDay = plannedDataFromApi.find((p: PlannedEventData) => p.jour === defaultDay.jour);
            return apiDay ? { ...defaultDay, ...apiDay } : defaultDay;
          });

          const finalActualHours = baseCalendar.map(defaultDay => {
            const apiDay = actualDataFromApi.find((a: ActualHoursData) => a.jour === defaultDay.jour);
            return apiDay ? { jour: defaultDay.jour, heures_faites: apiDay.heures_faites } : { jour: defaultDay.jour, heures_faites: null };
          });

          return {
            month,
            planned: finalPlannedCalendar,
            actual: finalActualHours
          };
        });

        const results = await Promise.all(promises);
        if (cancelled) return;
        const dataByMonth: typeof yearData = {};
        results.forEach(result => {
          dataByMonth[result.month] = {
            planned: result.planned,
            actual: result.actual
          };
        });
        setYearData(dataByMonth);
        setLoadedContextKey(contextKey);
      } catch (error) {
        if (cancelled) return;
        setErrorContextKey(contextKey);
        log.error("Erreur lors du chargement des données annuelles (calendrier)", error);
      } finally {
        if (!cancelled) setIsLoadingYear(false);
      }
    };

    loadYearData();
    return () => { cancelled = true; };
  }, [year, employeeId, activeCompanyId, contextKey]);

  const getTypeColor = (type: string | null | undefined) => {
    switch (type) {
      case 'travail': return 'bg-sky-100 text-sky-700';
      case 'conge': return 'bg-amber-100 text-amber-700';
      case 'ferie': return 'bg-purple-100 text-purple-700';
      case 'arret_maladie': return 'bg-red-100 text-red-700';
      case 'weekend': return 'bg-slate-100 text-slate-600';
      default: return 'bg-gray-50 text-gray-500';
    }
  };

  const isAbsence = (type: string | null | undefined) => {
    return type === 'conge' || type === 'ferie' || type === 'arret_maladie';
  };

  const renderMonth = (monthIndex: number) => {
    const month = monthIndex + 1;
    const monthData = yearData[month];

    if (!monthData) {
      return (
        <Card key={monthIndex} className="p-3">
          <CardTitle className="text-sm font-semibold mb-2 text-center">
            {monthNames[monthIndex]}
          </CardTitle>
          <div className="flex items-center justify-center h-32">
            <Loader2 className="h-6 w-6 animate-spin" />
          </div>
        </Card>
      );
    }

    const firstDay = new Date(year, monthIndex, 1);
    const lastDay = new Date(year, monthIndex + 1, 0);
    const startDay = (firstDay.getDay() + 6) % 7;
    const daysInMonth = lastDay.getDate();

    const days = [];

    // Cases vides avant le premier jour
    for (let i = 0; i < startDay; i++) {
      days.push(<div key={`empty-${i}`} className="aspect-square" />);
    }

    // Jours du mois
    for (let day = 1; day <= daysInMonth; day++) {
      const date = new Date(year, monthIndex, day);
      const isToday = date.toDateString() === new Date().toDateString();

      // Trouver les données pour ce jour dans les tableaux
      const dayData = monthData.planned.find(d => d.jour === day);
      const actualData = monthData.actual.find(d => d.jour === day);

      const typeColor = getTypeColor(dayData?.type);
      const hasAbsence = isAbsence(dayData?.type);

      days.push(
        <div
          key={day}
          className={cn(
            "aspect-square rounded-md flex items-center justify-center text-xs font-medium transition-colors",
            typeColor,
            isToday && 'ring-2 ring-primary',
            hasAbsence && 'ring-2 ring-rose-400'
          )}
          title={
            isForfaitJour
              ? `${day} ${monthNames[monthIndex]}: ${dayData?.type || 'non défini'}${
                  Number(dayData?.heures_prevues ?? 0) > 0 ? ' - jour prévu' : ''
                }${actualData?.heures_faites === 1 ? ' - jour travaillé' : ''}`
              : `${day} ${monthNames[monthIndex]}: ${dayData?.type || 'non défini'}${
                  dayData?.heures_prevues ? ` - ${dayData.heures_prevues}h prévues` : ''
                }${actualData?.heures_faites ? ` - ${actualData.heures_faites}h faites` : ''}`
          }
        >
          {day}
        </div>
      );
    }

    const monthStats = computeMonthStats(monthData.planned, monthData.actual, isForfaitJour);

    return (
      <Card
        key={monthIndex}
        className={cn(
          "p-3 transition-colors",
          onMonthClick && "cursor-pointer hover:border-primary/50 hover:shadow-md"
        )}
        role={onMonthClick ? "button" : undefined}
        tabIndex={onMonthClick ? 0 : undefined}
        onClick={() => onMonthClick?.(month)}
        onKeyDown={(e) => {
          if (onMonthClick && (e.key === "Enter" || e.key === " ")) {
            e.preventDefault();
            onMonthClick(month);
          }
        }}
      >
        <CardTitle className="text-sm font-semibold mb-2 text-center">
          {monthNames[monthIndex]}
        </CardTitle>
        <div className="grid grid-cols-7 gap-0.5 text-[10px] text-center text-muted-foreground mb-1">
          {["L", "M", "M", "J", "V", "S", "D"].map((d, i) => (
            <div key={i} className="font-medium">{d}</div>
          ))}
        </div>
        <div className="grid grid-cols-7 gap-0.5">
          {days}
        </div>
        <p className="mt-2 text-[10px] text-center text-muted-foreground leading-snug">
          Travail : {monthStats.joursTravailles} j • Congés : {formatQuotiteJours(monthStats.conges)} j • Arrêt :{' '}
          {absences
            ? joursArretCalendairesDuMois(absences, year, month) ||
              monthStats.arrets
            : monthStats.arrets}{' '}
          j
          {!isForfaitJour && (
            <>
              <br />
              {monthStats.heuresPrevues.toFixed(0)} h prév. / {monthStats.heuresFaites.toFixed(0)} h faites
            </>
          )}
        </p>
      </Card>
    );
  };

  const yearTotals = useMemo(() => {
    let heuresPrevues = 0;
    let heuresFaites = 0;
    let conges = 0;
    let arrets = 0;
    let feriels = 0;

    Object.values(yearData).forEach((monthData) => {
      const stats = computeMonthStats(monthData.planned, monthData.actual, isForfaitJour);
      heuresPrevues += stats.heuresPrevues;
      heuresFaites += stats.heuresFaites;
      conges += stats.conges;
      arrets += stats.arrets;
      feriels += stats.feriels;
    });

    return {
      heuresPrevues,
      heuresFaites,
      ecart: heuresFaites - heuresPrevues,
      conges,
      arrets,
      feriels,
    };
  }, [yearData, isForfaitJour]);

  // Totaux issus des demandes d'absence (jours calendaires, JTC) — une passe,
  // mémoïsée : le rendu des 12 mois n'a pas à rescanner les absences.
  const totauxAbsences = useMemo(() => {
    if (!absences) {
      return { arrets: yearTotals.arrets, jtc: 0, calendaires: false };
    }
    const calendaires = joursArretCalendairesDeLAnnee(absences, year);
    return {
      // Repli sur le calendrier si aucune demande ne porte d'arrêt
      // (jours typés à la main, reprises).
      arrets: calendaires || yearTotals.arrets,
      jtc: joursJtcDeLAnnee(absences, year),
      calendaires: calendaires > 0,
    };
  }, [absences, year, yearTotals.arrets]);

  if (isLoadingYear || (loadedContextKey !== contextKey && errorContextKey !== contextKey)) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="h-12 w-12 animate-spin" />
      </div>
    );
  }

  if (errorContextKey === contextKey) {
    return <p role="alert" className="p-4 text-sm text-destructive">Impossible de charger le calendrier annuel. Rouvrez cette vue pour réessayer.</p>;
  }

  return (
    <div className="space-y-4 p-4">
      <Card className="p-4">
        <CardTitle className="text-sm font-semibold mb-2">Synthèse {year}</CardTitle>
        <div className="flex flex-wrap gap-4 text-sm">
          {isForfaitJour ? (
            <>
              <span>
                <span className="text-muted-foreground">Jours prévus (année) :</span>{' '}
                <strong>{formatQuotiteJours(Object.values(yearData).reduce((a, m) => a + computeMonthStats(m.planned, m.actual, true).joursPrevus, 0))}</strong>
              </span>
              <span>
                <span className="text-muted-foreground">Jours travaillés :</span>{' '}
                <strong>{formatQuotiteJours(Object.values(yearData).reduce((a, m) => a + computeMonthStats(m.planned, m.actual, true).joursTravaillesForfait, 0))}</strong>
              </span>
            </>
          ) : (
            <>
              <span>
                <span className="text-muted-foreground">H. prévues :</span>{' '}
                <strong>{yearTotals.heuresPrevues.toFixed(1)} h</strong>
              </span>
              <span>
                <span className="text-muted-foreground">H. faites :</span>{' '}
                <strong>{yearTotals.heuresFaites.toFixed(1)} h</strong>
              </span>
              <span>
                <span className="text-muted-foreground">Écart :</span>{' '}
                <strong className={yearTotals.ecart < 0 ? 'text-destructive' : ''}>
                  {yearTotals.ecart >= 0 ? '+' : ''}
                  {yearTotals.ecart.toFixed(1)} h
                </strong>
              </span>
            </>
          )}
          <span>
            <span className="text-muted-foreground">Congés :</span> <strong>{formatQuotiteJours(yearTotals.conges)} j</strong>
          </span>
          <span>
            <span className="text-muted-foreground">Arrêts :</span>{' '}
            <strong>{totauxAbsences.arrets} j</strong>
            {totauxAbsences.calendaires && (
              <span className="text-muted-foreground"> (calendaires)</span>
            )}
          </span>
          {absences && (
            <span>
              <span className="text-muted-foreground">JTC :</span>{' '}
              <strong>{totauxAbsences.jtc} j</strong>
            </span>
          )}
          <span>
            <span className="text-muted-foreground">Fériés :</span> <strong>{yearTotals.feriels} j</strong>
          </span>
        </div>
      </Card>

      {/* Légende */}
      <Card className="p-4 bg-muted/40">
        <div className="flex flex-wrap gap-x-6 gap-y-2 justify-center text-sm">
          <div className="flex items-center gap-2">
            <div className="w-4 h-4 rounded bg-sky-100 border border-sky-200"></div>
            <span className="text-sky-700">Travail</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-4 h-4 rounded bg-amber-100 border border-amber-200"></div>
            <span className="text-amber-700">Congé</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-4 h-4 rounded bg-purple-100 border border-purple-200"></div>
            <span className="text-purple-700">Férié</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-4 h-4 rounded bg-red-100 border border-red-200"></div>
            <span className="text-red-700">Arrêt Maladie</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-4 h-4 rounded bg-slate-100 border border-slate-200"></div>
            <span className="text-slate-600">Weekend</span>
          </div>
          <div className="flex items-center gap-2">
            <div className="w-4 h-4 rounded bg-amber-100 border border-amber-200 ring-2 ring-rose-400"></div>
            <span className="text-rose-600">Absence</span>
          </div>
        </div>
      </Card>

      {/* Grille des mois */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4 gap-4">
        {Array.from({ length: 12 }, (_, i) => renderMonth(i))}
      </div>
    </div>
  );
}
