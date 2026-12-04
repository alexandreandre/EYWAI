// Corriger ou annuler une avance depuis l'écran de la RH (lot AV1, 02/12/2026).
//
// Le serveur dit, par avance, si elle se modifie ou s'annule encore
// (`motif_non_modifiable`, `motif_non_annulable`) : un bulletin validé qui l'a
// retenue la fige. Ici, ce que l'écran en fait : boutons grisés avec leur
// raison, filtres (mois de versement, annulées à part), textes de confirmation.
import type {
  AdvanceType,
  RetenueDeBrouillon,
  SalaryAdvance,
  SalaryAdvanceStatus,
  SalaryAdvanceUpdate,
} from '@/api/saisiesAvances';
import { libelleStatutAvance } from '@/lib/employeeSalaryAdvancesUtils';

export { libelleStatutAvance };

/** « Toutes » : toutes sauf les annulées, montrées seulement avec « Afficher les annulées ». */
export type FiltreStatutAvance = SalaryAdvanceStatus | 'all';

export interface FiltresAvances {
  statut: FiltreStatutAvance;
  nature: AdvanceType | 'all';
  /** AAAA-MM ; vide : tous les mois. */
  mois: string;
}

export interface EtatGeste {
  possible: boolean;
  raison: string | null;
}

const MOIS = [
  'janvier',
  'février',
  'mars',
  'avril',
  'mai',
  'juin',
  'juillet',
  'août',
  'septembre',
  'octobre',
  'novembre',
  'décembre',
];

export function estAnnulee(avance: SalaryAdvance): boolean {
  return avance.status === 'rejected';
}

/** « octobre 2026 ». */
export function moisEnClair(annee: number, mois: number): string {
  return `${MOIS[mois - 1] ?? mois} ${annee}`;
}

function deMois(annee: number, mois: number): string {
  const texte = moisEnClair(annee, mois);
  return /^[aeiouéè]/.test(texte) ? `d'${texte}` : `de ${texte}`;
}

/** Le jour qui fixe le premier bulletin qui retient l'avance (AAAA-MM-JJ). */
export function dateDeVersement(avance: SalaryAdvance): string | null {
  return avance.date_de_versement ?? avance.payment_date ?? avance.requested_date ?? null;
}

/** AAAA-MM du versement, pour le filtre par mois. */
export function moisDeVersement(avance: SalaryAdvance): string | null {
  const jour = dateDeVersement(avance);
  return jour ? jour.slice(0, 7) : null;
}

/** AAAA-MM-JJ du jour, en date locale (`toISOString` donne la veille avant 1 h
 * ou 2 h du matin à Paris). */
export function dateLocaleDuJour(maintenant: Date = new Date()): string {
  const mois = String(maintenant.getMonth() + 1).padStart(2, '0');
  const jour = String(maintenant.getDate()).padStart(2, '0');
  return `${maintenant.getFullYear()}-${mois}-${jour}`;
}

/** AAAA-MM-JJ d'un mois entièrement passé (comparé au mois local du jour). */
export function estDUnMoisPasse(jour: string | null | undefined, maintenant: Date = new Date()): boolean {
  if (!jour || jour.length < 7) return false;
  return jour.slice(0, 7) < dateLocaleDuJour(maintenant).slice(0, 7);
}

/** Année et mois d'une date AAAA-MM-JJ, lus dans le texte (sans fuseau). */
export function anneeEtMois(jour: string): { year: number; month: number } {
  return { year: Number(jour.slice(0, 4)), month: Number(jour.slice(5, 7)) };
}

/** La date proposée pour enregistrer un versement : celle de l'avance (son
 * versement prévu ou demandé) si elle est passée, sinon le jour, en date locale. */
export function dateProposeeDuVersement(avance: SalaryAdvance, maintenant: Date = new Date()): string {
  const aujourdhui = dateLocaleDuJour(maintenant);
  const date = dateDeVersement(avance)?.slice(0, 10);
  // Une avance datée de demain ne se propose pas « versée demain » : au plus tard aujourd'hui.
  return date && date < aujourdhui ? date : aujourdhui;
}

/** « Retenu sur le bulletin d'octobre 2026. » pour un versement de ce jour. */
export function phraseBulletinDuVersement(jour: string): string {
  const { year, month } = anneeEtMois(jour);
  if (!year || !month) return '';
  return `Retenu sur le bulletin ${deMois(year, month)} (ou le suivant, si celui-ci est déjà validé).`;
}

/** Ce que la RH lit après un geste : les brouillons recalculés tout seuls, puis
 * ceux qui restent à régénérer (la régénération a échoué) ; null sans rien. */
export function phraseApresLeGeste(
  resultat: { a_regenerer?: string | null; bulletins_recalcules?: string | null } | null | undefined
): string | null {
  const phrases = [resultat?.bulletins_recalcules, resultat?.a_regenerer].filter(
    (p): p is string => Boolean(p && p.trim())
  );
  return phrases.length ? phrases.join(' ') : null;
}

export function filtrerAvances(
  avances: SalaryAdvance[],
  filtres: FiltresAvances & { afficherAnnulees?: boolean }
): SalaryAdvance[] {
  return avances.filter((a) => {
    // Les annulées ne se montrent que sur demande (« Afficher les annulées ») :
    // elles restent en base, avec leur motif, et réapparaissent avec le bouton.
    if (estAnnulee(a) && !filtres.afficherAnnulees) return false;
    if (filtres.statut !== 'all' && a.status !== filtres.statut) {
      return false;
    }
    if (filtres.nature !== 'all' && (a.advance_type ?? 'avance_salaire') !== filtres.nature) return false;
    if (filtres.mois && moisDeVersement(a) !== filtres.mois) return false;
    return true;
  });
}

// Le serveur dit ce qui est possible ; sans sa réponse (champ absent), une
// avance annulée ne se touche plus. Une annulée dont il reste un versement ou une
// retenue de brouillon s'annule de nouveau : le serveur rend alors `null`.
export function etatModifier(avance: SalaryAdvance): EtatGeste {
  const raison =
    avance.motif_non_modifiable !== undefined
      ? avance.motif_non_modifiable
      : estAnnulee(avance)
        ? 'Avance annulée : elle ne se modifie plus.'
        : null;
  return { possible: !raison, raison: raison || null };
}

export function etatAnnuler(avance: SalaryAdvance): EtatGeste {
  const raison =
    avance.motif_non_annulable !== undefined
      ? avance.motif_non_annulable
      : estAnnulee(avance)
        ? 'Avance déjà annulée.'
        : null;
  return { possible: !raison, raison: raison || null };
}

/** Ce que la ligne dit sous le statut d'une avance qui ne s'annule plus (hors
 * annulée) ; null si elle s'annule encore. */
export function indiceVerrou(avance: SalaryAdvance): string | null {
  if (estAnnulee(avance) || !avance.motif_non_annulable) return null;
  return avance.motif_non_annulable.startsWith('Déjà retenue sur le bulletin validé')
    ? 'Retenue sur un bulletin validé'
    : avance.motif_non_annulable;
}

/** « Le bulletin d'octobre 2026 (brouillon) retient déjà cette avance : … » ;
 * null sans retenue de brouillon. */
export function phraseBrouillons(
  retenues: RetenueDeBrouillon[] | null | undefined,
  apres: 'la modification' | "l'annulation"
): string | null {
  const mois = [...new Set((retenues ?? []).map((r) => `${r.year}-${String(r.month).padStart(2, '0')}`))].sort();
  if (mois.length === 0) return null;
  const libelles = mois.map((m) => deMois(Number(m.slice(0, 4)), Number(m.slice(5, 7))));
  if (libelles.length === 1) {
    return `Le bulletin ${libelles[0]} (brouillon) retient déjà cette avance : après ${apres}, il ne se validera plus avant d'être régénéré.`;
  }
  const liste = `${libelles.slice(0, -1).join(', ')} et ${libelles[libelles.length - 1]}`;
  return `Les bulletins ${liste} (brouillons) retiennent déjà cette avance : après ${apres}, ils ne se valideront plus avant d'être régénérés.`;
}

function euros(montant: number): string {
  return montant.toLocaleString('fr-FR', { style: 'currency', currency: 'EUR' });
}

/** Le montant accordé (ou demandé, tant que la demande attend). */
export function montantDeLAvance(avance: SalaryAdvance): number {
  if (avance.status !== 'pending' && avance.approved_amount != null) return Number(avance.approved_amount);
  return Number(avance.requested_amount || 0);
}

/** Ce que dit la confirmation avant d'annuler, une phrase par ligne. */
export function descriptionAnnulation(avance: SalaryAdvance): string[] {
  const qui = avance.employee_name ? ` de ${avance.employee_name}` : '';
  const lignes = estAnnulee(avance)
    ? [`L'avance de ${euros(montantDeLAvance(avance))}${qui} est déjà annulée, mais son annulation n'est pas allée au bout : il reste à retirer ce qui suit.`]
    : [`L'avance de ${euros(montantDeLAvance(avance))}${qui} ne sera plus retenue sur aucun bulletin.`];
  const versements = Number(avance.nb_versements ?? 0);
  if (versements > 0) {
    lignes.push(
      versements === 1
        ? "Son versement enregistré est supprimé : l'export des acomptes ne le montrera plus."
        : `Ses ${versements} versements enregistrés sont supprimés : l'export des acomptes ne les montrera plus.`
    );
  }
  const brouillons = phraseBrouillons(avance.retenues_brouillon, "l'annulation");
  if (brouillons) lignes.push(brouillons);
  if (!estAnnulee(avance)) lignes.push('Elle quitte la liste et reste visible avec « Afficher les annulées ».');
  return lignes;
}

/** Refus du montant tapé, ou null s'il convient. */
export function refusMontant(montant: number | null): string | null {
  if (montant == null || Number.isNaN(montant) || montant <= 0) return 'Saisissez un montant supérieur à 0.';
  if (Math.abs(montant * 100 - Math.round(montant * 100)) > 1e-6) {
    return 'Deux chiffres après la virgule au plus.';
  }
  return null;
}

/** Les seuls champs qui changent ; null si rien ne change. */
export function changementsAvance(
  avance: SalaryAdvance,
  montant: number | null,
  date: string
): SalaryAdvanceUpdate | null {
  const changements: SalaryAdvanceUpdate = {};
  if (montant != null && !Number.isNaN(montant) && Math.round(montant * 100) !== Math.round(montantDeLAvance(avance) * 100)) {
    changements.requested_amount = Math.round(montant * 100) / 100;
  }
  if (date && date !== dateDeVersement(avance)) {
    changements.date_de_versement = date;
  }
  return Object.keys(changements).length ? changements : null;
}

/** Le message d'erreur du serveur, ou un repli. */
export function messageDErreur(erreur: unknown, repli: string): string {
  const detail =
    erreur && typeof erreur === 'object' && 'response' in erreur
      ? (erreur as { response?: { data?: { detail?: unknown } } }).response?.data?.detail
      : undefined;
  return typeof detail === 'string' && detail ? detail : repli;
}
