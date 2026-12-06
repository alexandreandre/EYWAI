import type { SoldeRepris } from '@/api/modulation';
import { lireNombre } from '@/lib/nombreSaisi';

/*
 * « Solde initial » du compteur (lot SOLDES, appel du 03/12 : « Donne-nous la
 * main sur les soldes initiaux, on les corrige nous-mêmes ») : il REMPLACE le
 * solde repris de l'année choisie, il ne s'y ajoute plus. L'écran le dit avant
 * d'enregistrer.
 */
export type { SoldeRepris };

/** « 54,55 h », « -3,5 h », « 0 h ». */
export function heuresEnTexte(n: number): string {
  return `${n.toLocaleString('fr-FR', { maximumFractionDigits: 2 }).replace(/\u202f|\u00a0/g, ' ')} h`;
}

/** Les heures tapées (« 54,55 », « -3,5 », « 0 ») ; null si rien de lisible. */
export function lireHeuresSaisies(texte: string): number | null {
  const n = lireNombre(texte);
  return n === null ? null : Math.round(n * 100) / 100;
}

/** L'année proposée : celle du dernier solde repris, sinon l'année en cours. */
export function anneeParDefaut(soldes: SoldeRepris[], anneeEnCours: number): number {
  return soldes.length ? Math.max(...soldes.map((s) => s.year)) : anneeEnCours;
}

/** Les années au choix : celles d'un solde repris, l'année en cours et la précédente. */
export function anneesProposees(soldes: SoldeRepris[], anneeEnCours: number): number[] {
  return [...new Set([anneeEnCours, anneeEnCours - 1, ...soldes.map((s) => s.year)])].sort((a, b) => b - a);
}

function finDuMois(annee: number, mois: number): string {
  const jour = new Date(annee, mois, 0).getDate();
  return `${String(jour).padStart(2, '0')}/${String(mois).padStart(2, '0')}/${annee}`;
}

/** Ce que l'enregistrement fera, dit avant d'enregistrer. */
export function messageSoldeInitial(soldes: SoldeRepris[], annee: number): string {
  const repris = soldes.find((s) => s.year === annee);
  if (!repris) {
    return `Aucun solde repris pour ${annee} : ce solde sera le solde de départ du compteur au début de ${annee}.`;
  }
  const quand = repris.month ? `au ${finDuMois(annee, repris.month)}` : `au début de ${annee}`;
  return (
    `Remplace le solde repris (${heuresEnTexte(repris.hours)}) ${quand}. ` +
    "L'ancien reste dans le détail du compteur, marqué « Remplacé »."
  );
}

/** Le message après l'enregistrement, relu dans la réponse du serveur. */
export function messageApresEnregistrement(
  annee: number,
  heures: number,
  metadata: Record<string, unknown> | null | undefined,
): string {
  const avant = (metadata ?? {}).solde_repris_avant;
  if (typeof avant === 'number') {
    return `Solde initial ${annee} : ${heuresEnTexte(avant)} remplacé par ${heuresEnTexte(heures)}.`;
  }
  return `Solde initial ${annee} enregistré : ${heuresEnTexte(heures)}.`;
}
