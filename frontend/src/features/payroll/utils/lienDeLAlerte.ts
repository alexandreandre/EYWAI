import { lienModifierFiche } from '@/features/employee-detail/utils/lienModification';

/**
 * L'écran où se corrige une alerte de bulletin, quand il est connu.
 *
 * Retour de l'expert-comptable du 16/12/2026 : une alerte (RIB, mutuelle…) ne
 * menait nulle part, il fallait repasser par la fiche du salarié pour corriger.
 * Une alerte qui se corrige sur la fiche y mène, formulaire ouvert ; l'effectif
 * mène aux paramètres de paie de la société. Les autres alertes restent sans lien.
 */
export interface LienDAlerte {
  href: string;
  libelle: string;
}

const SUR_LA_FICHE = /^(prevoyance|mutuelle|iban|rib|nir|pcs|classification)/;
const EFFECTIF = /^effectif/;

export function lienDeLAlerte(code: string | null | undefined, employeeId: string | null | undefined): LienDAlerte | null {
  const c = String(code ?? '').trim().toLowerCase();
  if (!c) return null;
  if (EFFECTIF.test(c)) {
    return { href: '/company?tab=paie&section=taux-paie', libelle: 'Saisir l’effectif de la société' };
  }
  if (!employeeId) return null;
  if (SUR_LA_FICHE.test(c) || c === 'prime_anciennete_classification_manquante') {
    return { href: lienModifierFiche(employeeId), libelle: 'Corriger sur la fiche' };
  }
  return null;
}
