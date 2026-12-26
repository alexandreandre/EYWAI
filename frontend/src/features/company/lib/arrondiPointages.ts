/**
 * Réglage « Arrondi des pointages importés » (`settings.arrondi_pointages`) :
 * ce que la carte lit et envoie. Le serveur valide aussi
 * (`schedules/domain/arrondi_pointages.py`).
 */
import type { ArrondiPointages } from '@/api/company';
import { lireHeure } from '@/lib/horairesDuJour';

export const JOURS_SEMAINE = [
  'lundi',
  'mardi',
  'mercredi',
  'jeudi',
  'vendredi',
  'samedi',
  'dimanche',
] as const;

export interface SaisieArrondi {
  actif: boolean;
  /** « 04:00, 06:00 » : les heures de début, séparées par des virgules. */
  debuts: string;
  debutsParJour: Record<string, string>;
  pauses: Record<string, string>;
  seuilRetard: string;
  pasDepart: string;
  avanceEnHeuresSup: boolean;
}

export function saisieDepuis(reglage: ArrondiPointages | null | undefined): SaisieArrondi {
  const parJour = (lire: (jour: string) => string) =>
    Object.fromEntries(JOURS_SEMAINE.map((j) => [j, lire(j)]));
  return {
    actif: reglage?.actif ?? false,
    debuts: (reglage?.debuts ?? []).join(', '),
    debutsParJour: parJour((j) => (reglage?.debuts_par_jour?.[j] ?? []).join(', ')),
    pauses: parJour((j) => String(reglage?.pauses?.[j] ?? '')),
    seuilRetard: String(reglage?.seuil_retard ?? 4),
    pasDepart: String(reglage?.pas_depart ?? 15),
    avanceEnHeuresSup: reglage?.avance_en_heures_sup === true,
  };
}

/** Les heures d'une case ; un texte illisible est rendu tel quel. */
function heures(texte: string): { heures: string[] } | { illisible: string } {
  const lues: string[] = [];
  for (const morceau of texte.split(/[,;/]|\s{1,}/).map((m) => m.trim()).filter(Boolean)) {
    const heure = lireHeure(morceau);
    if (heure === 'illisible' || heure === null) return { illisible: morceau };
    lues.push(heure);
  }
  return { heures: [...new Set(lues)].sort() };
}

function minutes(texte: string): number | null {
  const propre = texte.trim();
  if (propre === '') return 0;
  return /^\d+$/.test(propre) ? Number(propre) : null;
}

/** Le réglage à enregistrer, ou ce qu'il faut corriger. `null` : rien de réglé. */
export function reglageDepuis(
  saisie: SaisieArrondi
): { reglage: ArrondiPointages | null } | { refus: string } {
  const debuts = heures(saisie.debuts);
  if ('illisible' in debuts) {
    return { refus: `Heure de début illisible : « ${debuts.illisible} ». Tapez par exemple 06:00 ou 6h30.` };
  }
  const debutsParJour: Record<string, string[]> = {};
  const pauses: Record<string, number> = {};
  for (const jour of JOURS_SEMAINE) {
    const duJour = heures(saisie.debutsParJour[jour] ?? '');
    if ('illisible' in duJour) {
      return { refus: `Heure de début du ${jour} illisible : « ${duJour.illisible} ».` };
    }
    if (duJour.heures.length) debutsParJour[jour] = duJour.heures;
    const pause = minutes(saisie.pauses[jour] ?? '');
    if (pause === null || pause > 180) return { refus: `Pause du ${jour} : un nombre de minutes, de 0 à 180.` };
    if (pause > 0) pauses[jour] = pause;
  }
  const seuil = minutes(saisie.seuilRetard);
  if (seuil === null || seuil > 60) return { refus: 'Retard : un nombre de minutes, de 0 à 60.' };
  if (saisie.actif && debuts.heures.length === 0) {
    return { refus: 'Donnez au moins une heure de début possible, par exemple 06:00.' };
  }
  if (!saisie.actif && debuts.heures.length === 0) return { reglage: null };
  return {
    reglage: {
      actif: saisie.actif,
      debuts: debuts.heures,
      debuts_par_jour: debutsParJour,
      pauses,
      seuil_retard: seuil,
      pas_depart: Number(saisie.pasDepart),
      ...(saisie.avanceEnHeuresSup ? { avance_en_heures_sup: true } : {}),
    },
  };
}
