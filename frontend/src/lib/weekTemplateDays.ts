import type { WeekTemplate } from '@/hooks/useCalendar';
import { estAvantLEntree } from '@/lib/joursHorsContrat';

/** Jours du modèle de semaine type. Clés 1 à 7, le dimanche portant la clé 7. */
export const JOURS_MODELE_SEMAINE = [
  { label: 'Lundi', key: 1 },
  { label: 'Mardi', key: 2 },
  { label: 'Mercredi', key: 3 },
  { label: 'Jeudi', key: 4 },
  { label: 'Vendredi', key: 5 },
  { label: 'Samedi', key: 6 },
  { label: 'Dimanche', key: 7 },
] as const;

/** Clé du modèle pour un `Date.getDay()` (0 = dimanche). */
export function cleModeleDuJour(dayOfWeek: number): number {
  return dayOfWeek === 0 ? 7 : dayOfWeek;
}

/**
 * Valeur du modèle à appliquer à un jour, ou `undefined` pour le laisser tel quel.
 * Un jour de semaine est toujours appliqué (vide = jour non travaillé) ; le week-end
 * ne l'est que si le modèle y dit quelque chose, pour ne pas effacer un samedi travaillé.
 */
export function valeurModelePourLeJour(
  template: WeekTemplate,
  dayOfWeek: number,
): string | undefined {
  const cle = cleModeleDuJour(dayOfWeek);
  const valeur = template[cle];
  if (cle <= 5) return valeur ?? '';
  return valeur !== undefined && valeur.trim() !== '' ? valeur : undefined;
}

/**
 * Heures d'une case du modèle : vide ou illisible = 0 (jamais une valeur par
 * défaut). La virgule vaut le point (« 7,5 »).
 */
export function heuresDeLaCase(valeur: string | number | undefined | null): number {
  const n = Number.parseFloat(String(valeur ?? '').trim().replace(',', '.'));
  return Number.isFinite(n) && n > 0 ? n : 0;
}

/**
 * Le jour prévu que pose une case du modèle. Une case vide vaut 0 h, jour non
 * travaillé : elle n'est plus un « vide » à saisir ensuite (retour du 10/11 :
 * il fallait repasser mettre 0). Au forfait jours, un jour coché vaut 1.
 */
export function jourPrevuDuModele(
  valeur: string | undefined,
  forfaitJours: boolean,
): { type: 'travail' | 'weekend'; heures_prevues: number } {
  const heures = heuresDeLaCase(valeur);
  if (heures <= 0) return { type: 'weekend', heures_prevues: 0 };
  return { type: 'travail', heures_prevues: forfaitJours ? 1 : heures };
}

/**
 * Prévu d'un jour qui repasse en « Travail » depuis un type non travaillé
 * (congé, repos, activité partielle…) avec un prévu vide ou à 0 (A6, 18/11) :
 * les heures du modèle de semaine pour ce jour, comme à l'application du
 * modèle. `undefined` : le modèle ne dit rien (case vide, week-end), le prévu
 * ne bouge pas.
 */
export function prevuDuModeleEnRepassantEnTravail(
  template: WeekTemplate,
  date: Date,
  forfaitJours: boolean,
): number | undefined {
  const { heures_prevues } = jourPrevuDuModele(valeurModelePourLeJour(template, date.getDay()), forfaitJours);
  return heures_prevues > 0 ? heures_prevues : undefined;
}

type JourDeSemaine = { type: 'travail' | 'weekend'; hours: number };
export type SemaineDuModele = Record<
  'monday' | 'tuesday' | 'wednesday' | 'thursday' | 'friday' | 'saturday' | 'sunday',
  JourDeSemaine
>;

const CLES_SEMAINE = [
  'monday',
  'tuesday',
  'wednesday',
  'thursday',
  'friday',
  'saturday',
  'sunday',
] as const;

/**
 * La semaine d'un modèle enregistré, jour par jour. Un jour absent du modèle
 * (case laissée vide à la création) vaut 0 h : il valait 8 h, la valeur par
 * défaut de l'écran (retour du 10/11, modèle « femme de ménage » 6 h/semaine).
 */
export function semaineDuModele(template: WeekTemplate): SemaineDuModele {
  const semaine = {} as SemaineDuModele;
  CLES_SEMAINE.forEach((cle, index) => {
    const heures = heuresDeLaCase(template[index + 1]);
    semaine[cle] = heures > 0 ? { type: 'travail', hours: heures } : { type: 'weekend', hours: 0 };
  });
  return semaine;
}

/**
 * Saisie d'heures dans un champ texte : chiffres, virgule et point seulement.
 * Les champs « nombre » du navigateur rendaient vide un « 7,5 » tapé à la
 * française, et le jour passait en non travaillé sans rien dire (04/12).
 */
export function nettoyerSaisieHeures(texte: string): string {
  return texte.replace(/[^\d.,]/g, '');
}

/** Un modèle sans aucune heure : l'appliquer passerait tout le mois en non travaillé. */
export function modeleVide(template: WeekTemplate): boolean {
  return [1, 2, 3, 4, 5, 6, 7].every((cle) => heuresDeLaCase(template[cle]) <= 0);
}

/** Message d'un modèle vide : dit quoi faire, rien n'est appliqué. */
export const MESSAGE_MODELE_VIDE =
  'Le modèle est vide : saisissez les heures de chaque jour travaillé (par exemple 7 le lundi, 8 le mercredi), puis appliquez. Rien n’a été changé.';

/** Le mois se charge encore : le modèle ne peut pas s'y appliquer. */
export const MESSAGE_MOIS_EN_CHARGEMENT = 'Chargement du mois…';

/** Le mois n'a pas pu être lu : le modèle ne peut pas s'y appliquer. */
export const MESSAGE_MOIS_NON_CHARGE =
  'Le mois n’a pas pu être chargé : rechargez-le avant d’appliquer le modèle.';

/**
 * Les boutons « Appliquer au mois » et « Appliquer et enregistrer » : actifs
 * seulement quand le mois affiché est chargé, rien n'est en cours
 * d'enregistrement et le modèle a des heures. Sinon le message dit pourquoi.
 * Juste après un changement de mois, ils étaient cliquables et ne faisaient
 * rien, sans un mot (e2e du 04/12).
 */
export function etatDesBoutonsDuModele({
  moisPret,
  moisEnErreur = false,
  enregistrement,
  vide,
}: {
  moisPret: boolean;
  moisEnErreur?: boolean;
  enregistrement: boolean;
  vide: boolean;
}): { actifs: boolean; message: string | null } {
  if (!moisPret) {
    return {
      actifs: false,
      message: moisEnErreur ? MESSAGE_MOIS_NON_CHARGE : MESSAGE_MOIS_EN_CHARGEMENT,
    };
  }
  if (vide) {
    return { actifs: false, message: MESSAGE_MODELE_VIDE.replace(' Rien n’a été changé.', '') };
  }
  return { actifs: !enregistrement, message: null };
}

type JourDuPrevu = {
  jour: number;
  type: string;
  heures_prevues?: number | null;
  origine?: string | null;
};

/**
 * Le prévu du mois avec le modèle de semaine : chaque jour reçoit la case de
 * son jour de la semaine (case vide ou 0 = jour non travaillé). Une absence
 * validée, un férié, un congé ou un arrêt restent tels quels ; rien n'est posé
 * avant l'entrée ; après la sortie, 0 h. Un modèle vide ne change rien
 * (`vide`) : avant, tous les jours ouvrés passaient en « Week-end » (04/12).
 */
export function prevuAvecLeModele<T extends JourDuPrevu>({
  prevu,
  template,
  year,
  month,
  forfaitJours,
  dernierJourContrat = null,
  premierJourContrat = null,
}: {
  prevu: readonly T[];
  template: WeekTemplate;
  year: number;
  month: number;
  forfaitJours: boolean;
  dernierJourContrat?: number | null;
  premierJourContrat?: number | null;
}): { prevu: T[]; vide: boolean } {
  if (modeleVide(template)) return { prevu: [...prevu], vide: true };
  const jours = prevu.map((day) => {
    // Après la sortie : jour à 0 h, rien du modèle (retour du 10/11).
    if (dernierJourContrat != null && day.jour > dernierJourContrat && day.origine !== 'absence') {
      return { ...day, type: 'repos', heures_prevues: 0 };
    }
    // Avant l'entrée : hors contrat, le modèle ne pose rien.
    if (estAvantLEntree(day.jour, premierJourContrat)) return day;
    const dayOfWeek = new Date(year, month - 1, day.jour).getDay();
    // Un jour issu d'une absence validée (origine "absence") est préservé,
    // comme les types ferie/conge/arret_maladie. Le week-end n'est touché que
    // si le modèle y dit quelque chose.
    const templateValue = valeurModelePourLeJour(template, dayOfWeek);
    if (
      templateValue !== undefined &&
      day.origine !== 'absence' &&
      !['ferie', 'conge', 'arret_maladie'].includes(day.type)
    ) {
      // Case vide = 0 h, jour non travaillé (retour du 10/11).
      return { ...day, ...jourPrevuDuModele(templateValue, forfaitJours) };
    }
    return day;
  });
  return { prevu: jours, vide: false };
}

/**
 * Un jour du dialogue « Appliquer un modèle » après une saisie d'heures : des
 * heures font un jour travaillé, même s'il était « Week-end » (un modèle de la
 * bibliothèque sans mercredi le mettait en week-end, et la case d'heures était
 * grisée : impossible d'y mettre 8, 04/12) ; 0 en fait un jour non travaillé.
 */
export function jourDuModeleAvecHeures(
  jour: { type: string; hours: number },
  heures: number,
): { type: string; hours: number } {
  if (heures > 0) return { type: 'travail', hours: heures };
  return jour.type === 'travail' ? { type: 'weekend', hours: 0 } : { ...jour, hours: 0 };
}
