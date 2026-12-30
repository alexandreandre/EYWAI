// frontend/src/pages/rh/PayslipEdit.tsx

/**
 * Corriger un bulletin par ses variables du mois (audit du 28/09).
 *
 * L'écran ne retouche plus les lignes du bulletin : un montant retouché laissait
 * cotisations, net et cumuls de l'ancien calcul. On y corrige les heures sup et
 * les primes du mois, et les notes ; à l'enregistrement, le serveur écrit ces
 * variables puis recalcule tout le bulletin. Le reste se corrige à sa source
 * (planning, fiche, saisies), puis « Régénérer ».
 */

import { useConfirmation } from '@/hooks/useConfirmation';
import { dateEnClair, dateHeureEnClair } from '@/components/payslip/comparaisonAffichage';
import { pageTitleClassName } from '@/components/layout';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Eye, History, Loader2, TableProperties } from 'lucide-react';

import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert';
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
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs';
import { useToast } from '@/components/ui/use-toast';
import { Chargement } from '@/components/Chargement';

import {
  editPayslip,
  getEmployeePayslips,
  getPayslipDetails,
  getPayslipHistory,
  isPayslipBlocMaintienPresent,
  restorePayslipVersion,
  validatePayslip,
  type PayslipDetail,
} from '@/api/payslips';
import { getEmployeeMonthlyInputs } from '@/api/saisies';
import { hasRhAccess, useAuth } from '@/contexts/AuthContext';
import { isPlatformAdmin } from '@/lib/platformAdmin';
import { cn } from '@/lib/utils';
import { queryKeys } from '@/lib/queryKeys';
import {
  avertissementMoisPrecedent,
  moisPrecedentARecalculer,
} from '@/features/payroll/utils/validationMoisPrecedent';
import { useEmployeeQuery } from '@/hooks/queries/useEmployeeQuery';
import { useActiveCompanyId } from '@/hooks/queries/useCompanyId';

import BulletinACorriger from '@/components/payslip-edit/bulletin-a-corriger/BulletinACorriger';
import BarreDeCorrection from '@/components/payslip-edit/bulletin-a-corriger/BarreDeCorrection';
import {
  lierLeReport,
  nombreDeChangements,
  type ReportsDeCorrections,
  versionAAnnuler,
} from '@/features/payroll/utils/bulletinACorriger';
import LignesDuBulletinCard from '@/components/payslip-edit/LignesDuBulletinCard';
import {
  choixApresCorrection,
  lienCalendrierDuSalarie,
  prenomDuBulletin,
  type RefusApresCorrection,
} from '@/features/payroll/utils/heuresSurArret';
import {
  estBulletinIntrouvable,
  lienListeDesBulletins,
  messageBulletinNonCharge,
  messageBulletinRemplace,
  type MessageEcran,
} from '@/features/payroll/utils/bulletinRemplace';
import { invaliderApresBulletin } from '@/features/payroll/utils/invalidationsBulletin';
import { rechargementsDuBulletin } from '@/features/payroll/utils/rechargementBulletin';
import HistoryPanel from '@/components/payslip-edit/HistoryPanel';
import { ONGLET_D_OUVERTURE } from '@/components/payslip-edit/ongletsBulletin';
import { RecuperationDuMoisCard } from '@/components/payslip-edit/RecuperationDuMoisCard';
import NotesSection from '@/components/payslip-edit/NotesSection';
import PayslipPreviewFrame from '@/components/payslip-edit/PayslipPreviewFrame';
import { DetailDuBulletin } from '@/components/payslip-edit/DetailDuBulletin';
import { CongesDuBulletinCard } from '@/components/payslip-edit/CongesDuBulletinCard';
import { ongletDemande } from '@/features/payroll/utils/detailDuBulletin';
import DebloquerBulletinButton from '@/components/payslip-edit/DebloquerBulletinButton';
import RegeneratePayslipButton from '@/components/payslip-edit/RegeneratePayslipButton';
import { MaintenanceDetailModal } from '@/components/payslip/MaintenanceDetailModal';
import { useGardeDesLiens } from '@/features/payroll/hooks/useGardeDesLiens';
import { PayslipAlertsBanner } from '@/components/payslip/PayslipAlertsBanner';
import { CorrectionsPerimeesAlerte } from '@/components/payslip/CorrectionsPerimeesAlerte';
import { ReportNetNegatif } from '@/features/payroll/components/ReportNetNegatif';
import { LignesExpliquees } from '@/features/payroll/components/LignesExpliquees';
import { ComparaisonMoisDernier } from '@/features/payroll/components/ComparaisonMoisDernier';
import { PayslipComparisonTab } from '@/components/payslip/PayslipComparisonTab';
import { PayslipTrendTab } from '@/components/payslip/PayslipTrendTab';
import { PayslipValidateBlockedModal } from '@/components/payslip/PayslipValidateBlockedModal';
import {
  aDesModifications,
  avecSaisiesSurLeNet,
  type DemandeDeCorrection,
  estTempsPartiel,
  etatInitial,
  saisiesApresLeCalcul,
  recalculAttendu,
  repasseEnBrouillon,
  requeteDeCorrection,
  titreDuBulletin,
  type EtatCorrections,
  type SaisieDuMois,
} from '@/features/payroll/utils/correctionsBulletin';
import { lienVariablesDuMois } from '@/features/payroll/utils/payslipDerivedLines';
import { bandeauExportsDuMois } from '@/lib/exportsARefaire';
import { estPerime, messageARecalculer, phrasesApresCorrection } from '@/features/payroll/utils/bulletinARecalculer';
import { phraseRemise } from '@/features/payroll/utils/remiseBulletin';
import {
  messageEnVerification,
  delaiAvantRelecture,
  enVerification,
} from '@/features/payroll/utils/validesEnVerification';

const QUESTION_ABANDON = 'Vos corrections ne sont pas enregistrées. Les abandonner ?';

function isCriticalValidationBlock(err: unknown): boolean {
  const ax = err as { response?: { status?: number; data?: { detail?: unknown } } };
  if (ax.response?.status !== 400) return false;
  const detail = ax.response.data?.detail;
  return (
    typeof detail === 'object' &&
    detail !== null &&
    'critical_alerts' in detail &&
    Array.isArray((detail as { critical_alerts: unknown }).critical_alerts)
  );
}

function messageDErreur(error: unknown, parDefaut: string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } }).response?.data?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return 'Correction refusée : une valeur saisie est invalide.';
  return parDefaut;
}

function netDuBulletin(data: unknown): number | null {
  const valeur = (data as { net_a_payer?: unknown } | null)?.net_a_payer;
  return typeof valeur === 'number' ? valeur : null;
}

function statutHttp(error: unknown): number | undefined {
  return (error as { response?: { status?: number } }).response?.status;
}

function dateCourte(iso: string): string {
  return dateEnClair(iso) || iso;
}

export default function PayslipEdit() {
  const { payslipId } = useParams<{ payslipId: string }>();
  const [parametres] = useSearchParams();
  const navigate = useNavigate();
  const { toast } = useToast();
  const { user } = useAuth();
  const queryClient = useQueryClient();
  const companyId = useActiveCompanyId();

  const [payslip, setPayslip] = useState<PayslipDetail | null>(null);
  const [initial, setInitial] = useState<EtatCorrections | null>(null);
  const [etat, setEtat] = useState<EtatCorrections | null>(null);
  // Les reports posés (ligne → correction non placée qu'elle remplace) : avec
  // l'état, pas dans l'onglet, démonté à chaque changement d'onglet.
  const [reports, setReports] = useState<ReportsDeCorrections>({});
  const lienDeReport = useCallback(
    (code: string, id: string | null) => setReports((avant) => lierLeReport(avant, code, id)),
    []
  );
  const [isLoading, setIsLoading] = useState(true);
  const { data: salarieBulletin } = useEmployeeQuery(payslip?.employee_id);
  const [isSaving, setIsSaving] = useState(false);
  const [resultat, setResultat] = useState<{
    netAvant: number | null;
    netApres: number | null;
    version: string | null;
    /** La version d'historique écrite par cette application : « Annuler » ne remet qu'elle. */
    versionHistorique: number | null;
    etaitValide: boolean;
  } | null>(null);
  // « Tout annuler » remonte l'onglet : les lignes ouvertes se ferment.
  const [remontage, setRemontage] = useState(0);
  const [lignesSansMotif, setLignesSansMotif] = useState(0);
  // `?onglet=detail` (liste des bulletins) ou un autre onglet ; « Détail » sinon.
  const [activeTab, setActiveTab] = useState(() => ongletDemande(parametres.get('onglet'), ONGLET_D_OUVERTURE));
  // Un geste de l'onglet « Bulletin » : la carte de l'onglet « Corriger » à ouvrir, pré-remplie.
  const [demande, setDemande] = useState<DemandeDeCorrection | null>(null);
  const demandeTraitee = useCallback(() => setDemande(null), []);
  const [confirmationValide, setConfirmationValide] = useState(false);
  const [saisiesDuMois, setSaisiesDuMois] = useState<SaisieDuMois[]>([]);
  // Le mois précédent à recalculer : la validation le dit avant de partir.
  const [avertissementValidation, setAvertissementValidation] = useState<string | null>(null);
  const [validateModalOpen, setValidateModalOpen] = useState(false);
  const [validateBusy, setValidateBusy] = useState(false);
  // Refus « heures sur un jour d'arrêt » du recalcul d'après une correction :
  // le dialogue du choix s'ouvre au lieu de proposer « Régénérer » (refusé de nouveau).
  const [refusApresCorrection, setRefusApresCorrection] =
    useState<RefusApresCorrection | null>(null);
  const [showMaintienModal, setShowMaintienModal] = useState(false);
  const [echecChargement, setEchecChargement] = useState<MessageEcran | null>(null);

  const appliquer = useCallback((data: PayslipDetail) => {
    const depart = etatInitial(data.payslip_data, data.pdf_notes);
    setPayslip(data);
    setInitial(depart);
    setEtat(depart);
    setReports({});
  }, []);

  /** 404 : supprimé, ou supprimé puis généré à nouveau (autre identifiant). */
  const bulletinRemplace = useCallback(
    async (connu: PayslipDetail | null) => {
      toast(messageBulletinRemplace());
      await invaliderApresBulletin(queryClient, companyId, connu?.employee_id);
      navigate(lienListeDesBulletins(connu), { replace: true });
    },
    [toast, queryClient, companyId, navigate]
  );

  // Société du bulletin, envoyée à chaque appel : un autre onglet a pu changer
  // celle du localStorage, et le bulletin y serait « introuvable ».
  const societeDuBulletin = payslip?.company_id ?? companyId;

  // Les listes de bulletins (paie, fiche salarié) et les onglets du bulletin
  // sont en cache : sans cela, ils montraient l'ancien net après une correction.
  const invaliderListes = useCallback(() => {
    if (!payslip) return;
    void invaliderApresBulletin(queryClient, companyId, payslip.employee_id);
  }, [queryClient, companyId, payslip]);

  const rechargements = useMemo(
    () =>
      rechargementsDuBulletin({
        lire: payslipId ? () => getPayslipDetails(payslipId, societeDuBulletin) : null,
        appliquer,
        remplace: () => bulletinRemplace(payslip),
        signalerEchec: (error) =>
          toast({ ...messageBulletinNonCharge(error), variant: 'destructive' }),
        invaliderListes,
      }),
    [payslipId, societeDuBulletin, appliquer, bulletinRemplace, payslip, toast, invaliderListes]
  );
  const { recharger, apresChangement } = rechargements;

  const charger = useCallback(async () => {
    if (!payslipId) return;
    setIsLoading(true);
    setEchecChargement(null);
    try {
      appliquer(await getPayslipDetails(payslipId, companyId));
    } catch (error) {
      if (estBulletinIntrouvable(error)) await bulletinRemplace(null);
      else setEchecChargement(messageBulletinNonCharge(error));
    } finally {
      setIsLoading(false);
    }
  }, [payslipId, companyId, appliquer, bulletinRemplace]);

  useEffect(() => {
    if (!payslipId) {
      navigate('/');
      return;
    }
    void charger();
  }, [payslipId, navigate, charger]);

  // Les retenues et versements sur le net ne sont pas des lignes du bulletin :
  // on les lit dans les saisies du mois pour les montrer avec les primes.
  useEffect(() => {
    if (!payslip) return;
    let annule = false;
    getEmployeeMonthlyInputs(payslip.employee_id, payslip.year, payslip.month)
      .then((reponse) => {
        if (annule) return;
        const saisies = Array.isArray(reponse.data) ? (reponse.data as SaisieDuMois[]) : [];
        setInitial((i) => (i ? avecSaisiesSurLeNet(i, saisies) : i));
        setEtat((e) => (e ? avecSaisiesSurLeNet(e, saisies) : e));
        setSaisiesDuMois(saisies);
      })
      .catch(() => {
        if (annule) return;
        toast({
          title: 'Retenues et versements sur le net non chargés',
          description:
            'Les primes du mois s’affichent sans eux. Rechargez la page pour les voir et les corriger.',
          variant: 'destructive',
        });
      });
    return () => {
      annule = true;
    };
  }, [payslip, toast]);

  // Les bulletins du salarié (liste en cache de la Paie) : l'état « à
  // recalculer » du mois précédent, que la validation annonce.
  const bulletinsDuSalarie = useQuery({
    queryKey: queryKeys.employeePayslips(companyId, payslip?.employee_id),
    queryFn: () => getEmployeePayslips(payslip!.employee_id),
    enabled: Boolean(companyId && payslip?.employee_id),
    staleTime: 30_000,
  });

  const modifie = initial && etat ? aDesModifications(initial, etat) : false;

  // Validé aux données changées : Martine le recalcule sans rien enregistrer,
  // hors de la requête. L'écran se relit jusqu'au verdict, jamais pendant une
  // correction en cours (la relecture l'effacerait).
  const delaiRelecture = delaiAvantRelecture(payslip, modifie);
  useEffect(() => {
    if (delaiRelecture === null) return;
    const minuteur = window.setTimeout(() => void recharger(), delaiRelecture);
    return () => window.clearTimeout(minuteur);
  }, [delaiRelecture, payslip, recharger]);
  const recalculPrevu = initial && etat ? recalculAttendu(initial, etat) : false;
  const resultatCourant =
    resultat && !modifie && resultat.version === (payslip?.updated_at ?? null) ? resultat : null;

  useEffect(() => {
    if (modifie) setResultat(null);
  }, [modifie]);

  useEffect(() => {
    const avantDeQuitter = (e: BeforeUnloadEvent) => {
      if (modifie) {
        e.preventDefault();
        e.returnValue = '';
      }
    };
    window.addEventListener('beforeunload', avantDeQuitter);
    return () => window.removeEventListener('beforeunload', avantDeQuitter);
  }, [modifie]);

  /** Faux si la RH préfère garder ses corrections en cours. */
  const { demander, fenetre } = useConfirmation();
  const abandonnerSiBesoin = useCallback(
    async () =>
      !modifie ||
      demander({
        titre: QUESTION_ABANDON,
        description: 'Les corrections saisies et non enregistrées seront perdues.',
        confirmer: 'Abandonner les corrections',
        annuler: 'Garder mes corrections',
        destructif: true,
      }),
    [modifie, demander]
  );

  const aller = async (lien: string) => {
    if (await abandonnerSiBesoin()) navigate(lien);
  };
  useGardeDesLiens(modifie, (lien) => void aller(lien));

  const enregistrer = async () => {
    if (!payslipId || !payslip || !initial || !etat) return;
    setConfirmationValide(false);
    setResultat(null);
    setDemande(null);
    setIsSaving(true);
    try {
      const netAvant = netDuBulletin(payslip.payslip_data);
      const reponse = await editPayslip(
        payslipId,
        requeteDeCorrection(initial, etat, payslip.updated_at),
        payslip.company_id
      );
      const suite = choixApresCorrection(reponse);
      if (suite.kind === 'choix') {
        toast({
          title: 'Corrections enregistrées, bulletin non recalculé',
          description: `${suite.refus.message} Choisissez quoi faire de ces heures.`,
          variant: 'destructive',
        });
        setRefusApresCorrection(suite.refus);
      } else if (suite.kind === 'regenerer') {
        toast({
          title: 'Corrections enregistrées, bulletin non recalculé',
          description: `${suite.message} — utilisez « Recalculer ».`,
          variant: 'destructive',
        });
      } else if (reponse.recalcule) {
        toast({
          title: 'Bulletin corrigé et recalculé',
          description: ['Brut, cotisations, net et cumuls ont suivi la correction.', ...phrasesApresCorrection(reponse)].join(' '),
        });
        const historique = reponse.payslip?.edit_history;
        setResultat({
          netAvant,
          netApres: netDuBulletin(reponse.payslip?.payslip_data),
          version: reponse.payslip?.updated_at ?? null,
          versionHistorique:
            Array.isArray(historique) && historique.length > 0
              ? historique.reduce((max, v) => Math.max(max, v.version), 0) || null
              : null,
          etaitValide: payslip.status === 'valide',
        });
      } else {
        toast({ title: 'Notes enregistrées' });
      }
      await apresChangement();
    } catch (error) {
      if (statutHttp(error) === 409) {
        toast({
          title: 'Le bulletin a changé depuis son ouverture',
          description: 'Il a été rechargé : refaites vos corrections sur la version à jour.',
          variant: 'destructive',
        });
        await recharger();
      } else if (estBulletinIntrouvable(error)) {
        await bulletinRemplace(payslip);
      } else {
        toast({
          title: 'Correction impossible',
          description: messageDErreur(error, 'Impossible d’enregistrer les corrections'),
          variant: 'destructive',
        });
      }
    } finally {
      setIsSaving(false);
    }
  };

  const annulerLApplication = async () => {
    if (!payslipId || !payslip) return;
    setIsSaving(true);
    try {
      const versions = await getPayslipHistory(payslipId);
      // Seulement la version de cette application : une autre arrivée depuis
      // (régénération, autre onglet) ne se remet pas en un clic.
      const derniere = versionAAnnuler(versions, {
        version: resultat?.versionHistorique ?? null,
        netAvant: resultat?.netAvant ?? null,
      });
      if (derniere === null) {
        toast({
          title: 'Annulation impossible ici',
          description: 'Le bulletin a changé depuis l’application. Ouvrez l’onglet « Historique » pour choisir la version.',
          variant: 'destructive',
        });
        setResultat(null);
        return;
      }
      const etaitValide = Boolean(resultat?.etaitValide) || payslip.status === 'valide';
      const reponse = await restorePayslipVersion(payslipId, derniere, payslip.company_id);
      const suite = choixApresCorrection(reponse);
      if (suite.kind === 'choix') {
        setRefusApresCorrection(suite.refus);
        toast({ title: 'Bulletin remis, non recalculé', description: suite.refus.message, variant: 'destructive' });
      } else if (suite.kind === 'regenerer') {
        toast({ title: 'Bulletin remis, non recalculé', description: `${suite.message} — utilisez « Recalculer ».`, variant: 'destructive' });
      } else {
        const brouillon = etaitValide && reponse.payslip?.status === 'brouillon';
        toast({
          title: 'Correction annulée',
          description: brouillon
            ? 'Le bulletin est revenu à sa version d’avant. Il est repassé en brouillon : validez-le de nouveau pour que le salarié le voie.'
            : 'Le bulletin est revenu à sa version d’avant.',
        });
      }
      setResultat(null);
      await apresChangement();
    } catch (error) {
      toast({
        title: 'Annulation impossible',
        description: messageDErreur(error, 'Le bulletin n’a pas pu revenir à sa version d’avant'),
        variant: 'destructive',
      });
    } finally {
      setIsSaving(false);
    }
  };

  const demanderEnregistrement = () => {
    // Une note interne seule laisse le bulletin validé : rien à confirmer [J1].
    if (payslip?.status === 'valide' && initial && etat && repasseEnBrouillon(initial, etat)) {
      setConfirmationValide(true);
    } else void enregistrer();
  };

  const valider = async () => {
    if (!payslipId || !(await abandonnerSiBesoin())) return;
    setValidateBusy(true);
    try {
      appliquer(await validatePayslip(payslipId, societeDuBulletin));
      invaliderListes();
      toast({ title: 'Bulletin validé', description: 'Le statut du bulletin a été mis à jour.' });
    } catch (error) {
      if (isCriticalValidationBlock(error)) {
        setValidateModalOpen(true);
      } else if (estBulletinIntrouvable(error)) {
        await bulletinRemplace(payslip);
      } else {
        toast({
          title: 'Validation impossible',
          description: messageDErreur(error, 'Impossible de valider le bulletin'),
          variant: 'destructive',
        });
      }
    } finally {
      setValidateBusy(false);
    }
  };

  /** Sans bloquer : un mois précédent à recalculer est dit avant de valider. */
  const demanderValidation = () => {
    if (!payslip) return;
    const avant = moisPrecedentARecalculer(bulletinsDuSalarie.data, payslip.year, payslip.month);
    if (avant) {
      setAvertissementValidation(avertissementMoisPrecedent(avant, payslip.year, payslip.month));
    } else void valider();
  };

  if (isLoading) {
    return <Chargement variant="fullPage" label="Chargement du bulletin…" />;
  }
  if (echecChargement) {
    return (
      <div className="container mx-auto max-w-2xl space-y-4">
        <Alert variant="destructive" data-testid="bulletin-non-charge">
          <AlertTitle>{echecChargement.title}</AlertTitle>
          <AlertDescription>{echecChargement.description}</AlertDescription>
        </Alert>
        <div className="flex gap-2">
          <Button type="button" onClick={() => void charger()}>
            Réessayer
          </Button>
          <Button type="button" variant="outline" onClick={() => navigate('/payroll')}>
            Retour à la paie
          </Button>
        </div>
      </div>
    );
  }
  if (!payslip || !initial || !etat) {
    return null;
  }

  const isRH = hasRhAccess(user, payslip.company_id);
  const isEditLocked = Boolean(payslip.manual_edit_locked);
  const showAdminOverride =
    Boolean(payslip.period_edit_locked) && isPlatformAdmin(user) && !isEditLocked;
  const statut = payslip.status ?? 'brouillon';
  const recalculEnAttente = payslip.payslip_data?.recalcul_en_attente ?? null;
  const bandeauExports = bandeauExportsDuMois(payslip.exports_du_mois ?? [], dateCourte);
  // Un brouillon en vérification au bac à sable attend son verdict (lot 43).
  const validationBloquee = Boolean(
    recalculEnAttente || payslip.a_regenerer || estPerime(payslip) || enVerification(payslip)
  );
  // Ce qui a changé depuis le calcul, dit simplement (« La mutuelle a changé… »).
  const aRecalculer = messageARecalculer(payslip);
  const remise = phraseRemise(payslip);
  const lienSaisies = lienVariablesDuMois({
    employeeId: payslip.employee_id,
    year: payslip.year,
    month: payslip.month,
  });

  return (
    <div className="container mx-auto space-y-6">
      {fenetre}
      <PayslipAlertsBanner
        data={payslip.payslip_data}
        employeeId={payslip.employee_id}
        mois={{ year: payslip.year, month: payslip.month }}
      />
      <CorrectionsPerimeesAlerte
        payslipId={payslip.id}
        companyId={companyId}
        version={payslip.updated_at ?? null}
      />
      <ReportNetNegatif
        payslipId={payslip.id}
        companyId={payslip.company_id}
        variante="editeur"
      />

      {recalculEnAttente ? (
        <Alert variant="destructive" data-testid="recalcul-en-attente">
          <AlertTitle>Bulletin non recalculé</AlertTitle>
          <AlertDescription>
            {recalculEnAttente.motif ? (
              recalculEnAttente.motif
            ) : (
              <>
                Les dernières corrections sont enregistrées, mais le recalcul a échoué (
                {recalculEnAttente.erreur}). Recalculez le bulletin avant de le valider.
              </>
            )}
          </AlertDescription>
        </Alert>
      ) : null}

      {payslip.a_regenerer ? (
        <Alert data-testid="a-regenerer">
          <AlertTitle>À recalculer</AlertTitle>
          <AlertDescription>{payslip.a_regenerer}</AlertDescription>
        </Alert>
      ) : null}

      {enVerification(payslip) ? (
        <Alert data-testid="en-verification">
          <AlertTitle>Vérification en cours</AlertTitle>
          <AlertDescription>{messageEnVerification(payslip)}</AlertDescription>
        </Alert>
      ) : null}

      {aRecalculer ? (
        <Alert data-testid="a-recalculer">
          <AlertTitle>À recalculer</AlertTitle>
          <AlertDescription>{aRecalculer}</AlertDescription>
        </Alert>
      ) : null}

      {bandeauExports ? (
        <Alert
          data-testid="exports-du-mois"
          variant={bandeauExports.aRefaire ? 'destructive' : 'default'}
        >
          <AlertTitle>{bandeauExports.titre}</AlertTitle>
          <AlertDescription>{bandeauExports.texte}</AlertDescription>
        </Alert>
      ) : null}

      {isEditLocked && payslip.manual_edit_lock_reason ? (
        <Alert variant="destructive">
          <AlertTitle>Correction verrouillée</AlertTitle>
          <AlertDescription>{payslip.manual_edit_lock_reason}</AlertDescription>
        </Alert>
      ) : null}

      {showAdminOverride ? (
        <Alert>
          <AlertTitle>Override administrateur</AlertTitle>
          <AlertDescription>
            La période est normalement verrouillée pour les RH, mais vous pouvez encore corriger ce
            bulletin en tant qu&apos;administrateur plateforme.
          </AlertDescription>
        </Alert>
      ) : null}

      {remise ? (
        <Alert data-testid="remise-du-bulletin">
          <AlertDescription>{remise}</AlertDescription>
        </Alert>
      ) : null}

      {!isEditLocked && payslip.manual_edit_lock_until ? (
        <Alert>
          <AlertDescription>
            Correction autorisée jusqu&apos;au{' '}
            {dateEnClair(payslip.manual_edit_lock_until)}.
          </AlertDescription>
        </Alert>
      ) : null}

      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-4">
          <Button
            variant="outline"
            onClick={async () => {
              if (await abandonnerSiBesoin()) navigate(-1);
            }}
          >
            <ArrowLeft className="h-4 w-4 mr-2" />
            Retour
          </Button>
          <div>
            <h1 className={pageTitleClassName}>{titreDuBulletin(payslip.payslip_data, payslip.month, payslip.year)}</h1>
            <p className="text-muted-foreground">
              Corrigez directement sur le bulletin ; Martine le recalcule en entier.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2">
          {statut === 'valide' ? (
            <Badge className="bg-emerald-600 text-white hover:bg-emerald-600">
              Bulletin validé
              {payslip.validated_at
                ? ` · ${dateHeureEnClair(payslip.validated_at)}`
                : ''}
            </Badge>
          ) : isRH ? (
            <Button
              type="button"
              className="bg-primary text-primary-foreground hover:bg-primary/90"
              onClick={demanderValidation}
              disabled={validateBusy || validationBloquee}
              title={
                validationBloquee
                  ? (aRecalculer ??
                    (enVerification(payslip)
                      ? messageEnVerification(payslip)
                      : 'Recalculez le bulletin avant de le valider'))
                  : undefined
              }
            >
              {validateBusy ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
              Valider le bulletin
            </Button>
          ) : null}
          {isRH && payslip.peut_etre_debloque ? (
            <DebloquerBulletinButton
              payslip={payslip}
              onDebloque={(bulletin) => {
                appliquer(bulletin);
                invaliderListes();
              }}
              onEchec={(error) => {
                if (estBulletinIntrouvable(error)) void bulletinRemplace(payslip);
                else {
                  toast({
                    title: 'Déblocage impossible',
                    description: messageDErreur(error, 'Le bulletin n’a pas pu être débloqué'),
                    variant: 'destructive',
                  });
                  void recharger();
                }
              }}
            />
          ) : null}
          <RegeneratePayslipButton
            employeeId={payslip.employee_id}
            payslipId={payslip.id}
            year={payslip.year}
            month={payslip.month}
            contractPeriodId={payslip.contract_period_id}
            manuallyEdited={payslip.manually_edited}
            aRecalculer={Boolean(aRecalculer || payslip.a_regenerer || recalculEnAttente)}
            modificationsNonEnregistrees={modifie}
            employeeName={prenomDuBulletin(payslip.payslip_data)}
            refusInitial={refusApresCorrection}
            onRefusInitialFerme={() => setRefusApresCorrection(null)}
            disabled={isEditLocked}
            companyId={payslip.company_id}
            onRegenerated={rechargements.apresRegeneration}
          />
          <Button variant="outline" onClick={() => setActiveTab('detail')}>
            <TableProperties className="h-4 w-4 mr-2" />
            Détail
          </Button>
          <Button variant="outline" onClick={() => setActiveTab('bulletin')}>
            <Eye className="h-4 w-4 mr-2" />
            Bulletin
          </Button>
          <Button variant="outline" onClick={() => setActiveTab('historique')}>
            <History className="h-4 w-4 mr-2" />
            Historique
          </Button>
        </div>
      </div>

      <Tabs value={activeTab} onValueChange={setActiveTab}>
        <TabsList className={cn('grid h-auto w-full gap-1 p-1', 'grid-cols-2 sm:grid-cols-3 lg:grid-cols-6')}>
          <TabsTrigger value="detail">Détail</TabsTrigger>
          <TabsTrigger value="corriger">Corriger</TabsTrigger>
          <TabsTrigger value="bulletin">Bulletin</TabsTrigger>
          <TabsTrigger value="historique">Historique</TabsTrigger>
          <TabsTrigger value="comparaison">Comparaison N-1</TabsTrigger>
          <TabsTrigger value="tendance">Tendance</TabsTrigger>
        </TabsList>

        <TabsContent value="detail" className="mt-6">
          <DetailDuBulletin
            payslipId={payslip.id}
            companyId={payslip.company_id}
            version={payslip.updated_at ?? null}
          />
        </TabsContent>

        <TabsContent value="corriger" className="space-y-6 mt-6">
          <fieldset disabled={isEditLocked} className="space-y-6 border-0 p-0 m-0 min-w-0">
            <BulletinACorriger
              key={`${remontage}:${payslip.updated_at ?? ''}`}
              payslipId={payslip.id}
              version={payslip.updated_at ?? null}
              payslipData={payslip.payslip_data}
              initial={initial}
              etat={etat}
              onChange={setEtat}
              disabled={isEditLocked}
              employeeId={payslip.employee_id}
              year={payslip.year}
              month={payslip.month}
              lienPlanning={lienCalendrierDuSalarie(payslip.employee_id, { year: payslip.year, month: payslip.month })}
              lienFiche={`/employees/${encodeURIComponent(payslip.employee_id)}`}
              lienSaisies={lienSaisies}
              forfaitJours={salarieBulletin?.is_forfait_jour === true}
              tempsPartiel={estTempsPartiel(salarieBulletin)}
              demande={demande}
              onDemandeTraitee={demandeTraitee}
              reports={reports}
              onLienDeReport={lienDeReport}
              onLignesSansMotif={setLignesSansMotif}
              raisonDuVerrou={payslip.manual_edit_lock_reason}
              saisiesApresCalcul={saisiesApresLeCalcul(saisiesDuMois, payslip.generated_at, etat)}
              onAller={aller}
            />
            <CongesDuBulletinCard
              payslipId={payslip.id}
              companyId={payslip.company_id}
              version={payslip.updated_at ?? null}
              employeeId={payslip.employee_id}
              year={payslip.year}
              month={payslip.month}
              contractPeriodId={payslip.contract_period_id}
              manuallyEdited={payslip.manually_edited}
              modificationsNonEnregistrees={modifie}
              employeeName={prenomDuBulletin(payslip.payslip_data)}
              disabled={isEditLocked}
              // Des corrections en cours : l'écran ne se relit pas (il les effacerait).
              onRecale={() => (modifie ? invaliderListes() : void apresChangement())}
              onRegenerated={rechargements.apresRegeneration}
            />
            <NotesSection
              pdfNotes={etat.pdfNotes}
              internalNote={etat.noteInterne}
              internalNotes={payslip.internal_notes ?? []}
              changesSummary={etat.resume}
              onPdfNotesChange={(pdfNotes) => setEtat({ ...etat, pdfNotes })}
              onInternalNoteChange={(noteInterne) => setEtat({ ...etat, noteInterne })}
              onChangesSummaryChange={(resume) => setEtat({ ...etat, resume })}
            />
          </fieldset>
        </TabsContent>

        <TabsContent value="bulletin" className="mt-6 space-y-4">
          {isPayslipBlocMaintienPresent(payslip.payslip_data?.bloc_maintien) ? (
            <Button variant="outline" size="sm" onClick={() => setShowMaintienModal(true)}>
              Détail du maintien de salaire
            </Button>
          ) : null}
          <ComparaisonMoisDernier
            comparaison={payslip.comparaison_mois_dernier}
            annee={payslip.year}
            mois={payslip.month}
          />
          <RecuperationDuMoisCard
            payslipData={payslip.payslip_data}
            employeeId={payslip.employee_id}
            year={payslip.year}
            month={payslip.month}
            contractPeriodId={payslip.contract_period_id}
            companyId={payslip.company_id}
            manuallyEdited={payslip.manually_edited}
            disabled={isEditLocked || payslip.status === 'valide'}
            onRegenerated={rechargements.apresRegeneration}
          />
          <LignesDuBulletinCard
            payslipId={payslip.id}
            version={payslip.updated_at ?? null}
            disabled={isEditLocked}
            forfaitJours={salarieBulletin?.is_forfait_jour === true}
            onDemande={(nouvelle) => {
              setDemande(nouvelle);
              setActiveTab('corriger');
            }}
          />
          <LignesExpliquees payslipData={payslip.payslip_data} />
          {/* Clé : l'aperçu se refait après chaque rechargement du bulletin. */}
          <PayslipPreviewFrame
            key={payslip.updated_at ?? payslip.id}
            payslipId={payslip.id}
            pdfNotes={etat.pdfNotes}
            companyId={payslip.company_id}
          />
        </TabsContent>

        <TabsContent value="historique" className="mt-6">
          <HistoryPanel
            key={payslip.updated_at ?? payslip.id}
            payslipId={payslip.id}
            companyId={payslip.company_id}
            canRestore={!isEditLocked}
            onRecalculRefuse={setRefusApresCorrection}
            avantRestauration={abandonnerSiBesoin}
            onRestore={() => {
              void apresChangement();
              setActiveTab('corriger');
            }}
          />
        </TabsContent>

        <TabsContent value="comparaison" className="mt-0">
          <PayslipComparisonTab
            payslipId={payslip.id}
            employeeId={payslip.employee_id}
            isRH={isRH}
            onShowTrend={() => setActiveTab('tendance')}
            onPayslipRefresh={apresChangement}
          />
        </TabsContent>

        <TabsContent value="tendance" className="mt-0">
          <PayslipTrendTab
            payslipId={payslip.id}
            referenceYear={payslip.year}
            referenceMonth={payslip.month}
          />
        </TabsContent>
      </Tabs>

      <AlertDialog
        open={avertissementValidation !== null}
        onOpenChange={(open) => !open && setAvertissementValidation(null)}
      >
        <AlertDialogContent data-testid="validation-mois-precedent">
          <AlertDialogHeader>
            <AlertDialogTitle>Valider ce bulletin ?</AlertDialogTitle>
            <AlertDialogDescription>
              {avertissementValidation} Recalculez-le d’abord, ou validez quand même.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annuler</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                setAvertissementValidation(null);
                void valider();
              }}
            >
              Valider quand même
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={confirmationValide} onOpenChange={setConfirmationValide}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Corriger un bulletin validé ?</AlertDialogTitle>
            <AlertDialogDescription>
              Il repassera en brouillon : le salarié ne le verra plus tant qu’il n’aura pas été
              revalidé.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={isSaving}>Annuler</AlertDialogCancel>
            <AlertDialogAction
              disabled={isSaving}
              onClick={(e) => {
                e.preventDefault();
                void enregistrer();
              }}
            >
              Corriger et repasser en brouillon
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <PayslipValidateBlockedModal
        open={validateModalOpen}
        onOpenChange={setValidateModalOpen}
        payslipId={payslip.id}
        employeeId={payslip.employee_id}
        mois={{ year: payslip.year, month: payslip.month }}
        companyId={payslip.company_id}
        isRH={isRH}
        onValidated={apresChangement}
      />

      {isPayslipBlocMaintienPresent(payslip.payslip_data?.bloc_maintien) ? (
        <MaintenanceDetailModal
          open={showMaintienModal}
          onClose={() => setShowMaintienModal(false)}
          maintien={payslip.payslip_data.bloc_maintien}
        />
      ) : null}

      {/* Barre fixe : où qu'elle soit dans la page, la RH voit qu'il reste à
          enregistrer (le 12/09, des heures corrigées n'avaient jamais été
          enregistrées, le bouton du haut étant hors de vue). */}
      {!isEditLocked && initial && etat ? (
        <BarreDeCorrection
          changements={modifie ? Math.max(1, nombreDeChangements(initial, etat)) : 0}
          lignesSansMotif={lignesSansMotif}
          recalculPrevu={recalculPrevu}
          enCours={isSaving}
          resultat={resultatCourant}
          onAppliquer={demanderEnregistrement}
          onToutAnnuler={() => {
            setEtat(initial);
            setReports({});
            setRemontage((n) => n + 1);
          }}
          onAnnulerLApplication={() => void annulerLApplication()}
          onFermerResultat={() => setResultat(null)}
        />
      ) : null}
    </div>
  );
}
