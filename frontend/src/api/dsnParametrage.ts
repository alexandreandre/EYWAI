// frontend/src/api/dsnParametrage.ts
// Réglages DSN de la société active : émetteur, contacts, Urssaf destinataire.

import apiClient from '@/api/apiClient';

export interface ContactDeclaration {
  nom: string;
  telephone: string;
  email: string;
  code_destinataire: string;
}

export interface ParametrageDsn {
  emetteur_siren: string;
  emetteur_nic: string;
  emetteur_raison_sociale: string;
  emetteur_rue: string;
  emetteur_code_postal: string;
  emetteur_ville: string;
  contact_emetteur_nom: string;
  contact_emetteur_email: string;
  contact_emetteur_telephone: string;
  naf: string;
  idcc: string;
  contacts_declaration: ContactDeclaration[];
  manques: string[];
  complet: boolean;
  urssaf_siret: string | null;
  urssaf_source: 'reprise_dsn' | 'saisie' | 'fiche_societe' | null;
  /** IBAN et BIC du prélèvement de l'Urssaf (versement S21.G00.20). */
  urssaf_iban: string;
  urssaf_bic: string;
  nombre_versements: number;
  nombre_organismes_complementaires: number;
  source: string;
  source_fichier: string | null;
  source_date: string | null;
}

export type ParametrageDsnUpdate = Partial<
  Pick<
    ParametrageDsn,
    | 'emetteur_siren'
    | 'emetteur_nic'
    | 'emetteur_raison_sociale'
    | 'emetteur_rue'
    | 'emetteur_code_postal'
    | 'emetteur_ville'
    | 'contact_emetteur_nom'
    | 'contact_emetteur_email'
    | 'contact_emetteur_telephone'
    | 'naf'
    | 'idcc'
    | 'contacts_declaration'
  >
> & {
  /** SIRET de l'Urssaf qui encaisse (14 chiffres) ; vide retire le versement. */
  urssaf_siret?: string;
  urssaf_iban?: string;
  urssaf_bic?: string;
};

export async function getParametrageDsn(): Promise<ParametrageDsn> {
  const res = await apiClient.get<ParametrageDsn>('/api/dsn-parametrage');
  return res.data;
}

export async function updateParametrageDsn(
  payload: ParametrageDsnUpdate,
): Promise<ParametrageDsn> {
  const res = await apiClient.put<ParametrageDsn>('/api/dsn-parametrage', payload);
  return res.data;
}

export async function reprendreParametrageDsn(fichier: File): Promise<ParametrageDsn> {
  const formData = new FormData();
  formData.append('file', fichier);
  const res = await apiClient.post<ParametrageDsn>('/api/dsn-parametrage/reprise', formData);
  return res.data;
}
