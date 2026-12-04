/**
 * Filtres de la liste des primes du mois (retour du 04/12/2026) : chercher un salarié
 * et, au besoin, un type de prime. Utile quand le mois compte beaucoup de salariés et
 * beaucoup de primes (Cartol). Le salarié choisi est le même filtre que le lien
 * « Corriger la variable » d'un bulletin (?employee=).
 */
type Saisie = { employee_id: string; name: string };
type Salarie = { id: string; first_name: string; last_name: string };

export type SalarieDuMois = { id: string; nom: string; nombre: number };
export type TypeDuMois = { type: string; nombre: number };

/** Le type d'une saisie : son nom (« Prime de panier », « Heures supplémentaires (corrigées au bulletin) »…). */
export function typeDeLaSaisie(saisie: Saisie): string {
  return saisie.name.trim();
}

function nomDe(salarie: Salarie | undefined): string {
  return salarie ? `${salarie.last_name} ${salarie.first_name}`.trim() : 'Salarié inconnu';
}

/** Les salariés qui ont une saisie ce mois, par nom, avec leur nombre de saisies. */
export function salariesDesSaisies(saisies: Saisie[], salaries: Salarie[]): SalarieDuMois[] {
  const parId = new Map(salaries.map((s) => [s.id, s]));
  const compte = new Map<string, number>();
  for (const s of saisies) compte.set(s.employee_id, (compte.get(s.employee_id) ?? 0) + 1);
  return [...compte.entries()]
    .map(([id, nombre]) => ({ id, nom: nomDe(parId.get(id)), nombre }))
    .sort((a, b) => a.nom.localeCompare(b.nom, 'fr'));
}

/** Les types de prime du mois, par ordre alphabétique, avec leur nombre de saisies. */
export function typesDesSaisies(saisies: Saisie[]): TypeDuMois[] {
  const compte = new Map<string, number>();
  for (const s of saisies) {
    const type = typeDeLaSaisie(s);
    compte.set(type, (compte.get(type) ?? 0) + 1);
  }
  return [...compte.entries()]
    .map(([type, nombre]) => ({ type, nombre }))
    .sort((a, b) => a.type.localeCompare(b.type, 'fr'));
}

export function filtrerSaisies<S extends Saisie>(
  saisies: S[],
  { salarieId, type }: { salarieId?: string | null; type?: string | null },
): S[] {
  return saisies.filter(
    (s) => (!salarieId || s.employee_id === salarieId) && (!type || typeDeLaSaisie(s) === type),
  );
}

/** Sous le filtre : ce qui est montré, jamais un tri silencieux. */
export function texteDuFiltre(affichees: number, total: number): string | null {
  if (affichees === total) return null;
  const montrees = affichees === 1 ? '1 saisie affichée' : `${affichees} saisies affichées`;
  return `${montrees} sur ${total} ce mois-ci.`;
}

/** La liste filtrée est vide. */
export function messageAucuneSaisieFiltree({ salarie, type }: { salarie?: string | null; type?: string | null }): string {
  if (salarie && type) return `Aucune saisie « ${type} » pour ${salarie} sur ce mois.`;
  if (type) return `Aucune saisie « ${type} » sur ce mois.`;
  return 'Aucune saisie pour ce salarié sur ce mois.';
}
