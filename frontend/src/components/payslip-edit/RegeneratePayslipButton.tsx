// frontend/src/components/payslip-edit/RegeneratePayslipButton.tsx

/**
 * Régénère le bulletin affiché en repassant par le moteur de paie.
 *
 * Raison d'être : l'écran d'édition corrige le brut ligne à ligne sans toucher
 * aux cotisations ni au net. Après avoir corrigé une variable du mois (heures
 * supplémentaires, panier), il faut refaire calculer le bulletin — sinon le
 * brut et le net ne collent plus. Ce bouton évite de ressortir vers la page de
 * génération pour un seul salarié.
 *
 * Les deux gardes du backend sont respectées : on ne force jamais sans une
 * confirmation explicite (422 calendrier incomplet, 409 bulletin validé).
 */

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { RefreshCw, Loader2 } from 'lucide-react';

import { Button } from '@/components/ui/button';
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
import { useToast } from '@/components/ui/use-toast';
import { generatePayslip, getLignesCorrigeables } from '@/api/payslips';
import { queryKeys } from '@/lib/queryKeys';
import { phraseSuiteARecalculer } from '@/features/payroll/utils/bulletinARecalculer';
import { getPayrollGenerationErrorMessage } from '@/lib/errorMessages';
import { BlocPeriodeVariables } from '@/features/payroll/components/BlocPeriodeVariables';
import { JoursASaisirListe } from '@/features/payroll/components/JoursASaisirListe';
import {
  ChoixHeuresSurArret,
  HeuresSurArretSansJours,
} from '@/features/payroll/components/ChoixHeuresSurArret';
import {
  etatDialogueHeuresSurArret,
  lienCalendrierDuSalarie,
  type JourEnConflit,
  type RefusApresCorrection,
  type SuiteEffacement,
} from '@/features/payroll/utils/heuresSurArret';
import {
  estForcable,
  extractGenerationRefusal,
  forcageDuRefus,
  splitGenerationWarnings,
  REFUSAL_DIALOG_LABELS,
  type ForcageGeneration,
  type GenerationRefusal,
} from '@/features/payroll/utils/generationGuards';
import { CLASSE_BOUTON_RECALCULER } from '@/features/payroll/utils/bulletinARecalculer';
import {
  messageApresRegeneration,
  regenererPuisRecharger,
} from '@/features/payroll/utils/regenerationBulletin';

interface RegeneratePayslipButtonProps {
  employeeId: string;
  /** Bulletin affiché : sert à dire, à la confirmation, que ses corrections sont gardées. */
  payslipId?: string | null;
  year: number;
  month: number;
  /** Mois à deux contrats (D3) : le bulletin du contrat rangé se régénère par sa clé. */
  contractPeriodId?: string | null;
  /** Le bulletin porte des retouches manuelles : la régénération les écrase. */
  manuallyEdited: boolean;
  /** Une donnée a changé depuis le calcul : le bouton passe en bleu, « Recalculer ». */
  aRecalculer?: boolean;
  /** Des corrections sont en cours sur l'écran : la régénération les abandonne. */
  modificationsNonEnregistrees?: boolean;
  /** Nom complet du salarié, s'il est connu (prénom des boutons de correction). */
  employeeName?: string | null;
  /**
   * Refus d'heures sur un arrêt déjà connu (venu d'une correction de bulletin) :
   * le dialogue du choix s'ouvre tout de suite, sans relancer une génération.
   */
  refusInitial?: RefusApresCorrection | null;
  /** Appelé quand le dialogue de ce refus initial se ferme, sans autre effet. */
  onRefusInitialFerme?: () => void;
  disabled?: boolean;
  /** Société du bulletin : celle de l'onglet, pas celle qu'un autre onglet a choisie. */
  companyId?: string | null;
  /**
   * Recharge le bulletin depuis le serveur après une régénération réussie.
   * Doit lever si l'écran n'a pas pu être rechargé.
   */
  onRegenerated: () => Promise<void> | void;
}

export default function RegeneratePayslipButton({
  employeeId,
  payslipId,
  year,
  month,
  contractPeriodId,
  manuallyEdited,
  aRecalculer = false,
  modificationsNonEnregistrees = false,
  employeeName,
  refusInitial,
  onRefusInitialFerme,
  disabled,
  companyId,
  onRegenerated,
}: RegeneratePayslipButtonProps) {
  const { toast } = useToast();
  const [confirmationOuverte, setConfirmationOuverte] = useState(false);
  // Les corrections de l'onglet « Corriger » sont rejouées à chaque calcul : on le dit.
  const corrections = useQuery({
    queryKey: queryKeys.lignesCorrigeables(companyId ?? undefined, payslipId ?? '', 'confirmation-regenerer'),
    queryFn: () => getLignesCorrigeables(payslipId as string, companyId),
    enabled: confirmationOuverte && Boolean(payslipId),
    staleTime: 0,
    retry: false,
  });
  const aDesCorrections =
    (corrections.data?.lignes ?? []).some((l) => l.correction) ||
    (corrections.data?.en_attente ?? []).length > 0;
  const [refusLocal, setRefus] = useState<GenerationRefusal | null>(null);
  const refus: GenerationRefusal | null =
    refusLocal ??
    (refusInitial
      ? {
          code: 'heures_sur_jour_d_arret',
          message: refusInitial.message,
          jours: refusInitial.jours,
        }
      : null);
  // Heures effacées mais régénération en échec : le dialogue le dit et propose de relancer.
  const [suiteEffacement, setSuiteEffacement] = useState<SuiteEffacement | null>(null);
  const etatHeures =
    refus?.code === 'heures_sur_jour_d_arret'
      ? etatDialogueHeuresSurArret(refus.jours, suiteEffacement)
      : null;
  const fermerRefus = () => {
    setRefus(null);
    setSuiteEffacement(null);
    onRefusInitialFerme?.();
  };
  const [enCours, setEnCours] = useState(false);

  /** `effaces` : relance après un effacement ; un échec reste alors dans le dialogue. */
  const lancer = async (forcage: ForcageGeneration = {}, effaces: JourEnConflit[] = []) => {
    setEnCours(true);
    try {
      const issue = await regenererPuisRecharger(
        () =>
          generatePayslip(
            {
              employee_id: employeeId,
              year,
              month,
              ...(contractPeriodId ? { contract_period_id: contractPeriodId } : {}),
              ...forcage,
            },
            undefined,
            companyId
          ),
        onRegenerated
      );
      if (issue.kind === 'echec') {
        signalerEchec(issue.erreur, effaces);
        return;
      }

      setConfirmationOuverte(false);
      fermerRefus();

      const { messages, infos } = splitGenerationWarnings(issue.reponse.warnings);
      const suite = phraseSuiteARecalculer(issue.reponse.mois_suivant_a_recalculer);
      toast(messageApresRegeneration(issue, [...messages, ...infos, ...(suite ? [suite] : [])]));
    } finally {
      setEnCours(false);
    }
  };

  const signalerEchec = (error: unknown, effaces: JourEnConflit[]) => {
    const refusStructure = extractGenerationRefusal(error);
    if (refusStructure) {
      // Le backend refuse et dit pourquoi : on demande confirmation avant de forcer.
      setConfirmationOuverte(false);
      setSuiteEffacement(null);
      setRefus(refusStructure);
      return;
    }
    if (effaces.length > 0) {
      setSuiteEffacement({
        effaces,
        echecGeneration: getPayrollGenerationErrorMessage(error),
      });
      return;
    }
    toast({
      title: 'Régénération impossible',
      description: getPayrollGenerationErrorMessage(error),
      variant: 'destructive',
    });
  };

  const geste = aRecalculer ? 'Recalculer' : 'Régénérer';

  return (
    <>
      <Button
        type="button"
        variant={aRecalculer ? 'default' : 'outline'}
        className={aRecalculer ? CLASSE_BOUTON_RECALCULER : undefined}
        data-testid="regenerer-bulletin"
        disabled={disabled || enCours}
        onClick={() => setConfirmationOuverte(true)}
      >
        {enCours ? (
          <Loader2 className="h-4 w-4 mr-2 animate-spin" />
        ) : (
          <RefreshCw className="h-4 w-4 mr-2" />
        )}
        {geste}
      </Button>

      <AlertDialog open={confirmationOuverte} onOpenChange={setConfirmationOuverte}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{geste} ce bulletin ?</AlertDialogTitle>
            <AlertDialogDescription>
              Le moteur recalcule le bulletin depuis les variables du mois, le
              calendrier et le contrat : brut, cotisations et net redeviennent
              cohérents.
              {manuallyEdited
                ? ' Ce bulletin porte des modifications manuelles : elles seront remplacées par le calcul.'
                : ''}
              {aDesCorrections ? (
                <span data-testid="corrections-gardees">
                  {' Vos corrections de l\u2019onglet Corriger sont gardées.'}
                </span>
              ) : null}
              {modificationsNonEnregistrees
                ? ' Vos corrections non enregistrées seront abandonnées.'
                : ''}
            </AlertDialogDescription>
          </AlertDialogHeader>
          {/* La fenêtre des variables se voit ici aussi : c'est elle que le
              moteur lit pour les heures sup, pas le mois civil. */}
          <BlocPeriodeVariables year={year} month={month} lectureSeule />
          <AlertDialogFooter>
            <AlertDialogCancel disabled={enCours}>Annuler</AlertDialogCancel>
            <AlertDialogAction
              disabled={enCours}
              onClick={(e) => {
                e.preventDefault();
                void lancer();
              }}
            >
              {geste}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={refus !== null} onOpenChange={(ouvert) => !ouvert && fermerRefus()}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {etatHeures?.kind === 'generation_en_echec'
                ? etatHeures.titre
                : refus
                  ? REFUSAL_DIALOG_LABELS[refus.code].title
                  : ''}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {etatHeures?.kind === 'generation_en_echec'
                ? etatHeures.confirmation
                : refus?.message}
            </AlertDialogDescription>
          </AlertDialogHeader>
          {refus?.code === 'calendrier_incomplet' && refus.details && (
            <JoursASaisirListe
              details={refus.details}
              lienPlanning={lienCalendrierDuSalarie(employeeId, { year, month })}
            />
          )}
          {etatHeures?.kind === 'choix' && (
            <ChoixHeuresSurArret
              employeeId={employeeId}
              employeeName={employeeName}
              jours={etatHeures.jours}
              onEffacees={async (effaces) => {
                // Les heures sont effacées : on relance la génération de CE bulletin.
                await lancer({}, effaces);
              }}
              onModifier={fermerRefus}
            />
          )}
          {etatHeures?.kind === 'sans_jours' && (
            <HeuresSurArretSansJours employeeId={employeeId} onOuvrir={fermerRefus} />
          )}
          {etatHeures?.kind === 'generation_en_echec' && (
            <p role="alert" className="text-sm text-destructive" data-testid="echec-regeneration">
              {etatHeures.echec}
            </p>
          )}
          <AlertDialogFooter>
            <AlertDialogCancel disabled={enCours}>
              {refus?.code === 'heures_sur_jour_d_arret' ? 'Fermer' : 'Annuler'}
            </AlertDialogCancel>
            {etatHeures?.kind === 'generation_en_echec' && suiteEffacement && (
              <AlertDialogAction
                disabled={enCours}
                onClick={(e) => {
                  e.preventDefault();
                  void lancer({}, suiteEffacement.effaces);
                }}
              >
                {enCours ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
                {etatHeures.actionRelancer}
              </AlertDialogAction>
            )}
            {refus && refus.code !== 'heures_sur_jour_d_arret' && (
              <AlertDialogAction
                disabled={enCours}
                onClick={(e) => {
                  e.preventDefault();
                  // Forçable : on reposte avec le forçage. Arrêts illisibles : simple nouvel essai.
                  void lancer(estForcable(refus.code) ? forcageDuRefus(refus.code) : {});
                }}
              >
                {REFUSAL_DIALOG_LABELS[refus.code].actionLabel}
              </AlertDialogAction>
            )}
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
