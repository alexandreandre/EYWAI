/**
 * Jours d'un congé choisis un par un, loin les uns des autres (02/12 : un
 * congé sans solde posé « du 01/10 au 09/11 » n'a pris que ces deux jours).
 * Le sélecteur d'un congé coche des jours, pas une période : la fenêtre le
 * dit sous le sélecteur, sans bloquer l'envoi.
 */

/** Au-delà de ce nombre de jours non cochés entre deux jours cochés, l'écart est signalé. */
export const ECART_MAX_SANS_AVERTIR = 7;

export interface EcartEntreJours {
  /** Dernier jour coché avant l'écart. */
  avant: Date;
  /** Premier jour coché après l'écart. */
  apres: Date;
  /** Jours non cochés entre les deux. */
  joursNonCoches: number;
}

const MS_PAR_JOUR = 86_400_000;

/** Numéro du jour civil, insensible aux heures et au changement d'heure. */
function numeroDuJour(d: Date): number {
  return Math.round(Date.UTC(d.getFullYear(), d.getMonth(), d.getDate()) / MS_PAR_JOUR);
}

/** Jours cochés, triés et sans doublon (un même jour coché deux fois compte une fois). */
function joursTries(jours: readonly Date[]): Date[] {
  const vus = new Map<number, Date>();
  for (const d of jours) {
    const n = numeroDuJour(d);
    if (!vus.has(n)) vus.set(n, d);
  }
  return [...vus.entries()].sort((a, b) => a[0] - b[0]).map(([, d]) => d);
}

/** Écarts de plus de `ECART_MAX_SANS_AVERTIR` jours non cochés entre deux jours cochés. */
export function ecartsEntreJoursChoisis(jours: readonly Date[] | undefined): EcartEntreJours[] {
  const tries = joursTries(jours ?? []);
  const ecarts: EcartEntreJours[] = [];
  for (let i = 1; i < tries.length; i++) {
    const joursNonCoches = numeroDuJour(tries[i]) - numeroDuJour(tries[i - 1]) - 1;
    if (joursNonCoches > ECART_MAX_SANS_AVERTIR) {
      ecarts.push({ avant: tries[i - 1], apres: tries[i], joursNonCoches });
    }
  }
  return ecarts;
}

function dateCourte(d: Date, avecAnnee: boolean): string {
  const jj = String(d.getDate()).padStart(2, '0');
  const mm = String(d.getMonth() + 1).padStart(2, '0');
  return avecAnnee ? `${jj}/${mm}/${d.getFullYear()}` : `${jj}/${mm}`;
}

/**
 * Avertissement sous le sélecteur de jours, ou `null` quand les jours se
 * suivent (ou qu'un seul est coché). Ne bloque rien.
 */
export function avertissementJoursIsoles(jours: readonly Date[] | undefined): string | null {
  const ecarts = ecartsEntreJoursChoisis(jours);
  if (ecarts.length === 0) return null;
  const tries = joursTries(jours ?? []);
  const avecAnnee = tries[0].getFullYear() !== tries[tries.length - 1].getFullYear();
  const date = (d: Date) => dateCourte(d, avecAnnee);
  const conseil = 'Pour une période, cochez chaque jour.';

  if (tries.length === 2) {
    return (
      `Vous avez choisi 2 jours séparés (${date(tries[0])} et ${date(tries[1])}), ` +
      `pas la période entre les deux. ${conseil}`
    );
  }

  const montres = ecarts.slice(0, 2).map((e) => `entre le ${date(e.avant)} et le ${date(e.apres)}`);
  const autres = ecarts.length - montres.length;
  const liste =
    autres > 0
      ? `${montres.join(', ')}, et ${autres} ${autres > 1 ? 'autres' : 'autre'}`
      : montres.join(', et ');
  const periode = ecarts.length > 1 ? 'les périodes' : 'la période';
  return `Vous avez choisi ${tries.length} jours, pas ${periode} ${liste}. ${conseil}`;
}
