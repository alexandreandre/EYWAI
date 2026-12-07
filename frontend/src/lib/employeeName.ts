/**
 * Nom d'affichage d'un salarié et ordre des listes — source unique.
 *
 * Règle française : le nom d'USAGE (marital…) prime à l'affichage quand il
 * existe (employees.nom_usage, source DSN S21.G00.30.003) ; sinon le nom de
 * naissance (last_name). Ex. nom de naissance EXEMPLE, usage MODELE →
 * « MODELE Marie ».
 *
 * Lot NOMS (M11, 04/12/2026) : toutes les listes de choix de salariés affichent
 * `nomAffiche` et se trient avec `compareSalaries` (nom affiché, puis prénom,
 * sans tenir compte des accents ni de la casse).
 *
 * Ne JAMAIS utiliser pour : la DSN (nom de naissance obligatoire en 30.002),
 * le bulletin (il porte les deux noms), les rapprochements d'imports, les
 * identifiants ou chemins de stockage.
 */

export type NamedEmployee = {
  first_name?: string | null;
  last_name?: string | null;
  nom_usage?: string | null;
};

export const displayLastName = (e: NamedEmployee): string =>
  e.nom_usage?.trim() || e.last_name?.trim() || '';

export const displayNameNomPrenom = (e: NamedEmployee): string =>
  `${displayLastName(e)} ${e.first_name?.trim() ?? ''}`.trim();

export const displayNamePrenomNom = (e: NamedEmployee): string =>
  `${e.first_name?.trim() ?? ''} ${displayLastName(e)}`.trim();

/** Le « nom affiché » des listes : nom d'usage (sinon de naissance), puis prénom. */
export const nomAffiche = displayNameNomPrenom;

/**
 * Chaîne de recherche : nom d'usage ET nom de naissance, dans les deux ordres
 * (« MODELE Marie » comme la liste l'affiche, « Marie MODELE » comme on le dit).
 */
export const searchableName = (e: NamedEmployee): string => {
  const prenom = e.first_name?.trim() ?? '';
  const noms = [...new Set([e.nom_usage?.trim(), e.last_name?.trim()].filter(Boolean))];
  return [prenom, ...noms.flatMap((nom) => [nom, prenom])].filter(Boolean).join(' ');
};

const collateur = new Intl.Collator('fr', { sensitivity: 'base', numeric: true });

/** Compare deux textes sans accents ni casse (ordre alphabétique français). */
export const compareTextes = (a: string | null | undefined, b: string | null | undefined): number =>
  collateur.compare((a ?? '').trim(), (b ?? '').trim());

/** L'ordre des listes de salariés : nom affiché, puis prénom, puis nom de naissance. */
export const compareSalaries = (a: NamedEmployee, b: NamedEmployee): number =>
  compareTextes(displayLastName(a), displayLastName(b)) ||
  compareTextes(a.first_name, b.first_name) ||
  compareTextes(a.last_name, b.last_name);

/** Copie triée d'une liste de salariés (l'original n'est pas modifié). */
export const trierSalaries = <T extends NamedEmployee>(salaries: readonly T[] | null | undefined): T[] =>
  [...(salaries ?? [])].sort(compareSalaries);
