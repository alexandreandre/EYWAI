import type { ReactNode } from "react";

/**
 * Repère d'une carte de réglages : la recherche de la page société y amène et
 * l'entoure un instant. `id` est celui de `lib/indexDesReglages.ts`.
 */
export function RepereCarte({ id, children }: { id: string; children: ReactNode }): JSX.Element {
  return (
    <div
      data-carte={id}
      tabIndex={-1}
      className="scroll-mt-4 rounded-lg outline-none transition-shadow duration-500 empty:hidden data-[surligne=true]:ring-2 data-[surligne=true]:ring-primary data-[surligne=true]:ring-offset-4"
    >
      {children}
    </div>
  );
}
