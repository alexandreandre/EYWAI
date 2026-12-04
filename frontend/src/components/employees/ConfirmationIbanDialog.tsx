import { useRef } from 'react';

import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog';
import { texteConfirmationIban } from '@/lib/iban';

/**
 * Avant d'enregistrer une fiche dont l'IBAN est faux (clé, longueur) : une
 * confirmation explicite (04/12/2026). Pas de blocage : le virement le bloquera.
 */
export function ConfirmationIbanDialog({
  probleme,
  onConfirmer,
  onCorriger,
}: {
  /** La raison ; fermé si null. */
  probleme: string | null;
  onConfirmer: () => void;
  onCorriger: () => void;
}) {
  // « Enregistrer quand même » ferme aussi la fenêtre : ce n'est pas une correction.
  const confirme = useRef(false);
  return (
    <AlertDialog
      open={probleme !== null}
      onOpenChange={(ouvert) => {
        if (!ouvert && !confirme.current) onCorriger();
        confirme.current = false;
      }}
    >
      <AlertDialogContent data-testid="confirmation-iban">
        <AlertDialogHeader>
          <AlertDialogTitle>IBAN à vérifier</AlertDialogTitle>
          <AlertDialogDescription>{probleme ? texteConfirmationIban(probleme) : null}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Corriger l’IBAN</AlertDialogCancel>
          <AlertDialogAction
            onClick={() => {
              confirme.current = true;
              onConfirmer();
            }}
          >
            Enregistrer quand même
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
