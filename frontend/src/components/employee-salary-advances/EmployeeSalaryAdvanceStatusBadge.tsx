import { Badge } from '@/components/ui/badge';
import type { SalaryAdvance, SalaryAdvanceStatus } from '@/api/saisiesAvances';
import { getStatusBadgeConfig } from '@/lib/employeeSalaryAdvancesUtils';

export function EmployeeSalaryAdvanceStatusBadge({
  status,
  advance,
}: {
  status: SalaryAdvanceStatus;
  /** Pour dire « Annulée » ou « Refusée » d'une avance « rejected ». */
  advance?: SalaryAdvance;
}) {
  const { variant, icon: Icon, label } = getStatusBadgeConfig(status, advance);
  return (
    <Badge variant={variant}>
      <Icon className="mr-1 h-3 w-3" />
      {label}
    </Badge>
  );
}
