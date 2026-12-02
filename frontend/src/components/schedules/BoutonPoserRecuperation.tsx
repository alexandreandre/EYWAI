import { Hourglass } from 'lucide-react';
import { Button } from '@/components/ui/button';

const TITRE_POSER_RECUPERATION =
  'Poser des jours de récupération : les heures sont retirées du compteur, le salaire est maintenu';

/**
 * Bouton « Poser une récupération » de la fiche salarié et du tiroir du
 * calendrier commun. Grisé, il garde sa raison au survol : un bouton désactivé
 * ne reçoit pas la souris, l'infobulle est portée par son enveloppe.
 */
export function BoutonPoserRecuperation({
  indisponible,
  enregistrementEnCours = false,
  onPoser,
  size,
}: {
  indisponible: string | null;
  enregistrementEnCours?: boolean;
  onPoser: () => void;
  size?: 'sm';
}) {
  const grise = Boolean(indisponible) || enregistrementEnCours;
  return (
    <span
      className="inline-flex"
      title={indisponible ?? TITRE_POSER_RECUPERATION}
      data-testid="poser-recuperation-enveloppe"
    >
      <Button
        variant="outline"
        size={size}
        data-testid="poser-recuperation"
        disabled={grise}
        onClick={onPoser}
        aria-label={indisponible ? `Poser une récupération : ${indisponible}` : undefined}
      >
        <Hourglass className="mr-2 h-4 w-4" />
        <span className="hidden sm:inline">Poser une récupération</span>
        <span className="sm:hidden">Récup</span>
      </Button>
    </span>
  );
}
