import { Link } from 'react-router-dom';

import type { LienDAlerte } from '@/features/payroll/utils/lienDeLAlerte';

/** « Corriger au calendrier → » : le lien d'une alerte vers l'écran qui la corrige. */
export function LienVersLEcran({ lien }: { lien: LienDAlerte | null }) {
  if (!lien) return null;
  return (
    <Link
      to={lien.href}
      className="whitespace-nowrap font-medium text-primary underline underline-offset-2 hover:text-primary/80"
      data-testid="lien-alerte"
    >
      {lien.libelle} →
    </Link>
  );
}
