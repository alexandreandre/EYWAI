/** Les collaborateurs partis en bas de la liste, l'ordre d'origine gardé (Elsa, 28/12/2026). */
export function partisEnBas<T extends { employment_status?: string | null }>(salaries: T[]): T[] {
  const presents: T[] = [];
  const partis: T[] = [];
  for (const salarie of salaries) {
    (salarie.employment_status === 'parti' ? partis : presents).push(salarie);
  }
  return [...presents, ...partis];
}
