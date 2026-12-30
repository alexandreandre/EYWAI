/**
 * Un bulletin dont les données d'entrée ont changé depuis le calcul.
 *
 * `a_recalculer` vaut true (périmé), false (empreinte identique) ou null
 * (bulletin d'avant l'empreinte, repris, ou d'un ancien contrat). Seul true
 * porte le badge, le bouton, et refuse la validation. `raison_a_recalculer`
 * dit ce qui a changé (« La mutuelle a changé… »).
 */

import { displayNamePrenomNom } from '@/lib/employeeName';
import { accord, pluriel } from '@/lib/pluriel';

import { bulletinDuMois } from './bulletinDuMois';
import { estBulletinImporte } from './bulletinImporte';
import { splitGenerationWarnings } from './generationGuards';
import { monthLabel } from './payrollMonth';

/** Quand le serveur ne sait pas quelle donnée a changé (bulletin d'avant l'empreinte par partie). */
export const MESSAGE_A_RECALCULER =
  'Une donnée du bulletin a changé depuis le calcul (planning, absences, variables, fiche du salarié ou réglages de la société) : recalculez avant de valider.';

/**
 * Une donnée a changé depuis le calcul : le bouton qui refait le bulletin passe
 * en bleu plein (retour de la cliente du 28/12 : « j'ai peur qu'on passe à
 * travers »). Sans changement, il reste en contour.
 */
export const CLASSE_BOUTON_RECALCULER = 'bg-blue-600 text-white hover:bg-blue-700';

export const MESSAGE_COMPARAISON_INDISPONIBLE = 'recalculé, comparaison indisponible';

export type MontantsBulletin = {
  heures_sup: number | null;
  salaire_brut: number | null;
  net_a_payer: number | null;
};

export type LigneBulletinPaie = {
  year: number;
  month: number;
  /** Mois à deux contrats (D3) : le contrat rangé de ce bulletin ; nul pour le contrat de la fiche. */
  contract_period_id?: string | null;
  origine?: string | null;
  a_recalculer?: boolean | null;
  heures_sup?: number | null;
  salaire_brut?: number | null;
  net_a_payer?: number | null;
  /** « valide » une fois validé par la RH. */
  status?: string | null;
  /** Cotisations régularisées à la main sur ce bulletin (libellés). */
  regularisations?: string[] | null;
  /** Lignes corrigées à la main sur ce bulletin (famille du code et libellé). */
  lignes_corrigees?: Array<{ famille: string; libelle: string }> | null;
  /** Corrections qui ne trouvent plus leur ligne : le bulletin ne peut pas être validé. */
  corrections_en_attente?: number | null;
};

export type SalariePourRelance = {
  id: string;
  first_name: string;
  last_name: string;
  nom_usage?: string | null;
};

export type JobBulletinPerime = {
  employeeId: string;
  employeeName: string;
  year: number;
  month: number;
  montantsAvant: MontantsBulletin;
};

export function estPerime(
  payslip: { a_recalculer?: boolean | null; origine?: string | null } | null | undefined
): boolean {
  if (!payslip || estBulletinImporte(payslip)) return false;
  return payslip.a_recalculer === true;
}

/**
 * Un brouillon se refait depuis la liste de paie, signalé « À recalculer » ou non.
 *
 * Retour de la cliente (23/12) : après une modification, le bouton manquait
 * parfois sur la ligne, alors que « Régénérer » était actif dans « Modifier ».
 * Restent dehors : le bulletin repris de l'ancien logiciel (intouchable), le
 * validé (« Débloquer » d'abord), et celui qui porte des retouches à la main,
 * que le calcul remplacerait : « Modifier » le dit avant de le faire.
 */
export function peutSeRegenererDepuisLaListe(
  payslip:
    | { origine?: string | null; status?: string | null; manually_edited?: boolean | null }
    | null
    | undefined
): boolean {
  if (!payslip || estBulletinImporte(payslip)) return false;
  return payslip.status !== 'valide' && !payslip.manually_edited;
}

/**
 * La phrase de l'alerte « À recalculer » du bulletin, ou null s'il n'y en a pas.
 *
 * Le serveur dit ce qui a changé dans ses entrées (`raison_a_recalculer`).
 * Un bulletin est aussi périmé quand le mois d'avant a été recalculé depuis
 * son calcul : `a_regenerer` le dit seul. Sans phrase du serveur, le message
 * général, qui ne prétend pas savoir quoi.
 */
export function messageARecalculer(
  payslip:
    | {
        a_recalculer?: boolean | null;
        a_regenerer?: string | null;
        raison_a_recalculer?: string | null;
        origine?: string | null;
        status?: string | null;
      }
    | null
    | undefined
): string | null {
  if (!payslip || estBulletinImporte(payslip)) return null;
  const message = payslip.raison_a_recalculer
    ? payslip.raison_a_recalculer
    : estPerime(payslip) && !payslip.a_regenerer
      ? MESSAGE_A_RECALCULER
      : null;
  return message && payslip.status === 'valide' ? pourBulletinValide(message) : message;
}

/** Le texte de l'info-bulle de la pastille « À recalculer » : celui du bandeau de l'écran du bulletin. */
export const infobulleARecalculer = messageARecalculer;

const FIN_RECALCULEZ = / depuis le calcul : recalculez avant de valider\.$/;

/** Un bulletin validé ne se « recalcule » pas avant validation : il se régénère, puis se valide de nouveau. */
function pourBulletinValide(message: string): string {
  const debut = FIN_RECALCULEZ.test(message)
    ? message.replace(FIN_RECALCULEZ, '')
    : 'Une donnée du bulletin a changé';
  return `${debut} depuis la validation : recalculez le bulletin (l’ancienne version est archivée), puis validez-le de nouveau.`;
}

function nombreOuNull(valeur: unknown): number | null {
  if (typeof valeur !== 'number' || !Number.isFinite(valeur)) return null;
  return valeur;
}

export function montantsDepuisLigne(
  ligne: {
    heures_sup?: number | null;
    salaire_brut?: number | null;
    net_a_payer?: number | null;
  } | null | undefined
): MontantsBulletin {
  return {
    heures_sup: nombreOuNull(ligne?.heures_sup),
    salaire_brut: nombreOuNull(ligne?.salaire_brut),
    net_a_payer: nombreOuNull(ligne?.net_a_payer),
  };
}

export function montantsDepuisReponse(
  reponse: {
    heures_sup?: number | null;
    salaire_brut?: number | null;
    net_a_payer?: number | null;
  } | null | undefined
): MontantsBulletin {
  return montantsDepuisLigne(reponse);
}

function comparaisonPossible(avant: MontantsBulletin, apres: MontantsBulletin): boolean {
  return (
    avant.heures_sup != null &&
    avant.salaire_brut != null &&
    avant.net_a_payer != null &&
    apres.heures_sup != null &&
    apres.salaire_brut != null &&
    apres.net_a_payer != null
  );
}

function fmtNombre(n: number): string {
  return new Intl.NumberFormat('fr-FR', { maximumFractionDigits: 2 }).format(n);
}

import { deDevant } from './elision';

function fmtEuro(n: number): string {
  return new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR' }).format(n);
}

export function libelleToastRecalcul(
  avant: MontantsBulletin | null | undefined,
  apres: MontantsBulletin | null | undefined,
  employeeName?: string
): { title: string; description: string } {
  const title = employeeName ? `Bulletin ${deDevant(employeeName)} recalculé` : 'Bulletin recalculé';
  if (!avant || !apres || !comparaisonPossible(avant, apres)) {
    return { title, description: MESSAGE_COMPARAISON_INDISPONIBLE };
  }
  return {
    title,
    description:
      `Heures sup. ${fmtNombre(avant.heures_sup!)} → ${fmtNombre(apres.heures_sup!)}` +
      ` · Brut ${fmtEuro(avant.salaire_brut!)} → ${fmtEuro(apres.salaire_brut!)}` +
      ` · Net ${fmtEuro(avant.net_a_payer!)} → ${fmtEuro(apres.net_a_payer!)}`,
  };
}

export type RecalculTermine = {
  employeeName: string;
  /** Le mois du bulletin : dit quand un lot recalcule plusieurs mois. */
  year?: number;
  month?: number;
  avant: MontantsBulletin | null | undefined;
  apres: MontantsBulletin | null | undefined;
};

function nomDansLeLot(r: RecalculTermine, plusieursMois: boolean): string {
  if (!plusieursMois || r.year == null || r.month == null) return r.employeeName;
  return `${r.employeeName} (${monthLabel(r.month).toLowerCase()} ${r.year})`;
}

const NOMBRE_MAX_DE_NOMS_DANS_LA_SYNTHESE = 10;

/**
 * Ce que l'écran dit à la fin des recalculs : un recalcul unitaire garde son
 * détail (avec le nom du salarié dans le titre) ; un lot tient en UN message,
 * avec les noms et le net avant → après.
 */
export function toastsDeFinDeRecalcul(
  recalculs: RecalculTermine[]
): { title: string; description: string }[] {
  if (recalculs.length === 0) return [];
  if (recalculs.length === 1) {
    const [r] = recalculs;
    return [libelleToastRecalcul(r.avant, r.apres, r.employeeName)];
  }
  const plusieursMois =
    new Set(recalculs.filter((r) => r.month != null).map((r) => `${r.year}-${r.month}`)).size > 1;
  const lignes = recalculs.slice(0, NOMBRE_MAX_DE_NOMS_DANS_LA_SYNTHESE).map((r) =>
    r.avant && r.apres && comparaisonPossible(r.avant, r.apres)
      ? `${nomDansLeLot(r, plusieursMois)} : net ${fmtEuro(r.avant.net_a_payer!)} → ${fmtEuro(r.apres.net_a_payer!)}`
      : `${nomDansLeLot(r, plusieursMois)} : ${MESSAGE_COMPARAISON_INDISPONIBLE}`
  );
  const reste = recalculs.length - lignes.length;
  if (reste > 0) lignes.push(`et ${pluriel(reste, 'autre')}`);
  return [
    {
      title: `${pluriel(recalculs.length, 'bulletin')} ${accord(recalculs.length, 'recalculé')}`,
      description: lignes.join(' · '),
    },
  ];
}

export function libelleBoutonRecalculerTout(n: number): string {
  return `Recalculer tout ce qui a changé (${n})`;
}

function nomDuSalarie(salarie: SalariePourRelance): string {
  return displayNamePrenomNom(salarie);
}

const estValide = (ligne: { status?: string | null }): boolean => ligne.status === 'valide';

/**
 * Un bulletin validé est déjà remis au salarié : il ne se recalcule jamais en
 * groupe. Son « à recalculer » se décide bulletin par bulletin, sur son écran.
 */
export function nomsDesValidesChanges(
  salaries: SalariePourRelance[],
  bulletinsParSalarie: Record<string, LigneBulletinPaie[]>,
  year: number,
  month: number
): string[] {
  const noms: string[] = [];
  for (const salarie of salaries) {
    const ligne = bulletinDuMois(bulletinsParSalarie[salarie.id], year, month);
    if (ligne && estPerime(ligne) && estValide(ligne)) noms.push(nomDuSalarie(salarie));
  }
  return noms;
}

export function messageValidesChanges(noms: string[]): string | null {
  const n = noms.length;
  if (n === 0) return null;
  const liste = ` (${noms.join(', ')})`;
  return n === 1
    ? `1 bulletin validé a changé depuis sa validation : ouvrez-le pour décider${liste}.`
    : `${n} bulletins validés ont changé depuis leur validation : ouvrez-les un par un pour décider${liste}.`;
}

/**
 * Les mois périmés d'un salarié, du plus ancien au plus récent : la file les
 * traite dans cet ordre, et chaque mois part des cumuls du précédent déjà
 * recalculé. Dans l'ordre de la liste (du plus récent au plus ancien), il
 * fallait un clic par mois [J7].
 */
export function jobsDesLignesPerimes(
  salarie: SalariePourRelance,
  lignes: LigneBulletinPaie[]
): JobBulletinPerime[] {
  const chronologiques = lignes
    .filter((l) => estPerime(l) && !estValide(l))
    .sort((a, b) => a.year - b.year || a.month - b.month);
  return chronologiques.map((ligne) => ({
    employeeId: salarie.id,
    employeeName: nomDuSalarie(salarie),
    year: ligne.year,
    month: ligne.month,
    montantsAvant: montantsDepuisLigne(ligne),
  }));
}

export function jobsDesBulletinsPerimes(
  salaries: SalariePourRelance[],
  bulletinsParSalarie: Record<string, LigneBulletinPaie[]>,
  year: number,
  month: number
): JobBulletinPerime[] {
  const jobs: JobBulletinPerime[] = [];
  for (const salarie of salaries) {
    const ligne = bulletinDuMois(bulletinsParSalarie[salarie.id], year, month);
    if (!ligne || !estPerime(ligne) || estValide(ligne)) continue;
    jobs.push({
      employeeId: salarie.id,
      employeeName: nomDuSalarie(salarie),
      year,
      month,
      montantsAvant: montantsDepuisLigne(ligne),
    });
  }
  return jobs;
}

/** Le brouillon du mois suivant que le serveur nomme après un recalcul. */
export type MoisSuivantARecalculer = {
  year: number;
  month: number;
  heures_sup?: number | null;
  salaire_brut?: number | null;
  net_a_payer?: number | null;
};

/**
 * Le recalcul suit la chaîne des cumuls : le mois suivant part des cumuls de
 * celui qu'on vient de recalculer. Le serveur le nomme quand ils ont changé
 * depuis son calcul (un brouillon ; un validé n'est que signalé) ; la file le
 * recalcule dans le même geste. Il fallait un clic par mois (relevé J.1).
 *
 * Le forçage du mois recalculé (calendrier incomplet, bulletin validé) ne
 * passe jamais au suivant.
 */
export function jobDeLaSuite(
  job: { employeeId: string; employeeName: string; year: number; month: number },
  suite: MoisSuivantARecalculer | null | undefined
): JobBulletinPerime | null {
  if (!suite) return null;
  const attendu = job.month === 12 ? [job.year + 1, 1] : [job.year, job.month + 1];
  if (suite.year !== attendu[0] || suite.month !== attendu[1]) return null;
  return {
    employeeId: job.employeeId,
    employeeName: job.employeeName,
    year: suite.year,
    month: suite.month,
    montantsAvant: montantsDepuisLigne(suite),
  };
}

/**
 * Hors de la file (régénération depuis l'écran du bulletin) : le mois suivant
 * n'est pas recalculé d'office, la phrase le nomme.
 */
export function phraseSuiteARecalculer(
  suite: MoisSuivantARecalculer | null | undefined
): string | null {
  if (!suite) return null;
  const mois = `${monthLabel(suite.month).toLowerCase()} ${suite.year}`;
  return `Le bulletin ${deDevant(mois)} part des cumuls de celui-ci, qui ont changé : il est à recalculer (« Recalculer tout ce qui a changé » dans la Paie).`;
}

/**
 * Ce qu'une correction ou une restauration doit dire après le recalcul : les
 * alertes du moteur et le mois suivant, comme le bouton « Régénérer ».
 */
export function phrasesApresCorrection(reponse: {
  warnings?: unknown;
  mois_suivant_a_recalculer?: MoisSuivantARecalculer | null;
}): string[] {
  const { messages, infos } = splitGenerationWarnings(reponse.warnings);
  const suite = phraseSuiteARecalculer(reponse.mois_suivant_a_recalculer);
  return [...messages, ...infos, ...(suite ? [suite] : [])];
}

/** Paramètre d'adresse de « Recalculer maintenant » : les salariés à recalculer. */
export const PARAM_RECALCULER = 'recalculer';

/**
 * Le lien du bouton « Recalculer maintenant » d'un message « bulletin à
 * recalculer » (audit R1, geste 3) : la vue Par mois du bulletin, qui lance le
 * recalcul avec la file habituelle (ordre des mois, suite, refus, validés exclus).
 * Plusieurs mois : le plus ancien, les cumuls partent de lui.
 */
export function lienRecalculerMaintenant(
  cibles: ReadonlyArray<{ employee_id: string; year: number; month: number }> | null | undefined
): string | null {
  if (!cibles || cibles.length === 0) return null;
  const premier = [...cibles].sort((a, b) => a.year - b.year || a.month - b.month)[0];
  const ids = [
    ...new Set(
      cibles.filter((c) => c.year === premier.year && c.month === premier.month).map((c) => c.employee_id)
    ),
  ];
  const params = new URLSearchParams({
    view: 'month',
    month: `${premier.year}-${String(premier.month).padStart(2, '0')}`,
    [PARAM_RECALCULER]: ids.join(','),
  });
  return `/payroll?${params.toString()}`;
}

export function idsARecalculerMaintenant(params: URLSearchParams): string[] {
  return (params.get(PARAM_RECALCULER) ?? '').split(',').filter(Boolean);
}

/** Les bulletins périmés du mois des salariés nommés, et eux seuls. */
export function jobsARecalculerMaintenant<T extends { employeeId: string }>(
  jobsPerimes: readonly T[],
  ids: readonly string[]
): T[] {
  const voulus = new Set(ids);
  return jobsPerimes.filter((job) => voulus.has(job.employeeId));
}

type EtatDeLecture = 'en_cours' | 'lus' | 'erreur';

/**
 * Où en est une demande « Recalculer maintenant » : on ne lance (ou on ne dit
 * « rien à recalculer ») qu'une fois la société choisie, les salariés et les
 * bulletins relus, sur le mois de l'adresse, hors calcul en cours. Une lecture
 * en échec se dit, au lieu de passer pour « déjà à jour ».
 */
export function etapeDuRecalculDemande(etat: {
  demande: boolean;
  societe: boolean;
  salaries: EtatDeLecture;
  bulletins: EtatDeLecture;
  moisDeLAdresse: boolean;
  calculEnCours: boolean;
}): 'aucune' | 'attendre' | 'lecture_impossible' | 'lancer' {
  if (!etat.demande) return 'aucune';
  if (!etat.societe || etat.calculEnCours || !etat.moisDeLAdresse) return 'attendre';
  if (etat.salaries === 'erreur' || etat.bulletins === 'erreur') return 'lecture_impossible';
  if (etat.salaries !== 'lus' || etat.bulletins !== 'lus') return 'attendre';
  return 'lancer';
}
