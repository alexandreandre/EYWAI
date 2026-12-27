/** Le mois en cours, « AAAA-MM » : celui des embauches à signaler. */
export function moisEnCours(aujourdhui: Date = new Date()): string {
  return `${aujourdhui.getFullYear()}-${String(aujourdhui.getMonth() + 1).padStart(2, "0")}`;
}
