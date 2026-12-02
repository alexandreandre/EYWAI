/**
 * Import des DSN par le RH de la société (E4, 30/11/2026) et reprise des
 * cumuls du cabinet (E2).
 *
 * Le RH ou l'administrateur de la société dépose lui-même ses DSN, depuis son
 * espace. Le serveur résout chaque SIRET (ses sociétés, une société à créer, ou
 * un refus) ; l'écran, lui, n'a qu'à savoir qui voit l'entrée de menu et quoi
 * dire de la reprise des cumuls.
 */

import type {
  DsnImportAnnulationApercu,
  DsnImportBatchSummary,
  DsnImportCommitResponse,
} from '@/api/dsnImport';

/** L'écran d'import du RH. */
export const RH_DSN_IMPORT_URL = '/dsn-import';

/** Où s'affiche l'assistant : chez l'équipe Martine ou chez le RH. */
export type EspaceImportDsn = 'super_admin' | 'rh';

/** Les rôles d'une société qui importent ses DSN (comme le serveur). */
const ROLES_QUI_IMPORTENT = new Set(['admin', 'rh']);

/** Le compte peut-il déposer des DSN pour sa société active ? */
export function peutImporterDesDsn(opts: {
  role?: string | null;
  consultation?: boolean;
  platformAdmin?: boolean;
}): boolean {
  if (opts.platformAdmin) return true;
  if (opts.consultation) return false;
  return ROLES_QUI_IMPORTENT.has(String(opts.role ?? ''));
}

/**
 * Le bandeau rouge du tableau de bord (01/12/2026) : une société sans aucun
 * salarié commence par le dépôt de ses DSN. Seulement pour qui peut importer ;
 * jamais sur une société qui a des salariés (les clients déjà payés dans
 * Martine ne le voient pas).
 */
export function afficherBandeauDepotDsn(opts: {
  peutImporter: boolean;
  effectifActif?: number | null;
}): boolean {
  return opts.peutImporter && opts.effectifActif === 0;
}

/**
 * Après la validation, quand aucun salarié n'attend d'activation : les fiches
 * créées (déjà avec leur compte) ou reconnues. L'écran disait « aucun nouveau
 * salarié » après en avoir créé 12 (essai réel du 01/12).
 */
export function phraseDesSalariesImportes(crees: number | null | undefined): string {
  if (crees && crees > 0) {
    return `${crees} salarié${crees > 1 ? 's' : ''} créé${crees > 1 ? 's' : ''}, avec ${crees > 1 ? 'leur' : 'son'} compte salarié. Les cumuls et données des mois déposés sont repris.`;
  }
  return 'Aucun nouveau salarié : les fiches existantes ont été reconnues par NIR. Les cumuls et données du mois ont été mis à jour.';
}

/**
 * Après le dépôt d'un RH : ce que la DSN ne porte pas et qu'il faut saisir avant
 * la première paie dans Martine (relecture du 01/12). Sans effectif de l'année,
 * Martine compte les comptes de la société (salariés partis et RH compris) pour
 * les seuils de 11, 20 et 50 salariés.
 */
export const AVANT_LA_PREMIERE_PAIE: readonly string[] = [
  "L'effectif de l'année, communiqué par l'Urssaf, dans Paramètres de paie : sans lui, Martine compte les comptes de la société pour les seuils de 11, 20 et 50 salariés.",
  'Les soldes de congés de chaque salarié (onglet Congés de sa fiche) : la DSN ne les porte pas.',
  "Les taux d'impôt personnalisés du dernier compte rendu de la DGFiP : la DSN ne donne que le taux du dernier mois déclaré.",
  "Les salaires, durées du travail et anciennetés marqués « à vérifier » à l'aperçu (entrée en cours de mois, dirigeant déclaré sans durée, ancienneté invraisemblable), et les RIB pour le virement.",
  "La répartition de la mutuelle et de la prévoyance entre salarié et employeur : Martine la lit dans la DSN (part employeur déclarée pour le forfait social) ; quand la DSN ne permet pas de la dire, elle met à l'employeur la moitié de la formule de base et la moitié du taux, à vérifier sur le contrat de l'organisme.",
  "Le jour d'arrêté des variables (page de la société) : la DSN ne le donne pas, Martine prend le mois civil.",
  "Les primes et règles propres à la société (assiduité, paniers, heures mises en récupération) et les arrêts en cours après le dernier mois déposé : la DSN compte les primes du mois dans le brut sans les nommer, et déclare les paniers en frais au forfait sans leur règle.",
];

/** Après la validation d'un dépôt dans une société vierge : ce qu'elle est devenue. */
export function phraseDeLaSocieteRemplie(remplie: {
  avant?: string | null;
  apres?: string | null;
}): string {
  const avant = remplie.avant ? `« ${remplie.avant} »` : 'La société vierge';
  const apres = remplie.apres ? ` est devenue « ${remplie.apres} »` : ' est remplie';
  return `${avant}${apres} : convention collective, salariés et cumuls de la DSN.`;
}

/** Les groupes de menu, sans l'entrée d'import quand le compte n'y a pas droit. */
export function avecOuSansImportDsn<TItem extends { url: string }, TGroup extends { items: TItem[] }>(
  groups: TGroup[],
  autorise: boolean,
): TGroup[] {
  if (autorise) return groups;
  return groups.map((g) => ({ ...g, items: g.items.filter((i) => i.url !== RH_DSN_IMPORT_URL) }));
}

/** Ce que l'aperçu ou la validation dit de la reprise des cumuls, société par société. */
export type RepriseDesCumuls = {
  company_id?: string | null;
  etat: string;
  message: string;
  mois_de_bascule?: string;
  mois_manquants?: string[];
  salaries?: number;
  a_verifier?: Record<string, string[]>;
};

/** Les états où la reprise ne se fera pas, ou ne s'est pas faite, faute de données. */
const ETATS_A_CORRIGER = new Set([
  'partielle',
  'apercu_a_refaire',
  'echec',
  'doublons',
  'sans_fiche',
  'sans_societe',
]);

/** Ton d'une phrase : reprise faite, manque à corriger, ou simple information
 * (case non cochée, société déjà payée dans Martine…). */
export type TonDeLaReprise = 'fait' | 'a_corriger' | 'info';

/** Les phrases à montrer, dans l'ordre, sans doublon. */
export function phrasesDeLaReprise(valeur: unknown): { message: string; ton: TonDeLaReprise }[] {
  if (!Array.isArray(valeur)) return [];
  const vues = new Set<string>();
  const phrases: { message: string; ton: TonDeLaReprise }[] = [];
  for (const entree of valeur as RepriseDesCumuls[]) {
    const message = String(entree?.message ?? '').trim();
    if (!message || vues.has(message)) continue;
    vues.add(message);
    const etat = String(entree?.etat ?? '');
    const ton: TonDeLaReprise = ETATS_A_CORRIGER.has(etat) ? 'a_corriger' : etat === 'posee' ? 'fait' : 'info';
    phrases.push({ message, ton });
  }
  return phrases;
}

/** Les remarques « à vérifier » de la reprise posée, regroupées par phrase. */
export function remarquesDeLaReprise(valeur: unknown): { message: string; salaries: number }[] {
  if (!Array.isArray(valeur)) return [];
  const compte = new Map<string, number>();
  for (const entree of valeur as RepriseDesCumuls[]) {
    for (const remarques of Object.values(entree?.a_verifier ?? {})) {
      for (const remarque of remarques ?? []) {
        compte.set(remarque, (compte.get(remarque) ?? 0) + 1);
      }
    }
  }
  return [...compte.entries()].map(([message, salaries]) => ({ message, salaries }));
}

/** Au moins une société peut reprendre sa paie avec ces DSN (case proposée). */
export function repriseAPoser(valeur: unknown): boolean {
  return Array.isArray(valeur) && (valeur as RepriseDesCumuls[]).some((e) => e?.etat === 'a_poser');
}

/** Un établissement de l'aperçu, tel que l'assistant le connaît. */
type ElementEtablissement = {
  item_type: string;
  source_ref: string;
  mapped_payload?: Record<string, unknown>;
};

/**
 * « La nouvelle société X sera visible par : A, B » : une phrase par société que
 * la validation créera (SIRET inconnu), avec les comptes que le serveur lui
 * donnera (`summary.partage_des_societes_creees`, la liste même de la copie).
 * Le nom suit la correction faite à l'aperçu.
 */
export function phrasesDuPartage(
  summary: Record<string, unknown> | undefined,
  items: ElementEtablissement[],
  payloadEdits: Record<string, Record<string, string>> = {},
): string[] {
  const remplie = summary?.remplit_la_societe_active as { company_name?: string | null } | undefined;
  if (remplie) {
    const nom = remplie.company_name ? `« ${remplie.company_name} »` : 'la société active';
    return [
      `Ces DSN rempliront ${nom} : elle prendra le nom, le SIRET, l'adresse et la convention collective de la DSN, avec ses salariés. Aucune autre société ne sera créée.`,
    ];
  }
  const partage = summary?.partage_des_societes_creees as { comptes?: string[] } | undefined;
  const comptes = (partage?.comptes ?? []).filter(Boolean);
  if (!partage) return [];
  const resolus = (summary?.sirets_resolus ?? {}) as Record<string, string | null>;
  const phrases: string[] = [];
  // Plusieurs établissements déposés depuis une société vide : elle n'est pas
  // remplie, et l'écran le dit avant la validation (relecture du 01/12).
  const vide = summary?.societe_vierge_non_remplie as
    | { company_name?: string | null; etablissements?: number }
    | undefined;
  if (vide) {
    const nom = vide.company_name ? `« ${vide.company_name} »` : 'La société active';
    phrases.push(
      `${nom} reste vide : ces DSN portent ${vide.etablissements ?? 'plusieurs'} établissements, et chacun devient une société à part, à choisir ensuite dans le sélecteur de société en haut de l'écran.`,
    );
  }
  for (const it of items) {
    if (it.item_type !== 'establishment') continue;
    const payload = it.mapped_payload ?? {};
    const siret = String(payloadEdits[it.source_ref]?.siret ?? payload.siret ?? '');
    if (!siret || !(siret in resolus) || resolus[siret]) continue;
    const nom = String(
      payloadEdits[it.source_ref]?.company_name ?? payload.company_name ?? payload.raison_sociale ?? siret,
    );
    phrases.push(
      comptes.length > 0
        ? `La nouvelle société ${nom} sera visible par : ${comptes.join(', ')}.`
        : `La nouvelle société ${nom} ne sera visible par personne d'autre que l'équipe Martine.`,
    );
  }
  return phrases;
}

/** Le rapport de validation relu du lot (summary.commit_report), compteurs compris. */
export function commitReportFromSummary(summary: Record<string, unknown>): DsnImportCommitResponse | null {
  const report = summary?.commit_report as DsnImportCommitResponse | undefined;
  if (!report) return null;
  return {
    stats: report.stats ?? {},
    errors: report.errors ?? [],
    error_messages: report.error_messages ?? [],
    group_id: report.group_id ?? null,
    companies: report.companies ?? {},
    imported_employees: report.imported_employees ?? [],
    workforce_reconciliation: (report as DsnImportCommitResponse).workforce_reconciliation,
    orphan_removal: (report as DsnImportCommitResponse).orphan_removal,
    reprise_des_cumuls: (report as DsnImportCommitResponse).reprise_des_cumuls,
    societe_remplie: (report as DsnImportCommitResponse).societe_remplie ?? null,
    // Sans eux, l'écran de fin disait « Aucun nouveau salarié » après en avoir
    // créé 12 (essai réel du 01/12) : le rapport relu du lot les perdait ici.
    dsn_import_stats: (report as DsnImportCommitResponse).dsn_import_stats,
  };
}

// --- « Annuler ce dépôt » (V2, 02/12/2026) -----------------------------------------

/** L'annulation notée dans le résumé du lot : en cours, interrompue ou faite. */
export type AnnulationDuLot = {
  etat?: 'en_cours' | 'interrompue' | 'faite' | string;
  le?: string | null;
  message?: string | null;
  bilan?: { message?: string | null; salaries_retires?: number } | null;
};

export function annulationDuLot(summary: Record<string, unknown> | undefined): AnnulationDuLot | null {
  const annulation = summary?.annulation;
  return annulation && typeof annulation === 'object' ? (annulation as AnnulationDuLot) : null;
}

/** Le lot a été annulé (il passe « en échec » côté serveur, l'écran dit « Annulé »). */
export function lotAnnule(batch: Pick<DsnImportBatchSummary, 'summary'>): boolean {
  return annulationDuLot(batch.summary)?.etat === 'faite';
}

function normaliser(texte: string | null | undefined): string {
  return String(texte ?? '')
    .normalize('NFKC')
    .replace(/[’‘]/g, "'")
    .split(/\s+/)
    .filter(Boolean)
    .join(' ')
    .toLocaleLowerCase('fr');
}

/** Le nom tapé est-il celui de la société ? (casse, espaces et apostrophes libres, comme le serveur) */
export function confirmationValide(tapee: string, nom: string | null | undefined): boolean {
  const attendu = normaliser(nom);
  return attendu.length > 0 && normaliser(tapee) === attendu;
}

const MOIS = [
  'janvier', 'février', 'mars', 'avril', 'mai', 'juin',
  'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre',
];

function moisEnClair(periode: string | null | undefined): string {
  const [annee, mois] = String(periode ?? '').split('-');
  const m = parseInt(mois, 10);
  return annee && m >= 1 && m <= 12 ? `${MOIS[m - 1]} ${annee}` : String(periode ?? '');
}

function pluriel(n: number, singulier: string, plurielForme: string): string {
  return `${n} ${n > 1 ? plurielForme : singulier}`;
}

/** « a, b et c ». */
function enClair(elements: string[]): string {
  const liste = elements.filter(Boolean);
  if (liste.length <= 1) return liste.join('');
  return `${liste.slice(0, -1).join(', ')} et ${liste[liste.length - 1]}`;
}

/** Ce que l'annulation retirera, une phrase par point, avant de confirmer. */
export function phrasesDeLApercu(apercu: DsnImportAnnulationApercu): string[] {
  const phrases = [
    `${pluriel(apercu.salaries, 'salarié retiré', 'salariés retirés')}, avec ${apercu.salaries > 1 ? 'leurs' : 'ses'} absences, sorties, cumuls et soldes d'ouverture.`,
    `${pluriel(apercu.comptes, 'compte salarié supprimé', 'comptes salariés supprimés')} : ceux des salariés de ce dépôt, à l'adresse technique de l'import.`,
  ];
  const brouillons = apercu.brouillons ?? 0;
  if (brouillons > 0) {
    // Décision du 02/12 au soir : un brouillon ne bloque plus, il part avec son salarié.
    phrases.push(
      brouillons > 1
        ? `${brouillons} bulletins en brouillon seront supprimés (ceux des salariés de ce dépôt).`
        : "1 bulletin en brouillon sera supprimé (celui d'un salarié de ce dépôt).",
    );
  }
  if (apercu.bascule) {
    phrases.push(`La reprise de la paie posée à fin ${moisEnClair(apercu.bascule)} est retirée.`);
  }
  if ((apercu.donnees_dsn ?? []).length > 0) {
    phrases.push(`Les données de la DSN au niveau de la société : ${enClair(apercu.donnees_dsn)}.`);
  }
  if ((apercu.crees_apres ?? []).length > 0) {
    // Décision du 02/12 : la société revient à son état d'avant le dépôt, réglages
    // créés après compris ; l'écran le dit avant la confirmation.
    phrases.push(`Seront aussi retirés, créés après le dépôt : ${enClair(apercu.crees_apres)}.`);
  }
  if ((apercu.journaux ?? 0) > 0) {
    phrases.push(
      `${pluriel(apercu.journaux, 'ligne de journal', 'lignes de journaux')} (historiques, rappels) ${apercu.journaux > 1 ? 'sont retirées' : 'est retirée'} aussi.`,
    );
  }
  if ((apercu.reglages_gardes ?? 0) > 0) {
    phrases.push(
      `${pluriel(apercu.reglages_gardes, 'réglage de la société changé', 'réglages de la société changés')} après le dépôt ${apercu.reglages_gardes > 1 ? 'restent tels quels' : 'reste tel quel'}.`,
    );
  }
  if ((apercu.comptes_gardes_ailleurs ?? 0) > 0) {
    phrases.push(
      `${pluriel(apercu.comptes_gardes_ailleurs, 'compte du dépôt gardé', 'comptes du dépôt gardés')} : ${apercu.comptes_gardes_ailleurs > 1 ? 'ils ont' : 'il a'} un accès à une autre société (seul l'accès à celle-ci est retiré).`,
    );
  }
  const avant = apercu.nom_avant ? `« ${apercu.nom_avant} »` : 'son état d’avant';
  const actuel = apercu.nom_actuel ? `« ${apercu.nom_actuel} »` : 'La société';
  phrases.push(
    `${actuel} redevient ${avant} : nom, SIRET, adresse, code NAF, convention collective et réglages de la DSN d'avant le dépôt.`,
  );
  if (apercu.acces_gardes > 0) {
    phrases.push(
      `Les accès des autres comptes (${apercu.acces_gardes}, RH et expert-comptable) sont gardés.`,
    );
  }
  if (apercu.equipes_gardees > 0) {
    phrases.push(
      `${pluriel(apercu.equipes_gardees, 'équipe gardée', 'équipes gardées')} : ${apercu.equipes_gardees > 1 ? 'elles portent' : 'elle porte'} les droits d'autres comptes.`,
    );
  }
  if ((apercu.laissees ?? []).length > 0) {
    phrases.push(`Gardé tel qu'avant le dépôt : ${enClair(apercu.laissees)}.`);
  }
  return phrases;
}

/** Dans l'historique, sous « Annulé » : quand, et ce qui a été retiré. */
export function phraseDuLotAnnule(summary: Record<string, unknown> | undefined): string | null {
  const annulation = annulationDuLot(summary);
  if (annulation?.etat !== 'faite') return null;
  const quand = annulation.le
    ? new Date(annulation.le).toLocaleString('fr-FR', { dateStyle: 'short', timeStyle: 'short' })
    : null;
  const retires = annulation.bilan?.salaries_retires;
  return [
    quand ? `Annulé le ${quand}` : 'Annulé',
    typeof retires === 'number' ? `${pluriel(retires, 'salarié retiré', 'salariés retirés')}` : null,
  ]
    .filter(Boolean)
    .join(' : ');
}


