import { useQuery } from '@tanstack/react-query';
import { useEffect, useRef } from 'react';
import type { FieldValues, Path, PathValue, UseFormReturn } from 'react-hook-form';

import { CLE_FORMULES_PREVOYANCE, prevoyanceFormulesApi } from '@/api/prevoyanceFormules';
import {
  type FichePrevoyance,
  type PrevoyanceDeLaFiche,
  cadreDeLaPrevoyance,
  decisionDOffice,
  horsDeLaPrevoyance,
  lignesDeLaFormule,
} from '@/features/employees/utils/formulesPrevoyance';

type Mode = 'creation' | 'edition';

/**
 * Prévoyance attribuée d'office selon le statut (retour du 04/12/2026).
 *
 * Monté au niveau du formulaire (l'onglet de la prévoyance n'est pas toujours affiché) :
 * - création : la formule de la catégorie est posée dès que les formules sont lues, puis
 *   à chaque changement de catégorie, tant que la RH ne l'a ni décochée ni remplacée ;
 * - modification : seulement quand la RH change la catégorie à l'écran (statut, type de
 *   contrat) ; la fiche ouverte n'est jamais modifiée d'elle-même, et le serveur ne remplace
 *   jamais une formule posée (relecture du 04/12/2026).
 * La catégorie est celle du serveur (`cadreDeLaPrevoyance`) ; le message est sous la case.
 */
export function usePrevoyanceDOffice<T extends FieldValues>({
  form,
  namePrefix,
  fiche,
  mode,
  actif = true,
}: {
  form: Pick<UseFormReturn<T>, 'getValues' | 'setValue'>;
  namePrefix: Path<T>;
  fiche: FichePrevoyance;
  mode: Mode;
  actif?: boolean;
}) {
  const { data: formules, isSuccess } = useQuery({
    queryKey: CLE_FORMULES_PREVOYANCE,
    queryFn: prevoyanceFormulesApi.lister,
    staleTime: 60_000,
    enabled: actif,
  });
  const cadre = cadreDeLaPrevoyance(fiche);
  const hors = horsDeLaPrevoyance(fiche);
  const categorie = hors ? 'hors' : cadre ? 'cadre' : 'non_cadre';

  const categoriePrecedente = useRef<string | null>(null);
  const appliquer = useRef<(premierPassage: boolean) => void>(() => undefined);
  appliquer.current = (premierPassage: boolean) => {
    // En création, la proposition ne compte pas comme une saisie : les valeurs de la société
    // arrivées ensuite s'appliquent encore, et fermer ne demande pas de confirmation.
    const poser = (nom: string, valeur: unknown) =>
      form.setValue(`${namePrefix}.${nom}` as Path<T>, valeur as PathValue<T, Path<T>>, {
        shouldDirty: mode === 'edition',
      });
    const actuelle = (form.getValues(namePrefix) ?? {}) as PrevoyanceDeLaFiche;
    const decision = decisionDOffice(actuelle, formules ?? [], cadre, {
      creation: mode === 'creation',
      premierPassage,
      hors,
    });
    if (decision && 'poser' in decision) {
      poser('lignes_specifiques', lignesDeLaFormule(decision.poser));
      poser('formule_id', decision.poser.id);
      poser('adhesion', true);
      poser('attribuee_d_office', true);
    } else if (decision) {
      // Stagiaire ou mandataire : la prévoyance que Martine avait posée d'office s'en va.
      poser('lignes_specifiques', []);
      poser('formule_id', null);
      poser('adhesion', false);
      poser('attribuee_d_office', false);
    }
  };

  useEffect(() => {
    if (!actif) {
      categoriePrecedente.current = null;
      return;
    }
    if (!isSuccess) return;
    const avant = categoriePrecedente.current;
    categoriePrecedente.current = categorie;
    if (avant === null) {
      if (mode === 'creation') appliquer.current(true);
      return;
    }
    if (avant !== categorie) appliquer.current(false);
  }, [actif, isSuccess, categorie, mode]);
}
