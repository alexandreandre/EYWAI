// frontend/src/components/payslip-edit/DebloquerBulletinButton.tsx

/**
 * « Débloquer » : un bulletin validé (remis ou non) repasse en brouillon, pour
 * être corrigé puis validé de nouveau. Demandé par Elsa et l'expert-comptable
 * le 11/12/2026 ; la fenêtre dit les conséquences, rien n'est bloqué.
 */

import { useState } from 'react';
import { Loader2, LockOpen } from 'lucide-react';

import { debloquerBulletin, type PayslipDetail } from '@/api/payslips';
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
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useToast } from '@/components/ui/use-toast';
import { consequencesDuDeblocage } from '@/features/payroll/utils/deblocageBulletin';

interface Props {
  payslip: PayslipDetail;
  onDebloque: (bulletin: PayslipDetail) => void;
  onEchec: (error: unknown) => void;
}

export default function DebloquerBulletinButton({ payslip, onDebloque, onEchec }: Props) {
  const { toast } = useToast();
  const [ouvert, setOuvert] = useState(false);
  const [motif, setMotif] = useState('');
  const [enCours, setEnCours] = useState(false);

  const debloquer = async () => {
    setEnCours(true);
    try {
      const bulletin = await debloquerBulletin(payslip.id, motif, payslip.company_id);
      setOuvert(false);
      setMotif('');
      onDebloque(bulletin);
      toast({
        title: 'Bulletin débloqué',
        description: 'Il est repassé en brouillon. Corrigez-le ou régénérez-le, puis validez-le de nouveau.',
      });
    } catch (error) {
      setOuvert(false);
      onEchec(error);
    } finally {
      setEnCours(false);
    }
  };

  return (
    <>
      <Button type="button" variant="outline" onClick={() => setOuvert(true)} data-testid="debloquer-bulletin">
        <LockOpen className="h-4 w-4 mr-2" />
        Débloquer
      </Button>
      <AlertDialog open={ouvert} onOpenChange={(o) => !enCours && setOuvert(o)}>
        <AlertDialogContent data-testid="debloquer-bulletin-fenetre">
          <AlertDialogHeader>
            <AlertDialogTitle>Débloquer ce bulletin ?</AlertDialogTitle>
            <AlertDialogDescription asChild>
              <ul className="list-disc space-y-1 pl-5 text-left">
                {consequencesDuDeblocage(payslip).map((phrase) => (
                  <li key={phrase}>{phrase}</li>
                ))}
              </ul>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <div className="space-y-1">
            <Label htmlFor="motif-deblocage">Pourquoi (facultatif, gardé dans l’historique)</Label>
            <Input
              id="motif-deblocage"
              value={motif}
              maxLength={300}
              onChange={(e) => setMotif(e.target.value)}
              placeholder="Prime d’ancienneté à corriger"
            />
          </div>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={enCours}>Annuler</AlertDialogCancel>
            <AlertDialogAction
              disabled={enCours}
              onClick={(e) => {
                e.preventDefault();
                void debloquer();
              }}
            >
              {enCours ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              Débloquer le bulletin
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
