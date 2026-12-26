import apiClient from '@/api/apiClient';
import type { EmployeeListItem } from '@/hooks/queries/useEmployeesQuery';
import type { Employee } from '@/features/employee-detail/types';
import { trierSalaries } from '@/lib/employeeName';

export type EmployeeLite = {
  id: string;
  first_name: string;
  last_name: string;
  /** Nom d'usage (affichage prioritaire) — cf. lib/employeeName. */
  nom_usage?: string | null;
};

export type EmployeeSummaryStatus = 'active' | 'all' | 'payroll';

export type UpdateEmployeePayload = {
  first_name?: string;
  last_name?: string;
  nom_usage?: string | null;
  collective_agreement_id?: string | null;
  email?: string;
  phone_number?: string | null;
  salary_payment_method?: 'virement' | 'cheque' | 'especes' | null;
  nir?: string;
  date_naissance?: string;
  lieu_naissance?: string;
  nationalite?: string;
  adresse?: {
    rue?: string;
    code_postal?: string;
    ville?: string;
    voie?: string;
  };
  coordonnees_bancaires?: {
    iban?: string;
    bic?: string;
  };
  salaire_de_base?: {
    valeur?: number;
    montant?: number;
  };
  contract_end_date?: string | null;
  date_debut_execution?: string | null;
  date_conclusion_contrat?: string | null;
  prior_service_months?: number | null;
  seniority_reference_date?: string | null;
  hire_date?: string;
  job_title?: string;
  contract_type?: string;
  statut?: string;
  is_forfait_jour?: boolean | null;
  is_temps_partiel?: boolean;
  duree_hebdomadaire?: number;
  /** La nouvelle durée vaut à partir de cette date (horaire daté) ; vide : le 1er du mois. */
  temps_travail_a_partir_du?: string;
  classification_conventionnelle?: {
    groupe_emploi?: string;
    classe_emploi?: number;
    coefficient?: number;
    /** Statut conventionnel repris de l'ancienne DSN (« 04 » cadre…). */
    code_statut_dsn?: string | null;
  };
  team_id?: string | null;
  time_tracking_id?: string | null;
  is_subject_to_residence_permit?: boolean;
  residence_permit_expiry_date?: string | null;
  residence_permit_type?: string | null;
  residence_permit_number?: string | null;
  specificites_paie?: {
    prelevement_a_la_source?: {
      is_personnalise?: boolean;
      taux?: number;
    };
    transport?: { abonnement_mensuel_total?: number; indemnite_mensuelle_nette?: number };
    titres_restaurant?: { beneficie?: boolean; nombre_par_mois?: number; valeur_faciale?: number; part_patronale?: number };
    mutuelle?: {
      adhesion?: boolean;
      mutuelle_type_ids?: string[];
      lignes_specifiques?: unknown[];
      /** Dispense posée par la RH (D911-2, R242-1-6) ; null l'efface. */
      dispense?: { motif: string; demande_recue_le: string; justificatif_recu_le: string | null; fin_le: string | null } | null;
    };
    prevoyance?: {
      adhesion?: boolean;
      /** Formule de la société d'où viennent les lignes. */
      formule_id?: string | null;
      /** Martine l'a posée d'office selon le statut (04/12/2026). */
      attribuee_d_office?: boolean;
      lignes_specifiques?: unknown[];
    };
    [key: string]: unknown;
  };
};

export type EmployeeDeletionImpact = {
  employee_id: string;
  employee_name: string;
  counts: Record<string, number>;
  summary_lines: string[];
  has_user_account: boolean;
  has_data: boolean;
};

export async function getEmployeeDeletionImpact(
  employeeId: string,
): Promise<EmployeeDeletionImpact> {
  const { data } = await apiClient.get<EmployeeDeletionImpact>(
    `/api/employees/${employeeId}/deletion-impact`,
  );
  return data;
}

export async function deleteEmployee(employeeId: string): Promise<void> {
  await apiClient.delete(`/api/employees/${employeeId}`);
}

export async function getEmployee(employeeId: string): Promise<Employee> {
  const { data } = await apiClient.get<Employee>(`/api/employees/${employeeId}`);
  return data;
}

export async function updateEmployee(
  employeeId: string,
  payload: UpdateEmployeePayload,
): Promise<Employee> {
  const { data } = await apiClient.put<Employee>(`/api/employees/${employeeId}`, payload);
  return data;
}

/** Salariés de la société, dans l'ordre des listes (nom affiché, puis prénom). */
export async function fetchEmployees(): Promise<Employee[]> {
  const { data } = await apiClient.get<Employee[]>('/api/employees');
  return trierSalaries(data);
}

export async function uploadEmployeeContract(employeeId: string, file: File): Promise<string | null> {
  const formData = new FormData();
  formData.append('file', file, file.name || 'contrat.pdf');
  const { data } = await apiClient.post<{ url?: string | null }>(
    `/api/employees/${employeeId}/contract`,
    formData,
    {
      headers: { 'Content-Type': 'multipart/form-data' },
    },
  );
  return data.url ?? null;
}

export async function fetchEmployeesSummary(
  status: EmployeeSummaryStatus = 'all',
): Promise<EmployeeListItem[]> {
  const params =
    status === 'active'
      ? { status: 'active' }
      : status === 'payroll'
        ? { status: 'payroll' }
        : undefined;
  const { data } = await apiClient.get<EmployeeListItem[]>('/api/employees/summary', {
    params,
  });
  // Le serveur trie sur le nom de naissance : l'ordre des listes suit le nom affiché.
  return trierSalaries(data);
}

/** Liste minimale (sélecteurs) — utilise l’endpoint summary. */
export const getEmployeesLite = async (): Promise<EmployeeLite[]> => {
  const rows = await fetchEmployeesSummary('all');
  return rows.map((e) => ({
    id: e.id,
    first_name: e.first_name,
    last_name: e.last_name,
    nom_usage: e.nom_usage ?? null,
  }));
};

export type EmployeeFormationSelect = EmployeeLite & {
  email?: string | null;
};

/** Sélecteurs Formation (email pour résolution collaborateur non-RH). */
export async function getEmployeesForFormationSelect(): Promise<EmployeeFormationSelect[]> {
  const rows = await fetchEmployees();
  return rows.map((e) => ({
    id: e.id,
    first_name: e.first_name,
    last_name: e.last_name,
    nom_usage: e.nom_usage ?? null,
    email: e.email ?? null,
  }));
}

/** Valeurs de la société proposées à la création d'un salarié. */
export interface ValeursEmbauche {
  statut: string;
  contract_type: string;
  duree_hebdomadaire: number | null;
  collective_agreement_id: string | null;
  classification_conventionnelle: {
    groupe_emploi: string;
    classe_emploi: number | null;
    coefficient: number;
  } | null;
  mutuelle_type_ids_par_statut: Record<string, string[]>;
  prevoyance_adhesion: boolean;
  titres_restaurant_beneficie: boolean;
  /** Au-delà de 35 h, salaire saisi en base 35 h comme la majorité des collègues. */
  salaire_hors_hs_structurelles?: boolean;
}

export async function getValeursEmbauche(): Promise<ValeursEmbauche> {
  const { data } = await apiClient.get<ValeursEmbauche>('/api/employees/valeurs-embauche');
  return data;
}

/** Réponse de la création : ce qui a été posé et ce qui reste à faire. */
export interface NouveauSalarieCree {
  id: string;
  first_name: string;
  last_name: string;
  username: string;
  email?: string | null;
  employment_status?: string | null;
  generated_password: string;
  warnings?: string[] | null;
  a_completer?: string[];
  planning_mois?: string[];
  planning_plans?: string[];
  acces_application?: boolean;
}
