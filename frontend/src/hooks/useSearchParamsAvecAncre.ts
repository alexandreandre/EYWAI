import { useCallback } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';

/** L'adresse à ouvrir : les nouveaux paramètres, l'ancre d'avant (`#formations`). */
export function adresseAvecAncre(
  params: URLSearchParams,
  ancre: string,
): { search: string; hash: string } {
  const texte = params.toString();
  return { search: texte ? `?${texte}` : '', hash: ancre };
}

/**
 * `useSearchParams` pour une page dont l'onglet vit dans l'ancre de l'adresse.
 * Celui de react-router efface l'ancre à chaque changement de paramètre : dans
 * « Formation », cliquer « Catalogue » ou « Budget » ramenait à « Pilotage »
 * (retour d'Elsa du 28/12/2026).
 */
export function useSearchParamsAvecAncre(): [
  URLSearchParams,
  (params: URLSearchParams, options?: { replace?: boolean }) => void,
] {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { hash } = useLocation();
  const changer = useCallback(
    (params: URLSearchParams, options?: { replace?: boolean }) =>
      navigate(adresseAvecAncre(params, hash), options),
    [navigate, hash],
  );
  return [searchParams, changer];
}
