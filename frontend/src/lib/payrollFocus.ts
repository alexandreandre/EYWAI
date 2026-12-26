/**
 * Mode paie — navigation réduite pendant la reprise client.
 *
 * Ne laisse accessible que la paie et ce dont la paie a besoin. S'applique à
 * tous les comptes client ; les administrateurs plateforme MARTINE conservent la
 * navigation complète.
 *
 * Spec : docs/superpowers/specs/2026-08-27-mode-paie-navigation-design.md
 */

import { isPlatformAdmin, type PlatformAdminUser } from '@/lib/platformAdmin';

/** Les 20 entrées de menu conservées en mode paie. */
export const PAYROLL_FOCUS_NAV_URLS: readonly string[] = [
  '/',
  '/employees',
  '/schedules',
  '/leaves',
  // Suivi IJSS / CPAM : l'alerte d'un bulletin en arrêt subrogé y renvoie
  // (« validez le montant CPAM dans Suivi IJSS avant clôture paie ») ; la
  // page restait fermée en mode paie (12/10).
  '/suivi-ijss',
  '/suivi-temps-travail',
  '/expenses',
  '/saisies',
  '/salary-seizures',
  '/salary-advances',
  '/employee-loans',
  '/simulation',
  '/rates',
  '/taux-pas',
  '/exports',
  '/payroll',
  // Les départs font partie du parcours paie (STC, bulletin du dernier
  // mois) : sans cette entrée, un salarié sorti était introuvable
  // (retour Gaëlle 04/09, dossier salarié 086).
  '/employee-exits',
  // La page Entreprise porte les réglages qui produisent la paie : arrêté de
  // la période de paie, fenêtre des variables corrigée à la main, barèmes de
  // mutuelle. Exclue le 27/08 comme « administration », elle est devenue un
  // passage obligé de la reprise (retour Alexandre 11/09 : clic sur la
  // société → renvoyé au tableau de bord, paramétrage impossible).
  '/company',
  // Import des DSN par le RH (30/11) : l'experte-comptable dépose elle-même
  // les DSN de ses clients pour reprendre leur paie. Sans cette entrée, la
  // page restait fermée aux comptes client, tous en mode paie.
  '/dsn-import',
  // Augmentations (collectives comprises) : demandées par l'experte-comptable
  // le 16/12 pour appliquer une hausse à tous les salariés, ouvertes à tous les
  // comptes sur décision de la cliente (23/12). Elles changent le salaire de base.
  '/augmentations-et-promotions',
];

/**
 * Routes atteignables sans figurer dans le menu RH.
 *
 * - `/payslips` : édition d'un bulletin. `/employees/:id` et `/payroll/:id`
 *   sont déjà couvertes par le préfixe de leur entrée de menu, pas celle-ci.
 * - Les files de validation manager sont le transport d'actions qui sont, elles,
 *   dans le périmètre : valider un bulletin, approuver une note de frais ou une
 *   avance. Les couper reviendrait à priver les directeurs de leur seul rôle.
 *   Elles vivent dans `menuItems.manager` et ne remontent donc pas dans le menu RH.
 */
const PAYROLL_FOCUS_EXTRA_PREFIXES: readonly string[] = [
  '/payslips',
  '/approvals',
  '/leave-requests',
  '/cet-requests',
  // Anciennes entrées de menu devenues de pures redirections vers
  // /suivi-temps-travail : atteignables pour que les liens directs
  // continuent de rediriger, absentes du menu.
  '/suivi-contingent-hs',
  '/suivi-modulation',
  // Aucun mouvement CET dans le groupe pour l'instant : hors menu en mode
  // paie, mais la route reste atteignable.
  '/suivi-cet',
  // Tableau de bord d'un groupe de sociétés (`/groups/:groupId`) : c'est par
  // là qu'une gestionnaire multi-sociétés passe d'une société à l'autre.
  // L'entrée est construite dynamiquement par la barre latérale, elle ne
  // figure donc pas dans la liste NAV (retour Alexandre 11/09).
  '/groups',
  // Support : lien du pied de la barre latérale, hors des sections de menu.
  // Sans lui, la gestionnaire ne pouvait pas ouvrir de ticket (05/10).
  '/support',
];

/** Comptes conservant la navigation complète en plus des admins plateforme. */
export const PAYROLL_FOCUS_BYPASS_EMAILS: readonly string[] = [
  'alexandreandre2004@gmail.com',
];

export type PayrollFocusUser = PlatformAdminUser & { email?: string };

function normalizePath(pathname: string): string {
  const path = pathname.split('?')[0].split('#')[0];
  return path.length > 1 && path.endsWith('/') ? path.slice(0, -1) : path;
}

/** Le chemin est-il atteignable quand le mode paie est actif ? */
export function isPayrollFocusAllowed(pathname: string): boolean {
  const path = normalizePath(pathname);
  if (path === '/') return true;
  return [...PAYROLL_FOCUS_NAV_URLS, ...PAYROLL_FOCUS_EXTRA_PREFIXES].some(
    (prefix) =>
      prefix !== '/' && (path === prefix || path.startsWith(`${prefix}/`)),
  );
}

/** État de navigation posé par le renvoi vers l'accueil d'une page hors mode paie. */
export function etatHorsModePaie(pathname: string): { horsModePaie: string } {
  return { horsModePaie: normalizePath(pathname) };
}

/**
 * Le message de l'accueil après un renvoi hors mode paie ; `null` sans renvoi.
 * Avant, la page demandée renvoyait à l'accueil sans rien dire (revue DA du 03/11).
 */
export function messageHorsModePaie(state: unknown): string | null {
  if (!state || typeof state !== 'object') return null;
  const chemin = (state as { horsModePaie?: unknown }).horsModePaie;
  if (typeof chemin !== 'string' || !chemin) return null;
  return 'Cette page ne fait pas partie du mode paie. Retour à l’accueil : le menu liste les écrans de la paie.';
}

/** Le mode paie s'applique-t-il à cet utilisateur ? */
/**
 * Mode paie coupé pour tout le site : réglage de build `VITE_PAYROLL_FOCUS=off`
 * (site de test, demande d'Elsa du 26/12 : « débloquer toutes les
 * fonctionnalités »). Réversible sans code : variable GitHub `PAYROLL_FOCUS`
 * du déploiement de test (`on` rétablit le menu réduit au déploiement suivant).
 */
export function modePaieCoupeSurCeSite(
  env: Record<string, unknown> | undefined = import.meta.env,
): boolean {
  return String(env?.VITE_PAYROLL_FOCUS ?? '').trim().toLowerCase() === 'off';
}

export function isPayrollFocusActive(
  user: PayrollFocusUser | null | undefined,
): boolean {
  if (!user) return false;
  if (modePaieCoupeSurCeSite()) return false;
  if (isPlatformAdmin(user)) return false;
  const email = user.email?.trim().toLowerCase();
  if (email && PAYROLL_FOCUS_BYPASS_EMAILS.includes(email)) return false;
  return true;
}

export type PayrollFocusSection = 'team' | 'gestion' | 'paie';

/**
 * Filtre une section de navigation. Le filtrage est par section et non par URL
 * seule : `/schedules` apparaît dans Gestion (« Calendriers ») et dans le
 * parcours paie (« Calendrier »), et seule la seconde doit survivre.
 */
export function restrictToPayrollFocus<
  TItem extends { url: string },
  TGroup extends { items: TItem[] },
>(section: PayrollFocusSection, groups: TGroup[]): TGroup[] {
  // Filtre sur la liste des entrées de MENU, pas sur l'atteignabilité :
  // une route peut rester atteignable (EXTRA_PREFIXES) sans être affichée.
  // Une seule source de vérité : la liste NAV. Garde '/schedules' hors de la
  // section Effectifs si elle venait à l'y dupliquer (l'entrée vit dans le
  // groupe paie).
  const keep = (item: TItem) =>
    PAYROLL_FOCUS_NAV_URLS.includes(item.url) &&
    !(section === 'team' && item.url === '/schedules') &&
    // De Gestion, seules les augmentations : « Calendriers » vit dans la paie.
    (section !== 'gestion' || item.url === '/augmentations-et-promotions');
  return groups
    .map((group) => ({ ...group, items: group.items.filter(keep) }))
    .filter((group) => group.items.length > 0);
}
