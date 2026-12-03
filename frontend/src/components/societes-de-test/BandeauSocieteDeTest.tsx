import { FlaskConical } from 'lucide-react';
import { useCompanyOptional } from '@/contexts/CompanyContext';
import { DETAIL_SOCIETE_DE_TEST, TEXTE_BANDEAU_SOCIETE_DE_TEST } from '@/lib/societesDeTest';

/**
 * Bandeau permanent et discret, en tête de la colonne de contenu, quand la
 * société active est une société de test : visible barre latérale repliée
 * comme sur mobile. Ses DSN sont des fichiers d'essai, rien n'est déposé sur
 * net-entreprises en son nom, ses salariés ne reçoivent aucun e-mail.
 */
export function BandeauSocieteDeTest() {
  const societe = useCompanyOptional()?.activeCompany;
  if (!societe?.societe_de_test) return null;
  return (
    <div
      role="status"
      title={DETAIL_SOCIETE_DE_TEST}
      className="flex items-center justify-center gap-2 border-b border-warning/40 bg-warning/10 px-4 py-1.5 text-center text-xs text-foreground print:hidden"
    >
      <FlaskConical className="h-3.5 w-3.5 shrink-0" aria-hidden />
      <span>{TEXTE_BANDEAU_SOCIETE_DE_TEST}</span>
    </div>
  );
}
