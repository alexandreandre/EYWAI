import { Link } from 'react-router-dom';
import { fenetreDeSuppression } from '@/features/payroll/utils/suppressionBulletin';
import { presentationLigneEnErreur } from '@/features/payroll/utils/ligneEnErreur';
import type { ReactNode } from 'react';
import { Badge } from '@/components/ui/badge';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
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
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog';
import { DocumentFileRow, DownloadLinkButton, ViewLinkButton } from '@/components/employee-detail/DocumentFileRow';
import type { PayslipInfo } from '@/api/payslips';
import { MOTIF_BULLETIN_IMPORTE, estBulletinImporte } from '@/features/payroll/utils/bulletinImporte';
import {
  estPerime,
  CLASSE_BOUTON_RECALCULER,
  infobulleARecalculer,
  peutSeRegenererDepuisLaListe,
} from '@/features/payroll/utils/bulletinARecalculer';
import { enVerification, infobulleEnVerification } from '@/features/payroll/utils/validesEnVerification';
import {
  hasNetSuperieurBrutWarning,
  PayslipNetBrutInlineLabel,
} from '@/lib/payslipNetBrutAlert';
import { useActiveCompanyId } from '@/hooks/queries/useCompanyId';
import { ReportNetNegatif } from '@/features/payroll/components/ReportNetNegatif';
import { libelleDuBlocage } from '@/features/payroll/utils/employmentPeriod';
import { alertesDeLaLigne } from '@/features/payroll/utils/motifsAlertes';
import { lienDeLAlerte } from '@/features/payroll/utils/lienDeLAlerte';
import { LienVersLEcran } from '@/features/payroll/components/LienVersLEcran';
import { messageCorrectionsEnAttente } from '@/features/payroll/utils/correctionsEnAttente';
import { useGenerationEnCours } from '@/features/payroll/components/GenerationEnCoursContext';
import { lienDuDetail } from '@/features/payroll/utils/detailDuBulletin';
import { Edit, Loader2, Trash2, AlertTriangle, RefreshCw, TableProperties } from 'lucide-react';

export type PayslipRowStatus = 'idle' | 'loading' | 'success' | 'error' | 'unavailable';

export type PayslipRowState = {
  status: PayslipRowStatus;
  payslip?: PayslipInfo;
  errorMessage?: string;
  /** Refus d'une garde de la paie (pas une panne) : « Refusé », bouton neutre. */
  refus?: boolean;
  warnings?: string[];
};

/** Écart avec le mois précédent, déjà dit (vue par mois). */
export type EcartLigne = {
  /** « +3 % sur août » ; null sans mois précédent. */
  texte: string | null;
  fort: boolean;
  /** Le net seul a un écart fort : il écarte le bulletin de « Valider les bulletins prêts ». */
  netFort?: boolean;
  /** « Net +14 % sur août » quand le net a un écart fort ; null sinon. */
  raisonNet?: string | null;
  /** Ce qui met la ligne en orange (« Net +14 % sur août · 22 h sup. »). */
  raison: string | null;
};

type PayrollPayslipRowProps = {
  /** Libellé principal de la ligne (mois ou nom du collaborateur). */
  name: string;
  state: PayslipRowState;
  onGenerate: () => void;
  onDelete: (payslipId: string) => void;
  deletingPayslipId: string | null;
  /** Texte affiché dans la confirmation de suppression. */
  deleteDescription: ReactNode;
  /** Écart avec le mois précédent (vue par mois). */
  ecart?: EcartLigne | null;
  /** Le salarié du bulletin : chaque alerte mène à l'écran où elle se corrige. */
  employeeId?: string | null;
};

function formatEuro(montant?: number | null): string | null {
  if (montant == null || Number.isNaN(montant)) return null;
  return new Intl.NumberFormat('fr-FR', {
    style: 'currency',
    currency: 'EUR',
    maximumFractionDigits: 0,
  }).format(montant);
}

export function PayrollPayslipRow({
  name,
  state,
  onGenerate,
  onDelete,
  deletingPayslipId,
  deleteDescription,
  ecart,
  employeeId,
}: PayrollPayslipRowProps) {
  const payslip = state.payslip;
  const netLabel = payslip ? formatEuro(payslip.net_a_payer) : null;
  const brutLabel = payslip ? formatEuro(payslip.salaire_brut) : null;
  const ecartAffiche = ecart ? (ecart.fort ? ecart.raison : ecart.texte) : null;
  const warnings = state.warnings ?? payslip?.warnings ?? [];
  const showNetBrut = hasNetSuperieurBrutWarning(warnings);
  // Toutes les alertes de la ligne, pas seulement la première.
  const codesDesAlertes = payslip?.codes_des_alertes;
  const alertes = alertesDeLaLigne(warnings, codesDesAlertes);
  const moisDuBulletin = payslip ? { year: payslip.year, month: payslip.month } : null;
  // Points à arbitrer (plafond transport…) : le bulletin est bon, la RH a une
  // décision à prendre. Pas une alerte : un badge gris, le détail au survol.
  const pointsAArbitrer = payslip?.points_a_arbitrer ?? [];
  // Bulletin repris de l'ancien logiciel : les actions restent visibles mais
  // grisées, le motif au survol (demande d'Alexandre, 21/09).
  const importe = estBulletinImporte(payslip);
  const perime = estPerime(payslip);
  const verification = enVerification(payslip);
  // Une correction qui ne trouve plus sa ligne bloque la validation : la ligne le dit.
  const correctionsEnAttente =
    state.status === 'success' ? messageCorrectionsEnAttente(payslip?.corrections_en_attente) : null;
  const companyId = useActiveCompanyId();
  const generationEnCours = useGenerationEnCours();
  const motifGeneration = generationEnCours ? 'Génération en cours : patientez' : undefined;
  const netNegatif = (payslip?.net_a_payer ?? 0) < 0;
  const valide = payslip?.status === 'valide';
  const fenetreSuppression = fenetreDeSuppression(valide);
  // Un brouillon se refait toujours depuis la liste, même quand rien n'est signalé
  // « À recalculer » : la cliente devait ouvrir « Modifier » pour le faire (23/12).
  const regenerable = peutSeRegenererDepuisLaListe(payslip);
  const enAlerte = warnings.length > 0 || netNegatif;
  const badgeValide = (
    <Badge className="bg-emerald-600 text-white hover:bg-emerald-600" data-testid="badge-valide">
      Validé
    </Badge>
  );

  const statusBadge =
    state.status === 'success' ? (
      enAlerte ? (
        <Badge variant="outline" className="border-amber-200 bg-amber-50 text-amber-800">
          <AlertTriangle className="mr-1 h-3 w-3" aria-hidden />
          Alerte
        </Badge>
      ) : valide ? (
        badgeValide
      ) : (
        <Badge variant="outline" className="border-emerald-200 bg-emerald-50 text-emerald-800">
          Généré
        </Badge>
      )
    ) : state.status === 'loading' ? (
      <Badge variant="outline" className="border-sky-200 bg-sky-50 text-sky-800">
        En cours…
      </Badge>
    ) : state.status === 'error' ? (
      <Badge variant="outline" className="border-red-200 bg-red-50 text-red-800">
        {presentationLigneEnErreur(state.refus).badge}
      </Badge>
    ) : state.status === 'unavailable' ? (
      <Badge variant="outline" className="text-muted-foreground">
        {libelleDuBlocage(state.errorMessage ?? '')}
      </Badge>
    ) : (
      <Badge variant="outline" className="text-muted-foreground">
        À générer
      </Badge>
    );

  const meta = (
    <>
      {statusBadge}
      {state.status === 'success' && enAlerte && valide ? badgeValide : null}
      {importe && (
        <Badge variant="outline" className="text-muted-foreground" title={MOTIF_BULLETIN_IMPORTE}>
          Importé
        </Badge>
      )}
      {perime && (
        <Tooltip>
          <TooltipTrigger asChild>
            <Badge
              variant="outline"
              className="border-amber-200 bg-amber-50 text-amber-800"
              data-testid="badge-a-recalculer"
              tabIndex={0}
            >
              À recalculer
            </Badge>
          </TooltipTrigger>
          {infobulleARecalculer(payslip) ? (
            <TooltipContent className="max-w-xs">{infobulleARecalculer(payslip)}</TooltipContent>
          ) : null}
        </Tooltip>
      )}
      {verification && (
        <Tooltip>
          <TooltipTrigger asChild>
            <Badge
              variant="outline"
              className="border-sky-200 bg-sky-50 text-sky-800"
              data-testid="badge-verification"
              tabIndex={0}
            >
              Vérification…
            </Badge>
          </TooltipTrigger>
          <TooltipContent className="max-w-xs">{infobulleEnVerification(payslip)}</TooltipContent>
        </Tooltip>
      )}
      {correctionsEnAttente && (
        <Badge
          variant="outline"
          className="border-red-200 bg-red-50 text-red-800"
          data-testid="badge-correction-en-attente"
          title={correctionsEnAttente}
        >
          <AlertTriangle className="mr-1 h-3 w-3" aria-hidden />
          Correction en attente
        </Badge>
      )}
      {state.status === 'success' && pointsAArbitrer.length > 0 && (
        <Badge
          variant="outline"
          className="text-muted-foreground"
          title={pointsAArbitrer.join(' · ')}
        >
          À arbitrer
        </Badge>
      )}
      {(brutLabel || netLabel) && (
        <span className="text-xs text-muted-foreground tabular-nums">
          {[brutLabel && `Brut ${brutLabel}`, netLabel && `Net ${netLabel}`]
            .filter(Boolean)
            .join(' · ')}
        </span>
      )}
      {state.status === 'success' && ecartAffiche && (
        <span
          className={
            ecart?.fort
              ? 'text-xs font-medium tabular-nums text-amber-700 dark:text-amber-400'
              : 'text-xs tabular-nums text-muted-foreground'
          }
          data-testid="ecart-mois-precedent"
        >
          {ecartAffiche}
        </span>
      )}
    </>
  );

  let actions: ReactNode;
  if (state.status === 'loading') {
    actions = <Loader2 className="h-5 w-5 animate-spin text-muted-foreground" />;
  } else if (state.status === 'unavailable') {
    actions = null;
  } else if (state.status === 'success' && payslip) {
    actions = (
      <>
        <ViewLinkButton href={payslip.preview_url ?? payslip.url ?? ''} title="Visualiser le bulletin" downloadUrl={payslip.url} downloadName={payslip.name} />
        {/* Tout le bulletin ligne par ligne, bases et taux, avant validation (04/12). */}
        <Button variant="outline" size="sm" asChild>
          <Link to={lienDuDetail(payslip.id)} data-testid="ouvrir-detail-bulletin" title="Toutes les lignes, bases, taux, compteurs et heures">
            <TableProperties className="mr-2 h-4 w-4" />
            Détail
          </Link>
        </Button>
        {importe || generationEnCours ? (
          <Button variant="outline" size="sm" disabled title={importe ? MOTIF_BULLETIN_IMPORTE : motifGeneration}>
            <Edit className="mr-2 h-4 w-4" />
            Modifier
          </Button>
        ) : (
          <Button variant="outline" size="sm" asChild>
            <Link to={`/payslips/${payslip.id}/edit`}>
              <Edit className="mr-2 h-4 w-4" />
              Modifier
            </Link>
          </Button>
        )}
        {perime || regenerable ? (
          <Button
            size="sm"
            variant={perime ? 'default' : 'outline'}
            className={perime ? CLASSE_BOUTON_RECALCULER : undefined}
            onClick={onGenerate}
            disabled={generationEnCours}
            title={
              motifGeneration ??
              (perime ? undefined : 'Refaire le calcul avec les données d’aujourd’hui')
            }
            data-testid="recalculer-ligne"
          >
            <RefreshCw className="mr-2 h-4 w-4" />
            {perime ? 'Recalculer' : 'Régénérer'}
          </Button>
        ) : null}
        <ReportNetNegatif
          payslipId={payslip.id}
          companyId={companyId}
          variante="ligne"
        />
        <DownloadLinkButton href={payslip.url} download={payslip.name} label="Télécharger" />
        <AlertDialog>
          <AlertDialogTrigger asChild>
            <Button
              variant="ghost"
              size="icon"
              className="h-8 w-8 text-destructive hover:text-destructive"
              disabled={deletingPayslipId === payslip.id || importe || generationEnCours}
              title={importe ? MOTIF_BULLETIN_IMPORTE : motifGeneration}
            >
              {deletingPayslipId === payslip.id ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <Trash2 className="h-4 w-4" />
              )}
              <span className="sr-only">Supprimer</span>
            </Button>
          </AlertDialogTrigger>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>{fenetreSuppression.titre}</AlertDialogTitle>
              <AlertDialogDescription>
                {fenetreSuppression.peutSupprimer ? deleteDescription : fenetreSuppression.explication}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>{fenetreSuppression.peutSupprimer ? 'Annuler' : 'Fermer'}</AlertDialogCancel>
              {fenetreSuppression.peutSupprimer ? (
                <AlertDialogAction onClick={() => onDelete(payslip.id)}>Supprimer</AlertDialogAction>
              ) : null}
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </>
    );
  } else if (state.status === 'error') {
    const enErreur = presentationLigneEnErreur(state.refus);
    actions = (
      <Button
        size="sm"
        variant={enErreur.boutonRouge ? 'destructive' : 'outline'}
        onClick={onGenerate}
        disabled={generationEnCours}
        title={motifGeneration}
      >
        {enErreur.bouton}
      </Button>
    );
  } else {
    actions = (
      <Button size="sm" variant="outline" onClick={onGenerate} disabled={generationEnCours} title={motifGeneration}>
        Générer
      </Button>
    );
  }

  return (
    <DocumentFileRow
      name={
        <>
          {name}
          {showNetBrut ? <PayslipNetBrutInlineLabel /> : null}
        </>
      }
      rowHref={state.status === 'success' && payslip && !generationEnCours ? `/payslips/${payslip.id}/edit` : undefined}
      subtitle={
        state.status === 'error' && state.errorMessage ? (
          <span className="text-destructive">{state.errorMessage}</span>
        ) : state.status === 'unavailable' && state.errorMessage ? (
          <span className="text-muted-foreground">{state.errorMessage}</span>
        ) : correctionsEnAttente ? (
          <span className="text-destructive" data-testid="correction-en-attente-ligne">
            {correctionsEnAttente}
          </span>
        ) : undefined
      }
      details={
        // Hors de la zone cliquable de la ligne : chaque alerte porte son propre
        // lien (fiche, calendrier, primes…), retour de la cliente du 28/12.
        state.status !== 'success' || correctionsEnAttente ? undefined : alertes.length > 0 ? (
          <ul className="space-y-0.5" data-testid="alertes-de-la-ligne">
            {alertes.map((alerte) => (
              <li key={alerte.message} className="text-amber-700 dark:text-amber-400">
                {alerte.message}{' '}
                <LienVersLEcran lien={lienDeLAlerte(alerte.code, employeeId, moisDuBulletin)} />
              </li>
            ))}
          </ul>
        ) : pointsAArbitrer.length > 0 ? (
          // Point à arbitrer : lisible sans survol, en gris, une ligne.
          <span className="text-muted-foreground">
            {pointsAArbitrer[0]}{' '}
            <LienVersLEcran
              lien={lienDeLAlerte(codesDesAlertes?.[pointsAArbitrer[0]], employeeId, moisDuBulletin)}
            />
          </span>
        ) : undefined
      }
      meta={meta}
      actions={actions}
    />
  );
}
