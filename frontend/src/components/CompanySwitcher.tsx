/**
 * CompanySwitcher : Sélecteur d'entreprise pour utilisateurs multi-entreprises
 *
 * Affiche :
 * - Rien si l'utilisateur n'a accès qu'à une entreprise
 * - Un dropdown si l'utilisateur a accès à plusieurs entreprises
 * - Variante `sidebar` : logo du groupe à gauche + sélecteur (sidebar RH déployée)
 * - Les sociétés de test portent leur pastille ; un compte RH ou admin y crée une
 *   société de test, et supprime celle où il se trouve s'il l'a créée. Le
 *   sélecteur s'affiche donc aussi pour un tel compte à une seule société.
 */

import { useState } from 'react';
import { useCompany, type CompanyAccess } from '@/contexts/CompanyContext';
import { useSocietesDeTest } from '@/hooks/useSocietesDeTest';
import { Building2, ChevronDown, Check, FlaskConical, Trash2 } from 'lucide-react';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { BadgeSocieteDeTest } from '@/components/societes-de-test/BadgeSocieteDeTest';
import { CreerSocieteDeTestDialog } from '@/components/societes-de-test/CreerSocieteDeTestDialog';
import { SupprimerSocieteDeTestDialog } from '@/components/societes-de-test/SupprimerSocieteDeTestDialog';
import { cn } from '@/lib/utils';
import { log } from '@/lib/logger';

type CompanySwitcherProps = {
  variant?: 'default' | 'sidebar';
};

function useCompanySwitcherState() {
  const { accessibleCompanies, activeCompany, setActiveCompany, isLoading, error } = useCompany();
  const { peutCreer, peutSupprimer, afficherSelecteur } = useSocietesDeTest();

  const groupedCompanies: Record<string, CompanyAccess[]> = {};
  accessibleCompanies.forEach((company) => {
    if (company.group_id) {
      if (!groupedCompanies[company.group_id]) {
        groupedCompanies[company.group_id] = [];
      }
      groupedCompanies[company.group_id].push(company);
    }
  });

  const activeCompanyGroup =
    activeCompany?.group_id && groupedCompanies[activeCompany.group_id]?.length > 1
      ? groupedCompanies[activeCompany.group_id][0]
      : null;

  return {
    accessibleCompanies,
    activeCompany,
    setActiveCompany,
    isLoading,
    error,
    activeCompanyGroup,
    peutCreer,
    peutSupprimer,
    afficherSelecteur,
  };
}

function CompanyListItems({
  accessibleCompanies,
  activeCompany,
  setActiveCompany,
}: {
  accessibleCompanies: CompanyAccess[];
  activeCompany: CompanyAccess | null;
  setActiveCompany: (companyId: string) => void;
}) {
  return (
    <>
      {accessibleCompanies.map((company) => {
        const isActive = activeCompany?.company_id === company.company_id;

        return (
          <DropdownMenuItem
            key={company.company_id}
            onClick={() => setActiveCompany(company.company_id)}
            className={cn('cursor-pointer', isActive && 'bg-accent')}
          >
            <div className="flex items-center justify-between w-full gap-2">
              <div className="flex flex-col flex-1 min-w-0">
                <span className="flex min-w-0 items-center gap-1.5">
                  <span className="font-medium truncate">{company.company_name}</span>
                  {company.societe_de_test && <BadgeSocieteDeTest compact />}
                </span>
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  <span className="capitalize">{company.role}</span>
                  {company.siret && (
                    <>
                      <span>•</span>
                      <span className="font-mono">{company.siret}</span>
                    </>
                  )}
                </div>
              </div>
              {isActive && <Check className="h-4 w-4 text-primary flex-shrink-0" />}
            </div>
          </DropdownMenuItem>
        );
      })}
    </>
  );
}

export function CompanySwitcher({ variant = 'default' }: CompanySwitcherProps) {
  const {
    accessibleCompanies,
    activeCompany,
    setActiveCompany,
    isLoading,
    error,
    activeCompanyGroup,
    peutCreer,
    peutSupprimer,
    afficherSelecteur,
  } = useCompanySwitcherState();
  const [creationOuverte, setCreationOuverte] = useState(false);
  const [suppressionOuverte, setSuppressionOuverte] = useState(false);

  try {
    if (isLoading) {
      return (
        <div
          className={cn(
            'flex items-center gap-2 px-3 py-2 bg-muted rounded-md animate-pulse',
            variant === 'sidebar' && 'w-full justify-center',
          )}
        >
          <Building2 className="h-4 w-4" />
          <span className="text-sm">Chargement...</span>
        </div>
      );
    }

    if (error) {
      log.warn('[CompanySwitcher]', error);
    }

    if (!afficherSelecteur) {
      return null;
    }

    const dialogues = (
      <>
        {peutCreer && (
          <CreerSocieteDeTestDialog open={creationOuverte} onOpenChange={setCreationOuverte} />
        )}
        {peutSupprimer && activeCompany && (
          <SupprimerSocieteDeTestDialog
            societe={activeCompany}
            open={suppressionOuverte}
            onOpenChange={setSuppressionOuverte}
          />
        )}
      </>
    );

    const menuContent = (
      <DropdownMenuContent
        align="start"
        className={variant === 'sidebar' ? 'w-[var(--radix-dropdown-menu-trigger-width)] min-w-[220px]' : 'w-[280px]'}
      >
        <DropdownMenuLabel className="text-xs text-muted-foreground">
          Mes entreprises ({accessibleCompanies.length})
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <CompanyListItems
          accessibleCompanies={accessibleCompanies}
          activeCompany={activeCompany}
          setActiveCompany={setActiveCompany}
        />
        {(peutCreer || peutSupprimer) && <DropdownMenuSeparator />}
        {peutCreer && (
          <DropdownMenuItem className="cursor-pointer" onSelect={() => setCreationOuverte(true)}>
            <FlaskConical className="mr-2 h-4 w-4 text-muted-foreground" aria-hidden />
            Créer une société de test
          </DropdownMenuItem>
        )}
        {peutSupprimer && (
          <DropdownMenuItem
            className="cursor-pointer text-destructive focus:text-destructive"
            onSelect={() => setSuppressionOuverte(true)}
          >
            <Trash2 className="mr-2 h-4 w-4" aria-hidden />
            Supprimer cette société de test
          </DropdownMenuItem>
        )}
      </DropdownMenuContent>
    );

    const pastilleActive = activeCompany?.societe_de_test ? <BadgeSocieteDeTest /> : null;

    if (variant === 'sidebar') {
      const groupLogo = activeCompanyGroup?.group_logo_url ? (
        <img
          src={activeCompanyGroup.group_logo_url}
          alt={`Logo ${activeCompanyGroup.group_name || 'groupe'}`}
          className="h-9 w-9 shrink-0 object-contain"
          style={{ transform: `scale(${activeCompanyGroup.group_logo_scale || 1.0})` }}
        />
      ) : activeCompanyGroup?.group_name ? (
        <span
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md bg-muted px-1 text-center text-[10px] font-medium leading-tight text-muted-foreground"
          title={activeCompanyGroup.group_name}
        >
          {activeCompanyGroup.group_name.slice(0, 3).toUpperCase()}
        </span>
      ) : null;

      return (
        <div className="flex w-full items-center gap-2 border-b border-border/60 pb-3">
          {groupLogo}
          {/* Non modal : le menu se referme proprement quand une fenêtre de
              société de test s'ouvre depuis lui. */}
          <DropdownMenu modal={false}>
            <DropdownMenuTrigger className="flex min-w-0 flex-1 items-center gap-2 rounded-md border border-border/60 bg-muted/40 px-2 py-2 text-left transition-colors hover:bg-muted outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2">
              {!groupLogo && <Building2 className="h-4 w-4 shrink-0 text-primary" />}
              <div className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium">
                  {activeCompany?.company_name || 'Sélectionner une entreprise'}
                </span>
                {activeCompany && (
                  <span className="flex min-w-0 items-center gap-1.5">
                    <span className="truncate text-xs capitalize text-muted-foreground">
                      {activeCompany.role}
                    </span>
                    {pastilleActive}
                  </span>
                )}
              </div>
              <ChevronDown className="h-4 w-4 shrink-0 opacity-50" />
            </DropdownMenuTrigger>
            {menuContent}
          </DropdownMenu>
          {dialogues}
        </div>
      );
    }

    return (
      <div className="flex items-center gap-2">
        {activeCompanyGroup?.group_logo_url && (
          <div className="flex-shrink-0">
            <img
              src={activeCompanyGroup.group_logo_url}
              alt={`Logo ${activeCompanyGroup.group_name || 'groupe'}`}
              className="h-8 w-8 object-contain"
              style={{ transform: `scale(${activeCompanyGroup.group_logo_scale || 1.0})` }}
            />
          </div>
        )}

        <DropdownMenu modal={false}>
          <DropdownMenuTrigger className="flex items-center gap-2 px-3 py-2 bg-muted/50 rounded-md hover:bg-muted transition-colors outline-none focus:ring-2 focus:ring-ring focus:ring-offset-2">
            <Building2 className="h-4 w-4 text-primary flex-shrink-0" />
            <div className="flex flex-col items-start min-w-0">
              <span className="text-sm font-medium truncate max-w-[200px]">
                {activeCompany?.company_name || 'Sélectionner une entreprise'}
              </span>
              {activeCompany && (
                <span className="flex items-center gap-1.5">
                  <span className="text-xs text-muted-foreground capitalize">
                    {activeCompany.role}
                  </span>
                  {pastilleActive}
                </span>
              )}
            </div>
            <ChevronDown className="h-4 w-4 opacity-50 flex-shrink-0 ml-auto" />
          </DropdownMenuTrigger>
          {menuContent}
        </DropdownMenu>
        {dialogues}
      </div>
    );
  } catch (err) {
    log.error('[CompanySwitcher] erreur de rendu', err);
    return null;
  }
}

/**
 * Variante compacte pour la barre de navigation mobile
 */
export function CompanySwitcherCompact() {
  const { accessibleCompanies, activeCompany, setActiveCompany, isLoading } = useCompany();

  if (isLoading || accessibleCompanies.length <= 1) {
    return null;
  }

  return (
    <DropdownMenu>
      <DropdownMenuTrigger className="flex items-center gap-1 px-2 py-1 bg-muted/50 rounded hover:bg-muted transition-colors">
        <Building2 className="h-3 w-3" />
        <span className="text-xs font-medium max-w-[100px] truncate">
          {activeCompany?.company_name}
        </span>
        {activeCompany?.societe_de_test && <BadgeSocieteDeTest compact />}
        <ChevronDown className="h-3 w-3 opacity-50" />
      </DropdownMenuTrigger>

      <DropdownMenuContent align="start" className="w-[240px]">
        {accessibleCompanies.map((company) => {
          const isActive = activeCompany?.company_id === company.company_id;

          return (
            <DropdownMenuItem
              key={company.company_id}
              onClick={() => setActiveCompany(company.company_id)}
              className={cn('cursor-pointer', isActive && 'bg-accent')}
            >
              <div className="flex items-center justify-between w-full gap-2">
                <span className="flex min-w-0 items-center gap-1.5">
                  <span className="text-sm truncate">{company.company_name}</span>
                  {company.societe_de_test && <BadgeSocieteDeTest compact />}
                </span>
                {isActive && <Check className="h-3 w-3" />}
              </div>
            </DropdownMenuItem>
          );
        })}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
