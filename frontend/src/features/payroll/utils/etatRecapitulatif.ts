/** État récapitulatif du mois (04/12/2026) : le mois choisi, en AAAA-MM. */

const MOIS = /^(\d{4})-(0[1-9]|1[0-2])$/;

export function moisDeLEtat(annee: number, mois: number): string {
  return `${annee}-${String(mois).padStart(2, '0')}`;
}

/** Pourquoi le mois est refusé, ou null s'il convient. */
export function messageMoisEtat(mois: string): string | null {
  return MOIS.test(mois) ? null : 'Choisissez le mois.';
}
