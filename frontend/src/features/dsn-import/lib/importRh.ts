/**
 * Import des DSN par le RH de la société (E4, 30/11/2026) et reprise des
 * cumuls du cabinet (E2).
 *
 * Le RH ou l'administrateur de la société dépose lui-même ses DSN, depuis son
 * espace. Le serveur résout chaque SIRET (ses sociétés, une société à créer, ou
 * un refus) ; l'écran, lui, n'a qu'à savoir qui voit l'entrée de menu et quoi
 * dire de la reprise des cumuls.
 */

/** L'écran d'import du RH. */
export const RH_DSN_IMPORT_URL = '/dsn-import';

/** Où s'affiche l'assistant : chez l'équipe Martine ou chez le RH. */
export type EspaceImportDsn = 'super_admin' | 'rh';

/** Les rôles d'une société qui importent ses DSN (comme le serveur). */
const ROLES_QUI_IMPORTENT = new Set(['admin', 'rh']);

/** Le compte peut-il déposer des DSN pour sa société active ? */
export function peutImporterDesDsn(opts: {
  role?: string | null;
  consultation?: boolean;
  platformAdmin?: boolean;
}): boolean {
  if (opts.platformAdmin) return true;
  if (opts.consultation) return false;
  return ROLES_QUI_IMPORTENT.has(String(opts.role ?? ''));
}

/** Les groupes de menu, sans l'entrée d'import quand le compte n'y a pas droit. */
export function avecOuSansImportDsn<TItem extends { url: string }, TGroup extends { items: TItem[] }>(
  groups: TGroup[],
  autorise: boolean,
): TGroup[] {
  if (autorise) return groups;
  return groups.map((g) => ({ ...g, items: g.items.filter((i) => i.url !== RH_DSN_IMPORT_URL) }));
}

/** Ce que l'aperçu ou la validation dit de la reprise des cumuls, société par société. */
export type RepriseDesCumuls = {
  company_id?: string | null;
  etat: string;
  message: string;
  mois_de_bascule?: string;
  mois_manquants?: string[];
  salaries?: number;
  a_verifier?: Record<string, string[]>;
};

/** Les états où la reprise ne se fera pas, ou ne s'est pas faite, faute de données. */
const ETATS_A_CORRIGER = new Set(['partielle', 'apercu_a_refaire', 'echec', 'doublons', 'sans_fiche']);

/** Les phrases à montrer, dans l'ordre, sans doublon. */
export function phrasesDeLaReprise(valeur: unknown): { message: string; aCorriger: boolean }[] {
  if (!Array.isArray(valeur)) return [];
  const vues = new Set<string>();
  const phrases: { message: string; aCorriger: boolean }[] = [];
  for (const entree of valeur as RepriseDesCumuls[]) {
    const message = String(entree?.message ?? '').trim();
    if (!message || vues.has(message)) continue;
    vues.add(message);
    phrases.push({ message, aCorriger: ETATS_A_CORRIGER.has(String(entree?.etat ?? '')) });
  }
  return phrases;
}

/** Les remarques « à vérifier » de la reprise posée, regroupées par phrase. */
export function remarquesDeLaReprise(valeur: unknown): { message: string; salaries: number }[] {
  if (!Array.isArray(valeur)) return [];
  const compte = new Map<string, number>();
  for (const entree of valeur as RepriseDesCumuls[]) {
    for (const remarques of Object.values(entree?.a_verifier ?? {})) {
      for (const remarque of remarques ?? []) {
        compte.set(remarque, (compte.get(remarque) ?? 0) + 1);
      }
    }
  }
  return [...compte.entries()].map(([message, salaries]) => ({ message, salaries }));
}

/** Au moins une société peut reprendre sa paie avec ces DSN (case proposée). */
export function repriseAPoser(valeur: unknown): boolean {
  return Array.isArray(valeur) && (valeur as RepriseDesCumuls[]).some((e) => e?.etat === 'a_poser');
}
