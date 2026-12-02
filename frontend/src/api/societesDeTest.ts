import apiClient from '@/api/apiClient';

/** Réponse de POST /api/company/societes-de-test. */
export interface SocieteDeTestCreee {
  company_id: string;
  company_name: string;
  societe_de_test: boolean;
  /** Sociétés de test que ce compte peut encore créer. */
  restantes: number;
}

export interface SocieteDeTestSupprimee {
  company_id: string;
  company_name: string;
  supprimee: boolean;
}

/** Crée une société de test vierge ; le serveur fait précéder le nom de « Test — ». */
export async function creerSocieteDeTest(nom: string): Promise<SocieteDeTestCreee> {
  const { data } = await apiClient.post<SocieteDeTestCreee>('/api/company/societes-de-test', {
    nom,
  });
  return data;
}

/** Supprime une société de test vide ; `confirmation` est son nom exact. */
export async function supprimerSocieteDeTest(
  companyId: string,
  confirmation: string,
): Promise<SocieteDeTestSupprimee> {
  const { data } = await apiClient.delete<SocieteDeTestSupprimee>(
    `/api/company/societes-de-test/${encodeURIComponent(companyId)}`,
    { params: { confirmation } },
  );
  return data;
}
