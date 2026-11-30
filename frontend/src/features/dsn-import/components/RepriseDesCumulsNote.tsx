import { AlertTriangle, CheckCircle2, Info } from 'lucide-react';
import { cn } from '@/lib/utils';
import { phrasesDeLaReprise, remarquesDeLaReprise } from '../lib/importRh';

/**
 * Ce que Martine fait des cumuls de paie du cabinet (E2) : une phrase par
 * société, à l'aperçu (ce qui se fera) et après la validation (ce qui s'est fait).
 */
export function RepriseDesCumulsNote({
  reprise,
  apresValidation = false,
}: {
  reprise: unknown;
  apresValidation?: boolean;
}) {
  const phrases = phrasesDeLaReprise(reprise);
  const remarques = apresValidation ? remarquesDeLaReprise(reprise) : [];
  if (phrases.length === 0) return null;
  const aCorriger = phrases.some((p) => p.ton === 'a_corriger');
  return (
    <div
      className={cn(
        'space-y-2 rounded-lg border p-3 text-sm',
        aCorriger ? 'border-amber-300 bg-amber-50/70 text-amber-950' : 'bg-muted/30',
      )}
      data-testid="reprise-des-cumuls"
    >
      <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
        Cumuls de paie de l&apos;ancien logiciel
      </p>
      {phrases.map((p) => (
        <p key={p.message} className="flex items-start gap-2">
          {p.ton === 'a_corriger' ? (
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
          ) : p.ton === 'fait' && apresValidation ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
          ) : (
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
          )}
          <span>{p.message}</span>
        </p>
      ))}
      {remarques.length > 0 && (
        <ul className="ml-6 list-disc space-y-1 text-xs text-muted-foreground">
          {remarques.map((r) => (
            <li key={r.message}>
              {r.salaries} salarié(s) : {r.message}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
