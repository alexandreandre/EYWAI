/**
 * Poser des congés plus vite (séance du 04/12) : une période « du … au … »
 * plutôt que jour par jour, Maj+clic pour une période dans le calendrier de la
 * fiche, et un même congé pour plusieurs salariés (un pont payé en CP).
 */
import { pluriel, accord } from '@/lib/pluriel';

export type PeriodeDeConge = {
  /** Les jours ouvrés de la période (lundi à vendredi, hors fériés). */
  jours: Date[];
  /** Samedis et dimanches de la période, non ajoutés. */
  weekEnds: number;
  /** Jours fériés tombant en semaine, non ajoutés. */
  feries: number;
};

function lireDate(iso: string): Date | null {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso);
  if (!m) return null;
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  return Number.isNaN(d.getTime()) ? null : d;
}

/**
 * Les jours d'un congé « du … au … » : lundi à vendredi, hors jours fériés
 * (un congé payé se décompte en jours ouvrés). Dates à l'envers : remises
 * dans l'ordre. Au-delà d'un an : rien (une faute de frappe sur l'année).
 */
export function joursOuvresDeLaPeriode(
  du: string,
  au: string,
  estFerie: (date: Date) => boolean = () => false,
): PeriodeDeConge | null {
  const a = lireDate(du);
  const b = lireDate(au || du);
  if (!a || !b) return null;
  const [debut, fin] = a.getTime() <= b.getTime() ? [a, b] : [b, a];
  const jours: Date[] = [];
  let weekEnds = 0;
  let feries = 0;
  const courant = new Date(debut);
  for (let n = 0; courant.getTime() <= fin.getTime(); n += 1) {
    if (n > 366) return null;
    const js = courant.getDay();
    if (js === 0 || js === 6) weekEnds += 1;
    else if (estFerie(courant)) feries += 1;
    else jours.push(new Date(courant));
    courant.setDate(courant.getDate() + 1);
  }
  return { jours, weekEnds, feries };
}

/** Les jours ajoutés à la sélection, sans doublon, dans l'ordre. */
export function ajouterLesJours(selection: readonly Date[], ajout: readonly Date[]): Date[] {
  const cle = (d: Date) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
  const parCle = new Map<string, Date>();
  for (const d of [...selection, ...ajout]) parCle.set(cle(d), d);
  return [...parCle.values()].sort((x, y) => x.getTime() - y.getTime());
}

/** La liste sans ce jour : la croix « Retirer » d'une ligne (retour du 03/12). */
export function retirerUnJour(selection: readonly Date[] | undefined, jour: Date): Date[] {
  const cle = (d: Date) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
  return (selection ?? []).filter((d) => cle(d) !== cle(jour));
}

/** « 5 jours ajoutés. 2 jours de week-end et 1 jour férié non ajoutés. » */
export function phrasePeriodeAjoutee(periode: PeriodeDeConge): string {
  const n = periode.jours.length;
  let phrase =
    n === 0
      ? 'Aucun jour ouvré dans cette période : rien n’a été ajouté.'
      : `${pluriel(n, 'jour')} ${accord(n, 'ajouté')} (du lundi au vendredi).`;
  const exclus: string[] = [];
  if (periode.weekEnds > 0) exclus.push(`${pluriel(periode.weekEnds, 'jour')} de week-end`);
  if (periode.feries > 0) exclus.push(pluriel(periode.feries, 'jour férié', 'jours fériés'));
  if (exclus.length > 0) {
    const total = periode.weekEnds + periode.feries;
    phrase += ` ${exclus.join(' et ')} non ${accord(total, 'ajouté')}.`;
  }
  return phrase;
}

/**
 * Case cochée dans le calendrier de la fiche. Un clic coche ou décoche le
 * jour ; Maj+clic coche tous les jours depuis le dernier jour cliqué.
 */
export function selectionAvecPlage(
  selection: readonly number[],
  dernierClique: number | null,
  jour: number,
  plage: boolean,
): number[] {
  if (!plage || dernierClique == null || dernierClique === jour) {
    return selection.includes(jour) ? selection.filter((d) => d !== jour) : [...selection, jour];
  }
  const [de, a] = dernierClique < jour ? [dernierClique, jour] : [jour, dernierClique];
  const ensemble = new Set(selection);
  for (let d = de; d <= a; d += 1) ensemble.add(d);
  return [...ensemble].sort((x, y) => x - y);
}

/** Au plus par envoi : chaque salarié passe par la création complète. */
export const MAX_SALARIES_POSE_GROUPEE = 200;

/** Le refus affiché avant l'envoi quand trop de salariés sont cochés. */
export function refusTropDeSalaries(nombre: number): string | null {
  if (nombre <= MAX_SALARIES_POSE_GROUPEE) return null;
  return (
    `Au plus ${MAX_SALARIES_POSE_GROUPEE} salariés à la fois (${nombre} cochés) : ` +
    'posez le congé en plusieurs fois, par équipe par exemple.'
  );
}

/**
 * Ce qu'est devenue la demande d'un salarié, lu en base après l'envoi
 * (relecture du 04/12) : posé, déjà posé (rien de plus), resté en attente
 * (la validation a échoué et la demande n'a pas pu être annulée), refusé.
 */
export type StatutPoseGroupee = 'cree' | 'deja_pose' | 'en_attente' | 'refuse';

export type ResultatPoseGroupee = {
  employee_id: string;
  statut: StatutPoseGroupee;
  absence_id?: string | null;
  raison?: string | null;
  avertissement?: string | null;
  /** Jours non posés (déjà posés, avant l'entrée), bulletin validé… */
  notes?: string[] | null;
};

type LigneDuBilan = { nom: string; raison: string };

export type BilanPoseGroupee = {
  titre: string;
  crees: string[];
  dejaPoses: LigneDuBilan[];
  enAttente: LigneDuBilan[];
  refuses: LigneDuBilan[];
  avertissements: { nom: string; texte: string }[];
  notes: { nom: string; texte: string }[];
  /** Ce qui vaut pour tout l'envoi (le justificatif joint à chaque demande). */
  notesGenerales: string[];
};

/** Ce que l'écran de résultat dit d'une pose groupée, salarié par salarié. */
export function bilanPoseGroupee(
  resultats: readonly ResultatPoseGroupee[],
  nomDe: (employeeId: string) => string,
  notesGenerales: readonly string[] = [],
): BilanPoseGroupee {
  const crees = resultats.filter((r) => r.statut === 'cree');
  const lignes = (statut: StatutPoseGroupee, parDefaut: string): LigneDuBilan[] =>
    resultats
      .filter((r) => r.statut === statut)
      .map((r) => ({ nom: nomDe(r.employee_id), raison: r.raison || parDefaut }));
  const dejaPoses = lignes('deja_pose', 'Ces jours sont déjà posés.');
  const enAttente = lignes('en_attente', 'La demande est restée en attente.');
  const refuses = lignes('refuse', 'La demande n’a pas été enregistrée.');
  const autres: string[] = [];
  if (dejaPoses.length > 0) autres.push(pluriel(dejaPoses.length, 'déjà posé', 'déjà posés'));
  if (enAttente.length > 0) {
    autres.push(pluriel(enAttente.length, 'resté en attente', 'restés en attente'));
  }
  if (refuses.length > 0) autres.push(pluriel(refuses.length, 'refus', 'refus'));
  const titre =
    crees.length === 0
      ? autres.length === 0
        ? 'Aucun congé posé.'
        : `Aucun congé posé : ${autres.join(', ')}.`
      : autres.length === 0
        ? `Congé posé pour ${pluriel(crees.length, 'salarié')}.`
        : `Congé posé pour ${pluriel(crees.length, 'salarié')} ; ${autres.join(', ')}.`;
  return {
    titre,
    crees: crees.map((r) => nomDe(r.employee_id)),
    dejaPoses,
    enAttente,
    refuses,
    avertissements: crees
      .filter((r) => r.avertissement)
      .map((r) => ({ nom: nomDe(r.employee_id), texte: String(r.avertissement) })),
    notes: crees.flatMap((r) =>
      (r.notes ?? []).map((texte) => ({ nom: nomDe(r.employee_id), texte })),
    ),
    notesGenerales: [...notesGenerales],
  };
}
