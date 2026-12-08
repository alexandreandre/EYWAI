import { useConfirmation } from '@/hooks/useConfirmation';
import { useMemo, useRef, useState } from 'react';
import { useQueries } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import {
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronRight,
  Download,
  Loader2,
  Mic,
  Send,
  Square,
  Trash2,
  UserCheck,
  UserX,
  X,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import { Input } from '@/components/ui/input';
import { Checkbox } from '@/components/ui/checkbox';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { EmployeeAssociateCombobox } from './EmployeeAssociateCombobox';
import {
  serializeRowsForRefinement,
  type CurrentProposalPayload,
} from './aiFillRefinement';
import { useSpeechDictation } from '@/hooks/useSpeechDictation';
import { useToast } from '@/components/ui/use-toast';
import { cn } from '@/lib/utils';
import {
  fusionnerJoursEnConflitImport,
  libelleDesJours,
  lienCalendrierDuSalarie,
  type ConflitsImportSalarie,
} from '@/features/payroll/utils/heuresSurArret';
import { downloadBlob } from '@/lib/downloadBlob';
import { showReviewSummaryBanner, removeReviewRow, mentionSourceRevue } from './assistedFillReviewLayout';
import {
  reservedEmployeeIds,
  rowCarriesHours,
  statusAfterLosingEmployee,
  visibleRowWarnings,
  filtreApresAssociation,
  horsReleveRestant,
  libelleHorsReleve,
  nomsHorsReleve,
} from './reviewRowRules';
import { ImportPunchRuleBar } from './ImportPunchRuleBar';
import { AnnotationsReleveBandeau, AnnotationsReleveLigne } from './AnnotationsReleve';
import { annoteeSeulement, annotationsDesLignes, estAnnotationReleve } from './annotationsDuReleve';
import { joursNonLus, phraseJoursNonLus, suiteResultatJoursNonLus } from './joursNonLus';
import {
  absentsMarques,
  basculerAbsent,
  joursPourEnregistrement,
  joursVides,
  nombreAbsents,
  phraseAvantEnregistrement,
  type AbsentsDuSalarie,
  type JourVide,
} from './casesAbsent';
import { TYPE_ABSENT_A_TYPER } from '@/lib/absentATyper';
import { modifierLeJour } from './modificationDuJour';
import { libelleBadges } from './badgesDuJour';
import { avertissementsDuJour, phraseResume, resumeAvertissements } from './avertissementsDuJour';
import {
  cleJourExistant,
  joursRemplaces,
  phraseJoursRemplaces,
  suiteResultatJoursRemplaces,
  type HeuresDejaSaisies,
  type LigneAvecJours,
} from './joursDejaSaisis';
import {
  joursEcritsDuLot,
  messageEnregistrementImpossible,
  phraseAlertesMasquees,
  phraseArrondis,
  phraseEcartsOcr,
  phraseEnregistrement,
  phraseEnregistrementPartiel,
  phraseHorsReleve,
  phraseJoursEnConflit,
  phraseJoursPreserves,
} from './bilanEnregistrement';
import {
  lignesIgnorees,
  phraseLignesIgnorees,
  suiteResultatLignesIgnorees,
} from './lignesIgnorees';
import { ReimportBanner } from './ReimportBanner';
import { bilanReimport, cleJour, joursHorsRelecture, libelleImportRefait } from './reimport';
import { appliquerRegleALaRevue, type PunchBreakRule } from '@/lib/punchBreakHours';
import {
  getActualHours,
  persistTimesheetBatch,
  waitForTimesheetImportBatchCommitted,
  type AiCalendarProposal,
  type AiEmployeeProposal,
  type DayNature,
  type ReviewStatus,
  type RosterEmployee,
  type TimesheetCommitWarning,
} from '@/api/calendar';
import { trierSalaries, nomAffiche, compareTextes } from '@/lib/employeeName';

const DAY_TYPES: { value: string; label: string }[] = [
  { value: 'travail', label: 'Travail' },
  { value: 'conge', label: 'Congé' },
  { value: 'ferie', label: 'Férié' },
  { value: 'arret_maladie', label: 'Arrêt maladie' },
  { value: 'absence', label: 'Absence' },
  { value: 'weekend', label: 'Week-end' },
  { value: 'ecole', label: 'École' },
];

const DAY_TYPE_LABELS: Record<string, string> = {
  ...Object.fromEntries(DAY_TYPES.map((t) => [t.value, t.label])),
  conges_payes: 'Congés payés',
  rtt: 'RTT',
};

function dayTypeLabel(type: string | null | undefined): string {
  if (!type) return '';
  return DAY_TYPE_LABELS[type] ?? type;
}

const WEEKDAY_LABELS = ['Lun', 'Mar', 'Mer', 'Jeu', 'Ven', 'Sam', 'Dim'];

type ReviewFilter = 'all' | 'ready' | 'verify' | 'empty' | 'incomplete';

type QualityIssue = 'extraction_incomplete' | 'weekly_total_gap' | 'match_doubtful' | null;

interface EditableDay {
  jour: number;
  heures: number | null;
  type: string;
  nature: DayNature;
  punch_entry_raw?: string | null;
  punch_exit_raw?: string | null;
  heure_debut?: string | null;
  heure_fin?: string | null;
  heure_dernier_badge?: string | null;
  // Mois/année réels si différents du mois affiché (semaine à cheval sur 2 mois).
  year?: number | null;
  month?: number | null;
  /** Jour non lu ajouté par la case « absent » (décoché, il disparaît). */
  ajoutParCase?: boolean;
  /** Heures retenues par le client dans son fichier, pas recalculées. */
  heures_fixees_par_fichier?: boolean;
  /** Relevés fusionnés : le jour vient d'un fichier refait. */
  releve_refait?: boolean | null;
}

interface EditableRow {
  key: string;
  rawName: string;
  employeeId: string | null;
  confidence: AiEmployeeProposal['match_confidence'];
  reviewStatus: ReviewStatus;
  matricule: string | null;
  matchedName: string | null;
  warnings: string[];
  days: EditableDay[];
  weeklyTotalPdf: number | null;
  weeklyTotalImported: number | null;
  weeklyTotalGap: number | null;
  daysExpectedCount: number | null;
  daysImportedCount: number | null;
  coverageRatio: number | null;
  qualityIssue: QualityIssue;
  manuallyConfirmed: boolean;
}

export interface AssistedFillApplyMeta {
  focusWeekIndex?: number | null;
  highlightDays?: number[];
}

/** Jour du relevé refusé à l'écriture : une absence validée occupe le planning. */
interface PreservedAbsenceDay {
  employeeLabel: string;
  jour: number;
  message: string | null;
}

interface AssistedFillReviewProps {
  proposal: AiCalendarProposal;
  roster: RosterEmployee[];
  onApplied: (meta?: AssistedFillApplyMeta) => void;
  onBack: () => void;
  batchId?: string | null;
  /** Relevés importés ensemble : le lot de chaque fichier, `batchId` compris. */
  batchIds?: string[];
  /**
   * Correction par consigne pendant la revue : reçoit le texte et l'état
   * courant des jours (source de vérité), renvoie true si la proposition a
   * été remplacée. Absent = pas de barre de correction (imports fichiers).
   */
  onRefine?: (
    instruction: string,
    current: CurrentProposalPayload,
  ) => Promise<boolean>;
  isRefining?: boolean;
}

const MONTHS = [
  'janvier', 'février', 'mars', 'avril', 'mai', 'juin',
  'juillet', 'août', 'septembre', 'octobre', 'novembre', 'décembre',
];

function formatIsoDate(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number);
  if (!y || !m || !d) return iso;
  return `${d} ${MONTHS[m - 1]} ${y}`;
}

function weekdayLabel(year: number, month: number, jour: number): string {
  const d = new Date(year, month - 1, jour);
  return WEEKDAY_LABELS[(d.getDay() + 6) % 7];
}

function effectiveQualityIssue(row: EditableRow): QualityIssue {
  if (row.manuallyConfirmed) return null;
  if (row.qualityIssue) return row.qualityIssue;
  const expected = row.daysExpectedCount ?? 5;
  const imported =
    row.daysImportedCount ??
    row.days.filter((d) => d.heures != null && d.heures > 0).length;
  const gap = row.weeklyTotalGap ?? 0;
  if (expected > 0 && imported < expected) return 'extraction_incomplete';
  if (gap > 1) return 'weekly_total_gap';
  return null;
}

function rowQualityIssue(row: EditableRow): QualityIssue {
  return effectiveQualityIssue(row);
}

function rowStatus(row: EditableRow): ReviewStatus {
  if (row.reviewStatus === 'empty') return 'empty';
  if (!row.employeeId || row.reviewStatus === 'error') return 'error';
  const issue = rowQualityIssue(row);
  if (issue === 'match_doubtful') return 'warning';
  if (issue === 'extraction_incomplete' || issue === 'weekly_total_gap') return 'warning';
  if (row.reviewStatus === 'warning' || row.confidence === 'medium') return 'warning';
  return 'ok';
}

function isSavableRow(row: EditableRow, includeVerify: boolean): boolean {
  if (!row.employeeId || row.days.length === 0) return false;
  const issue = rowQualityIssue(row);
  if (rowStatus(row) === 'error' || rowStatus(row) === 'empty') return false;
  if (rowStatus(row) === 'ok' || row.manuallyConfirmed) return true;
  if (issue === 'extraction_incomplete') return true;
  if (annoteeSeulement(issue, row.confidence, row.warnings)) return true;
  if (
    issue === 'weekly_total_gap' &&
    row.confidence === 'high' &&
    Boolean(row.matricule)
  ) {
    return true;
  }
  if (includeVerify) return true;
  return false;
}

function isNoiseWarning(message: string): boolean {
  const text = message.trim();
  if (!text) return true;
  return (
    /employee\s*['"].+['"]\s*not found|employee.*not found|not found in (the )?(provided )?text|employé.*introuvable/i.test(
      text,
    ) ||
    /single_channel_extraction|extraction vision seule|extraction texte seule|écart vision\/ocr/i.test(
      text,
    ) ||
    /^for .+, the note\b|\bindicates a (leave|sick leave)\b|\bis unclear\b|\bsuggests a\b|\bpotential issue\b|\bmissing hours\b/i.test(
      text,
    ) ||
    /le total hebdomadaire pour .+ n'est pas visible|légère différence|le calcul des heures individuelles donne/i.test(
      text,
    ) ||
    /PDF de \d+ pages?, seules \d+ pages?|seules \d+ pages? (traitées|OCRisées)/i.test(
      text,
    ) ||
    /cheval sur deux mois/i.test(text)
  );
}

function visibleGlobalWarnings(proposal: AiCalendarProposal): string[] {
  return proposal.warnings.filter((w) => !isNoiseWarning(w));
}

function defaultReviewFilter(summary: {
  ready: number;
  warning: number;
  error: number;
}): ReviewFilter {
  if (summary.warning + summary.error > 0) return 'verify';
  return 'all';
}

/** Filtre « À vérifier » : doute d'identité / match — pas écarts ni extraction incomplète. */
function isMatchVerificationRow(row: EditableRow): boolean {
  const issue = rowQualityIssue(row);
  const status = rowStatus(row);
  if (status === 'error') return true;
  if (issue === 'extraction_incomplete' || issue === 'weekly_total_gap') return false;
  if (issue === 'match_doubtful') return true;
  if (status === 'warning') return true;
  return false;
}

function statusPriority(s: ReviewStatus): number {
  if (s === 'error') return 0;
  if (s === 'warning') return 1;
  if (s === 'ok') return 2;
  return 3;
}

function StatusBadge({ row }: { row: EditableRow }) {
  const issue = rowQualityIssue(row);
  const status = rowStatus(row);
  if (status === 'ok') {
    return (
      <Badge variant="outline" className="border-emerald-300 bg-emerald-50 text-emerald-700">
        <UserCheck className="mr-1 h-3 w-3" /> Prêt
      </Badge>
    );
  }
  if (issue === 'extraction_incomplete') {
    return (
      <Badge variant="outline" className="border-yellow-400 bg-yellow-50 text-yellow-800">
        <AlertTriangle className="mr-1 h-3 w-3" /> Extraction incomplète
      </Badge>
    );
  }
  if (issue === 'weekly_total_gap') {
    return (
      <Badge variant="outline" className="border-orange-300 bg-orange-50 text-orange-800">
        <AlertTriangle className="mr-1 h-3 w-3" /> Écart heures
      </Badge>
    );
  }
  if (status === 'warning') {
    return (
      <Badge variant="outline" className="border-amber-300 bg-amber-50 text-amber-700">
        <AlertTriangle className="mr-1 h-3 w-3" /> À vérifier
      </Badge>
    );
  }
  if (status === 'empty') {
    return (
      <Badge variant="outline" className="border-slate-300 bg-slate-50 text-slate-600">
        Semaine vide
      </Badge>
    );
  }
  return (
    <Badge variant="outline" className="border-destructive/40 bg-destructive/5 text-destructive">
      <UserX className="mr-1 h-3 w-3" /> Non identifié
    </Badge>
  );
}

function NatureToggle({
  nature,
  onChange,
}: {
  nature: DayNature;
  onChange: (n: DayNature) => void;
}) {
  const isPrevu = nature === 'prevu';
  return (
    <button
      type="button"
      onClick={() => onChange(isPrevu ? 'reel' : 'prevu')}
      className={cn(
        'rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide transition-colors',
        isPrevu
          ? 'bg-sky-100 text-sky-700 hover:bg-sky-200'
          : 'bg-violet-100 text-violet-700 hover:bg-violet-200',
      )}
    >
      {isPrevu ? 'Prév.' : 'Fait'}
    </button>
  );
}

function exportProposalCsv(proposal: AiCalendarProposal, rows: EditableRow[]) {
  const lines = ['matricule;nom_releve;employe;jour;heures;type;nature'];
  rows.forEach((row) => {
    const empLabel = row.matchedName ?? row.rawName;
    row.days.forEach((d) => {
      lines.push(
        [
          row.matricule ?? '',
          row.rawName,
          empLabel,
          d.jour,
          d.heures ?? '',
          d.type,
          d.nature,
        ].join(';'),
      );
    });
  });
  const blob = new Blob([lines.join('\n')], { type: 'text/csv;charset=utf-8' });
  downloadBlob(blob, `import-pointages-${proposal.year}-${proposal.month}.csv`);
}

export function AssistedFillReview({
  proposal,
  roster,
  onApplied,
  onBack,
  batchId = null,
  batchIds = [],
  onRefine,
  isRefining = false,
}: AssistedFillReviewProps) {
  const { toast } = useToast();
  const { demander, fenetre } = useConfirmation();
  const [isSaving, setIsSaving] = useState(false);
  const [refineText, setRefineText] = useState('');
  const refineDictation = useSpeechDictation((text) =>
    setRefineText((prev) => (prev ? `${prev} ${text}` : text)),
  );
  // Jours refusés à l'écriture (absence validée préservée) : récapitulatif
  // affiché après enregistrement, avant fermeture de la revue.
  const [preservedAbsenceDays, setPreservedAbsenceDays] = useState<PreservedAbsenceDay[]>([]);
  // Jours du relevé enregistrés alors que le planning les marque en arrêt ou en
  // absence : listés au récapitulatif, avec le chemin pour les corriger.
  const [conflitsArret, setConflitsArret] = useState<ConflitsImportSalarie[]>([]);
  const [pendingApplyMeta, setPendingApplyMeta] = useState<AssistedFillApplyMeta | null>(null);
  // Jours cochés « absent » et enregistrés : listés au récapitulatif, avec le
  // chemin pour leur donner leur type (la paie est bloquée jusque-là).
  const [absentsEnregistres, setAbsentsEnregistres] = useState<AbsentsDuSalarie[]>([]);
  const [avisRegleDePause, setAvisRegleDePause] = useState<string | null>(null);
  // Relecture d'un fichier déjà importé : les jours corrigés à la main depuis
  // l'import ne seront pas réécrits (le serveur les retire à l'enregistrement).
  const reimport = proposal.reimport ?? null;
  const [filter, setFilter] = useState<ReviewFilter>(() =>
    defaultReviewFilter(
      proposal.review_summary ?? {
        ready: 0,
        warning: 0,
        error: 0,
        empty: 0,
        total: proposal.employees.length,
      },
    ),
  );
  const [includeEmpty, setIncludeEmpty] = useState(false);
  const [includeOrange, setIncludeOrange] = useState(false);
  // Consigne texte sur 1-3 salariés : les points d'attention sont LA chose à
  // lire — ouverts d'office. Sur un import volumineux, repliés pour ne pas noyer.
  const [showGlobalWarnings, setShowGlobalWarnings] = useState(
    () => proposal.source === 'texte' && proposal.employees.length <= 3,
  );
  // Salarié unique : sa ligne dépliée d'office — le détail jour par jour est
  // exactement ce que le RH vient vérifier, et il remplit le modal.
  const [expandedKeys, setExpandedKeys] = useState<Set<string>>(() =>
    proposal.employees.length === 1
      ? new Set([`0-${proposal.employees[0].raw_name}`])
      : new Set(),
  );
  const [search, setSearch] = useState('');

  const isTabularImport = Boolean(
    proposal.detected_format?.startsWith('tabular'),
  );
  const isTextInstruction = proposal.source === 'texte';
  const mentionSource = mentionSourceRevue(proposal);
  // Juste ce qu'il faut pour le RH : la barre de filtres/CSV n'a de sens que
  // sur un volume d'import — pas pour une consigne portant sur 1-3 salariés.
  const showToolbar = !isTextInstruction || proposal.employees.length > 3;

  const [rows, setRows] = useState<EditableRow[]>(() =>
    proposal.employees.map((emp, idx) => ({
      key: `${idx}-${emp.raw_name}`,
      rawName: emp.raw_name,
      employeeId: emp.employee_id,
      confidence: emp.match_confidence,
      reviewStatus: emp.review_status ?? 'ok',
      matricule: emp.time_tracking_id ?? null,
      matchedName: emp.matched_name,
      warnings: emp.warnings.filter((w) => !isNoiseWarning(w)),
      days: emp.days.map((d) => ({
        jour: d.jour,
        heures: d.heures,
        type: d.type,
        nature: d.nature,
        punch_entry_raw: d.punch_entry_raw ?? null,
        punch_exit_raw: d.punch_exit_raw ?? null,
        heure_debut: d.heure_debut ?? null,
        heure_fin: d.heure_fin ?? null,
        heure_dernier_badge: d.heure_dernier_badge ?? null,
        year: d.year ?? null,
        month: d.month ?? null,
        heures_fixees_par_fichier: d.heures_fixees_par_fichier ?? false,
        releve_refait: d.releve_refait ?? null,
      })),
      weeklyTotalPdf: emp.weekly_total_pdf ?? null,
      weeklyTotalImported: emp.weekly_total_imported ?? null,
      weeklyTotalGap: emp.weekly_total_gap ?? null,
      daysExpectedCount: emp.days_expected_count ?? null,
      daysImportedCount: emp.days_imported_count ?? null,
      coverageRatio: emp.coverage_ratio ?? null,
      qualityIssue: (emp.quality_issue as QualityIssue) ?? null,
      manuallyConfirmed: false,
    })),
  );

  const summary = useMemo(() => {
    let ready = 0;
    let warning = 0;
    let error = 0;
    let empty = 0;
    let incomplete = 0;
    let gap = 0;
    rows.forEach((r) => {
      const issue = rowQualityIssue(r);
      if (rowStatus(r) === 'empty') empty += 1;
      else if (rowStatus(r) === 'error') error += 1;
      else if (issue === 'extraction_incomplete') incomplete += 1;
      else if (issue === 'weekly_total_gap') gap += 1;
      else if (rowStatus(r) === 'warning') warning += 1;
      else ready += 1;
    });
    return { ready, warning, error, empty, incomplete, gap, total: rows.length };
  }, [rows]);

  const sortedRoster = useMemo(() => trierSalaries(roster), [roster]);

  const filterCounts = useMemo(() => {
    const withoutEmpty = rows.filter((r) => rowStatus(r) !== 'empty');
    const withEmptyIfChecked = includeEmpty ? rows : withoutEmpty;
    return {
      all: withEmptyIfChecked.length,
      ready: withEmptyIfChecked.filter((r) => rowStatus(r) === 'ok').length,
      verify: withEmptyIfChecked.filter(isMatchVerificationRow).length,
      incomplete: withEmptyIfChecked.filter(
        (r) => rowQualityIssue(r) === 'extraction_incomplete',
      ).length,
      empty: rows.filter((r) => rowStatus(r) === 'empty').length,
    };
  }, [rows, includeEmpty]);

  const filteredRows = useMemo(() => {
    let list = [...rows].sort(
      (a, b) => statusPriority(rowStatus(a)) - statusPriority(rowStatus(b)),
    );
    if (!includeEmpty && filter !== 'empty') {
      list = list.filter((r) => rowStatus(r) !== 'empty');
    }
    if (filter === 'ready') list = list.filter((r) => rowStatus(r) === 'ok');
    if (filter === 'verify') {
      list = list.filter(isMatchVerificationRow);
    }
    if (filter === 'incomplete') {
      list = list.filter((r) => rowQualityIssue(r) === 'extraction_incomplete');
    }
    if (filter === 'empty') list = list.filter((r) => rowStatus(r) === 'empty');
    if (search.trim()) {
      const q = search.toLowerCase();
      list = list.filter(
        (r) =>
          r.rawName.toLowerCase().includes(q) ||
          (r.matchedName ?? '').toLowerCase().includes(q) ||
          (r.matricule ?? '').includes(q),
      );
    }
    return list;
  }, [rows, filter, includeEmpty, search]);

  const savableRows = useMemo(() => {
    return rows.filter((r) => isSavableRow(r, includeOrange));
  }, [rows, includeOrange]);

  // Les lignes qui portent des heures mais ne seront pas enregistrées : dites avant, nommées après.
  const ignorees = useMemo(
    () =>
      lignesIgnorees(
        rows.map((r) => ({
          rawName: r.rawName,
          employeeId: r.employeeId,
          days: r.days,
          enregistrable: isSavableRow(r, includeOrange),
        })),
      ),
    [rows, includeOrange],
  );
  const phraseIgnorees = phraseLignesIgnorees(ignorees);
  const suiteIgnorees = suiteResultatLignesIgnorees(ignorees);
  // Jours que la feuille n'a pas permis de lire : jamais écrits, à saisir au calendrier.
  const nonLus = useMemo(
    () =>
      joursNonLus(
        rows.map((r) => ({
          nom: r.matchedName ?? r.rawName,
          joursAttendus: r.daysExpectedCount,
          joursLus: r.daysImportedCount,
          enregistrable: isSavableRow(r, includeOrange),
        })),
      ),
    [rows, includeOrange],
  );
  const phraseNonLus = phraseJoursNonLus(nonLus);
  const phraseAbsents = phraseAvantEnregistrement(
    savableRows.reduce((n, r) => n + nombreAbsents(r.days), 0),
  );
  const suiteNonLus = suiteResultatJoursNonLus(nonLus);

  // Heures réelles déjà saisies que l'import va remplacer : lues au calendrier
  // des salariés à enregistrer, annoncées avant « Enregistrer » et redites au
  // résultat. La règle ne change pas (l'import remplace toujours).
  const lignesAvecJours: LigneAvecJours[] = useMemo(
    () =>
      rows.map((r) => ({
        nom: r.matchedName ?? r.rawName,
        employeeId: r.employeeId,
        enregistrable: isSavableRow(r, includeOrange),
        // Les jours d'un fichier refait ont leur bilan de relecture ; les
        // autres annoncent les jours déjà saisis qu'ils remplacent.
        jours: joursHorsRelecture(r.days, !!reimport).map((d) => ({
          jour: d.jour,
          heures: d.heures,
          nature: d.nature,
          annee: d.year ?? proposal.year,
          mois: d.month ?? proposal.month,
        })),
      })),
    [rows, includeOrange, proposal.year, proposal.month, reimport],
  );
  const moisALire = useMemo(() => {
    const vus = new Map<string, { employeeId: string; annee: number; mois: number }>();
    for (const l of lignesAvecJours) {
      if (!l.enregistrable || !l.employeeId) continue;
      for (const j of l.jours) {
        if (j.nature !== 'reel') continue;
        vus.set(`${l.employeeId}|${j.annee}|${j.mois}`, { employeeId: l.employeeId, annee: j.annee, mois: j.mois });
      }
    }
    return [...vus.values()];
  }, [lignesAvecJours]);
  const lecturesExistantes = useQueries({
    queries: moisALire.map((m) => ({
      queryKey: ['import-heures-deja-saisies', m.employeeId, m.annee, m.mois],
      queryFn: async () => (await getActualHours(m.employeeId, m.annee, m.mois)).data,
      staleTime: 30_000,
    })),
  });
  const heuresDejaSaisies: HeuresDejaSaisies = {};
  lecturesExistantes.forEach((q, i) => {
    const m = moisALire[i];
    for (const e of q.data?.calendrier_reel ?? []) {
      (heuresDejaSaisies[m.employeeId] ??= {})[cleJourExistant(m.annee, m.mois, e.jour)] = e.heures_faites;
    }
  });
  const remplaces = joursRemplaces(lignesAvecJours, heuresDejaSaisies);
  const phraseRemplaces = phraseJoursRemplaces(remplaces);
  const suiteRemplaces = suiteResultatJoursRemplaces(remplaces);
  const lectureExistanteEnEchec = lecturesExistantes.some((q) => q.isError);

  const totalDaysToSave = savableRows.reduce((acc, r) => acc + r.days.length, 0);

  // Ce que l'enregistrement d'une relecture écrira : une correction faite à la
  // main n'est pas réécrite.
  const bilan = bilanReimport(
    savableRows.flatMap((r) =>
      r.days
        .filter((d) => d.nature === 'reel')
        .map((d) =>
          cleJour({
            employee_id: r.employeeId as string,
            annee: d.year ?? proposal.year,
            mois: d.month ?? proposal.month,
            jour: d.jour,
          }),
        ),
    ),
    totalDaysToSave,
    reimport?.corrections_a_la_main ?? [],
  );

  // Une ligne vide ne réserve pas son salarié : il reste proposé à la ligne qui
  // porte ses heures (ancienne fiche badge vide, 02/10/2026).
  const takenEmployeeIds = useMemo(() => reservedEmployeeIds(rows), [rows]);

  // Compteur « hors relevé » : celui de l'analyse, corrigé des associations faites ici.
  const idsAuDepart = useRef(proposal.employees.map((e) => e.employee_id)).current;
  const horsReleve = horsReleveRestant(
    proposal.roster_not_in_document_count ?? 0,
    idsAuDepart,
    rows.map((r) => r.employeeId),
  );
  const nomsAbsents = nomsHorsReleve(
    roster,
    rows.map((r) => r.employeeId),
  ).slice(0, Math.max(horsReleve, 0) + 5);
  // Ligne qui vient d'être associée : mise en évidence dans la liste.
  const [cleAssociee, setCleAssociee] = useState<string | null>(null);

  const associateEmployee = (rowKey: string, employeeId: string, matchedName: string) => {
    setFilter((f) => filtreApresAssociation(f));
    setCleAssociee(rowKey);
    setRows((prev) => {
      const conflicting = prev.find(
        (r) => r.key !== rowKey && r.employeeId === employeeId,
      );
      if (conflicting && rowCarriesHours(conflicting)) {
        toast({
          title: 'Salarié réassigné',
          description: `${matchedName} était déjà associé à « ${conflicting.rawName} » — cette ligne repasse en attente de rapprochement.`,
        });
      }
      return prev.map((r) => {
        if (r.key === rowKey) {
          return {
            ...r,
            employeeId,
            matchedName,
            confidence: 'high' as const,
            reviewStatus: 'ok' as const,
            manuallyConfirmed: true,
            qualityIssue: null,
          };
        }
        if (conflicting && r.key === conflicting.key) {
          return {
            ...r,
            employeeId: null,
            matchedName: null,
            confidence: 'none' as const,
            reviewStatus: statusAfterLosingEmployee(r),
            manuallyConfirmed: false,
          };
        }
        return r;
      });
    });
  };

  const confirmVerifiedRow = (rowKey: string) => {
    updateRow(rowKey, {
      confidence: 'high',
      reviewStatus: 'ok',
      manuallyConfirmed: true,
      qualityIssue: null,
    });
  };

  const formatDocumentNameHint = (rawName: string) =>
    isTabularImport
      ? `Lu dans le fichier : « ${rawName} ».`
      : `Lu sur le PDF : « ${rawName} » (peut être erroné).`;

  const updateRow = (key: string, patch: Partial<EditableRow>) => {
    setRows((prev) => prev.map((r) => (r.key === key ? { ...r, ...patch } : r)));
  };

  // Un jour se désigne par sa date complète : deux relevés fusionnés peuvent
  // porter le même numéro de jour dans deux mois (21/09 et 21/10).
  const memeJour = (a: EditableDay, b: EditableDay) =>
    a.jour === b.jour &&
    (a.year ?? null) === (b.year ?? null) &&
    (a.month ?? null) === (b.month ?? null);

  const updateDay = (rowKey: string, jour: EditableDay, patch: Partial<EditableDay>) => {
    setRows((prev) =>
      prev.map((r) =>
        r.key === rowKey
          ? { ...r, days: r.days.map((d) => (memeJour(d, jour) ? modifierLeJour(d, patch) : d)) }
          : r,
      ),
    );
  };

  const cocherAbsent = (rowKey: string, vide: JourVide, coche: boolean) => {
    setRows((prev) =>
      prev.map((r) => (r.key === rowKey ? { ...r, days: basculerAbsent(r.days, vide, coche) } : r)),
    );
  };

  const periodeDuDocument = {
    debut: proposal.detected_period_start ?? null,
    fin: proposal.detected_period_end ?? null,
    plages: (proposal.detected_periods ?? []).map((p) => ({ debut: p.start, fin: p.end })),
    annee: proposal.year,
    mois: proposal.month,
  };

  const removeDay = (rowKey: string, jour: EditableDay) => {
    setRows((prev) =>
      prev.map((r) =>
        r.key === rowKey ? { ...r, days: r.days.filter((d) => !memeJour(d, jour)) } : r,
      ),
    );
  };

  const removeRow = (rowKey: string) => {
    setRows((prev) => removeReviewRow(prev, rowKey));
    setExpandedKeys((prev) => {
      if (!prev.has(rowKey)) return prev;
      const next = new Set(prev);
      next.delete(rowKey);
      return next;
    });
  };

  const applyPunchBreakRule = (prev: PunchBreakRule, next: PunchBreakRule, aDesHoraires: boolean) => {
    if (
      prev.enabled === next.enabled &&
      prev.breakMinutes === next.breakMinutes &&
      prev.thresholdMinutes === next.thresholdMinutes
    ) {
      return;
    }
    setAvisRegleDePause(aDesHoraires ? appliquerRegleALaRevue([], prev, next, true).avis : null);
    if (aDesHoraires) return;
    setRows((rows) =>
      rows.map((row) => ({
        ...row,
        days: appliquerRegleALaRevue(row.days, prev, next, false).days,
      })),
    );
  };

  const toggleExpand = (key: string) => {
    setExpandedKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const employeeWarningLabel = (employeeId: string | null | undefined): string => {
    if (employeeId) {
      const row = rows.find((r) => r.employeeId === employeeId);
      if (row) return row.matchedName ?? row.rawName;
      const emp = roster.find((e) => e.id === employeeId);
      if (emp) return nomAffiche(emp);
    }
    return 'Salarié inconnu';
  };

  /** Ne garde que les refus « absence validée préservée », prêts à afficher. */
  const toPreservedAbsenceDays = (
    raw: TimesheetCommitWarning[] | null | undefined,
  ): PreservedAbsenceDay[] => {
    if (!raw?.length) return [];
    return raw
      .filter((w) => w.code === 'absence_validee_preservee')
      .map((w) => ({
        employeeLabel: employeeWarningLabel(w.employee_id),
        jour: w.jour,
        message:
          w.message ??
          (w.type_avant
            ? `Absence validée (${dayTypeLabel(w.type_avant)}) conservée`
              + (w.type_refuse
                ? ` — « ${dayTypeLabel(w.type_refuse)} » du relevé ignoré.`
                : '.')
            : null),
      }))
      .sort(
        (a, b) =>
          compareTextes(a.employeeLabel, b.employeeLabel) || a.jour - b.jour,
      );
  };

  /** Toast final + soit fermeture immédiate, soit récapitulatif des refus. */
  const finishSave = (
    preserved: PreservedAbsenceDay[],
    conflits: ConflitsImportSalarie[],
    successDescription: string,
    meta: AssistedFillApplyMeta,
    successTitle = 'Heures enregistrées',
  ) => {
    const absents = absentsMarques(
      savableRows.map((r) => ({
        employeeId: r.employeeId,
        nom: r.matchedName ?? r.rawName,
        jours: r.days,
      })),
    );
    if (absents.length > 0) setAbsentsEnregistres(absents);
    if (conflits.length > 0) {
      const nbJours = conflits.reduce((n, c) => n + c.jours.length, 0);
      toast({
        title: 'Heures enregistrées — jours en conflit avec un arrêt',
        description:
          phraseJoursEnConflit(nbJours),
        variant: 'warning',
      });
      setConflitsArret(conflits);
      setPreservedAbsenceDays(preserved);
      setPendingApplyMeta(meta);
      return;
    }
    if (preserved.length > 0) {
      toast({
        title: 'Heures enregistrées — jours préservés',
        description: phraseJoursPreserves(preserved.length),
        variant: 'warning',
      });
      setPreservedAbsenceDays(preserved);
      setPendingApplyMeta(meta);
      return;
    }
    toast({ title: successTitle, description: successDescription });
    if (absents.length > 0) {
      // Pas de fermeture silencieuse : la paie de ces salariés est bloquée.
      setPendingApplyMeta(meta);
      return;
    }
    onApplied(meta);
  };

  const handleSave = async () => {
    if (savableRows.length === 0) {
      toast({
        title: 'Rien à enregistrer',
        description: `Aucun salarié prêt à enregistrer avec les filtres actuels.${suiteIgnorees}${suiteNonLus}${suiteRemplaces}`,
        variant: 'destructive',
      });
      return;
    }
    if (reimport && !batchId) {
      // Sans lot, le serveur ne saurait pas quels jours garder : rien n'est
      // écrit plutôt qu'une correction écrasée en silence.
      toast({
        title: 'Relecture introuvable',
        description:
          'Cette relecture n’a pas de lot d’import : fermez la fenêtre et choisissez à nouveau « Refaire l’import ».',
        variant: 'destructive',
      });
      return;
    }
    const lowCoverage = savableRows.some(
      (r) => (r.coverageRatio ?? 1) < 0.4 && rowQualityIssue(r) === 'extraction_incomplete',
    );
    if (
      lowCoverage &&
      !(await demander({
        titre: 'Enregistrer une lecture très incomplète ?',
        description:
          'Certains salariés ont une extraction très incomplète (< 40 % des jours). '
          + 'Les jours non lus resteront vides au planning.',
        confirmer: 'Enregistrer quand même',
      }))
    ) {
      return;
    }
    setIsSaving(true);
    try {
      const result = await persistTimesheetBatch(
        proposal.year,
        proposal.month,
        savableRows.map((row) => ({
          employee_id: row.employeeId as string,
          raw_name: row.rawName,
          days: joursPourEnregistrement(row.days).map((d) => ({
            jour: d.jour,
            heures: d.heures,
            type: d.type,
            nature: d.nature,
            // L'heure de début et de fin du relevé (primes de prise de poste, 17/11).
            heure_debut: d.type === 'travail' ? (d.heure_debut ?? null) : null,
            heure_fin: d.type === 'travail' ? (d.heure_fin ?? null) : null,
            heure_dernier_badge: d.type === 'travail' ? (d.heure_dernier_badge ?? null) : null,
            year: d.year ?? null,
            month: d.month ?? null,
          })),
        })),
        { batchId: batchId ?? undefined, batchIds, allowPartial: true },
      );

      const applyMeta: AssistedFillApplyMeta = {
        focusWeekIndex: proposal.focus_week_index,
        highlightDays: savableRows.flatMap((r) => r.days.map((d) => d.jour)),
      };

      if (batchId && result.total_days_written === 0) {
        const committed = await waitForTimesheetImportBatchCommitted(batchId);
        const days = joursEcritsDuLot(committed.summary, committed.preview?.employees);
        // Le commit asynchrone dépose ses refus dans le résumé du batch.
        const preserved = toPreservedAbsenceDays(
          result.warnings?.length
            ? result.warnings
            : committed.summary?.commit_warnings,
        );
        // Import par lot : la réponse immédiate a `jours_en_conflit: []`, la liste
        // est dans le résumé du lot ; le chemin direct la porte dans la réponse.
        const conflits = fusionnerJoursEnConflitImport(
          result.jours_en_conflit,
          committed.summary?.commit_jours_en_conflit,
        );
        const arrondis = phraseArrondis(committed.summary?.commit_arrondis);
        // Relecture : ce que le serveur a vraiment écrit et gardé (la garde se
        // recalcule à l'enregistrement contre le calendrier du moment).
        finishSave(
          preserved,
          conflits,
          reimport
            ? `${libelleImportRefait(committed.summary)}.${arrondis}${suiteIgnorees}${suiteNonLus}${suiteRemplaces}`
            : `${phraseEnregistrement(savableRows.length, days)}${arrondis}${suiteIgnorees}${suiteNonLus}${suiteRemplaces}`,
          applyMeta,
          reimport ? 'Import refait' : undefined,
        );
        return;
      }
      const preserved = toPreservedAbsenceDays(result.warnings);
      const conflits = fusionnerJoursEnConflitImport(result.jours_en_conflit, undefined);
      const failed = result.results.filter((r) => !r.success);
      if (failed.length > 0) {
        toast({
          title: 'Enregistrement partiel',
          description: phraseEnregistrementPartiel(result.total_days_written, failed.length),
          variant: 'destructive',
        });
        if (preserved.length > 0 || conflits.length > 0) {
          setPreservedAbsenceDays(preserved);
          setConflitsArret(conflits);
          setPendingApplyMeta(applyMeta);
          return;
        }
        onApplied(applyMeta);
        return;
      }
      finishSave(
        preserved,
        conflits,
        `${phraseEnregistrement(savableRows.length, result.total_days_written)}${suiteIgnorees}${suiteNonLus}${suiteRemplaces}`,
        applyMeta,
      );
    } catch (e) {
      // Le serveur explique son refus (heures négatives, salarié non rapproché…) :
      // on affiche sa phrase plutôt qu'un échec anonyme.
      toast({
        title: 'Erreur',
        description: messageEnregistrementImpossible(e),
        variant: 'destructive',
      });
    } finally {
      setIsSaving(false);
    }
  };

  const globalWarnings = useMemo(() => visibleGlobalWarnings(proposal), [proposal]);
  // Annotations du relevé (« CP », « absent 7,5 »…), jour par jour et par salarié.
  const annotationsReleve = useMemo(
    () =>
      annotationsDesLignes(
        rows.map((r) => ({ cle: r.key, nom: r.matchedName ?? r.rawName, warnings: r.warnings })),
      ),
    [rows],
  );
  const noiseWarningCount = proposal.warnings.length - globalWarnings.length;

  const periodRangeLabel = useMemo(() => {
    // Relevés fusionnés : les plages réellement couvertes, pas l'intervalle global.
    if (proposal.detected_periods && proposal.detected_periods.length > 1) {
      return proposal.detected_periods
        .map((p) => `${formatIsoDate(p.start)} – ${formatIsoDate(p.end)}`)
        .join(' et ');
    }
    if (proposal.detected_period_start && proposal.detected_period_end) {
      return `${formatIsoDate(proposal.detected_period_start)} – ${formatIsoDate(proposal.detected_period_end)}`;
    }
    return null;
  }, [proposal.detected_periods, proposal.detected_period_start, proposal.detected_period_end]);

  const formatLabel =
    proposal.detected_format === 'cegid_weekly'
      ? 'Relevé Cegid hebdomadaire'
      : proposal.detected_format === 'hybrid_vision_ocr'
        ? 'IA hybride (vision + OCR)'
        : proposal.extraction_method === 'native_pdf' ||
            proposal.extraction_method === 'native_image'
          ? 'Lecture IA du relevé'
          : proposal.extraction_method === 'native_text_layer'
            ? 'Relevé Cegid (texte)'
            : isTabularImport
              ? proposal.detected_scope === 'weekly'
                ? 'Relevé Excel/CSV hebdomadaire'
                : 'Relevé Excel/CSV'
              : isTextInstruction
                ? 'Consigne texte'
                : proposal.source;

  if (
    preservedAbsenceDays.length > 0 ||
    conflitsArret.length > 0 ||
    (absentsEnregistres.length > 0 && pendingApplyMeta)
  ) {
    // Récapitulatif post-enregistrement : jours refusés car absence validée, et
    // jours enregistrés malgré un arrêt ou une absence au planning.
    return (
      <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-hidden">
        {absentsEnregistres.length > 0 && (
          <div
            className="shrink-0 rounded-md border border-red-400 bg-red-50 px-3 py-2 text-red-900"
            data-testid="recap-absents-a-typer"
          >
            <p className="flex items-center gap-1.5 text-sm font-medium">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              Jours marqués « absent » : type à donner
            </p>
            <p className="mt-1 text-xs">
              Ces jours sont en rouge au calendrier. Aucun salaire n&apos;est retenu pour
              l&apos;instant, et le bulletin sera refusé tant que vous ne leur aurez pas donné
              leur type (congé, RTT, arrêt ou absence non payée).
            </p>
            <ul className="mt-2 space-y-1 text-xs">
              {absentsEnregistres.map((a) => (
                <li key={a.employeeId} className="flex flex-wrap items-baseline gap-x-2">
                  <span className="font-medium">{a.nom}</span>
                  <span className="tabular-nums">
                    {a.jours.length > 1 ? 'les ' : 'le '}
                    {a.jours.join(', ')}
                  </span>
                  <Link
                    to={lienCalendrierDuSalarie(a.employeeId, {
                      year: proposal.year,
                      month: proposal.month,
                    })}
                    className="underline underline-offset-2"
                  >
                    Ouvrir le calendrier
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )}
        {conflitsArret.length > 0 && (
          <div
            className="shrink-0 rounded-md border border-rose-300 bg-rose-50 px-3 py-2 text-rose-900"
            data-testid="recap-conflits-arret"
          >
            <p className="flex items-center gap-1.5 text-sm font-medium">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              Heures sur un jour d&apos;arrêt ou d&apos;absence
            </p>
            <p className="mt-1 text-xs">
              Ces jours portent des heures alors que le planning les marque en
              arrêt ou en absence. Elles sont enregistrées, mais le bulletin sera
              refusé tant qu&apos;elles ne sont pas effacées ou que l&apos;arrêt
              n&apos;est pas corrigé. Ouvrez le calendrier du salarié pour choisir.
            </p>
            <ul className="mt-2 space-y-1 text-xs">
              {conflitsArret.map((c) => (
                <li key={c.employee_id} className="flex flex-wrap items-baseline gap-x-2">
                  <span className="font-medium">{employeeWarningLabel(c.employee_id)}</span>
                  <span className="tabular-nums">{libelleDesJours(c.jours)}</span>
                  <Link
                    to={lienCalendrierDuSalarie(c.employee_id)}
                    className="underline underline-offset-2"
                  >
                    Ouvrir le calendrier
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        )}
        {preservedAbsenceDays.length > 0 && (
          <>
        <div className="shrink-0 rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-amber-900">
          <p className="flex items-center gap-1.5 text-sm font-medium">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            {phraseJoursPreserves(preservedAbsenceDays.length).replace(' (voir détail)', '')}
          </p>
          <p className="mt-1 text-xs">
            Une absence validée occupe déjà ces jours au planning : le relevé ne
            les a pas modifiés. Le reste de l&apos;import a bien été enregistré.
          </p>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
          <div className="space-y-1 pr-3">
            {preservedAbsenceDays.map((w, i) => (
              <div
                key={`${w.employeeLabel}-${w.jour}-${i}`}
                className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 rounded-md border border-amber-200/70 bg-amber-50/40 px-2 py-1.5 text-xs"
              >
                <span className="font-medium">{w.employeeLabel}</span>
                <span className="tabular-nums text-muted-foreground">
                  jour {w.jour}
                </span>
                {w.message && <span className="text-amber-800">{w.message}</span>}
              </div>
            ))}
          </div>
        </div>
          </>
        )}
        <div className="flex shrink-0 justify-end border-t pt-2">
          <Button
            type="button"
            size="sm"
            onClick={() => onApplied(pendingApplyMeta ?? undefined)}
          >
            <Check className="mr-2 h-4 w-4" />
            Fermer
          </Button>
        </div>
      </div>
    );
  }

  const handleRefine = async () => {
    const text = refineText.trim();
    if (!text || !onRefine || isRefining) return;
    if (refineDictation.isListening) refineDictation.stop();
    const replaced = await onRefine(text, serializeRowsForRefinement(rows));
    if (replaced) setRefineText('');
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-2 overflow-hidden">
      {fenetre}
      {showReviewSummaryBanner(proposal) && (
      <div className="shrink-0 rounded-md border bg-muted/20 px-3 py-2 text-xs">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {periodRangeLabel && (
            <span className="font-medium text-sm">{periodRangeLabel}</span>
          )}
          <span className="text-muted-foreground">{formatLabel}</span>
          {proposal.month_auto_corrected && (
            <span className="text-sky-700">· mois auto-ajusté</span>
          )}
        </div>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          <Badge className="h-5 bg-emerald-600 px-1.5 text-[10px] hover:bg-emerald-600">
            {summary.ready} prêt{summary.ready > 1 ? 's' : ''}
          </Badge>
          {summary.incomplete > 0 && (
            <Badge variant="outline" className="h-5 border-yellow-400 px-1.5 text-[10px] text-yellow-800">
              {summary.incomplete} incomplets
            </Badge>
          )}
          {summary.gap > 0 && (
            <Badge variant="outline" className="h-5 border-orange-300 px-1.5 text-[10px] text-orange-800">
              {summary.gap} écarts h.
            </Badge>
          )}
          {summary.warning > 0 && (
            <Badge variant="outline" className="h-5 border-amber-300 px-1.5 text-[10px] text-amber-800">
              {summary.warning} à vérifier
            </Badge>
          )}
          {summary.error > 0 && (
            <Badge variant="outline" className="h-5 border-destructive/40 px-1.5 text-[10px] text-destructive">
              {summary.error} non identifié{summary.error > 1 ? 's' : ''}
            </Badge>
          )}
          {summary.empty > 0 && (
            <Badge variant="outline" className="h-5 px-1.5 text-[10px] text-muted-foreground">
              {summary.empty} vides
            </Badge>
          )}
          {horsReleve > 0 && (
            <Badge
              variant="outline"
              className="h-5 px-1.5 text-[10px] text-muted-foreground"
              title={nomsAbsents.join(', ')}
            >
              {horsReleve} hors relevé{nomsAbsents.length > 0 && ` : ${libelleHorsReleve(nomsAbsents)}`}
            </Badge>
          )}
        </div>
        {proposal.affected_months && proposal.affected_months.length > 1 && (
          <p className="mt-1.5 text-[11px] leading-snug text-amber-800">
            Cette semaine touche plusieurs mois :{' '}
            {proposal.affected_months.map((m) => `${m.month}/${m.year}`).join(', ')}.
          </p>
        )}
        {proposal.month_auto_corrected && proposal.month_correction_message && (
          <p className="mt-1.5 text-[11px] leading-snug text-sky-800">
            {proposal.month_correction_message}
          </p>
        )}
        {!proposal.extraction_truncated &&
          (proposal.extraction_pages_processed ?? 0) > 1 &&
          (proposal.extraction_method?.includes('OCR') ||
            proposal.extraction_method?.includes('hybrid')) && (
          <p className="mt-1 text-[10px] text-muted-foreground">
            {proposal.extraction_pages_processed} pages analysées.
          </p>
        )}
        {(proposal.consensus_conflicts ?? 0) > 0 && (
          <p className="mt-1 text-[10px] text-amber-800">
            {phraseEcartsOcr(proposal.consensus_conflicts ?? 0)}
          </p>
        )}
        {mentionSource && (
          <p
            className={cn(
              'mt-1 text-[10px]',
              mentionSource.ton === 'alerte' ? 'text-destructive' : 'text-muted-foreground',
            )}
          >
            {mentionSource.texte}
          </p>
        )}
      </div>
      )}

      {reimport && (
        <ReimportBanner
          reimport={reimport}
          bilan={bilan}
          libelleSalarie={employeeWarningLabel}
        />
      )}

      {!isTextInstruction && <ImportPunchRuleBar onApply={applyPunchBreakRule} avis={avisRegleDePause} />}

      {/* Barre outils — masquée pour une consigne texte sur peu de salariés */}
      {showToolbar && (
      <div className="flex shrink-0 flex-wrap items-center gap-1.5">
        <Input
          placeholder="Rechercher…"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          className="h-7 max-w-[140px] text-xs"
        />
        {(['all', 'ready', 'verify', 'incomplete', 'empty'] as ReviewFilter[]).map((f) => (
          <Button
            key={f}
            type="button"
            size="sm"
            variant={filter === f ? 'default' : 'outline'}
            className="h-7 px-2 text-[11px]"
            onClick={() => setFilter(f)}
          >
            {f === 'all' && `Tous (${filterCounts.all})`}
            {f === 'ready' && `Prêts (${filterCounts.ready})`}
            {f === 'verify' && `À vérifier (${filterCounts.verify})`}
            {f === 'incomplete' && `Incomplets (${filterCounts.incomplete})`}
            {f === 'empty' && `Vides (${filterCounts.empty})`}
          </Button>
        ))}
        <div className="ml-auto flex items-center gap-2">
          <label className="flex items-center gap-1 text-[10px] text-muted-foreground">
            <Checkbox
              className="h-3.5 w-3.5"
              checked={includeOrange}
              onCheckedChange={(v) => setIncludeOrange(v === true)}
            />
            Inclure écarts / match douteux
          </label>
          <label className="flex items-center gap-1 text-[10px] text-muted-foreground">
            <Checkbox
              className="h-3.5 w-3.5"
              checked={includeEmpty}
              onCheckedChange={(v) => setIncludeEmpty(v === true)}
            />
            Vides
          </label>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-7 px-2 text-[11px]"
            onClick={() => exportProposalCsv(proposal, rows)}
          >
            <Download className="mr-1 h-3 w-3" />
            CSV
          </Button>
        </div>
      </div>
      )}

      {(globalWarnings.length > 0 || noiseWarningCount > 0) && (
        <div className="shrink-0 rounded-md border border-amber-200/80 bg-amber-50/50 px-2 py-1.5 text-[11px] text-amber-900">
          <button
            type="button"
            className="flex w-full items-center gap-1 text-left font-medium"
            onClick={() => setShowGlobalWarnings((v) => !v)}
          >
            {showGlobalWarnings ? (
              <ChevronDown className="h-3.5 w-3.5" />
            ) : (
              <ChevronRight className="h-3.5 w-3.5" />
            )}
            {globalWarnings.length > 0
              ? `${globalWarnings.length} point${globalWarnings.length > 1 ? 's' : ''} d'attention`
              : phraseAlertesMasquees(noiseWarningCount)}
          </button>
          {showGlobalWarnings && (
            <div className="mt-1 space-y-0.5 pl-5">
              {globalWarnings.map((w, i) => (
                <p key={i}>{w}</p>
              ))}
              {noiseWarningCount > 0 && (
                <p className="text-muted-foreground">
                  {phraseHorsReleve(noiseWarningCount)}
                </p>
              )}
            </div>
          )}
        </div>
      )}

      <AnnotationsReleveBandeau groupes={annotationsReleve} />

      {/* Liste : overflow natif — Radix ScrollArea + max-h seul ne défile pas. */}
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain">
        <div className="space-y-1.5 pr-1">
          {filteredRows.map((row) => {
            const status = rowStatus(row);
            const expanded = expandedKeys.has(row.key);
            const daySum = row.days.reduce((a, d) => a + (d.heures ?? 0), 0);
            const needsAssociate = !row.employeeId || status === 'error';
            const canConfirmVerification = !needsAssociate && isMatchVerificationRow(row);
            const vides = expanded ? joursVides(row.days, periodeDuDocument) : [];
            const videDuJour = (day: EditableDay) =>
              vides.find(
                (v) =>
                  v.jour === day.jour &&
                  v.mois === (day.month ?? proposal.month) &&
                  v.annee === (day.year ?? proposal.year),
              );
            const nonLusDeLaLigne = vides.filter((v) => !v.lu);
            return (
              <div
                key={row.key}
                className={cn(
                  'rounded-md border px-2 py-1.5',
                  status === 'error' && 'border-destructive/30 bg-destructive/[0.02]',
                  status === 'warning' && 'border-amber-300/60 bg-amber-50/30',
                  status === 'ok' && 'border-border/60',
                  row.key === cleAssociee && 'ring-2 ring-primary/50',
                )}
              >
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    className="shrink-0 text-muted-foreground"
                    onClick={() => toggleExpand(row.key)}
                    aria-label={expanded ? 'Replier' : 'Déplier'}
                  >
                    {expanded ? (
                      <ChevronDown className="h-4 w-4" />
                    ) : (
                      <ChevronRight className="h-4 w-4" />
                    )}
                  </button>
                  <button
                    type="button"
                    className="min-w-0 flex-1 text-left"
                    onClick={() => toggleExpand(row.key)}
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="truncate text-sm font-medium leading-tight">
                        {row.matchedName ?? row.rawName}
                      </span>
                      {row.matricule && (
                        <span className="text-[10px] text-muted-foreground">{row.matricule}</span>
                      )}
                      <StatusBadge row={row} />
                    </div>
                    <p className="text-[11px] text-muted-foreground">
                      {row.days.length} j · {daySum.toFixed(1)} h
                      {row.daysExpectedCount != null && (
                        <span> · couverture {row.daysImportedCount ?? row.days.length}/{row.daysExpectedCount}</span>
                      )}
                      {row.weeklyTotalGap != null && row.weeklyTotalGap > 0.25 && (
                        <span className="text-amber-700"> · Δ {row.weeklyTotalGap.toFixed(2)} h</span>
                      )}
                    </p>
                  </button>
                  {needsAssociate && (
                    <EmployeeAssociateCombobox
                      roster={sortedRoster}
                      value={row.employeeId}
                      compact
                      placeholder="Associer…"
                      excludeEmployeeIds={takenEmployeeIds}
                      emptyMessage="Tous les salariés proposés sont déjà rapprochés — réassignez depuis leur ligne si besoin."
                      onSelect={(id, label) => associateEmployee(row.key, id, label)}
                    />
                  )}
                  {canConfirmVerification && (
                    <Button
                      type="button"
                      size="sm"
                      variant="outline"
                      className="h-7 shrink-0 border-emerald-300 px-2 text-[11px] text-emerald-700 hover:bg-emerald-50 hover:text-emerald-800"
                      onClick={() => confirmVerifiedRow(row.key)}
                    >
                      <Check className="mr-1 h-3.5 w-3.5" />
                      Valider
                    </Button>
                  )}
                  <button
                    type="button"
                    onClick={() => removeRow(row.key)}
                    aria-label={`Retirer ${row.matchedName ?? row.rawName}`}
                    title="Retirer cette ligne"
                    className="shrink-0 rounded p-0.5 text-muted-foreground hover:bg-destructive/10 hover:text-destructive"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>

                {status === 'ok' && phraseResume(resumeAvertissements(row.warnings)) && (
                  <p className="mt-0.5 pl-6 text-[11px] font-medium text-amber-800" data-testid="resume-pointage">
                    {phraseResume(resumeAvertissements(row.warnings))}
                    {!expanded && ' — dépliez la ligne pour voir chaque jour.'}
                  </p>
                )}
                {visibleRowWarnings(row.warnings, status)
                  .filter((warning) => !estAnnotationReleve(warning))
                  .map((warning) => (
                    <p key={warning} className="mt-0.5 pl-6 text-[11px] text-amber-700">
                      {warning}
                    </p>
                  ))}
                <AnnotationsReleveLigne warnings={row.warnings} />
                {needsAssociate && (
                  <p className="mt-0.5 pl-6 text-[11px] text-muted-foreground">
                    {formatDocumentNameHint(row.rawName)}
                  </p>
                )}

                {expanded && (
                  <div className="mt-1.5 space-y-1 border-t pt-1.5 pl-5">
                    {!needsAssociate && (
                      <div className="mb-1 flex justify-end">
                        <EmployeeAssociateCombobox
                          roster={sortedRoster}
                          value={row.employeeId}
                          excludeEmployeeIds={takenEmployeeIds}
                          emptyMessage="Tous les salariés proposés sont déjà rapprochés — réassignez depuis leur ligne si besoin."
                          onSelect={(id, label) => associateEmployee(row.key, id, label)}
                        />
                      </div>
                    )}
                    {row.days.map((day) => {
                      const vide = videDuJour(day);
                      const absent = day.type === TYPE_ABSENT_A_TYPER;
                      return (
                      <div
                        key={`${day.year ?? proposal.year}-${day.month ?? proposal.month}-${day.jour}`}
                        className={cn(
                          'flex flex-wrap items-center gap-1.5 rounded px-1.5 py-1',
                          absent ? 'border border-red-400 bg-red-50' : 'bg-muted/30',
                        )}
                        data-absent-a-typer={absent ? 'true' : undefined}
                      >
                        <span className="w-20 text-[11px] font-medium tabular-nums">
                          {weekdayLabel(day.year ?? proposal.year, day.month ?? proposal.month, day.jour)}{' '}
                          {day.jour}
                          {(day.month ?? proposal.month) !== proposal.month && (
                            <span className="text-muted-foreground">
                              /{String(day.month ?? proposal.month).padStart(2, '0')}
                            </span>
                          )}
                        </span>
                        {absent ? (
                          <span className="text-[11px] font-medium text-red-800">
                            Absent — type à donner au calendrier
                          </span>
                        ) : (
                        <>
                        <Input
                          type="number"
                          step="0.25"
                          min="0"
                          value={day.heures ?? ''}
                          onChange={(e) =>
                            updateDay(row.key, day, {
                              heures: e.target.value === '' ? null : Number(e.target.value),
                            })
                          }
                          className="h-7 w-14 px-1 text-xs"
                        />
                        <Select
                          value={day.type}
                          onValueChange={(v) => updateDay(row.key, day, { type: v })}
                        >
                          <SelectTrigger className="h-7 w-[72px] px-1 text-[11px]">
                            <SelectValue />
                          </SelectTrigger>
                          <SelectContent>
                            {DAY_TYPES.map((t) => (
                              <SelectItem key={t.value} value={t.value} className="text-xs">
                                {t.label}
                              </SelectItem>
                            ))}
                          </SelectContent>
                        </Select>
                        <NatureToggle
                          nature={day.nature}
                          onChange={(n) => updateDay(row.key, day, { nature: n })}
                        />
                        </>
                        )}
                        {libelleBadges(day.punch_entry_raw, day.punch_exit_raw) && (
                          <span
                            className="text-[10px] tabular-nums text-muted-foreground"
                            data-testid="badges-du-jour"
                          >
                            {libelleBadges(day.punch_entry_raw, day.punch_exit_raw)}
                          </span>
                        )}
                        {day.heures_fixees_par_fichier && (
                          <span
                            className="text-[10px] text-muted-foreground"
                            data-testid="heures-retenues-du-fichier"
                          >
                            heures retenues du fichier
                          </span>
                        )}
                        {vide && (
                          <label className="flex items-center gap-1 text-[11px] text-red-800">
                            <Checkbox
                              checked={absent}
                              onCheckedChange={(c) => cocherAbsent(row.key, vide, c === true)}
                              aria-label={`Absent le ${day.jour}`}
                              className="h-3.5 w-3.5"
                            />
                            Absent
                          </label>
                        )}
                        <button
                          type="button"
                          onClick={() => removeDay(row.key, day)}
                          className="ml-auto text-muted-foreground hover:text-destructive"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                        {avertissementsDuJour(row.warnings, day.jour, day.month ?? proposal.month).map((message) => (
                          <p
                            key={message}
                            className="basis-full pl-[5.5rem] text-[10px] text-amber-800"
                            data-testid="avertissement-du-jour"
                          >
                            {message}
                          </p>
                        ))}
                      </div>
                      );
                    })}
                    {nonLusDeLaLigne.length > 0 && (
                      <div className="space-y-1 pt-1" data-testid="jours-non-lus-de-la-ligne">
                        <p className="text-[11px] text-muted-foreground">
                          Jours de la période sans pointage : vides, donc à saisir au calendrier.
                          Cochez « Absent » si la personne n&apos;était pas là.
                        </p>
                        {nonLusDeLaLigne.map((v) => (
                          <div
                            key={`non-lu-${v.annee}-${v.mois}-${v.jour}`}
                            className="flex items-center gap-1.5 rounded border border-dashed border-amber-400/80 px-1.5 py-1"
                          >
                            <span className="w-20 text-[11px] font-medium tabular-nums">
                              {weekdayLabel(v.annee, v.mois, v.jour)} {v.jour}
                              {v.mois !== proposal.month && (
                                <span className="text-muted-foreground">
                                  /{String(v.mois).padStart(2, '0')}
                                </span>
                              )}
                            </span>
                            <span className="text-[11px] text-muted-foreground">Vide</span>
                            <label className="ml-2 flex items-center gap-1 text-[11px] text-red-800">
                              <Checkbox
                                checked={false}
                                onCheckedChange={(c) => cocherAbsent(row.key, v, c === true)}
                                aria-label={`Absent le ${v.jour}`}
                                className="h-3.5 w-3.5"
                              />
                              Absent
                            </label>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}
              </div>
            );
          })}
          {filteredRows.length === 0 && (
            <p className="py-8 text-center text-sm text-muted-foreground">
              Aucun salarié pour ce filtre.
            </p>
          )}
        </div>
      </div>

      {/* Correction par consigne : la liste reste la source de vérité, rien
          n'est persisté — la proposition est simplement remplacée à l'écran. */}
      {onRefine && (
        <div className="shrink-0 border-t pt-2">
          <div className="flex items-center gap-1.5">
            {refineDictation.isSupported && (
              <button
                type="button"
                onClick={() =>
                  refineDictation.isListening
                    ? refineDictation.stop()
                    : refineDictation.start()
                }
                aria-label={
                  refineDictation.isListening
                    ? 'Arrêter la dictée'
                    : 'Dicter une correction'
                }
                disabled={isRefining}
                className={cn(
                  'flex h-8 w-8 shrink-0 items-center justify-center rounded-full border transition-all',
                  refineDictation.isListening
                    ? 'border-primary bg-primary text-primary-foreground'
                    : 'border-border bg-background text-muted-foreground hover:border-primary/50 hover:text-foreground',
                )}
              >
                {refineDictation.isListening ? (
                  <Square className="h-3.5 w-3.5 fill-current" />
                ) : (
                  <Mic className="h-3.5 w-3.5" />
                )}
              </button>
            )}
            <Input
              value={refineText}
              onChange={(e) => setRefineText(e.target.value)}
              placeholder="Corriger la proposition : ex. « vendredi à 8h », « mets le samedi en week-end »…"
              className="h-8 text-xs"
              disabled={isRefining}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  void handleRefine();
                }
              }}
            />
            <Button
              type="button"
              size="sm"
              className="h-8 shrink-0"
              onClick={() => void handleRefine()}
              disabled={isRefining || !refineText.trim()}
            >
              {isRefining ? (
                <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
              ) : (
                <Send className="mr-1.5 h-3.5 w-3.5" />
              )}
              Corriger
            </Button>
          </div>
          {isRefining && (
            <p className="mt-1 text-[11px] text-muted-foreground">
              Correction en cours — la liste sera mise à jour, rien n&apos;est
              enregistré.
            </p>
          )}
        </div>
      )}

      {/* Pied fixe */}
      {phraseRemplaces && (
        <p
          className="shrink-0 rounded-md border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs text-amber-950"
          data-testid="jours-deja-saisis"
        >
          {phraseRemplaces}
        </p>
      )}
      {lectureExistanteEnEchec && (
        <p
          className="shrink-0 rounded-md border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs text-amber-950"
          data-testid="lecture-deja-saisis-en-echec"
        >
          Les heures déjà saisies n’ont pas pu être lues : l’import remplacera celles qui existent
          sans que ce contrôle puisse les citer.
        </p>
      )}
      {phraseAbsents && (
        <p
          className="shrink-0 rounded-md border border-red-400 bg-red-50 px-3 py-1.5 text-xs text-red-900"
          data-testid="jours-absents-coches"
        >
          {phraseAbsents}
        </p>
      )}
      {phraseNonLus && (
        <p
          className="shrink-0 rounded-md border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs text-amber-950"
          data-testid="jours-non-lus"
        >
          {phraseNonLus}
        </p>
      )}
      {phraseIgnorees && (
        <p
          className="shrink-0 rounded-md border border-amber-300 bg-amber-50 px-3 py-1.5 text-xs text-amber-950"
          data-testid="lignes-non-enregistrees"
        >
          {phraseIgnorees} Associez-les ou retirez-les, sinon leurs jours ne seront pas écrits.
        </p>
      )}
      <div className="flex shrink-0 items-center justify-between border-t pt-2">
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={onBack}
          disabled={isSaving || isRefining}
        >
          Retour
        </Button>
        <Button
          type="button"
          size="sm"
          onClick={() => void handleSave()}
          disabled={isSaving || isRefining}
        >
          {isSaving ? (
            <Loader2 className="mr-2 h-4 w-4 animate-spin" />
          ) : (
            <Check className="mr-2 h-4 w-4" />
          )}
          Enregistrer ({savableRows.length} · {reimport ? bilan.joursEcrits : totalDaysToSave} j)
        </Button>
      </div>
    </div>
  );
}
