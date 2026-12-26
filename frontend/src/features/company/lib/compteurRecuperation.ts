/**
 * Interrupteur « Tenir un compteur de récupération » de la carte Heures
 * supplémentaires : il ouvre le compteur (soldes, repos pris, bulletin) sans
 * toucher au paiement des heures sup.
 *
 * Moteur vérifié (modulation/payroll_hook.py) : avec la règle « payées »
 * (pay_all) et le compteur ouvert, le calendrier n'est pas touché et toutes les
 * heures sup restent payées ; seule une décision du mois prise pour un salarié
 * (« Mettre ces heures au compteur ») en met au compteur.
 */
import type { ModulationSettings } from '@/api/modulation';

export type EtatInterrupteurCompteur = {
  allume: boolean;
  /** Faux quand les heures sup vont au compteur : le compteur est alors indispensable. */
  modifiable: boolean;
  explication: string;
};

export function etatInterrupteurCompteur(
  reglage: Pick<
    ModulationSettings,
    'hour_account_enabled' | 'recovery_absence_enabled' | 'hs_routing_policy'
  > &
    Partial<Pick<ModulationSettings, 'salaries_toujours_au_compteur'>>,
): EtatInterrupteurCompteur {
  const allume = Boolean(reglage.hour_account_enabled && reglage.recovery_absence_enabled);
  if (reglage.hour_account_enabled && reglage.hs_routing_policy !== 'pay_all') {
    return {
      allume: true,
      modifiable: false,
      explication:
        'Toujours tenu : les heures sup vont au compteur. Pour le couper, choisissez d’abord « Payées au bulletin ».',
    };
  }
  const auCompteur = reglage.salaries_toujours_au_compteur ?? 0;
  if (reglage.hour_account_enabled && auCompteur > 0) {
    // Couper rendrait payées, sans le dire, les heures de ces salariés.
    return {
      allume: true,
      modifiable: false,
      explication:
        auCompteur === 1
          ? 'Toujours tenu : 1 salarié a ses heures sup « toujours au compteur » (réglage de sa fiche, onglet « Primes et autres »). Remettez-le à la règle de la société pour couper le compteur.'
          : `Toujours tenu : ${auCompteur} salariés ont leurs heures sup « toujours au compteur » (réglage de leur fiche, onglet « Primes et autres »). Remettez-les à la règle de la société pour couper le compteur.`,
    };
  }
  return {
    allume,
    modifiable: true,
    explication: allume
      ? 'Les heures sup restent payées. Le compteur s’affiche sur la fiche de chaque salarié (onglet Soldes) : vous pouvez y saisir un solde ou des repos pris, et le bulletin le montre dès qu’il y a un solde. Le couper le masque des fiches et des bulletins ; les soldes saisis restent enregistrés.'
      : 'Les heures sup restent payées. Allumé, le compteur s’affiche sur la fiche de chaque salarié (onglet Soldes) pour y saisir un solde ou des repos pris.',
  };
}

/** Ce qu'on envoie au serveur : les deux interrupteurs. Allumé depuis « Payées »,
 * la règle est posée explicitement à « payées » : la valeur par défaut en base est
 * « N premières heures au compteur » (`franchise`), qui serait devenue active sans
 * être choisie (relecture du 20/11). Jamais touchée sinon. */
export function reglageCompteur(
  allumer: boolean,
  reglage?: Pick<ModulationSettings, 'hour_account_enabled' | 'hs_routing_policy'>,
): {
  hour_account_enabled: boolean;
  recovery_absence_enabled: boolean;
  hs_routing_policy?: 'pay_all';
} {
  const affichePayees = !reglage?.hour_account_enabled || reglage.hs_routing_policy === 'pay_all';
  return {
    hour_account_enabled: allumer,
    recovery_absence_enabled: allumer,
    ...(allumer && affichePayees ? { hs_routing_policy: 'pay_all' as const } : {}),
  };
}

/** Où s'allume le compteur, pour la fiche salarié. */
export const LIEN_REGLAGE_COMPTEUR = '/company?tab=paie&section=temps-travail';

/**
 * Phrase sous les soldes de la fiche salarié quand le compteur n'est pas tenu :
 * la ligne « Récupération » manque, on dit pourquoi et où l'allumer.
 * Rien tant que le réglage n'est pas lu (pas de fausse alerte au chargement).
 */
export function phraseCompteurCoupe(
  reglage:
    | Pick<ModulationSettings, 'hour_account_enabled' | 'recovery_absence_enabled' | 'hs_routing_policy'>
    | undefined,
): string | null {
  if (!reglage) return null;
  if (etatInterrupteurCompteur(reglage).allume) return null;
  return 'Pas de ligne Récupération : la société ne tient pas de compteur de récupération. Il s’allume dans Société › Paie › Temps de travail, carte Heures supplémentaires (« Tenir un compteur de récupération »).';
}

/**
 * Compteur de modulation reporté (Cartol) : une heure en plus vaut une heure au
 * compteur, sans majoration. Même règle que `est_compteur_reporte` du moteur.
 */
export function compteurUneHeurePourUne(
  reglages:
    | Partial<
        Pick<
          ModulationSettings,
          'hour_account_enabled' | 'hs_routing_policy' | 'account_credit_source' | 'max_account_balance_hours'
        >
      >
    | null
    | undefined,
): boolean {
  return (
    reglages?.hour_account_enabled === true &&
    reglages.hs_routing_policy === 'account_all' &&
    reglages.account_credit_source === 'surplus_over_modulated' &&
    typeof reglages.max_account_balance_hours === 'number'
  );
}

/** Durées de période de modulation proposées (mois) : elles divisent l'année. */
export const DUREES_PERIODE_MODULATION = [1, 2, 3, 4, 6, 12] as const;

export const MOIS_DE_L_ANNEE = [
  'janvier', 'février', 'mars', 'avril', 'mai', 'juin',
  'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre',
] as const;

/** Mois de départ de la période (1 à 12), lu sur `cycle_start_week_iso` ; janvier sans date. */
export function moisDeDepartPeriode(cycleStart: string | null | undefined): number {
  const mois = Number(String(cycleStart ?? '').slice(5, 7));
  return Number.isInteger(mois) && mois >= 1 && mois <= 12 ? mois : 1;
}

/**
 * Date de départ à enregistrer pour un mois choisi : le 1er de ce mois, sa
 * dernière occurrence (cette année, ou l'an dernier s'il n'est pas encore venu).
 * Le moteur compte les périodes depuis elle (`fin_de_periode_de_modulation`).
 * Une date déjà enregistrée pour ce même mois est gardée telle quelle : sinon un
 * enregistrement de la carte en janvier avancerait le départ d'un an, et décembre
 * régénéré ne serait plus une fin de période (relecture du 26/12/2026).
 */
export function dateDeDepartPeriode(
  mois: number,
  aujourdhui: Date = new Date(),
  dejaEnregistree?: string | null,
): string {
  const enregistree = /^(\d{4})-(\d{2})-\d{2}/.exec(dejaEnregistree ?? '');
  if (enregistree && Number(enregistree[2]) === mois) return (dejaEnregistree as string).slice(0, 10);
  const annee = mois <= aujourdhui.getMonth() + 1 ? aujourdhui.getFullYear() : aujourdhui.getFullYear() - 1;
  return `${annee}-${String(mois).padStart(2, '0')}-01`;
}

/** Les mois de paie (1 à 12) qui finissent une période, pour la phrase de l'écran. */
export function moisDeFinDePeriode(duree: number, moisDepart: number): number[] {
  const n = Math.min(Math.max(Math.trunc(duree) || 12, 1), 12);
  const fins: number[] = [];
  for (let rang = 0; rang < 12; rang += 1) {
    if ((rang + 1) % n === 0) fins.push(((moisDepart - 1 + rang) % 12) + 1);
  }
  return fins.sort((a, b) => a - b);
}
