// src/pages/EmployeeDetail.tsx

import { useConfirmation } from '@/hooks/useConfirmation';
import { messageBulletinsARecalculer } from "@/components/saisies/libellesSaisie";
import { actionRecalculerMaintenant } from "@/components/saisies/actionRecalculerMaintenant";
import { log } from '@/lib/logger';
import { lazy, Suspense, useCallback, useState, useEffect, useRef, useMemo } from "react";
import { useParams, Link, useNavigate, useLocation } from "react-router-dom";
import { deleteEmployee, updateEmployee } from "@/api/employees";
import apiClient from "@/api/apiClient";
import { EmployeeOnboardingCompletion } from "@/features/employee-detail/components/EmployeeOnboardingCompletion";
import { EmployeePendingExitBanner } from "@/features/employee-detail/components/EmployeePendingExitBanner";
import { EmployeeAlertesPaieBanner } from "@/features/employee-detail/components/EmployeeAlertesPaieBanner";
import { ChoixDeLaSocieteNote } from "@/features/employee-detail/components/ChoixDeLaSocieteNote";
import { EmployeeProfileEditDialog } from "@/features/employee-detail/components/EmployeeProfileEditDialog";
import { AlertePcsCadre } from "@/features/pcs-ese/AlertePcsCadre";
import { ouvreLaModification } from "@/features/employee-detail/utils/lienModification";
import { isProfileIncomplete } from "@/features/employee-detail/components/employeeProfileFormUtils";
import * as saisiesApi from "@/api/saisies";
import { useCalendar } from "@/hooks/useCalendar";
import { useMoisDePaie } from "@/features/payroll/hooks/useMoisDePaie";
import { useBasculeDeLaSociete } from "@/hooks/useBasculeDeLaSociete";
import { toast } from "@/components/ui/use-toast";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Loader2, ArrowLeft, ClipboardEdit, MessageSquare, Calendar as CalendarIcon, FileText, TrendingUp, Stethoscope, ScanLine, Palmtree } from "lucide-react";
import { Chargement } from '@/components/Chargement';
import { EmployeeDetailBadgeuseSection } from "@/components/badgeuse/rh/EmployeeDetailBadgeuseSection";
import { getEmployeeDaysSummary } from "@/api/badgeuse";
import { periodRangeLastDays } from "@/lib/badgeuseApiUtils";
import { EmployeeDetailHeaderCard } from "@/components/employee-detail/EmployeeDetailHeaderCard";
import { EmployeeContractPeriodsCard } from "@/components/employee-detail/EmployeeContractPeriodsCard";
import { EmployeeDetailTrialPeriodCard } from "@/components/employee-detail/EmployeeDetailTrialPeriodCard";
import {
  EmployeeDetailAnnualReviewsTab,
  annualReviewsEmployeeQueryKey,
} from "@/components/employee-detail/EmployeeDetailAnnualReviewsTab";
import { getEmployeeAnnualReviews } from "@/api/annualReviews";
import { hasAnnualReviewTabAlert } from "@/lib/annualReviewLabels";
import * as collectiveAgreementsApi from "@/api/collectiveAgreements";
import { EmployeeCSEBlock } from "@/components/EmployeeCSEBlock";
import {
  EmployeeDetailMedicalTab,
  medicalEmployeeQueryKey,
} from "@/components/employee-detail/EmployeeDetailMedicalTab";
import { hasCurrentWorkplaceAccommodation, hasMedicalOverdue } from "@/lib/medicalFollowUpLabels";
import { getMedicalSettings, getObligationsForEmployee } from "@/api/medicalFollowUp";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { invaliderApresSaisie } from "@/features/payroll/utils/invalidationsBulletin";
import { assignEmployeeTeam, getTeams } from "@/api/teams";
import { EmployeeDetailDocumentsTab } from "@/components/employee-detail/EmployeeDetailDocumentsTab";
import { EmployeeDetailLeaveBalancesTab } from "@/components/employee-detail/EmployeeDetailLeaveBalancesTab";
import { EmployeeBoethCard } from "@/features/employee-detail/components/EmployeeBoethCard";
import { getEmployeeBoeth } from "@/api/oethSettings";
import { EmployeePasSettingsCard } from "@/features/employee-detail/components/EmployeePasSettingsCard";
import { EmployeeTimeTrackingCard } from "@/features/employee-detail/components/EmployeeTimeTrackingCard";
import { EmployeeRegleHeuresSupCard } from "@/features/employee-detail/components/EmployeeRegleHeuresSupCard";
import {
  diffWatchedSnapshots,
  extractWatchedSnapshot,
  resolveAvenantTypeFromDiffs,
  type ContractualFieldDiff,
} from "@/utils/employeeContractualWatch";
import { useCompany } from "@/contexts/CompanyContext";
import { useAuth } from "@/contexts/AuthContext";
import { isPayrollFocusActive } from "@/lib/payrollFocus";
import { SaisieModal } from "@/components/SaisieModal";
import { cn } from "@/lib/utils";
import { sortAffiliatedCompanyAgreements } from '@/lib/companyCollectiveAgreementUtils';
import { TAB_AUGMENTATIONS_PROMOTIONS, TAB_SAISIE, TAB_SOLDE_CONGES, coercePayrollFocusEmployeeTab, normalizeEmployeeDetailTab } from "@/features/employee-detail/utils/tabs";
import type { Employee } from "@/features/employee-detail/types";
import { EmployeeDetailSaisiesTab } from "@/features/employee-detail/components/EmployeeDetailSaisiesTab";
import { WorkMedalEmployeeSection } from "@/features/work-medals/components/WorkMedalEmployeeSection";
import { EmployeeLoansCard } from "@/features/employee-detail/components/EmployeeLoansCard";
import { EmployeeInvitationCard } from "@/features/employee-detail/components/EmployeeInvitationCard";
import { EmployeeExitDossierBanner } from "@/features/employee-detail/components/EmployeeExitDossierBanner";
import { ContractualChangeDialog } from "@/features/employee-detail/components/ContractualChangeDialog";
import {
  employeePlaceholderFromList,
  type EmployeeDetailLocationState,
} from "@/features/employees/utils/employeePreview";
import { useEmployeeQuery, useUpdateEmployeeCache } from "@/hooks/queries/useEmployeeQuery";
import { queryKeys } from "@/lib/queryKeys";
import { Skeleton } from "@/components/ui/skeleton";
import { FicheIndividuelleButton } from "@/features/employee-detail/components/FicheIndividuelleButton";
import { estRoleRh } from "@/lib/rolesRh";
import { accord, pluriel } from '@/lib/pluriel';

const EmployeeDetailAugmentationsPromotionsTab = lazy(() =>
  import("@/features/employee-detail/components/EmployeeDetailAugmentationsPromotionsTab").then(
    (m) => ({ default: m.EmployeeDetailAugmentationsPromotionsTab }),
  ),
);
const EmployeeDetailCalendarTab = lazy(() =>
  import("@/features/employee-detail/components/EmployeeDetailCalendarTab").then(
    (m) => ({ default: m.EmployeeDetailCalendarTab }),
  ),
);

function TabPanelSkeleton() {
  return (
    <div className="space-y-3 rounded-lg border p-4">
      <Skeleton className="h-6 w-48" />
      <Skeleton className="h-32 w-full" />
    </div>
  );
}

export default function EmployeeDetail() {
  const { employeeId } = useParams<{ employeeId: string }>();
  const { demander, fenetre } = useConfirmation();
  const navigate = useNavigate();
  const location = useLocation();
  const { user } = useAuth();
  const payrollFocus = isPayrollFocusActive(user);
  const previewFromState = (location.state as EmployeeDetailLocationState | null)?.employeePreview;
  const employeePreview =
    previewFromState?.id === employeeId
      ? employeePlaceholderFromList(previewFromState)
      : undefined;

  const employeeQuery = useEmployeeQuery(employeeId, { placeholder: employeePreview });
  const employee = employeeQuery.data ?? null;
  const employeeReady = Boolean(employee && !employeeQuery.isPlaceholderData);
  const updateEmployeeCache = useUpdateEmployeeCache();
  const employeeStatut = employee?.statut;
  const [activeTab, setActiveTab] = useState<string>(() => {
    const params = new URLSearchParams(location.search);
    const tab = normalizeEmployeeDetailTab(
      params.get("tab"),
      payrollFocus ? TAB_SAISIE : "documents",
    );
    return payrollFocus ? coercePayrollFocusEmployeeTab(tab) : tab;
  });
  const [profileEditOpen, setProfileEditOpen] = useState(false);
  const [boethSheetOpen, setBoethSheetOpen] = useState(false);
  const [isDeletingEmployee, setIsDeletingEmployee] = useState(false);

  const basculeSociete = useBasculeDeLaSociete(activeTab === "calendrier");
  // Le mois de paie partagé avec les Plannings, les Primes et la Paie : lu dans
  // l'adresse (?month=AAAA-MM, ou l'ancien ?year=&month=), sinon le dernier mois
  // affiché, sinon le mois de paie (jusqu'au 15, le mois précédent). La fiche
  // s'ouvrait sur le mois civil (séance du 04/12 : décembre au lieu de novembre).
  const { mois: moisDePaie, choisir: choisirMoisDePaie } = useMoisDePaie();
  const {
    selectedDate,
    setSelectedDate,
    plannedCalendar,
    actualHours,
    joursEnConflit,
    isLoading: isCalendarLoading,
    isSaving,
    saveAllCalendarData,
    updateDayData,
    weekTemplate,
    setWeekTemplate,
    applyWeekTemplate,
    selectedDays,
    handleDaySelection,
    bulkUpdateDays,
    isDirty,
    applyWeekTemplateAndSave,
    bulkUpdateDaysAndSave,
    updateSelection,
    isForfaitJour,
    monthCompletionStatus,
    pointe,
    premierJourContrat,
    premierJourJuge,
    premierJourMartine,
    dernierJourContrat,
    copyMonthPlanned,
    apercuCopieDuMois,
    copyPlannedToActualForDay,
    bulkCopyPlannedToActual,
    isCopyingPrevMonth,
    refetch: refetchCalendar,
    loadError: calendarLoadError,
    saveError: calendarSaveError,
    isMonthDataReady,
  } = useCalendar(employeeId, employeeStatut, {
    enabled: activeTab === "calendrier",
    mois: moisDePaie,
    choisirMois: choisirMoisDePaie,
    // Bascule de reprise : avant la première paie Martine, rien n'est compté.
    debutMartine: basculeSociete?.debutMartine ?? null,
    isForfaitJour: employee?.is_forfait_jour,
    dureeHebdomadaire: employee?.duree_hebdomadaire ?? null,
    // Entrée et sortie : avant l'entrée la case est « Hors contrat », après la
    // sortie rien n'est attendu (comme le calendrier de la page Plannings).
    sortie: employee
      ? { hire_date: employee.hire_date, exit_last_working_day: employee.exit_last_working_day ?? null }
      : null,
  });

  const [saisieModalOpen, setSaisieModalOpen] = useState(false);
  const [isLoadingSaisies, setIsLoadingSaisies] = useState(false);
  const [employeeSaisies, setEmployeeSaisies] = useState<any[]>([]);
  const [calendarView, setCalendarView] = useState<'month' | 'year'>('month');

  // L'onglet suit le seul paramètre `tab` : changer de mois (qui réécrit
  // l'adresse) ne ramène pas sur l'onglet de l'adresse.
  const ongletDeLAdresse = new URLSearchParams(location.search).get("tab");
  useEffect(() => {
    const tab = normalizeEmployeeDetailTab(
      ongletDeLAdresse,
      payrollFocus ? TAB_SAISIE : "documents",
    );
    setActiveTab(payrollFocus ? coercePayrollFocusEmployeeTab(tab) : tab);
  }, [employeeId, ongletDeLAdresse, payrollFocus]);
  // L'onglet choisi s'écrit dans l'adresse : un lien vers un autre onglet de
  // la fiche (« Ouvrir le calendrier » depuis les soldes) change bien d'onglet.
  const changerDOnglet = (valeur: string) => {
    setActiveTab(valeur);
    const params = new URLSearchParams(location.search);
    if (params.get("tab") === valeur) return;
    params.set("tab", valeur);
    navigate({ search: `?${params.toString()}` }, { replace: true, state: location.state });
  };

  const { activeCompany } = useCompany();
  const activeCompanyId = activeCompany?.company_id ?? "";
  const showEmployeeCSEBlock =
    !payrollFocus &&
    (user?.role === "rh" || user?.role === "admin" || user?.role === "collaborateur_rh");
  const canEditEmployeePaySettings =
    user?.role === "rh" || user?.role === "admin" || user?.role === "collaborateur_rh";
  const canDeleteReview =
    user?.role === "rh" || user?.role === "admin" || user?.role === "collaborateur_rh";

  const [collectiveAgreementId, setCollectiveAgreementId] = useState<string | null>(null);
  const [isSavingCC, setIsSavingCC] = useState(false);
  const [draftTeamId, setDraftTeamId] = useState<string>("__none__");
  const [savingTeam, setSavingTeam] = useState(false);

  const teamsActiveQuery = useQuery({
    queryKey: ["teams-active"],
    queryFn: () => getTeams(false),
    enabled: Boolean(employeeId && employeeReady && !payrollFocus),
    staleTime: 5 * 60_000,
  });
  const employeeBoethQuery = useQuery({
    queryKey: ["employee-boeth", employeeId],
    queryFn: () => getEmployeeBoeth(employeeId!),
    enabled: Boolean(employeeId && employeeReady && !payrollFocus),
    staleTime: 60_000,
  });
  const activeTeamsSorted = useMemo(
    () =>
      [...(teamsActiveQuery.data?.teams ?? [])].sort((a, b) =>
        a.name.localeCompare(b.name, "fr", { sensitivity: "base" }),
      ),
    [teamsActiveQuery.data?.teams],
  );
  const queryClient = useQueryClient();
  const contractualBaselineSeededRef = useRef(false);
  const contractualInitialWatchRef = useRef<ReturnType<typeof extractWatchedSnapshot> | null>(null);
  const [contractualOpen, setContractualOpen] = useState(false);
  const [contractualDiffs, setContractualDiffs] = useState<ContractualFieldDiff[]>([]);
  const [contractualAvenantType, setContractualAvenantType] = useState("avenant_general");
  const [contractualTemplate, setContractualTemplate] = useState("__martine__");
  const [contractualDateEffet, setContractualDateEffet] = useState("");
  const [contractualMotifExtra, setContractualMotifExtra] = useState("");

  useEffect(() => {
    contractualBaselineSeededRef.current = false;
    contractualInitialWatchRef.current = null;
  }, [employeeId]);

  useEffect(() => {
    if (employee?.team_id) setDraftTeamId(employee.team_id);
    else setDraftTeamId("__none__");
  }, [employee?.team_id]);

  const savedTeamSelectValue = employee?.team_id ? employee.team_id : "__none__";
  const teamAssignmentDirty = draftTeamId !== savedTeamSelectValue;

  useEffect(() => {
    if (!employeeReady || contractualBaselineSeededRef.current) return;
    contractualInitialWatchRef.current = extractWatchedSnapshot(
      employee as unknown as Record<string, unknown>,
    );
    contractualBaselineSeededRef.current = true;
  }, [employee, employeeId, employeeReady]);

  const resetContractualBaselineFromEmployee = useCallback((emp: Employee) => {
    contractualInitialWatchRef.current = extractWatchedSnapshot(
      emp as unknown as Record<string, unknown>,
    );
  }, []);

  const evaluateContractualAfterPersist = useCallback((nextEmployee: Employee) => {
    if (!contractualInitialWatchRef.current) return;
    const cur = extractWatchedSnapshot(nextEmployee as unknown as Record<string, unknown>);
    const diffs = diffWatchedSnapshots(contractualInitialWatchRef.current, cur);
    if (diffs.length === 0) return;
    setContractualDiffs(diffs);
    setContractualAvenantType(resolveAvenantTypeFromDiffs(diffs));
    setContractualTemplate("__martine__");
    setContractualDateEffet("");
    setContractualMotifExtra("");
    setContractualOpen(true);
  }, []);

  const medicalSettingsQuery = useQuery({
    queryKey: queryKeys.medicalSettings(activeCompanyId),
    queryFn: getMedicalSettings,
    enabled: Boolean(activeCompanyId && !payrollFocus),
    staleTime: 5 * 60_000,
  });
  const medicalModuleEnabled = !payrollFocus && medicalSettingsQuery.data?.enabled === true;

  const medicalTabBadgeQuery = useQuery({
    queryKey: employeeId ? medicalEmployeeQueryKey(employeeId) : ["medical-follow-up", "employee", "none"],
    queryFn: () => getObligationsForEmployee(employeeId!),
    enabled: medicalModuleEnabled && !!employeeId && employeeReady,
    staleTime: 60_000,
  });
  const medicalTabHasOverdue = hasMedicalOverdue(medicalTabBadgeQuery.data ?? []);
  const medicalHasAccommodation = hasCurrentWorkplaceAccommodation(
    medicalTabBadgeQuery.data ?? [],
  );

  const annualReviewsTabBadgeQuery = useQuery({
    queryKey: employeeId ? annualReviewsEmployeeQueryKey(employeeId) : ["annual-reviews", "employee", "none"],
    queryFn: async () => {
      const res = await getEmployeeAnnualReviews(employeeId!);
      return res.data ?? [];
    },
    enabled: !!employeeId && employeeReady && !payrollFocus,
    staleTime: 60_000,
  });
  const annualReviewTabHasAlert = hasAnnualReviewTabAlert(annualReviewsTabBadgeQuery.data ?? []);

  const badgeuseWeekRange = useMemo(() => periodRangeLastDays(7), []);
  const badgeuseTabBadgeQuery = useQuery({
    queryKey: [
      "badgeuse",
      "employee-days",
      activeCompanyId,
      employeeId,
      badgeuseWeekRange.from,
      badgeuseWeekRange.to,
      "tab-badge",
    ],
    queryFn: () =>
      getEmployeeDaysSummary(
        employeeId!,
        activeCompanyId,
        badgeuseWeekRange.from,
        badgeuseWeekRange.to
      ),
    enabled: Boolean(employeeId && activeCompanyId && !isForfaitJour && employeeReady && !payrollFocus),
    staleTime: 60_000,
  });
  const badgeuseTabHasAnomaly = (badgeuseTabBadgeQuery.data ?? []).some((d) => d.has_anomalies);

  const refreshEmployeeSnapshot = useCallback(async () => {
    if (!employeeId) return;
    const employeeRes = await apiClient.get<Employee>(`/api/employees/${employeeId}`);
    updateEmployeeCache(employeeId, employeeRes.data);
    evaluateContractualAfterPersist(employeeRes.data);
  }, [employeeId, evaluateContractualAfterPersist, updateEmployeeCache]);

  const companyAgreementsQuery = useQuery({
    queryKey: queryKeys.collectiveAgreements(activeCompanyId),
    queryFn: async () => {
      const res = await collectiveAgreementsApi.getMyCompanyAgreements();
      return res.data ?? [];
    },
    enabled: Boolean(activeCompanyId && employeeReady),
    staleTime: 5 * 60_000,
  });
  const companyAgreementsRaw = companyAgreementsQuery.data ?? [];
  const companyAgreements = useMemo(
    () => sortAffiliatedCompanyAgreements(companyAgreementsRaw),
    [companyAgreementsRaw],
  );

  // D5 : la convention de la fiche est montrée telle quelle, jamais remplacée
  // par la 1re de la société ; l'en-tête avertit si elle n'en fait pas partie.
  useEffect(() => {
    if (employee?.collective_agreement_id === undefined) return;
    setCollectiveAgreementId(employee.collective_agreement_id ?? null);
  }, [employee?.collective_agreement_id]);

  const handleSaveCollectiveAgreement = async () => {
    if (!employeeId) return;
    setIsSavingCC(true);
    try {
      const updated = await updateEmployee(employeeId, {
        collective_agreement_id: collectiveAgreementId,
      });
      toast({ title: "Enregistré", description: "Convention collective mise à jour." });
      updateEmployeeCache(employeeId, updated);
      evaluateContractualAfterPersist(updated);
    } catch (err: unknown) {
      const msg = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail ?? "Erreur";
      toast({ title: "Erreur", description: msg, variant: "destructive" });
    } finally {
      setIsSavingCC(false);
    }
  };

  // Un lien peut ouvrir le calendrier sur un mois précis (?month=2026-10, ou
  // l'ancien ?year=2026&month=10) : `useMoisDePaie` le lit.
  useEffect(() => {
    // La revue pré-paie ouvre la fiche à compléter (?modifier=fiche).
    if (ouvreLaModification(location.search)) setProfileEditOpen(true);
    // Une seule fois, à l'arrivée sur la fiche.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [employeeId]);

  const fetchSaisies = useCallback(async () => {
    if (!employeeId) return;
    const { year, month } = selectedDate;
    setIsLoadingSaisies(true);
    try {
      const res = await saisiesApi.getEmployeeMonthlyInputs(employeeId, year, month);
      setEmployeeSaisies(res.data || []);
    } catch (err) {
      log.error("❌ Erreur lors du chargement des saisies :", err);
    } finally {
      setIsLoadingSaisies(false);
    }
  }, [employeeId, selectedDate.year, selectedDate.month]);

  const handleDeleteSaisie = async (id: string) => {
    const confirme = await demander({
      titre: 'Supprimer cette saisie ?',
      description: 'Elle est retirée des variables du mois.',
      confirmer: 'Supprimer',
      destructif: true,
    });
    if (!confirme) return;
    try {
      await saisiesApi.deleteEmployeeMonthlyInput(employeeId!, id);
      toast({ title: "Supprimée", description: "La saisie a été supprimée." });
      fetchSaisies();
      void invaliderApresSaisie(queryClient, activeCompanyId || undefined);
    } catch {
      toast({ title: "Erreur", description: "Impossible de supprimer la saisie.", variant: "destructive" });
    }
  };

  useEffect(() => {
    if (!employeeId || activeTab !== "saisie") return;
    fetchSaisies();
  }, [fetchSaisies, employeeId, activeTab]);

  const credentialsPdfQuery = useQuery({
    queryKey: ["employee", employeeId, "credentials-pdf"],
    queryFn: async () => {
      const res = await apiClient.get<{
        url?: string | null;
        preview_url?: string | null;
      }>(`/api/employees/${employeeId}/credentials-pdf`);
      return {
        downloadUrl: res.data.url ?? null,
        previewUrl: res.data.preview_url ?? res.data.url ?? null,
      };
    },
    enabled: Boolean(employeeId && !payrollFocus),
    retry: false,
    staleTime: 5 * 60_000,
  });
  const credentialsPdfUrl = credentialsPdfQuery.data?.downloadUrl ?? null;
  const credentialsPdfPreviewUrl = credentialsPdfQuery.data?.previewUrl ?? null;

  const handleDeleteEmployee = async () => {
    if (!employeeId) return;
    setIsDeletingEmployee(true);
    try {
      await deleteEmployee(employeeId);
      toast({
        title: "Collaborateur supprimé",
        description: "Le collaborateur et toutes ses données associées ont été supprimés.",
      });
      navigate("/employees");
    } catch (error: unknown) {
      if (import.meta.env.DEV) {
        log.error("Erreur lors de la suppression du collaborateur", error);
      }
      const status =
        error && typeof error === "object" && "response" in error
          ? (error as { response?: { status?: number; data?: { detail?: string } } }).response
              ?.status
          : undefined;
      const serverDetail =
        error && typeof error === "object" && "response" in error
          ? (error as { response?: { data?: { detail?: string } } }).response?.data?.detail
          : undefined;
      const description =
        typeof serverDetail === "string" && serverDetail && !serverDetail.includes("{")
          ? serverDetail
          : status === 409
            ? "Des données liées empêchent encore la suppression. Contactez le support si le problème persiste."
            : status === 404
              ? "Collaborateur introuvable."
              : status === 403
                ? "Vous n'avez pas les droits pour supprimer ce collaborateur."
                : "La suppression a échoué. Réessayez ou contactez le support.";
      toast({
        title: "Erreur de suppression",
        description,
        variant: "destructive",
      });
    } finally {
      setIsDeletingEmployee(false);
    }
  };

  const handleSaveTeamAssignment = async () => {
    if (!employeeId) return;
    setSavingTeam(true);
    try {
      const nextId = draftTeamId === "__none__" ? null : draftTeamId;
      await assignEmployeeTeam(employeeId, nextId);
      if (employee) {
        updateEmployeeCache(employeeId, { ...employee, team_id: nextId });
      }
      const employeeRes = await apiClient.get<Employee>(`/api/employees/${employeeId}`);
      updateEmployeeCache(employeeId, employeeRes.data);
      void queryClient.invalidateQueries({ queryKey: queryKeys.employee(activeCompanyId, employeeId) });
      toast({ title: "Équipe mise à jour" });
    } catch (error: unknown) {
      const err = error as { response?: { data?: { detail?: string } } };
      toast({
        title: "Erreur",
        description: err.response?.data?.detail || "Impossible de mettre à jour l'équipe.",
        variant: "destructive",
      });
    } finally {
      setSavingTeam(false);
    }
  };

  const handleSaveSaisie = async (data: any[]) => {
    try {
      const reponse = await saisiesApi.createMonthlyInputs(data);
      const aRecalculer = messageBulletinsARecalculer(
        reponse.data?.bulletins_a_recalculer,
        () => `${employee?.first_name ?? ""} ${employee?.last_name ?? ""}`.trim() || "ce salarié",
      );
      toast({
        title: "Succès",
        description: [
          `${pluriel(data.length, 'saisie')} ${accord(data.length, 'enregistrée')} avec succès.`,
          aRecalculer,
        ].filter(Boolean).join(' '),
        action: actionRecalculerMaintenant(reponse.data?.bulletins_a_recalculer, navigate),
      });
      fetchSaisies();
      void invaliderApresSaisie(queryClient, activeCompanyId || undefined);
    } catch {
      toast({ title: "Erreur", description: "Échec de l'enregistrement.", variant: "destructive" });
    }
  };

  const isInitialLoad =
    Boolean(employeeId) && !employee && !employeeQuery.isError;

  const employeeDisplayName = employee
    ? `${employee.first_name ?? ""} ${employee.last_name ?? ""}`.trim()
    : "";
  const profileIncomplete = employee ? isProfileIncomplete(employee) : false;

  const handleProfileEditSuccess = useCallback(
    (updated: Employee) => {
      if (!employeeId) return;
      updateEmployeeCache(employeeId, updated);
      evaluateContractualAfterPersist(updated);
      if (updated.team_id) setDraftTeamId(updated.team_id);
      else setDraftTeamId("__none__");
      if (updated.collective_agreement_id !== undefined) {
        setCollectiveAgreementId(updated.collective_agreement_id || null);
      }
    },
    [employeeId, updateEmployeeCache, evaluateContractualAfterPersist],
  );

  if (isInitialLoad) {
    return <Chargement variant="fullPage" label="Chargement du collaborateur…" />;
  }
  if (employeeQuery.isError && !employee) {
    return (
      <div className="space-y-6">
        <Link to="/employees" className="flex items-center text-sm text-muted-foreground hover:text-foreground">
          <ArrowLeft className="mr-2 h-4 w-4" /> Retour à la liste des collaborateurs
        </Link>
        <p className="text-center text-muted-foreground">Employé non trouvé.</p>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {fenetre}
      <Link to="/employees" className="flex items-center text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="mr-2 h-4 w-4" /> Retour à la liste des collaborateurs
      </Link>

      <EmployeeDetailHeaderCard
        employee={employee}
        hasWorkplaceAccommodation={medicalHasAccommodation}
        credentialsPdfUrl={credentialsPdfUrl}
        credentialsPdfPreviewUrl={credentialsPdfPreviewUrl}
        onDelete={handleDeleteEmployee}
        isDeleting={isDeletingEmployee}
        onEditProfile={() => setProfileEditOpen(true)}
        activeTeams={activeTeamsSorted}
        teamsLoading={teamsActiveQuery.isLoading}
        draftTeamId={draftTeamId}
        onDraftTeamIdChange={setDraftTeamId}
        savedTeamSelectValue={savedTeamSelectValue}
        teamAssignmentDirty={teamAssignmentDirty}
        savingTeam={savingTeam}
        onSaveTeam={handleSaveTeamAssignment}
        onCancelTeam={() => setDraftTeamId(savedTeamSelectValue)}
        companyAgreements={companyAgreements}
        collectiveAgreementId={collectiveAgreementId}
        onCollectiveAgreementIdChange={setCollectiveAgreementId}
        isSavingCC={isSavingCC}
        onSaveCollectiveAgreement={handleSaveCollectiveAgreement}
        companyHasCollectiveAgreements={companyAgreements.length > 0}
        boethProfile={employeeBoethQuery.data ?? null}
        canEditBoeth={canEditEmployeePaySettings}
        onOpenBoethSheet={() => setBoethSheetOpen(true)}
        payrollFocus={payrollFocus}
        actionsSupplementaires={
          employeeId && estRoleRh(user?.role) ? <FicheIndividuelleButton employeeId={employeeId} /> : null
        }
      />

      {!payrollFocus && employee.employment_status === 'en_sortie' ? (
        <EmployeePendingExitBanner
          employeeId={employeeId!}
          exitId={employee.current_exit_id}
          fullName={`${employee.first_name} ${employee.last_name}`.trim()}
        />
      ) : null}

      {employeeId &&
      (['parti', 'sorti', 'inactif'].includes(employee.employment_status ?? '') ||
        (payrollFocus && employee.employment_status === 'en_sortie')) ? (
        <EmployeeExitDossierBanner employeeId={employeeId} />
      ) : null}

      {!payrollFocus && employeeId && employee && (employeeBoethQuery.data || canEditEmployeePaySettings) ? (
        <EmployeeBoethCard
          employeeId={employeeId}
          profile={employeeBoethQuery.data ?? null}
          canEdit={canEditEmployeePaySettings}
          sheetOpen={boethSheetOpen}
          onSheetOpenChange={setBoethSheetOpen}
        />
      ) : null}

      {!payrollFocus && employeeId && employee && (
        <EmployeeInvitationCard
          employeeId={employeeId}
          email={employee.email}
          employmentStatus={employee.employment_status}
        />
      )}

      {!payrollFocus && employeeId && employee && (
        <EmployeeDetailTrialPeriodCard
          employee={employee}
          onEmployeeUpdated={(updated) => updateEmployeeCache(employeeId, updated)}
        />
      )}

      {employeeId && employee && (
        <EmployeeContractPeriodsCard
          employee={employee}
          onEmployeeUpdated={(updated) => updateEmployeeCache(employeeId, updated)}
          onCorriger={() => setProfileEditOpen(true)}
        />
      )}

      {employeeId && employee && (
        <EmployeeProfileEditDialog
          open={profileEditOpen}
          onOpenChange={setProfileEditOpen}
          employeeId={employeeId}
          employee={employee}
          variant={profileIncomplete ? 'onboarding' : 'edit'}
          payrollFocus={payrollFocus}
          onSuccess={handleProfileEditSuccess}
        />
      )}

      {/* Aussi en mode paie : une fiche créée sans NIR ni RIB bloque la paie.
          Jamais pour un départ : on ne « finalise pas l'intégration » d'un
          salarié parti, et la paie ne bloque pas sa fiche. */}
      {employeeId &&
        employee &&
        !['en_sortie', 'parti', 'sorti', 'inactif'].includes(employee.employment_status ?? '') && (
        <EmployeeOnboardingCompletion
          employeeId={employeeId}
          employee={employee}
          onOpenEdit={() => setProfileEditOpen(true)}
        />
      )}

      {/* Choix de la société hors cadre légal : note jaune permanente, rien au bulletin. */}
      {employeeId && employee && (
        <ChoixDeLaSocieteNote
          employeeId={employeeId}
          employee={employee}
          canEdit={canEditEmployeePaySettings}
          auteur={`${user?.first_name ?? ''} ${user?.last_name ?? ''}`.trim()}
          onEmployeeUpdated={(updated) => updateEmployeeCache(employeeId, updated)}
        />
      )}

      {/* Prévoyance que la loi impose : sans elle, le bulletin le signale. */}
      {employeeId && employee && (
        <EmployeeAlertesPaieBanner employee={employee} onOpenEdit={() => setProfileEditOpen(true)} />
      )}

      {/* Un cadre avec un code d'employé ou « 9999 » : signalé, jamais bloqué. */}
      {employeeId && employee && (
        <AlertePcsCadre
          statut={employee.statut}
          classification={employee.classification_conventionnelle}
          onOpenEdit={() => setProfileEditOpen(true)}
        />
      )}

      {employeeId && showEmployeeCSEBlock && (
        <EmployeeCSEBlock
          employeeId={employeeId}
          collegeElectoral={employee?.college_electoral}
          statutCse={employee?.statut_cse}
          heuresDelegationMensuelles={employee?.heures_delegation_mensuelles}
        />
      )}

      <Tabs value={activeTab} onValueChange={changerDOnglet} defaultValue={payrollFocus ? TAB_SAISIE : "documents"} className="w-full">
        <TabsList className="flex h-auto w-full gap-0.5 p-1 max-lg:justify-start max-lg:overflow-x-auto">
          <TabsTrigger value="documents" className="min-w-0 flex-1 px-2 py-1.5 text-[13px] max-lg:flex-none max-lg:shrink-0">
            <FileText className="mr-1.5 h-4 w-4 shrink-0" />
            Documents
          </TabsTrigger>
          {!payrollFocus && (
            <TabsTrigger
              value={TAB_AUGMENTATIONS_PROMOTIONS}
              className="min-w-0 flex-[1.15] px-2 py-1.5 text-[13px] leading-snug max-lg:flex-none max-lg:shrink-0"
              title="Augmentations et Promotions"
            >
              <TrendingUp className="mr-1.5 h-4 w-4 shrink-0" aria-hidden />
              <span className="truncate">Augmentations et Promotions</span>
            </TabsTrigger>
          )}
          <TabsTrigger value="saisie" className="min-w-0 flex-1 px-2 py-1.5 text-[13px] max-lg:flex-none max-lg:shrink-0">
            <ClipboardEdit className="mr-1.5 h-4 w-4 shrink-0" />
            <span className="truncate">Primes et autres</span>
          </TabsTrigger>
          {!payrollFocus && (
            <TabsTrigger value="entretiens" className="relative min-w-0 flex-1 gap-1.5 px-2 py-1.5 text-[13px] max-lg:flex-none max-lg:shrink-0">
              <MessageSquare className="h-4 w-4 shrink-0" aria-hidden />
              Entretiens
              {annualReviewTabHasAlert && (
                <span className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-amber-500" aria-label="Entretien à traiter" />
              )}
            </TabsTrigger>
          )}
          {medicalModuleEnabled && (
            <TabsTrigger value="suivi_medical" className="relative min-w-0 flex-1 gap-1.5 px-2 py-1.5 text-[13px] max-lg:flex-none max-lg:shrink-0">
              <Stethoscope className="h-4 w-4 shrink-0" aria-hidden />
              <span className="truncate">Suivi médical</span>
              {medicalTabHasOverdue && (
                <span className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-destructive" aria-label="Visite en retard" />
              )}
            </TabsTrigger>
          )}
          <TabsTrigger value="calendrier" className="min-w-0 flex-1 px-2 py-1.5 text-[13px] max-lg:flex-none max-lg:shrink-0">
            <CalendarIcon className="mr-1.5 h-4 w-4 shrink-0" />
            Calendrier
          </TabsTrigger>
          {!payrollFocus && (
            <TabsTrigger value="badgeuse" className="relative min-w-0 flex-1 px-2 py-1.5 text-[13px] max-lg:flex-none max-lg:shrink-0">
              <ScanLine className="mr-1.5 h-4 w-4 shrink-0" />
              Badgeuse
              {badgeuseTabHasAnomaly && (
                <span className="absolute -top-0.5 -right-0.5 h-2 w-2 rounded-full bg-destructive" aria-label="Anomalie de pointage sur les 7 derniers jours" />
              )}
            </TabsTrigger>
          )}
          <TabsTrigger value={TAB_SOLDE_CONGES} className="min-w-0 flex-1 px-2 py-1.5 text-[13px] max-lg:flex-none max-lg:shrink-0">
            <Palmtree className="mr-1.5 h-4 w-4 shrink-0" />
            <span className="truncate">Soldes congés</span>
          </TabsTrigger>
        </TabsList>

        <TabsContent value="documents" className="mt-4 space-y-4">
          {employeeId && employee ? (
            <EmployeeDetailDocumentsTab
              employeeId={employeeId}
              employee={employee}
              bulletinsSeulement={payrollFocus}
            />
          ) : (
            <TabPanelSkeleton />
          )}
        </TabsContent>

        {!payrollFocus && (
        <TabsContent value={TAB_AUGMENTATIONS_PROMOTIONS} className="mt-4">
          <Suspense fallback={<TabPanelSkeleton />}>
            <EmployeeDetailAugmentationsPromotionsTab
              employeeId={employeeId!}
              employee={employee}
              activeCompanyId={activeCompanyId}
              onEmployeeUpdated={(emp) => {
                updateEmployeeCache(employeeId!, emp);
                evaluateContractualAfterPersist(emp);
              }}
            />
          </Suspense>
        </TabsContent>
        )}

        <TabsContent value="saisie" className="mt-4 space-y-4">
          {employeeId && employee ? (
            <>
              <EmployeeTimeTrackingCard
                employeeId={employeeId}
                employee={employee}
                canEdit={canEditEmployeePaySettings}
                onEmployeeUpdated={(updated) => updateEmployeeCache(employeeId, updated)}
              />
              {/* Le forfait jours n'a pas d'heures sup : le choix n'aurait aucun effet. */}
              {!employee.is_forfait_jour && (
                <EmployeeRegleHeuresSupCard
                  employeeId={employeeId}
                  canEdit={canEditEmployeePaySettings}
                />
              )}
              <EmployeePasSettingsCard
                employeeId={employeeId}
                employee={employee}
                canEdit={canEditEmployeePaySettings}
                onEmployeeUpdated={(updated) => updateEmployeeCache(employeeId, updated)}
              />
              {!payrollFocus && (
              <WorkMedalEmployeeSection
                employeeId={employeeId}
                priorServiceMonths={employee.prior_service_months}
                canEdit={user?.role === "admin" || user?.role === "rh"}
                onPriorServiceChange={async (months) => {
                  try {
                    const updated = await updateEmployee(employeeId, {
                      prior_service_months: months,
                    });
                    updateEmployeeCache(employeeId, updated);
                    toast({ title: "Ancienneté antérieure enregistrée" });
                  } catch {
                    toast({
                      title: "Erreur",
                      description: "Impossible d'enregistrer l'ancienneté antérieure.",
                      variant: "destructive",
                    });
                  }
                }}
              />
              )}
              <EmployeeLoansCard
                employeeId={employeeId}
                employeeName={`${employee.first_name ?? ""} ${employee.last_name ?? ""}`.trim()}
                canEdit={canEditEmployeePaySettings}
              />
            </>
          ) : null}
          <EmployeeDetailSaisiesTab
            selectedDate={selectedDate}
            isLoadingSaisies={isLoadingSaisies}
            employeeSaisies={employeeSaisies}
            onAddSaisie={() => setSaisieModalOpen(true)}
            onDeleteSaisie={handleDeleteSaisie}
          />
        </TabsContent>

        {!payrollFocus && (
        <TabsContent value="entretiens" className="mt-4">
          {employeeId && employee && (
            <EmployeeDetailAnnualReviewsTab
              employeeId={employeeId}
              employeeName={employeeDisplayName}
              canDeleteReview={canDeleteReview}
              onEmployeeRefresh={refreshEmployeeSnapshot}
            />
          )}
        </TabsContent>
        )}

        {medicalModuleEnabled && employeeId && employee && (
          <TabsContent value="suivi_medical" className="mt-4">
            <EmployeeDetailMedicalTab
              employeeId={employeeId}
              employeeName={employeeDisplayName}
            />
          </TabsContent>
        )}

        <TabsContent value="calendrier" className="mt-4">
          <Suspense fallback={<TabPanelSkeleton />}>
            <EmployeeDetailCalendarTab
              employee={employee}
              employeeId={employeeId!}
              activeCompanyId={activeCompanyId}
              isForfaitJour={isForfaitJour}
              calendarView={calendarView}
              setCalendarView={setCalendarView}
              selectedDate={selectedDate}
              setSelectedDate={setSelectedDate}
              plannedCalendar={plannedCalendar}
              actualHours={actualHours}
              joursEnConflit={joursEnConflit}
              isCalendarLoading={isCalendarLoading}
              isMonthDataReady={isMonthDataReady}
              isSaving={isSaving}
              saveAllCalendarData={saveAllCalendarData}
              calendarLoadError={calendarLoadError}
              calendarSaveError={calendarSaveError}
              updateDayData={updateDayData}
              weekTemplate={weekTemplate}
              setWeekTemplate={setWeekTemplate}
              applyWeekTemplate={applyWeekTemplate}
              applyWeekTemplateAndSave={applyWeekTemplateAndSave}
              selectedDays={selectedDays}
              handleDaySelection={handleDaySelection}
              bulkUpdateDays={bulkUpdateDays}
              bulkUpdateDaysAndSave={bulkUpdateDaysAndSave}
              updateSelection={updateSelection}
              isDirty={isDirty}
              monthCompletionStatus={monthCompletionStatus}
              pointe={pointe}
              premierJourContrat={premierJourContrat}
              premierJourJuge={premierJourJuge}
              phraseBascule={premierJourMartine != null ? basculeSociete?.phrase ?? null : null}
              dernierJourContrat={dernierJourContrat}
              copyMonthPlanned={copyMonthPlanned}
              apercuCopieDuMois={apercuCopieDuMois}
              copyPlannedToActualForDay={copyPlannedToActualForDay}
              bulkCopyPlannedToActual={bulkCopyPlannedToActual}
              isCopyingPrevMonth={isCopyingPrevMonth}
              reloadCalendar={refetchCalendar}
            />
          </Suspense>
        </TabsContent>

        {!payrollFocus && (
        <TabsContent value="badgeuse" className="mt-4">
          {employeeId && activeCompanyId && employee && (
            <EmployeeDetailBadgeuseSection
              employeeId={employeeId}
              companyId={activeCompanyId}
              employeeName={employeeDisplayName}
              isForfaitJour={isForfaitJour}
              isTabActive={activeTab === "badgeuse"}
            />
          )}
        </TabsContent>
        )}

        <TabsContent value={TAB_SOLDE_CONGES} className="mt-4">
          {employeeId && employee ? (
            <EmployeeDetailLeaveBalancesTab
              employeeId={employeeId}
              hireDate={employee.hire_date}
            />
          ) : (
            <TabPanelSkeleton />
          )}
        </TabsContent>
      </Tabs>

      <ContractualChangeDialog
        open={contractualOpen}
        onOpenChange={setContractualOpen}
        employeeId={employeeId!}
        employee={employee}
        diffs={contractualDiffs}
        avenantType={contractualAvenantType}
        onAvenantTypeChange={setContractualAvenantType}
        template={contractualTemplate}
        onTemplateChange={setContractualTemplate}
        dateEffet={contractualDateEffet}
        onDateEffetChange={setContractualDateEffet}
        motifExtra={contractualMotifExtra}
        onMotifExtraChange={setContractualMotifExtra}
        onIgnore={() => {
          setContractualOpen(false);
          resetContractualBaselineFromEmployee(employee);
        }}
        onSuccess={(emp) => {
          updateEmployeeCache(employeeId!, emp);
          resetContractualBaselineFromEmployee(emp);
        }}
      />

      <SaisieModal
        isOpen={saisieModalOpen}
        onClose={() => setSaisieModalOpen(false)}
        onSave={handleSaveSaisie}
        employees={employee ? [employee] : []}
        employeeScopeId={employee?.id}
      />
    </div>
  );
}
