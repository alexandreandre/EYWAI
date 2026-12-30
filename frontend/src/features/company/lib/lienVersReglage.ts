/**
 * Lien direct vers une case des réglages : la page société ouvre la section, descend
 * jusqu'à la case et l'entoure. À part de l'index, que ces liens ne doivent pas charger.
 */
export function lienVersReglage(carte: string, libelle: string): string {
  return `/company?${new URLSearchParams({ tab: 'paie', reglage: `${carte}.${libelle}` })}`;
}
