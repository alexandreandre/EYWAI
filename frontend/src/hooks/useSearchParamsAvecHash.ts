import { useCallback } from 'react';
import { useLocation, useNavigate, useSearchParams, type To } from 'react-router-dom';

/** Même page, mêmes ancres, autres paramètres. */
export function adresseAvecHash(
  lieu: { pathname: string; hash: string },
  params: URLSearchParams,
): To {
  const search = params.toString();
  return { pathname: lieu.pathname, search: search ? `?${search}` : '', hash: lieu.hash };
}

/**
 * `useSearchParams` qui garde la fin de l'adresse (`#onglet`).
 *
 * Le `setSearchParams` de react-router efface le hash. Sur une page dont
 * l'onglet vit dans le hash (`/formation#formations`), changer de sous-onglet
 * ramenait donc au premier onglet (retour d'Elsa du 28/12).
 */
export function useSearchParamsAvecHash(): [
  URLSearchParams,
  (params: URLSearchParams) => void,
] {
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const { pathname, hash } = useLocation();

  const remplacer = useCallback(
    (params: URLSearchParams) => navigate(adresseAvecHash({ pathname, hash }, params), { replace: true }),
    [navigate, pathname, hash],
  );

  return [searchParams, remplacer];
}
