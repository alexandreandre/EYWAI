import { useEffect, useRef, useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { FileSearch, Plus, Trash2 } from 'lucide-react';

import {
  lireFicheOc,
  updateParametrageDsn,
  type ContratComplementaire,
  type FicheOcLue,
  type ParametrageDsn,
} from '@/api/dsnParametrage';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table';
import {
  ajouterLesContratsDeLaFiche,
  ordresEnDouble,
  tauxOuMontant,
} from '@/features/company/utils/contratsComplementaires';
import { useToast } from '@/hooks/use-toast';
import { pluriel } from '@/lib/pluriel';

function messageErreur(e: unknown): string {
  const err = e as { response?: { data?: { detail?: string } } };
  return err?.response?.data?.detail || 'Réessayez dans un instant.';
}

const COLONNES: { cle: keyof ContratComplementaire; libelle: string; code: string; aide?: string }[] = [
  { cle: 'reference', libelle: 'Référence', code: '15.001' },
  { cle: 'organisme', libelle: 'Organisme', code: '15.002', aide: 'P0942' },
  { cle: 'delegataire', libelle: 'Délégataire', code: '15.003' },
  { cle: 'nature', libelle: 'Nature', code: '15.004', aide: '01' },
  { cle: 'ordre', libelle: 'Ordre', code: '15.005' },
  { cle: 'libelle', libelle: 'Libellé', code: '' },
];

/**
 * Contrats complémentaires (prévoyance, santé) de la DSN, lot OC du 26/12/2026 : la liste
 * se corrige à la main, ou se complète en lisant une fiche de paramétrage d'organisme
 * (DSN-FPOC, même un scan) : Martine propose, la RH vérifie puis enregistre.
 */
export function ContratsComplementairesSection({
  data,
  readOnly,
  queryKey,
}: {
  data: ParametrageDsn;
  readOnly: boolean;
  queryKey: unknown[];
}) {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const fichierRef = useRef<HTMLInputElement>(null);
  const [contrats, setContrats] = useState<ContratComplementaire[]>(data.organismes_complementaires ?? []);
  const [fiche, setFiche] = useState<FicheOcLue | null>(null);

  useEffect(() => {
    setContrats(data.organismes_complementaires ?? []);
  }, [data.organismes_complementaires]);

  const enregistrer = useMutation({
    mutationFn: () => updateParametrageDsn({ organismes_complementaires: contrats }),
    onSuccess: (enregistre) => {
      queryClient.setQueryData(queryKey, enregistre);
      toast({ title: 'Contrats complémentaires enregistrés' });
    },
    onError: (e) => toast({ title: 'Non enregistré', description: messageErreur(e), variant: 'destructive' }),
  });

  const lire = useMutation({
    mutationFn: (f: File) => lireFicheOc(f),
    onSuccess: (lue) => setFiche(lue),
    onError: (e) => toast({ title: 'Fiche non lue', description: messageErreur(e), variant: 'destructive' }),
  });

  const doubles = ordresEnDouble(contrats);
  const occupe = enregistrer.isPending || lire.isPending;
  const modifier = (i: number, cle: keyof ContratComplementaire, valeur: string) =>
    setContrats((liste) => liste.map((c, j) => (j === i ? { ...c, [cle]: valeur } : c)));

  return (
    <section className="space-y-3">
      <h4 className="text-sm font-medium">Contrats complémentaires (prévoyance, santé)</h4>
      <p className="text-xs text-muted-foreground">
        Bloc S21.G00.15 de la DSN. L’ordre est ce que visent les blocs des salariés : ne le changez
        plus une fois une DSN déposée. Une fiche de paramétrage d’organisme se lit directement, même
        scannée : vérifiez la proposition, puis enregistrez.
      </p>

      <div className="overflow-x-auto rounded-md border">
        <Table>
          <TableHeader>
            <TableRow>
              {COLONNES.map((c) => (
                <TableHead key={String(c.cle)} className="whitespace-nowrap">
                  {c.libelle}
                  {c.code ? <span className="ml-1 text-[10px] text-muted-foreground">{c.code}</span> : null}
                </TableHead>
              ))}
              <TableHead />
            </TableRow>
          </TableHeader>
          <TableBody>
            {contrats.length === 0 ? (
              <TableRow>
                <TableCell colSpan={COLONNES.length + 1} className="text-sm text-muted-foreground">
                  Aucun contrat : reprenez une DSN déposée, lisez une fiche de paramétrage ou ajoutez-en un.
                </TableCell>
              </TableRow>
            ) : (
              contrats.map((contrat, i) => (
                <TableRow key={`${contrat.ordre ?? ''}-${i}`}>
                  {COLONNES.map((c) => (
                    <TableCell key={String(c.cle)} className="p-1">
                      <Input
                        aria-label={`${c.libelle} du contrat ${i + 1}`}
                        value={String(contrat[c.cle] ?? '')}
                        placeholder={c.aide}
                        disabled={readOnly || occupe}
                        className={c.cle === 'libelle' ? 'min-w-[140px]' : 'min-w-[90px]'}
                        onChange={(e) => modifier(i, c.cle, e.target.value)}
                      />
                    </TableCell>
                  ))}
                  <TableCell className="p-1">
                    {!readOnly ? (
                      <Button
                        type="button"
                        variant="ghost"
                        size="icon"
                        aria-label="Retirer le contrat"
                        disabled={occupe}
                        onClick={() => setContrats((liste) => liste.filter((_, j) => j !== i))}
                      >
                        <Trash2 className="h-4 w-4" />
                      </Button>
                    ) : null}
                  </TableCell>
                </TableRow>
              ))
            )}
          </TableBody>
        </Table>
      </div>

      {doubles.length > 0 ? (
        <Alert>
          <AlertDescription>Ordre en double : {doubles.join(', ')}. Chaque contrat a le sien.</AlertDescription>
        </Alert>
      ) : null}

      {!readOnly ? (
        <div className="flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={occupe}
            onClick={() => setContrats((liste) => [...liste, { reference: '', organisme: '', nature: '01', ordre: '' }])}
          >
            <Plus className="mr-1 h-4 w-4" /> Ajouter un contrat
          </Button>
          <input
            ref={fichierRef}
            type="file"
            accept=".pdf,.jpg,.jpeg,.png"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) lire.mutate(f);
              e.target.value = '';
            }}
          />
          <Button type="button" variant="outline" size="sm" disabled={occupe} onClick={() => fichierRef.current?.click()}>
            <FileSearch className="mr-1 h-4 w-4" />
            {lire.isPending ? 'Lecture de la fiche…' : 'Lire une fiche de paramétrage'}
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={occupe || doubles.length > 0}
            onClick={() => enregistrer.mutate()}
          >
            {enregistrer.isPending ? 'Enregistrement…' : 'Enregistrer les contrats'}
          </Button>
        </div>
      ) : null}

      {fiche ? (
        <div className="space-y-2 rounded-md border border-dashed p-3">
          <p className="text-sm font-medium">
            Fiche lue : {pluriel(fiche.contrats.length, 'contrat')}, {pluriel(fiche.lignes.length, 'ligne')} de
            cotisation ({pluriel(fiche.pages, 'page')}). À vérifier avant d’ajouter.
          </p>
          {fiche.avertissements.length > 0 ? (
            <p className="text-xs text-amber-700">{fiche.avertissements.join(' ')}</p>
          ) : null}
          <div className="max-h-72 overflow-auto rounded border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Organisme</TableHead>
                  <TableHead>Contrat</TableHead>
                  <TableHead>Début</TableHead>
                  <TableHead>Population</TableHead>
                  <TableHead>Base</TableHead>
                  <TableHead>Taux ou montant</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {fiche.lignes.map((l, i) => (
                  <TableRow key={i}>
                    <TableCell>{l.organisme}</TableCell>
                    <TableCell>
                      {l.reference} <span className="text-xs text-muted-foreground">{l.libelle_contrat}</span>
                    </TableCell>
                    <TableCell>{l.debut_validite}</TableCell>
                    <TableCell>
                      {l.code_population} <span className="text-xs text-muted-foreground">{l.libelle_population}</span>
                    </TableCell>
                    <TableCell>
                      {l.type_base} <span className="text-xs text-muted-foreground">{l.libelle_base}</span>
                    </TableCell>
                    <TableCell>{tauxOuMontant(l)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <p className="text-xs text-muted-foreground">
            Les taux et forfaits restent à reporter dans les formules de prévoyance et de mutuelle de
            la société : Martine ne les modifie pas d’elle-même.
          </p>
          <div className="flex gap-2">
            <Button
              type="button"
              size="sm"
              onClick={() => {
                const { contrats: liste, ajoutes } = ajouterLesContratsDeLaFiche(contrats, fiche.contrats);
                setContrats(liste);
                setFiche(null);
                toast({
                  title: ajoutes ? `${pluriel(ajoutes, 'contrat')} ajouté${ajoutes > 1 ? 's' : ''}` : 'Contrats déjà présents',
                  description: 'Vérifiez puis cliquez « Enregistrer les contrats ».',
                });
              }}
            >
              Ajouter les contrats de la fiche
            </Button>
            <Button type="button" size="sm" variant="ghost" onClick={() => setFiche(null)}>
              Fermer
            </Button>
          </div>
        </div>
      ) : null}
    </section>
  );
}
