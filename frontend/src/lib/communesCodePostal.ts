/**
 * Ville d'après le code postal (lot CP-VILLE, 04/12/2026).
 *
 * Source : l'API publique de l'État geo.api.gouv.fr. Seul le code postal part,
 * sans cookie ni page d'origine. L'API n'est qu'une aide : muette ou en panne,
 * la ville se saisit à la main comme avant, et l'écran le dit.
 */

export const URL_COMMUNES = 'https://geo.api.gouv.fr/communes';

/** Code postal à 5 chiffres (espaces tolérés), sinon chaîne vide. */
export function codePostalComplet(saisie: string | null | undefined): string {
  const cp = (saisie ?? '').replace(/\s/g, '');
  return /^[0-9]{5}$/.test(cp) ? cp : '';
}

/** Comparaison des villes sans casse, accents, tirets ni espaces en trop. */
export function memeVille(a: string | null | undefined, b: string | null | undefined): boolean {
  const norme = (v: string | null | undefined) =>
    (v ?? '')
      .normalize('NFD')
      .replace(/[̀-ͯ]/g, '')
      .replace(/[-'’]/g, ' ')
      .replace(/\s+/g, ' ')
      .trim()
      .toLowerCase();
  return norme(a) !== '' && norme(a) === norme(b);
}

type FetchLike = (url: string, init?: RequestInit) => Promise<Pick<Response, 'ok' | 'json'>>;

/**
 * Communes du code postal, triées et sans doublon. Lève une erreur si l'API ne
 * répond pas ou répond mal : l'appelant passe alors en saisie libre.
 */
export async function chercherCommunes(
  codePostal: string,
  options: { signal?: AbortSignal; fetchImpl?: FetchLike } = {},
): Promise<string[]> {
  const cp = codePostalComplet(codePostal);
  if (!cp) return [];
  const fetchImpl: FetchLike = options.fetchImpl ?? ((url, init) => fetch(url, init));
  const url = `${URL_COMMUNES}?codePostal=${cp}&fields=nom&format=json`;
  const reponse = await fetchImpl(url, {
    signal: options.signal,
    credentials: 'omit',
    referrerPolicy: 'no-referrer',
    headers: { Accept: 'application/json' },
  });
  if (!reponse.ok) throw new Error('geo.api.gouv.fr indisponible');
  const corps: unknown = await reponse.json();
  if (!Array.isArray(corps)) throw new Error('Réponse inattendue de geo.api.gouv.fr');
  const noms = corps
    .map((c) => (c && typeof c === 'object' ? (c as { nom?: unknown }).nom : undefined))
    .filter((n): n is string => typeof n === 'string' && n.trim() !== '')
    .map((n) => n.trim());
  return [...new Set(noms)].sort((a, b) => a.localeCompare(b, 'fr', { sensitivity: 'base' }));
}

export type DecisionVille =
  | { type: 'remplir'; ville: string }
  | { type: 'vider' }
  | { type: 'rien' };

/**
 * Que faire du champ ville quand la liste des communes arrive.
 * - une ville déjà juste, ou une fiche existante qu'on rouvre : on n'y touche pas ;
 * - une seule commune : elle est remplie d'office ;
 * - plusieurs et la ville saisie n'en fait pas partie (code postal changé) : on
 *   vide la ville pour qu'elle soit choisie dans la liste.
 */
export function decisionVille(p: {
  communes: string[];
  villeActuelle: string | null | undefined;
  codePostal: string;
  codePostalInitial: string | null | undefined;
}): DecisionVille {
  const { communes } = p;
  const ville = (p.villeActuelle ?? '').trim();
  if (communes.length === 0) return { type: 'rien' };
  if (communes.some((c) => memeVille(c, ville))) return { type: 'rien' };
  if (ville && codePostalComplet(p.codePostalInitial) === codePostalComplet(p.codePostal)) {
    return { type: 'rien' };
  }
  if (communes.length === 1) return { type: 'remplir', ville: communes[0] };
  return ville ? { type: 'vider' } : { type: 'rien' };
}

export type EtatVille = {
  /** `liste` : choisir parmi les communes ; `libre` : champ texte. */
  mode: 'liste' | 'libre';
  /** Petit texte sous le champ ; null = rien à dire. */
  message: string | null;
  ton: 'neutre' | 'alerte';
  /** Options de la liste (la ville déjà saisie hors liste y reste). */
  options: string[];
};

/** Ce que montre le champ ville, selon la recherche des communes. */
export function etatVille(p: {
  codePostal: string;
  enCours: boolean;
  enPanne: boolean;
  communes: string[] | undefined;
  villeActuelle: string | null | undefined;
  saisieLibre: boolean;
}): EtatVille {
  const libre = (message: string | null, ton: EtatVille['ton'] = 'neutre'): EtatVille => ({
    mode: 'libre',
    message,
    ton,
    options: [],
  });
  if (!codePostalComplet(p.codePostal)) return libre(null);
  if (p.enCours && !p.communes) return libre('Recherche des communes de ce code postal…');
  if (p.enPanne || !p.communes) {
    return libre('Liste des communes indisponible pour le moment : saisissez la ville.', 'alerte');
  }
  const communes = p.communes;
  const ville = (p.villeActuelle ?? '').trim();
  if (communes.length === 0) {
    return libre('Aucune commune connue pour ce code postal : vérifiez-le, ou saisissez la ville.', 'alerte');
  }
  if (communes.length === 1) {
    if (!ville || memeVille(communes[0], ville)) return libre('Ville trouvée d’après le code postal.');
    return libre(`Commune connue pour ce code postal : ${communes[0]}.`, 'alerte');
  }
  if (p.saisieLibre) return libre(`${communes.length} communes pour ce code postal.`);
  const horsListe = ville && !communes.some((c) => memeVille(c, ville));
  return {
    mode: 'liste',
    message: `${communes.length} communes pour ce code postal : choisissez la bonne.`,
    ton: 'neutre',
    options: horsListe ? [...communes, ville] : communes,
  };
}
