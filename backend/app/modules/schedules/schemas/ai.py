"""
Schémas Pydantic pour la saisie assistée du calendrier (page Calendriers RH).

Deux entrées possibles produisent la même proposition (non persistée) :
- instruction en langage naturel (texte / dictée vocale transcrite côté client) ;
- relevé de pointeuse (PDF / image) analysé par OCR + LLM.

Chaque jour proposé porte une `nature` : « prevu » (heures prévues, planning
prévisionnel) ou « reel » (heures faites, réalisées). La proposition est ensuite
revue par le RH dans le front, qui persiste vers le calendrier prévu
(POST /planned-calendar) et/ou les heures réelles (POST /actual-hours).
"""

from datetime import date
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

TimesheetScope = Literal["weekly", "monthly", "unknown"]
TimesheetConfidence = Literal["high", "medium", "low"]
DocumentScopeInput = Literal["auto", "weekly", "monthly"]
ReviewStatus = Literal["ok", "warning", "error", "empty"]
MatchMethod = Literal["matricule", "name_exact", "name_fuzzy", "none"]
QualityLevel = Literal["ok", "warning", "error", "info"]

DayNature = Literal["prevu", "reel"]


class RosterEmployee(BaseModel):
    """Employé candidat fourni par le front pour la résolution nom -> id."""

    id: str
    first_name: str
    last_name: str
    time_tracking_id: Optional[str] = None
    # Nom d'usage de la fiche (`employees.nom_usage`), complété côté serveur :
    # une badgeuse ou un relevé porte souvent le nom marital, pas le nom de famille.
    usage_name: str | None = None


class CurrentProposalDay(BaseModel):
    """Jour de la proposition affichée, renvoyé pour une correction ciblée."""

    jour: int
    heures: Optional[float] = None
    type: str = "travail"
    nature: DayNature = "reel"


class CurrentProposalEmployee(BaseModel):
    name: str
    days: List[CurrentProposalDay] = Field(default_factory=list)


class CurrentProposalPayload(BaseModel):
    """État courant de l'écran de revue — source de vérité d'une correction."""

    employees: List[CurrentProposalEmployee] = Field(default_factory=list)


class ParseInstructionRequest(BaseModel):
    """Body POST /api/schedules/assisted-fill/parse-text."""

    year: int
    month: int
    instruction: str = Field(..., min_length=1)
    employees: List[RosterEmployee] = Field(default_factory=list)
    single_employee: bool = False
    broadcast: bool = False
    # Mode correction : la consigne s'applique en delta sur cette proposition.
    current_proposal: Optional[CurrentProposalPayload] = None


class AiDayEntry(BaseModel):
    """Une journée proposée par l'IA pour un employé."""

    jour: int
    heures: Optional[float] = None
    type: str = "travail"
    nature: DayNature = "reel"
    punch_entry_raw: Optional[str] = None
    punch_exit_raw: Optional[str] = None
    # Première entrée et dernière sortie lues sur un relevé PDF (Cegid, banque
    # d'heures), « HH:MM ». Information seulement : contrairement aux badges
    # ci-dessus, elles ne relancent pas la comptabilisation des heures. Gardées
    # au calendrier réel (`debut`/`fin`) pour les primes liées à l'heure de
    # prise de poste (17/11).
    heure_debut: Optional[str] = None
    heure_fin: Optional[str] = None
    # Dernier badge d'un jour où il en manque un : l'arrondi des pointages de la
    # société y voit la sortie s'il tombe à la fin du poste.
    heure_dernier_badge: Optional[str] = None
    shift_code: Optional[str] = None
    # Pause vue entre les paires de badges (relevé à trois paires) : plafonne
    # la pause du créneau (une demi-journée sans déjeuner ne perd pas 45 min).
    punch_break_minutes: Optional[int] = None
    planned_paid_break_minutes: Optional[int] = None
    # Heures en plus à valider, notées par la comptabilisation à l'aperçu : la
    # revue « en attente » n'est créée qu'à l'enregistrement du jour (un aperçu
    # abandonné ne laisse rien derrière lui).
    heures_en_plus_a_valider: Optional[float] = None
    motif_heures_en_plus: Optional[str] = None
    creneau_applique_id: Optional[str] = None
    # Heures du jour décidées par le client dans son fichier (colonne des
    # heures retenues) : le calcul des badges ne les réécrit pas et n'ouvre pas
    # de revue « heures en plus ». Les badges restent affichés.
    heures_fixees_par_fichier: bool = False
    # Heures corrigées (ou ajoutées) par la gestionnaire à la relecture, notées
    # par le serveur : l'arrondi des pointages de la société n'y touche pas.
    heures_corrigees: bool = False
    # Mois/année réels du jour si différents du (year, month) de la proposition
    # (semaine hebdomadaire à cheval sur deux mois). None = utiliser le mois de
    # la proposition, pour compatibilité avec les imports non ancrés.
    year: Optional[int] = None
    month: Optional[int] = None


class TimesheetQualityCheck(BaseModel):
    """Contrôle qualité automatique (total hebdo, match, couverture…)."""

    level: QualityLevel
    code: str
    message: str
    employee_raw_name: Optional[str] = None
    matricule: Optional[str] = None


class AffectedMonth(BaseModel):
    """Mois touché par un relevé (semaine à cheval sur 2 mois)."""

    year: int
    month: int
    days: List[int] = Field(default_factory=list)


class AiEmployeeProposal(BaseModel):
    """Proposition pour un employé : résolution + jours détectés."""

    raw_name: str
    employee_id: Optional[str] = None
    matched_name: Optional[str] = None
    match_confidence: Literal["high", "medium", "none"] = "none"
    match_method: MatchMethod = "none"
    time_tracking_id: Optional[str] = None
    review_status: ReviewStatus = "ok"
    days: List[AiDayEntry] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    weekly_total_pdf: Optional[float] = None
    weekly_total_imported: Optional[float] = None
    weekly_total_gap: Optional[float] = None
    days_expected_count: Optional[int] = None
    days_imported_count: Optional[int] = None
    coverage_ratio: Optional[float] = None
    quality_issue: Optional[str] = None
    # Annotations du relevé, jour par jour (« ven 18/09 « +1 », badgeage
    # incomplet, 3,53 h lues ») : lues et dites, jamais appliquées aux heures.
    # Une ligne qui en porte reste « à vérifier ».
    sheet_annotations: list[str] = Field(default_factory=list)


class ValeurJourImport(BaseModel):
    """Heures et type d'un jour, tels qu'écrits ou relus."""

    heures: Optional[float] = None
    type: Optional[str] = None


class CorrectionALaMainImport(BaseModel):
    """Jour corrigé à la main depuis le premier import, que le fichier relu contredit.

    `import_precedent` : ce qu'avait écrit le lot précédent (None : rien ce
    jour-là) ; `calendrier` : ce qui est au calendrier (None : vide) ;
    `fichier` : ce que relit le fichier. Gardée par défaut à l'enregistrement.
    """

    employee_id: str
    annee: int
    mois: int
    jour: int
    import_precedent: Optional[ValeurJourImport] = None
    calendrier: Optional[ValeurJourImport] = None
    fichier: ValeurJourImport


class LotPrecedent(BaseModel):
    """Le lot validé qui avait déjà importé ce fichier : quand, par qui, combien."""

    batch_id: str
    #: Le fichier déposé aujourd'hui (nom du dépôt).
    fichier: Optional[str] = None
    #: Le nom du lot précédent (« S39.pdf », « 3 fichiers »).
    filename: Optional[str] = None
    valide_le: Optional[str] = None
    valide_par: Optional[str] = None
    jours_ecrits: Optional[int] = None


class ReimportInfo(BaseModel):
    """Relecture d'un fichier déjà importé (« Refaire l'import de ce fichier »)."""

    lots_precedents: List[LotPrecedent] = Field(default_factory=list)
    corrections_a_la_main: List[CorrectionALaMainImport] = Field(default_factory=list)
    #: Noms lus dont l'association faite à la main au lot précédent est reprise.
    associations_reprises: List[str] = Field(default_factory=list)


class AiCalendarProposalResponse(BaseModel):
    """Proposition complète renvoyée au front (jamais écrite directement)."""

    year: int
    month: int
    source: str
    employees: List[AiEmployeeProposal] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    detected_scope: TimesheetScope = "unknown"
    detected_period_start: Optional[date] = None
    detected_period_end: Optional[date] = None
    period_confidence: TimesheetConfidence = "low"
    period_warnings: List[str] = Field(default_factory=list)
    detected_days_count: int = 0
    suggested_year: Optional[int] = None
    suggested_month: Optional[int] = None
    month_auto_corrected: bool = False
    requested_year: Optional[int] = None
    requested_month: Optional[int] = None
    month_correction_message: Optional[str] = None
    quality_checks: List[TimesheetQualityCheck] = Field(default_factory=list)
    detected_format: Optional[str] = None
    parse_confidence: Optional[float] = None
    focus_week_index: Optional[int] = None
    affected_months: List[AffectedMonth] = Field(default_factory=list)
    roster_not_in_document_count: int = 0
    review_summary: Optional[dict] = None
    extraction_method: Optional[str] = None
    extraction_warnings: List[str] = Field(default_factory=list)
    extraction_pages_total: Optional[int] = None
    extraction_pages_processed: Optional[int] = None
    extraction_truncated: bool = False
    extraction_mode: Optional[str] = None
    consensus_conflicts: Optional[int] = None
    # Règles de comptabilisation ayant produit ces heures. Un aperçu mis en
    # cache sous d'autres règles ne doit jamais être resservi.
    calc_fingerprint: Optional[str] = None
    #: Lundi de la semaine demandée à l'import (relevé hebdomadaire ancré) ; fait
    #: partie de la clé du cache d'aperçu : le même fichier ancré sur une autre
    #: semaine n'est pas le même aperçu.
    week_anchor_date: Optional[date] = None
    #: Présent quand le fichier avait déjà été importé et qu'on le relit : le
    #: lot précédent et les jours corrigés à la main depuis, gardés par défaut.
    reimport: Optional[ReimportInfo] = None


class TimesheetExtractStartResponse(BaseModel):
    job_id: str
    status: Literal["queued", "extracting"]


class TimesheetExtractProgress(BaseModel):
    phase: str = "queued"
    pages_total: int = 0
    pages_done: int = 0
    current_page: int = 0
    batch_id: Optional[str] = None
    files_total: Optional[int] = None
    files_done: Optional[int] = None
    #: Fichier en cours d'un lot, nommé par sa semaine (« S28 · feuille.pdf »).
    current_file: Optional[str] = None


class TimesheetExtractJobResponse(BaseModel):
    job_id: str
    status: Literal["queued", "extracting", "completed", "failed", "cancelled"]
    progress: TimesheetExtractProgress = Field(default_factory=TimesheetExtractProgress)
    proposal: Optional[AiCalendarProposalResponse] = None
    error_message: Optional[str] = None
    extraction_warnings: List[str] = Field(default_factory=list)


__all__ = [
    "AffectedMonth",
    "AiCalendarProposalResponse",
    "AiDayEntry",
    "AiEmployeeProposal",
    "CorrectionALaMainImport",
    "DayNature",
    "DocumentScopeInput",
    "LotPrecedent",
    "MatchMethod",
    "ParseInstructionRequest",
    "QualityLevel",
    "ReimportInfo",
    "ReviewStatus",
    "RosterEmployee",
    "TimesheetConfidence",
    "TimesheetExtractJobResponse",
    "TimesheetExtractProgress",
    "TimesheetExtractStartResponse",
    "TimesheetQualityCheck",
    "TimesheetScope",
    "ValeurJourImport",
]
