// frontend/src/api/netEntreprises.ts
// API Net-entreprises : configuration de connexion + suivi des télétransmissions DSN.

import apiClient from '@/api/apiClient';

export type TransmissionMode = 'manual' | 'api_certificat' | 'api_declarant';

export type TransmissionStatus =
  | 'generated'
  | 'manual'
  | 'queued'
  | 'sent'
  | 'acknowledged'
  | 'rejected';

export type ConnectionState = 'not_configured' | 'manual' | 'connected';

export interface NetEntreprisesConfig {
  enabled: boolean;
  mode: TransmissionMode;
  siret_declarant: string | null;
  raison_sociale_declarant: string | null;
  identifiant: string | null;
  contact_email: string | null;
  certificat_label: string | null;
  certificat_expires_at: string | null;
  has_secret: boolean;
  last_test_at: string | null;
  last_test_status: string | null;
  last_test_message: string | null;
  connection_state: ConnectionState;
}

export interface NetEntreprisesConfigUpdate {
  enabled?: boolean;
  mode?: TransmissionMode;
  siret_declarant?: string | null;
  raison_sociale_declarant?: string | null;
  identifiant?: string | null;
  contact_email?: string | null;
  certificat_label?: string | null;
  certificat_expires_at?: string | null;
  secret?: string | null;
}

export interface DSNTransmission {
  id: string;
  period: string;
  dsn_type: string;
  status: TransmissionStatus;
  mode: TransmissionMode;
  net_entreprises_ref: string | null;
  submitted_at: string | null;
  acknowledged_at: string | null;
  error_message: string | null;
  crm_retour: Record<string, unknown> | null;
  created_at: string | null;
}

export interface DSNTransmissionsResponse {
  transmissions: DSNTransmission[];
}

export interface AdminDSNTransmission extends DSNTransmission {
  company_id: string;
  company_name: string | null;
}

export interface AdminDSNTransmissionsResponse {
  transmissions: AdminDSNTransmission[];
  counts_by_status: Record<string, number>;
}

// --- Config (RH) ---

export async function getNetEntreprisesConfig(): Promise<NetEntreprisesConfig> {
  const res = await apiClient.get<NetEntreprisesConfig>('/api/net-entreprises/config');
  return res.data;
}

export async function updateNetEntreprisesConfig(
  data: NetEntreprisesConfigUpdate,
): Promise<NetEntreprisesConfig> {
  const res = await apiClient.put<NetEntreprisesConfig>('/api/net-entreprises/config', data);
  return res.data;
}

// --- Suivi (RH) ---

export async function getNetEntreprisesTransmissions(
  period?: string,
): Promise<DSNTransmissionsResponse> {
  const res = await apiClient.get<DSNTransmissionsResponse>(
    '/api/net-entreprises/transmissions',
    { params: period ? { period } : undefined },
  );
  return res.data;
}

export async function markTransmissionTransmitted(
  transmissionId: string,
  netEntreprisesRef?: string,
): Promise<DSNTransmission> {
  const res = await apiClient.post<DSNTransmission>(
    `/api/net-entreprises/transmissions/${transmissionId}/mark-transmitted`,
    { net_entreprises_ref: netEntreprisesRef ?? null },
  );
  return res.data;
}

// --- Suivi & pilotage plateforme (super-admin) ---

export async function getAdminNetEntreprisesTransmissions(params?: {
  status?: string;
  period?: string;
}): Promise<AdminDSNTransmissionsResponse> {
  const res = await apiClient.get<AdminDSNTransmissionsResponse>(
    '/api/super-admin/net-entreprises/transmissions',
    {
      params: {
        ...(params?.status ? { status_filter: params.status } : {}),
        ...(params?.period ? { period: params.period } : {}),
      },
    },
  );
  return res.data;
}

export async function getAdminNetEntreprisesConfig(
  companyId: string,
): Promise<NetEntreprisesConfig> {
  const res = await apiClient.get<NetEntreprisesConfig>(
    `/api/super-admin/net-entreprises/config/${companyId}`,
  );
  return res.data;
}

export async function updateAdminNetEntreprisesConfig(
  companyId: string,
  data: NetEntreprisesConfigUpdate,
): Promise<NetEntreprisesConfig> {
  const res = await apiClient.put<NetEntreprisesConfig>(
    `/api/super-admin/net-entreprises/config/${companyId}`,
    data,
  );
  return res.data;
}

// --- Helpers d'affichage ---

export const TRANSMISSION_STATUS_LABELS: Record<TransmissionStatus, string> = {
  generated: 'Généré',
  manual: 'À déposer (manuel)',
  queued: "En file d'envoi",
  sent: 'Envoyé',
  acknowledged: 'Accusé reçu',
  rejected: 'Rejeté',
};

export const TRANSMISSION_MODE_LABELS: Record<TransmissionMode, string> = {
  manual: 'Manuel',
  // Ancien réglage, plus proposé : il n'existe pas de certificat pour la DSN.
  api_certificat: 'API',
  api_declarant: 'API (déclarant)',
};

// --- Essai de l'API sur l'environnement de test de net-entreprises ---
// Chemin séparé du dépôt réel (fermé) : adresses de test seulement.

export type ModeEssai = 'reel' | 'simule';

export interface EtatEssaiApi {
  mode: ModeEssai;
  declarant_pose: boolean;
  siret_de_test_fin: string | null;
  verrouille: boolean;
  message_verrou: string | null;
  hotes: string[];
  message: string;
}

export interface DepotEssai {
  mode: ModeEssai;
  periode: string;
  accepte: boolean;
  statut_http: number;
  id_flux: string | null;
  message: string;
  rubriques_siret_changees: number;
  reponse_brute: string;
}

export interface RetourEssai {
  id_flux: string;
  nature: string;
  statut: string;
  id: string | null;
  url: string | null;
  publication: string | null;
  production: string | null;
  libelle_nature: string;
  taux_pas: boolean;
  telechargeable: boolean;
}

export interface RetoursEssai {
  mode: ModeEssai;
  retours: RetourEssai[];
  prochain_appel_apres: string | null;
  message: string;
}

export interface LigneTauxEssai {
  employee_id: string | null;
  nom: string;
  prenom: string;
  taux_actuel: number | null;
  taux_fichier: number | null;
  nature: string;
}

export interface TauxPasEssai {
  mode: ModeEssai;
  apercu: { lignes: LigneTauxEssai[]; compteurs: Record<string, number>; periode?: string } | null;
  message: string;
}

export async function getEtatEssaiApi(): Promise<EtatEssaiApi> {
  const res = await apiClient.get<EtatEssaiApi>('/api/net-entreprises/essai-test/etat');
  return res.data;
}

export async function deposerDsnEssai(period: string): Promise<DepotEssai> {
  const res = await apiClient.post<DepotEssai>('/api/net-entreprises/essai-test/depot', { period });
  return res.data;
}

export async function getRetoursEssai(idFlux: string): Promise<RetoursEssai> {
  const res = await apiClient.get<RetoursEssai>(
    `/api/net-entreprises/essai-test/retours/${encodeURIComponent(idFlux)}`,
  );
  return res.data;
}

export async function getTauxPasEssai(url: string): Promise<TauxPasEssai> {
  const res = await apiClient.post<TauxPasEssai>('/api/net-entreprises/essai-test/taux-pas', { url });
  return res.data;
}

export async function autoriserNouvelEssai(): Promise<{ levees: number }> {
  const res = await apiClient.post<{ levees: number }>('/api/net-entreprises/essai-test/autoriser-nouvel-essai');
  return res.data;
}
