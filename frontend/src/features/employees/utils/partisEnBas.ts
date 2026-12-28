import type { EmployeeListItem } from '@/hooks/queries/useEmployeesQuery';

type Salarie = Pick<EmployeeListItem, 'employment_status' | 'exit_last_working_day'>;

const STATUTS_PARTIS = new Set(['parti', 'archive', 'sorti', 'inactif']);

function jourIso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** Parti, ou en départ avec un dernier jour déjà passé. */
export function estParti(salarie: Salarie, aujourdhui: Date = new Date()): boolean {
  const statut = salarie.employment_status ?? 'actif';
  if (STATUTS_PARTIS.has(statut)) return true;
  const dernierJour = salarie.exit_last_working_day?.slice(0, 10);
  return statut === 'en_sortie' && Boolean(dernierJour) && dernierJour! < jourIso(aujourdhui);
}

/** Les collaborateurs partis en bas de la liste ; l'ordre reçu est gardé (Elsa, 28/12). */
export function partisEnBas<T extends Salarie>(liste: T[], aujourdhui: Date = new Date()): T[] {
  const presents = liste.filter((s) => !estParti(s, aujourdhui));
  return presents.length === liste.length
    ? liste
    : [...presents, ...liste.filter((s) => estParti(s, aujourdhui))];
}
