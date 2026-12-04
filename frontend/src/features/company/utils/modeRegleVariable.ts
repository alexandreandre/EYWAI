/**
 * Le mode d'une règle de variable de paie, tel que la RH le choisit (RG-MODE,
 * retour d'Elsa du 03/12, n° 10) : « Automatique / Suggestion / Désactivée ».
 *
 * Le serveur garde deux champs : `enabled` (la règle joue ou non) et
 * `generation_mode` (`auto` écrit les saisies, `suggest` ne fait qu'un aperçu).
 * La liste lisait `enabled`, la fenêtre seulement `generation_mode` : une règle
 * désactivée s'y montrait « Automatique ». Un seul choix lit et écrit les deux.
 */

export type GenerationMode = 'auto' | 'suggest';
export type ModeRegle = GenerationMode | 'desactivee';

export const LIBELLES_MODE_REGLE: Record<ModeRegle, string> = {
  auto: 'Automatique (écrit les saisies)',
  suggest: 'Suggestion (aperçu seulement)',
  desactivee: 'Désactivée (n’écrit rien)',
};

export const AIDE_MODE_REGLE =
  'Automatique : écrit dans les saisies du mois. Suggestion : visible seulement dans l’aperçu. Désactivée : la règle n’écrit rien, ses réglages restent.';

/** Le mode affiché, lu sur les deux champs. Désactivée l'emporte. */
export function modeDeLaRegle(regle: { enabled?: boolean | null; generation_mode?: string | null }): ModeRegle {
  if (regle.enabled === false) return 'desactivee';
  return regle.generation_mode === 'suggest' ? 'suggest' : 'auto';
}

/**
 * Les deux champs à enregistrer pour le mode choisi. Désactiver garde le mode
 * d'écriture de la règle : la réactiver la remet comme avant.
 */
export function champsDuMode(
  mode: ModeRegle,
  generationModeActuel: string | null | undefined
): { enabled: boolean; generation_mode: GenerationMode } {
  if (mode === 'desactivee') {
    return { enabled: false, generation_mode: generationModeActuel === 'suggest' ? 'suggest' : 'auto' };
  }
  return { enabled: true, generation_mode: mode };
}
