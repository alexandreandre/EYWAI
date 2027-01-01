import { lienVersReglage } from '@/features/company/lib/lienVersReglage';
import { lienModifierFiche } from '@/features/employee-detail/utils/lienModification';
import { TAB_CALENDRIER, TAB_SAISIE, TAB_SOLDE_CONGES } from '@/features/employee-detail/utils/tabs';
import { periodeDuMois } from '@/features/payroll/utils/moisDePaie';

/**
 * L'écran où se corrige une alerte de bulletin.
 *
 * Retour de l'expert-comptable du 16/12/2026 : une alerte (RIB, mutuelle…) ne
 * menait nulle part. Retour de la cliente du 28/12/2026 (« point très
 * important ») : TOUTE alerte mène à l'écran où elle se corrige, au bon mois.
 * Un code inconnu mène à la fiche du salarié : une alerte neuve n'est jamais
 * sans lien.
 */
export interface LienDAlerte {
  href: string;
  libelle: string;
}

type Mois = { year: number; month: number } | null | undefined;

type Ecran =
  | 'fiche'
  | 'calendrier'
  | 'primes'
  | 'soldes'
  | 'recup'
  | 'absences'
  | 'ij'
  | 'saisies'
  | 'avances'
  | 'prets'
  | 'taux'
  | 'taux_pas'
  | 'at'
  | 'mobilite'
  | 'solidarite'
  | 'periode'
  | 'effectif';

/**
 * Premier motif qui convient. Les motifs lisent le DÉBUT du code : une alerte
 * nouvelle de la même famille prend le bon lien sans toucher à ce tableau.
 */
const ECRANS: ReadonlyArray<readonly [RegExp, Ecran]> = [
  [/^effectif/, 'effectif'],
  [/^taux_at_mp/, 'at'],
  [/^vm_/, 'mobilite'],
  [/^pas_taux_/, 'taux_pas'],
  // Barèmes nationaux : ils se lisent dans « Suivi des taux », pas chez la société.
  [/^(plafond_ss|smic_reference|pas_|bareme|integrite_(smic|pss))/, 'taux'],
  [/^jour_solidarite/, 'solidarite'],
  [/^modulation_periode/, 'periode'],
  // Le message demande d'ajouter une somme « depuis la page Primes » : le lien y mène.
  [
    /^(premier_mai|cet_a_payer|repos_compensateur_du|solde_modulation_a_verifier|sortie_sans_indemnite|rachat_de_jours|ij_prevoyance_prime)/,
    'primes',
  ],
  [/^recuperation_non_prise/, 'recup'],
  // Ce qui se lit au calendrier : heures, pointages, jours posés.
  [
    /^(jours_sans_heure|planning_|mois_sans_pointage|forfait_reduit_planning|mi_temps_therapeutique|heures_|temps_partiel_heures|modulation_repos|compensation_semaine|absences_|repli_conges_du_planning|conge_au_dela|rtt_au_dela|r0[89]$)/,
    'calendrier',
  ],
  // Arrêts et indemnités journalières : ils s'enregistrent dans « Arrêts & IJ ».
  [/^(maintien_|arrets?_|ijss|ij_|repli_(maintien|bruts_ijss|taux_horaire|arrets|reprise))/, 'ij'],
  // Congés : la demande se corrige dans Absences.
  [/^(conge_parental|absence_)/, 'absences'],
  [/^saisie_/, 'saisies'],
  [/^avance_/, 'avances'],
  [/^(pret_|repli_prets|repli_avantage_pret)/, 'prets'],
  [
    /^(conges_|dixieme_|compteur|rtt_|repos_|recuperation_|repli_(conges|soldes|reglages|reference|dixieme|forfait_conges|repos))/,
    'soldes',
  ],
  // Ce qui se saisit dans « Primes et autres » : primes, transport, net négatif.
  [
    /^(variables_auto|panier_|ppv_|prime_soumise|transport_|activite_partielle|net_|rappel_maintien|repli_(variables|avances|primes)|r0[67]$)/,
    'primes',
  ],
];

/** Carte et libellé exacts de l'index des réglages : le test tombe si la case change de nom. */
const REGLAGES: Partial<Record<Ecran, { case: [carte: string, libelle: string]; libelle: string }>> = {
  effectif: {
    case: ['parametres-paie', 'Effectif retenu pour les seuils en'],
    libelle: 'Saisir l’effectif de la société',
  },
  at: { case: ['parametres-paie', 'Taux AT/MP (%)'], libelle: 'Saisir le taux AT/MP' },
  mobilite: {
    case: ['taux-affiches', 'Taux Versement Mobilité (VM)'],
    libelle: 'Voir le versement mobilité',
  },
  solidarite: {
    case: ['parametres-paie', "Journée de solidarité (date de l'année en cours)"],
    libelle: 'Régler la journée de solidarité',
  },
  periode: {
    case: ['parametres-paie', 'Arrêté de la période de paie'],
    libelle: 'Voir la période de paie',
  },
};

const SUR_LA_FICHE =
  /^(prevoyance|mutuelle|iban|rib|nir|pcs|classification|cc_|salaire_|apprenti|alternant|stage_|retraite_progressive|mois_passe_recalcule|prime_anciennete)/;

function onglet(employeeId: string, tab: string, mois: Mois): string {
  const params = new URLSearchParams({ tab });
  if (mois) params.set('month', periodeDuMois(mois));
  return `/employees/${encodeURIComponent(employeeId)}?${params.toString()}`;
}

export function lienDeLAlerte(
  code: string | null | undefined,
  employeeId: string | null | undefined,
  mois?: Mois,
): LienDAlerte | null {
  const c = String(code ?? '').trim().toLowerCase();
  const ecran = ECRANS.find(([motif]) => motif.test(c))?.[1] ?? 'fiche';
  const reglage = REGLAGES[ecran];
  if (reglage) return { href: lienVersReglage(...reglage.case), libelle: reglage.libelle };
  if (ecran === 'taux') return { href: '/rates', libelle: 'Voir le suivi des taux' };
  if (ecran === 'taux_pas') return { href: '/taux-pas', libelle: 'Déposer les taux d’impôt' };
  if (!employeeId) return null;
  const id = encodeURIComponent(employeeId);
  switch (ecran) {
    case 'calendrier':
      return { href: onglet(employeeId, TAB_CALENDRIER, mois), libelle: 'Corriger au calendrier' };
    case 'primes':
      return { href: onglet(employeeId, TAB_SAISIE, mois), libelle: 'Corriger dans Primes et autres' };
    case 'soldes':
      return { href: onglet(employeeId, TAB_SOLDE_CONGES, mois), libelle: 'Voir ses soldes de congés' };
    case 'recup':
      return { href: '/suivi-temps-travail', libelle: 'Voir le compteur récup' };
    case 'absences':
      return { href: `/leaves?employee=${id}`, libelle: 'Voir ses absences' };
    case 'ij': {
      const params = new URLSearchParams({ employee: employeeId });
      if (mois) params.set('month', periodeDuMois(mois));
      return { href: `/suivi-ijss?${params.toString()}`, libelle: 'Voir Arrêts & IJ' };
    }
    case 'saisies':
      return { href: '/salary-seizures', libelle: 'Voir les saisies sur salaire' };
    case 'avances':
      return { href: '/salary-advances', libelle: 'Voir les avances' };
    case 'prets':
      return { href: '/employee-loans', libelle: 'Voir les prêts' };
    default:
      return SUR_LA_FICHE.test(c)
        ? { href: lienModifierFiche(employeeId), libelle: 'Corriger sur la fiche' }
        : { href: `/employees/${id}`, libelle: 'Ouvrir sa fiche' };
  }
}
