/**
 * L'arrondi d'un relevé de pointage, gardé sur le jour du calendrier (demande
 * d'Elsa du 03/12 : « garder heure d'arrivée et heure de départ, et mettre
 * dessous heure d'arrivée arrondie et heure de départ arrondie »).
 *
 * La note vient du serveur (`schedules.domain.arrondi_pointages`) : l'écran la
 * montre, ne l'envoie jamais. Il n'envoie que `retard`, quand la gestionnaire le
 * marque ou le retire. Un jour sans note s'affiche comme avant.
 */
import type { ActualHoursData } from '@/api/calendar';

const MOTIFS: Record<string, string> = {
  sans_horaire: 'ni arrivée ni départ',
  arrivee_manquante: 'arrivée manquante',
  depart_manquant: 'départ manquant',
  hors_debuts: 'arrivée loin des heures de début',
  sortie_en_journee: 'longue sortie en journée',
};

type Jour = Pick<ActualHoursData, 'heures_faites' | 'debut' | 'fin' | 'arrondi' | 'retard'>;

const heures = (h: number) => `${h.toLocaleString('fr-FR', { maximumFractionDigits: 2 })} h`;

function travaille(jour: Jour | undefined): jour is Jour {
  return jour != null && Number(jour.heures_faites ?? 0) > 0;
}

/** Le jour est-il en retard, une marque pas encore enregistrée comprise ? */
export function enRetard(jour: Jour | undefined): boolean {
  return travaille(jour) && Boolean(jour.retard ?? jour.arrondi?.retard);
}

export interface AffichageArrondi {
  /** « 06:12 – 14:36 », tel que pointé. */
  pointe: string | null;
  /** « 06:00 – 14:30 », ce qui compte les heures. */
  arrondi: string | null;
  /** « Retard 12 min ». */
  retard: string | null;
  /** « Non arrondi : départ manquant ». */
  garde: string | null;
  /** Le calcul en toutes lettres. */
  detail: string;
}

/** Ce que le calendrier montre d'un jour arrondi ; `null` : comme avant. */
export function affichageArrondi(jour: Jour | undefined): AffichageArrondi | null {
  if (!travaille(jour)) return null;
  const note = jour.arrondi;
  const retardMarque = enRetard(jour);
  if (!note && !retardMarque) return null;

  const pointe =
    jour.debut || jour.fin ? `${jour.debut ?? '?'} – ${jour.fin ?? '?'}` : null;
  const debutCompte = note?.debut_compte || note?.debut;
  const arrondi = debutCompte && note?.fin ? `${debutCompte} – ${note.fin}` : null;
  const motif = note?.motif ? (MOTIFS[note.motif] ?? 'relevé gardé') : null;
  const minutes = jour.retard === undefined && typeof note?.retard === 'number' ? note.retard : 0;

  const phrases: string[] = [];
  if (pointe) phrases.push(`Pointé ${pointe}.`);
  if (arrondi) {
    const pause = note?.pause ? `, moins ${note.pause} min de pause` : '';
    phrases.push(`Compté ${arrondi}${pause}.`);
    if (note?.avance) {
      phrases.push(`Arrivée ${note.avance} min avant le poste de ${note.debut} : comptée en heures sup.`);
    }
    if (note?.badge_oublie) phrases.push('Un badge a été oublié : la sortie est le dernier badge.');
    if (note?.tolerance) phrases.push('Ramené aux heures prévues : écart dans la tolérance de la société.');
  }
  if (motif) phrases.push(`Les heures du relevé sont gardées : ${motif}.`);
  if (typeof note?.releve === 'number' && !motif) phrases.push(`Total du relevé : ${heures(note.releve)}.`);
  if (typeof note?.heures === 'number' && note.heures !== jour.heures_faites) {
    phrases.push(`Heures corrigées à la main (l’import avait mis ${heures(note.heures)}).`);
  }
  if (retardMarque) {
    phrases.push(minutes > 0 ? `En retard de ${minutes} min.` : 'En retard.');
  }

  return {
    pointe,
    arrondi,
    retard: retardMarque ? (minutes > 0 ? `Retard ${minutes} min` : 'Retard') : null,
    garde: motif ? `Non arrondi : ${motif}` : null,
    detail: phrases.join(' '),
  };
}

/** La société arrondit ses relevés : le mois porte au moins un jour noté. */
export function moisAvecArrondi(jours: Pick<ActualHoursData, 'arrondi'>[]): boolean {
  return jours.some((j) => j.arrondi != null);
}

/** La case « Retard » se propose sur un jour travaillé d'un mois arrondi. */
export function retardProposable(jour: Jour | undefined, mois: Pick<ActualHoursData, 'arrondi'>[]): boolean {
  return travaille(jour) && (jour.arrondi != null || moisAvecArrondi(mois));
}
