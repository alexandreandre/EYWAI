/**
 * Plannings permanents : un modèle assigné vaut tous les mois suivants (Elsa,
 * 03/12/2026). Un plan sans date de fin est écrit jusqu'à la fin de l'année
 * suivante, et la paie le prolonge toute seule (backend, calendar_generation).
 */

const deuxChiffres = (n: number) => String(n).padStart(2, '0');

/** Le 1er du mois donné, en AAAA-MM-JJ. */
export function premierDuMois(annee: number, mois: number): string {
  return `${annee}-${deuxChiffres(mois)}-01`;
}

/** Le 1er du mois suivant, en AAAA-MM-JJ. */
export function premierDuMoisSuivant(annee: number, mois: number): string {
  return mois === 12 ? premierDuMois(annee + 1, 1) : premierDuMois(annee, mois + 1);
}

/**
 * Où commence ce que le serveur écrit d'un modèle permanent : le mois qui suit le
 * mois affiché (l'écran enregistre celui-là), jamais un mois déjà passé.
 */
export function debutDeLaSuite(annee: number, mois: number, aujourdHui: Date): string {
  const suivant = premierDuMoisSuivant(annee, mois);
  const courant = premierDuMois(aujourdHui.getFullYear(), aujourdHui.getMonth() + 1);
  return suivant > courant ? suivant : courant;
}

export function dateFr(iso: string | null | undefined): string {
  const [a, m, j] = (iso ?? '').slice(0, 10).split('-');
  return a && m && j ? `${j}/${m}/${a}` : '';
}

/** « 01/12/2026 → 31/12/2026 », ou « depuis le 01/12/2026, sans fin ». */
export function periodeDuPlan(debut: string, fin: string | null | undefined): string {
  return fin ? `${dateFr(debut)} → ${dateFr(fin)}` : `depuis le ${dateFr(debut)}, sans fin`;
}

/** Ce que « Générer » écrit : ce mois et la suite, ou toute la période du plan. */
export type PorteeDeGeneration = 'suite' | 'tout';

export function depuisPourLaGeneration(portee: PorteeDeGeneration, aujourdHui: Date): { depuis?: string } {
  return portee === 'suite'
    ? { depuis: premierDuMois(aujourdHui.getFullYear(), aujourdHui.getMonth() + 1) }
    : {};
}
