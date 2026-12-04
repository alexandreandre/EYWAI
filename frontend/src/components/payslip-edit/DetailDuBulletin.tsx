/**
 * Onglet « Détail » : le bulletin ligne par ligne, comme sur Silae (retour du
 * 04/12/2026 : « avant d'imprimer un bulletin […] j'aimerais le voir à l'écran
 * avec toutes les lignes » ; « il n'y a pas les bases »).
 *
 * Le serveur relit le bulletin enregistré (GET /api/payslips/{id}/detail) ; rien
 * n'est recalculé. Une valeur absente du bulletin s'écrit « — ». L'impression
 * détaillée (PDF) part de la même lecture.
 */

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Loader2, Printer } from 'lucide-react';

import {
  getDetailDuBulletin,
  telechargerDetailPdf,
  type DetailDuBulletin as Detail,
  type DetailValeur,
} from '@/api/payslips';
import { Chargement } from '@/components/Chargement';
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  Table,
  TableBody,
  TableCell,
  TableFooter,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import { useToast } from '@/components/ui/use-toast';
import { getUserErrorMessage } from '@/lib/errorMessages';
import { queryKeys } from '@/lib/queryKeys';
import { cn } from '@/lib/utils';
import {
  montant,
  montantDeLigne,
  statutDuBulletin,
  taux,
  valeurAvecUnite,
} from '@/features/payroll/utils/detailDuBulletin';

interface Props {
  payslipId: string;
  companyId?: string | null;
  /** Version du bulletin (updated_at) : le détail se relit après chaque changement. */
  version: string | null;
}

const NOMBRE = 'text-right tabular-nums whitespace-nowrap';

function BrutCard({ detail }: { detail: Detail }) {
  return (
    <Card data-testid="detail-brut">
      <CardHeader className="pb-2">
        <CardTitle className="text-base">Salaire brut</CardTitle>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Rubrique</TableHead>
              <TableHead className="text-right">Quantité / base</TableHead>
              <TableHead className="text-right">Taux</TableHead>
              <TableHead className="text-right">Gain</TableHead>
              <TableHead className="text-right">Retenue</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {detail.brut.lignes.length === 0 ? (
              <TableRow>
                <TableCell colSpan={5} className="text-muted-foreground">
                  Aucune ligne de brut sur ce bulletin.
                </TableCell>
              </TableRow>
            ) : (
              detail.brut.lignes.map((ligne, index) => (
                <TableRow
                  key={`${ligne.origine}-${index}`}
                  className={cn(
                    (ligne.information || ligne.sous_total) && 'italic text-muted-foreground',
                  )}
                >
                  <TableCell>
                    {ligne.libelle}
                    {ligne.corrigee ? <span title="Ligne corrigée à la main"> *</span> : null}
                    {ligne.explication ? (
                      <p className="text-xs font-normal not-italic text-muted-foreground">{ligne.explication}</p>
                    ) : null}
                  </TableCell>
                  <TableCell className={NOMBRE}>{taux(ligne.quantite)}</TableCell>
                  <TableCell className={NOMBRE}>{taux(ligne.taux)}</TableCell>
                  <TableCell className={NOMBRE}>{montantDeLigne(ligne.gain)}</TableCell>
                  <TableCell className={NOMBRE}>{montantDeLigne(ligne.retenue)}</TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
          <TableFooter>
            <TableRow className="font-semibold">
              <TableCell colSpan={3}>SALAIRE BRUT</TableCell>
              <TableCell className={NOMBRE} data-testid="detail-total-brut">
                {montant(detail.brut.total)}
              </TableCell>
              <TableCell />
            </TableRow>
          </TableFooter>
        </Table>
      </CardContent>
    </Card>
  );
}

function CotisationsCard({ detail }: { detail: Detail }) {
  const { cotisations } = detail;
  return (
    <Card data-testid="detail-cotisations">
      <CardHeader className="pb-2">
        <CardTitle className="text-base">Cotisations et contributions</CardTitle>
        <CardDescription>
          Chaque ligne avec sa base et ses taux, y compris celles que le bulletin imprimé regroupe.
        </CardDescription>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Rubrique</TableHead>
              <TableHead className="text-right">Base</TableHead>
              <TableHead className="text-right">Taux salarial %</TableHead>
              <TableHead className="text-right">Montant salarial</TableHead>
              <TableHead className="text-right">Taux patronal %</TableHead>
              <TableHead className="text-right">Montant patronal</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {cotisations.rubriques.length === 0 ? (
              <TableRow>
                <TableCell colSpan={6} className="text-muted-foreground">
                  Aucune cotisation enregistrée sur ce bulletin.
                </TableCell>
              </TableRow>
            ) : (
              cotisations.rubriques.flatMap((rubrique, r) => [
                <TableRow key={`rubrique-${r}`} className="bg-muted/50 hover:bg-muted/50">
                  <TableCell colSpan={6} className="text-xs font-semibold uppercase tracking-wide">
                    {rubrique.libelle}
                  </TableCell>
                </TableRow>,
                ...rubrique.lignes.map((ligne, l) => (
                  <TableRow key={`ligne-${r}-${l}`} data-testid={`detail-cotisation:${ligne.coti_id ?? l}`}>
                    <TableCell>
                      {ligne.libelle}
                      {ligne.corrigee ? <span title="Ligne corrigée à la main"> *</span> : null}
                    </TableCell>
                    <TableCell className={NOMBRE}>{montant(ligne.base)}</TableCell>
                    <TableCell className={NOMBRE}>{taux(ligne.taux_salarial)}</TableCell>
                    <TableCell className={NOMBRE}>{montant(ligne.montant_salarial)}</TableCell>
                    <TableCell className={NOMBRE}>{taux(ligne.taux_patronal)}</TableCell>
                    <TableCell className={NOMBRE}>{montant(ligne.montant_patronal)}</TableCell>
                  </TableRow>
                )),
              ])
            )}
          </TableBody>
          <TableFooter>
            <TableRow className="font-semibold">
              <TableCell colSpan={3}>TOTAL DES COTISATIONS ET CONTRIBUTIONS</TableCell>
              <TableCell className={NOMBRE}>{montant(cotisations.total_salarial)}</TableCell>
              <TableCell />
              <TableCell className={NOMBRE}>{montant(cotisations.total_patronal)}</TableCell>
            </TableRow>
          </TableFooter>
        </Table>
      </CardContent>
    </Card>
  );
}

function Ligne({ libelle, valeur, fort, aide }: { libelle: string; valeur: string; fort?: boolean; aide?: string | null }) {
  return (
    <div className={cn('flex items-baseline justify-between gap-4 border-b py-1.5 last:border-0', fort && 'font-semibold')}>
      <div>
        <span>{libelle}</span>
        {aide ? <p className="text-xs text-muted-foreground">{aide}</p> : null}
      </div>
      <span className={NOMBRE}>{valeur}</span>
    </div>
  );
}

function NetCard({ detail }: { detail: Detail }) {
  const { net } = detail;
  return (
    <Card data-testid="detail-net">
      <CardHeader className="pb-2">
        <CardTitle className="text-base">Net et impôt</CardTitle>
      </CardHeader>
      <CardContent className="text-sm">
        {net.lignes.map((l) => (
          <Ligne key={l.libelle} libelle={l.libelle} valeur={montant(l.montant)} />
        ))}
        {net.apres_cotisations.map((l, i) => (
          <Ligne
            key={`apres-${i}`}
            libelle={l.libelle}
            valeur={montant(l.montant)}
            aide={l.quantite !== null ? `Quantité ${taux(l.quantite)}${l.taux !== null ? ` × ${taux(l.taux)}` : ''}` : null}
          />
        ))}
        <div data-testid="detail-impot">
          <Ligne
            libelle="Impôt sur le revenu prélevé à la source"
            valeur={montant(net.impot.montant)}
            aide={`Base ${montant(net.impot.base)} · taux ${taux(net.impot.taux)} %`}
          />
        </div>
        <div data-testid="detail-net-a-payer">
          <Ligne libelle="NET À PAYER" valeur={montant(net.net_a_payer)} fort />
        </div>
        <Ligne libelle="Coût total employeur" valeur={montant(net.cout_employeur)} />
        <Ligne libelle="dont allègements de cotisations patronales" valeur={montant(net.allegements)} />
      </CardContent>
    </Card>
  );
}

function CompteursCard({ detail }: { detail: Detail }) {
  const { compteurs } = detail;
  return (
    <Card data-testid="detail-compteurs">
      <CardHeader className="pb-2">
        <CardTitle className="text-base">
          Compteurs{compteurs?.date_reference ? ` au ${compteurs.date_reference}` : ''}
        </CardTitle>
        <CardDescription>Tels que le bulletin les imprime, à la fin du mois.</CardDescription>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        {!compteurs ? (
          <p className="text-sm text-muted-foreground">Compteurs non enregistrés sur ce bulletin.</p>
        ) : (
          <>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead />
                  {compteurs.colonnes.map((c) => (
                    <TableHead key={c.titre} className="text-right">
                      {c.titre}
                      {c.periode ? <span className="block text-[11px] font-normal">{c.periode}</span> : null}
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {(['acquis', 'pris', 'solde'] as const).map((cle) => (
                  <TableRow key={cle} className={cn(cle === 'solde' && 'font-semibold')}>
                    <TableCell className="capitalize">{cle}</TableCell>
                    {compteurs.colonnes.map((c) => (
                      <TableCell key={c.titre} className={NOMBRE} data-testid={`detail-compteur:${c.titre}:${cle}`}>
                        {valeurAvecUnite(c[cle], c.unite)}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {compteurs.notes.length > 0 ? (
              <ul className="mt-2 list-disc pl-5 text-xs text-muted-foreground">
                {compteurs.notes.map((n) => (
                  <li key={n}>{n}</li>
                ))}
              </ul>
            ) : null}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function ValeursCard({
  titre,
  testId,
  valeurs,
  vide,
  description,
}: {
  titre: string;
  testId: string;
  valeurs: DetailValeur[] | null;
  vide: string;
  description?: string;
}) {
  return (
    <Card data-testid={testId}>
      <CardHeader className="pb-2">
        <CardTitle className="text-base">{titre}</CardTitle>
        {description ? <CardDescription>{description}</CardDescription> : null}
      </CardHeader>
      <CardContent className="text-sm">
        {!valeurs || valeurs.length === 0 ? (
          <p className="text-muted-foreground">{vide}</p>
        ) : (
          valeurs.map((v) => (
            <Ligne key={v.libelle} libelle={v.libelle} valeur={valeurAvecUnite(v.valeur, v.unite)} aide={v.aide} />
          ))
        )}
      </CardContent>
    </Card>
  );
}

export function DetailDuBulletin({ payslipId, companyId, version }: Props) {
  const { toast } = useToast();
  const [impression, setImpression] = useState(false);
  const lecture = useQuery({
    queryKey: queryKeys.detailDuBulletin(companyId ?? undefined, payslipId, version),
    queryFn: () => getDetailDuBulletin(payslipId, companyId),
    staleTime: 30_000,
    // L'échec est écrit dans l'onglet (« Détail du bulletin non chargé »).
    meta: { erreurAffichee: true },
  });

  const imprimer = async () => {
    setImpression(true);
    try {
      await telechargerDetailPdf(payslipId, companyId);
    } catch (error) {
      toast({
        title: 'PDF détaillé non préparé',
        description: getUserErrorMessage(error, 'Réessayez dans un instant.'),
        variant: 'destructive',
      });
    } finally {
      setImpression(false);
    }
  };

  if (lecture.isLoading) {
    return <Chargement label="Chargement du détail du bulletin…" />;
  }
  if (lecture.isError || !lecture.data) {
    return (
      <Alert variant="destructive" data-testid="detail-non-charge">
        <AlertTitle>Détail du bulletin non chargé</AlertTitle>
        <AlertDescription className="space-y-2">
          <p>{getUserErrorMessage(lecture.error, 'Le détail n’a pas pu être lu.')}</p>
          <Button type="button" size="sm" variant="outline" onClick={() => void lecture.refetch()}>
            Réessayer
          </Button>
        </AlertDescription>
      </Alert>
    );
  }

  const detail = lecture.data;
  return (
    <div className="space-y-4" data-testid="detail-bulletin">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={detail.bulletin.statut === 'valide' ? 'default' : 'outline'} data-testid="detail-statut">
              {statutDuBulletin(detail.bulletin.statut)}
            </Badge>
            {detail.entete.du && detail.entete.au ? (
              <span className="text-sm text-muted-foreground">
                Période du {detail.entete.du} au {detail.entete.au}
              </span>
            ) : null}
          </div>
          <p className="text-sm text-muted-foreground">
            Toutes les lignes du bulletin enregistré, avec leurs bases et leurs taux. « — » : valeur
            absente du bulletin ; * : ligne corrigée à la main.
          </p>
        </div>
        <Button type="button" variant="outline" onClick={() => void imprimer()} disabled={impression} data-testid="detail-imprimer">
          {impression ? <Loader2 className="mr-2 h-4 w-4 animate-spin" aria-hidden /> : <Printer className="mr-2 h-4 w-4" aria-hidden />}
          Imprimer le détail (PDF)
        </Button>
      </div>

      <BrutCard detail={detail} />
      <CotisationsCard detail={detail} />
      <div className="grid gap-4 lg:grid-cols-2">
        <NetCard detail={detail} />
        <ValeursCard
          titre="Heures du mois"
          testId="detail-heures"
          valeurs={detail.heures}
          vide="Aucune heure lue sur ce bulletin."
          description={detail.aide_heures}
        />
      </div>
      <CompteursCard detail={detail} />
      <ValeursCard
        titre="Cumuls de l'année"
        testId="detail-cumuls"
        valeurs={detail.cumuls}
        vide="Cumuls non enregistrés sur ce bulletin."
      />
    </div>
  );
}
