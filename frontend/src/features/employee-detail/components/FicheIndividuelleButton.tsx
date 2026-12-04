import { useState } from 'react';
import { FileSpreadsheet } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { FicheIndividuelleDialog } from '@/features/employee-detail/components/FicheIndividuelleDialog';

/**
 * « Fiche individuelle » de la fiche salarié (lot L18, 27/11/2026) : les
 * bulletins du salarié mois par mois, simple ou détaillée, Excel ou PDF.
 */
export function FicheIndividuelleButton({ employeeId }: { employeeId: string }) {
  const [ouverte, setOuverte] = useState(false);

  return (
    <>
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="w-full sm:w-auto"
        onClick={() => setOuverte(true)}
        data-testid="ouvrir-fiche-individuelle"
      >
        <FileSpreadsheet className="mr-2 h-4 w-4" aria-hidden />
        Fiche individuelle
      </Button>
      <FicheIndividuelleDialog open={ouverte} onOpenChange={setOuverte} employeeId={employeeId} />
    </>
  );
}
