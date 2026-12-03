/**
 * Sociétés de test : des sociétés fictives où l'on essaie Martine (dépôt de DSN,
 * paies d'essai) sans toucher aux vraies. Mêmes règles que le serveur
 * (backend/app/modules/companies/domain/societes_de_test.py) : l'écran n'offre que
 * ce que le serveur acceptera, et le serveur garde le dernier mot.
 */

export const PREFIXE_SOCIETE_DE_TEST = 'Test — ';
export const LIMITE_SOCIETES_DE_TEST = 5;
export const LONGUEUR_MIN_NOM = 2;
export const LONGUEUR_MAX_NOM = 80;

export const LIBELLE_SOCIETE_DE_TEST = 'Société de test';
export const TEXTE_BANDEAU_SOCIETE_DE_TEST = "Société de test : rien n'est déclaré ni envoyé";
export const DETAIL_SOCIETE_DE_TEST =
  "Société fictive pour essayer Martine : elle n'est visible que de son créateur " +
  "et n'est mêlée à aucune vraie société.";

/**
 * Nature d'un fichier DSN à l'écran. Une société de test ne produit que des
 * fichiers d'essai : le serveur l'impose, l'écran le dit.
 */
export function libelleFichierDsn(essai: boolean, societeDeTest: boolean): string {
  if (societeDeTest) return "fichier d'essai (société de test)";
  return essai ? "fichier d'essai" : 'fichier réel';
}

/** Ce que l'écran sait d'un accès (sous-ensemble de CompanyAccess). */
export interface AccesSociete {
  company_id: string;
  company_name: string;
  role: string;
  is_primary?: boolean;
  lecture_seule?: boolean;
  societe_de_test?: boolean;
  societe_de_test_creee_par?: string | null;
}

const ROLES_CREATEURS = new Set(['admin', 'rh']);
const PREFIXE_TAPE = /^\s*test\s*[—–\-:]\s*/i;

function resserrer(texte: string | null | undefined): string {
  return (texte ?? '').split(/\s+/).filter(Boolean).join(' ');
}

/** Le nom saisi sans « Test — » ni espaces en trop. */
function nomSansPrefixe(saisi: string): string {
  return resserrer(saisi).replace(PREFIXE_TAPE, '').trim();
}

/** Le nom que portera la société : « Test — <nom saisi> ». */
export function nomSocieteDeTest(saisi: string): string {
  return `${PREFIXE_SOCIETE_DE_TEST}${nomSansPrefixe(saisi)}`;
}

/** Message qui dit pourquoi le nom saisi n'est pas accepté, sinon null. */
export function erreurNomSocieteDeTest(saisi: string): string | null {
  const nom = nomSansPrefixe(saisi);
  if (nom.length < LONGUEUR_MIN_NOM) {
    return `Donnez un nom d'au moins ${LONGUEUR_MIN_NOM} caractères à la société de test.`;
  }
  if (nom.length > LONGUEUR_MAX_NOM) {
    return `Le nom de la société de test ne dépasse pas ${LONGUEUR_MAX_NOM} caractères.`;
  }
  return null;
}

/** RH ou admin d'au moins une société, hors compte en consultation. */
export function peutCreerSocieteDeTest(
  acces: readonly AccesSociete[],
  estAdminPlateforme: boolean,
): boolean {
  if (estAdminPlateforme) return true;
  if (acces.some((a) => a.lecture_seule)) return false;
  return acces.some((a) => ROLES_CREATEURS.has(a.role));
}

/** Son créateur, un admin de la société ou un admin de la plateforme. */
export function peutSupprimerSocieteDeTest(
  societe: AccesSociete | null | undefined,
  userId: string | null | undefined,
  estAdminPlateforme: boolean,
): boolean {
  if (!societe?.societe_de_test) return false;
  if (estAdminPlateforme) return true;
  if (societe.lecture_seule) return false;
  if (userId && societe.societe_de_test_creee_par === userId) return true;
  return societe.role === 'admin';
}

/** Sociétés de test que ce compte a créées et voit encore. */
export function societesDeTestCreeesPar(
  acces: readonly AccesSociete[],
  userId: string | null | undefined,
): number {
  if (!userId) return 0;
  return acces.filter((a) => a.societe_de_test && a.societe_de_test_creee_par === userId)
    .length;
}

/** Le nom tapé pour confirmer une suppression : à l'identique, aux espaces près. */
export function confirmationSuppressionValide(saisie: string, nom: string): boolean {
  const attendu = resserrer(nom);
  return attendu.length > 0 && resserrer(saisie) === attendu;
}

/**
 * Le sélecteur de société s'affiche dès qu'il y a un choix à faire, ou une
 * société de test à créer.
 */
export function afficherSelecteurDeSociete(
  acces: readonly AccesSociete[],
  peutCreer: boolean,
): boolean {
  return acces.length > 1 || (peutCreer && acces.length > 0);
}

/** Où aller après la suppression : la société principale, sinon la première autre. */
export function societeApresSuppression(
  acces: readonly AccesSociete[],
  supprimeeId: string,
): string | null {
  const autres = acces.filter((a) => a.company_id !== supprimeeId);
  const principale = autres.find((a) => a.is_primary && !a.societe_de_test);
  const reelle = autres.find((a) => !a.societe_de_test);
  return (principale ?? reelle ?? autres[0])?.company_id ?? null;
}
