import { useCallback, useEffect, useMemo } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { getModulationSettings } from '@/api/modulation';
import { RhPageHeader } from '@/components/layout';
import { Button } from '@/components/ui/button';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { ContingentHsTab } from '@/features/work-time-tracking/components/ContingentHsTab';
import { HourAccountTab } from '@/features/work-time-tracking/components/HourAccountTab';
import { ActivitePartielleTab } from '@/features/work-time-tracking/components/ActivitePartielleTab';
import { lireReglageActivitePartielle } from '@/api/activitePartielle';
import { WorkTimeHubIntro } from '@/features/work-time-tracking/components/WorkTimeHubIntro';
import {
  DEFAULT_WORK_TIME_TAB,
  parseWorkTimeTab,
  type WorkTimeTab,
} from '@/features/work-time-tracking/lib/workTimeTabRouting';
import { useCompany } from '@/contexts/CompanyContext';
import { queryKeys } from '@/lib/queryKeys';
import { Clock, Gauge, PauseCircle, Settings2 } from 'lucide-react';

export default function SuiviTempsTravailPage() {
  const { activeCompany } = useCompany();
  const companyId = activeCompany?.company_id ?? '';
  const [searchParams, setSearchParams] = useSearchParams();

  const activeTab = parseWorkTimeTab(searchParams.get('tab'));
  const selectedEmployeeId = searchParams.get('employee');

  const { data: modulationSettings } = useQuery({
    queryKey: queryKeys.modulationSettings(companyId),
    queryFn: getModulationSettings,
    enabled: Boolean(companyId),
  });

  const hourAccountVisible = useMemo(() => {
    if (!modulationSettings) return true;
    return modulationSettings.hour_account_enabled || modulationSettings.enabled;
  }, [modulationSettings]);

  // Activité partielle (retour d'Elsa du 16/11) : l'onglet n'existe que pour
  // une société qui l'a activée dans ses paramètres.
  const { data: reglageAp } = useQuery({
    queryKey: ['activite-partielle-reglage', companyId],
    queryFn: lireReglageActivitePartielle,
    enabled: Boolean(companyId),
  });
  const apVisible = Boolean(reglageAp?.active);

  const effectiveTab: WorkTimeTab =
    (!hourAccountVisible && activeTab === 'compte-heures') ||
    (!apVisible && activeTab === 'activite-partielle')
      ? 'contingent'
      : activeTab;

  useEffect(() => {
    // Sans compteur dans cette société, un lien direct vers lui est nettoyé.
    if (!hourAccountVisible && searchParams.get('tab') === 'compte-heures') {
      const next = new URLSearchParams(searchParams);
      next.delete('tab');
      setSearchParams(next, { replace: true });
    }
  }, [hourAccountVisible, searchParams, setSearchParams]);

  const updateSearchParams = useCallback(
    (updates: { tab?: WorkTimeTab; employee?: string | null }) => {
      setSearchParams((prev) => {
        const next = new URLSearchParams(prev);
        if (updates.tab !== undefined) {
          if (updates.tab === DEFAULT_WORK_TIME_TAB) {
            next.delete('tab');
          } else {
            next.set('tab', updates.tab);
          }
        }
        if (updates.employee !== undefined) {
          if (updates.employee) {
            next.set('employee', updates.employee);
          } else {
            next.delete('employee');
          }
        }
        return next;
      });
    },
    [setSearchParams],
  );

  const handleTabChange = (value: string) => {
    const tab = parseWorkTimeTab(value);
    updateSearchParams({ tab });
  };

  const handleEmployeeSelect = (employeeId: string | null) => {
    updateSearchParams({ employee: employeeId });
  };

  return (
    <div className="space-y-6">
      <RhPageHeader
        title="Temps de travail & HS"
        description="Les heures sup de l'année (plafond annuel) et le compteur de récupération de chaque salarié."
        actions={
          <Button variant="outline" size="sm" asChild>
            <Link to="/company?tab=paie&section=temps-travail">
              <Settings2 className="mr-2 h-4 w-4" />
              Paramètres
            </Link>
          </Button>
        }
      />

      <WorkTimeHubIntro />

      <Tabs value={effectiveTab} onValueChange={handleTabChange}>
        <TabsList className="grid h-auto min-h-10 w-full grid-cols-1 gap-1 sm:auto-cols-fr sm:grid-flow-col sm:grid-cols-none">
          {hourAccountVisible && (
            <TabsTrigger value="compte-heures" className="flex items-center gap-2">
              <Clock className="h-4 w-4" />
              Compteur récup
            </TabsTrigger>
          )}
          <TabsTrigger value="contingent" className="flex items-center gap-2">
            <Gauge className="h-4 w-4" />
            Plafond annuel (contingent)
          </TabsTrigger>
          {apVisible && (
            <TabsTrigger value="activite-partielle" className="flex items-center gap-2">
              <PauseCircle className="h-4 w-4" />
              Activité partielle
            </TabsTrigger>
          )}
        </TabsList>

        <TabsContent value="contingent" className="mt-6">
          <ContingentHsTab
            initialEmployeeId={selectedEmployeeId}
            onEmployeeSelect={handleEmployeeSelect}
            hourAccountEnabled={hourAccountVisible}
          />
        </TabsContent>

        {hourAccountVisible && (
          <TabsContent value="compte-heures" className="mt-6">
            <HourAccountTab
              initialEmployeeId={selectedEmployeeId}
              onEmployeeSelect={handleEmployeeSelect}
            />
          </TabsContent>
        )}

        {apVisible && (
          <TabsContent value="activite-partielle" className="mt-6">
            <ActivitePartielleTab />
          </TabsContent>
        )}
      </Tabs>
    </div>
  );
}
