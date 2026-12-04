/**
 * « Copier mois précédent » : le rythme de la semaine, pas les numéros de jour.
 *
 * Copier le 5 septembre sur le 5 octobre faisait d'un lundi un samedi (rejeu
 * C1 du 12/10 : les heures badgées du 19 et du 20 octobre tombaient sur des
 * week-ends). Chaque jour du mois copié reçoit le type et les heures du jour
 * type du même jour de la semaine au mois précédent : le plus fréquent, hors
 * absences et fériés, qui ne sont pas un rythme.
 *
 * Sur le mois copié, les fériés et les absences déjà posés restent tels quels :
 * le planning les a posés (fériés de la société), la RH ou une demande validée
 * aussi.
 */

import type { PlannedEventData } from '@/api/calendar';
import { NON_COPYABLE_DAY_TYPES } from '@/lib/calendarTypes';
import { accord, pluriel } from '@/lib/pluriel';

/** Types d'absence : ni un rythme à recopier, ni un jour à recouvrir. */
const TYPES_ABSENCE: ReadonlySet<string> = new Set([
  ...NON_COPYABLE_DAY_TYPES,
  'arret_maladie',
  'absence_non_remuneree',
  'absence_justifiee',
]);

export type JourType = { type: string; heures_prevues: number | null };

export type CopieMoisPrecedent = {
  jours: PlannedEventData[];
  /** Jours fériés du mois copié laissés tels quels. */
  feriesGardes: number;
  /** Jours d'absence du mois copié laissés tels quels. */
  absencesGardees: number;
};

function jourDeLaSemaine(annee: number, mois: number, jour: number): number {
  return new Date(annee, mois - 1, jour).getDay();
}

function estAbsence(jour: PlannedEventData): boolean {
  return jour.origine === 'absence' || TYPES_ABSENCE.has(jour.type);
}

/**
 * Le jour type de chaque jour de la semaine (clé : 0 = dimanche … 6 = samedi,
 * comme `Date.getDay`) : le type et les heures les plus fréquents de ce jour
 * dans le mois source, absences et fériés exclus. À égalité, le premier du mois.
 */
export function joursTypesDeLaSemaine(
  source: readonly PlannedEventData[],
  annee: number,
  mois: number
): Map<number, JourType> {
  const comptes = new Map<number, Map<string, { jourType: JourType; n: number }>>();
  const dernierJour = new Date(annee, mois, 0).getDate();
  for (const jour of [...source].sort((a, b) => a.jour - b.jour)) {
    if (jour.jour < 1 || jour.jour > dernierJour) continue;
    if (estAbsence(jour) || jour.type === 'ferie') continue;
    const semaine = jourDeLaSemaine(annee, mois, jour.jour);
    const jourType = { type: jour.type, heures_prevues: jour.heures_prevues ?? null };
    const cle = `${jourType.type}|${jourType.heures_prevues}`;
    const parType = comptes.get(semaine) ?? new Map();
    const compte = parType.get(cle) ?? { jourType, n: 0 };
    compte.n += 1;
    parType.set(cle, compte);
    comptes.set(semaine, parType);
  }
  const types = new Map<number, JourType>();
  for (const [semaine, parType] of comptes) {
    let retenu: { jourType: JourType; n: number } | null = null;
    // L'ordre d'insertion suit le mois : à égalité, le premier reste.
    for (const compte of parType.values()) {
      if (!retenu || compte.n > retenu.n) retenu = compte;
    }
    if (retenu) types.set(semaine, retenu.jourType);
  }
  return types;
}

/** Le mois copié : chaque jour reçoit le jour type du même jour de la semaine. */
export function copierMoisPrecedent({
  source,
  anneeSource,
  moisSource,
  cible,
  annee,
  mois,
}: {
  source: readonly PlannedEventData[];
  anneeSource: number;
  moisSource: number;
  /** Le planning du mois copié tel qu'il est (fériés de la société compris). */
  cible: readonly PlannedEventData[];
  annee: number;
  mois: number;
}): CopieMoisPrecedent {
  const types = joursTypesDeLaSemaine(source, anneeSource, moisSource);
  const dernierJour = new Date(annee, mois, 0).getDate();
  const jours: PlannedEventData[] = [];
  let feriesGardes = 0;
  let absencesGardees = 0;
  for (let jour = 1; jour <= dernierJour; jour += 1) {
    const existant = cible.find((j) => j.jour === jour);
    if (existant && estAbsence(existant)) {
      absencesGardees += 1;
      jours.push(existant);
      continue;
    }
    if (existant?.type === 'ferie') {
      feriesGardes += 1;
      jours.push(existant);
      continue;
    }
    const semaine = jourDeLaSemaine(annee, mois, jour);
    const jourType = types.get(semaine);
    if (jourType) {
      jours.push({ jour, type: jourType.type, heures_prevues: jourType.heures_prevues });
      continue;
    }
    jours.push(
      existant ?? {
        jour,
        type: semaine === 0 || semaine === 6 ? 'weekend' : 'travail',
        heures_prevues: null,
      }
    );
  }
  return { jours, feriesGardes, absencesGardees };
}

/** « 1 jour férié gardé. 2 jours d'absence gardés. » (vide s'il n'y en a pas). */
export function noteJoursGardes(feries: number, absences: number): string {
  let note = '';
  if (feries > 0) {
    note += ` ${pluriel(feries, 'jour férié', 'jours fériés')} ${accord(feries, 'gardé')}.`;
  }
  if (absences > 0) {
    note += ` ${pluriel(absences, 'jour')} d'absence ${accord(absences, 'gardé')}.`;
  }
  return note;
}

// ─── Copier un mois vers un autre (séance du 04/12) ─────────────────────────
//
// N'importe quel mois vers n'importe quel autre, en avant comme en arrière
// (novembre → octobre). La règle reste celle du mois précédent : le rythme de
// la semaine du mois source, les fériés et les absences du mois copié gardés.

export type MoisCalendrier = { year: number; month: number };

/** Nom du mois en clair : « novembre 2026 ». */
export function nomDuMois(mois: MoisCalendrier): string {
  return new Date(mois.year, mois.month - 1, 1).toLocaleString('fr-FR', {
    month: 'long',
    year: 'numeric',
  });
}

function decaler(mois: MoisCalendrier, ecart: number): MoisCalendrier {
  const index = mois.year * 12 + (mois.month - 1) + ecart;
  return { year: Math.floor(index / 12), month: (index % 12) + 1 };
}

/** Le mois source proposé d'abord : le mois précédent du mois copié. */
export function moisSourceParDefaut(cible: MoisCalendrier): MoisCalendrier {
  return decaler(cible, -1);
}

/**
 * Les mois qu'on peut copier vers `cible`, du plus récent au plus ancien :
 * jusqu'à un an après et deux ans avant ; jamais le mois copié lui-même.
 */
export function moisProposesPourLaCopie(
  cible: MoisCalendrier,
  { avant = 24, apres = 12 }: { avant?: number; apres?: number } = {}
): MoisCalendrier[] {
  const mois: MoisCalendrier[] = [];
  for (let ecart = apres; ecart >= -avant; ecart -= 1) {
    if (ecart !== 0) mois.push(decaler(cible, ecart));
  }
  return mois;
}

/** « 2026-11 », clé d'un mois dans un sélecteur. */
export function cleDuMois(mois: MoisCalendrier): string {
  return `${mois.year}-${String(mois.month).padStart(2, '0')}`;
}

export function moisDeLaCle(cle: string): MoisCalendrier | null {
  const m = /^(\d{4})-(\d{2})$/.exec(cle);
  if (!m) return null;
  const month = Number(m[2]);
  return month >= 1 && month <= 12 ? { year: Number(m[1]), month } : null;
}

const NOMS_JOURS: { getDay: number; nom: string }[] = [
  { getDay: 1, nom: 'Lundi' },
  { getDay: 2, nom: 'Mardi' },
  { getDay: 3, nom: 'Mercredi' },
  { getDay: 4, nom: 'Jeudi' },
  { getDay: 5, nom: 'Vendredi' },
  { getDay: 6, nom: 'Samedi' },
  { getDay: 0, nom: 'Dimanche' },
];

function texteDuJourType(jourType: JourType | undefined, forfaitJours: boolean): string {
  if (!jourType) return 'rien d’enregistré, le jour reste tel quel';
  const heures = jourType.heures_prevues;
  if (jourType.type === 'travail') {
    if (heures == null) return 'travaillé, heures à saisir';
    if (heures <= 0) return 'non travaillé';
    if (forfaitJours) return 'jour travaillé';
    return `${heures.toLocaleString('fr-FR')} h`;
  }
  if (jourType.type === 'weekend' || jourType.type === 'repos') return 'non travaillé';
  return 'jour non travaillé (type gardé)';
}

export type ApercuCopie = {
  /** Le jour type de chaque jour de la semaine, du lundi au dimanche. */
  semaine: { jour: string; texte: string }[];
  /** Le mois source n'a aucun jour à recopier (rien d'enregistré). */
  sourceVide: boolean;
  /** Jours du mois copié dont le type ou les heures changent. */
  joursModifies: number;
  feriesGardes: number;
  absencesGardees: number;
  /** Jours de congé payé ou de RTT du mois source, jamais recopiés. */
  congesNonRecopies: number;
};

/** Ce que la copie fera, dit avant de confirmer. */
export function apercuDeLaCopie({
  source,
  anneeSource,
  moisSource,
  cible,
  annee,
  mois,
  forfaitJours = false,
}: {
  source: readonly PlannedEventData[];
  anneeSource: number;
  moisSource: number;
  cible: readonly PlannedEventData[];
  annee: number;
  mois: number;
  forfaitJours?: boolean;
}): ApercuCopie {
  const types = joursTypesDeLaSemaine(source, anneeSource, moisSource);
  const copie = copierMoisPrecedent({ source, anneeSource, moisSource, cible, annee, mois });
  const joursModifies = copie.jours.filter((jour) => {
    const avant = cible.find((j) => j.jour === jour.jour);
    return !avant || avant.type !== jour.type || (avant.heures_prevues ?? null) !== (jour.heures_prevues ?? null);
  }).length;
  return {
    semaine: NOMS_JOURS.map(({ getDay, nom }) => ({
      jour: nom,
      texte: texteDuJourType(types.get(getDay), forfaitJours),
    })),
    sourceVide: types.size === 0,
    joursModifies: types.size === 0 ? 0 : joursModifies,
    feriesGardes: copie.feriesGardes,
    absencesGardees: copie.absencesGardees,
    congesNonRecopies: source.filter((j) => j.type === 'conges_payes' || j.type === 'rtt').length,
  };
}

/** La copie d'un mois source vide ne change rien : rien n'est écrit. */
export function sourceSansRythme(
  source: readonly PlannedEventData[],
  anneeSource: number,
  moisSource: number
): boolean {
  return joursTypesDeLaSemaine(source, anneeSource, moisSource).size === 0;
}
