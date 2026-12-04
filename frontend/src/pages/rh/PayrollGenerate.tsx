import { isAxiosError } from 'axios';
import { useLocation, useNavigate } from 'react-router-dom';
import { destinationDeFermeture } from '@/features/payroll/utils/retourModeGroupe';
import {
  useEmployeesSummaryQuery,
  usePayrollEmployeesQuery,
} from '@/hooks/queries/useEmployeesQuery';
import { GeneratePayrollModal } from '@/features/dashboard/widgets/GeneratePayrollModal';
import { PageFetchIndicator } from '@/components/skeletons/PageFetchIndicator';

function employeesQueryErrorMessage(error: unknown): string | null {
  if (!error) return null;
  if (isAxiosError(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
  }
  if (error instanceof Error && error.message) return error.message;
  return 'Impossible de charger la liste des collaborateurs.';
}

export default function PayrollGenerate() {
  const navigate = useNavigate();
  const location = useLocation();
  const employeesQuery = usePayrollEmployeesQuery();
  const allEmployeesQuery = useEmployeesSummaryQuery('all');
  const employees = (employeesQuery.data ?? []).map((employee) => ({
    id: employee.id,
    first_name: employee.first_name,
    last_name: employee.last_name,
    nom_usage: employee.nom_usage ?? null,
    payroll_eligible: employee.payroll_eligible,
    missing_payroll_fields: employee.missing_payroll_fields,
    employment_status: employee.employment_status,
    exit_last_working_day: employee.exit_last_working_day,
  }));

  const employeesLoading =
    (employeesQuery.isLoading && !employeesQuery.data) ||
    (allEmployeesQuery.isLoading && !allEmployeesQuery.data);
  const employeesError =
    employeesQueryErrorMessage(employeesQuery.error) ??
    employeesQueryErrorMessage(allEmployeesQuery.error);

  const handleClose = () => {
    // Annuler / Échap : retour à la page d'où l'on vient (la page Paie à défaut).
    // La navigation vers les bulletins après un SUCCÈS passe par onNavigateTo,
    // déclenchée par le modal lui-même (retour Gaëlle 04/09 + revue : ne pas
    // détourner l'annulation).
    navigate(destinationDeFermeture(location.state), { replace: true });
  };

  const handleRetryEmployees = () => {
    void employeesQuery.refetch();
    void allEmployeesQuery.refetch();
  };

  const handleNavigateTo = (path: string) => {
    navigate(path);
  };

  return (
    <>
      <PageFetchIndicator isFetching={employeesQuery.isFetching || allEmployeesQuery.isFetching} />
      <GeneratePayrollModal
        isOpen
        onClose={handleClose}
        employees={employees}
        allEmployees={allEmployeesQuery.data ?? []}
        employeesLoading={employeesLoading}
        employeesError={employeesError}
        onRetryEmployees={handleRetryEmployees}
        onNavigateTo={handleNavigateTo}
      />
    </>
  );
}
