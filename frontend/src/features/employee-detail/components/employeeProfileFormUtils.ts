import { brutAvantRepriseSaisi, brutAvantRepriseUtile } from './brutAvantReprise';
import { joursDuForfaitSaisis } from './forfaitReduit';
import { retraiteProgressiveDuFormulaire, retraiteProgressivePourEnvoi } from './retraiteProgressive';
import { titresPourEnvoi } from '@/lib/titresRestaurant';
import { nettoyerNir, nirAvecCle } from '@/lib/nir';
import {
  GROUPE_NON_PRECISE,
  classificationDuNiveauMetallurgie,
  cleClassification,
  estClassificationVide,
  type Classification as ClassificationComplete,
} from '@/features/employees/utils/classificationConventionnelle';
import type { UpdateEmployeePayload } from '@/api/employees';
import type { Employee } from '@/features/employee-detail/types';
import type { EmployeeProfileEditFormValues } from '@/features/employee-detail/components/employeeProfileEditSchema';
import {
  isApprentissageContract,
  isCddContract,
  needsContractEndDate,
  porteUneDateDeFin,
  normalizeContractType,
} from '@/constants/contracts';
import { isEmployeeCadre } from '@/lib/mutuelleUtils';
import {
  dispenseVersFiche,
  dispenseVersFormulaire,
} from '@/features/employee-detail/components/dispenseMutuelle';
import { avecTauxRenseignes } from '@/features/employees/utils/formulesPrevoyance';
import { champsQuiBloquentLeBulletin } from '@/features/payroll/utils/employmentPeriod';

export function normalizeNir(value: string | null | undefined): string {
  return nettoyerNir(value).slice(0, 15);
}

export function readSalaryValue(employee: Employee): number | undefined {
  const raw = employee.salaire_de_base;
  if (!raw || typeof raw !== 'object') return undefined;
  const valeur = (raw as { valeur?: number; montant?: number }).valeur;
  const montant = (raw as { valeur?: number; montant?: number }).montant;
  const n = valeur ?? montant;
  return typeof n === 'number' && n > 0 ? n : undefined;
}

/** La durée ou le temps partiel change par rapport à la fiche enregistrée. */
type TempsDeTravail = {
  duree_hebdomadaire?: unknown;
  is_temps_partiel?: unknown;
  is_forfait_jour?: unknown;
  specificites_paie?: { forfait_annual_days?: unknown };
};

/** La durée, le temps partiel, le forfait jours ou son nombre de jours : ce que la DSN déclare. */
export function tempsDeTravailDifferent(apres: TempsDeTravail, avant: TempsDeTravail): boolean {
  const jours = (t: TempsDeTravail) =>
    t.is_forfait_jour ? joursDuForfaitSaisis(String(t.specificites_paie?.forfait_annual_days ?? '')) : null;
  return (
    Math.abs(Number(apres.duree_hebdomadaire) - Number(avant.duree_hebdomadaire)) > 1e-9 ||
    Boolean(apres.is_temps_partiel) !== Boolean(avant.is_temps_partiel) ||
    Boolean(apres.is_forfait_jour) !== Boolean(avant.is_forfait_jour) ||
    !Object.is(jours(apres), jours(avant))
  );
}

export function tempsDeTravailChange(values: EmployeeProfileEditFormValues, employee: Employee): boolean {
  return tempsDeTravailDifferent(values, buildDefaultValues(employee));
}

export function readWeeklyHours(employee: Employee): number {
  const raw = employee.duree_hebdomadaire ?? employee.weekly_hours;
  if (typeof raw === 'number' && raw > 0) return raw;
  if (typeof raw === 'string') {
    const n = Number.parseFloat(raw);
    if (Number.isFinite(n) && n > 0) return n;
  }
  return 35;
}

function cleanEmployeeStatut(statut: string | null | undefined): string {
  if (isEmployeeCadre(statut)) return 'Cadre';
  const compact = (statut ?? '').trim().toLowerCase().replace(/\s+/g, '').replace(/-/g, '');
  if (compact.includes('noncadre')) return 'Non-Cadre';
  return statut ?? 'Non-Cadre';
}

export function isProfileIncomplete(employee: Employee): boolean {
  if (employee.profile_complete === false) return true;
  return (employee.missing_payroll_fields?.length ?? 0) > 0;
}

/**
 * Titre et phrase du bandeau d'une fiche à compléter. Un RIB seul manquant
 * n'arrête plus le bulletin (01/12/2026) : le bandeau ne dit plus que la paie
 * est bloquée — sur chaque salarié repris d'une DSN, il l'aurait dit à tort.
 */
export function texteDuBandeauFicheACompleter(
  manquants: readonly string[] | null | undefined,
  nomComplet: string,
): { titre: string; phrase: string } {
  if ((manquants?.length ?? 0) > 0 && champsQuiBloquentLeBulletin(manquants).length === 0) {
    return {
      titre: 'RIB à compléter',
      phrase: `Le bulletin de ${nomComplet} se calcule ; le virement de son salaire attend le RIB.`,
    };
  }
  return {
    titre: 'Fiche à compléter — onboarding en cours',
    phrase: `La fiche de ${nomComplet} a été créée avec le minimum. Sa paie ne peut pas être générée tant que ces informations manquent.`,
  };
}

/** Aucune formule mutuelle catalogue (ni lignes legacy) sur la fiche. */
export function isMutuelleMissing(employee: Employee): boolean {
  const mutuelle = employee.specificites_paie?.mutuelle;
  if (!mutuelle || typeof mutuelle !== 'object') return true;
  const ids = mutuelle.mutuelle_type_ids;
  if (Array.isArray(ids) && ids.length > 0) return false;
  const lignes = mutuelle.lignes_specifiques;
  if (Array.isArray(lignes) && lignes.length > 0) return false;
  return true;
}

export function isCddOrStage(contractType: string | null | undefined): boolean {
  return needsContractEndDate(contractType);
}

function texte(valeur: unknown): string {
  return typeof valeur === 'string' ? valeur : '';
}

function lireRepriseDsn(valeur: unknown): Record<string, unknown> {
  return valeur && typeof valeur === 'object' && !Array.isArray(valeur)
    ? (valeur as Record<string, unknown>)
    : {};
}

type Classification = Record<string, unknown> | null | undefined;

function classificationDe(employee: Employee): Classification {
  return (employee as Employee & { classification_conventionnelle?: Classification })
    .classification_conventionnelle;
}

function lirePcs(employee: Employee): string {
  return texte(classificationDe(employee)?.pcs);
}

/** La date du cabinet (JJMMAAAA) ou de l'écran (AAAA-MM-JJ), au format de l'écran. */
function dateIsoDeLaReprise(valeur: unknown): string {
  const brut = texte(valeur).trim();
  if (/^\d{8}$/.test(brut)) return `${brut.slice(4, 8)}-${brut.slice(2, 4)}-${brut.slice(0, 2)}`;
  return brut.slice(0, 10);
}

/**
 * La fin prévue que montre le champ d'un apprenti, la même que déclare la DSN : celle
 * du contrat ; à défaut celle reprise du cabinet, sauf si elle précède le début du
 * contrat (c'est alors celle d'un contrat d'avant).
 */
function finPrevueAffichee(employee: Employee): string {
  const duContrat = employee.contract_end_date?.slice(0, 10);
  if (duContrat) return duContrat;
  const reprise = lireRepriseDsn(employee.specificites_paie?.dsn_reprise);
  const fin = dateIsoDeLaReprise(reprise.date_fin_contrat);
  const debuts = [employee.hire_date, texte(reprise.date_debut_contrat)].map((d) => d?.slice(0, 10) ?? '');
  return debuts.every((debut) => fin >= debut) ? fin : '';
}

/**
 * La reprise DSN enregistrée part de celle de la fiche (type et identifiant du
 * taux PAS, SMIC retenu… posés par le chargeur) : seuls les champs affichés
 * pour ce contrat s'y écrivent — le motif pour un CDD, le diplôme préparé et la
 * date de fin prévue pour un apprenti. Un champ vidé part à null (le serveur
 * fusionne, une clé omise resterait). Rien à dire : pas de clé `dsn_reprise`
 * ajoutée. Une date que la saisie n'a pas changée (`finAffichee`) ne s'écrit pas :
 * celle du cabinet reste à son format, celle du contrat ne s'y recopie pas.
 */
export function fusionnerRepriseDsn(
  origine: unknown,
  saisie: EmployeeProfileEditFormValues['specificites_paie']['dsn_reprise'],
  contractType: string,
  finAffichee = dateIsoDeLaReprise(lireRepriseDsn(origine).date_fin_contrat),
): Record<string, unknown> | undefined {
  const avant = lireRepriseDsn(origine);
  const fusion: Record<string, unknown> = { ...avant };
  const ecrire = (cle: 'motif_recours' | 'niveau_diplome_prepare' | 'date_fin_contrat') => {
    const valeur = (saisie[cle] ?? '').trim();
    if (cle === 'date_fin_contrat' && valeur === finAffichee) return;
    if (valeur) fusion[cle] = valeur;
    else if (avant[cle] != null && avant[cle] !== '') fusion[cle] = null;
  };
  if (isCddContract(contractType)) ecrire('motif_recours');
  if (isApprentissageContract(contractType)) {
    ecrire('niveau_diplome_prepare');
    ecrire('date_fin_contrat');
  }
  return Object.keys(fusion).length > 0 || origine != null ? fusion : undefined;
}

/**
 * Le code PCS-ESE se range dans la classification, sans rien en perdre ; il
 * n'est écrit que s'il a changé.
 */
function avecPcs(
  classification: Record<string, unknown> | undefined,
  employee: Employee,
  saisie: string,
): Record<string, unknown> | undefined {
  const pcs = saisie.trim();
  if (pcs === lirePcs(employee)) return classification;
  return { ...(classification ?? classificationDe(employee) ?? {}), pcs: pcs || null };
}

export function buildDefaultValues(employee: Employee): EmployeeProfileEditFormValues {
  const adresse = employee.adresse ?? {};
  const spec = employee.specificites_paie ?? {};
  const extended = employee as Employee & {
    date_debut_execution?: string | null;
    date_conclusion_contrat?: string | null;
  };
  const mutuelle = spec.mutuelle as { mutuelle_type_ids?: string[]; dispense?: unknown } | undefined;
  const prevoyance = spec.prevoyance as {
    adhesion?: boolean;
    formule_id?: string | null;
    attribuee_d_office?: boolean;
    lignes_specifiques?: EmployeeProfileEditFormValues['specificites_paie']['prevoyance']['lignes_specifiques'];
  } | undefined;
  const transport = spec.transport as {
    abonnement_mensuel_total?: number;
    indemnite_mensuelle_nette?: number;
    indemnite_date_effet?: string | null;
  } | undefined;
  const deplacementAstreinte = spec.deplacement_astreinte as {
    enabled?: boolean;
    distance_km_one_way?: number;
    vehicle_cv?: number;
    vehicle_type?: 'voitures' | 'motocyclettes' | 'cyclomoteurs';
  } | undefined;
  const tr = spec.titres_restaurant as
    | { beneficie?: boolean; nombre_par_mois?: number; valeur_faciale?: number; part_patronale?: number }
    | undefined;
  const reprise = lireRepriseDsn(spec.dsn_reprise);

  return {
    first_name: employee.first_name ?? '',
    last_name: employee.last_name ?? '',
    nom_usage: employee.nom_usage ?? '',
    email: employee.email ?? '',
    phone_number: employee.phone_number ?? '',
    salary_payment_method:
      (employee.salary_payment_method as 'virement' | 'cheque' | 'especes' | undefined) ??
      'virement',
    nir: normalizeNir(employee.nir),
    date_naissance: employee.date_naissance?.slice(0, 10) ?? '',
    lieu_naissance: employee.lieu_naissance ?? '',
    nationalite: employee.nationalite ?? 'Française',
    adresse: {
      rue: adresse.rue ?? adresse.voie ?? '',
      code_postal: adresse.code_postal ?? '',
      ville: adresse.ville ?? '',
    },
    coordonnees_bancaires: {
      iban: employee.coordonnees_bancaires?.iban ?? '',
      bic: employee.coordonnees_bancaires?.bic ?? '',
    },
    hire_date: employee.hire_date?.slice(0, 10) ?? '',
    seniority_reference_date: employee.seniority_reference_date?.slice(0, 10) ?? '',
    job_title: employee.job_title ?? employee.poste ?? '',
    contract_type: normalizeContractType(employee.contract_type),
    statut: cleanEmployeeStatut(employee.statut),
    is_forfait_jour: Boolean(employee.is_forfait_jour) || /forfait jour/i.test(employee.statut ?? ''),
    is_temps_partiel: Boolean((employee as Employee & { is_temps_partiel?: boolean }).is_temps_partiel),
    duree_hebdomadaire: readWeeklyHours(employee),
    temps_travail_a_partir_du: '',
    contract_end_date: employee.contract_end_date?.slice(0, 10) ?? '',
    date_debut_execution: extended.date_debut_execution?.slice(0, 10) ?? '',
    date_conclusion_contrat: extended.date_conclusion_contrat?.slice(0, 10) ?? '',
    salaire_de_base: {
      valeur: readSalaryValue(employee) ?? ('' as unknown as number),
    },
    collective_agreement_id: employee.collective_agreement_id ?? null,
    classification_conventionnelle: classificationDeDepart(employee),
    code_pcs: lirePcs(employee),
    team_id: employee.team_id ?? '',
    specificites_paie: {
      transport: {
        abonnement_mensuel_total: transport?.abonnement_mensuel_total ?? 0,
        indemnite_mensuelle_nette: transport?.indemnite_mensuelle_nette ?? 0,
        indemnite_date_effet: transport?.indemnite_date_effet?.slice(0, 10) ?? null,
      },
      titres_restaurant: {
        beneficie: tr?.beneficie ?? true,
        nombre_par_mois: tr?.nombre_par_mois ?? 0,
        valeur_faciale: tr?.valeur_faciale ?? 0,
        part_patronale: tr?.part_patronale ?? 0,
      },
      mutuelle: {
        mutuelle_type_ids: mutuelle?.mutuelle_type_ids ?? [],
        dispense: dispenseVersFormulaire(mutuelle?.dispense),
      },
      prevoyance: {
        adhesion: prevoyance?.adhesion ?? false,
        formule_id: prevoyance?.formule_id ?? null,
        attribuee_d_office: Boolean(prevoyance?.attribuee_d_office),
        // Un montant absent de la fiche vaut 0 : laissé vide, il devenait un
        // nombre invalide sur un champ que le formulaire n'affiche pas, et
        // l'enregistrement échouait sans un mot (7 fiches sur 8 d'une société).
        lignes_specifiques: (prevoyance?.lignes_specifiques ?? []).map(avecTauxRenseignes),
      },
      dsn_reprise: {
        motif_recours: texte(reprise.motif_recours),
        niveau_diplome_prepare: texte(reprise.niveau_diplome_prepare),
        date_fin_contrat: finPrevueAffichee(employee),
      },
      maintien_regime_apprenti: Boolean(spec.maintien_regime_apprenti),
      personnel_rd_eligible_jei: Boolean(spec.personnel_rd_eligible_jei),
      salaire_hors_hs_structurelles: Boolean(spec.salaire_hors_hs_structurelles),
      forfait_annual_days:
        spec.forfait_annual_days === null || spec.forfait_annual_days === undefined
          ? ''
          : String(spec.forfait_annual_days),
      brut_contrat_avant_reprise: String(spec.brut_contrat_avant_reprise ?? '').replace('.', ','),
      retraite_progressive: retraiteProgressiveDuFormulaire(spec.retraite_progressive),
      deplacement_astreinte: {
        enabled: Boolean(deplacementAstreinte?.enabled),
        distance_km_one_way: deplacementAstreinte?.distance_km_one_way ?? undefined,
        vehicle_cv: deplacementAstreinte?.vehicle_cv ?? undefined,
        vehicle_type: deplacementAstreinte?.vehicle_type ?? 'voitures',
      },
    },
    is_subject_to_residence_permit: Boolean(employee.is_subject_to_residence_permit),
    residence_permit_expiry_date: employee.residence_permit_expiry_date?.slice(0, 10) ?? '',
    residence_permit_type: employee.residence_permit_type ?? '',
    residence_permit_number: employee.residence_permit_number ?? '',
  };
}

type ClassificationDuFormulaire = { groupe_emploi: string; classe_emploi?: number; coefficient?: number };

/** Coefficient de la fiche : le sien, sinon le niveau repris de la DSN (S21.G00.40.041). */
function coefficientDeLaFiche(employee: Employee): number | null {
  const classification = classificationDe(employee);
  for (const cle of ['coefficient', 'niveau_dsn']) {
    const valeur = Number(classification?.[cle]);
    if (Number.isInteger(valeur) && valeur > 0) return valeur;
  }
  return null;
}

/**
 * Classification de départ du formulaire. Une fiche reprise de la DSN ne porte son
 * coefficient qu'en `niveau_dsn`, sans groupe ni classe : on part de ce coefficient, en
 * « Non précisé » / classe 0 comme la grille de la plasturgie (27/10/2026). Dans la
 * métallurgie, le niveau donne la classe (« 8 D », « Groupe,D,Classe,8, ») : on part de
 * « Groupe D - Classe 8 », que la fiche montrait vide (03/12/2026). Une fiche sans
 * classification part de rien : la liste dit « Choisir une classification », plus de
 * « C » / 6 / 240 affiché d'office (03/11/2026). Ces valeurs ne sont écrites que si la
 * gestionnaire les change (`fusionnerClassification`).
 */
function classificationDeDepart(employee: Employee): ClassificationDuFormulaire {
  const classification = classificationDe(employee) as Partial<ClassificationDuFormulaire> | null | undefined;
  const metallurgie = classificationDuNiveauMetallurgie(classificationDe(employee));
  if (metallurgie && classification?.coefficient == null) {
    return {
      groupe_emploi: classification?.groupe_emploi || metallurgie.groupe_emploi,
      classe_emploi: classification?.classe_emploi ?? metallurgie.classe_emploi,
      coefficient: undefined,
    };
  }
  const coefficient = coefficientDeLaFiche(employee);
  const reprise = coefficient !== null;
  return {
    groupe_emploi: classification?.groupe_emploi ?? (reprise ? GROUPE_NON_PRECISE : ''),
    classe_emploi: classification?.classe_emploi ?? (reprise ? 0 : undefined),
    coefficient: classification?.coefficient ?? coefficient ?? undefined,
  };
}

/**
 * Les classifications proposées : la grille de la convention, plus celle de la fiche
 * quand la grille ne la connaît pas (grille de la plasturgie limitée à 700-720, fiches
 * Comitech à 730-910 ; classe de la métallurgie lue dans le niveau de la DSN). Sans
 * cela, la liste restait vide sur une fiche juste.
 */
export function optionsDeClassification<T extends ClassificationComplete>(
  grille: T[],
  employee: Employee,
): ClassificationComplete[] {
  const depart = classificationDeDepart(employee);
  if (estClassificationVide(depart)) return grille;
  const option: ClassificationComplete = {
    groupe_emploi: depart.groupe_emploi || GROUPE_NON_PRECISE,
    classe_emploi: depart.classe_emploi ?? 0,
    ...(depart.coefficient !== undefined ? { coefficient: depart.coefficient } : {}),
  };
  return grille.some((c) => cleClassification(c) === cleClassification(option)) ? grille : [...grille, option];
}

/**
 * La classification enregistrée part de celle de la fiche : les champs venus de la
 * DSN (statut catégoriel, qui décide de l'APEC ; numéro de contrat ; taux AT…)
 * restent. Un groupe, une classe ou un coefficient n'y sont écrits que s'ils y
 * étaient déjà ou si la gestionnaire les a changés : les valeurs par défaut du
 * formulaire (« C », 6, 240) ne deviennent plus une classification inventée.
 * Constaté le 29/09/2026 : deux fiches Colorplast réduites à
 * { coefficient, classe_emploi, groupe_emploi } après un simple enregistrement.
 */
export function fusionnerClassification<T extends Record<string, unknown>>(
  origine: Record<string, unknown> | null | undefined,
  saisie: T,
  defauts: T,
): Record<string, unknown> {
  const fusion: Record<string, unknown> = { ...(origine ?? {}) };
  for (const [cle, valeur] of Object.entries(saisie)) {
    const dejaLa = origine != null && origine[cle] !== undefined && origine[cle] !== null;
    if (dejaLa || valeur !== defauts[cle]) {
      fusion[cle] = valeur;
    }
  }
  return fusion;
}

/**
 * Jours du forfait réduit envoyés : le nombre saisi ; null pour effacer celui
 * de la fiche (case vidée, salarié sorti du forfait jours) ; sinon rien, pour
 * qu'une fiche sans forfait réduit garde son empreinte (« À recalculer »).
 * La fiche se fusionne côté serveur : une clé omise garde sa valeur.
 */
function forfaitReduitPourEnvoi(
  values: EmployeeProfileEditFormValues,
  existant: unknown,
): number | null | undefined {
  const jours = values.is_forfait_jour
    ? joursDuForfaitSaisis(values.specificites_paie.forfait_annual_days)
    : null;
  if (jours !== null && !Number.isNaN(jours)) return jours;
  return existant === null || existant === undefined || existant === '' ? undefined : null;
}

/** Même règle que le forfait réduit : le montant, null pour l'effacer, sinon rien. */
function brutAvantReprisePourEnvoi(
  values: EmployeeProfileEditFormValues,
  existant: unknown,
): number | null | undefined {
  const montant = brutAvantRepriseUtile(values.contract_type, values.hire_date, values.contract_end_date)
    ? brutAvantRepriseSaisi(values.specificites_paie.brut_contrat_avant_reprise)
    : null;
  if (montant !== null && !Number.isNaN(montant)) return montant;
  return existant === null || existant === undefined || existant === '' ? undefined : null;
}

/**
 * La fin du contrat enregistrée. Celle d'un apprenti se saisit avec ses données DSN
 * et vaut aussi pour la paie (prorata du dernier mois) : la fiche l'effaçait à
 * chaque enregistrement, faute de champ « Date de fin de contrat » (27/12/2026).
 * Laissée telle quelle à l'écran, elle ne change pas sur le contrat : une date connue
 * de la seule reprise n'y est pas recopiée sans que la RH l'ait saisie.
 */
function finDuContrat(values: EmployeeProfileEditFormValues, employee: Employee): string | null {
  if (isApprentissageContract(values.contract_type)) {
    const saisie = values.specificites_paie.dsn_reprise.date_fin_contrat?.trim() ?? '';
    const finale = saisie === finPrevueAffichee(employee) ? employee.contract_end_date?.slice(0, 10) : saisie;
    return finale || null;
  }
  const type = normalizeContractType(values.contract_type);
  // Sans champ à l'écran (portage…) : la date enregistrée reste, sauf si le type change.
  const intact = type !== 'CDI' && type === normalizeContractType(employee.contract_type);
  return porteUneDateDeFin(type) || intact ? values.contract_end_date?.trim() || null : null;
}

export function buildUpdatePayload(
  values: EmployeeProfileEditFormValues,
  employee: Employee,
  options: { salaireVerrouille?: boolean } = {},
): UpdateEmployeePayload {
  // Le taux de prélèvement ne passe plus par la fiche ([B1], [B2], 12/10/2026) :
  // il se saisit, daté, sur la page « Taux de prélèvement à la source ». Le
  // renvoyer d'ici posait `taux: 0` sur une fiche qui n'en avait pas.
  const { prelevement_a_la_source: _tauxPasNonRenvoye, ...existingSpec } =
    employee.specificites_paie ?? {};
  const mutuelleIds = values.specificites_paie.mutuelle.mutuelle_type_ids ?? [];

  const payload: UpdateEmployeePayload = {
    first_name: values.first_name.trim(),
    last_name: values.last_name.trim(),
    // Vide : non envoyé, l'e-mail (ou l'adresse technique du compte) reste tel quel.
    email: values.email.trim() || undefined,
    phone_number: values.phone_number?.trim() || null,
    salary_payment_method: values.salary_payment_method ?? 'virement',
    // 13 caractères repris de la DSN : la clé est ajoutée (lib/nir.ts).
    nir: nirAvecCle(normalizeNir(values.nir)),
    date_naissance: values.date_naissance,
    lieu_naissance: values.lieu_naissance.trim(),
    nationalite: values.nationalite.trim(),
    adresse: {
      rue: values.adresse.rue.trim(),
      code_postal: values.adresse.code_postal.trim(),
      ville: values.adresse.ville.trim(),
    },
    coordonnees_bancaires: {
      iban: values.coordonnees_bancaires.iban.replace(/\s/g, '').toUpperCase(),
      bic: values.coordonnees_bancaires.bic.replace(/\s/g, '').toUpperCase(),
    },
    hire_date: values.hire_date,
    job_title: values.job_title.trim(),
    contract_type: normalizeContractType(values.contract_type),
    statut: values.statut.trim(),
    is_forfait_jour: values.is_forfait_jour,
    is_temps_partiel: values.is_temps_partiel,
    duree_hebdomadaire: values.duree_hebdomadaire,
    temps_travail_a_partir_du:
      tempsDeTravailChange(values, employee) && values.temps_travail_a_partir_du?.trim()
        ? values.temps_travail_a_partir_du.trim()
        : undefined,
    contract_end_date: finDuContrat(values, employee),
    date_debut_execution: values.date_debut_execution?.trim() || null,
    date_conclusion_contrat: values.date_conclusion_contrat?.trim() || null,
    salaire_de_base: { valeur: values.salaire_de_base.valeur },
    collective_agreement_id: values.collective_agreement_id,
    team_id: values.team_id?.trim() && values.team_id !== '__none__' ? values.team_id.trim() : null,
    is_subject_to_residence_permit: values.is_subject_to_residence_permit,
    residence_permit_expiry_date: values.is_subject_to_residence_permit
      ? values.residence_permit_expiry_date?.trim() || null
      : null,
    residence_permit_type: values.is_subject_to_residence_permit
      ? values.residence_permit_type?.trim() || null
      : null,
    residence_permit_number: values.is_subject_to_residence_permit
      ? values.residence_permit_number?.trim() || null
      : null,
    specificites_paie: {
      ...existingSpec,
      transport: values.specificites_paie.transport,
      titres_restaurant: titresPourEnvoi(
        values.specificites_paie.titres_restaurant,
        existingSpec.titres_restaurant as Record<string, unknown> | undefined,
      ),
      mutuelle: {
        ...(existingSpec.mutuelle as object),
        adhesion: mutuelleIds.length > 0,
        mutuelle_type_ids: mutuelleIds,
        // Toujours écrit : la fiche fusionne le bloc, null efface une dispense.
        dispense: dispenseVersFiche(
          values.specificites_paie.mutuelle.dispense,
          mutuelleIds.length > 0,
          (existingSpec.mutuelle as { dispense?: unknown } | undefined)?.dispense,
        ),
      },
      prevoyance: {
        ...(existingSpec.prevoyance as object),
        adhesion: values.specificites_paie.prevoyance.adhesion,
        // Toujours écrit, même vide : la fiche fusionne la prévoyance, un
        // lien omis resterait celui d'avant.
        formule_id: values.specificites_paie.prevoyance.adhesion
          ? values.specificites_paie.prevoyance.formule_id ?? null
          : null,
        attribuee_d_office: Boolean(
          values.specificites_paie.prevoyance.adhesion && values.specificites_paie.prevoyance.attribuee_d_office,
        ),
        lignes_specifiques: values.specificites_paie.prevoyance.adhesion
          ? values.specificites_paie.prevoyance.lignes_specifiques ?? []
          : [],
      },
      maintien_regime_apprenti: Boolean(values.specificites_paie.maintien_regime_apprenti),
      personnel_rd_eligible_jei: Boolean(values.specificites_paie.personnel_rd_eligible_jei),
      salaire_hors_hs_structurelles: Boolean(values.specificites_paie.salaire_hors_hs_structurelles),
      forfait_annual_days: forfaitReduitPourEnvoi(values, existingSpec.forfait_annual_days),
      brut_contrat_avant_reprise: brutAvantReprisePourEnvoi(values, existingSpec.brut_contrat_avant_reprise),
      retraite_progressive: retraiteProgressivePourEnvoi(
        values.specificites_paie.retraite_progressive,
        existingSpec.retraite_progressive,
      ),
    },
  };

  const dep = values.specificites_paie.deplacement_astreinte;
  if (dep?.enabled) {
    payload.specificites_paie = {
      ...payload.specificites_paie,
      deplacement_astreinte: {
        enabled: true,
        distance_km_one_way: dep.distance_km_one_way,
        vehicle_cv: dep.vehicle_cv,
        vehicle_type: dep.vehicle_type ?? 'voitures',
      },
    };
  } else if (dep) {
    payload.specificites_paie = {
      ...payload.specificites_paie,
      deplacement_astreinte: { enabled: false },
    };
  }

  const repriseDsn = fusionnerRepriseDsn(
    existingSpec.dsn_reprise,
    values.specificites_paie.dsn_reprise,
    normalizeContractType(values.contract_type),
    finPrevueAffichee(employee),
  );
  if (repriseDsn) {
    payload.specificites_paie = { ...payload.specificites_paie, dsn_reprise: repriseDsn };
  }

  const classification = avecPcs(
    values.collective_agreement_id
      ? fusionnerClassification(
          classificationDe(employee),
          values.classification_conventionnelle,
          buildDefaultValues(employee).classification_conventionnelle,
        )
      : undefined,
    employee,
    values.code_pcs,
  );
  if (classification) {
    payload.classification_conventionnelle = classification;
  }

  // Écrits seulement quand ils changent : vidés, ils partent à null ; une fiche
  // qui n'en a pas n'en reçoit pas (pas d'empreinte bougée pour rien).
  const nomUsage = (values.nom_usage ?? '').trim();
  if (nomUsage !== (employee.nom_usage ?? '').trim()) {
    payload.nom_usage = nomUsage || null;
  }
  const anciennete = (values.seniority_reference_date ?? '').trim();
  if (anciennete !== (employee.seniority_reference_date ?? '').slice(0, 10)) {
    payload.seniority_reference_date = anciennete || null;
  }

  // Avec un historique daté, la génération remet sur la fiche le salaire de
  // l'historique : il se change avec une date d'effet, jamais ici.
  if (options.salaireVerrouille) {
    delete payload.salaire_de_base;
  }

  return payload;
}
