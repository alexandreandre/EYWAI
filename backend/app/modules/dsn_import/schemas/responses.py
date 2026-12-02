"""Schémas API import DSN."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, model_validator


class DsnImportItemPreview(BaseModel):
    item_type: str
    source_ref: str
    action: str = "create"
    mapped_payload: Dict[str, Any] = Field(default_factory=dict)
    label: Optional[str] = None
    needs_review: Optional[bool] = None
    review_reasons: Optional[List[str]] = None
    preview_columns: Optional[Dict[str, Any]] = None
    employee_count: Optional[int] = None
    editable_fields: Optional[Dict[str, str]] = None
    is_scaffold: Optional[bool] = None
    is_existing: Optional[bool] = None
    existing_employee_id: Optional[str] = None
    existing_company_id: Optional[str] = None
    existing_company_name: Optional[str] = None


class DsnImportCompany(BaseModel):
    """Entreprise existante proposée pour le rattachement d'un import DSN."""

    id: str
    company_name: str
    siret: Optional[str] = None
    siren: Optional[str] = None
    group_id: Optional[str] = None
    group_name: Optional[str] = None
    is_active: bool = True


class DsnImportCompanyListResponse(BaseModel):
    companies: List[DsnImportCompany]


class DsnImportIssue(BaseModel):
    code: str
    message: str
    hint: Optional[str] = None
    severity: str = "error"
    source_ref: Optional[str] = None
    item_label: Optional[str] = None
    meta: Optional[Dict[str, Any]] = None


class DsnImportAnomaly(DsnImportIssue):
    type: str = ""

    @model_validator(mode="before")
    @classmethod
    def _normalize_anomaly_fields(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        raw_type = str(out.get("type") or "")
        if not out.get("code"):
            if raw_type and raw_type not in ("error", "warning"):
                out["code"] = raw_type
            elif out.get("severity") == "blocking" or raw_type == "error":
                out["code"] = "validation_error"
            else:
                out["code"] = "validation_warning"
        if not out.get("type"):
            out["type"] = out["code"]
        return out


class DsnImportParseResponse(BaseModel):
    batch_id: str
    summary: Dict[str, Any]
    anomalies: List[DsnImportAnomaly]
    items: List[DsnImportItemPreview]
    can_commit: bool


class DsnImportCommitRequest(BaseModel):
    overrides: Dict[str, str] = Field(
        default_factory=dict,
        description="Map source_ref -> action (create|update|skip)",
    )


class ImportedEmployeeSummary(BaseModel):
    employee_id: str
    company_id: str
    full_name: str
    placeholder_email: Optional[str] = None
    employment_status: Optional[str] = None


class DsnImportCommitError(DsnImportIssue):
    pass


class DsnImportCommitResponse(BaseModel):
    stats: Dict[str, int]
    errors: List[DsnImportCommitError] = Field(default_factory=list)
    error_messages: List[str] = Field(default_factory=list)
    group_id: Optional[str] = None
    companies: Dict[str, str] = Field(default_factory=dict)
    imported_employees: List[ImportedEmployeeSummary] = Field(default_factory=list)


class DsnImportCommitStartResponse(BaseModel):
    """Réponse immédiate au lancement d'un commit asynchrone."""

    status: str = "committing"
    batch_id: str


class ActivateImportedEmployeeResponse(BaseModel):
    employee_id: str
    user_id: str
    email: str
    generated_password: str


class DsnImportBatchSummary(BaseModel):
    id: str
    uploaded_by: str
    file_names: List[str] = Field(default_factory=list)
    siren: Optional[str] = None
    period_min: Optional[str] = None
    period_max: Optional[str] = None
    status: str
    summary: Dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    #: « Annuler ce dépôt » proposé (calculé par le serveur, sans lire la société :
    #: le dialogue refait l'examen complet), et sinon pourquoi.
    annulable: bool = False
    annulable_raison: Optional[str] = None
    #: Une annulation en cours, ou arrêtée sans finir (dont un serveur coupé) : la phrase.
    annulation_en_suspens: Optional[str] = None


class DsnImportBatchDetailResponse(BaseModel):
    batch: DsnImportBatchSummary
    items: List[Dict[str, Any]]
    preview: Dict[str, Any] = Field(default_factory=dict)
    summary: Dict[str, Any] = Field(default_factory=dict)


class DsnImportBatchListResponse(BaseModel):
    batches: List[DsnImportBatchSummary]


class DsnImportRevalidateResponse(BaseModel):
    anomalies: List[DsnImportAnomaly]
    can_commit: bool
    summary: Dict[str, Any] = Field(default_factory=dict)
    items: List[DsnImportItemPreview] = Field(default_factory=list)


class DsnCoverageTimelineMonth(BaseModel):
    period: str
    month: int
    state: str


class DsnCoverageBatchRef(BaseModel):
    batch_id: str
    created_at: Optional[str] = None
    period_min: Optional[str] = None
    period_max: Optional[str] = None
    import_mode: Optional[str] = None
    periods: List[str] = Field(default_factory=list)


class DsnCoverageResponse(BaseModel):
    company_id: str
    dsn_sync_mode: str
    status: str
    expected_last_period: str
    import_cutoff_period: str | None = None
    next_import_period: Optional[str] = None
    last_period: Optional[str] = None
    last_import_at: Optional[str] = None
    months_covered: List[str] = Field(default_factory=list)
    gaps: List[str] = Field(default_factory=list)
    timeline: List[DsnCoverageTimelineMonth] = Field(default_factory=list)
    batch_count: int = 0
    recent_batches: List[DsnCoverageBatchRef] = Field(default_factory=list)
    alerts: List[Dict[str, Any]] = Field(default_factory=list)


class DsnCoverageAdminSummary(BaseModel):
    late_count: int
    companies: List[Dict[str, Any]] = Field(default_factory=list)
    all_companies: List[Dict[str, Any]] = Field(default_factory=list)


class DsnCoverageMatrixCompany(BaseModel):
    company_id: str
    company_name: Optional[str] = None
    group_name: Optional[str] = None
    siret: Optional[str] = None
    dsn_sync_mode: str
    status: str
    expected_last_period: str
    import_cutoff_period: str | None = None
    last_period: Optional[str] = None
    last_import_at: Optional[str] = None
    gaps_count: int = 0
    months_covered: List[str] = Field(default_factory=list)
    timeline: List[DsnCoverageTimelineMonth] = Field(default_factory=list)


class DsnCoverageAdminMatrixResponse(BaseModel):
    year: int
    companies: List[DsnCoverageMatrixCompany] = Field(default_factory=list)


class DsnImportRevokePeriodResponse(BaseModel):
    company_id: str
    period: str
    cumuls_deleted: int = 0


class DsnImportAnnulationApercu(BaseModel):
    """Ce que « Annuler ce dépôt » retirerait, ou pourquoi c'est refusé (V2, 02/12)."""

    batch_id: str
    possible: bool
    refus: Optional[str] = None
    company_id: Optional[str] = None
    nom_actuel: Optional[str] = None
    nom_avant: Optional[str] = None
    salaries: int = 0
    #: Bulletins en brouillon des salariés du dépôt : supprimés avec eux.
    brouillons: int = 0
    #: Refus dans une société de test : l'écran propose « Réinitialiser ».
    reinitialisable: bool = False
    comptes: int = 0
    acces_gardes: int = 0
    bascule: Optional[str] = None
    periode_min: Optional[str] = None
    periode_max: Optional[str] = None
    avec_photo: bool = False
    #: Ce que l'annulation retirera, table par table (lignes) : pour l'équipe Martine.
    lignes_a_retirer: Dict[str, int] = Field(default_factory=dict)
    #: En clair pour l'écran : données de la DSN, et ce qui a été créé après le dépôt.
    donnees_dsn: List[str] = Field(default_factory=list)
    crees_apres: List[str] = Field(default_factory=list)
    #: Lignes de journaux et d'historiques retirées (dites à part).
    journaux: int = 0
    #: Réglages de la société changés après le dépôt : ils restent tels quels.
    reglages_gardes: int = 0
    comptes_gardes_ailleurs: int = 0
    equipes_gardees: int = 0
    laissees: List[str] = Field(default_factory=list)
    #: Une annulation arrêtée en route : ce qu'elle a dit (déjà retiré, relancer).
    annulation_en_suspens: Optional[str] = None


class DsnImportAnnulationResponse(BaseModel):
    """Ce que l'annulation a retiré, et la phrase à montrer."""

    batch_id: str
    company_id: str
    nom_avant_annulation: Optional[str] = None
    nom_apres_annulation: Optional[str] = None
    salaries_retires: int = 0
    brouillons_retires: int = 0
    comptes_retires: int = 0
    comptes_gardes_ailleurs: int = 0
    comptes_gardes_adresse_reelle: int = 0
    acces_gardes: int = 0
    fichiers_retires: int = 0
    cumuls_effaces: int = 0
    dossiers_partages: int = 0
    lignes_retirees: Dict[str, int] = Field(default_factory=dict)
    bascule_retiree: bool = False
    tables_laissees: List[str] = Field(default_factory=list)
    equipes_gardees: int = 0
    reglages_gardes: int = 0
    vierge: bool = False
    message: str


class SocieteDeTestResponse(BaseModel):
    """L'action « Réinitialiser cette société de test » s'affiche-t-elle ?"""

    company_id: str
    societe_de_test: bool = False


class ReinitialisationApercu(BaseModel):
    """Ce que « Réinitialiser cette société de test » retirerait, ou le refus (02/12)."""

    company_id: str
    possible: bool
    refus: Optional[str] = None
    #: Le nom d'aujourd'hui : à taper pour confirmer.
    nom: Optional[str] = None
    #: Le nom que la société reprend (celui d'avant son premier dépôt, sinon le même).
    nom_rendu: Optional[str] = None
    societe_de_test: bool = False
    salaries: int = 0
    bulletins: int = 0
    bulletins_valides: int = 0
    bulletins_brouillons: int = 0
    dsn: int = 0
    saisies: int = 0
    absences: int = 0
    avances: int = 0
    prets: int = 0
    saisies_sur_salaire: int = 0
    documents: int = 0
    fichiers: int = 0
    cumuls: int = 0
    bascule: bool = False
    lots: int = 0
    lots_gardes: int = 0
    comptes: int = 0
    comptes_gardes_ailleurs: int = 0
    acces_retires: int = 0
    acces_gardes: int = 0
    equipes_gardees: int = 0
    autres_lignes: int = 0
    #: Table par table : pour l'équipe Martine.
    lignes_a_retirer: Dict[str, int] = Field(default_factory=dict)
    #: En clair pour l'écran, une phrase par point.
    retire: List[str] = Field(default_factory=list)
    garde: List[str] = Field(default_factory=list)
    #: Une réinitialisation arrêtée en route : ce qu'elle a dit (déjà retiré, relancer).
    reinitialisation_en_suspens: Optional[str] = None


class ReinitialisationResponse(BaseModel):
    """Ce que la réinitialisation a retiré, et la phrase à montrer."""

    company_id: str
    nom: Optional[str] = None
    nom_rendu: Optional[str] = None
    salaries: int = 0
    bulletins: int = 0
    dsn: int = 0
    fichiers_retires: int = 0
    cumuls_effaces: int = 0
    dossiers_partages: int = 0
    lots_retires: int = 0
    comptes_retires: int = 0
    comptes_gardes_ailleurs: int = 0
    comptes_gardes_adresse_reelle: int = 0
    acces_retires: int = 0
    acces_gardes: int = 0
    lignes_retirees: Dict[str, int] = Field(default_factory=dict)
    retire: List[str] = Field(default_factory=list)
    garde: List[str] = Field(default_factory=list)
    vierge: bool = False
    message: str
