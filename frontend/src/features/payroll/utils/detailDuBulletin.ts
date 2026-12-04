/**
 * Onglet « Détail » du bulletin (retour du 04/12/2026 : « Sur Silae, j'ai tout à
 * l'écran, tout détaillé avec toutes les lignes, toutes les cotisations »).
 *
 * Les valeurs viennent du bulletin enregistré, telles quelles ; une valeur que
 * le bulletin n'a pas s'écrit « — », jamais un zéro inventé.
 */

export const ABSENT = '—';

const MONTANT = new Intl.NumberFormat('fr-FR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const TAUX = new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 4 });

/** « 1 234,56 » (espace insécable remplacée par une espace simple), ou « — ». */
export function montant(valeur: number | null | undefined): string {
  if (valeur === null || valeur === undefined || !Number.isFinite(valeur)) return ABSENT;
  return MONTANT.format(valeur).replace(/\u202f|\u00a0/g, ' ');
}

/** Un taux ou une quantité sans zéros inutiles : « 6,9 », « 0,016 », « 151,67 », ou « — ». */
export function taux(valeur: number | null | undefined): string {
  if (valeur === null || valeur === undefined || !Number.isFinite(valeur)) return ABSENT;
  return TAUX.format(valeur).replace(/\u202f|\u00a0/g, ' ');
}

/** Gain ou retenue d'une ligne de brut : vide quand la ligne n'en a pas (l'autre colonne la porte). */
export function montantDeLigne(valeur: number | null | undefined): string {
  return valeur === null || valeur === undefined ? '' : montant(valeur);
}

/** « 151,67 h », « 9,38 j », « 15 322,50 € » ; « — » sans unité si absent. */
export function valeurAvecUnite(valeur: number | null | undefined, unite: string): string {
  if (valeur === null || valeur === undefined || !Number.isFinite(valeur)) return ABSENT;
  return `${montant(valeur)} ${unite}`;
}

const STATUTS: Record<string, string> = {
  valide: 'Validé',
  brouillon: 'Brouillon, non validé',
};

export function statutDuBulletin(statut: string | null | undefined): string {
  return STATUTS[statut ?? ''] ?? (statut || 'Brouillon, non validé');
}

/** Onglets de l'écran du bulletin ; `?onglet=` dans le lien choisit celui d'ouverture. */
export const ONGLETS_DU_BULLETIN = ['detail', 'corriger', 'bulletin', 'historique', 'comparaison', 'tendance'] as const;
export type OngletDuBulletin = (typeof ONGLETS_DU_BULLETIN)[number];

export function ongletDemande(valeur: string | null | undefined, parDefaut: string): string {
  return valeur && (ONGLETS_DU_BULLETIN as readonly string[]).includes(valeur) ? valeur : parDefaut;
}

/** Lien de la liste des bulletins vers l'onglet « Détail ». */
export function lienDuDetail(payslipId: string): string {
  return `/payslips/${encodeURIComponent(payslipId)}/edit?onglet=detail`;
}
