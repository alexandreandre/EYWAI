import { Link, useLocation } from 'react-router-dom';
import { Download } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { etatPourModeGroupe } from '@/features/payroll/utils/retourModeGroupe';

/** Où mène « Déclarer, payer, exporter » : la page des exports (DSN, virements, comptabilité). */
export const URL_EXPORTER_LA_PAIE = '/exports';

export const LIBELLE_EXPORTER_LA_PAIE = 'Déclarer, payer, exporter';

interface ExportPayrollButtonProps {
  className?: string;
  fullWidth?: boolean;
  size?: 'sm' | 'default';
}

/**
 * « Déclarer, payer, exporter », sous « Lancer la paie » (retour d'Elsa du 26/12 :
 * les exports étaient trop cachés ; du 28/12 : « Exporter la paie » faisait croire
 * à un téléchargement). Toujours ouvert : la page dit ce qui est prêt.
 */
export function ExportPayrollButton({ className, fullWidth = false, size = 'sm' }: ExportPayrollButtonProps) {
  const location = useLocation();
  return (
    <Button
      asChild
      size={size}
      variant="outline"
      className={cn('gap-1.5 px-2 text-xs border-primary/40 text-primary shadow-sm hover:bg-primary/10', fullWidth && 'w-full', className)}
      title="DSN, virements et exports comptables du mois"
    >
      <Link to={URL_EXPORTER_LA_PAIE} state={etatPourModeGroupe(location)} data-testid="exporter-la-paie">
        <Download className="h-3.5 w-3.5 shrink-0" aria-hidden />
        {LIBELLE_EXPORTER_LA_PAIE}
      </Link>
    </Button>
  );
}
