import { useState, useRef, useMemo } from "react";
import { displayNamePrenomNom } from '@/lib/employeeName';
import { useVirtualizer } from "@tanstack/react-virtual";
import { useQuery } from "@tanstack/react-query";
import { useEmployeesQuery, type EmployeeListItem } from "@/hooks/queries/useEmployeesQuery";
import { useActiveCompanyId } from "@/hooks/queries/useCompanyId";
import { queryKeys } from "@/lib/queryKeys";
import { RIB_ALERTS_UI_ENABLED } from "@/lib/productFeatureFlags";
import { TableSkeleton } from "@/components/skeletons/TableSkeleton";
import { RhPageHeader } from '@/components/layout';
import { PageFetchIndicator } from "@/components/skeletons/PageFetchIndicator";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Search, Landmark, FileText, AlertTriangle } from "lucide-react";
import * as ribAlertsApi from "@/api/ribAlerts";
import { fetchCompanyOverview } from "@/api/company";
import { fetchHrDeadlineCandidates } from "@/api/hrDeadlineReminders";
import { CC_EMPLOYEES_CODE } from "@/features/company";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { CreateEmployeeForm } from "@/features/employees/components/CreateEmployeeForm";
import {
  EmployeesTableRow,
} from "@/features/employees/components/EmployeesTableRow";
import { salariesAvecNouveauEnTete } from "@/features/employees/utils/creationSalarie";
import { partisEnBas } from "@/features/employees/utils/ordreDesSalaries";
import { pluriel } from '@/lib/pluriel';
import { messageIbanAVerifier, problemeIbanSaisi } from '@/lib/iban';
import { TITRE_ECHEANCES, lignesTitresExpires, messageEcheances } from '@/lib/libelleEcheances';

export default function Employees() {
  const [searchParams, setSearchParams] = useSearchParams();
  const deadlinesFilter = searchParams.get("alert") === "deadlines";
  // Tâche « IBAN à vérifier » du tableau de bord (04/12/2026).
  const ibanFilter = searchParams.get("alert") === "iban";
  const trialEndingFilter = searchParams.get("filter") === "trial_ending";

  const employeesQuery = useEmployeesQuery();
  const companyId = useActiveCompanyId();
  const employees = (employeesQuery.data ?? []) as EmployeeListItem[];
  const loading = employeesQuery.isLoading && !employeesQuery.data;
  const error = employeesQuery.error
    ? "Erreur : Impossible de récupérer la liste des collaborateurs."
    : null;

  const deadlineCandidatesQuery = useQuery({
    queryKey: queryKeys.hrDeadlineCandidates(companyId),
    queryFn: fetchHrDeadlineCandidates,
    enabled: Boolean(companyId) && deadlinesFilter,
  });

  const contractDeadlineIds = useMemo(() => {
    if (!deadlinesFilter || !deadlineCandidatesQuery.data) return null;
    const ids = new Set<string>();
    for (const c of deadlineCandidatesQuery.data) {
      if (
        c.reminder_type === "cdd_end" ||
        c.reminder_type === "trial_end" ||
        c.reminder_type === "residence_permit"
      ) {
        ids.add(c.employee_id);
      }
    }
    return ids;
  }, [deadlinesFilter, deadlineCandidatesQuery.data]);

  const ribAlertsQuery = useQuery({
    queryKey: queryKeys.ribAlerts(companyId),
    queryFn: async () => {
      const res = await ribAlertsApi.getRibAlerts({
        is_read: false,
        is_resolved: false,
        limit: 5,
      });
      return res.data.alerts ?? [];
    },
    enabled: Boolean(companyId) && RIB_ALERTS_UI_ENABLED,
  });
  const ribAlerts = ribAlertsQuery.data ?? [];

  const overviewQuery = useQuery({
    queryKey: ["company-overview", companyId],
    queryFn: fetchCompanyOverview,
    enabled: Boolean(companyId),
  });
  const ccEmployeesAlert = overviewQuery.data?.alerts.find(
    (a) => a.code === CC_EMPLOYEES_CODE,
  );
  const ccEmployeeIds = useMemo(
    () => new Set(ccEmployeesAlert?.employee_ids ?? []),
    [ccEmployeesAlert?.employee_ids],
  );

  const [searchTerm, setSearchTerm] = useState("");
  const [employmentStatusFilter, setEmploymentStatusFilter] = useState<string>("all");

  const navigate = useNavigate();

  const filteredEmployees = salariesAvecNouveauEnTete(
    partisEnBas(employees.filter((emp) => {
      const matchesSearch = `${emp.first_name} ${emp.last_name} ${emp.nom_usage ?? ''}`
        .toLowerCase()
        .includes(searchTerm.toLowerCase());
      const status = emp.employment_status || "actif";
      const matchesStatus =
        employmentStatusFilter === "sans_cc"
          ? ccEmployeeIds.has(emp.id)
          : employmentStatusFilter === "all"
            ? true
            : employmentStatusFilter === "actifs_et_depart"
              ? status === "actif" || status === "active" || status === "en_sortie" || status === "en_onboarding"
              : status === employmentStatusFilter;
      const matchesDeadlines =
        !contractDeadlineIds || contractDeadlineIds.has(emp.id);
      const matchesTrialEnding =
        !trialEndingFilter || emp.trial_period_status === "ending_soon";
      const matchesIban =
        !ibanFilter ||
        problemeIbanSaisi(emp.coordonnees_bancaires?.iban, emp.salary_payment_method) !== null;
      return matchesSearch && matchesStatus && matchesDeadlines && matchesTrialEnding && matchesIban;
    })),
  );

  const tableScrollRef = useRef<HTMLDivElement>(null);
  const virtualizeTable = filteredEmployees.length > 50;
  const rowVirtualizer = useVirtualizer({
    count: filteredEmployees.length,
    getScrollElement: () => tableScrollRef.current,
    estimateSize: () => 73,
    overscan: 8,
  });
  const virtualRows = rowVirtualizer.getVirtualItems();

  const overdueContractEndCount = useMemo(() => {
    const today = new Date();
    today.setHours(0, 0, 0, 0);
    return employees.filter((emp) => {
      const status = emp.employment_status || 'actif';
      if (status !== 'actif' && status !== 'active') return false;
      if (!emp.contract_end_date) return false;
      const end = new Date(emp.contract_end_date);
      end.setHours(0, 0, 0, 0);
      return end < today;
    }).length;
  }, [employees]);

  return (
    <>
      <PageFetchIndicator isFetching={employeesQuery.isFetching} />
      <div className="space-y-6">
      {overdueContractEndCount > 0 && !deadlinesFilter && !trialEndingFilter && (
        <Card className="border-amber-200 bg-amber-50/50">
          <CardHeader className="py-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <AlertTriangle className="h-4 w-4 text-amber-700" />
              {pluriel(overdueContractEndCount, 'collaborateur')} avec une fin de contrat dépassée
            </CardTitle>
          </CardHeader>
          <CardContent className="pb-3 pt-0 text-sm text-muted-foreground">
            Vérifiez leur statut ou ouvrez un départ depuis la page Départs salariés.
          </CardContent>
        </Card>
      )}
      {trialEndingFilter && (
        <Card className="border-amber-200 bg-amber-50/50">
          <CardHeader className="py-3">
            <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-base">
              <span className="flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 text-amber-700" />
                Fins de période d&apos;essai proches (15 jours)
              </span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-8"
                onClick={() => {
                  searchParams.delete("filter");
                  setSearchParams(searchParams, { replace: true });
                }}
              >
                Voir tous les salariés
              </Button>
            </CardTitle>
          </CardHeader>
        </Card>
      )}
      {ibanFilter && (
        <Card className="border-amber-200 bg-amber-50/50" data-testid="filtre-iban">
          <CardHeader className="py-3">
            <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-base">
              <span className="flex items-center gap-2">
                <Landmark className="h-4 w-4 text-amber-700" />
                IBAN à vérifier
              </span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-8"
                onClick={() => {
                  searchParams.delete("alert");
                  setSearchParams(searchParams, { replace: true });
                }}
              >
                Voir tous les salariés
              </Button>
            </CardTitle>
          </CardHeader>
          <CardContent className="pb-3 pt-0 text-sm text-muted-foreground">
            {messageIbanAVerifier(filteredEmployees.length)}
          </CardContent>
        </Card>
      )}
      {deadlinesFilter && (
        <Card className="border-amber-200 bg-amber-50/50">
          <CardHeader className="py-3">
            <CardTitle className="flex flex-wrap items-center justify-between gap-2 text-base">
              <span className="flex items-center gap-2">
                <AlertTriangle className="h-4 w-4 text-amber-700" />
                {TITRE_ECHEANCES}
              </span>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="h-8"
                onClick={() => {
                  searchParams.delete("alert");
                  setSearchParams(searchParams, { replace: true });
                }}
              >
                Voir tous les salariés
              </Button>
            </CardTitle>
          </CardHeader>
          <CardContent className="pb-3 pt-0 text-sm text-muted-foreground">
            {deadlineCandidatesQuery.isLoading
              ? "Chargement des échéances…"
              : messageEcheances(contractDeadlineIds?.size ?? 0)}
            {lignesTitresExpires(deadlineCandidatesQuery.data).length > 0 && (
              <ul className="mt-2 space-y-1">
                {lignesTitresExpires(deadlineCandidatesQuery.data).map((ligne) => (
                  <li key={ligne.employee_id} className="flex items-center justify-between gap-2">
                    <span className="font-medium text-red-700">{ligne.texte}</span>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-7 shrink-0"
                      onClick={() => navigate(`/employees/${ligne.employee_id}`)}
                    >
                      Fiche
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      )}
      {RIB_ALERTS_UI_ENABLED && ribAlerts.length > 0 && (
        <Card className="border-amber-200 bg-amber-50/50">
          <CardHeader className="py-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <Landmark className="h-4 w-4" />
              Alertes RIB ({ribAlerts.length})
            </CardTitle>
          </CardHeader>
          <CardContent className="py-2">
            <ul className="space-y-1 text-sm">
              {ribAlerts.slice(0, 3).map((a) => (
                <li key={a.id} className="flex items-center justify-between gap-2">
                  <span className="text-muted-foreground truncate">{a.title} — {a.message}</span>
                  {a.employee_id && (
                    <Button variant="ghost" size="sm" className="shrink-0 h-7" onClick={() => navigate(`/employees/${a.employee_id}`)}>
                      Fiche
                    </Button>
                  )}
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
      {(ccEmployeesAlert?.count ?? 0) > 0 && (
        <Card className="border-amber-200 bg-amber-50/50">
          <CardHeader className="py-3">
            <CardTitle className="flex items-center gap-2 text-base">
              <FileText className="h-4 w-4" />
              Conventions collectives ({ccEmployeesAlert?.count})
            </CardTitle>
          </CardHeader>
          <CardContent className="py-2">
            <p className="mb-2 text-sm text-muted-foreground">
              {ccEmployeesAlert?.label}
            </p>
            <ul className="space-y-1 text-sm">
              {(ccEmployeesAlert?.employees ?? []).slice(0, 3).map((emp) => (
                <li key={emp.id} className="flex items-center justify-between gap-2">
                  <span className="text-muted-foreground truncate">
                    {displayNamePrenomNom(emp)}
                  </span>
                  <Button
                    variant="ghost"
                    size="sm"
                    className="shrink-0 h-7"
                    onClick={() => navigate(`/employees/${emp.id}`)}
                  >
                    Fiche
                  </Button>
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      )}
      <RhPageHeader
        title="Gestion des Collaborateurs"
        description={
          loading
            ? 'Chargement...'
            : filteredEmployees.length !== employees.length
              ? `${filteredEmployees.length} affichés sur ${employees.length} collaborateurs`
              : `${employees.length} collaborateurs`
        }
        actions={<CreateEmployeeForm />}
      />
      <Card>
        <CardContent className="pt-6">
          <div className="flex gap-4 items-center">
            <div className="relative flex-1">
              <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4" />
              <Input
                placeholder="Rechercher..."
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                className="pl-10"
              />
            </div>
            <div className="w-full min-w-0 max-w-[200px]">
              <Select value={employmentStatusFilter} onValueChange={setEmploymentStatusFilter}>
                <SelectTrigger>
                  <SelectValue placeholder="Statut" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">Tous</SelectItem>
                  <SelectItem value="actifs_et_depart">Actifs et en départ</SelectItem>
                  <SelectItem value="actif">Actifs uniquement</SelectItem>
                  <SelectItem value="en_onboarding">En onboarding</SelectItem>
                  <SelectItem value="en_sortie">En départ</SelectItem>
                  <SelectItem value="sans_cc">Sans convention collective</SelectItem>
                  <SelectItem value="parti">Partis</SelectItem>
                  <SelectItem value="archive">Archivés</SelectItem>
                </SelectContent>
              </Select>
            </div>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Liste des Collaborateurs</CardTitle></CardHeader>
        <CardContent>
          <div
            ref={tableScrollRef}
            className={virtualizeTable ? "max-h-[min(70vh,640px)] overflow-auto" : undefined}
          >
            <Table className="table-fixed">
              <TableHeader
                className={virtualizeTable ? "sticky top-0 z-10 bg-card shadow-sm" : undefined}
              >
                <TableRow>
                  <TableHead className="w-[40%]">Collaborateur</TableHead>
                  <TableHead className="w-[30%]">Poste</TableHead>
                  <TableHead className="w-[25%]">Contrat</TableHead>
                  <TableHead className="w-[5%]" />
                </TableRow>
              </TableHeader>
              <TableBody>
                {loading && (
                  <TableRow>
                    <TableCell colSpan={4} className="py-4">
                      <TableSkeleton rows={6} columns={4} />
                    </TableCell>
                  </TableRow>
                )}
                {error && (
                  <TableRow>
                    <TableCell colSpan={4} className="h-24 text-center text-destructive">
                      {error}
                    </TableCell>
                  </TableRow>
                )}
                {!loading && !error && virtualizeTable && virtualRows.length > 0 && (
                  <TableRow aria-hidden className="border-0 hover:bg-transparent">
                    <TableCell
                      colSpan={4}
                      className="p-0"
                      style={{ height: virtualRows[0].start }}
                    />
                  </TableRow>
                )}
                {!loading &&
                  !error &&
                  (virtualizeTable
                    ? virtualRows.map((virtualRow) => {
                        const employee = filteredEmployees[virtualRow.index];
                        return <EmployeesTableRow key={employee.id} employee={employee} />;
                      })
                    : filteredEmployees.map((employee) => (
                        <EmployeesTableRow key={employee.id} employee={employee} />
                      )))}
                {!loading && !error && virtualizeTable && virtualRows.length > 0 && (
                  <TableRow aria-hidden className="border-0 hover:bg-transparent">
                    <TableCell
                      colSpan={4}
                      className="p-0"
                      style={{
                        height:
                          rowVirtualizer.getTotalSize() -
                          (virtualRows[virtualRows.length - 1]?.end ?? 0),
                      }}
                    />
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>
      </div>
    </>
  );
}
