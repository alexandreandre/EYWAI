/**
 * Le contrat en cours de la fiche : son état (la carte « Contrats » part de la décision
 * à prendre), et les règles de « Prolonger le CDD » et « Passer en CDI », dites pendant
 * la saisie. Mêmes règles et mêmes messages que le serveur
 * (backend/app/modules/employees/domain/contrat_en_cours.py), qui reste juge.
 *
 * Sources (service-public F38 et F40, 09/12/2026) : 2 renouvellements au plus, 18 mois
 * renouvellements compris dans le cas général, avenant avant le terme ; le salarié qui
 * continue après le terme sans renouvellement est en CDI (L1243-11).
 */
import type { Employee } from '@/features/employee-detail/types';

export const RENOUVELLEMENTS_MAX = 2;
export const DUREE_MAX_MOIS = 18;
/** Plafond par motif de recours DSN quand il diffère du cas général ; null : aucun. */
const PLAFOND_PAR_MOTIF: Record<string, number | null> = { '13': 24, '03': null, '06': null };
/** À partir de combien de jours avant la fin la carte pose la question. */
export const JOURS_AVANT_LA_QUESTION = 30;

const STATUTS_PARTIS = ['parti', 'sorti', 'inactif'];

export interface EvenementContrat {
  evenement: string;
  rang?: number;
  /** Déduit de l'ancienne DSN : renouvelé avant Martine, ou hors du bouton. */
  avant_martine?: boolean;
  date_avenant?: string | null;
  ancienne_fin?: string | null;
  nouvelle_fin?: string;
  date_effet?: string;
  ancien_type?: string | null;
}

type FicheContrat = Pick<Employee, 'contract_type' | 'hire_date' | 'contract_end_date'> & {
  employment_status?: string | null;
  date_debut_execution?: string | null;
  specificites_paie?: unknown;
  classification_conventionnelle?: unknown;
};

function objet(valeur: unknown): Record<string, unknown> {
  return valeur && typeof valeur === 'object' && !Array.isArray(valeur)
    ? (valeur as Record<string, unknown>)
    : {};
}

function jour(iso: string | null | undefined): string {
  return (iso ?? '').slice(0, 10);
}

/** AAAA-MM-JJ → Date locale à midi (pas de décalage de fuseau). */
function enDate(iso: string): Date {
  const [a, m, j] = iso.split('-').map(Number);
  return new Date(a, m - 1, j, 12);
}

function versIso(d: Date): string {
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export function jjmmaaaa(iso: string | null | undefined): string {
  const [annee, mois, j] = jour(iso).split('-');
  return annee && mois && j ? `${j}/${mois}/${annee}` : '';
}

export function lendemain(iso: string): string {
  const d = enDate(jour(iso));
  d.setDate(d.getDate() + 1);
  return versIso(d);
}

function ajouterMois(iso: string, n: number): string {
  const [a, m, j] = jour(iso).split('-').map(Number);
  const rang = a * 12 + (m - 1) + n;
  const annee = Math.floor(rang / 12);
  const mois = (rang % 12) + 1;
  const dernier = new Date(annee, mois, 0).getDate();
  return `${annee}-${String(mois).padStart(2, '0')}-${String(Math.min(j, dernier)).padStart(2, '0')}`;
}

function joursEntre(debutIso: string, finIso: string): number {
  return Math.round((enDate(finIso).getTime() - enDate(debutIso).getTime()) / 86_400_000);
}

export function estCdd(type: string | null | undefined): boolean {
  const t = (type ?? '').toLowerCase();
  return t.includes('cdd') && !t.includes('cdi');
}

export function debutDuContrat(fiche: FicheContrat): string {
  return jour(fiche.date_debut_execution) || jour(fiche.hire_date);
}

/** (mois, jours) du premier au dernier jour, celui-ci compris. */
export function dureeDuContrat(debutIso: string, finIso: string): { mois: number; jours: number } {
  const apres = lendemain(finIso);
  let mois = 0;
  while (ajouterMois(debutIso, mois + 1) <= apres) mois += 1;
  return { mois, jours: joursEntre(ajouterMois(debutIso, mois), apres) };
}

export function libelleDuree({ mois, jours }: { mois: number; jours: number }): string {
  const m = `${mois} mois`;
  if (!jours) return m;
  return `${m} et ${jours} jour${jours > 1 ? 's' : ''}`;
}

export function historiqueDuContrat(fiche: FicheContrat): EvenementContrat[] {
  const liste = objet(fiche.specificites_paie).historique_contrat;
  return Array.isArray(liste)
    ? liste.filter((e): e is EvenementContrat => !!e && typeof e === 'object' && 'evenement' in e)
    : [];
}

/** La fin du contrat déclarée par l'ancien logiciel (reprise DSN, JJMMAAAA ou ISO). */
function finDeLAncienneDsn(fiche: FicheContrat): string {
  const brut = String(objet(objet(fiche.specificites_paie).dsn_reprise).date_fin_contrat ?? '').trim();
  if (/^\d{8}$/.test(brut)) return `${brut.slice(4, 8)}-${brut.slice(2, 4)}-${brut.slice(0, 2)}`;
  return /^\d{4}-\d{2}-\d{2}/.test(brut) ? brut.slice(0, 10) : '';
}

/**
 * Le renouvellement fait avant Martine, ou hors du bouton « Prolonger » (09/12/2026) :
 * l'ancienne DSN déclarait une fin, la fiche du CDD en porte une plus tardive sans
 * renouvellement noté qui l'explique. Même règle que le serveur.
 */
export function renouvellementAvantMartine(fiche: FicheContrat): EvenementContrat | null {
  if (!estCdd(fiche.contract_type)) return null;
  const ancienne = finDeLAncienneDsn(fiche);
  const notes = historiqueDuContrat(fiche);
  const premiere = notes.length > 0 ? jour(notes[0].ancienne_fin) : jour(fiche.contract_end_date);
  const debut = debutDuContrat(fiche);
  if (!ancienne || !premiere || ancienne >= premiere) return null;
  if (debut && ancienne < debut) return null;
  return {
    evenement: 'renouvellement',
    rang: 1,
    avant_martine: true,
    date_avenant: null,
    ancienne_fin: ancienne,
    nouvelle_fin: premiere,
  };
}

/** Les événements du contrat, celui d'avant Martine compris, renouvellements numérotés. */
export function historiqueComplet(fiche: FicheContrat): EvenementContrat[] {
  const avant = renouvellementAvantMartine(fiche);
  let rang = 0;
  return [...(avant ? [avant] : []), ...historiqueDuContrat(fiche)].map((e) =>
    e.evenement === 'renouvellement' ? { ...e, rang: (rang += 1) } : e,
  );
}

export function nombreDeRenouvellements(fiche: FicheContrat): number {
  return historiqueComplet(fiche).filter((e) => e.evenement === 'renouvellement').length;
}

export function motifDeRecours(fiche: FicheContrat): string {
  const classification = objet(fiche.classification_conventionnelle);
  const reprise = objet(objet(fiche.specificites_paie).dsn_reprise);
  return String(classification.motif_recours || reprise.motif_recours || '').trim();
}

export function plafondEnMois(motif: string): number | null {
  return motif in PLAFOND_PAR_MOTIF ? PLAFOND_PAR_MOTIF[motif] : DUREE_MAX_MOIS;
}

export type GenreDuContrat = 'cdd' | 'cdi' | 'autre' | 'en_sortie' | 'parti';
export type AlerteDuContrat = 'aucune' | 'proche' | 'depassee';

export interface EtatDuContrat {
  genre: GenreDuContrat;
  fin: string | null;
  /** Jours jusqu'à la fin (négatif : dépassée) ; null sans fin. */
  jours: number | null;
  alerte: AlerteDuContrat;
}

export function etatDuContrat(fiche: FicheContrat, aujourdHui: string): EtatDuContrat {
  const fin = jour(fiche.contract_end_date) || null;
  const jours = fin ? joursEntre(aujourdHui, fin) : null;
  const statut = (fiche.employment_status ?? 'actif').toLowerCase();
  if (STATUTS_PARTIS.includes(statut)) return { genre: 'parti', fin, jours, alerte: 'aucune' };
  if (statut === 'en_sortie') return { genre: 'en_sortie', fin, jours, alerte: 'aucune' };
  const type = (fiche.contract_type ?? '').trim();
  if (type.toUpperCase() === 'CDI') return { genre: 'cdi', fin: null, jours: null, alerte: 'aucune' };
  if (!estCdd(type)) return { genre: 'autre', fin, jours, alerte: 'aucune' };
  let alerte: AlerteDuContrat = 'aucune';
  if (jours !== null && jours < 0) alerte = 'depassee';
  else if (jours !== null && jours <= JOURS_AVANT_LA_QUESTION) alerte = 'proche';
  return { genre: 'cdd', fin, jours, alerte };
}

export function libelleFinDans(jours: number): string {
  if (jours < 0) return 'Fin dépassée';
  if (jours === 0) return 'Fin aujourd’hui';
  return `Fin dans ${jours} jour${jours > 1 ? 's' : ''}`;
}

/** Le début du CDI : la date du passage noté, l'entrée sinon. */
export function debutDuCdi(fiche: FicheContrat): string {
  const passage = historiqueDuContrat(fiche).find((e) => e.evenement === 'passage_cdi');
  return jour(passage?.date_effet) || debutDuContrat(fiche);
}

export interface Recapitulatif {
  refus: string | null;
  avertissements: string[];
  rang: number;
  duree: { mois: number; jours: number } | null;
  plafond: number | null;
}

function sansGeste(fiche: FicheContrat): string | null {
  const statut = (fiche.employment_status ?? 'actif').toLowerCase();
  if (statut === 'en_sortie') {
    return 'Un départ est en cours : annulez-le dans Départs pour prolonger le contrat ou le passer en CDI.';
  }
  if (STATUTS_PARTIS.includes(statut)) {
    return 'Le salarié est parti : son prochain contrat se crée par « Nouveau contrat ».';
  }
  return null;
}

const VIDE: Omit<Recapitulatif, 'refus'> = { avertissements: [], rang: 0, duree: null, plafond: null };

export function recapProlongation(
  fiche: FicheContrat,
  nouvelleFin: string,
  dateAvenant: string,
): Recapitulatif {
  const refus = sansGeste(fiche);
  if (refus) return { ...VIDE, refus };
  if (!estCdd(fiche.contract_type)) {
    return { ...VIDE, refus: 'Seul un CDD se prolonge. Pour corriger le contrat, utilisez « Corriger ».' };
  }
  const fin = jour(fiche.contract_end_date);
  if (!fin) {
    return { ...VIDE, refus: 'Ce CDD est sans date de fin : un CDD sans terme précis ne se renouvelle pas.' };
  }
  if (!nouvelleFin) return { ...VIDE, refus: 'Indiquez la nouvelle date de fin.' };
  if (nouvelleFin <= fin) {
    return {
      ...VIDE,
      refus: `La nouvelle date de fin doit être après le ${jjmmaaaa(fin)}. Pour avancer la fin, utilisez « Corriger ».`,
    };
  }
  if (!dateAvenant) return { ...VIDE, refus: 'Indiquez la date de signature de l’avenant.' };
  const avertissements: string[] = [];
  const rang = nombreDeRenouvellements(fiche) + 1;
  if (rang > RENOUVELLEMENTS_MAX) {
    avertissements.push(
      `C'est le ${rang}e renouvellement : la loi en permet ${RENOUVELLEMENTS_MAX}, sauf convention ou accord de branche qui en prévoit davantage.`,
    );
  }
  const debut = debutDuContrat(fiche);
  const plafond = plafondEnMois(motifDeRecours(fiche));
  let duree: Recapitulatif['duree'] = null;
  if (debut) {
    duree = dureeDuContrat(debut, nouvelleFin);
    if (plafond !== null && (duree.mois > plafond || (duree.mois === plafond && duree.jours > 0))) {
      avertissements.push(
        `La durée totale dépasse ${plafond} mois, la durée maximale de ce CDD, renouvellements compris (sauf convention ou accord de branche).`,
      );
    }
  }
  if (dateAvenant > fin) {
    avertissements.push(
      `L'avenant est daté après la fin du CDD (${jjmmaaaa(fin)}) : ce n'est plus un renouvellement. Si le salarié a continué à travailler, la loi le considère en CDI depuis le ${jjmmaaaa(lendemain(fin))} (art. L1243-11) : utilisez plutôt « Passer en CDI ».`,
    );
  }
  return { refus: null, avertissements, rang, duree, plafond };
}

export function recapPassageCdi(fiche: FicheContrat, dateEffet: string): Recapitulatif {
  const refus = sansGeste(fiche);
  if (refus) return { ...VIDE, refus };
  const type = (fiche.contract_type ?? '').trim();
  if (type.toUpperCase() === 'CDI') return { ...VIDE, refus: 'Le contrat est déjà un CDI.' };
  if (!estCdd(type)) {
    return {
      ...VIDE,
      refus: 'Seul un CDD passe en CDI ici. Pour un autre contrat, préparez la sortie, puis « Nouveau contrat ».',
    };
  }
  if (!dateEffet) return { ...VIDE, refus: 'Indiquez la date de début du CDI.' };
  const debut = debutDuContrat(fiche);
  if (debut && dateEffet <= debut) {
    return { ...VIDE, refus: `Le CDI commence après le début du CDD (${jjmmaaaa(debut)}).` };
  }
  const avertissements: string[] = [];
  const fin = jour(fiche.contract_end_date);
  if (fin && dateEffet > lendemain(fin)) {
    avertissements.push(
      `Le CDD finissait le ${jjmmaaaa(fin)}. Si le salarié a continué à travailler, il est en CDI depuis le ${jjmmaaaa(lendemain(fin))} (art. L1243-11) : choisissez cette date. S'il y a eu une coupure, préparez la sortie, puis « Nouveau contrat ».`,
    );
  }
  return { refus: null, avertissements, rang: nombreDeRenouvellements(fiche), duree: null, plafond: null };
}

/** Les lignes de l'historique du contrat en cours : son début, puis chaque événement. */
export function lignesDeLHistorique(
  employee: FicheContrat,
): { date: string; texte: string; premiere: boolean }[] {
  const evenements = historiqueComplet(employee);
  if (evenements.length === 0) return [];
  const passage = evenements.find((e) => e.evenement === 'passage_cdi');
  const typeInitial = passage ? passage.ancien_type || 'CDD' : employee.contract_type;
  const finInitiale = evenements[0].ancienne_fin;
  const lignes = [
    {
      date: debutDuContrat(employee),
      texte: `Début du ${typeInitial || 'contrat'}${finInitiale ? `, fin prévue le ${jjmmaaaa(finInitiale)}` : ''}`,
      premiere: true,
    },
  ];
  for (const e of evenements) {
    if (e.evenement === 'renouvellement' && e.avant_martine) {
      lignes.push({
        date: '',
        texte: `Renouvellement ${e.rang ?? ''}, fait avant Martine : fin repoussée du ${jjmmaaaa(e.ancienne_fin)} au ${jjmmaaaa(e.nouvelle_fin)}`,
        premiere: false,
      });
    } else if (e.evenement === 'renouvellement') {
      lignes.push({
        date: jour(e.date_avenant),
        texte: `Renouvellement ${e.rang ?? ''} : fin repoussée au ${jjmmaaaa(e.nouvelle_fin)}`,
        premiere: false,
      });
    } else if (e.evenement === 'passage_cdi') {
      lignes.push({
        date: jour(e.date_effet),
        texte: 'Passage en CDI, sans interruption ni prime de précarité',
        premiere: false,
      });
    }
  }
  return lignes;
}
