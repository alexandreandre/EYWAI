/**
 * Fiche individuelle d'un salarié (Excel, lot L18 du 27/11/2026) : la période
 * demandée, en mois AAAA-MM. Le serveur refuse les mêmes cas ; l'écran le dit
 * avant d'envoyer.
 */
export interface PeriodeFiche {
  debut: string;
  fin: string;
}

export const MOIS_MAXIMUM_FICHE = 36;

function mois(annee: number, numero: number): string {
  return `${annee}-${String(numero).padStart(2, '0')}`;
}

/** L'année civile en cours. */
export function anneeCivile(aujourdHui: Date = new Date()): PeriodeFiche {
  const annee = aujourdHui.getFullYear();
  return { debut: `${annee}-01`, fin: `${annee}-12` };
}

/** Les 12 derniers mois, le mois en cours compris (fiche de Silae, 04/12/2026). */
export function douzeDerniersMois(aujourdHui: Date = new Date()): PeriodeFiche {
  const fin = new Date(aujourdHui.getFullYear(), aujourdHui.getMonth(), 1);
  const debut = new Date(fin.getFullYear(), fin.getMonth() - 11, 1);
  return {
    debut: mois(debut.getFullYear(), debut.getMonth() + 1),
    fin: mois(fin.getFullYear(), fin.getMonth() + 1),
  };
}

/** Par défaut, les 12 derniers mois. */
export function periodeParDefaut(aujourdHui: Date = new Date()): PeriodeFiche {
  return douzeDerniersMois(aujourdHui);
}

/** Simple : cumuls mois par mois. Détaillé : chaque rubrique et chaque cotisation, base, taux, montants. */
export type ModeFiche = 'simple' | 'detaille';
export type FormatFiche = 'xlsx' | 'pdf';

export interface OptionsFiche extends PeriodeFiche {
  mode: ModeFiche;
  format: FormatFiche;
  /** Vrai : les bulletins en brouillon sont comptés (et signalés) ; faux : validés seulement. */
  brouillons: boolean;
}

export function optionsParDefaut(aujourdHui: Date = new Date()): OptionsFiche {
  return { ...periodeParDefaut(aujourdHui), mode: 'simple', format: 'xlsx', brouillons: true };
}

/** Nom de repli du fichier, si le serveur n'en donne pas. */
export function nomDeRepli(options: OptionsFiche): string {
  const suffixe = options.mode === 'detaille' ? '-detaillee' : '';
  return `fiche-individuelle${suffixe}-${options.debut}-${options.fin}.${options.format}`;
}

const MOIS = /^(\d{4})-(0[1-9]|1[0-2])$/;

function rang(mois: string): number | null {
  const m = MOIS.exec(mois);
  return m ? Number(m[1]) * 12 + Number(m[2]) - 1 : null;
}

/** Pourquoi la période est refusée, ou null si elle convient. */
export function messagePeriode({ debut, fin }: PeriodeFiche): string | null {
  const premier = rang(debut);
  const dernier = rang(fin);
  if (premier === null) return 'Choisissez le premier mois de la période.';
  if (dernier === null) return 'Choisissez le dernier mois de la période.';
  if (premier > dernier) return 'Le premier mois est après le dernier.';
  if (dernier - premier + 1 > MOIS_MAXIMUM_FICHE) {
    return `Période trop longue : ${MOIS_MAXIMUM_FICHE} mois au plus.`;
  }
  return null;
}
