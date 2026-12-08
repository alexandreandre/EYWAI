/**
 * Congés payés, RTT, JTC et sans solde : journée, matin ou après-midi. Un bouton
 * règle tous les jours de la demande ; un jour différent se change dans sa ligne.
 */
import type { AbsenceRequest } from '@/api/absences';

export type DureeDuJour = 'journee' | 'matin' | 'apres_midi';
export type DureesParJour = Record<string, DureeDuJour>;

export const DUREES_DU_JOUR: readonly { valeur: DureeDuJour; libelle: string }[] = [
  { valeur: 'journee', libelle: 'Journée' },
  { valeur: 'matin', libelle: 'Matin' },
  { valeur: 'apres_midi', libelle: 'Après-midi' },
];

/** La durée d'un jour : la sienne si elle a été changée, sinon celle du bouton. */
export function dureeDuJour(iso: string, duree: DureeDuJour, exceptions: DureesParJour): DureeDuJour {
  return exceptions[iso] ?? duree;
}

/** Les demi-journées à envoyer : celles des jours choisis seulement. */
export function demiJourneesDesJours(
  jours: readonly string[],
  duree: DureeDuJour,
  exceptions: DureesParJour,
): Record<string, 'matin' | 'apres_midi'> {
  const demi: Record<string, 'matin' | 'apres_midi'> = {};
  for (const iso of jours) {
    const d = dureeDuJour(iso, duree, exceptions);
    if (d !== 'journee') demi[iso] = d;
  }
  return demi;
}

/** Un congé à modifier : le bouton dit la durée commune, sinon chaque ligne dit la sienne. */
export function dureesDuConge(
  conge: Pick<AbsenceRequest, 'selected_days' | 'demi_journees'>,
): { duree: DureeDuJour; exceptions: DureesParJour } {
  const demi = conge.demi_journees ?? {};
  const durees: DureesParJour = Object.fromEntries(
    (conge.selected_days ?? []).map((jour) => {
      const iso = String(jour).slice(0, 10);
      const d = demi[iso];
      return [iso, d === 'matin' || d === 'apres_midi' ? d : 'journee'];
    }),
  );
  const distinctes = [...new Set(Object.values(durees))];
  if (distinctes.length === 1) return { duree: distinctes[0], exceptions: {} };
  return {
    duree: 'journee',
    exceptions: Object.fromEntries(Object.entries(durees).filter(([, d]) => d !== 'journee')),
  };
}
