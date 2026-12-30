import { useEffect, useRef } from 'react';

/** L'adresse interne visée par un clic simple sur un lien, ou null (nouvel onglet, fichier, autre site). */
export function adresseInterneDuClic(e: MouseEvent, origine: string): string | null {
  if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return null;
  const lien = (e.target as Element | null)?.closest?.('a[href]') as HTMLAnchorElement | null;
  if (!lien || (lien.target && lien.target !== '_self') || lien.hasAttribute('download')) return null;
  const url = new URL(lien.href, origine);
  return url.origin === origine ? `${url.pathname}${url.search}${url.hash}` : null;
}

/**
 * Des corrections ne sont pas enregistrées : tout lien de la page ou du menu
 * passe par `aller`, qui demande avant de les abandonner. Sans cette garde, un
 * clic sur « Corriger au calendrier » les perdait sans rien dire (relecture du 30/12/2026).
 */
export function useGardeDesLiens(actif: boolean, aller: (adresse: string) => void): void {
  const suite = useRef(aller);
  suite.current = aller;

  useEffect(() => {
    if (!actif) return;
    const auClic = (e: MouseEvent) => {
      const adresse = adresseInterneDuClic(e, window.location.origin);
      if (!adresse) return;
      e.preventDefault();
      e.stopPropagation();
      suite.current(adresse);
    };
    document.addEventListener('click', auClic, true);
    return () => document.removeEventListener('click', auClic, true);
  }, [actif]);
}
