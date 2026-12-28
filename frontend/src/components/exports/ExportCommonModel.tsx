// src/components/exports/ExportCommonModel.tsx
// Modèle commun d'export - ÉTAPE 1 : Structure et UX uniquement

import { periodeEnClair } from '@/features/payroll/utils/payrollMonth';
import { useState, useEffect, useMemo, useCallback } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { getEmptyExportAlertMessage, isEmptyDataMessage } from "@/lib/exportEmptyState";
import { lignesTotauxDeControle, montantDeLApercu } from "@/components/exports/totauxApercu";
import {
  EXPORTS_REFETCH_INTERVAL_MS,
  refreshExportsPageQueries,
} from "@/lib/exportsQuery";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { Badge } from "@/components/ui/badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Separator } from "@/components/ui/separator";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { 
  Settings, 
  Eye, 
  Download, 
  AlertTriangle, 
  CheckCircle2, 
  Calendar,
  Building,
  Users as UsersIcon,
  FileSpreadsheet,
  Info,
} from "lucide-react";
import { Link } from "react-router-dom";
import { useCompany } from "@/contexts/CompanyContext";
import {
  formatParDefaut,
  formatsProposes,
  libelleDuTelechargement,
  proposeLePerimetre,
  type ExportFileFormat,
} from "@/components/exports/exportFileFormats";
import { anneesProposees, optionsDeMois, periodeParDefaut } from "@/components/exports/periodesExport";
import { moisDePaieRetenu } from "@/features/payroll/utils/moisDePaie";
import { regroupementsProposes, type OdRegroupement } from "@/components/exports/odRegroupements";
import { getAccountingMappings, previewExport, generateExport, ExportPreviewResponse, ExportGenerateResponse, ExportType } from "@/api/exports";
import { fetchEmployeesSummary } from "@/api/employees";
import { nomAffiche } from '@/lib/employeeName';

export type ExportStep = "parametrage" | "previsualisation" | "generation";
export type { ExportFileFormat };
export type NotesFraisCabinetFormat = "generique" | "quadra" | "sage";
export type BankFileFormat = "sepa" | "csv";
export type AcompteMode = "a_verser" | "verses";

const OD_EXPORT_TYPES = new Set<ExportType>([
  "od_salaires",
  "od_charges_sociales",
  "od_pas",
  "od_globale",
]);

const EXPORT_TYPE_MAP: Record<string, ExportType> = {
  journal_paie: "journal_paie",
  od_salaires: "od_salaires",
  od_charges_sociales: "od_charges_sociales",
  od_pas: "od_pas",
  od_globale: "od_globale",
  export_cabinet_generique: "export_cabinet_generique",
  export_cabinet_quadra: "export_cabinet_quadra",
  export_cabinet_sage: "export_cabinet_sage",
  dsn_mensuelle: "dsn_mensuelle",
  virement_salaires: "virement_salaires",
  "virement-salaires": "virement_salaires",
  virement_acomptes: "virement_acomptes",
  "virement-acomptes": "virement_acomptes",
  charges_sociales: "charges_sociales",
  "charges-sociales": "charges_sociales",
  conges_absences: "conges_absences",
  "conges-absences": "conges_absences",
  provision_cp: "provision_cp",
  "provision-cp": "provision_cp",
  "Provision congés payés": "provision_cp",
  notes_frais: "notes_frais",
  "notes-frais": "notes_frais",
  acomptes: "acomptes",
  saisies: "saisies",
  fec: "fec",
  prets_employeur: "prets_employeur",
  "prets-employeur": "prets_employeur",
  paiement_organismes: "paiement_organismes",
  "paiement-organismes": "paiement_organismes",
  attestations_annexes: "attestations_annexes",
  "attestations-annexes": "attestations_annexes",
  "Acomptes & avances": "acomptes",
  "Journal de paie": "journal_paie",
  "Charges sociales par caisse": "charges_sociales",
  "Congés payés / Absences": "conges_absences",
  "Notes de frais": "notes_frais",
  "DSN mensuelle": "dsn_mensuelle",
  "Virement salaires": "virement_salaires",
  "Virement acomptes": "virement_acomptes",
  "Récapitulatif des montants": "recapitulatif_montants",
  "recapitulatif-montants": "recapitulatif_montants",
};

function resolveApiExportType(exportType: string): ExportType {
  return EXPORT_TYPE_MAP[exportType] || (exportType as ExportType);
}

function formatEuro(amount: number): string {
  return amount.toLocaleString("fr-FR", { style: "currency", currency: "EUR" });
}

function defaultExportFormat(exportType: string): ExportFileFormat {
  return formatParDefaut(resolveApiExportType(exportType));
}

// Mapping des IDs techniques vers les noms lisibles
const exportTypeLabels: Record<string, string> = {
  // Paie & Comptabilité
  journal_paie: "Journal de paie",
  od_salaires: "OD Salaires",
  od_charges_sociales: "OD Charges sociales",
  od_pas: "OD PAS",
  od_globale: "OD Globale de paie",
  export_cabinet_generique: "Export format comptable générique",
  export_cabinet_quadra: "Export format Quadra",
  export_cabinet_sage: "Export format Sage",
  acomptes: "Acomptes & avances",
  fec: "FEC",
  saisies: "Saisies sur salaire",
  prets_employeur: "Prêts employeur",
  // Déclarations
  dsn_mensuelle: "DSN mensuelle",
  "attestations-annexes": "Récapitulatif des salaires du mois",
  // Paiements
  "virement-salaires": "Virement salaires",
  "virement-acomptes": "Virement acomptes",
  "recapitulatif-montants": "Récapitulatif des montants",
  virement_salaires: "Virement salaires",
  virement_acomptes: "Virement acomptes",
  recapitulatif_montants: "Récapitulatif des montants",
  "paiement-organismes": "Paiement organismes",
  // Exports RH
  "charges-sociales": "Charges sociales par caisse",
  "conges-absences": "Congés payés / Absences",
  "notes-frais": "Notes de frais",
  "provision-cp": "Provision congés payés",
  charges_sociales: "Charges sociales par caisse",
  conges_absences: "Congés payés / Absences",
  notes_frais: "Notes de frais",
};

type DsnType = "dsn_mensuelle_normale" | "dsn_neant";

interface ExportCommonModelProps {
  exportType: string;
  exportDescription: string;
  onClose?: () => void;
  onViewHistory?: () => void;
}

export function ExportCommonModel({
  exportType,
  exportDescription,
  onClose,
  onViewHistory,
}: ExportCommonModelProps) {
  const displayName = exportTypeLabels[exportType] || exportType;
  const { activeCompany } = useCompany();
  const queryClient = useQueryClient();
  const apiExportType = useMemo(() => resolveApiExportType(exportType), [exportType]);
  const formatsDuFichier = formatsProposes(apiExportType);
  const avecPerimetre = proposeLePerimetre(apiExportType);
  const [currentStep, setCurrentStep] = useState<ExportStep>("parametrage");
  const [isLoading, setIsLoading] = useState(false);
  const [previewData, setPreviewData] = useState<ExportPreviewResponse | null>(null);
  const [generateResponse, setGenerateResponse] = useState<ExportGenerateResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [exportFormat, setExportFormat] = useState<ExportFileFormat>(() =>
    defaultExportFormat(exportType),
  );
  const [cabinetFormat, setCabinetFormat] = useState<NotesFraisCabinetFormat>("generique");
  
  // État pour le paramétrage
  const [selectedPeriod, setSelectedPeriod] = useState<string>("");
  // null : les mois récents ; sinon une année plus ancienne choisie à part.
  const [anneePeriode, setAnneePeriode] = useState<number | null>(null);
  const [selectedCompany] = useState<string>(activeCompany?.company_id || "");
  const [selectedScope, setSelectedScope] = useState<"all" | "selection">("all");
  const [selectedEmployeeIds, setSelectedEmployeeIds] = useState<string[]>([]);
  const [odRegroupement, setOdRegroupement] = useState<OdRegroupement>("global");
  const [bankFileFormat, setBankFileFormat] = useState<BankFileFormat>("sepa");
  // Tableau des charges : détail par organisme (modèle de la gestionnaire de paie, comme
  // Quadra) ou modèle de l'expert-comptable (Silae, T1).
  const [modeleTableau, setModeleTableau] = useState<"quadra" | "expert_comptable">("quadra");
  
  // Paramètres spécifiques aux paiements
  const [executionDate, setExecutionDate] = useState<string>("");
  const [paymentLabel, setPaymentLabel] = useState<string>("");
  const [excludedEmployees, setExcludedEmployees] = useState<string[]>([]);
  const [dsnType, setDsnType] = useState<DsnType>("dsn_mensuelle_normale");
  const [acceptWarnings, setAcceptWarnings] = useState(false);
  // Fichier d'essai (S10.G00.00.005 = 01) : déposé en mode test, il ne vaut
  // pas déclaration et passe le verrou du dépôt réel.
  const [fichierEssai, setFichierEssai] = useState(false);
  // Société de test : le serveur ne produit que des fichiers d'essai.
  const societeDeTest = Boolean(activeCompany?.societe_de_test);
  const essaiRetenu = fichierEssai || societeDeTest;

  // Paramètres spécifiques au virement des acomptes
  const [acompteMode, setAcompteMode] = useState<AcompteMode>("a_verser");
  const [acompteLimiterAuMois, setAcompteLimiterAuMois] = useState(false);
  const [acompteDateDebut, setAcompteDateDebut] = useState("");
  const [acompteDateFin, setAcompteDateFin] = useState("");

  const { data: employeesSummary = [] } = useQuery({
    queryKey: ["employees-summary-payroll", activeCompany?.company_id],
    queryFn: () => fetchEmployeesSummary("payroll"),
    enabled: Boolean(activeCompany?.company_id),
  });

  // Seuls les regroupements qui changent l'OD sont proposés.
  const { data: mappingsComptables } = useQuery({
    queryKey: ["accounting-mappings", selectedCompany],
    queryFn: () => getAccountingMappings(selectedCompany),
    enabled: OD_EXPORT_TYPES.has(apiExportType) && Boolean(selectedCompany),
  });
  const regroupements = regroupementsProposes(mappingsComptables?.mappings);
  const regroupementRetenu: OdRegroupement = regroupements.some((r) => r.value === odRegroupement)
    ? odRegroupement
    : "global";

  const resolvedEmployeeIds = useMemo(() => {
    if (selectedScope === "all") return undefined;
    return selectedEmployeeIds.length > 0 ? selectedEmployeeIds : undefined;
  }, [selectedScope, selectedEmployeeIds]);

  const buildExportFilters = () => {
    const filters: Record<string, unknown> = { include_consolidated: true };
    if (apiExportType === "notes_frais") {
      filters.cabinet_format = cabinetFormat;
    }
    if (OD_EXPORT_TYPES.has(apiExportType)) {
      filters.regroupement = regroupementRetenu;
    }
    if (apiExportType === "virement_salaires") {
      filters.bank_format = bankFileFormat;
    }
    if (apiExportType === "virement_acomptes") {
      filters.bank_format = bankFileFormat;
      filters.mode = acompteMode;
      if (acompteMode === "a_verser") {
        filters.limiter_au_mois = acompteLimiterAuMois;
      } else {
        if (acompteDateDebut) filters.date_debut = acompteDateDebut;
        if (acompteDateFin) filters.date_fin = acompteDateFin;
      }
    }
    if (apiExportType === "charges_sociales") {
      filters.modele_tableau = modeleTableau;
    }
    if (apiExportType === "dsn_mensuelle") {
      filters.dsn_type = dsnType;
      if (acceptWarnings) {
        filters.accept_warnings = true;
      }
      if (essaiRetenu) {
        filters.essai = true;
      }
    }
    return filters;
  };

  // Mois récents, ou les douze mois d'une année plus ancienne.
  const monthOptions = optionsDeMois(new Date(), anneePeriode);
  const anneesDisponibles = anneesProposees(new Date());

  const emptyExportMessage = useMemo(() => {
    if (!previewData) return null;
    return getEmptyExportAlertMessage(previewData, apiExportType, selectedPeriod);
  }, [previewData, apiExportType, selectedPeriod]);

  // Le montant propre à l'export (écritures, net, montant à virer…) et ses
  // totaux de contrôle ; la coche verte seulement sans anomalie bloquante.
  const montantApercu = previewData ? montantDeLApercu(apiExportType, previewData.totals) : null;
  const lignesDeControle = previewData ? lignesTotauxDeControle(apiExportType, previewData.totals) : [];
  const apercuSansBlocage = !previewData?.anomalies.some((a) => a.severity === "blocking");

  const blockingAnomalies = useMemo(() => {
    if (!previewData) return [];
    return previewData.anomalies.filter(
      (a) =>
        a.severity === "blocking" &&
        a.code !== "dsn_non_deposable" &&
        !isEmptyDataMessage(a.message),
    );
  }, [previewData]);
  // DSN pas encore déposable depuis Martine : voulu, dit à part (Lyon, 17/11 :
  // sous « Anomalies bloquantes », on demandait « pourquoi bloquant ? »).
  const dsnNonDeposable = previewData?.anomalies.find((a) => a.code === "dsn_non_deposable") ?? null;

  // Virement en CSV : les salariés écartés pour IBAN, dans leur propre cadre.
  const ecartesDuVirement = useMemo(
    () => (previewData?.anomalies ?? []).filter((a) => a.code === "iban_ecarte_du_csv"),
    [previewData],
  );

  // À voir sur une fiche (statut cadre contradictoire, PCS 9999) : un lien.
  const aVoirSurLaFiche = useMemo(
    () => (previewData?.anomalies ?? []).filter((a) => a.code === "a_voir_sur_la_fiche"),
    [previewData],
  );
  // Le serveur refuse une DSN dont les avertissements ne sont pas acceptés.
  const avertissementsAAccepter =
    apiExportType === "dsn_mensuelle" &&
    ((previewData?.warnings.length ?? 0) > 0 || aVoirSurLaFiche.length > 0);

  const previewWarnings = useMemo(() => {
    if (!previewData) return [];
    if (emptyExportMessage) {
      return previewData.warnings.filter((w) => !isEmptyDataMessage(w));
    }
    return previewData.warnings;
  }, [previewData, emptyExportMessage]);

  useEffect(() => {
    setExportFormat(defaultExportFormat(exportType));
    setCabinetFormat("generique");
    setOdRegroupement("global");
    setBankFileFormat("sepa");
    setSelectedScope("all");
    setSelectedEmployeeIds([]);
    setAcompteMode("a_verser");
    setAcompteLimiterAuMois(false);
    setAcompteDateDebut("");
    setAcompteDateFin("");
  }, [exportType]);

  // Initialiser avec le mois de paie (celui de l'adresse, sinon de l'écran
  // précédent, sinon le mois de paie du jour), comme la Paie et le Calendrier :
  // le 4 novembre, la DSN proposée est celle d'octobre, plus celle de novembre.
  useEffect(() => {
    const { periode, annee } = periodeParDefaut(window.location.search, moisDePaieRetenu(), new Date());
    setAnneePeriode(annee);
    setSelectedPeriod(periode);
  }, []);

  const runPreview = useCallback(
    async (options?: { advanceStep?: boolean; silent?: boolean }) => {
      if (!selectedPeriod) {
        if (!options?.silent) setError("Veuillez sélectionner une période");
        return;
      }
      if (selectedScope === "selection" && selectedEmployeeIds.length === 0) {
        if (!options?.silent) setError("Sélectionnez au moins un collaborateur");
        return;
      }

      if (!options?.silent) {
        setIsLoading(true);
        setError(null);
      }

      try {
        const preview = await previewExport({
          export_type: apiExportType,
          period: selectedPeriod,
          company_id: selectedCompany,
          employee_ids: resolvedEmployeeIds,
          excluded_employee_ids: excludedEmployees.length > 0 ? excludedEmployees : undefined,
          execution_date: executionDate || undefined,
          payment_label: paymentLabel || undefined,
          filters: buildExportFilters(),
        });

        setPreviewData(preview);
        // Nouvel aperçu, nouveaux avertissements : à relire et accepter de nouveau.
        setAcceptWarnings(false);
        if (options?.advanceStep !== false) {
          setCurrentStep("previsualisation");
        }
      } catch (err: unknown) {
        if (!options?.silent) {
          const detail =
            err &&
            typeof err === "object" &&
            "response" in err &&
            (err as { response?: { data?: { detail?: string } } }).response?.data?.detail;
          setError(detail || "Erreur lors de la prévisualisation");
        }
      } finally {
        if (!options?.silent) setIsLoading(false);
      }
    },
    [
      apiExportType,
      selectedPeriod,
      selectedCompany,
      resolvedEmployeeIds,
      excludedEmployees,
      executionDate,
      paymentLabel,
      selectedScope,
      selectedEmployeeIds,
      regroupementRetenu,
      cabinetFormat,
      bankFileFormat,
      dsnType,
      acceptWarnings,
      essaiRetenu,
      acompteMode,
      acompteLimiterAuMois,
      acompteDateDebut,
      acompteDateFin,
    ],
  );

  const handlePreview = () => void runPreview({ advanceStep: true });

  useEffect(() => {
    if (currentStep !== "previsualisation" || !selectedPeriod) return;

    const refresh = () => {
      if (document.hidden) return;
      void runPreview({ advanceStep: false, silent: true });
    };

    const interval = window.setInterval(refresh, EXPORTS_REFETCH_INTERVAL_MS);
    const onVisible = () => refresh();
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [currentStep, selectedPeriod, runPreview]);

  const handleGenerate = async () => {
    if (!previewData || !previewData.can_generate) {
      setError("Impossible de générer l'export. Vérifiez les anomalies bloquantes.");
      return;
    }
    
    setIsLoading(true);
    setError(null);
    
    try {
      const response = await generateExport({
        export_type: apiExportType,
        period: selectedPeriod,
        company_id: selectedCompany,
        employee_ids: resolvedEmployeeIds,
        format:
          apiExportType === "dsn_mensuelle"
            ? "xml"
            : apiExportType === "fec"
              ? "csv"
              : exportFormat,
        excluded_employee_ids: excludedEmployees.length > 0 ? excludedEmployees : undefined,
        execution_date: executionDate || undefined,
        payment_label: paymentLabel || undefined,
        filters: buildExportFilters(),
      });
      
      setGenerateResponse(response);
      setCurrentStep("generation");
      refreshExportsPageQueries(queryClient, selectedCompany);

      // Les fichiers se téléchargent par les liens du rapport (étape suivante) :
      // pas de fenêtres surgissantes, que les navigateurs bloquent.
    } catch (err: any) {
      setError(err.response?.data?.detail || "Erreur lors de la génération");
    } finally {
      setIsLoading(false);
    }
  };

  const handleBack = () => {
    setError(null);
    if (currentStep === "previsualisation") {
      setCurrentStep("parametrage");
    } else if (currentStep === "generation") {
      setCurrentStep("previsualisation");
    }
  };

  return (
    <div className="w-full space-y-4">
      <DialogHeader className="text-left">
        <DialogTitle className="text-xl">{displayName}</DialogTitle>
        <DialogDescription>{exportDescription}</DialogDescription>
      </DialogHeader>
      {(displayName === "Virement salaires" ||
        displayName === "Récapitulatif des montants" ||
        apiExportType === "paiement_organismes") && (
        <Alert className="border-orange-200 bg-orange-50 dark:bg-orange-950">
          <AlertTriangle className="h-4 w-4 text-orange-600" />
          <AlertTitle className="text-orange-800 dark:text-orange-200">Important</AlertTitle>
          <AlertDescription className="text-orange-700 dark:text-orange-300">
            {apiExportType === "paiement_organismes"
              ? "Ce fichier ne déclenche aucun paiement automatique vers les organismes. Transmission manuelle requise après validation."
              : "Ce fichier ne déclenche aucun paiement automatiquement. Il doit être transmis manuellement à votre banque après validation."}
          </AlertDescription>
        </Alert>
      )}
      
      <Card className="w-full">
        <CardContent className="space-y-6 pt-6">
        {/* Indicateur d'étape */}
        <div className="flex items-center gap-4">
          <div className={`flex items-center gap-2 ${currentStep === "parametrage" ? "text-primary" : "text-muted-foreground"}`}>
            <div className={`rounded-full p-2 ${currentStep === "parametrage" ? "bg-primary text-primary-foreground" : "bg-muted"}`}>
              <Settings className="h-4 w-4" />
            </div>
            <span className="text-sm font-medium">Paramétrage</span>
          </div>
          <div className="flex-1 h-px bg-border" />
          <div className={`flex items-center gap-2 ${currentStep === "previsualisation" ? "text-primary" : currentStep === "generation" ? "text-primary" : "text-muted-foreground"}`}>
            <div className={`rounded-full p-2 ${currentStep === "previsualisation" || currentStep === "generation" ? "bg-primary text-primary-foreground" : "bg-muted"}`}>
              <Eye className="h-4 w-4" />
            </div>
            <span className="text-sm font-medium">Prévisualisation</span>
          </div>
          <div className="flex-1 h-px bg-border" />
          <div className={`flex items-center gap-2 ${currentStep === "generation" ? "text-primary" : "text-muted-foreground"}`}>
            <div className={`rounded-full p-2 ${currentStep === "generation" ? "bg-primary text-primary-foreground" : "bg-muted"}`}>
              <Download className="h-4 w-4" />
            </div>
            <span className="text-sm font-medium">Génération</span>
          </div>
        </div>

        <Separator />

        {/* ÉTAPE 1 : Paramétrage */}
        {currentStep === "parametrage" && (
          <div className="space-y-6">
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              {/* Période */}
              <div className="space-y-2">
                <Label htmlFor="period" className="flex items-center gap-2">
                  <Calendar className="h-4 w-4" />
                  Période
                </Label>
                <Select value={selectedPeriod} onValueChange={setSelectedPeriod}>
                  <SelectTrigger id="period">
                    <SelectValue placeholder="Sélectionner une période" />
                  </SelectTrigger>
                  <SelectContent>
                    {monthOptions.map((option) => (
                      <SelectItem key={option.value} value={option.value}>
                        {option.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <Select
                  value={anneePeriode === null ? "recents" : String(anneePeriode)}
                  onValueChange={(v) => {
                    setAnneePeriode(v === "recents" ? null : Number(v));
                    setSelectedPeriod("");
                  }}
                >
                  <SelectTrigger id="period-annee" aria-label="Année de la période">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="recents">Mois récents</SelectItem>
                    {anneesDisponibles.map((annee) => (
                      <SelectItem key={annee} value={String(annee)}>
                        {`Toute l'année ${annee}`}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>

              {/* Entreprise / Établissement */}
              <div className="space-y-2">
                {/* Une seule société possible (l'active) : un texte, pas un menu. */}
                <p className="flex items-center gap-2 text-sm font-medium leading-none">
                  <Building className="h-4 w-4" />
                  Entreprise
                </p>
                <p id="company" className="text-sm">
                  {activeCompany?.company_name || "Entreprise active"}
                </p>
              </div>
            </div>

            {apiExportType === "dsn_mensuelle" ? (
              <>
                <Separator />
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  <div className="space-y-2">
                    <Label>Type de DSN</Label>
                    <Select
                      value={dsnType}
                      onValueChange={(v) => setDsnType(v as DsnType)}
                    >
                      <SelectTrigger>
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="dsn_mensuelle_normale">DSN mensuelle normale</SelectItem>
                        <SelectItem value="dsn_neant">DSN néant</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <Checkbox
                    id="fichier-essai"
                    checked={essaiRetenu}
                    disabled={societeDeTest}
                    onCheckedChange={(c) => setFichierEssai(c === true)}
                  />
                  <Label htmlFor="fichier-essai" className="font-normal">
                    {societeDeTest
                      ? "Fichier d'essai (société de test) : une société de test ne produit que des fichiers d'essai, à déposer en mode test sur net-entreprises"
                      : "Fichier d'essai : à déposer en mode test sur net-entreprises, il ne vaut pas déclaration"}
                  </Label>
                </div>
              </>
            ) : null}

            {apiExportType === "fec" ? (
              <p className="text-muted-foreground text-sm">
                Format : fichier texte FEC (norme fiscale). Le sélecteur CSV/XLSX ne s&apos;applique
                pas à cet export.
              </p>
            ) : null}

            {formatsDuFichier.length > 0 && apiExportType !== "fec" ? (
              <div className="space-y-2 max-w-xs">
                <Label htmlFor="export-format" className="flex items-center gap-2">
                  <FileSpreadsheet className="h-4 w-4" />
                  Format de fichier
                </Label>
                <Select
                  value={exportFormat}
                  onValueChange={(value) => setExportFormat(value as ExportFileFormat)}
                >
                  <SelectTrigger id="export-format">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {formatsDuFichier.map((f) => (
                      <SelectItem key={f.value} value={f.value}>
                        {f.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            ) : null}

            {apiExportType === "charges_sociales" ? (
              <div className="space-y-2 max-w-xs">
                <Label htmlFor="modele-tableau">Modèle du tableau des charges</Label>
                <Select
                  value={modeleTableau}
                  onValueChange={(value) => setModeleTableau(value as "quadra" | "expert_comptable")}
                >
                  <SelectTrigger id="modele-tableau">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="quadra">Détail par organisme, comme Quadra</SelectItem>
                    <SelectItem value="expert_comptable">
                      Expert-comptable (nombre de salariés, code DUCS)
                    </SelectItem>
                  </SelectContent>
                </Select>
              </div>
            ) : null}

            {apiExportType === "notes_frais" ? (
              <div className="space-y-2 max-w-xs">
                <Label htmlFor="cabinet-format" className="flex items-center gap-2">
                  <FileSpreadsheet className="h-4 w-4" />
                  Format comptable
                </Label>
                <Select
                  value={cabinetFormat}
                  onValueChange={(value) => setCabinetFormat(value as NotesFraisCabinetFormat)}
                >
                  <SelectTrigger id="cabinet-format">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="generique">Générique</SelectItem>
                    <SelectItem value="quadra">Quadra</SelectItem>
                    <SelectItem value="sage">Sage</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            ) : null}

            {/* Périmètre : masqué pour les exports du mois entier (tout le monde) */}
            {avecPerimetre ? (
              <div className="space-y-3">
                <Label className="flex items-center gap-2">
                  <UsersIcon className="h-4 w-4" />
                  Périmètre collaborateur
                </Label>
                <div className="flex flex-col gap-2">
                  <div className="flex items-center space-x-2">
                    <Checkbox
                      id="scope-all"
                      checked={selectedScope === "all"}
                      onCheckedChange={(checked) => {
                        if (checked) {
                          setSelectedScope("all");
                          setSelectedEmployeeIds([]);
                        }
                      }}
                    />
                    <Label htmlFor="scope-all" className="font-normal cursor-pointer">
                      Tous les collaborateurs
                    </Label>
                  </div>
                  <div className="flex items-center space-x-2">
                    <Checkbox
                      id="scope-selection"
                      checked={selectedScope === "selection"}
                      onCheckedChange={(checked) => checked && setSelectedScope("selection")}
                    />
                    <Label htmlFor="scope-selection" className="font-normal cursor-pointer">
                      Sélection de collaborateurs
                    </Label>
                  </div>
                </div>
                {selectedScope === "selection" ? (
                  <div className="max-h-40 space-y-2 overflow-y-auto rounded-md border p-3">
                    {employeesSummary.length === 0 ? (
                      <p className="text-muted-foreground text-sm">Aucun collaborateur éligible paie.</p>
                    ) : (
                      employeesSummary.map((emp) => (
                        <div key={emp.id} className="flex items-center space-x-2">
                          <Checkbox
                            id={`emp-${emp.id}`}
                            checked={selectedEmployeeIds.includes(emp.id)}
                            onCheckedChange={(checked) => {
                              setSelectedEmployeeIds((prev) =>
                                checked
                                  ? [...prev, emp.id]
                                  : prev.filter((id) => id !== emp.id),
                              );
                            }}
                          />
                          <Label htmlFor={`emp-${emp.id}`} className="font-normal cursor-pointer">
                            {nomAffiche(emp)}
                          </Label>
                        </div>
                      ))
                    )}
                  </div>
                ) : null}
              </div>
            ) : null}

            {OD_EXPORT_TYPES.has(apiExportType) && regroupements.length === 1 ? (
              <div className="space-y-2 max-w-xs">
                <p className="text-sm font-medium leading-none">Regroupement comptable</p>
                <p className="text-sm">{regroupements[0].label}</p>
              </div>
            ) : null}
            {OD_EXPORT_TYPES.has(apiExportType) && regroupements.length > 1 ? (
              <div className="space-y-2 max-w-xs">
                <Label htmlFor="od-regroupement">Regroupement comptable</Label>
                <Select
                  value={regroupementRetenu}
                  onValueChange={(v) => setOdRegroupement(v as OdRegroupement)}
                >
                  <SelectTrigger id="od-regroupement">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {regroupements.map((r) => (
                      <SelectItem key={r.value} value={r.value}>
                        {r.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            ) : null}

            {/* Sélection des acomptes — mode et fenêtre */}
            {apiExportType === "virement_acomptes" && (
              <>
                <Separator />
                <div className="space-y-4">
                  <div className="space-y-2 max-w-sm">
                    <Label htmlFor="acompte-mode">Acomptes à inclure</Label>
                    <Select
                      value={acompteMode}
                      onValueChange={(v) => setAcompteMode(v as AcompteMode)}
                    >
                      <SelectTrigger id="acompte-mode">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="a_verser">À verser</SelectItem>
                        <SelectItem value="verses">Déjà versés</SelectItem>
                      </SelectContent>
                    </Select>
                    <p className="text-xs text-muted-foreground">
                      {acompteMode === "a_verser"
                        ? "Les acomptes approuvés dont il reste un montant à verser, quelle que soit leur date de demande. C'est l'ordre à transmettre à la banque."
                        : "Les versements déjà enregistrés sur la fenêtre choisie. C'est un relevé, la banque a déjà payé."}
                    </p>
                  </div>

                  {acompteMode === "a_verser" ? (
                    <label className="flex items-start gap-2 text-sm">
                      <Checkbox
                        checked={acompteLimiterAuMois}
                        onCheckedChange={(c) => setAcompteLimiterAuMois(c === true)}
                        className="mt-0.5"
                      />
                      <span>
                        Limiter aux demandes du mois sélectionné
                        <span className="block text-xs text-muted-foreground">
                          Décoché, un acompte approuvé fin du mois précédent reste inclus — c'est le comportement attendu dans la plupart des cas.
                        </span>
                      </span>
                    </label>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 max-w-lg">
                      <div className="space-y-2">
                        <Label htmlFor="acompte-date-debut">Versements du</Label>
                        <Input
                          id="acompte-date-debut"
                          type="date"
                          value={acompteDateDebut}
                          onChange={(e) => setAcompteDateDebut(e.target.value)}
                        />
                      </div>
                      <div className="space-y-2">
                        <Label htmlFor="acompte-date-fin">au</Label>
                        <Input
                          id="acompte-date-fin"
                          type="date"
                          value={acompteDateFin}
                          onChange={(e) => setAcompteDateFin(e.target.value)}
                        />
                      </div>
                      <p className="text-xs text-muted-foreground sm:col-span-2">
                        Laissées vides, ces dates couvrent le mois sélectionné.
                      </p>
                    </div>
                  )}
                </div>
              </>
            )}

            {/* Paramètres spécifiques aux paiements */}
            {(exportType === "virement-salaires" || exportType === "virement_salaires" || apiExportType === "virement_acomptes" || exportType === "recapitulatif-montants" || exportType === "recapitulatif_montants") && (
              <>
                <Separator />
                <div className="space-y-4">
                  <div className="space-y-2">
                    <Label htmlFor="execution-date" className="flex items-center gap-2">
                      <Calendar className="h-4 w-4" />
                      Date d'exécution souhaitée
                    </Label>
                    <Input
                      id="execution-date"
                      type="date"
                      value={executionDate}
                      onChange={(e) => setExecutionDate(e.target.value)}
                      placeholder="Date d'exécution"
                    />
                  </div>
                  
                  <div className="space-y-2">
                    <Label htmlFor="payment-label">
                      Libellé de virement
                    </Label>
                    <Input
                      id="payment-label"
                      value={paymentLabel}
                      onChange={(e) => setPaymentLabel(e.target.value)}
                      placeholder={
                        apiExportType === "virement_acomptes"
                          ? "Nature de l'acompte + mois"
                          : `Salaire ${selectedPeriod || "mois"}`
                      }
                    />
                    <p className="text-xs text-muted-foreground">
                      Libellé qui apparaîtra sur les relevés bancaires des collaborateurs
                    </p>
                  </div>
                  <div className="space-y-2 max-w-xs">
                    <Label htmlFor="bank-format">Format fichier bancaire</Label>
                    <Select
                      value={bankFileFormat}
                      onValueChange={(v) => setBankFileFormat(v as BankFileFormat)}
                    >
                      <SelectTrigger id="bank-format">
                        <SelectValue />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="sepa">SEPA pain.001 (XML)</SelectItem>
                        <SelectItem value="csv">CSV bancaire</SelectItem>
                      </SelectContent>
                    </Select>
                  </div>
                </div>
              </>
            )}

            {error && (
              <Alert variant="destructive">
                <AlertTriangle className="h-4 w-4" />
                <AlertTitle>Erreur</AlertTitle>
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            )}

            <div className="flex justify-end gap-3">
              {onClose && (
                <Button variant="outline" onClick={onClose} disabled={isLoading}>
                  Annuler
                </Button>
              )}
              <Button onClick={handlePreview} disabled={!selectedPeriod || isLoading}>
                {isLoading ? "Prévisualisation..." : "Prévisualiser"}
              </Button>
            </div>
          </div>
        )}

        {/* ÉTAPE 2 : Prévisualisation & Contrôles */}
        {currentStep === "previsualisation" && previewData && (
          <div className="space-y-6">
            {emptyExportMessage ? (
              <Alert className="border-blue-200 bg-blue-50 dark:bg-blue-950/40">
                <Info className="h-4 w-4 text-blue-600" />
                <AlertDescription className="text-blue-800 dark:text-blue-200">
                  {emptyExportMessage}
                </AlertDescription>
              </Alert>
            ) : null}

            {/* Résumé du périmètre */}
            <Card>
              <CardHeader>
                <CardTitle className="text-lg">Résumé du périmètre</CardTitle>
              </CardHeader>
              <CardContent>
                <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                  <div>
                    <p className="text-sm text-muted-foreground">
                      {(exportType === "virement-salaires" || exportType === "virement_salaires" || apiExportType === "virement_acomptes") ? "Virements à générer" : "Collaborateurs concernés"}
                    </p>
                    <p className="text-2xl font-bold">{previewData.employees_count}</p>
                  </div>
                  <div>
                    <p className="text-sm text-muted-foreground">Période</p>
                    <p className="text-2xl font-bold">{periodeEnClair(selectedPeriod)}</p>
                  </div>
                  {montantApercu ? (
                    <div>
                      <p className="text-sm text-muted-foreground">{montantApercu.libelle}</p>
                      <p className="text-2xl font-bold">{montantApercu.texte}</p>
                    </div>
                  ) : null}
                </div>
              </CardContent>
            </Card>

            {/* Totaux de contrôle : jamais un cadre vide ; la coche verte, seulement sans blocage */}
            {lignesDeControle.length > 0 ? (
              <Card>
                <CardHeader>
                  <CardTitle className="text-lg flex items-center gap-2">
                    {apercuSansBlocage ? <CheckCircle2 className="h-5 w-5 text-green-600" /> : null}
                    Totaux de contrôle
                  </CardTitle>
                </CardHeader>
                <CardContent>
                  <div className="space-y-2 text-sm">
                    {lignesDeControle.map((ligne) => (
                      <div key={ligne.libelle} className="flex justify-between">
                        <span className="text-muted-foreground">{ligne.libelle} :</span>
                        <span className="font-medium">{ligne.texte}</span>
                      </div>
                    ))}
                  </div>
                </CardContent>
              </Card>
            ) : null}

            {previewData.details?.organismes && previewData.details.organismes.length > 0 ? (
              <Card>
                <CardHeader>
                  <CardTitle className="text-lg">Tableau des charges par organisme</CardTitle>
                </CardHeader>
                <CardContent className="overflow-x-auto">
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>Organisme</TableHead>
                        <TableHead className="text-right">Salariés</TableHead>
                        <TableHead className="text-right">Part salariale</TableHead>
                        <TableHead className="text-right">Part patronale</TableHead>
                        <TableHead className="text-right">Total</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {previewData.details.organismes.map((row) => (
                        <TableRow key={row.organisme}>
                          <TableCell className="font-medium">{row.organisme}</TableCell>
                          <TableCell className="text-right">{row.nombre_salaries}</TableCell>
                          <TableCell className="text-right">
                            {row.total_cotisations_salariales.toLocaleString("fr-FR", {
                              style: "currency",
                              currency: "EUR",
                            })}
                          </TableCell>
                          <TableCell className="text-right">
                            {row.total_cotisations_patronales.toLocaleString("fr-FR", {
                              style: "currency",
                              currency: "EUR",
                            })}
                          </TableCell>
                          <TableCell className="text-right font-medium">
                            {row.total_cotisations.toLocaleString("fr-FR", {
                              style: "currency",
                              currency: "EUR",
                            })}
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                </CardContent>
              </Card>
            ) : null}

            {dsnNonDeposable && (
              <Alert>
                <Info className="h-4 w-4" />
                <AlertTitle>DSN pas encore déposable depuis Martine : voulu, déposez comme avant</AlertTitle>
                <AlertDescription className="whitespace-pre-line">{dsnNonDeposable.message}</AlertDescription>
              </Alert>
            )}

            {/* Anomalies bloquantes (hors export vide) */}
            {blockingAnomalies.length > 0 && (
              <Alert variant="destructive">
                <AlertTriangle className="h-4 w-4" />
                <AlertTitle>Anomalies bloquantes</AlertTitle>
                <AlertDescription>
                  <ul className="list-disc list-inside mt-2 space-y-1">
                    {blockingAnomalies.map((anomaly, index) => (
                      // Les retours à la ligne du message (DSN non déposable :
                      // déjà produit, reste, quoi faire) se lisent à l'écran.
                      <li key={index} className="whitespace-pre-line">
                        {anomaly.message}
                      </li>
                    ))}
                  </ul>
                </AlertDescription>
              </Alert>
            )}

            {/* Virement en CSV : salariés hors du fichier, à payer à part */}
            {ecartesDuVirement.length > 0 && (
              <Alert className="border-orange-300 bg-orange-50 dark:bg-orange-950">
                <AlertTriangle className="h-4 w-4 text-orange-600" />
                <AlertTitle className="text-orange-800 dark:text-orange-200">
                  {ecartesDuVirement.length === 1
                    ? "1 salarié hors du fichier : à payer à part"
                    : `${ecartesDuVirement.length} salariés hors du fichier : à payer à part`}
                </AlertTitle>
                <AlertDescription className="text-orange-700 dark:text-orange-300">
                  <ul className="list-disc list-inside mt-2 space-y-1">
                    {ecartesDuVirement.map((a, index) => (
                      <li key={`ecarte-${index}`}>
                        {a.message}
                        {a.employee_id ? (
                          <>
                            {" "}
                            <Link className="underline" to={`/employees/${a.employee_id}`}>
                              Ouvrir la fiche
                            </Link>
                          </>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                </AlertDescription>
              </Alert>
            )}

            {/* Avertissements */}
            {(previewWarnings.length > 0 || aVoirSurLaFiche.length > 0) && (
              <Alert>
                <AlertTriangle className="h-4 w-4" />
                <AlertTitle>Avertissements</AlertTitle>
                <AlertDescription>
                  <ul className="list-disc list-inside mt-2 space-y-1">
                    {previewWarnings.map((warning, index) => (
                      <li key={index}>{warning}</li>
                    ))}
                    {aVoirSurLaFiche.map((a, index) => (
                      <li key={`fiche-${index}`}>
                        {a.message}
                        {a.employee_id ? (
                          <>
                            {" "}
                            <Link className="underline" to={`/employees/${a.employee_id}`}>
                              Ouvrir la fiche
                            </Link>
                          </>
                        ) : null}
                      </li>
                    ))}
                  </ul>
                  {avertissementsAAccepter && (
                    <div className="mt-3 flex items-center gap-2">
                      <Checkbox
                        id="accept-warnings"
                        checked={acceptWarnings}
                        onCheckedChange={(c) => setAcceptWarnings(c === true)}
                      />
                      <Label htmlFor="accept-warnings" className="font-normal">
                        J&apos;ai lu ces avertissements et je les accepte pour générer la DSN
                      </Label>
                    </div>
                  )}
                </AlertDescription>
              </Alert>
            )}

            {error && (
              <Alert variant="destructive">
                <AlertTriangle className="h-4 w-4" />
                <AlertTitle>Erreur</AlertTitle>
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            )}
            
            <div className="flex justify-end gap-3">
              <Button variant="outline" onClick={handleBack} disabled={isLoading}>
                Retour
              </Button>
              {avertissementsAAccepter && !acceptWarnings && (
                <p className="self-center text-xs text-muted-foreground">
                  Cochez l&apos;acceptation des avertissements ci-dessus pour générer.
                </p>
              )}
              <Button
                onClick={handleGenerate}
                disabled={
                  !previewData.can_generate || isLoading || (avertissementsAAccepter && !acceptWarnings)
                }
              >
                {isLoading ? "Génération..." : "Générer l'export"}
              </Button>
            </div>
          </div>
        )}

        {/* ÉTAPE 3 : Génération */}
        {currentStep === "generation" && generateResponse && (
          <div className="space-y-6">
            <Alert>
              <CheckCircle2 className="h-4 w-4" />
              <AlertTitle>Export généré avec succès</AlertTitle>
              <AlertDescription>
                L&apos;export a été enregistré dans l&apos;historique.
                {Object.keys(generateResponse.download_urls).length > 0 ? (
                  <ul className="mt-2 space-y-1">
                    {Object.entries(generateResponse.download_urls).map(([name, url]) => {
                      // Virement : « Fichier pour la banque » et « Liste de contrôle ».
                      const libelle = libelleDuTelechargement(apiExportType, name);
                      return (
                        <li key={name}>
                          <a
                            href={url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="text-primary inline-flex items-center gap-1 text-sm hover:underline"
                          >
                            <Download className="h-3.5 w-3.5" />
                            {libelle ?? name}
                          </a>
                          {libelle ? (
                            <span className="ml-2 text-xs text-muted-foreground">{name}</span>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>
                ) : null}
                {(exportType === "virement-salaires" || exportType === "virement_salaires") ? (
                  <p className="mt-2 font-semibold text-orange-700 dark:text-orange-300">
                    Rappel : ces fichiers ne déclenchent aucun paiement automatiquement.
                    Transmettez-les manuellement à votre banque après validation.
                  </p>
                ) : null}
                {apiExportType === "virement_acomptes" ? (
                  <p className="mt-2 font-semibold text-orange-700 dark:text-orange-300">
                    Rappel : ces fichiers ne déclenchent aucun paiement et n'enregistrent
                    aucun versement. Transmettez-les à votre banque, puis enregistrez les
                    versements depuis la fiche de chaque acompte.
                  </p>
                ) : null}
              </AlertDescription>
            </Alert>

            <Card>
              <CardHeader>
                <CardTitle className="text-lg">Rapport d'export</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2 text-sm">
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Type d&apos;export :</span>
                  <span className="font-medium">{displayName}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Période :</span>
                  <span className="font-medium">{periodeEnClair(generateResponse.period)}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Date de génération :</span>
                  <span className="font-medium">{generateResponse.report.generated_at ? new Date(generateResponse.report.generated_at).toLocaleString('fr-FR') : 'N/A'}</span>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Statut :</span>
                  <Badge variant="default">Généré</Badge>
                </div>
                <div className="flex justify-between">
                  <span className="text-muted-foreground">Fichiers générés :</span>
                  <span className="font-medium">{generateResponse.files.length}</span>
                </div>
              </CardContent>
            </Card>

            {error && (
              <Alert variant="destructive">
                <AlertTriangle className="h-4 w-4" />
                <AlertTitle>Erreur</AlertTitle>
                <AlertDescription>{error}</AlertDescription>
              </Alert>
            )}
            
            <div className="flex justify-end gap-3">
              <Button variant="outline" onClick={handleBack} disabled={isLoading}>
                Retour
              </Button>
              {onViewHistory ? (
                <Button variant="secondary" onClick={onViewHistory} disabled={isLoading}>
                  Voir dans l&apos;historique
                </Button>
              ) : null}
              {onClose && (
                <Button onClick={onClose} disabled={isLoading}>
                  Fermer
                </Button>
              )}
            </div>
          </div>
        )}
        </CardContent>
      </Card>
    </div>
  );
}

