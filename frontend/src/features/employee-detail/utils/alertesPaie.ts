/** Le titre du bandeau des alertes de la fiche (04/12/2026) : ce dont parlent les alertes (prévoyance, IBAN, ou les deux). */
export function titreDesAlertesPaie(codes: string[]): string {
  const prevoyance = codes.some((c) => c.startsWith('prevoyance'));
  const iban = codes.some((c) => c === 'iban_a_verifier');
  if (prevoyance && !iban) return 'Prévoyance à compléter';
  if (iban && !prevoyance) return 'IBAN à vérifier';
  return 'À vérifier sur la fiche';
}
