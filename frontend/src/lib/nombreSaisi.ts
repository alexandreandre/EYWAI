/**
 * Lire un nombre tapé à la main, avec un point ou une virgule (retour B12 du 10/11).
 *
 * « 12,5 », « 12.5 », « 1 234,56 », « 1.234,56 », « 1,234.56 », « -3,5 », « 12 € »
 * se lisent tous. Quand le texte porte à la fois un point et une virgule, le
 * dernier des deux est la virgule décimale, l'autre sépare les milliers. Un
 * seul séparateur est toujours décimal : « 1.234 » vaut 1,234, comme « 1,234 ».
 * Rien de lisible : null, jamais un zéro inventé.
 */
export function lireNombre(saisie: string | number | null | undefined): number | null {
  if (typeof saisie === 'number') return Number.isFinite(saisie) ? saisie : null;
  if (saisie == null) return null;
  let texte = String(saisie).replace(/[\s\u00a0\u202f€%]/g, '').replace(/^\+/, '');
  if (texte === '' || texte === '-') return null;
  const point = texte.lastIndexOf('.');
  const virgule = texte.lastIndexOf(',');
  if (point >= 0 && virgule >= 0) {
    const milliers = point > virgule ? ',' : '.';
    texte = texte.split(milliers).join('');
  }
  texte = texte.replace(',', '.');
  if (!/^-?(\d+\.?\d*|\.\d+)$/.test(texte)) return null;
  const valeur = Number(texte);
  return Number.isFinite(valeur) ? valeur : null;
}

/**
 * Lire une durée en heures : « 2,5 », « 2h30 », « 2 h 30 », « 2h », « 1:45 », « 45 min ».
 * Des minutes au-delà de 59 ou un texte illisible : null, jamais une partie du nombre.
 */
export function lireHeures(saisie: string | null | undefined): number | null {
  const texte = String(saisie ?? '').trim().toLowerCase().replace(/[\s\u00a0\u202f]/g, '');
  const enMinutes = /^(\d{1,3})(?:min|mn)$/.exec(texte);
  if (enMinutes) return Number(enMinutes[1]) / 60;
  const horaire = /^(\d+)(?:h|:)(\d{1,2})?(?:min|mn)?$/.exec(texte);
  if (horaire) {
    const minutes = Number(horaire[2] ?? 0);
    return minutes < 60 ? Number(horaire[1]) + minutes / 60 : null;
  }
  return lireNombre(texte.replace(/(\d)(?:h|heures?)$/, '$1'));
}
