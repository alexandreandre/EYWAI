/**
 * Comment se prend une récupération (ou un repos compensateur) : à la journée,
 * à la demi-journée ou en heures. Avant le 08/12, une case d'heures laissée
 * vide comptait une journée : personne ne le devinait, et « 0,5 » tapé pour une
 * demi-journée valait une demi-heure.
 *
 * Le choix vaut pour tous les jours de la demande : le serveur refuse un mélange
 * d'heures et de journées. Une demi-journée part en heures (la moitié de la
 * journée prévue) ; une journée part sans heures, le serveur les lit au planning.
 */
import { formatQuantiteFr } from '@/lib/employeeAbsencesUtils';
import { pluriel } from '@/lib/pluriel';

export type ModePrise = 'journee' | 'demi' | 'heures';

export const MODES_PRISE: readonly { valeur: ModePrise; libelle: string }[] = [
  { valeur: 'journee', libelle: 'Journée' },
  { valeur: 'demi', libelle: 'Demi-journée' },
  { valeur: 'heures', libelle: 'Heures' },
];

export interface JourPrevu {
  jour: number;
  type?: string | null;
  heures_prevues?: number | null;
}

const arrondi = (n: number) => Math.round(n * 100) / 100;

/** Les mois (« 2026-12 ») des jours choisis. */
export function moisDesJours(jours: readonly string[]): string[] {
  return [...new Set(jours.map((iso) => iso.slice(0, 7)))].sort();
}

/**
 * Les heures d'une journée : celles du planning ce jour-là, sinon un cinquième
 * de la semaine. Même règle que le serveur (`_heures_par_jour_de_recuperation`).
 */
export function heuresDeLaJournee(
  iso: string,
  prevusParMois: Readonly<Record<string, readonly JourPrevu[] | undefined>>,
  dureeHebdo: number | null | undefined,
): number {
  const jour = Number(iso.slice(8, 10));
  const prevu = prevusParMois[iso.slice(0, 7)]?.find((j) => j.jour === jour);
  const heures = Number(prevu?.heures_prevues ?? 0);
  if (prevu?.type === 'travail' && heures > 0 && heures <= 12) return arrondi(heures);
  return arrondi((dureeHebdo || 35) / 5);
}

/** « 1,5 » → 1.5 ; vide, nul ou illisible → null. */
export function heuresTapees(brut: string | undefined): number | null {
  const n = Number.parseFloat((brut ?? '').replace(',', '.'));
  return Number.isFinite(n) && n > 0 ? n : null;
}

/** Les heures de chaque jour choisi ; `null` : pas encore tapées. */
export function heuresDesJours(
  mode: ModePrise,
  jours: readonly string[],
  tapees: Readonly<Record<string, string>>,
  journee: (iso: string) => number,
): Record<string, number | null> {
  return Object.fromEntries(
    jours.map((iso) => [
      iso,
      mode === 'heures'
        ? heuresTapees(tapees[iso])
        : mode === 'demi'
          ? arrondi(journee(iso) / 2)
          : journee(iso),
    ]),
  );
}

/** `heures_par_jour` de la demande ; `undefined` : des journées entières. */
export function heuresAEnvoyer(
  mode: ModePrise,
  heures: Readonly<Record<string, number | null>>,
): Record<string, number> | undefined {
  if (mode === 'journee') return undefined;
  return Object.fromEntries(
    Object.entries(heures).filter((e): e is [string, number] => e[1] != null),
  );
}

/** Ce qui manque avant d'enregistrer ; `null` : rien. */
export function refusDePrise(heures: Readonly<Record<string, number | null>>): string | null {
  const valeurs = Object.values(heures);
  if (valeurs.some((h) => h == null)) return 'Indiquez le nombre d’heures de chaque jour.';
  if (valeurs.some((h) => (h ?? 0) > 12)) return 'Pas plus de 12 heures par jour.';
  return null;
}

export function totalDesHeures(heures: Readonly<Record<string, number | null>>): number {
  return arrondi(Object.values(heures).reduce<number>((n, h) => n + (h ?? 0), 0));
}

/** « Total : 14 h (2 jours). » */
export function phraseTotal(mode: ModePrise, heures: Readonly<Record<string, number | null>>): string {
  const jours = Object.keys(heures).length;
  const total = formatQuantiteFr(totalDesHeures(heures), 'h');
  if (mode === 'heures') return `Total : ${total}.`;
  const quantite = pluriel(jours, mode === 'demi' ? 'demi-journée' : 'jour');
  return `Total : ${total} (${quantite}).`;
}
