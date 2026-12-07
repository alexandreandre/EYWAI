import { useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useFormContext, useWatch } from 'react-hook-form';

import { FormControl, FormField, FormItem, FormLabel, FormMessage } from '@/components/ui/form';
import { Input } from '@/components/ui/input';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select';
import {
  chercherCommunes,
  codePostalComplet,
  decisionVille,
  etatVille,
  memeVille,
} from '@/lib/communesCodePostal';

/** Les deux formulaires de fiche rangent l'adresse sous `adresse.code_postal` / `adresse.ville`. */
type FormAdresse = { adresse: { rue?: string; code_postal?: string; ville?: string } };

/**
 * Code postal puis ville : la ville vient de la liste des communes du code
 * postal (geo.api.gouv.fr). Une seule commune = remplie d'office ; plusieurs =
 * liste au choix ; API muette = champ libre, avec un petit texte qui le dit.
 * À placer dans un `<Form>` (FormProvider) dont les valeurs ont `adresse`.
 */
export function CodePostalVilleFields({ libelleCodePostal = 'Code postal' }: { libelleCodePostal?: string }) {
  const { control, setValue, getValues, formState } = useFormContext<FormAdresse>();
  const codePostal = useWatch({ control, name: 'adresse.code_postal' }) ?? '';
  const ville = useWatch({ control, name: 'adresse.ville' }) ?? '';
  const cp = codePostalComplet(codePostal);
  const [saisieLibre, setSaisieLibre] = useState(false);
  const dejaTraite = useRef<string | null>(null);

  const communes = useQuery({
    queryKey: ['communes-code-postal', cp],
    queryFn: ({ signal }) => chercherCommunes(cp, { signal }),
    enabled: cp !== '',
    staleTime: Infinity,
    gcTime: 60 * 60 * 1000,
    retry: 1,
  });

  // Une seule décision par code postal : la ville reste ensuite libre de changer.
  useEffect(() => {
    if (!cp) {
      dejaTraite.current = null;
      return;
    }
    if (!communes.data || dejaTraite.current === cp) return;
    dejaTraite.current = cp;
    setSaisieLibre(false);
    const decision = decisionVille({
      communes: communes.data,
      villeActuelle: getValues('adresse.ville'),
      codePostal: cp,
      codePostalInitial: formState.defaultValues?.adresse?.code_postal,
    });
    if (decision.type === 'remplir') {
      setValue('adresse.ville', decision.ville, { shouldDirty: true, shouldValidate: true });
    } else if (decision.type === 'vider') {
      setValue('adresse.ville', '', { shouldDirty: true, shouldValidate: true });
    }
  }, [cp, communes.data, getValues, setValue, formState.defaultValues]);

  const etat = etatVille({
    codePostal: cp,
    enCours: communes.isFetching,
    enPanne: communes.isError,
    communes: communes.data,
    villeActuelle: ville,
    saisieLibre,
  });
  const valeurListe = etat.options.find((o) => memeVille(o, ville)) ?? '';
  const peutRevenirALaListe = saisieLibre && (communes.data?.length ?? 0) > 1;

  return (
    <>
      <FormField
        control={control}
        name="adresse.code_postal"
        render={({ field }) => (
          <FormItem>
            <FormLabel>{libelleCodePostal}</FormLabel>
            <FormControl>
              <Input inputMode="numeric" autoComplete="postal-code" {...field} value={field.value ?? ''} />
            </FormControl>
            <FormMessage />
          </FormItem>
        )}
      />
      <FormField
        control={control}
        name="adresse.ville"
        render={({ field }) => (
          <FormItem>
            <FormLabel>Ville</FormLabel>
            {etat.mode === 'liste' ? (
              <Select value={valeurListe} onValueChange={field.onChange}>
                <FormControl>
                  <SelectTrigger data-testid="ville-liste-communes">
                    <SelectValue placeholder="Choisir la commune" />
                  </SelectTrigger>
                </FormControl>
                <SelectContent>
                  {etat.options.map((nom) => (
                    <SelectItem key={nom} value={nom}>
                      {nom}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            ) : (
              <FormControl>
                <Input autoComplete="address-level2" {...field} value={field.value ?? ''} />
              </FormControl>
            )}
            {etat.message && (
              <p
                className={
                  etat.ton === 'alerte'
                    ? 'text-xs text-amber-700 dark:text-amber-400'
                    : 'text-xs text-muted-foreground'
                }
                data-testid="ville-aide-code-postal"
              >
                {etat.message}{' '}
                {etat.mode === 'liste' && (
                  <button type="button" className="underline" onClick={() => setSaisieLibre(true)}>
                    Autre ville
                  </button>
                )}
                {peutRevenirALaListe && (
                  <button type="button" className="underline" onClick={() => setSaisieLibre(false)}>
                    Choisir dans la liste
                  </button>
                )}
              </p>
            )}
            <FormMessage />
          </FormItem>
        )}
      />
    </>
  );
}
