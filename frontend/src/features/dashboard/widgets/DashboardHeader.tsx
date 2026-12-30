import { RhPageHeader } from '@/components/layout';
import { Button } from '@/components/ui/button';
import { Sparkles } from 'lucide-react';
import { LaunchPayrollButton } from '@/features/payroll/components/LaunchPayrollButton';

interface DashboardHeaderProps {
  firstName: string;
  dateLabel: string;
  onCopilotClick: () => void;
}

export function DashboardHeader({
  firstName,
  dateLabel,
  onCopilotClick,
}: DashboardHeaderProps) {
  return (
    <RhPageHeader
      title={`Bonjour ${firstName},`}
      description={dateLabel}
      afterDescription={<p className="text-sm text-muted-foreground">Cockpit de pilotage RH</p>}
      actions={
        <>
          <LaunchPayrollButton />
          <Button
            onClick={onCopilotClick}
            variant="outline"
            className="border-primary/40 text-primary hover:bg-primary/10 hover:text-primary"
          >
            <Sparkles className="h-4 w-4 mr-2" />
            Demander à l&apos;IA
          </Button>
        </>
      }
    />
  );
}
