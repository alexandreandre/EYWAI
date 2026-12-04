import type {
  CategoriePrevoyance,
  FormulePrevoyance,
  LigneFormulePrevoyance,
} from '@/api/prevoyanceFormules';

/** Une ligne telle que la fiche la porte (l'identifiant en plus). */
export type LignePrevoyanceFiche = LigneFormulePrevoyance & { id: string };

/** La base que le moteur prend quand une ligne n'en dit rien. */
const BASE_PAR_DEFAUT = 'brut_plafonne';

export function formulesPourLeStatut(formules: FormulePrevoyance[], cadre: boolean): FormulePrevoyance[] {
  return formules.filter(
    (f) => f.is_active && (f.statut_categoriel === 'tous' || (f.statut_categoriel === 'cadre') === cadre),
  );
}

/**
 * Un taux absent vaut 0, comme pour le moteur. Laissé vide, il devient un
 * nombre invalide et la fiche refuse de s'enregistrer (lignes reprises sans
 * forfait social : MAJI, Mont Blanc, Zone 404).
 */
export function avecTauxRenseignes<L extends Partial<LigneFormulePrevoyance>>(ligne: L): L {
  return {
    ...ligne,
    salarial: ligne.salarial ?? 0,
    patronal: ligne.patronal ?? 0,
    forfait_social: ligne.forfait_social ?? 0,
  };
}

/** Les lignes de la formule, copiées pour la fiche. */
export function lignesDeLaFormule(formule: FormulePrevoyance): LignePrevoyanceFiche[] {
  return formule.lignes.map((ligne, index) => ({
    ...avecTauxRenseignes(structuredClone(ligne)),
    id: `prevoyance_${index + 1}`,
  }));
}

function cle(ligne: Partial<LigneFormulePrevoyance>): string {
  const { id: _id, base, libelle, salarial, patronal, forfait_social, ...autres } = ligne as Record<string, unknown>;
  const taux = [salarial, patronal, forfait_social].map((v) => Math.round(Number(v ?? 0) * 1e8) / 1e8);
  const reste = Object.keys(autres)
    .sort()
    .map((k) => `${k}=${JSON.stringify(autres[k])}`);
  return JSON.stringify([String(libelle ?? '').trim(), ...taux, String(base || BASE_PAR_DEFAUT), reste]);
}

/** Les lignes de la fiche ne sont plus celles de la formule. */
export function lignesModifiees(lignes: Array<Partial<LigneFormulePrevoyance>> | undefined, formule: FormulePrevoyance): boolean {
  const a = (lignes ?? []).map(cle);
  const b = formule.lignes.map(cle);
  return a.length !== b.length || a.some((k, i) => k !== b[i]);
}

export function messageFichesAMettreAJour(nombre: number): string {
  return nombre === 1
    ? '1 fiche a encore les anciennes lignes de cette formule.'
    : `${nombre} fiches ont encore les anciennes lignes de cette formule.`;
}

export function messageFichesMisesAJour(nombre: number): string {
  if (nombre === 0) return 'Aucune fiche à mettre à jour.';
  return nombre === 1
    ? '1 fiche mise à jour : ses brouillons sont à recalculer.'
    : `${nombre} fiches mises à jour : leurs brouillons sont à recalculer.`;
}

export function libelleCategorie(categorie: CategoriePrevoyance): string {
  return { cadre: 'Cadres', non_cadre: 'Non-cadres', tous: 'Tous les salariés' }[categorie];
}

// --- Attribution d'office (04/12/2026) ------------------------------------------------------
// Même règle que le serveur (`prevoyance_formules/domain/rules.py`) : la formule de la
// catégorie du salarié est posée d'office, décochable ; une prévoyance décochée le reste.

/** Ce que la fiche porte de sa prévoyance, pour décider. */
export interface PrevoyanceDeLaFiche {
  adhesion?: boolean;
  formule_id?: string | null;
  lignes_specifiques?: unknown[] | null;
  attribuee_d_office?: boolean;
}

/** Les formules actives qui conviennent : celles de la catégorie, sinon celles « tous ». */
export function formulesDeLaCategorie(formules: FormulePrevoyance[], cadre: boolean): FormulePrevoyance[] {
  const actives = formulesPourLeStatut(formules, cadre);
  const exactes = actives.filter((f) => f.statut_categoriel !== 'tous');
  return exactes.length > 0 ? exactes : actives;
}

/** La seule formule de la catégorie, sinon celle marquée « par défaut » ; aucune sinon. */
export function formuleDOffice(formules: FormulePrevoyance[], cadre: boolean): FormulePrevoyance | null {
  const candidates = formulesDeLaCategorie(formules, cadre);
  if (candidates.length === 1) return candidates[0];
  const marquees = candidates.filter((f) => f.par_defaut);
  return marquees.length === 1 ? marquees[0] : null;
}

/**
 * La fiche attend-elle la formule d'office ? Oui si sa prévoyance n'est pas choisie
 * (cochée sans ligne), si elle porte une formule de l'autre catégorie, ou si Martine
 * l'avait attribuée d'office avec une autre formule. Non si elle est décochée.
 */
export function aAttribuerDOffice(
  prevoyance: PrevoyanceDeLaFiche | null | undefined,
  formules: FormulePrevoyance[],
  cadre: boolean,
): boolean {
  if (!prevoyance || prevoyance.adhesion === undefined) return true;
  if (!prevoyance.adhesion) return false;
  if (!prevoyance.lignes_specifiques?.length) return true;
  const formuleId = prevoyance.formule_id ?? '';
  if (!formuleId) return false;
  const actuelle = formules.find((f) => f.id === formuleId);
  if (actuelle && !formulesPourLeStatut([{ ...actuelle, is_active: true }], cadre).length) return true;
  const dOffice = formuleDOffice(formules, cadre);
  return Boolean(prevoyance.attribuee_d_office) && dOffice !== null && dOffice.id !== formuleId;
}

export function categorieEnClair(cadre: boolean): string {
  return cadre ? 'cadre' : 'non-cadre';
}

/** Sous la case : ce que Martine a fait, et le geste pour le défaire. */
export function messageAttribueeDOffice(cadre: boolean, formule: FormulePrevoyance): string {
  return `Prévoyance ${categorieEnClair(cadre)} attribuée d'office selon le statut (formule « ${formule.libelle} »). Décochez si le salarié n'en relève pas.`;
}

/** Case décochée alors que la société a une formule pour sa catégorie. */
export function messageSansPrevoyance(cadre: boolean, formule: FormulePrevoyance): string {
  return `Sans prévoyance : la société a la formule « ${formule.libelle} » pour les ${cadre ? 'cadres' : 'non-cadres'}. Le bulletin passera sans cotisation de prévoyance.`;
}

/** Plusieurs formules pour la catégorie, aucune marquée : rien n'est attribué d'office. */
export function messageFormuleAChoisir(cadre: boolean): string {
  return `Plusieurs formules ${categorieEnClair(cadre)}s dans la société, aucune n'est attribuée d'office : choisissez-la ci-dessous (ou marquez-en une « par défaut » dans Mon entreprise).`;
}

export type DecisionDOffice = { poser: FormulePrevoyance } | { retirer: true } | null;

/**
 * Ce que le formulaire fait de la prévoyance quand les formules arrivent (création) ou
 * quand le statut change : poser la formule d'office, retirer celle d'office de
 * l'ancienne catégorie, ou rien. En création, une prévoyance que personne n'a encore
 * décidée (marque absente) reçoit la formule même décochée par les valeurs de la société.
 */
export function decisionDOffice(
  actuelle: PrevoyanceDeLaFiche,
  formules: FormulePrevoyance[],
  cadre: boolean,
  { creation, premierPassage }: { creation: boolean; premierPassage: boolean },
): DecisionDOffice {
  const formule = formuleDOffice(formules, cadre);
  const jamaisDecidee = creation && premierPassage && actuelle.attribuee_d_office === undefined;
  const aRemplacer = jamaisDecidee || actuelle.attribuee_d_office === true || aAttribuerDOffice(actuelle, formules, cadre);
  if (formule) {
    const dejaPosee = actuelle.adhesion && actuelle.formule_id === formule.id && actuelle.attribuee_d_office;
    return aRemplacer && !dejaPosee ? { poser: formule } : null;
  }
  const posee = formules.find((f) => f.id === actuelle.formule_id);
  const horsCategorie = posee && formulesPourLeStatut([{ ...posee, is_active: true }], cadre).length === 0;
  return actuelle.attribuee_d_office && horsCategorie ? { retirer: true } : null;
}
