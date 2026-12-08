// Fichier : src/components/AbsenceRequestModal.tsx

import { useState, useEffect, useMemo } from "react";
import { format, parseISO } from "date-fns";
import { fr } from "date-fns/locale";
import { type DateRange } from "react-day-picker";
import { Calendar as CalendarIcon, Loader2, X } from "lucide-react";
import axios from "axios";
import { cn } from "@/lib/utils";

// Composants UI
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription, DialogFooter } from "@/components/ui/dialog";
import { AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter, AlertDialogHeader, AlertDialogTitle } from "@/components/ui/alert-dialog";
import { Input } from "@/components/ui/input";
import { arretAvecDateAccident, refusDateAccident } from "@/lib/dateAccident";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Calendar } from "@/components/ui/calendar";

// Logique
import { useAuth } from "@/contexts/AuthContext";
import { useEmployeeProfileQuery } from "@/hooks/queries/useEmployeeDashboardQueries";
import { useToast } from "@/components/ui/use-toast";
import * as absencesApi from "@/api/absences";
import { fetchEmployees, type EmployeeLite } from "@/api/employees";
import { filterEmployeesSaisissables } from "@/lib/employmentStatus";
import { compareTextes, displayNamePrenomNom, nomAffiche, searchableName } from '@/lib/employeeName';
import { moisDePaieRetenu } from "@/features/payroll/utils/moisDePaie";
import { moisDePaieParDefaut } from "@/features/payroll/utils/payrollMonth";
import { useEmployeeAbsenceBalancesQuery } from "@/hooks/queries/useEmployeeAbsenceBalancesQuery";
import {
  EMPLOYEE_REQUESTABLE_ABSENCE_TYPES,
  RH_ONLY_ABSENCE_TYPES,
  formatCongePayeInsufficientMessage,
  formatCongeSansSoldeRh,
  formatQuantiteFr,
  formatQuotiteJours,
  getAvailableCongePayeDays,
  avertissementSoldeInsuffisantRh,
  typesArretProposes,
  libelleTypeArret,
  natureAccordeeAuTypeArret,
  phraseNatureReglee,
  phraseTypeArretRetire,
  TYPES_ARRET_PAR_NATURE,
  bornesDesJours,
  estCongeParental,
  joursDeLaPeriode,
  refusPeriodeCongeParental,
  LIBELLE_CONGE_PARENTAL,
  SOUS_TYPE_CONGE_PARENTAL,
  type EmployeeRequestableAbsenceType,
} from "@/lib/employeeAbsencesUtils";
import { formatPeriodeArret, periodeArretEnToutesLettres } from "@/lib/arretPeriode";
import { accord } from '@/lib/pluriel';
import { avertissementJoursIsoles } from "@/lib/joursChoisisIsoles";
import {
  ajouterLesJours,
  bilanPoseGroupee,
  joursOuvresDeLaPeriode,
  phrasePeriodeAjoutee,
  refusTropDeSalaries,
  retirerUnJour,
  type BilanPoseGroupee,
} from "@/lib/poseDeConges";
import { useObservedPublicHolidays } from "@/hooks/useObservedPublicHolidays";
import { getObservedHolidayDayNumbers } from "@/lib/frenchPublicHolidays";
import { Checkbox } from "@/components/ui/checkbox";
import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { invaliderApresAbsence } from "@/lib/invalidationsAbsences";
import { getMaintenanceSettings } from "@/api/maintenanceSettings";
import { getPlannedCalendar } from "@/api/calendar";
import { isForfaitJour } from "@/constants/contracts";
import { ChoixDePrise, JoursDeRecuperation } from "@/components/PriseDeRecuperation";
import {
  DUREES_DU_JOUR,
  demiJourneesDesJours,
  dureeDuJour,
  dureesDuConge,
  type DureeDuJour,
  type DureesParJour,
} from "@/lib/dureeDuConge";
import {
  MODES_PRISE,
  heuresAEnvoyer,
  heuresDeLaJournee,
  heuresDesJours,
  moisDesJours,
  refusDePrise,
  totalDesHeures,
  type JourPrevu,
  type ModePrise,
} from "@/lib/poseDeRecuperation";
import { useActiveCompanyId } from "@/hooks/queries/useCompanyId";
import { phraseSubrogationDeLaSociete, type ChoixSubrogation } from "@/lib/subrogationArret";

/** Les absences qui se prennent aussi en heures (« 3,5 h le 14/08 »). */
function priseEnHeures(type: string): boolean {
  return type === 'repos_compensateur' || type === 'recuperation_modulation';
}

const PHRASE_RECUPERATION_AU_FORFAIT =
  'Ce salarié est au forfait jours : une journée de récupération se pose en RTT.';

export type AbsenceRequestModalMode = "employee" | "rh_arret" | "rh_leave";

/**
 * Choix « Congé parental d'éducation » de la liste des types (RH) : il part
 * en congé sans solde de sous-type `conge_parental_education` (retour d'Elsa
 * du 26/11), saisi du premier jour à la fin prévue.
 */
const CHOIX_CONGE_PARENTAL = "conge_parental_education" as const;

/** Types d’absence pour lesquels la qualification d’arrêt est obligatoire. */
const ARRET_PRINCIPAL_TYPES = [
  "arret_maladie",
  "arret_at",
  "arret_maladie_pro",
  "arret_maternite",
  "arret_paternite",
] as const;

function isArretPrincipalType(
  t: string
): t is (typeof ARRET_PRINCIPAL_TYPES)[number] {
  return (ARRET_PRINCIPAL_TYPES as readonly string[]).includes(t);
}

function BalanceHint({
  absenceType,
  balances,
  pendingAbsences = [],
}: {
  absenceType: string;
  balances: absencesApi.AbsenceBalance[];
  pendingAbsences?: absencesApi.AbsenceRequest[];
}) {
  const labelByType: Record<string, string> = {
    conge_paye: 'Congés Payés',
    rtt: 'RTT',
    jtc: 'JTC',
    repos_senior: 'Repos seniors',
    repos_compensateur: 'Repos compensateur',
  };
  const label = labelByType[absenceType];
  if (!label) return null;
  const row = balances.find((b) => b.type === label);
  const rest = typeof row?.remaining === 'number' ? row.remaining : null;
  if (rest == null) return null;
  const typeLabel =
    absenceType === 'conge_paye'
      ? 'congés payés'
      : absenceType === 'rtt'
        ? 'RTT'
        : absenceType === 'jtc'
          ? 'JTC'
          : absenceType === 'repos_senior'
            ? 'repos seniors'
            : 'repos compensateur';

  if (absenceType === 'conge_paye') {
    const available = getAvailableCongePayeDays(balances, pendingAbsences);
    const pendingDays = Math.max(0, rest - available);
    return (
      <div className="space-y-1 text-xs text-muted-foreground">
        <p>Solde {typeLabel} restant : {formatQuantiteFr(rest, 'j')}</p>
        {pendingDays > 0 && (
          <p>{formatQuantiteFr(pendingDays, 'j')} déjà {accord(pendingDays, 'réservé')} par des demandes en attente.</p>
        )}
        <p className="font-medium text-foreground">
          Disponible pour une nouvelle demande : {formatQuantiteFr(available, 'j')}
        </p>
      </div>
    );
  }

  return (
    <p className="text-xs text-muted-foreground">
      Solde {typeLabel} restant :{' '}
      {formatQuantiteFr(rest, priseEnHeures(absenceType) ? 'h' : 'j')}
    </p>
  );
}

interface AbsenceRequestModalProps {
  isOpen: boolean;
  onClose: () => void;
  onSuccess: () => void;
  /** Soldes de l'employé (pour vérifier CP restant sur conge_paye). */
  balances?: absencesApi.AbsenceBalance[];
  /** Demandes en attente (pour réserver le solde CP côté salarié). */
  pendingAbsences?: absencesApi.AbsenceRequest[];
  /** Vue RH : liste des employés de l'entreprise active et choix du bénéficiaire. */
  showEmployeeSelector?: boolean;
  /** Parcours RH : saisie directe (arrêt ou congé), validée immédiatement. */
  mode?: AbsenceRequestModalMode;
  /**
   * Congé validé à modifier (RH) : jours et demi-journées changent, le type et
   * le salarié restent (retour du 10/11, RTT posé au mauvais jour).
   */
  absenceAModifier?: absencesApi.AbsenceRequest | null;
  /**
   * Ouverture depuis le calendrier d'un salarié (retour d'Elsa du 16/11,
   * « Poser une récupération ») : salarié, type et jours déjà choisis.
   */
  salarieInitial?: string;
  typeInitial?: absencesApi.AbsenceCreationPayload['type'];
  joursInitiaux?: Date[];
  /**
   * Ce qui a été fait des jours sélectionnés avant l'ouverture (« 1 jour déjà
   * en récupération retiré de la sélection (05/11). »), dit sous les jours.
   */
  remarqueJoursInitiaux?: string | null;
  /**
   * « Signaler un arrêt à partir de ce jour » depuis le calendrier (retour
   * d'Elsa) : premier jour de l'arrêt déjà choisi ; reste la date de fin.
   */
  debutArretInitial?: Date;
}

const RH_ARRET_TYPE_LABELS: Record<
  (typeof RH_ONLY_ABSENCE_TYPES)[number],
  string
> = {
  arret_maladie: "Arrêt maladie",
  arret_at: "Accident du travail",
  arret_paternite: "Congé paternité",
  arret_maternite: "Congé maternité",
  arret_maladie_pro: "Maladie professionnelle",
};

function resolveModalMode(
  mode: AbsenceRequestModalMode | undefined,
  showEmployeeSelector: boolean,
): AbsenceRequestModalMode {
  if (mode) return mode;
  return showEmployeeSelector ? "rh_leave" : "employee";
}

function getApiErrorMessage(err: unknown): string | null {
  if (axios.isAxiosError(err)) {
    const detail = err.response?.data?.detail;
    if (typeof detail === 'string') return detail;
  }
  return null;
}

/** Croix d'une ligne de la liste des jours : retire ce jour, choisi par erreur. */
function BoutonRetirerJour({ jour, onRetirer }: { jour: Date; onRetirer: (jour: Date) => void }) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className="h-8 w-8 shrink-0 text-muted-foreground hover:text-destructive"
      aria-label={`Retirer le ${format(jour, 'EEEE d MMMM', { locale: fr })}`}
      title="Retirer ce jour"
      data-testid="retirer-jour"
      onClick={() => onRetirer(jour)}
    >
      <X className="h-4 w-4" aria-hidden />
    </Button>
  );
}

export function AbsenceRequestModal({
  isOpen,
  onClose,
  onSuccess,
  balances = [],
  pendingAbsences = [],
  showEmployeeSelector = false,
  mode,
  absenceAModifier = null,
  salarieInitial,
  typeInitial,
  joursInitiaux,
  remarqueJoursInitiaux = null,
  debutArretInitial,
}: AbsenceRequestModalProps) {
  const effectiveMode = resolveModalMode(mode, showEmployeeSelector);
  const enModification = Boolean(absenceAModifier) && effectiveMode === "rh_leave";
  const isRhArret = effectiveMode === "rh_arret";
  const isRhLeave = effectiveMode === "rh_leave";
  const isRhMode = isRhArret || isRhLeave;
  const { user } = useAuth();
  const { data: myEmployeeProfile } = useEmployeeProfileQuery(user?.id);
  const { toast } = useToast();
  const queryClient = useQueryClient();

  type AbsenceTypeValue =
    | EmployeeRequestableAbsenceType
    | absencesApi.AbsenceCreationPayload['type']
    | typeof CHOIX_CONGE_PARENTAL;
  const [absenceType, setAbsenceType] = useState<AbsenceTypeValue | ''>('');
  const [eventSubtype, setEventSubtype] = useState<string>('');
  const [evenementFamilialEvents, setEvenementFamilialEvents] = useState<absencesApi.EvenementFamilialEvent[]>([]);
  const [selectedDays, setSelectedDays] = useState<Date[] | undefined>([]);
  // Congé à la journée, le matin ou l'après-midi : le bouton vaut pour tous les
  // jours, `dureesParJour` garde les jours changés dans leur ligne.
  const [dureeConge, setDureeConge] = useState<DureeDuJour>('journee');
  const [dureesParJour, setDureesParJour] = useState<DureesParJour>({});
  // Récupération et repos compensateur : à la journée, à la demi-journée ou en
  // heures ({ '2026-09-14': '2' }), un seul choix pour tous les jours (le
  // serveur refuse les demandes mixtes heures + journées).
  const [modePrise, setModePrise] = useState<ModePrise>('journee');
  const [heuresParJour, setHeuresParJour] = useState<Record<string, string>>({});
  const [arretRange, setArretRange] = useState<DateRange | undefined>(undefined);
  // Congé parental d'éducation : premier jour et fin prévue (yyyy-MM-dd).
  const [parentalDebut, setParentalDebut] = useState("");
  const [parentalFin, setParentalFin] = useState("");
  const [comment, setComment] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isLoadingEvents, setIsLoadingEvents] = useState(false);
  const [error, setError] = useState("");
  const [confirmSansSoldeOpen, setConfirmSansSoldeOpen] = useState(false);
  // Double contrôle des dates d'un arrêt avant de l'enregistrer (retour d'Elsa).
  const [confirmArretOpen, setConfirmArretOpen] = useState(false);
  const [arretType, setArretType] = useState<absencesApi.ArretType | "">("");
  const [dateAccident, setDateAccident] = useState("");
  // Nature réglée par le type choisi, ou type retiré par la nature changée
  // (L20, capture du 27/11) : la fenêtre le dit, jamais en silence.
  const [noteNature, setNoteNature] = useState<
    { sorte: "reglee" | "retire"; texte: string } | null
  >(null);
  // Case « subrogation » de l'arrêt (retour d'Elsa du 16/11) : par défaut la
  // règle de la société, sinon le choix de la RH pour cet arrêt.
  const [subrogation, setSubrogation] = useState<ChoixSubrogation>("societe");
  const societeActive = useActiveCompanyId();
  const reglageMaintien = useQuery({
    queryKey: ["maintenance-settings", societeActive],
    queryFn: getMaintenanceSettings,
    enabled: isOpen && isRhArret,
    staleTime: 60_000,
  });
  const [employees, setEmployees] = useState<
    (EmployeeLite & { forfaitJours?: boolean; dureeHebdo?: number | null })[]
  >([]);
  const [selectedEmployeeId, setSelectedEmployeeId] = useState("");
  // « Du … au … » : ajoute d'un coup les jours ouvrés d'une période (04/12).
  const [periodeDu, setPeriodeDu] = useState("");
  const [periodeAu, setPeriodeAu] = useState("");
  const [notePeriode, setNotePeriode] = useState<string | null>(null);
  const { observedHolidayIds } = useObservedPublicHolidays();
  // Un même congé pour plusieurs salariés (le pont du 12 et du 13, 04/12).
  const [plusieurs, setPlusieurs] = useState(false);
  const [salariesChoisis, setSalariesChoisis] = useState<string[]>([]);
  const [rechercheSalarie, setRechercheSalarie] = useState("");
  const [bilanGroupe, setBilanGroupe] = useState<BilanPoseGroupee | null>(null);
  const [isLoadingEmployees, setIsLoadingEmployees] = useState(false);

  // Soldes RH de l'employé choisi (mode « Nouveau congé ») : la ligne
  // « Récupération / modulation » n'existe que si la société a activé le compte ET la
  // récupération — c'est le gating serveur, pas une devinette côté client.
  const { data: rhBalances } = useEmployeeAbsenceBalancesQuery(
    isRhLeave && selectedEmployeeId ? selectedEmployeeId : undefined,
  );
  const modulationRhRow = (rhBalances ?? []).find(
    (b) => b.type === "Récupération / modulation",
  );
  const hasJtcRh = (rhBalances ?? []).some((b) => b.type === "JTC");
  // Repos seniors (plasturgie) : la ligne de solde n'existe que si la case de
  // la société est allumée.
  const hasReposSeniorsRh = (rhBalances ?? []).some((b) => b.type === "Repos seniors");
  // Soldes qui jugent la pose d'un congé payé : ceux du salarié choisi pour la
  // RH, les siens pour un salarié.
  const soldesPose = isRhLeave ? (rhBalances ?? []) : balances;
  // Récupération : les heures de chaque jour choisi. Une journée vaut celles du
  // planning ce jour-là (3 h un mercredi court), comme au serveur.
  const ficheDuSalarie = employees.find((e) => e.id === selectedEmployeeId);
  const salarieDeLaPose = isRhMode ? selectedEmployeeId : myEmployeeProfile?.id;
  const joursDeLaPose = (selectedDays ?? []).map((d) => format(d, 'yyyy-MM-dd'));
  const moisALire =
    isOpen && salarieDeLaPose && priseEnHeures(absenceType) ? moisDesJours(joursDeLaPose) : [];
  const planningsLus = useQueries({
    queries: moisALire.map((mois) => ({
      queryKey: ['planning-de-la-recuperation', salarieDeLaPose, mois],
      queryFn: async () => {
        const [annee, numero] = mois.split('-').map(Number);
        const { data } = await getPlannedCalendar(salarieDeLaPose as string, annee, numero);
        return ((data?.calendrier_prevu ?? []) as JourPrevu[]);
      },
      staleTime: 30_000,
      retry: false,
    })),
  });
  const planningEnLecture = planningsLus.some((q) => q.isLoading);
  const planningParMois = Object.fromEntries(moisALire.map((mois, i) => [mois, planningsLus[i]?.data]));
  const heuresPrises = heuresDesJours(modePrise, joursDeLaPose, heuresParJour, (iso) =>
    // Au forfait jours, le planning est en jours : il ne dit pas les heures.
    heuresDeLaJournee(iso, ficheDuSalarie?.forfaitJours ? {} : planningParMois, ficheDuSalarie?.dureeHebdo),
  );
  // Forfait jours : pas d'heures, donc pas de compteur d'heures (le calendrier
  // ne propose déjà pas la récupération).
  const recuperationAuForfait = isRhLeave && Boolean(ficheDuSalarie?.forfaitJours);
  // Pose groupée : un nouveau congé saisi par la RH, hors fenêtre ouverte
  // depuis le calendrier d'un salarié.
  const poseGroupeePossible = isRhLeave && !enModification && salarieInitial === undefined;
  const enGroupe = poseGroupeePossible && plusieurs;
  const nomDuSalarie = (id: string) => {
    const e = employees.find((x) => x.id === id);
    return e ? nomAffiche(e) : "Salarié";
  };

  // Réinitialiser les états à l'ouverture du modal
  useEffect(() => {
    if (isOpen) {
      setAbsenceType(isRhArret ? "arret_maladie" : "");
      setEventSubtype("");
      setEvenementFamilialEvents([]);
      setSelectedDays([]);
      setDureeConge('journee');
      setDureesParJour({});
      setHeuresParJour({});
      setArretRange(undefined);
      setParentalDebut("");
      setParentalFin("");
      setComment("");
      setFile(null);
      setError("");
      setArretType("");
      setDateAccident("");
      setNoteNature(null);
      setSubrogation("societe");
      setPeriodeDu("");
      setPeriodeAu("");
      setNotePeriode(null);
      setPlusieurs(false);
      setSalariesChoisis([]);
      setRechercheSalarie("");
      setBilanGroupe(null);
      setModePrise('journee');
      if (isRhMode) {
        setSelectedEmployeeId(salarieInitial ?? "");
      }
      if (typeInitial) setAbsenceType(typeInitial);
      if (joursInitiaux?.length) setSelectedDays(joursInitiaux);
      if (debutArretInitial) setArretRange({ from: debutArretInitial, to: undefined });
      setConfirmArretOpen(false);
      if (enModification && absenceAModifier) {
        // Le congé à modifier, tel qu'il est : on change ses jours.
        const a = absenceAModifier;
        setModePrise(Object.keys(a.heures_par_jour ?? {}).length > 0 ? 'heures' : 'journee');
        setAbsenceType(
          estCongeParental(a) ? CHOIX_CONGE_PARENTAL : (a.type as AbsenceTypeValue),
        );
        if (estCongeParental(a)) {
          const bornes = bornesDesJours(a.selected_days);
          setParentalDebut(bornes?.debut ?? "");
          setParentalFin(bornes?.fin ?? "");
        }
        setEventSubtype(a.event_subtype ?? "");
        setSelectedEmployeeId(a.employee_id);
        setSelectedDays((a.selected_days ?? []).map((iso) => parseISO(String(iso).slice(0, 10))));
        const durees = dureesDuConge(a);
        setDureeConge(durees.duree);
        setDureesParJour(durees.exceptions);
        setHeuresParJour(
          Object.fromEntries(
            Object.entries(a.heures_par_jour ?? {}).map(([iso, h]) => [iso, String(h)]),
          ),
        );
        setComment(a.comment ?? "");
      }
    }
    // Ouverture seulement : l'absence à modifier est figée le temps de la fenêtre.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isOpen, isRhArret, isRhMode]);

  useEffect(() => {
    if (!isOpen || !isRhMode) {
      return;
    }
    setIsLoadingEmployees(true);
    // Un salarié sorti n'est plus proposé après le mois de paie de sa sortie
    // (retour du 10/11) ; ses congés passés restent dans l'historique.
    const { year, month } = moisDePaieRetenu() ?? moisDePaieParDefaut(new Date());
    fetchEmployees()
      .then((rows) =>
        setEmployees(
          rows
            .filter(
              (e) =>
                // Le salarié du congé modifié, ou celui du calendrier d'où l'on
                // vient, reste affiché même hors du mois de paie retenu.
                e.id === absenceAModifier?.employee_id ||
                (salarieInitial !== undefined && e.id === salarieInitial) ||
                filterEmployeesSaisissables([e], year, month).length > 0,
            )
            .map((e) => ({
            id: e.id,
            first_name: e.first_name,
            last_name: e.last_name,
            nom_usage: e.nom_usage ?? null,
            forfaitJours: isForfaitJour(e.statut, e.is_forfait_jour),
            dureeHebdo: e.duree_hebdomadaire ?? null,
          })),
        ),
      )
      .catch(() => setEmployees([]))
      .finally(() => setIsLoadingEmployees(false));
  }, [isOpen, isRhMode, absenceAModifier?.employee_id, salarieInitial]);

  useEffect(() => {
    if (!isArretPrincipalType(absenceType)) {
      setArretType("");
      setDateAccident("");
      setArretRange(undefined);
      return;
    }
    // Un type d'arrêt que la nature n'accepte pas (maladie → congé maternité,
    // maladie professionnelle → arrêt maladie) ne se garde pas : le serveur
    // refuserait la combinaison.
    const permis = TYPES_ARRET_PAR_NATURE[absenceType] ?? [];
    setArretType((courant) => (courant && !permis.includes(courant) ? "" : courant));
  }, [absenceType]);


  // Charger les événements familiaux quand on sélectionne ce type : ceux du
  // salarié choisi par la RH, sinon ceux du salarié connecté.
  useEffect(() => {
    if (isOpen && absenceType === 'evenement_familial') {
      if (!enModification) setEventSubtype('');
      if (isRhMode && !selectedEmployeeId) {
        setEvenementFamilialEvents([]);
        return;
      }
      setIsLoadingEvents(true);
      absencesApi.getEvenementsFamiliaux(isRhMode ? selectedEmployeeId : undefined)
        .then(res => setEvenementFamilialEvents(res.data.events || []))
        .catch(() => setEvenementFamilialEvents([]))
        .finally(() => setIsLoadingEvents(false));
    }
  }, [isOpen, absenceType, isRhMode, selectedEmployeeId, enModification]);

  const selectedDaysCount = selectedDays?.length ?? 0;
  // Jours cochés un par un, loin les uns des autres (02/12) : la fenêtre dit
  // que la période entre eux n'est pas prise. N'empêche pas l'envoi.
  const avertissementJoursEloignes = avertissementJoursIsoles(selectedDays);

  // Quotité demandée en jours : une demi-journée pèse 0,5. Les demi-journées
  // ne concernent que les congés payés, les RTT, les JTC et les congés sans solde.
  const typeAvecDemiJournees =
    absenceType === 'conge_paye' || absenceType === 'rtt' || absenceType === 'jtc' || absenceType === 'sans_solde';
  const demiActives = typeAvecDemiJournees
    ? demiJourneesDesJours(
        (selectedDays ?? []).map((day) => format(day, 'yyyy-MM-dd')),
        dureeConge,
        dureesParJour,
      )
    : {};
  const quotiteSelectionnee = (selectedDays ?? []).reduce(
    (acc, day) => acc + (demiActives[format(day, 'yyyy-MM-dd')] ? 0.5 : 1),
    0,
  );
  const formatJours = formatQuotiteJours;

  // Un arrêt (hors mi-temps thérapeutique : travail partiel) se saisit en
  // période calendaire « du … au … » — l'expansion en jours est serveur.
  // Le choix de la subrogation n'est affiché (et envoyé) que pour un arrêt
  // saisi par la RH, hors congé supplémentaire de naissance (pas de maintien).
  const subrogationVisible =
    isRhArret &&
    isArretPrincipalType(absenceType) &&
    arretType !== "conge_supplementaire_naissance";
  const isSaisiePeriode =
    isRhArret &&
    isArretPrincipalType(absenceType) &&
    arretType !== "mi_temps_therapeutique";
  const estChoixCongeParental = absenceType === CHOIX_CONGE_PARENTAL;

  const availableCongePayeDays = useMemo(
    () => getAvailableCongePayeDays(balances, pendingAbsences),
    [balances, pendingAbsences],
  );

  const cpBalanceExceeded =
    effectiveMode === "employee" &&
    absenceType === "conge_paye" &&
    quotiteSelectionnee > availableCongePayeDays;

  /** Les jours choisis, avec les mêmes plafonds au calendrier et par période. */
  const choisirJours = (dates: Date[] | undefined) => {
    // « Matin » ou « Après-midi » : chaque jour coché pèse une demi-journée.
    const poidsDuJour = dureeConge === 'journee' ? 1 : 0.5;
    if (!dates) { setSelectedDays([]); setError(""); return; }
    if (absenceType === 'evenement_familial' && eventSubtype) {
      const ev = evenementFamilialEvents.find(e => e.code === eventSubtype);
      if (ev && dates.length > ev.solde_restant) {
        const sorted = [...dates].sort((a, b) => a.getTime() - b.getTime());
        setSelectedDays(sorted.slice(0, ev.solde_restant));
        return;
      }
    }
    if (
      effectiveMode === "employee" &&
      absenceType === "conge_paye" &&
      dates.length * poidsDuJour > availableCongePayeDays
    ) {
      // ceil : un solde à 2,5 permet de cocher 3 jours dont
      // un en demi-journée ; la quotité finale est revérifiée
      // à la soumission (et côté serveur).
      const sorted = [...dates].sort((a, b) => a.getTime() - b.getTime());
      const capped = sorted.slice(0, Math.max(0, Math.ceil(availableCongePayeDays / poidsDuJour)));
      setSelectedDays(capped);
      setError(
        formatCongePayeInsufficientMessage(
          availableCongePayeDays,
          dates.length * poidsDuJour,
        ),
      );
      return;
    }
    setError("");
    setSelectedDays(dates);
  };

  /** Croix « Retirer » : enlève ce jour, avec sa demi-journée ou ses heures. */
  const retirerJour = (jour: Date) => {
    const iso = format(jour, 'yyyy-MM-dd');
    const sansCeJour = <V,>(parJour: Record<string, V>) =>
      Object.fromEntries(Object.entries(parJour).filter(([cle]) => cle !== iso)) as Record<string, V>;
    setError("");
    setNotePeriode(null);
    setSelectedDays((jours) => retirerUnJour(jours, jour));
    setDureesParJour(sansCeJour);
    setHeuresParJour(sansCeJour);
  };

  /** « Du … au … » : les jours ouvrés de la période s'ajoutent à la sélection. */
  const ajouterPeriode = () => {
    const estFerie = (d: Date) =>
      getObservedHolidayDayNumbers(d.getFullYear(), d.getMonth() + 1, observedHolidayIds).has(d.getDate());
    const periode = joursOuvresDeLaPeriode(periodeDu, periodeAu, estFerie);
    if (!periode) {
      setNotePeriode("Dates illisibles ou période de plus d’un an : vérifiez le « du » et le « au ».");
      return;
    }
    let jours = periode.jours;
    let notePassee = "";
    if (effectiveMode === "employee") {
      // Comme au calendrier : un salarié ne pose pas de jour passé.
      const aujourdhui = new Date();
      aujourdhui.setHours(0, 0, 0, 0);
      const avant = jours.length;
      jours = jours.filter((d) => d.getTime() >= aujourdhui.getTime());
      if (jours.length < avant) notePassee = " Les jours déjà passés ne sont pas ajoutés.";
    }
    setNotePeriode(phrasePeriodeAjoutee({ ...periode, jours }) + notePassee);
    if (jours.length > 0) choisirJours(ajouterLesJours(selectedDays ?? [], jours));
  };

  const doSubmit = async () => {
    if (estChoixCongeParental) {
      if (refusPeriodeCongeParental(parentalDebut, parentalFin)) return;
    } else if (isSaisiePeriode) {
      // Un seul clic dans le sélecteur de plage = arrêt d'un jour (to absent).
      if (!arretRange?.from) return;
    } else if (!selectedDays || selectedDays.length === 0) {
      return;
    }
    setError("");
    setIsLoading(true);

    try {
      let attachmentUrl: string | null = null;
      let filename: string | null = null;

      // Si un fichier est sélectionné, l'uploader d'abord
      if (file) {
        // 1. Obtenir l'URL d'upload
        const { path, signedURL } = await absencesApi.getUploadUrl(file.name);

        // 2. Uploader le fichier
        await absencesApi.uploadFile(signedURL, file);

        // 3. Conserver les informations pour la création de la demande
        attachmentUrl = path;
        filename = file.name;
      }

      const employeeId =
        isRhMode && selectedEmployeeId
          ? selectedEmployeeId
          : myEmployeeProfile?.id ?? user!.id;

      // Créer la demande d'absence avec ou sans justificatif
      const payload: absencesApi.AbsenceCreationPayload = {
        employee_id: employeeId,
        type: estChoixCongeParental
          ? "sans_solde"
          : (absenceType as absencesApi.AbsenceCreationPayload["type"]),
        comment: comment || null,
        attachment_url: attachmentUrl,
        filename: filename,
      };
      if (estChoixCongeParental) {
        payload.event_subtype = SOUS_TYPE_CONGE_PARENTAL;
        if (enModification) {
          // La modification remplace les jours : la période s'étend ici.
          payload.selected_days = joursDeLaPeriode(parentalDebut, parentalFin);
        } else {
          payload.date_debut = parentalDebut;
          payload.date_fin = parentalFin;
        }
      } else if (isSaisiePeriode && arretRange?.from) {
        // Période calendaire : le backend étend en jours, week-ends compris.
        payload.date_debut = format(arretRange.from, "yyyy-MM-dd");
        payload.date_fin = format(arretRange.to ?? arretRange.from, "yyyy-MM-dd");
      } else {
        payload.selected_days = (selectedDays ?? []).map((day) =>
          format(day, "yyyy-MM-dd"),
        );
      }
      if (absenceType === 'evenement_familial' && eventSubtype) {
        payload.event_subtype = eventSubtype;
      }
      if (isArretPrincipalType(absenceType)) {
        payload.arret_type = arretType as absencesApi.ArretType;
      }
      if (arretAvecDateAccident(absenceType) && dateAccident) {
        payload.date_accident = dateAccident;
      }
      if (subrogationVisible && subrogation !== "societe") {
        payload.subrogation_active = subrogation === "oui";
      }
      if (Object.keys(demiActives).length > 0) {
        payload.demi_journees = demiActives;
      }
      if (priseEnHeures(absenceType)) {
        const heures = heuresAEnvoyer(modePrise, heuresPrises);
        if (heures) payload.heures_par_jour = heures;
      }
      if (enGroupe) {
        // Un même congé pour chaque salarié coché : mêmes contrôles que la
        // création unitaire, résultat salarié par salarié.
        const { employee_id: _seul, ...commun } = payload;
        void _seul;
        const groupe = await absencesApi.createAbsenceRequestsBulk({
          ...commun,
          employee_ids: salariesChoisis,
        });
        void invaliderApresAbsence(queryClient);
        // La fenêtre reste ouverte sur le résultat ; « Fermer » rafraîchit l'écran.
        setBilanGroupe(
          bilanPoseGroupee(
            [...(groupe.data.resultats ?? [])].sort((a, b) =>
              compareTextes(nomDuSalarie(a.employee_id), nomDuSalarie(b.employee_id)),
            ),
            nomDuSalarie,
            groupe.data.notes ?? [],
          ),
        );
        return;
      }
      const reponse =
        enModification && absenceAModifier
          ? await absencesApi.modifierJoursAbsence(absenceAModifier.id, {
              selected_days: payload.selected_days ?? [],
              ...(payload.demi_journees ? { demi_journees: payload.demi_journees } : {}),
              ...(payload.heures_par_jour ? { heures_par_jour: payload.heures_par_jour } : {}),
              comment: payload.comment ?? null,
            })
          : await absencesApi.createAbsenceRequest(payload);
      const avertissement: string | undefined = reponse?.data?.avertissement ?? undefined;
      // Jours non posés (déjà posés, avant l'entrée), bulletin validé, mois
      // créé à compléter : dit sans bloquer (relecture du 04/12).
      const notes: string[] = reponse?.data?.notes ?? [];
      // Listes, calendriers, soldes et pastilles relisent tout de suite
      // (séance du 04/12 : « il y avait un délai »).
      void invaliderApresAbsence(queryClient);

      toast({
        title: "Succès",
        description: enModification
          ? "Le congé a été modifié : les anciens jours sont rendus au planning, les nouveaux posés."
          : isRhArret
            ? "L'arrêt a été enregistré."
            : isRhLeave
              ? "Le congé a été enregistré et validé."
              : "Votre demande d'absence a été soumise.",
      });
      if (avertissement) {
        toast({
          title: "Attention",
          description: `${avertissement}. Le congé est enregistré malgré tout.`,
          variant: "destructive",
        });
      }
      if (notes.length > 0) {
        toast({ title: "À savoir", description: notes.join(" ") });
      }
      onSuccess();
      onClose();
      setConfirmSansSoldeOpen(false);
      setConfirmArretOpen(false);
    } catch (err) {
      // L'erreur s'affiche dans la saisie : la confirmation se ferme pour la montrer.
      setConfirmArretOpen(false);
      const apiMessage = getApiErrorMessage(err);
      if (apiMessage) {
        setError(apiMessage);
      }
      toast({
        title: "Erreur",
        description: apiMessage ?? (
          isRhArret
            ? "Impossible d'enregistrer l'arrêt."
            : "Impossible de soumettre la demande."
        ),
        variant: "destructive",
      });
    } finally {
      setIsLoading(false);
    }
  };

  const handleSave = () => {
    if (enGroupe) {
      if (salariesChoisis.length === 0) {
        setError("Cochez au moins un salarié.");
        return;
      }
      const tropDeSalaries = refusTropDeSalaries(salariesChoisis.length);
      if (tropDeSalaries) {
        setError(tropDeSalaries);
        return;
      }
    } else if (isRhMode && !selectedEmployeeId) {
      setError("Veuillez sélectionner un employé.");
      return;
    }
    if (!absenceType) {
      setError("Veuillez sélectionner un type d'absence.");
      return;
    }
    if (absenceType === 'evenement_familial' && !eventSubtype) {
      setError("Veuillez sélectionner le type d'événement familial.");
      return;
    }
    if (isArretPrincipalType(absenceType) && !arretType) {
      setError("Veuillez sélectionner le type d'arrêt.");
      return;
    }
    if (estChoixCongeParental) {
      const refus = refusPeriodeCongeParental(parentalDebut, parentalFin);
      if (refus) {
        setError(refus);
        return;
      }
    } else if (isSaisiePeriode) {
      if (!arretRange?.from) {
        setError("Veuillez sélectionner la période d'arrêt (du … au …).");
        return;
      }
      if (arretAvecDateAccident(absenceType) && dateAccident) {
        const refus = refusDateAccident(dateAccident, format(arretRange.from, "yyyy-MM-dd"));
        if (refus) {
          setError(refus);
          return;
        }
      }
    } else if (!selectedDays || selectedDays.length === 0) {
      setError(
        isRhArret
          ? "Veuillez sélectionner au moins un jour d'arrêt."
          : "Veuillez sélectionner au moins un jour de congé.",
      );
      return;
    }

    if (absenceType === 'recuperation_modulation' && recuperationAuForfait && !enModification) {
      setError(PHRASE_RECUPERATION_AU_FORFAIT);
      return;
    }
    if (priseEnHeures(absenceType)) {
      if (modePrise === 'demi' && planningEnLecture) {
        setError('Le planning du salarié se charge : réessayez dans un instant.');
        return;
      }
      const refus = refusDePrise(heuresPrises);
      if (refus) {
        setError(refus);
        return;
      }
    }

    if (absenceType === "conge_paye") {
      const nbJours = quotiteSelectionnee;
      if (effectiveMode === "employee") {
        if (nbJours > availableCongePayeDays) {
          setError(formatCongePayeInsufficientMessage(availableCongePayeDays, nbJours));
          return;
        }
      } else if (!enGroupe) {
        if (rhBalances === undefined) {
          setError(
            "Les soldes du salarié ne sont pas encore chargés : patientez un instant, puis enregistrez de nouveau.",
          );
          return;
        }
        const cpBalance = soldesPose.find((b) => b.type === "Congés Payés");
        // En modification, les jours du congé d'origine sont rendus avant la pose.
        const rendus =
          enModification && absenceAModifier?.type === "conge_paye"
            ? Number(absenceAModifier.jours_payes ?? absenceAModifier.selected_days?.length ?? 0)
            : 0;
        const cpRestant =
          (typeof cpBalance?.remaining === "number" ? cpBalance.remaining : 0) + rendus;
        if (nbJours > cpRestant) {
          setConfirmSansSoldeOpen(true);
          return;
        }
      }
    }

    setError("");
    if (isSaisiePeriode && arretRange?.from) {
      // Double contrôle : salarié, nature et dates relus avant d'enregistrer
      // (l'arrêt part au bulletin et au signalement DSN).
      setConfirmArretOpen(true);
      return;
    }
    doSubmit();
  };

  const employeeAbsenceTypeLabels: Record<EmployeeRequestableAbsenceType, string> = {
    conge_paye: 'Congé Payé',
    rtt: 'RTT',
    jtc: 'JTC',
    repos_senior: 'Repos seniors',
    repos_compensateur: 'Repos Compensateur',
    recuperation_modulation: 'Récupération / modulation',
    evenement_familial: 'Événement Familial',
  };

  const modBalance = balances.find((b) => b.type === 'Récupération / modulation');
  const modRestant =
    typeof modBalance?.remaining === 'number' ? modBalance.remaining : 0;
  // Le JTC n'existe que chez les sociétés qui l'ont activé : sans compteur
  // remonté par l'API, on ne propose pas le type.
  const hasJtc = balances.some((b) => b.type === 'JTC');
  const hasReposSeniors = balances.some((b) => b.type === 'Repos seniors');

  const absenceTypeOptions: { value: AbsenceTypeValue; label: string }[] = isRhArret
    ? RH_ONLY_ABSENCE_TYPES.map((value) => ({
        value,
        label: RH_ARRET_TYPE_LABELS[value],
      }))
    : isRhLeave
      ? [
          { value: "conge_paye" as const, label: "Congé Payé" },
          { value: "rtt" as const, label: "RTT" },
          ...(hasJtcRh ? [{ value: "jtc" as const, label: "JTC" }] : []),
          ...(hasReposSeniorsRh
            ? [{ value: "repos_senior" as const, label: "Repos seniors" }]
            : []),
          { value: "repos_compensateur" as const, label: "Repos Compensateur" },
          // Récupération des heures sup mises au compteur : la ligne de solde
          // n'existe que si la société met ses heures sup au compteur.
          ...(modulationRhRow && !(recuperationAuForfait && absenceType !== "recuperation_modulation")
            ? [
                {
                  value: "recuperation_modulation" as const,
                  label: "Récupération / modulation",
                },
              ]
            : []),
          { value: "evenement_familial" as const, label: "Événement Familial" },
          { value: "sans_solde" as const, label: "Congé sans solde" },
          { value: CHOIX_CONGE_PARENTAL, label: LIBELLE_CONGE_PARENTAL },
        ]
      : EMPLOYEE_REQUESTABLE_ABSENCE_TYPES.filter(
          (value) =>
            (value !== "recuperation_modulation" || modRestant > 0) &&
            (value !== "jtc" || hasJtc) &&
            (value !== "repos_senior" || hasReposSeniors),
        ).map((value) => ({
          value,
          label: employeeAbsenceTypeLabels[value],
        }));

  // Pose groupée : les types qui ne dépendent pas du salarié (soldes,
  // événements familiaux) ; un pont se pose en congés payés.
  const TYPES_POSE_GROUPEE: readonly string[] = ["conge_paye", "rtt", "sans_solde"];
  const optionsDeType = enGroupe
    ? absenceTypeOptions.filter((o) => TYPES_POSE_GROUPEE.includes(String(o.value)))
    : absenceTypeOptions;

  const dialogTitle = enModification
    ? "Modifier le congé"
    : isRhArret
      ? "Enregistrer un arrêt"
      : isRhLeave
        ? "Nouveau congé"
        : "Faire une demande d'absence";

  const dialogDescription = enModification
    ? "Changez les jours ou la demi-journée. Les anciens jours sont rendus au planning ; les nouveaux passent par les mêmes contrôles qu'une saisie. Si la modification est refusée, le congé d'origine reste tel quel."
    : isRhArret
      ? "Saisie directe par les RH — l'arrêt est enregistré immédiatement, sans demande du salarié."
      : isRhLeave
        ? "Saisie directe par les RH — le congé est enregistré et validé immédiatement."
        : "Sélectionnez un type et choisissez les jours dans le calendrier.";

  const submitLabel = enModification
    ? "Enregistrer la modification"
    : isRhArret
      ? "Enregistrer l'arrêt"
      : isRhLeave
        ? "Enregistrer le congé"
        : "Soumettre la demande";

  const cpBalance = soldesPose.find((b) => b.type === "Congés Payés");
  const cpRestant = typeof cpBalance?.remaining === "number" ? cpBalance.remaining : 0;
  const prenomSalarie =
    employees.find((e) => e.id === selectedEmployeeId)?.first_name ?? "le salarié";
  const salarieChoisi = employees.find((e) => e.id === selectedEmployeeId);
  const nomCompletSalarie = salarieChoisi
    ? displayNamePrenomNom(salarieChoisi)
    : "Salarié non trouvé dans la liste";
  const natureArret = [
    (RH_ARRET_TYPE_LABELS as Record<string, string>)[absenceType] ?? "",
    arretType ? libelleTypeArret(arretType) : "",
  ]
    .filter(Boolean)
    .join(" — ");

  // Avertissement de solde (RH) : affiché dans la fenêtre dès que les jours
  // choisis dépassent le solde, avant d'enregistrer. Le serveur enregistre
  // malgré tout pour la RH.
  const avertissementSolde = (() => {
    if (!isRhLeave || !selectedEmployeeId) return null;
    if (absenceType === "rtt") {
      const reste = soldesPose.find((b) => b.type === "RTT")?.remaining;
      if (typeof reste !== "number") return null;
      return avertissementSoldeInsuffisantRh({
        type: "rtt",
        prenom: prenomSalarie,
        solde: reste,
        demande: quotiteSelectionnee,
      });
    }
    if (absenceType === "repos_compensateur" && selectedDaysCount > 0) {
      const reste = soldesPose.find((b) => b.type === "Repos compensateur")?.remaining;
      if (typeof reste !== "number") return null;
      return avertissementSoldeInsuffisantRh({
        type: "repos_compensateur",
        prenom: prenomSalarie,
        solde: reste,
        demande: modePrise === 'journee' ? 0 : totalDesHeures(heuresPrises),
        joursSansHeures: modePrise === 'journee' ? selectedDaysCount : 0,
      });
    }
    return null;
  })();

  return (
    <Dialog open={isOpen} onOpenChange={onClose}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{dialogTitle}</DialogTitle>
          <DialogDescription>{dialogDescription}</DialogDescription>
        </DialogHeader>

        {bilanGroupe ? (
          <div className="space-y-3 py-2 text-sm" data-testid="bilan-pose-groupee">
            <p className="font-medium">{bilanGroupe.titre}</p>
            {bilanGroupe.refuses.length > 0 && (
              <div className="space-y-1 rounded-md border border-destructive/30 bg-destructive/5 p-2">
                <p className="text-xs font-medium text-destructive">Refusés, rien n’est posé pour eux :</p>
                <ul className="space-y-0.5">
                  {bilanGroupe.refuses.map((r) => (
                    <li key={r.nom + r.raison}>
                      <span className="font-medium">{r.nom}</span> : {r.raison}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {bilanGroupe.enAttente.length > 0 && (
              <div className="space-y-1 rounded-md border border-destructive/30 bg-destructive/5 p-2">
                <p className="text-xs font-medium text-destructive">
                  Restés en attente, à valider ou refuser dans Gestion des congés :
                </p>
                <ul className="space-y-0.5">
                  {bilanGroupe.enAttente.map((r) => (
                    <li key={r.nom + r.raison}>
                      <span className="font-medium">{r.nom}</span> : {r.raison}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {bilanGroupe.dejaPoses.length > 0 && (
              <div className="space-y-1 rounded-md border p-2">
                <p className="text-xs font-medium text-muted-foreground">
                  Déjà posés, rien de plus n’est posé pour eux :
                </p>
                <ul className="space-y-0.5">
                  {bilanGroupe.dejaPoses.map((r) => (
                    <li key={r.nom + r.raison}>
                      <span className="font-medium">{r.nom}</span> : {r.raison}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {bilanGroupe.avertissements.length > 0 && (
              <div className="space-y-1 rounded-md border border-amber-200 bg-amber-50 p-2 text-amber-900 dark:border-amber-900 dark:bg-amber-950/30 dark:text-amber-100">
                <p className="text-xs font-medium">Posés malgré un avertissement :</p>
                <ul className="space-y-0.5">
                  {bilanGroupe.avertissements.map((a) => (
                    <li key={a.nom + a.texte}>
                      <span className="font-medium">{a.nom}</span> : {a.texte}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {bilanGroupe.notes.length > 0 && (
              <div className="space-y-1 rounded-md border p-2">
                <p className="text-xs font-medium text-muted-foreground">À savoir :</p>
                <ul className="space-y-0.5">
                  {bilanGroupe.notes.map((n) => (
                    <li key={n.nom + n.texte}>
                      <span className="font-medium">{n.nom}</span> : {n.texte}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            {bilanGroupe.notesGenerales.map((texte) => (
              <p key={texte} className="text-xs text-muted-foreground">{texte}</p>
            ))}
            {bilanGroupe.crees.length > 0 && (
              <div className="space-y-1">
                <p className="text-xs font-medium text-muted-foreground">Posés et validés :</p>
                <p>{bilanGroupe.crees.join(", ")}</p>
              </div>
            )}
          </div>
        ) : (
        <div className="space-y-4 py-4">
          {isRhMode ? (
            <div className="grid gap-2">
              <div className="flex items-center justify-between gap-2">
                <Label htmlFor="absence-employee">{enGroupe ? "Salariés" : "Employé"}</Label>
                {poseGroupeePossible && (
                  <label className="flex cursor-pointer items-center gap-1.5 text-xs text-muted-foreground">
                    <Checkbox
                      checked={plusieurs}
                      onCheckedChange={(v) => {
                        setError("");
                        setPlusieurs(v === true);
                        if (v === true && selectedEmployeeId) setSalariesChoisis([selectedEmployeeId]);
                        // Un type propre à un salarié (événement familial…) ne se pose pas à plusieurs.
                        if (v === true && absenceType && !TYPES_POSE_GROUPEE.includes(String(absenceType))) {
                          setAbsenceType("");
                        }
                      }}
                      data-testid="pose-plusieurs-salaries"
                    />
                    Plusieurs salariés
                  </label>
                )}
              </div>
              {isLoadingEmployees ? (
                <p className="flex items-center gap-2 text-sm text-muted-foreground">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Chargement des employés…
                </p>
              ) : enGroupe ? (
                <div className="space-y-1.5 rounded-md border p-2" data-testid="choix-des-salaries">
                  <Input
                    className="h-8"
                    placeholder="Rechercher un salarié"
                    value={rechercheSalarie}
                    onChange={(e) => setRechercheSalarie(e.target.value)}
                  />
                  {(() => {
                    const terme = rechercheSalarie
                      .trim()
                      .toLowerCase()
                      .normalize("NFD")
                      .replace(/[\u0300-\u036f]/g, "");
                    const visibles = employees.filter((e) =>
                      searchableName(e)
                        .toLowerCase()
                        .normalize("NFD")
                        .replace(/[\u0300-\u036f]/g, "")
                        .includes(terme),
                    );
                    return (
                      <>
                        <div className="flex items-center justify-between text-xs text-muted-foreground">
                          <span>
                            {salariesChoisis.length === 0
                              ? "Aucun salarié coché"
                              : `${salariesChoisis.length} ${accord(salariesChoisis.length, "salarié coché", "salariés cochés")}`}
                          </span>
                          <span className="flex gap-2">
                            <button
                              type="button"
                              className="underline"
                              onClick={() =>
                                setSalariesChoisis((avant) => [
                                  ...new Set([...avant, ...visibles.map((e) => e.id)]),
                                ])
                              }
                            >
                              Tout cocher
                            </button>
                            <button type="button" className="underline" onClick={() => setSalariesChoisis([])}>
                              Tout décocher
                            </button>
                          </span>
                        </div>
                        <div className="max-h-44 space-y-0.5 overflow-y-auto">
                          {visibles.length === 0 ? (
                            <p className="px-1 py-2 text-xs text-muted-foreground">Aucun salarié ne correspond.</p>
                          ) : (
                            visibles.map((salarie) => (
                              <label key={salarie.id} className="flex cursor-pointer items-center gap-2 rounded px-1 py-0.5 text-sm hover:bg-muted/50">
                                <Checkbox
                                  checked={salariesChoisis.includes(salarie.id)}
                                  onCheckedChange={(v) =>
                                    setSalariesChoisis((avant) =>
                                      v === true
                                        ? [...new Set([...avant, salarie.id])]
                                        : avant.filter((id) => id !== salarie.id),
                                    )
                                  }
                                />
                                {nomAffiche(salarie)}
                              </label>
                            ))
                          )}
                        </div>
                        <p className="text-xs text-muted-foreground">
                          Le même congé est posé et validé pour chaque salarié coché, avec les mêmes contrôles
                          que pour un seul. Un congé payé au-delà du solde est posé quand même (solde négatif).
                          Le résultat dit, salarié par salarié, ce qui est posé ou refusé.
                        </p>
                      </>
                    );
                  })()}
                </div>
              ) : (
                <Select
                  value={selectedEmployeeId || ""}
                  onValueChange={setSelectedEmployeeId}
                  disabled={enModification}
                >
                  <SelectTrigger id="absence-employee">
                    <SelectValue placeholder="Sélectionner un employé…" />
                  </SelectTrigger>
                  <SelectContent>
                    {employees.map((salarie) => (
                      <SelectItem key={salarie.id} value={salarie.id}>
                        {nomAffiche(salarie)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )}
            </div>
          ) : null}

          <div className="grid gap-2">
            <Label htmlFor="absence-type">
              {isRhArret ? "Nature de l'arrêt" : "Type d'absence"}
            </Label>
            <Select
              value={absenceType}
              onValueChange={(value: AbsenceTypeValue) => {
                setError("");
                setAbsenceType(value);
                const retire =
                  isArretPrincipalType(value) &&
                  Boolean(arretType) &&
                  !(TYPES_ARRET_PAR_NATURE[value] ?? []).includes(arretType);
                setNoteNature(
                  retire ? { sorte: "retire", texte: phraseTypeArretRetire(arretType, value) } : null,
                );
              }}
              disabled={enModification}
            >
              <SelectTrigger id="absence-type"><SelectValue placeholder="Sélectionner un type..." /></SelectTrigger>
              <SelectContent>
                {optionsDeType.map((opt) => (
                  <SelectItem key={opt.value} value={opt.value}>
                    {opt.label}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            {!isRhArret && soldesPose.length > 0 && absenceType && (
              <BalanceHint
                absenceType={absenceType}
                balances={soldesPose}
                pendingAbsences={pendingAbsences}
              />
            )}
            {avertissementSolde && (
              <p role="alert" className="text-xs font-medium text-destructive">
                {avertissementSolde}
              </p>
            )}
            {isRhLeave &&
              absenceType === "recuperation_modulation" &&
              typeof modulationRhRow?.remaining === "number" && (
                <p className="text-xs text-muted-foreground">
                  Solde du compteur de récupération : {modulationRhRow.remaining.toFixed(1)} h. Le
                  salaire est maintenu.
                </p>
              )}
            {isRhLeave &&
              absenceType === "recuperation_modulation" &&
              typeof modulationRhRow?.remaining === "number" &&
              !recuperationAuForfait &&
              (modulationRhRow.remaining <= 0 ||
                totalDesHeures(heuresPrises) > modulationRhRow.remaining) && (
                <p
                  data-testid="recup-compteur-negatif"
                  className="text-xs font-medium text-amber-700 dark:text-amber-400"
                >
                  {modulationRhRow.remaining <= 0
                    ? "Le compteur est vide"
                    : "Le compteur ne suffit pas"}{" "}
                  : la récupération s’enregistre quand même, le salaire est maintenu et le
                  compteur passe en négatif.
                  {modulationRhRow.remaining <= 0 &&
                    " Un solde dans l’ancien logiciel ? Saisissez-le : Temps de travail & HS, Compteur récup, « Solde initial »."}
                </p>
              )}
            {recuperationAuForfait && modulationRhRow && (
              <p
                data-testid="recuperation-au-forfait"
                className={cn(
                  "text-xs",
                  absenceType === "recuperation_modulation"
                    ? "font-medium text-destructive"
                    : "text-muted-foreground",
                )}
              >
                {PHRASE_RECUPERATION_AU_FORFAIT}
              </p>
            )}
            {isRhLeave &&
              absenceType === "recuperation_modulation" &&
              rhBalances !== undefined &&
              !modulationRhRow && (
                <p role="alert" className="text-xs font-medium text-destructive">
                  Cette société n’a pas de compteur de récupération : activez-le dans
                  Paramètres de la société, Paie, Heures supplémentaires.
                </p>
              )}
          </div>

          {isArretPrincipalType(absenceType) && (
            <div className="grid gap-2">
              <Label htmlFor="arret-type">Type d&apos;arrêt</Label>
              <Select
                value={arretType || ""}
                onValueChange={(v) => {
                  const suivant = v as absencesApi.ArretType;
                  // Basculement période ↔ jour par jour (mi-temps) : purger la
                  // sélection de l'autre mode, sinon une plage devenue
                  // invisible resurgirait telle quelle à l'enregistrement.
                  const bascule =
                    (suivant === "mi_temps_therapeutique") !==
                    (arretType === "mi_temps_therapeutique");
                  if (bascule) {
                    setSelectedDays([]);
                    setArretRange(undefined);
                  }
                  setError("");
                  setArretType(suivant);
                  // « Maladie professionnelle » choisie sous « Arrêt maladie » :
                  // la nature suit le type, et la fenêtre le dit.
                  const nature = natureAccordeeAuTypeArret(absenceType, suivant);
                  if (nature !== absenceType) {
                    setAbsenceType(nature as AbsenceTypeValue);
                    // La date d'un accident du travail n'est pas la première
                    // constatation d'une maladie professionnelle (ni l'inverse).
                    // Une date restée d'une nature sans date (champ caché) est
                    // vidée aussi ; seule une date affichée est annoncée.
                    const dateVidee = arretAvecDateAccident(absenceType) && Boolean(dateAccident);
                    setDateAccident("");
                    setNoteNature({ sorte: "reglee", texte: phraseNatureReglee(nature, { dateVidee }) });
                  } else {
                    setNoteNature(null);
                  }
                }}
              >
                <SelectTrigger id="arret-type">
                  <SelectValue placeholder="Sélectionner le type d'arrêt…" />
                </SelectTrigger>
                <SelectContent>
                  {typesArretProposes(absenceType).map((t) => (
                    <SelectItem key={t.value} value={t.value}>
                      {t.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {noteNature?.sorte === "reglee" && (
                <p data-testid="nature-reglee" role="status" className="text-xs font-medium text-foreground">
                  {noteNature.texte}
                </p>
              )}
              {noteNature?.sorte === "retire" && (
                <p
                  data-testid="type-arret-retire"
                  role="status"
                  className="text-xs font-medium text-amber-700 dark:text-amber-400"
                >
                  {noteNature.texte}
                </p>
              )}
              {arretType === "conge_supplementaire_naissance" && (
                <p className="text-xs text-muted-foreground">
                  À saisir sous la nature du congé de naissance déjà pris : 1 ou 2 mois, fractionnable en 2 fois 1 mois. Pas de salaire ni de maintien : la CPAM indemnise le salarié. Le jour du signalement DSN, déposez aussi le formulaire de demande en PDF sur le compte employeur Net-entreprises.
                </p>
              )}
            </div>
          )}

          {subrogationVisible && (
            <div className="grid gap-2">
              <Label htmlFor="subrogation-arret">Subrogation</Label>
              <Select value={subrogation} onValueChange={(v) => setSubrogation(v as ChoixSubrogation)}>
                <SelectTrigger id="subrogation-arret"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="societe">
                    {phraseSubrogationDeLaSociete(reglageMaintien.data?.subrogation_mode)}
                  </SelectItem>
                  <SelectItem value="oui">Oui : la CPAM verse les IJ à la société</SelectItem>
                  <SelectItem value="non">Non : la CPAM verse les IJ au salarié</SelectItem>
                </SelectContent>
              </Select>
              <p className="text-xs text-muted-foreground">
                Avec la subrogation, la société avance le salaire et reçoit les IJ. Sans elle, le salarié
                vous transmet ses IJ et vous les saisissez dans Arrêts &amp; IJ.
              </p>
            </div>
          )}

          {arretAvecDateAccident(absenceType) && (
            <div className="grid gap-2">
              <Label htmlFor="date-accident">Date de l&apos;accident ou de la première constatation</Label>
              <Input
                id="date-accident"
                type="date"
                value={dateAccident}
                onChange={(e) => setDateAccident(e.target.value)}
              />
              <p className="text-xs text-muted-foreground">
                Si vous la laissez vide, Martine prendra le premier jour d&apos;arrêt et le signalera avant le dépôt.
              </p>
            </div>
          )}

          {absenceType === 'evenement_familial' && (
            <div className="grid gap-2">
              <Label htmlFor="event-subtype">Type d'événement</Label>
              {isLoadingEvents ? (
                <p className="text-sm text-muted-foreground flex items-center gap-2"><Loader2 className="h-4 w-4 animate-spin" /> Chargement...</p>
              ) : evenementFamilialEvents.length === 0 ? (
                <p className="text-sm text-muted-foreground">{isRhMode && !selectedEmployeeId ? "Choisissez d'abord le salarié." : "Aucun événement familial disponible pour ce salarié."}</p>
              ) : (
                <>
                  <Select value={eventSubtype} onValueChange={(v) => { setEventSubtype(v); setSelectedDays([]); }}>
                    <SelectTrigger id="event-subtype"><SelectValue placeholder="Sélectionner l'événement..." /></SelectTrigger>
                    <SelectContent>
                      {evenementFamilialEvents.map(ev => (
                        <SelectItem key={ev.code} value={ev.code}>
                          {ev.libelle} ({ev.solde_restant} j restant{ev.solde_restant > 1 ? 's' : ''}{ev.cycles_completed ? ` · consommé ${ev.cycles_completed}×` : ''})
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  {eventSubtype && (() => {
                    const ev = evenementFamilialEvents.find(e => e.code === eventSubtype);
                    if (!ev) return null;
                    const nbSelected = selectedDays?.length ?? 0;
                    const restantApresSelection = ev.solde_restant - nbSelected;
                    return (
                      <p className="text-xs text-muted-foreground">
                        Quota : {ev.duree_jours} j. Restant : {restantApresSelection} j.
                        {ev.cycles_completed ? <span className="ml-1 text-muted-foreground/80">· Consommé entièrement {ev.cycles_completed}×</span> : null}
                      </p>
                    );
                  })()}
                </>
              )}
            </div>
          )}

          {estChoixCongeParental && (
            <div className="grid gap-2" data-testid="periode-conge-parental">
              <div className="grid grid-cols-2 gap-2">
                <div className="grid gap-1">
                  <Label htmlFor="conge-parental-debut">Premier jour</Label>
                  <Input
                    id="conge-parental-debut"
                    type="date"
                    value={parentalDebut}
                    onChange={(e) => {
                      setError("");
                      setParentalDebut(e.target.value);
                    }}
                  />
                </div>
                <div className="grid gap-1">
                  <Label htmlFor="conge-parental-fin">Fin prévue</Label>
                  <Input
                    id="conge-parental-fin"
                    type="date"
                    value={parentalFin}
                    onChange={(e) => {
                      setError("");
                      setParentalFin(e.target.value);
                    }}
                  />
                </div>
              </div>
              <p className="text-xs text-muted-foreground">
                Congé parental à temps plein : le contrat est suspendu, le salaire n&apos;est pas versé
                et aucun congé payé n&apos;est acquis. La DSN le déclare en suspension 632. Pour une
                prolongation, posez un nouveau congé à la suite ; pour une reprise anticipée,
                modifiez la fin prévue. Un congé parental à temps partiel ne se saisit pas ici : il
                réduit l&apos;horaire du contrat.
              </p>
            </div>
          )}

          {priseEnHeures(absenceType) && (
            <ChoixDePrise
              choix={MODES_PRISE}
              mode={modePrise}
              onChange={(mode) => {
                setError("");
                setModePrise(mode);
              }}
            />
          )}

          {typeAvecDemiJournees && (
            <ChoixDePrise
              choix={DUREES_DU_JOUR}
              mode={dureeConge}
              onChange={(duree) => {
                // Le bouton vaut pour tous les jours, ceux changés un par un compris.
                setError("");
                setDureeConge(duree);
                setDureesParJour({});
              }}
            />
          )}

          {!estChoixCongeParental && (
          <div className="grid gap-2">
            <Label>{isRhArret ? "Période d'arrêt" : "Jours demandés"}</Label>
            <Popover>
              <PopoverTrigger asChild>
                <Button
                  variant="outline"
                  className={cn(
                    "justify-start text-left font-normal",
                    (isSaisiePeriode ? !arretRange?.from : !selectedDaysCount) &&
                      "text-muted-foreground",
                  )}
                >
                  <CalendarIcon className="mr-2 h-4 w-4" />
                  {isSaisiePeriode
                    ? arretRange?.from
                      ? formatPeriodeArret(
                          arretRange.from,
                          arretRange.to ?? arretRange.from,
                        )
                      : "Cliquez pour choisir la période"
                    : selectedDaysCount > 0
                      ? `${formatJours(quotiteSelectionnee)} jour${quotiteSelectionnee > 1 ? "s" : ""} sélectionné${quotiteSelectionnee > 1 ? "s" : ""}`
                      : isRhArret
                        ? "Cliquez pour choisir la période"
                        : "Cliquez pour choisir les dates"}
                </Button>
              </PopoverTrigger>
              <PopoverContent className="w-auto p-0" align="start">
                {isSaisiePeriode ? (
                  <Calendar
                    mode="range"
                    selected={arretRange}
                    onSelect={(range) => {
                      setError("");
                      setArretRange(range);
                    }}
                    numberOfMonths={2}
                    defaultMonth={arretRange?.from}
                    initialFocus
                    locale={fr}
                  />
                ) : (
                <Calendar
                  mode="multiple"
                  selected={selectedDays}
                  onSelect={(dates) => choisirJours(dates)}
                  initialFocus
                  locale={fr}
                  disabled={effectiveMode === "employee" ? { before: new Date() } : undefined}
                />
                )}
              </PopoverContent>
            </Popover>
            {!isSaisiePeriode && (
              <div className="grid gap-1" data-testid="periode-du-au">
                <div className="flex flex-wrap items-end gap-2">
                  <div className="grid gap-0.5">
                    <Label htmlFor="periode-du" className="text-xs text-muted-foreground">Du</Label>
                    <Input
                      id="periode-du"
                      type="date"
                      className="h-8 w-36"
                      value={periodeDu}
                      onChange={(e) => {
                        setPeriodeDu(e.target.value);
                        setNotePeriode(null);
                      }}
                    />
                  </div>
                  <div className="grid gap-0.5">
                    <Label htmlFor="periode-au" className="text-xs text-muted-foreground">Au</Label>
                    <Input
                      id="periode-au"
                      type="date"
                      className="h-8 w-36"
                      value={periodeAu}
                      onChange={(e) => {
                        setPeriodeAu(e.target.value);
                        setNotePeriode(null);
                      }}
                    />
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    className="h-8"
                    disabled={!periodeDu}
                    onClick={ajouterPeriode}
                  >
                    Ajouter ces jours
                  </Button>
                </div>
                <p role="status" className="text-xs text-muted-foreground" data-testid="note-periode">
                  {notePeriode ??
                    "Ou une période : les jours du lundi au vendredi s’ajoutent, hors fériés ; retirez ensuite un jour avec sa croix."}
                </p>
              </div>
            )}
            {!isSaisiePeriode && avertissementJoursEloignes && (
              <p
                role="status"
                data-testid="avertissement-jours-isoles"
                className="text-xs font-medium text-amber-700 dark:text-amber-400"
              >
                {avertissementJoursEloignes}
              </p>
            )}
            {!isSaisiePeriode && remarqueJoursInitiaux && (
              <p
                role="status"
                data-testid="jours-deja-pris-retires"
                className="text-xs font-medium text-amber-700 dark:text-amber-400"
              >
                {remarqueJoursInitiaux}
              </p>
            )}
            {priseEnHeures(absenceType) && (selectedDays?.length ?? 0) > 0 && (
              <JoursDeRecuperation
                mode={modePrise}
                jours={selectedDays ?? []}
                heures={heuresPrises}
                tapees={heuresParJour}
                journeeEnHeures={absenceType === 'recuperation_modulation'}
                onTaper={(iso, valeur) => {
                  setError('');
                  setHeuresParJour((prev) => ({ ...prev, [iso]: valeur }));
                }}
                croix={(jour) => <BoutonRetirerJour jour={jour} onRetirer={retirerJour} />}
              />
            )}
            {typeAvecDemiJournees && (selectedDays?.length ?? 0) > 0 && (
              <div className="space-y-1 rounded-md border p-2">
                {selectedDaysCount > 1 && (
                  <p className="text-xs text-muted-foreground">
                    Un jour différent des autres ? Changez-le dans sa ligne.
                  </p>
                )}
                {[...(selectedDays ?? [])]
                  .sort((a, b) => a.getTime() - b.getTime())
                  .map((day) => {
                    const iso = format(day, 'yyyy-MM-dd');
                    const valeur = dureeDuJour(iso, dureeConge, dureesParJour);
                    return (
                      <div
                        key={iso}
                        className="flex items-center justify-between gap-2"
                      >
                        <span className="text-sm capitalize">
                          {format(day, 'EEEE d MMMM', { locale: fr })}
                        </span>
                        <span className="flex items-center gap-1">
                          <Select
                            value={valeur}
                            onValueChange={(v) => {
                              // Une demi-journée peut faire repasser la quotité
                              // sous le solde : l'erreur affichée est périmée.
                              setError('');
                              setDureesParJour((prev) => ({ ...prev, [iso]: v as DureeDuJour }));
                            }}
                          >
                            <SelectTrigger className="h-8 w-40">
                              <SelectValue />
                            </SelectTrigger>
                            <SelectContent>
                              {DUREES_DU_JOUR.map(({ valeur: v, libelle }) => (
                                <SelectItem key={v} value={v}>{libelle}</SelectItem>
                              ))}
                            </SelectContent>
                          </Select>
                          <BoutonRetirerJour jour={day} onRetirer={retirerJour} />
                        </span>
                      </div>
                    );
                  })}
                <p className="text-xs text-muted-foreground">
                  {absenceType === 'sans_solde'
                    ? 'Une demi-journée compte 0,5 jour sur la paie.'
                    : 'Une demi-journée compte 0,5 jour sur le solde et la paie.'}
                </p>
              </div>
            )}
            {!isSaisiePeriode &&
              !typeAvecDemiJournees &&
              !priseEnHeures(absenceType) &&
              selectedDaysCount > 0 && (
                <div className="space-y-1 rounded-md border p-2" data-testid="jours-choisis">
                  <p className="text-xs text-muted-foreground">Jours choisis :</p>
                  <div className="max-h-56 overflow-y-auto">
                    {[...(selectedDays ?? [])]
                      .sort((a, b) => a.getTime() - b.getTime())
                      .map((day) => (
                        <div
                          key={format(day, 'yyyy-MM-dd')}
                          className="flex items-center justify-between gap-2"
                        >
                          <span className="text-sm capitalize">
                            {format(day, 'EEEE d MMMM', { locale: fr })}
                          </span>
                          <BoutonRetirerJour jour={day} onRetirer={retirerJour} />
                        </div>
                      ))}
                  </div>
                </div>
              )}
          </div>

          )}

          <div className="grid gap-2">
            <Label htmlFor="attachment">
              {isRhArret ? "Certificat médical (facultatif)" : "Justificatif (facultatif)"}
            </Label>
            <Input
              id="attachment"
              type="file"
              accept="image/*,application/pdf"
              onChange={e => setFile(e.target.files ? e.target.files[0] : null)}
            />
            {file && <p className="text-xs text-muted-foreground">Fichier sélectionné : {file.name}</p>}
          </div>

          <div className="grid gap-2">
            <Label htmlFor="comment">Commentaire (facultatif)</Label>
            <Textarea
              id="comment"
              placeholder={
                isRhArret
                  ? "Ex. certificat reçu par mail, prolongation…"
                  : isRhLeave
                    ? "Note pour le circuit de validation…"
                    : "Ajoutez un message pour votre manager…"
              }
              value={comment}
              onChange={(e) => setComment(e.target.value)}
            />
          </div>

          {error && <p className="text-sm text-destructive">{error}</p>}
        </div>
        )}

        <DialogFooter>
          {bilanGroupe ? (
            <Button
              onClick={() =>
                bilanGroupe.crees.length + bilanGroupe.enAttente.length > 0 ? onSuccess() : onClose()
              }
              data-testid="fermer-bilan-pose-groupee"
            >
              Fermer
            </Button>
          ) : (
            <>
              <Button variant="ghost" onClick={onClose}>Annuler</Button>
              <Button onClick={handleSave} disabled={isLoading || cpBalanceExceeded}>
                {isLoading && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                {enGroupe && salariesChoisis.length > 0
                  ? `Poser pour ${salariesChoisis.length} ${accord(salariesChoisis.length, "salarié")}`
                  : submitLabel}
              </Button>
            </>
          )}
        </DialogFooter>
      </DialogContent>

      <AlertDialog open={confirmArretOpen} onOpenChange={(o) => !isLoading && setConfirmArretOpen(o)}>
        <AlertDialogContent data-testid="confirmation-arret">
          <AlertDialogHeader>
            <AlertDialogTitle>Vérifiez l&apos;arrêt avant de l&apos;enregistrer</AlertDialogTitle>
            <AlertDialogDescription asChild>
              <div className="space-y-2 text-sm text-muted-foreground">
                <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-foreground">
                  <dt className="text-muted-foreground">Salarié</dt>
                  <dd className="font-medium">{nomCompletSalarie}</dd>
                  <dt className="text-muted-foreground">Nature</dt>
                  <dd className="font-medium">{natureArret}</dd>
                  <dt className="text-muted-foreground">Période</dt>
                  <dd className="font-medium" data-testid="recapitulatif-periode-arret">
                    {arretRange?.from
                      ? periodeArretEnToutesLettres(arretRange.from, arretRange.to ?? arretRange.from)
                      : ""}
                  </dd>
                </dl>
                <p>Ces dates partent au bulletin et au signalement d&apos;arrêt en DSN.</p>
              </div>
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={isLoading}>Corriger les dates</AlertDialogCancel>
            <AlertDialogAction
              onClick={(e) => {
                e.preventDefault();
                void doSubmit();
              }}
              disabled={isLoading}
            >
              {isLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : "Enregistrer l'arrêt"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog open={confirmSansSoldeOpen} onOpenChange={setConfirmSansSoldeOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Attention — congé au-delà du solde</AlertDialogTitle>
            <AlertDialogDescription>
              {formatCongeSansSoldeRh(prenomSalarie, cpRestant, quotiteSelectionnee)}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Annuler</AlertDialogCancel>
            <AlertDialogAction onClick={(e) => { e.preventDefault(); doSubmit(); }} disabled={isLoading}>
              {isLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : "Confirmer"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Dialog>
  );
}