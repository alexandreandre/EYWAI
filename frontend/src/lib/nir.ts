/**
 * Clé du NIR (numéro de sécurité sociale).
 *
 * La DSN ne transmet que les 13 premiers caractères (S21.G00.30.001) : une fiche reprise
 * de la DSN n'a pas la clé, et la modifier bloquait (« Le NIR doit faire 15 chiffres »,
 * retour de l'expert-comptable du 04/12/2026). Désormais Martine calcule la clé quand les
 * 13 caractères sont valides, et une clé absente ou fausse n'est qu'un avertissement.
 *
 * Clé = 97 − (NIR à 13 chiffres mod 97) ; pour la Corse, 2A compte pour 19 et 2B pour 18.
 */

/** Sexe, année, mois, département (2A/2B compris), commune, rang : 13 caractères. */
const NIR_13 = /^[1-8][0-9]{4}(?:[0-9]{2}|2[AB])[0-9]{6}$/;

/** Les caractères du NIR, sans espaces ni séparateurs, en majuscules. */
export function nettoyerNir(valeur: string | null | undefined): string {
  return (valeur ?? '').replace(/[\s.\-/]/g, '').toUpperCase();
}

/** La clé (1 à 97) d'un NIR à 13 caractères valides, sinon `null`. */
export function cleDuNir(nir13: string): number | null {
  const n = nettoyerNir(nir13);
  if (!NIR_13.test(n)) return null;
  const departement = n.slice(5, 7);
  const chiffres = n.slice(0, 5) + (departement === '2A' ? '19' : departement === '2B' ? '18' : departement) + n.slice(7);
  return 97 - (Number(chiffres) % 97);
}

/** Le NIR complété de sa clé quand il n'a que ses 13 caractères valides ; sinon tel quel. */
export function nirAvecCle(valeur: string | null | undefined): string {
  const n = nettoyerNir(valeur);
  const cle = n.length === 13 ? cleDuNir(n) : null;
  return cle === null ? n : n + String(cle).padStart(2, '0');
}

/**
 * Ce qu'il faut dire du NIR saisi, sans jamais bloquer l'enregistrement :
 * la clé que Martine ajoutera, une clé fausse, ou un numéro incomplet. `null` si rien à dire.
 */
export function avertissementNir(valeur: string | null | undefined): string | null {
  const n = nettoyerNir(valeur);
  if (!n) return null;
  if (n.length === 13) {
    const cle = cleDuNir(n);
    return cle === null
      ? 'Numéro de sécurité sociale non conforme (13 caractères attendus avant la clé). La fiche s’enregistre quand même.'
      : `Clé absente : Martine l’ajoute à l’enregistrement (${String(cle).padStart(2, '0')}).`;
  }
  if (n.length === 15) {
    const cle = cleDuNir(n.slice(0, 13));
    if (cle === null) {
      return 'Numéro de sécurité sociale non conforme. La fiche s’enregistre quand même.';
    }
    const saisie = Number(n.slice(13));
    return saisie === cle
      ? null
      : `Clé incorrecte : la clé calculée est ${String(cle).padStart(2, '0')}, pas ${n.slice(13)}. La fiche s’enregistre quand même.`;
  }
  return 'Numéro de sécurité sociale incomplet (13 caractères et une clé de 2 chiffres). La fiche s’enregistre quand même.';
}
