import { AlertTriangle } from 'lucide-react';

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { alerteCodePcsCadre, codePcsDe } from '@/features/pcs-ese/pcsEse';

type Props = {
  statut: string | null | undefined;
  classification: unknown;
  onOpenEdit: () => void;
};

/**
 * Sur la fiche : un cadre qui porte un code d'employé, d'ouvrier ou « 9999 » (codes repris de
 * Quadra chez MAJI, 03/12). Rien n'est bloqué ; le code se change dans la fiche.
 */
export function AlertePcsCadre({ statut, classification, onOpenEdit }: Props) {
  const message = alerteCodePcsCadre(codePcsDe(classification), statut);
  if (!message) return null;

  return (
    <Alert variant="default" className="border-amber-300 bg-amber-50/80">
      <AlertTriangle className="h-4 w-4 text-amber-700" />
      <AlertTitle className="text-amber-900">Code PCS-ESE à revoir</AlertTitle>
      <AlertDescription className="space-y-3 text-amber-900/90">
        <p>{message}</p>
        <Button
          type="button"
          size="sm"
          variant="outline"
          className="border-amber-300 bg-white"
          onClick={onOpenEdit}
        >
          Modifier la fiche
        </Button>
      </AlertDescription>
    </Alert>
  );
}
