import {
  isNetSuperieurBrutWarning,
  normalizePayslipWarning,
} from '@/lib/payslipNetBrutAlert';

export type AlerteDeLaLigne = { message: string; code: string | null };

/**
 * Les alertes d'une ligne, chacune avec son code (le lien vers l'écran qui la
 * corrige). « Net > Brut » a son étiquette à côté du nom : pas répété ici.
 */
export function alertesDeLaLigne(
  warnings: readonly string[],
  codes: Readonly<Record<string, string>> | null | undefined,
): AlerteDeLaLigne[] {
  return warnings
    .filter((w) => !isNetSuperieurBrutWarning(w))
    .map((w) => ({ message: normalizePayslipWarning(w), code: codes?.[w] ?? null }));
}
