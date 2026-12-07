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

/**
 * Les années au choix : celles qui ont un solde repris (le serveur ne remplace
 * que celui-là) ; sans aucune, l'année en cours seulement.
 */
export function anneesProposees(soldes: SoldeRepris[], anneeEnCours: number): number[] {
  if (!soldes.length) return [anneeEnCours];
  return [...new Set(soldes.map((s) => s.year))].sort((a, b) => b - a);
}

/** « 30/09/2026 » pour le mois 9 ; « 01/01/2026 » sans mois (début d'année). */
function dateDuSolde(annee: number, mois: number | null): string {
  if (!mois) return `01/01/${annee}`;
  const jour = new Date(annee, mois, 0).getDate();
  return `${String(jour).padStart(2, '0')}/${String(mois).padStart(2, '0')}/${annee}`;
}

/** Ce que l'enregistrement fera, dit avant d'enregistrer : rien de plus que le serveur. */
export function messageSoldeInitial(soldes: SoldeRepris[], annee: number): string {
  const repris = soldes.find((s) => s.year === annee);
  if (!repris) {
    return (
      `Aucun solde repris en ${annee} : ce solde initial s’enregistre au ${dateDuSolde(annee, null)} ; ` +
      'les autres mouvements du compteur restent.'
    );
  }
  const nombre = repris.movement_count ?? 1;
  if (nombre <= 1) {
    return (
      `Remplace le solde repris au ${dateDuSolde(annee, repris.month)} (${heuresEnTexte(repris.hours)}) ; ` +
      'les autres mouvements du compteur restent.'
    );
  }
  // Toutes les reprises de l'année sont remplacées, quel que soit leur mois : l'écran les compte.
  const mois = repris.months?.length ? repris.months : [repris.month];
  const dates = mois.map((m) => `au ${dateDuSolde(annee, m)}`);
  const liste = dates.length > 1 ? `${dates.slice(0, -1).join(', ')} et ${dates[dates.length - 1]}` : dates[0];
  return (
    `Remplace les ${nombre} mouvements du solde repris (${liste}), ${heuresEnTexte(repris.hours)} en tout ; ` +
    'les autres mouvements du compteur restent.'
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
