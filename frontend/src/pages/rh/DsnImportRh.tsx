// Page RH : déposer les DSN de ses sociétés (E4, 30/11/2026).
//
// Le RH ou l'administrateur de la société dépose lui-même les DSN que l'ancien
// logiciel a produites. Martine reconnaît chaque société par son SIRET : une
// société qu'il suit déjà est complétée, une société nouvelle est créée et
// partagée avec les personnes qui ont accès à sa société active ; une société
// suivie par un autre compte est refusée. Les options de l'équipe Martine
// (rattachement manuel, remplacement forcé, matrice de couverture) n'y sont pas.
// Une société de test peut s'y remettre à vide (« Réinitialiser cette société
// de test », 02/12/2026) : c'est ici qu'on recommence les essais de dépôt.

import { useCallback, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { FileUp } from 'lucide-react';

import { RhPageHeader } from '@/components/layout';
import { Button } from '@/components/ui/button';
import { Card, CardContent } from '@/components/ui/card';
import { useAuth } from '@/contexts/AuthContext';
import { useCompany } from '@/contexts/CompanyContext';
import type { DsnImportLaunchConfig, DsnImportMode } from '@/api/dsnImport';
import { DsnImportHistory } from '@/features/dsn-import/components/DsnImportHistory';
import { DsnImportSheet } from '@/features/dsn-import/components/DsnImportSheet';
import { ReinitialiserSocieteCard } from '@/features/dsn-import/components/ReinitialiserSocieteCard';
import { useDsnImportCommitWatcher } from '@/features/dsn-import/hooks/useDsnImportCommitWatcher';
import { peutImporterDesDsn } from '@/features/dsn-import/lib/importRh';
import { isPlatformAdmin } from '@/lib/platformAdmin';

export default function DsnImportRh() {
  const queryClient = useQueryClient();
  const { user } = useAuth();
  const { activeCompany } = useCompany();
  const [sheetOpen, setSheetOpen] = useState(false);
  const [launchConfig, setLaunchConfig] = useState<DsnImportLaunchConfig | null>(null);
  const [sessionKey, setSessionKey] = useState<string | null>(null);
  const [committingBatchId, setCommittingBatchId] = useState<string | null>(null);

  const autorise = peutImporterDesDsn({
    role: activeCompany?.role,
    consultation: user?.consultation,
    platformAdmin: isPlatformAdmin(user),
  });

  useDsnImportCommitWatcher(committingBatchId, {
    enabled: !sheetOpen,
    onFinished: () => setCommittingBatchId(null),
  });

  const ouvrir = useCallback((config: DsnImportLaunchConfig) => {
    setSessionKey(crypto.randomUUID());
    setLaunchConfig(config);
    setSheetOpen(true);
  }, []);

  const fermer = useCallback(() => {
    setSheetOpen(false);
    setLaunchConfig(null);
    void queryClient.refetchQueries({ queryKey: ['dsn-import-batches'] });
    void queryClient.invalidateQueries({ queryKey: ['dsn-coverage'] });
  }, [queryClient]);

  const reprendre = useCallback(
    (batch: { id: string; summary?: Record<string, unknown> }) => {
      ouvrir({
        mode: (batch.summary?.import_mode as DsnImportMode) || 'onboarding',
        resumeBatchId: batch.id,
      });
    },
    [ouvrir],
  );

  return (
    <div className="space-y-6">
      <RhPageHeader
        title="Importer des DSN"
        description="Les DSN que l’ancien logiciel a envoyées : Martine en reprend la société, les salariés et les cumuls de paie de l’année."
      />

      <Card>
        <CardContent className="space-y-4 pt-6 text-sm">
          {autorise ? (
            <>
              <ul className="ml-5 list-disc space-y-1.5 text-muted-foreground">
                <li>Déposez un fichier par mois, autant de mois que vous voulez en une fois.</li>
                <li>
                  Martine reconnaît chaque société par son SIRET. Une société que vous suivez déjà est
                  complétée. Une société vide de Martine (ni SIRET ni salarié), comme celle préparée
                  pour votre premier dépôt, reçoit la société de la DSN : nom, SIRET, convention
                  collective, salariés, depuis cette société active. Sinon, une société nouvelle est
                  créée et partagée avec les personnes qui ont accès à{' '}
                  {activeCompany?.company_name ?? 'votre société'}.
                </li>
                <li>
                  Pour reprendre la paie d’une société, déposez ensemble toutes ses DSN de l’année,
                  de janvier au dernier mois payé par l’ancien logiciel, et cochez « Reprendre la
                  paie » à la validation : Martine enchaînera sur ses cumuls le mois suivant.
                </li>
                <li>Rien n’est enregistré avant que vous ayez relu et validé.</li>
              </ul>
              <Button onClick={() => ouvrir({ mode: 'onboarding' })}>
                <FileUp className="mr-2 h-4 w-4" />
                Déposer des DSN
              </Button>
            </>
          ) : (
            <p className="text-muted-foreground">
              L’import des DSN est réservé aux responsables RH et aux administrateurs de la
              société. Demandez à l’administrateur de votre société de vous en donner le rôle.
            </p>
          )}
        </CardContent>
      </Card>

      {autorise && <DsnImportHistory onResume={reprendre} />}

      {autorise && (
        <ReinitialiserSocieteCard
          companyId={activeCompany?.company_id}
          companyName={activeCompany?.company_name}
        />
      )}

      <DsnImportSheet
        open={sheetOpen}
        onOpenChange={(open) => {
          if (!open) fermer();
          else setSheetOpen(true);
        }}
        launchConfig={launchConfig}
        sessionKey={sessionKey}
        onCommitStarted={setCommittingBatchId}
        espace="rh"
      />
    </div>
  );
}
