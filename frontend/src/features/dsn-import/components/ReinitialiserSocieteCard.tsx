import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { FlaskConical, RotateCcw } from 'lucide-react';
import { fetchSocieteDeTest } from '@/api/dsnImport';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { ReinitialiserSocieteDialog } from './ReinitialiserSocieteDialog';

type Props = {
  companyId: string | null | undefined;
  companyName?: string | null;
};

/**
 * Sur la page « Importer des DSN », seulement pour une société de test
 * (`companies.societe_de_test`, dit par le serveur) : la remettre à vide pour
 * recommencer les essais (02/12/2026).
 */
export function ReinitialiserSocieteCard({ companyId, companyName }: Props) {
  const [ouvert, setOuvert] = useState(false);
  const deTest = useQuery({
    queryKey: ['dsn-import-societe-de-test', companyId],
    queryFn: () => fetchSocieteDeTest(companyId as string),
    enabled: Boolean(companyId),
    staleTime: 60_000,
    retry: false,
  });

  if (companyId && deTest.isError) {
    return (
      <p className="text-sm text-destructive">
        Martine n&apos;a pas pu vérifier si cette société est une société de test : rechargez la page
        pour voir « Réinitialiser cette société de test ».
      </p>
    );
  }
  if (!companyId || deTest.data !== true) return null;

  return (
    <Card className="border-dashed">
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <FlaskConical className="h-4 w-4 text-muted-foreground" />
          Société de test
        </CardTitle>
        <CardDescription>
          {companyName ? `« ${companyName} » est une société de test` : 'Cette société est une société de test'}
          {' '}: vous pouvez la remettre entièrement à vide (salariés, bulletins, DSN de test, dépôts,
          identité) pour recommencer. Elle reprend son nom d&apos;avant le premier dépôt ; les accès
          des RH, des administrateurs et de l&apos;expert-comptable restent.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Button type="button" variant="outline" className="gap-2" onClick={() => setOuvert(true)}>
          <RotateCcw className="h-4 w-4" />
          Réinitialiser cette société de test
        </Button>
      </CardContent>
      <ReinitialiserSocieteDialog companyId={companyId} open={ouvert} onOpenChange={setOuvert} />
    </Card>
  );
}
