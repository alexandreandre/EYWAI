import { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  getParametrageDsn,
  reprendreParametrageDsn,
  updateParametrageDsn,
  type ContactDeclaration,
  type ParametrageDsn,
  type ParametrageDsnUpdate,
} from '@/api/dsnParametrage';
import {
  CHAMPS_CONTACT,
  CHAMPS_URSSAF,
  CHAMPS_EMETTEUR,
  depuisLeServeur,
  phraseUrssaf,
  versLaRequete,
  type Formulaire,
} from '@/features/company/utils/dsnParametrage';
import { Alert, AlertDescription } from '@/components/ui/alert';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Skeleton } from '@/components/ui/skeleton';
import { useToast } from '@/hooks/use-toast';
import { useConfirmation } from '@/hooks/useConfirmation';
import { pluriel } from '@/lib/pluriel';
import { ContratsComplementairesSection } from '@/features/company/components/ContratsComplementairesSection';
import { AlertTriangle, CheckCircle2, FileUp, Plus, Send, Trash2 } from 'lucide-react';

function contactVide(): ContactDeclaration {
  return { nom: '', telephone: '', email: '', code_destinataire: '01' };
}

function messageDErreur(e: unknown, defaut: string): string {
  const err = e as { response?: { data?: { detail?: string } } };
  return err.response?.data?.detail ?? defaut;
}

export default function DsnParametrageCard({ readOnly = false }: { readOnly?: boolean }) {
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const { demander, fenetre } = useConfirmation();
  const fichierRef = useRef<HTMLInputElement>(null);
  const queryKey = ['dsn-parametrage'];

  const { data, isLoading, isError } = useQuery({ queryKey, queryFn: getParametrageDsn });
  const [form, setForm] = useState<Formulaire | null>(null);

  useEffect(() => {
    if (data) setForm(depuisLeServeur(data));
  }, [data]);

  const apresEnregistrement = (enregistre: ParametrageDsn, titre: string) => {
    queryClient.setQueryData(queryKey, enregistre);
    setForm(depuisLeServeur(enregistre));
    toast({ title: titre });
  };

  const enregistrer = useMutation({
    mutationFn: (payload: ParametrageDsnUpdate) => updateParametrageDsn(payload),
    onSuccess: (enregistre) => apresEnregistrement(enregistre, 'Réglages DSN enregistrés'),
    onError: (e) =>
      toast({ title: 'Erreur', description: messageDErreur(e, 'Enregistrement impossible.'), variant: 'destructive' }),
  });

  const reprendre = useMutation({
    mutationFn: (fichier: File) => reprendreParametrageDsn(fichier),
    onSuccess: (enregistre) => apresEnregistrement(enregistre, 'Réglages repris de la DSN'),
    onError: (e) =>
      toast({ title: 'Reprise impossible', description: messageDErreur(e, 'Le fichier n’a pas pu être lu.'), variant: 'destructive' }),
  });

  const choisirFichier = async (fichier: File | undefined) => {
    if (fichierRef.current) fichierRef.current.value = '';
    if (!fichier) return;
    if (data && (data.emetteur_siren || data.nombre_versements > 0)) {
      const ok = await demander({
        titre: 'Remplacer les réglages DSN ?',
        description:
          'L’émetteur, les contacts et les versements aux organismes seront remplacés par ceux de ce fichier. Les contrats complémentaires déjà enregistrés sont gardés si le fichier n’en porte pas.',
        confirmer: 'Remplacer',
      });
      if (!ok) return;
    }
    reprendre.mutate(fichier);
  };

  if (isError) {
    return (
      <Card className="border-destructive/40">
        <CardHeader>
          <CardTitle className="text-base">Réglages DSN</CardTitle>
          <CardDescription className="text-destructive">Chargement des réglages impossible.</CardDescription>
        </CardHeader>
      </Card>
    );
  }

  if (isLoading || !form || !data) {
    return <Skeleton className="h-64 w-full" />;
  }

  const occupe = enregistrer.isPending || reprendre.isPending;
  const desactive = readOnly || occupe;
  const set = (cle: keyof Formulaire, valeur: string) =>
    setForm((f) => (f ? { ...f, [cle]: valeur } : f));
  const setContact = (index: number, cle: keyof ContactDeclaration, valeur: string) =>
    setForm((f) =>
      f
        ? {
            ...f,
            contacts_declaration: f.contacts_declaration.map((c, i) =>
              i === index ? { ...c, [cle]: valeur } : c,
            ),
          }
        : f,
    );

  return (
    <Card>
      {fenetre}
      <CardHeader>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="space-y-1">
            <CardTitle className="flex items-center gap-2 text-base">
              <Send className="h-5 w-5 text-primary" />
              Réglages DSN
            </CardTitle>
            <CardDescription>
              Émetteur, contacts et Urssaf destinataire de la DSN. Le plus simple : reprendre une
              DSN déjà déposée pour cette société, puis corriger ici si besoin.
            </CardDescription>
          </div>
          {data.complet ? (
            <Badge variant="secondary" className="gap-1">
              <CheckCircle2 className="h-3.5 w-3.5" /> Complets
            </Badge>
          ) : (
            <Badge variant="warning">{pluriel(data.manques.length, 'manque')}</Badge>
          )}
        </div>
      </CardHeader>
      <CardContent className="space-y-6">
        {!data.complet && (
          <Alert>
            <AlertTriangle className="h-4 w-4" />
            <AlertDescription>À compléter : {data.manques.join(', ')}.</AlertDescription>
          </Alert>
        )}
        <p className="text-sm">{phraseUrssaf(data)}</p>
        <p className="text-xs text-muted-foreground">
          {pluriel(data.nombre_versements, 'versement')} aux organismes ·{' '}
          {pluriel(data.nombre_organismes_complementaires, 'contrat complémentaire')}
          {data.source_fichier ? ` · repris de ${data.source_fichier}` : ''}
        </p>

        <div>
          <input
            ref={fichierRef}
            type="file"
            accept=".dsn,.txt,.edi"
            className="hidden"
            onChange={(e) => void choisirFichier(e.target.files?.[0])}
          />
          <Button
            type="button"
            variant="outline"
            disabled={desactive}
            onClick={() => fichierRef.current?.click()}
          >
            <FileUp className="mr-2 h-4 w-4" />
            {reprendre.isPending ? 'Lecture du fichier…' : 'Reprendre une DSN déposée'}
          </Button>
        </div>

        <section className="space-y-3">
          <h4 className="text-sm font-medium">Émetteur</h4>
          <div className="grid gap-3 sm:grid-cols-2">
            {CHAMPS_EMETTEUR.map(({ cle, libelle, aide }) => (
              <div key={cle} className="space-y-1">
                <Label htmlFor={`dsn-${cle}`}>{libelle}</Label>
                <Input
                  id={`dsn-${cle}`}
                  value={String(form[cle] ?? '')}
                  placeholder={aide}
                  disabled={desactive}
                  onChange={(e) => set(cle, e.target.value)}
                />
              </div>
            ))}
          </div>
        </section>

        <section className="space-y-3">
          <h4 className="text-sm font-medium">Urssaf qui encaisse</h4>
          <p className="text-xs text-muted-foreground">
            Le SIRET de l’Urssaf (14 chiffres), pas le n° de compte cotisant à 18 chiffres que la DSN
            ne demande pas. Il figure dans une DSN déjà déposée (rubrique S21.G00.22.001). IBAN et BIC :
            le compte prélevé par l’Urssaf.
          </p>
          <div className="grid gap-3 sm:grid-cols-3">
            {CHAMPS_URSSAF.map(({ cle, libelle, aide }) => (
              <div key={cle} className="space-y-1">
                <Label htmlFor={`dsn-${cle}`}>{libelle}</Label>
                <Input
                  id={`dsn-${cle}`}
                  value={form[cle]}
                  placeholder={aide}
                  disabled={desactive}
                  onChange={(e) => set(cle, e.target.value)}
                />
              </div>
            ))}
          </div>
        </section>

        <section className="space-y-3">
          <h4 className="text-sm font-medium">Contact de l’émetteur</h4>
          <div className="grid gap-3 sm:grid-cols-3">
            {CHAMPS_CONTACT.map(({ cle, libelle }) => (
              <div key={cle} className="space-y-1">
                <Label htmlFor={`dsn-${cle}`}>{libelle}</Label>
                <Input
                  id={`dsn-${cle}`}
                  value={String(form[cle] ?? '')}
                  disabled={desactive}
                  onChange={(e) => set(cle, e.target.value)}
                />
              </div>
            ))}
          </div>
        </section>

        <section className="space-y-3">
          <h4 className="text-sm font-medium">Contacts de la déclaration</h4>
          {form.contacts_declaration.length === 0 && (
            <p className="text-sm text-muted-foreground">Aucun contact : ajoutez-en au moins un.</p>
          )}
          {form.contacts_declaration.map((contact, index) => (
            <div key={index} className="grid items-end gap-2 sm:grid-cols-[1fr_1fr_1fr_6rem_auto]">
              <div className="space-y-1">
                <Label htmlFor={`dsn-contact-nom-${index}`}>Nom</Label>
                <Input id={`dsn-contact-nom-${index}`} value={contact.nom} disabled={desactive} onChange={(e) => setContact(index, 'nom', e.target.value)} />
              </div>
              <div className="space-y-1">
                <Label htmlFor={`dsn-contact-email-${index}`}>Adresse électronique</Label>
                <Input id={`dsn-contact-email-${index}`} value={contact.email} disabled={desactive} onChange={(e) => setContact(index, 'email', e.target.value)} />
              </div>
              <div className="space-y-1">
                <Label htmlFor={`dsn-contact-tel-${index}`}>Téléphone</Label>
                <Input id={`dsn-contact-tel-${index}`} value={contact.telephone} disabled={desactive} onChange={(e) => setContact(index, 'telephone', e.target.value)} />
              </div>
              <div className="space-y-1">
                <Label htmlFor={`dsn-contact-code-${index}`}>Destinataire</Label>
                <Input id={`dsn-contact-code-${index}`} value={contact.code_destinataire} disabled={desactive} onChange={(e) => setContact(index, 'code_destinataire', e.target.value)} />
              </div>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Retirer ce contact"
                disabled={desactive}
                onClick={() =>
                  setForm((f) =>
                    f ? { ...f, contacts_declaration: f.contacts_declaration.filter((_, i) => i !== index) } : f,
                  )
                }
              >
                <Trash2 className="h-4 w-4" />
              </Button>
            </div>
          ))}
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={desactive}
            onClick={() =>
              setForm((f) => (f ? { ...f, contacts_declaration: [...f.contacts_declaration, contactVide()] } : f))
            }
          >
            <Plus className="mr-1 h-4 w-4" /> Ajouter un contact
          </Button>
        </section>

        <section className="grid gap-3 sm:grid-cols-2">
          <div className="space-y-1">
            <Label htmlFor="dsn-naf">Code NAF déclaré</Label>
            <Input id="dsn-naf" value={form.naf} disabled={desactive} onChange={(e) => set('naf', e.target.value)} />
          </div>
          <div className="space-y-1">
            <Label htmlFor="dsn-idcc">IDCC</Label>
            <Input id="dsn-idcc" value={form.idcc} disabled={desactive} onChange={(e) => set('idcc', e.target.value)} />
          </div>
        </section>

        {!readOnly && (
          <div className="flex justify-end">
            <Button type="button" disabled={occupe} onClick={() => enregistrer.mutate(versLaRequete(form, data ? depuisLeServeur(data) : undefined))}>
              {enregistrer.isPending ? 'Enregistrement…' : 'Enregistrer les réglages DSN'}
            </Button>
          </div>
        )}

        <ContratsComplementairesSection data={data} readOnly={Boolean(readOnly)} queryKey={queryKey} />
      </CardContent>
    </Card>
  );
}
