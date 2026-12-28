import { Link, useLocation } from 'react-router-dom';
import { Download } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { etatPourModeGroupe } from '@/features/payroll/utils/retourModeGroupe';

/** Où mène le bouton : la page des exports (comptabilité, virements, DSN). */
export const URL_EXPORTER_LA_PAIE = '/exports';

/** « Exporter la paie » laissait croire à un téléchargement des bulletins (Elsa, 28/12). */
export const LIBELLE_EXPORTER_LA_PAIE = 'Déclaration / Paiement / Export';

interface ExportPayrollButtonProps {
  className?: string;
  fullWidth?: boolean;
  size?: 'sm' | 'default';
}

/**
 * « Déclaration / Paiement / Export », sous « Lancer la paie » (retour d'Elsa du 26/12 : les
 * exports étaient trop cachés). Toujours ouvert : la page dit ce qui est prêt.
 */
export function ExportPayrollButton({ className, fullWidth = false, size = 'sm' }: ExportPayrollButtonProps) {
  const location = useLocation();
  return (
    <Button
      asChild
      size={size}
      variant="outline"
      className={cn('gap-1.5 border-primary/40 px-2 text-xs text-primary shadow-sm hover:bg-primary/10', fullWidth && 'w-full', className)}
      title="DSN, virements et écritures comptables"
    >
      <Link to={URL_EXPORTER_LA_PAIE} state={etatPourModeGroupe(location)} data-testid="exporter-la-paie">
        <Download className="h-4 w-4 shrink-0" aria-hidden />
        {LIBELLE_EXPORTER_LA_PAIE}
      </Link>
    </Button>
  );
}
