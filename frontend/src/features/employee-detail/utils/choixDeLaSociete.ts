/**
 * Choix de la société hors cadre légal (lot BP, décision du 26/12/2026) : Martine
 * applique le choix, la fiche le garde en note jaune permanente, le bulletin n'en
 * dit rien. Rangé dans `specificites_paie.choix_societe` (liste remplacée en entier
 * à chaque enregistrement).
 */
export type ChoixDeLaSociete = {
  texte: string;
  dit_par?: string | null;
  le?: string | null;
};

export function choixDeLaSociete(specificites: unknown): ChoixDeLaSociete[] {
  const liste = (specificites as { choix_societe?: unknown } | null | undefined)?.choix_societe;
  if (!Array.isArray(liste)) return [];
  return liste.filter(
    (c): c is ChoixDeLaSociete =>
      Boolean(c) && typeof (c as ChoixDeLaSociete).texte === 'string' && (c as ChoixDeLaSociete).texte.trim() !== '',
  );
}

function dateFr(iso: string): string {
  const [a, m, j] = iso.slice(0, 10).split('-');
  return a && m && j ? `${j}/${m}/${a}` : iso;
}

/** « Dit par Elsa André le 26/12/2026 » ; vide sans auteur ni date. */
export function origineDuChoix(choix: ChoixDeLaSociete): string {
  const qui = choix.dit_par?.trim();
  const quand = choix.le?.trim() ? dateFr(choix.le.trim()) : '';
  if (qui && quand) return `Dit par ${qui} le ${quand}`;
  if (qui) return `Dit par ${qui}`;
  if (quand) return `Noté le ${quand}`;
  return '';
}

export function ajouterUnChoix(
  liste: ChoixDeLaSociete[],
  texte: string,
  ditPar: string,
  aujourdhui: Date = new Date(),
): ChoixDeLaSociete[] {
  const propre = texte.trim();
  if (!propre) return liste;
  const le = `${aujourdhui.getFullYear()}-${String(aujourdhui.getMonth() + 1).padStart(2, '0')}-${String(aujourdhui.getDate()).padStart(2, '0')}`;
  return [...liste, { texte: propre, dit_par: ditPar.trim() || null, le }];
}

export function retirerUnChoix(liste: ChoixDeLaSociete[], index: number): ChoixDeLaSociete[] {
  return liste.filter((_, i) => i !== index);
}
