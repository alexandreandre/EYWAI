/**
 * L'année dont les RTT se clôturent aujourd'hui, ou null hors période.
 *
 * La clôture solde la perte des jours non posés au 31/12 : elle s'ouvre en
 * décembre (ou dès le rappel du serveur). Elle reste ouverte en janvier et en
 * février pour l'année finie : la paie de décembre se fait en janvier, et
 * l'encadré disparaissait le 1er janvier sans que rien ne soit clôturé.
 */
export function anneeDeClotureRtt(rappelActif: boolean | undefined, aujourdhui: Date): number | null {
  const mois = aujourdhui.getMonth();
  if (mois <= 1) return aujourdhui.getFullYear() - 1;
  return rappelActif === true || mois === 11 ? aujourdhui.getFullYear() : null;
}

/** L'année à lire au serveur : celle qui se clôture, sinon l'année en cours (pour son rappel). */
export function anneeDesRttALire(aujourdhui: Date): number {
  return anneeDeClotureRtt(false, aujourdhui) ?? aujourdhui.getFullYear();
}
