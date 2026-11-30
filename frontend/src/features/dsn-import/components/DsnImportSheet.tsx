import type { DsnImportLaunchConfig } from '@/api/dsnImport';
import { DsnImportWizard } from './DsnImportWizard';
import type { EspaceImportDsn } from '../lib/importRh';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet';

type Props = {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  launchConfig: DsnImportLaunchConfig | null;
  initialFiles?: File[];
  sessionKey?: string | null;
  onCommitStarted?: (batchId: string) => void;
  onContinueOnboarding?: (companyId: string) => void;
  /** `rh` : l'écran du RH de la société, en mots simples. */
  espace?: EspaceImportDsn;
};

function sheetTitle(config: DsnImportLaunchConfig | null, espace: EspaceImportDsn): string {
  if (espace === 'rh') return config?.resumeBatchId ? 'Reprendre un dépôt de DSN' : 'Déposer des DSN';
  if (!config) return 'Import DSN';
  if (config.mode === 'onboarding') return 'Nouveau dossier (onboarding)';
  if (config.reimport && config.suggestedPeriod) {
    return `Réimporter — ${config.suggestedPeriod}`;
  }
  if (config.suggestedPeriod) return `Import DSN — ${config.suggestedPeriod}`;
  return 'Import DSN mensuel';
}

function sheetDescription(config: DsnImportLaunchConfig | null, espace: EspaceImportDsn): string {
  if (espace === 'rh') {
    return 'Un fichier par mois. Martine lit les fichiers, vous montre ce qu’elle va faire, puis attend votre validation.';
  }
  if (!config) return '';
  if (config.mode === 'onboarding') {
    return 'Constituez le dossier paie initial (plusieurs mois possibles).';
  }
  if (config.reimport) {
    return 'Remplace les cumuls du mois et relance la réconciliation effectifs. Les fiches salariés existantes ne sont pas supprimées automatiquement — une option permet de retirer les salariés importés par erreur.';
  }
  return 'Analysez et validez la DSN mensuelle sans quitter la vue d\u2019ensemble.';
}

export function DsnImportSheet({
  open,
  onOpenChange,
  launchConfig,
  initialFiles,
  sessionKey,
  onCommitStarted,
  onContinueOnboarding,
  espace = 'super_admin',
}: Props) {
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="right" className="flex w-full flex-col overflow-y-auto sm:max-w-[640px]">
        <SheetHeader className="shrink-0 text-left">
          <SheetTitle>{sheetTitle(launchConfig, espace)}</SheetTitle>
          <SheetDescription>{sheetDescription(launchConfig, espace)}</SheetDescription>
        </SheetHeader>
        {launchConfig && sessionKey && (
          <div className="mt-4 flex-1 pb-6">
            <DsnImportWizard
              key={sessionKey}
              launchConfig={launchConfig}
              initialFiles={initialFiles}
              embedded
              onResetLaunch={() => onOpenChange(false)}
              onCommitStarted={onCommitStarted}
              onContinueOnboarding={onContinueOnboarding}
              espace={espace}
            />
          </div>
        )}
      </SheetContent>
    </Sheet>
  );
}
