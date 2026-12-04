import type { CompanyCollectiveAgreementWithDetails } from '@/api/collectiveAgreements';

/** CC encore affiliée à l'entreprise (catalogue actif). */
export function isAffiliatedCompanyAgreement(
  agreement: CompanyCollectiveAgreementWithDetails,
): boolean {
  return agreement.agreement_details?.is_active !== false;
}

/** CC affiliées actives, triées par ordre d'ajout (assigned_at croissant). */
export function sortAffiliatedCompanyAgreements(
  agreements: CompanyCollectiveAgreementWithDetails[],
): CompanyCollectiveAgreementWithDetails[] {
  return [...agreements]
    .filter(isAffiliatedCompanyAgreement)
    .sort((a, b) => {
      const ta = Date.parse(a.assigned_at || '') || 0;
      const tb = Date.parse(b.assigned_at || '') || 0;
      return ta - tb;
    });
}

/** Première CC affiliée chronologique, ou null si aucune. */
export function getDefaultCompanyCollectiveAgreementId(
  agreements: CompanyCollectiveAgreementWithDetails[],
): string | null {
  const sorted = sortAffiliatedCompanyAgreements(agreements);
  return sorted[0]?.collective_agreement_id ?? null;
}

/**
 * Conserve currentId s'il pointe encore vers une CC affiliée ;
 * sinon retourne la première CC affiliée chronologique.
 * Pour une saisie neuve (création, simulation) seulement : une fiche existante
 * garde sa convention (`avertissementConventionDeLaFiche`, D5).
 */
export function resolveDefaultCollectiveAgreementId(
  agreements: CompanyCollectiveAgreementWithDetails[],
  currentId?: string | null,
): string | null {
  const affiliated = sortAffiliatedCompanyAgreements(agreements);
  if (affiliated.length === 0) return null;
  if (
    currentId &&
    affiliated.some((a) => a.collective_agreement_id === currentId)
  ) {
    return currentId;
  }
  return affiliated[0].collective_agreement_id;
}

/** Le choix « Aucune » : la fiche n'a pas de convention. */
export const MESSAGE_CONVENTION_NON_RENSEIGNEE =
  'Convention collective non renseignée sur cette fiche.';

/** D5 : la convention de la fiche n'est pas (ou plus) une convention de la société. */
export const MESSAGE_CONVENTION_HORS_LISTE =
  "La convention de cette fiche n'est pas dans les conventions de la société : Martine la garde telle quelle. Si elle a changé, choisissez la bonne dans la liste et enregistrez.";

/** L'option qui montre, dans la liste, la convention de la fiche absente de celles de la société. */
export const LIBELLE_CONVENTION_HORS_LISTE = 'Convention de la fiche (hors liste de la société)';

/**
 * Vrai si la fiche porte une convention qui n'est pas une convention active de la
 * société. Faux tant que la liste de la société est vide (pas encore chargée, ou
 * société sans convention) : on ne peut pas en juger.
 */
export function conventionHorsListe(
  agreements: CompanyCollectiveAgreementWithDetails[],
  currentId?: string | null,
): boolean {
  if (!currentId) return false;
  const affiliated = sortAffiliatedCompanyAgreements(agreements);
  if (affiliated.length === 0) return false;
  return !affiliated.some((a) => a.collective_agreement_id === currentId);
}

/**
 * D5 : sur une fiche existante, l'écran ne change jamais la convention du
 * salarié. Il l'affiche telle quelle et avertit : convention hors des conventions
 * de la société, ou fiche sans convention alors que la société en a.
 * (Avant : la 1re convention de la société la remplaçait sans rien dire, et
 * l'enregistrement de la fiche l'écrivait.)
 */
export function avertissementConventionDeLaFiche(
  agreements: CompanyCollectiveAgreementWithDetails[],
  currentId?: string | null,
): string | null {
  if (conventionHorsListe(agreements, currentId)) return MESSAGE_CONVENTION_HORS_LISTE;
  if (!currentId && sortAffiliatedCompanyAgreements(agreements).length > 0) {
    return MESSAGE_CONVENTION_NON_RENSEIGNEE;
  }
  return null;
}
