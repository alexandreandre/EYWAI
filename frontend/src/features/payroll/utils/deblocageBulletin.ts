/**
 * Débloquer un bulletin validé (11/12/2026) : il repasse en brouillon, se corrige
 * et se régénère, puis se valide de nouveau. Ce que la fenêtre dit avant le clic.
 */

import type { ExportDuMois } from '@/api/payslips';
import { dateEnClair } from '@/components/payslip/comparaisonAffichage';

interface BulletinADebloquer {
  status?: 'brouillon' | 'valide';
  remis_le?: string | null;
  bulletin_remis?: boolean;
  exports_du_mois?: ExportDuMois[] | null;
}

export const PHRASE_VERSION_GARDEE =
  'La version validée reste dans l’onglet « Historique », avec son PDF.';

/** Un bulletin validé ignore les changements de fiche ; un brouillon, non. */
export const PHRASE_DONNEES_DU_JOUR =
  'Si la fiche ou un réglage a changé depuis la validation (salaire, taux, planning), Martine demandera de le régénérer avant de le valider : il prendra alors les données du jour.';

/** Les conséquences du déblocage, une phrase par point, sans jamais bloquer. */
export function consequencesDuDeblocage(bulletin: BulletinADebloquer): string[] {
  const phrases = ['Le bulletin repasse en brouillon : vous pouvez le corriger, le régénérer, puis le valider de nouveau.'];
  phrases.push(
    bulletin.bulletin_remis && bulletin.remis_le
      ? `Le salarié l’a reçu le ${dateEnClair(bulletin.remis_le)} : il ne le verra plus jusqu’à la nouvelle validation. S’il a déjà été payé, l’écart de net est à régler avec lui.`
      : 'Le salarié ne l’a pas encore reçu : il verra la version que vous validerez.'
  );
  phrases.push(PHRASE_DONNEES_DU_JOUR);
  phrases.push(PHRASE_VERSION_GARDEE);
  const exportes = (bulletin.exports_du_mois ?? []).map((e) => e.libelle);
  if (exportes.length > 0) {
    phrases.push(`Déjà exporté pour ce mois : ${[...new Set(exportes)].join(', ')}. À refaire après la correction.`);
  }
  return phrases;
}
