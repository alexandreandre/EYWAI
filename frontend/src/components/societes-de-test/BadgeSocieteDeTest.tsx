import { Badge } from '@/components/ui/badge';
import { cn } from '@/lib/utils';
import { DETAIL_SOCIETE_DE_TEST, LIBELLE_SOCIETE_DE_TEST } from '@/lib/societesDeTest';

/**
 * Pastille « Société de test » près du nom de la société : même famille que la
 * pastille du site de test (TestEnvBadge), en plus petit.
 */
export function BadgeSocieteDeTest({
  compact = false,
  className,
}: {
  compact?: boolean;
  className?: string;
}) {
  return (
    <Badge
      variant="warning"
      title={DETAIL_SOCIETE_DE_TEST}
      aria-label={`${LIBELLE_SOCIETE_DE_TEST}. ${DETAIL_SOCIETE_DE_TEST}`}
      className={cn(
        'shrink-0 whitespace-nowrap px-1.5 py-0 text-[10px] font-medium leading-4',
        className,
      )}
    >
      {compact ? 'Test' : LIBELLE_SOCIETE_DE_TEST}
    </Badge>
  );
}
