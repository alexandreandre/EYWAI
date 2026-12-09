// Fichier : src/api/absences.ts (VERSION COMPLÈTE ET CORRIGÉE)

import { log } from '@/lib/logger';
import type { ResultatPoseGroupee } from '@/lib/poseDeConges';
import apiClient from './apiClient';
import { downloadBlob, parseContentDispositionFilename } from '@/lib/downloadBlob';

// --- INTERFACES DE BASE ---

export interface SimpleEmployee {
  id: string;
  first_name: string;
  last_name: string;
  nom_usage?: string | null;
  balances: AbsenceBalance[]; // <-- On ajoute les soldes ici
}

export type ArretType =
  | 'maladie_simple'
  | 'accident_travail'
  | 'maladie_professionnelle'
  | 'accident_trajet'
  | 'mi_temps_therapeutique'
  | 'ald'
  | 'rechute_at'
  | 'arret_exceptionnel'
  | 'maternite'
  | 'paternite'
  | 'adoption'
  | 'conge_supplementaire_naissance';

// Interface principale, mise à jour pour utiliser 'selected_days'
export interface AbsenceRequest {
  id: string;
  created_at: string;
  employee_id: string;
  type: 'conge_paye' | 'rtt' | 'jtc' | 'repos_senior' | 'sans_solde' | 'repos_compensateur' | 'recuperation_modulation' | 'evenement_familial' | 'arret_maladie' | 'arret_at' | 'arret_paternite' | 'arret_maternite' | 'arret_maladie_pro';
  selected_days: string[]; // Tableau de dates au format 'YYYY-MM-DD'
  comment: string | null;
  status: 'pending' | 'validated' | 'rejected' | 'cancelled';
  manager_id: string | null;
  manager_approved_at?: string | null;
  manager_rejected_at?: string | null;
  manager_rejection_reason?: string | null;
  workflow_step?: string | null;
  attachment_url: string | null;
  filename: string | null;
  event_subtype?: string | null;
  /** Pour conge_paye : jours décomptés du solde (la demande entière depuis le 12/10 ; plus faible sur d'anciennes demandes). */
  jours_payes?: number | null;
  /** Demi-journées de CP : {"2026-09-14": "matin"} — jour absent = jour plein. */
  demi_journees?: Record<string, 'matin' | 'apres_midi'> | null;
  /** Repos compensateur en heures : {"2026-09-14": 2} — la journée reste travaillée. */
  heures_par_jour?: Record<string, number> | null;
  arret_type?: ArretType | null;
  /** Subrogation d'un arrêt (null hors arrêt). */
  subrogation_active?: boolean | null;
  /** Saisie RH au-delà du solde (RTT, congés payés) : posée malgré tout, à dire. */
  avertissement?: string | null;
  /**
   * Ce que l'écran dit en plus, sans rien bloquer : jours non posés (déjà
   * posés, avant l'entrée), bulletin validé qui ne change pas, jours rendus
   * au planning sans heures, mois créé à compléter.
   */
  notes?: string[];
  /** Statut attestation salaire / IJSS (API module Documents). */
}

export interface AbsenceRequestWithEmployee extends AbsenceRequest {
  employee: SimpleEmployee;
  event_familial_cycles_consumed?: number | null;  // Visible RH : nb fois cet événement consommé entièrement
}

/** Ligne renvoyée par GET /api/absences/pending-manager-approval (ne pas confondre avec @/api/training). */
export interface AbsencePendingManagerItem extends AbsenceRequest {
  employee: Pick<SimpleEmployee, 'id' | 'first_name' | 'last_name' | 'nom_usage'>;
}

export interface ManagerApprovalPayload {
  approved: boolean;
  rejection_reason?: string | null;
}

export interface AbsenceBalance {
  type: string;
  acquired: number;
  taken: number;
  remaining: number | 'N/A' | 'selon événement';
  /** Congés payés repris d'un bulletin importé : pas d'acquisition ajoutée, recalage refusé. */
  suit_bulletin?: boolean;
  /** Donnée manquante qui empêche le calcul du compteur (repos seniors sans date de naissance). */
  alerte?: string | null;
}

export interface EvenementFamilialEvent {
  code: string;
  libelle: string;
  duree_jours: number;
  type_jours: string;
  quota: number;
  solde_restant: number;
  taken: number;
  cycles_completed?: number;  // Nombre de fois que l'événement a été entièrement consommé
}

export interface EvenementFamilialQuotaResponse {
  events: EvenementFamilialEvent[];
}

export interface CalendarDay {
  jour: number;
  type: string;
  heures_prevues?: number | null;
}

// Interface pour la réponse de notre endpoint "tout-en-un"
export interface AbsencePageData {
    balances: AbsenceBalance[];
    calendar_days: CalendarDay[];
    history: AbsenceRequest[];
}

// --- FONCTIONS API ---

/** Absences d'un collaborateur (lecture seule, fiche RH). */
export const getAbsencesForEmployee = (employeeId: string) => {
  return apiClient.get<AbsenceRequest[]>(`/api/absences/employees/${employeeId}`);
};

export interface AbsenceBalancesResponse {
  balances: AbsenceBalance[];
}

/** Soldes de congés d'un collaborateur (vue RH — fiche employé). */
export const getEmployeeAbsenceBalances = (employeeId: string) => {
  return apiClient.get<AbsenceBalancesResponse>(
    `/api/absences/employees/${employeeId}/balances`,
  );
};

/**
 * Demandes d'absence en attente de validation manager (entreprise active = session).
 * @param companyId utilisé pour la clé React Query / cohérence multi-entreprise côté UI.
 */
export const getPendingManagerApproval = (companyId: string) => {
  void companyId;
  return apiClient.get<AbsencePendingManagerItem[]>('/api/absences/pending-manager-approval');
};

export const managerApproveAbsence = (
  absenceId: string,
  companyId: string,
  data: ManagerApprovalPayload,
) => {
  void companyId;
  return apiClient.post<AbsenceRequest>(`/api/absences/${absenceId}/manager-approve`, data);
};

/**
 * (POUR LES RH) Met à jour le statut d'une demande.
 */
export const updateAbsenceRequestStatus = (
  id: string,
  status: 'validated' | 'rejected' | 'cancelled',
  subrogationActive?: boolean,
) => {
  const body: { status: string; subrogation_active?: boolean } = { status };
  if (subrogationActive !== undefined) {
    body.subrogation_active = subrogationActive;
  }
  return apiClient.patch<AbsenceRequest>(`/api/absences/requests/${id}/status`, body);
};

/**
 * (POUR L'EMPLOYÉ) Récupère TOUTES les données de la page absences en une seule fois.
 */
export const getAbsencePageData = (year: number, month: number) => {
  return apiClient.get<AbsencePageData>(`/api/absences/employees/me/page-data`, {
    params: { year, month },
  });
};

// Interface pour la création d'une demande
export interface AbsenceCreationPayload {
  employee_id: string;
  type: 'conge_paye' | 'rtt' | 'jtc' | 'repos_senior' | 'sans_solde' | 'repos_compensateur' | 'recuperation_modulation' | 'evenement_familial' | 'arret_maladie' | 'arret_at' | 'arret_paternite' | 'arret_maternite' | 'arret_maladie_pro';
  /** Saisie jour par jour ('YYYY-MM-DD') — congés, mi-temps thérapeutique. */
  selected_days?: string[];
  /** Saisie par période calendaire — arrêts : le backend étend en jours, week-ends compris. */
  date_debut?: string;
  date_fin?: string;
  comment?: string | null;
  attachment_url?: string | null;
  filename?: string | null;
  event_subtype?: string | null; // Requis si type = evenement_familial
  arret_type?: ArretType | null;
  /** Demi-journées de CP (clés = jours ISO de selected_days). */
  demi_journees?: Record<string, 'matin' | 'apres_midi'>;
  /** Repos compensateur en heures : {"2026-09-14": 2} — jour absent = journée entière. */
  heures_par_jour?: Record<string, number>;
  /** Accident ou maladie professionnelle : date de l'accident ou de la première constatation. */
  date_accident?: string;
  /** Arrêt saisi par la RH : subrogation choisie ; absente = règle de la société. */
  subrogation_active?: boolean;
}

/** Ce qu'on change d'un arrêt déjà posé ; un champ absent ne change pas. */
export interface ModificationArretPayload {
  type?: AbsenceRequest['type'];
  arret_type?: ArretType;
  subrogation_active?: boolean;
}

/** (RH) Nature, type d'arrêt ou subrogation d'un arrêt déjà posé, sans l'annuler. */
export const modifierArret = (id: string, payload: ModificationArretPayload) =>
  apiClient.patch<AbsenceRequest>(`/api/absences/requests/${id}/arret`, payload);

/** (RH) Date de l'accident ou de la première constatation d'un arrêt déjà saisi. */
export const updateAbsenceDateAccident = (id: string, date_accident: string | null) =>
  apiClient.patch(`/api/absences/requests/${id}/date-accident`, { date_accident });

/**
 * (POUR L'EMPLOYÉ) Récupère les événements familiaux disponibles avec quota et solde.
 */
/** Sans salarié : la liste du compte connecté ; avec : celle du salarié choisi par la RH. */
export const getEvenementsFamiliaux = (employeeId?: string) => {
  return apiClient.get<EvenementFamilialQuotaResponse>(
    `/api/absences/employees/${employeeId ?? 'me'}/evenements-familiaux`,
  );
};

/**
 * Récupère une URL signée du backend pour uploader un justificatif de congé.
 */
export const getUploadUrl = async (filename: string) => {
  const response = await apiClient.post<{ path: string; signedURL: string }>(
    '/api/absences/get-upload-url',
    { filename }
  );
  return response.data;
};

/**
 * Uploade le fichier directement vers le stockage Supabase via l'URL signée.
 */
export const uploadFile = async (signedUrl: string, file: File) => {
  try {
    const response = await fetch(signedUrl, {
      method: 'PUT',
      headers: {
        'Content-Type': file.type,
      },
      body: file,
    });

    if (!response.ok) {
      const errorBody = await response.text();
      log.error(`[ERREUR UPLOAD] Statut: ${response.status}, Réponse: ${errorBody}`);
      throw new Error(`Échec de l'upload vers Supabase Storage. Statut: ${response.status}`);
    }

  } catch (error) {
    log.error("[ERREUR UPLOAD] Exception lors du fetch:", error);
    throw error;
  }
};

/**
 * (POUR L'EMPLOYÉ) Envoie une nouvelle demande d'absence au backend.
 */
export const createAbsenceRequest = (payload: AbsenceCreationPayload) => {
  return apiClient.post<AbsenceRequest>('/api/absences/requests', payload);
};

/**
 * Une même absence pour plusieurs salariés (RH) : mêmes contrôles que la
 * création unitaire, réponse salarié par salarié (créé / refusé et pourquoi).
 */
export const createAbsenceRequestsBulk = (
  payload: Omit<AbsenceCreationPayload, 'employee_id'> & { employee_ids: string[] },
) => {
  return apiClient.post<{
    resultats: ResultatPoseGroupee[];
    crees: number;
    refuses: number;
    deja_poses: number;
    en_attente: number;
    notes: string[];
  }>('/api/absences/requests/bulk', payload);
};

/** Nouveaux jours d'un congé déjà saisi (RH) : mêmes contrôles qu'à la création. */
export interface AbsenceModificationPayload {
  selected_days: string[];
  demi_journees?: Record<string, 'matin' | 'apres_midi'>;
  heures_par_jour?: Record<string, number>;
  comment?: string | null;
}

/** Remplace un congé validé par ses nouveaux jours ; refusé, l'ancien est rétabli. */
export const modifierJoursAbsence = (requestId: string, payload: AbsenceModificationPayload) => {
  return apiClient.put<AbsenceRequest>(
    `/api/absences/requests/${requestId}/jours`,
    payload,
  );
};

// =====================================================
// APERÇU MAINTIEN DE SALAIRE
// =====================================================

export type MaintenanceSubrogationMode =
  | 'when_maintien'
  | 'automatic'
  | 'at_mp_only'
  | 'per_case'
  | 'never';

/** Un palier du mois sous le barème de la convention (conception du 24/10/2026). */
export interface PalierDuMaintien {
  taux: number;
  du: string;
  au: string;
  jours: number;
  jours_calendaires?: number;
  valeur?: number;
  garanti: number;
  ijss_deduites?: number;
}

/** IJSS déduites comptées nettes, ramenées au brut (conception du 03/11/2026). */
export interface GarantieNette {
  taux_salarial: number;
  taux_ijss: number;
  ijss_deduites: number;
  /** Lecture brute moins versé : positif, le maintien est réduit ; négatif, augmenté. */
  reduction: number;
}

/** Plafond au net du maintien (métallurgie) : la même conversion des IJSS. */
export interface PlafondNet {
  taux_salarial: number;
  taux_ijss: number;
  ijss_deduites: number;
  /** Lecture brute moins versé plafonné : toujours positif quand le plafond mord. */
  reduction: number;
}

export interface MaintenancePreview {
  qualification: {
    carence_ss_jours: number;
    taux_ijss_base: number;
    est_at_mp: boolean;
    est_ald: boolean;
  };
  carence: {
    carence_ss_jours: number;
    carence_employeur_jours: number;
    motif_carence: string;
    est_continuite: boolean;
  };
  ijss: {
    ijss_theorique: number;
    ijss_journaliere: number;
    nb_jours_indemnises: number;
    taux_applique: number;
    salaire_journalier_base: number;
    /** Salaire journalier retenu pour l'indemnité, après plafond ou taux forfaitaire. */
    base_plafonnee?: number;
    /** 0,21 pour une maternité, une paternité ou une adoption (CSS R331-5), sinon 0. */
    taux_forfaitaire_retire?: number;
    /** Vrai quand le montant vient du suivi IJSS (validé), pas de l'estimation. */
    ijss_brut_override?: boolean;
  };
  maintien: {
    maintien_applicable: boolean;
    taux_maintien: number;
    maintien_cible: number;
    maintien_verse: number;
    complement_employeur: number;
    nb_jours_maintien: number;
    conflit_convention: boolean;
    motif_non_maintien?: string;
    carence_employeur_jours?: number;
    duree_par_taux_jours?: number;
    duree_maintien_legale_jours?: number;
    /** Sous un barème seulement. */
    bareme?: string;
    bareme_detail?: string;
    regle_retenue?: 'convention' | 'legal';
    paliers?: PalierDuMaintien[];
    paliers_en_jours_ouvres?: boolean;
    /** Barème qui garantit le net (plasturgie) : la conversion des IJSS. */
    garantie_nette?: GarantieNette;
    /** Barème plafonné au net (métallurgie) : la conversion des IJSS. */
    plafond_net?: PlafondNet;
  };
  prevoyance: {
    prevoyance_declenchee: boolean;
    seuil_jours?: number | null;
    eligible?: boolean;
    taux_cible?: number | null;
    franchise_jours?: number | null;
    montant?: number;
    nb_jours?: number;
    motif?: string | null;
  };
  alertes: string[];
  subrogation_active: boolean;
  type_arret: string;
  anciennete_mois?: number;
  statut?: string;
  est_cadre?: boolean;
  /** Renseigné par l’API pour l’UI (paramétrage entreprise). */
  subrogation_mode?: MaintenanceSubrogationMode;
  /** Réglage société : sans subrogation, déduire les IJSS du maintien ou non. */
  deduire_ijss_sans_subrogation?: boolean;
  maintien_eligible_seniority?: boolean;
}

/**
 * Aperçu calcul maintien / IJSS pour une absence (arrêt qualifié).
 * @param subrogationActive surcharge optionnelle (ex. mode subrogation « par cas »).
 */
export const getMaintenancePreview = (
  absenceId: string,
  subrogationActive?: boolean
) => {
  const params =
    subrogationActive === undefined ? {} : { subrogation_active: subrogationActive };
  return apiClient.get<MaintenancePreview>(
    `/api/absences/${absenceId}/maintenance-preview`,
    { params }
  );
};
// --- RÉCAPITULATIF DES CONGÉS DE LA SOCIÉTÉ (lot L21, 28/11/2026) ---

export interface RecapCongesColonne {
  cle: string;
  libelle: string;
  /** D'où vient la colonne (calendrier, demandes validées), dit à l'écran. */
  source: string;
}

export interface RecapCongesSalarie {
  employee_id: string;
  matricule?: string | null;
  prenom: string;
  nom: string;
  jours: Record<string, number>;
  total_jours: number;
  /** null : solde non calculé (salarié sorti ou sans date d'entrée). */
  solde_cp_n1: number | null;
  solde_cp_n: number | null;
  /** Reprise de solde dans la période (AAAA-MM-JJ) : le calendrier d'avant peut être incomplet. */
  reprise_au: string | null;
}

export interface RecapConges {
  debut: string;
  fin: string;
  colonnes: RecapCongesColonne[];
  source_soldes: string;
  note_arrets: string;
  note_reprise: string;
  date_des_soldes: string;
  salaries: RecapCongesSalarie[];
  totaux: Record<string, number>;
  aucun_jour: boolean;
}

export interface PeriodeRecap {
  /** AAAA-MM-JJ */
  debut: string;
  /** AAAA-MM-JJ */
  fin: string;
}

/** Congés et absences de chaque salarié de la société sur la période. Lecture seule. */
export const getRecapConges = async (periode: PeriodeRecap): Promise<RecapConges> => {
  const { data } = await apiClient.get<RecapConges>('/api/absences/recap-societe', {
    params: periode,
  });
  return data;
};

/** Le même récapitulatif en Excel, téléchargé. */
export const telechargerRecapConges = async (periode: PeriodeRecap): Promise<void> => {
  const res = await apiClient.get<Blob>('/api/absences/recap-societe/excel', {
    params: periode,
    responseType: 'blob',
  });
  const nom = parseContentDispositionFilename(
    res.headers['content-disposition'],
    `recap-conges-${periode.debut}-${periode.fin}.xlsx`,
  );
  downloadBlob(res.data as Blob, nom);
};
