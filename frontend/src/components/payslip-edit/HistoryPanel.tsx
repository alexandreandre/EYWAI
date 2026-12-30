// frontend/src/components/payslip-edit/HistoryPanel.tsx

import { dateEnClair, heureParis } from '@/components/payslip/comparaisonAffichage';
import { useState, useEffect } from 'react';
import { Card, CardContent, CardHeader, CardTitle, CardDescription } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { useToast } from '@/components/ui/use-toast';
import { History, RotateCcw, Loader2, User, Clock } from 'lucide-react';
import { Chargement } from '@/components/Chargement';
import { getPayslipHistory, restorePayslipVersion, HistoryEntry } from '@/api/payslips';
import { Alert, AlertDescription } from '@/components/ui/alert';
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
import { accord, pluriel } from '@/lib/pluriel';
import {
  PHRASE_RESTAURATION,
  intituleDeVersion,
  libelleBoutonRestaurer,
  phraseConservation,
  remplaceePar,
  textesConfirmationRestauration,
} from './historiqueVersions';
import {
  choixApresCorrection,
  type RefusApresCorrection,
} from '@/features/payroll/utils/heuresSurArret';
import { phrasesApresCorrection } from '@/features/payroll/utils/bulletinARecalculer';

interface HistoryPanelProps {
  payslipId: string;
  /** Société du bulletin : celle de l'onglet, pas celle qu'un autre onglet a choisie. */
  companyId?: string | null;
  onRestore?: () => void;
  /** Le recalcul d'après la restauration a été refusé pour des heures sur un arrêt : l'écran propose le choix. */
  onRecalculRefuse?: (refus: RefusApresCorrection) => void;
  canRestore?: boolean;
  /** Garde des corrections non enregistrées : faux si la RH préfère les garder. */
  /** Vrai si la restauration peut partir (corrections en cours abandonnées ou absentes). */
  avantRestauration?: () => boolean | Promise<boolean>;
}

export default function HistoryPanel({
  payslipId,
  companyId,
  onRestore,
  onRecalculRefuse,
  canRestore = true,
  avantRestauration,
}: HistoryPanelProps) {
  const [history, setHistory] = useState<HistoryEntry[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [isRestoring, setIsRestoring] = useState<number | null>(null);
  const [aConfirmer, setAConfirmer] = useState<number | null>(null);
  const { toast } = useToast();

  useEffect(() => {
    const fetchHistory = async () => {
      setIsLoading(true);
      try {
        const data = await getPayslipHistory(payslipId);
        setHistory(data);
      } catch (error: any) {
        toast({
          title: 'Erreur',
          description: error.response?.data?.detail || 'Impossible de charger l\'historique',
          variant: 'destructive',
        });
      } finally {
        setIsLoading(false);
      }
    };

    fetchHistory();
  }, [payslipId, toast]);

  // Le clic ouvre la fenêtre de confirmation ; la restauration part de son bouton.
  const demanderRestauration = async (version: number) => {
    if (avantRestauration && !(await avantRestauration())) return;
    setAConfirmer(version);
  };

  const handleRestore = async (version: number) => {
    setAConfirmer(null);
    setIsRestoring(version);
    try {
      const reponse = await restorePayslipVersion(payslipId, version, companyId);
      const suite = choixApresCorrection(reponse);
      if (suite.kind === 'choix') {
        toast({
          title: 'Variables rétablies, bulletin non recalculé',
          description: `${suite.refus.message} Choisissez quoi faire de ces heures.`,
          variant: 'destructive',
        });
        onRecalculRefuse?.(suite.refus);
      } else if (suite.kind === 'regenerer') {
        toast({
          title: 'Variables rétablies, bulletin non recalculé',
          description: `${suite.message} — utilisez « Recalculer ».`,
          variant: 'destructive',
        });
      } else {
        toast({ title: 'Version rétablie', description: [reponse.message, ...phrasesApresCorrection(reponse)].join(' ') });
      }
      onRestore?.();
    } catch (error: any) {
      toast({
        title: 'Erreur',
        description: error.response?.data?.detail || 'Impossible de restaurer cette version',
        variant: 'destructive',
      });
    } finally {
      setIsRestoring(null);
    }
  };

  const versionAConfirmer = aConfirmer !== null ? history.find((e) => e.version === aConfirmer) : undefined;
  const textes =
    aConfirmer !== null ? textesConfirmationRestauration(aConfirmer, versionAConfirmer?.restauration) : null;

  if (isLoading) {
    return <Chargement label="Chargement de l'historique…" className="p-12" />;
  }

  if (history.length === 0) {
    return (
      <Card>
        <CardContent className="p-12">
          <div className="text-center text-muted-foreground">
            <History className="h-12 w-12 mx-auto mb-4 opacity-50" />
            <p>Aucune modification n'a encore été effectuée sur ce bulletin</p>
          </div>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <Alert>
        <AlertDescription>
          {canRestore
            ? PHRASE_RESTAURATION
            : 'La restauration est désactivée : la période de ce bulletin est verrouillée pour la correction.'}
        </AlertDescription>
      </Alert>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2">
            <History className="h-5 w-5" />
            Versions précédentes
          </CardTitle>
          <CardDescription>
            {pluriel(history.length, 'version')} {accord(history.length, 'enregistrée')}. {phraseConservation(history.map((e) => e.version))}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="space-y-4">
            {history.map((entry) => (
              <div
                key={entry.version}
                className="border rounded-lg p-4 space-y-3 hover:bg-muted/50 transition-colors"
              >
                <div className="flex items-start justify-between">
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-lg">Version {entry.version}</span>
                      <span className="text-xs bg-muted px-2 py-1 rounded">
                        {dateEnClair(entry.edited_at)}
                      </span>
                    </div>
                    <p className="text-sm text-foreground" data-testid="contenu-version">
                      {intituleDeVersion(entry)}
                    </p>
                    <p className="text-xs text-muted-foreground">{remplaceePar(entry)}</p>
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => demanderRestauration(entry.version)}
                    disabled={isRestoring !== null || !canRestore}
                  >
                    {isRestoring === entry.version ? (
                      <Loader2 className="h-4 w-4 animate-spin" />
                    ) : (
                      <>
                        <RotateCcw className="h-4 w-4 mr-2" />
                        {libelleBoutonRestaurer}
                      </>
                    )}
                  </Button>
                </div>

                <div className="flex items-center gap-4 text-xs text-muted-foreground">
                  <div className="flex items-center gap-1">
                    <User className="h-3 w-3" />
                    {entry.edited_by_name ?? 'Système'}
                  </div>
                  <div className="flex items-center gap-1">
                    <Clock className="h-3 w-3" />
                    {heureParis(entry.edited_at)}
                  </div>
                </div>

                {entry.previous_pdf_url && (
                  <div className="pt-2 border-t">
                    <a
                      href={entry.previous_pdf_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-xs text-primary hover:underline"
                    >
                      Télécharger le PDF de cette version →
                    </a>
                  </div>
                )}
              </div>
            ))}
          </div>
        </CardContent>
      </Card>

      <AlertDialog open={textes !== null} onOpenChange={(ouvert) => !ouvert && setAConfirmer(null)}>
        <AlertDialogContent>
          {textes !== null && aConfirmer !== null ? (
            <>
              <AlertDialogHeader>
                <AlertDialogTitle>{textes.titre}</AlertDialogTitle>
                <AlertDialogDescription asChild>
                  <div className="space-y-3 text-sm" data-testid="apercu-restauration">
                    {textes.sections.map((section) => (
                      <div key={section.titre}>
                        <p className="font-medium text-foreground">{section.titre} :</p>
                        <ul className="list-disc pl-5">
                          {section.lignes.map((ligne) => (
                            <li key={ligne}>{ligne}</li>
                          ))}
                        </ul>
                      </div>
                    ))}
                    {textes.rien ? <p>{textes.rien}</p> : null}
                    <p>{textes.fin}</p>
                  </div>
                </AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Annuler</AlertDialogCancel>
                <AlertDialogAction
                  data-testid="confirmer-restauration"
                  onClick={() => void handleRestore(aConfirmer)}
                >
                  {textes.confirmer}
                </AlertDialogAction>
              </AlertDialogFooter>
            </>
          ) : null}
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
