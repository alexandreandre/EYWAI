/**
 * ABS-PER (retour d'Elsa du 03/12, n° 1) : un congé payé, des RTT ou un congé
 * sans solde se saisissent aussi « Du … au … ». La période devient la liste des
 * jours du lundi au vendredi, jours fériés légaux exclus ; la demande envoyée
 * reste une liste de jours (`selected_days`), comme un choix jour par jour, aux
 * heures comme au forfait jours. Un jour pris par erreur se retire de la liste.
 */
import { isFrenchPublicHoliday } from './frenchPublicHolidays';

/** Types d'absence qui proposent « Jours un par un / Du … au … ». */
export const TYPES_SAISIS_DU_AU = ['conge_paye', 'rtt', 'sans_solde'] as const;

export function seSaisitDuAu(type: string): boolean {
  return (TYPES_SAISIS_DU_AU as readonly string[]).includes(type);
}

function jourCivil(d: Date): Date {
  return new Date(d.getFullYear(), d.getMonth(), d.getDate());
}

/** Jours du lundi au vendredi de la période, bornes comprises, sans les jours fériés légaux. */
export function joursOuvresDeLaPeriode(debut: Date, fin: Date): Date[] {
  const premier = jourCivil(debut <= fin ? debut : fin);
  const dernier = jourCivil(debut <= fin ? fin : debut);
  const jours: Date[] = [];
  for (let d = premier; d <= dernier; d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1)) {
    const semaine = d.getDay();
    if (semaine === 0 || semaine === 6) continue;
    if (isFrenchPublicHoliday(d.getFullYear(), d.getMonth() + 1, d.getDate())) continue;
    jours.push(d);
  }
  return jours;
}

function memeJour(a: Date, b: Date): boolean {
  return (
    a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate()
  );
}

/** La liste sans ce jour (la croix « Retirer » d'une ligne). */
export function retirerUnJour(jours: readonly Date[] | undefined, jour: Date): Date[] {
  return (jours ?? []).filter((d) => !memeJour(d, jour));
}

function dateCourte(d: Date): string {
  return `${String(d.getDate()).padStart(2, '0')}/${String(d.getMonth() + 1).padStart(2, '0')}`;
}

/** « Du 02/11 au 13/11 : 9 jours, du lundi au vendredi, fériés exclus. » */
export function resumeDeLaPeriode(debut: Date, fin: Date, nombreDeJours: number): string {
  const borne = memeJour(debut, fin) ? `Le ${dateCourte(debut)}` : `Du ${dateCourte(debut)} au ${dateCourte(fin)}`;
  const jours = `${nombreDeJours} jour${nombreDeJours > 1 ? 's' : ''}`;
  return `${borne} : ${jours}, du lundi au vendredi, fériés exclus. Retirez un jour avec sa croix.`;
}
