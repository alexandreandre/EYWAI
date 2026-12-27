import { isCddContract } from '@/constants/contracts';

/**
 * CDD commencé avant l'année reprise : le brut que l'ancien logiciel a payé sur
 * ce contrat les années d'avant. Rangé dans
 * `specificites_paie.brut_contrat_avant_reprise` ; le moteur l'ajoute à la base
 * de la prime de précarité (10 % de tout le brut du contrat, Code du travail,
 * art. L1243-8). Vide : le bulletin de fin de contrat le demande.
 */
export const MESSAGE_BRUT_AVANT_REPRISE = 'Un montant en euros (ex. 8000,50), ou la case vide.';

/** Montant saisi : un nombre, null pour une case vide, NaN pour une saisie à reprendre. */
export function brutAvantRepriseSaisi(texte: string | null | undefined): number | null {
  const brut = (texte ?? '').replace(/[\s\u00a0\u202f€]/g, '');
  if (!brut) return null;
  // Deux décimales au plus : « 8.000 » se lirait 8 €.
  return /^\d+([.,]\d{1,2})?$/.test(brut) ? Number(brut.replace(',', '.')) : Number.NaN;
}

/** Le champ ne concerne qu'un CDD qui finit une autre année que celle de son début. */
export function brutAvantRepriseUtile(
  contractType: string | null | undefined,
  debut: string | null | undefined,
  fin: string | null | undefined,
): boolean {
  const [anDebut, anFin] = [(debut ?? '').slice(0, 4), (fin ?? '').slice(0, 4)];
  return isCddContract(contractType ?? '') && /^\d{4}$/.test(anDebut) && /^\d{4}$/.test(anFin) && anDebut < anFin;
}
