// Bandeau rouge du tableau de bord (01/12/2026) : une société sans salarié
// commence par le dépôt de ses DSN. Affiché par le tableau de bord selon
// `afficherBandeauDepotDsn`.

import { Link } from 'react-router-dom';
import { FileUp } from 'lucide-react';

import { Button } from '@/components/ui/button';
import { RH_DSN_IMPORT_URL } from '@/features/dsn-import/lib/importRh';

export function BandeauDepotDsn({ societe }: { societe?: string | null }) {
  return (
    <section
      aria-label="Dépôt des DSN"
      className="rounded-xl border-2 border-red-700 bg-red-600 p-5 text-white shadow-lg md:p-6"
    >
      <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div className="space-y-1.5">
          <h2 className="text-xl font-bold">Dépôt des DSN</h2>
          <p className="text-sm text-red-50 md:text-base">
            {societe ?? 'Cette société'} n’a encore aucun salarié dans Martine. Déposez les DSN
            envoyées par l’ancien logiciel, de janvier au dernier mois payé : Martine reprend la
            société, sa convention collective, ses salariés et les cumuls de l’année.
          </p>
        </div>
        <Button
          asChild
          size="lg"
          className="shrink-0 bg-white font-semibold text-red-700 hover:bg-red-50 hover:text-red-800"
        >
          <Link to={RH_DSN_IMPORT_URL}>
            <FileUp className="mr-2 h-5 w-5" />
            Déposer des DSN
          </Link>
        </Button>
      </div>
    </section>
  );
}
