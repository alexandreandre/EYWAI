import { Link, useLocation } from 'react-router-dom';
import { Download } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { etatPourModeGroupe } from '@/features/payroll/utils/retourModeGroupe';

/** Où mène « Exporter la paie » : la page des exports (comptabilité, virements, DSN). */
export const URL_EXPORTER_LA_PAIE = '/exports';

interface ExportPayrollButtonProps {
  className?: string;
  fullWidth?: boolean;
  size?: 'sm' | 'default';
}

/**
 * « Exporter la paie », sous « Lancer la paie » (retour d'Elsa du 26/12 : les
 * exports étaient trop cachés). Toujours ouvert : la page dit ce qui est prêt.
 */
export function ExportPayrollButton({ className, fullWidth = false, size = 'sm' }: ExportPayrollButtonProps) {
  const location = useLocation();
  return (
    <Button
      asChild
      size={size}
      variant="outline"
      className={cn('gap-2 border-primary/40 text-primary shadow-sm hover:bg-primary/10', fullWidth && 'w-full', className)}
      title="Exports de la paie : comptabilité, virements, DSN"
    >
      <Link to={URL_EXPORTER_LA_PAIE} state={etatPourModeGroupe(location)} data-testid="exporter-la-paie">
        <Download className="h-4 w-4 shrink-0" aria-hidden />
        Exporter la paie
      </Link>
    </Button>
  );
}
