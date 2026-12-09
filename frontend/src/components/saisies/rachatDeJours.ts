/**
 * Rachat de jours de repos d'un forfait jours (retour d'Elsa du 09/12) : le nombre de
 * jours et la majoration donnent le montant ; le moteur applique le régime des jours
 * rachetés (`payroll/engine/rachat_jours_forfait.py`).
 */
export const PRIME_RACHAT_DE_JOURS = 'rachat_jours_repos';

/** Minimum légal (C. trav. L3121-59), proposé d'office. */
export const MAJORATION_PAR_DEFAUT = 10;

export interface ValeurDuJourRachete {
  au_forfait_jours: boolean;
  /** Prix d'un jour avant majoration ; null : fiche sans salaire, ou pas au forfait jours. */
  valeur_jour: number | null;
  majoration_minimale: number;
}

/** Jours × valeur d'un jour × majoration, au centime ; null tant qu'il manque un nombre. */
export function montantDuRachat(
  jours: number | '',
  valeurJour: number | null | undefined,
  majoration: number | '',
): number | null {
  if (jours === '' || jours <= 0 || !valeurJour || majoration === '' || majoration < 0) return null;
  return Math.round((jours * valeurJour * (100 + majoration)) + Number.EPSILON) / 100;
}

/** Ce qui empêche d'enregistrer un rachat, en clair ; null si tout est là. */
export function erreurDuRachat(saisie: {
  nombreDeSalaries: number;
  jours: number | '';
  auForfaitJours: boolean | null;
}): string | null {
  if (saisie.nombreDeSalaries !== 1) return 'Un rachat de jours se saisit pour un seul salarié à la fois.';
  if (saisie.auForfaitJours === false) return "Ce salarié n'est pas au forfait jours : il n'a pas de jours à racheter.";
  if (saisie.jours === '' || saisie.jours <= 0) return 'Indiquez le nombre de jours rachetés.';
  return null;
}

/** Le nombre de jours part avec la saisie : sans lui, pas d'allègement au bulletin. */
export function champsDuRachat(
  catalogPrimeId: string | null | undefined,
  jours: number | '',
): { payroll_quantity?: number; quantity_kind?: 'count' } {
  if (catalogPrimeId !== PRIME_RACHAT_DE_JOURS || jours === '' || jours <= 0) return {};
  return { payroll_quantity: jours, quantity_kind: 'count' };
}

/** « 3 jours », « 1 jour », « 2,5 jours » : sous le montant, dans la liste des primes. */
export function libelleJoursRachetes(saisie: {
  catalog_prime_id?: string | null;
  payroll_quantity?: number | null;
}): string | null {
  if (saisie.catalog_prime_id !== PRIME_RACHAT_DE_JOURS || !saisie.payroll_quantity) return null;
  return `${String(saisie.payroll_quantity).replace('.', ',')} ${saisie.payroll_quantity >= 2 ? 'jours' : 'jour'}`;
}
