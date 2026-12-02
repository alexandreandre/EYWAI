import { useAuth } from '@/contexts/AuthContext';
import { useCompanyOptional } from '@/contexts/CompanyContext';
import { isPlatformAdmin } from '@/lib/platformAdmin';
import {
  afficherSelecteurDeSociete,
  peutCreerSocieteDeTest,
  peutSupprimerSocieteDeTest,
} from '@/lib/societesDeTest';

/** Ce que le compte peut faire des sociétés de test, et si le sélecteur s'affiche. */
export function useSocietesDeTest() {
  const { user } = useAuth();
  const contexte = useCompanyOptional();
  const acces = contexte?.accessibleCompanies ?? [];
  const estAdminPlateforme = isPlatformAdmin(user);
  const peutCreer = !user?.consultation && peutCreerSocieteDeTest(acces, estAdminPlateforme);
  return {
    peutCreer,
    peutSupprimer: peutSupprimerSocieteDeTest(
      contexte?.activeCompany ?? null,
      user?.id,
      estAdminPlateforme,
    ),
    afficherSelecteur: afficherSelecteurDeSociete(acces, peutCreer),
  };
}
