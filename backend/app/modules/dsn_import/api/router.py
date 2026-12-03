"""Routes API import DSN.

Super admin : tout, comme avant. RH ou administrateur de société (E4,
30/11/2026) : import vers ses seules sociétés, ses seuls lots ; la révocation
d'une période, la matrice de couverture et le suivi des retards restent à
l'équipe Martine (`verify_super_admin`). « Annuler ce dépôt » (V2, 02/12) et
« Réinitialiser cette société de test » (02/12 au soir) : les mêmes droits que
pour valider (RH ou administrateur de la société, hors consultation).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from app.core.security import get_current_user
from app.modules.dsn_import.api.dependencies import (
    verifier_l_acces_import,
    verify_dsn_importer,
    verify_super_admin,
    verify_super_admin_or_company_access,
)
from app.modules.dsn_import.application import annulation_depot, reinitialisation, service
from app.modules.dsn_import.application.perimetre import ImportRefuse, PerimetreImport
from app.modules.dsn_import.schemas.requests import (
    ActivateImportedEmployeeBody,
    DsnImportAnnulerBody,
    DsnImportCommitBody,
    DsnImportRevalidateBody,
    DsnImportRevokePeriodBody,
    DsnImportWorkforceResolutionsBody,
    ReinitialiserSocieteBody,
)
from app.modules.dsn_import.schemas.responses import (
    ActivateImportedEmployeeResponse,
    DsnImportAnnulationApercu,
    DsnImportAnnulationResponse,
    DsnImportAnomaly,
    DsnImportBatchDetailResponse,
    DsnImportBatchListResponse,
    DsnImportBatchSummary,
    DsnImportCommitStartResponse,
    DsnImportCompany,
    DsnImportCompanyListResponse,
    DsnCoverageAdminSummary,
    DsnCoverageAdminMatrixResponse,
    DsnCoverageResponse,
    DsnImportItemPreview,
    DsnImportParseResponse,
    DsnImportRevalidateResponse,
    DsnImportRevokePeriodResponse,
    ReinitialisationApercu,
    ReinitialisationResponse,
    SocieteDeTestResponse,
)

router = APIRouter(prefix="/api/dsn-import", tags=["Import DSN"])


def _resume_du_lot(r: Dict[str, Any], lots: List[Dict[str, Any]]) -> DsnImportBatchSummary:
    """Un lot de l'historique, avec « Annuler ce dépôt » décidé par le serveur."""
    annulable, raison = annulation_depot.annulabilite(r, lots)
    en_suspens = annulation_depot.phrase_en_suspens(r)
    return DsnImportBatchSummary(
        id=str(r["id"]),
        uploaded_by=str(r.get("uploaded_by", "")),
        file_names=r.get("file_names") or [],
        siren=r.get("siren"),
        period_min=r.get("period_min"),
        period_max=r.get("period_max"),
        status=r.get("status", "parsed"),
        summary=_resume_public(r.get("summary")),
        created_at=r.get("created_at"),
        updated_at=r.get("updated_at"),
        annulable=annulable,
        annulable_raison=raison,
        annulation_en_suspens=en_suspens,
    )


def _resume_public(summary: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Le résumé du lot sans la photo d'avant le dépôt (identifiants de lignes,
    réservés à l'annulation)."""
    public = {k: v for k, v in (summary or {}).items() if k != annulation_depot.CLE_PHOTO}
    annulation = public.get(annulation_depot.CLE_ANNULATION)
    if isinstance(annulation, dict):
        # La liste notée (fiches, fichiers) ne sert qu'à relancer : elle reste au serveur.
        public[annulation_depot.CLE_ANNULATION] = {k: v for k, v in annulation.items() if k != "a_retirer"}
    return public


@router.post("/parse", response_model=DsnImportParseResponse)
async def parse_dsn_files(
    files: List[UploadFile] = File(...),
    import_mode: Optional[str] = Query(default="onboarding"),
    target_company_id: Optional[str] = Query(default=None),
    intended_period: Optional[str] = Query(default=None),
    ctx: PerimetreImport = Depends(verify_dsn_importer),
    current_user=Depends(get_current_user),
) -> DsnImportParseResponse:
    """Upload et analyse de un ou plusieurs fichiers DSN."""
    verifier_l_acces_import(current_user, target_company_id)
    if not files:
        raise HTTPException(status_code=400, detail="Aucun fichier fourni.")

    payloads: List[tuple[str, bytes]] = []
    for f in files:
        content = await f.read()
        if not content:
            raise HTTPException(status_code=400, detail=f"Fichier vide : {f.filename}")
        payloads.append((f.filename or "dsn.txt", content))

    try:
        result = service.parse_and_stage(
            payloads,
            uploaded_by=ctx.user_id,
            import_mode=import_mode,
            target_company_id=target_company_id,
            intended_period=intended_period,
            perimetre=ctx,
        )
    except ImportRefuse as e:
        raise HTTPException(status_code=403, detail=e.message) from e
    except RuntimeError as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

    return DsnImportParseResponse(**result)


@router.get("/coverage", response_model=DsnCoverageResponse)
def get_dsn_coverage(
    ctx: Dict[str, Any] = Depends(verify_super_admin_or_company_access),
) -> DsnCoverageResponse:
    """Couverture DSN (mois importés, trous, statut) pour une entreprise."""
    company_id = str(ctx["company_id"])
    try:
        data = service.get_company_coverage(company_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="Entreprise introuvable.") from None
    return DsnCoverageResponse(**data)


@router.get("/coverage/admin-summary", response_model=DsnCoverageAdminSummary)
def get_dsn_admin_summary(
    _super_admin: Dict[str, Any] = Depends(verify_super_admin),
) -> DsnCoverageAdminSummary:
    """Entreprises en retard d'import DSN (super-admin)."""
    data = service.get_admin_late_summary()
    return DsnCoverageAdminSummary(**data)


@router.get("/coverage/admin-matrix", response_model=DsnCoverageAdminMatrixResponse)
def get_dsn_admin_matrix(
    year: Optional[int] = Query(default=None),
    _super_admin: Dict[str, Any] = Depends(verify_super_admin),
) -> DsnCoverageAdminMatrixResponse:
    """Matrice couverture DSN (entreprises × mois) pour une année."""
    from datetime import date

    y = year if year is not None else date.today().year
    if y < 2000 or y > 2100:
        raise HTTPException(status_code=400, detail="Année invalide.")
    data = service.get_admin_coverage_matrix(y)
    return DsnCoverageAdminMatrixResponse(**data)


@router.post("/coverage/revoke-period", response_model=DsnImportRevokePeriodResponse)
def revoke_dsn_period_import(
    body: DsnImportRevokePeriodBody,
    super_admin: Dict[str, Any] = Depends(verify_super_admin),
) -> DsnImportRevokePeriodResponse:
    """Supprime l'import DSN d'un mois (cumuls + couverture), sans réimporter."""
    try:
        result = service.revoke_period_import(
            body.company_id,
            body.period,
            revoked_by=str(super_admin.get("user_id")),
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Entreprise introuvable.") from None
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return DsnImportRevokePeriodResponse(**result)


@router.get("/batches/pending", response_model=DsnImportBatchListResponse)
def list_pending_import_batches(
    limit: int = 20,
    ctx: PerimetreImport = Depends(verify_dsn_importer),
) -> DsnImportBatchListResponse:
    rows = service.list_pending_batches(limit=limit, perimetre=ctx)
    batches = [_resume_du_lot(r, rows) for r in rows]
    return DsnImportBatchListResponse(batches=batches)


@router.get("/companies", response_model=DsnImportCompanyListResponse)
def list_attribution_companies(
    ctx: PerimetreImport = Depends(verify_dsn_importer),
) -> DsnImportCompanyListResponse:
    """Entreprises existantes proposées pour rattacher un import DSN (un RH : les siennes)."""
    rows = service.list_attribution_companies(perimetre=ctx)
    return DsnImportCompanyListResponse(
        companies=[DsnImportCompany(**r) for r in rows]
    )


@router.get("/batches", response_model=DsnImportBatchListResponse)
def list_import_batches(
    limit: int = 50,
    ctx: PerimetreImport = Depends(verify_dsn_importer),
) -> DsnImportBatchListResponse:
    rows = service.list_batches(limit=limit, perimetre=ctx)
    batches = [_resume_du_lot(r, rows) for r in rows]
    return DsnImportBatchListResponse(batches=batches)


@router.get("/batches/{batch_id}", response_model=DsnImportBatchDetailResponse)
def get_import_batch(
    batch_id: str,
    ctx: PerimetreImport = Depends(verify_dsn_importer),
) -> DsnImportBatchDetailResponse:
    detail = service.get_batch_detail(batch_id, perimetre=ctx)
    if not detail:
        raise HTTPException(status_code=404, detail="Batch introuvable.")
    b = detail["batch"]
    return DsnImportBatchDetailResponse(
        batch=_resume_du_lot(b, [b]),
        items=detail.get("items") or [],
        preview=detail.get("preview") or {},
        summary=_resume_public(detail.get("summary")),
    )


@router.post("/batches/{batch_id}/revalidate", response_model=DsnImportRevalidateResponse)
def revalidate_import_batch(
    batch_id: str,
    body: DsnImportRevalidateBody,
    ctx: PerimetreImport = Depends(verify_dsn_importer),
    current_user=Depends(get_current_user),
) -> DsnImportRevalidateResponse:
    """Recalcule anomalies après éditions preview (SIRET, NIR, rattachement…)."""
    verifier_l_acces_import(current_user, body.target_company_id)
    try:
        result = service.revalidate_preview(
            batch_id,
            payload_edits=body.payload_edits,
            target_company_id=body.target_company_id,
            perimetre=ctx,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Batch introuvable.") from None
    except ImportRefuse as e:
        raise HTTPException(status_code=403, detail=e.message) from e
    except annulation_depot.LotAnnule as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    return DsnImportRevalidateResponse(
        anomalies=[DsnImportAnomaly(**a) for a in result.get("anomalies") or []],
        can_commit=bool(result.get("can_commit")),
        summary=result.get("summary") or {},
        items=[DsnImportItemPreview(**it) for it in result.get("items") or []],
    )


@router.patch("/batches/{batch_id}/workforce-resolutions")
def save_workforce_resolutions(
    batch_id: str,
    body: DsnImportWorkforceResolutionsBody,
    ctx: PerimetreImport = Depends(verify_dsn_importer),
) -> Dict[str, Any]:
    """Enregistre les décisions de réconciliation effectifs avant commit."""
    try:
        resolutions = [r.model_dump(mode="json") for r in body.resolutions]
        return service.save_workforce_resolutions(batch_id, resolutions, perimetre=ctx)
    except LookupError:
        raise HTTPException(status_code=404, detail="Batch introuvable.") from None
    except annulation_depot.LotAnnule as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post("/batches/{batch_id}/commit", response_model=DsnImportCommitStartResponse)
def commit_import_batch(
    batch_id: str,
    body: DsnImportCommitBody,
    background_tasks: BackgroundTasks,
    ctx: PerimetreImport = Depends(verify_dsn_importer),
    current_user=Depends(get_current_user),
) -> DsnImportCommitStartResponse:
    """
    Lance l'import DSN en arrière-plan.

    Le commit (création groupe / entreprises / salariés / cumuls) peut être long.
    On bascule le batch en 'committing' et on exécute le travail via une tâche
    d'arrière-plan : l'import se poursuit même si le client quitte ou recharge la page.
    Le front interroge ensuite GET /batches/{id} jusqu'au statut committed | failed.
    """
    verifier_l_acces_import(current_user, body.target_company_id)
    try:
        workforce_resolutions = [r.model_dump(mode="json") for r in body.workforce_resolutions]
        should_launch = service.begin_commit(
            batch_id,
            overrides=body.overrides,
            payload_edits=body.payload_edits,
            target_company_id=body.target_company_id,
            import_mode=body.import_mode,
            replace_existing_periods=body.replace_existing_periods,
            workforce_resolutions=workforce_resolutions,
            current_user_id=ctx.user_id,
            remove_orphan_imported_employees=body.remove_orphan_imported_employees,
            perimetre=ctx,
            reprendre_les_cumuls=body.reprendre_les_cumuls,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Batch introuvable.") from None
    except ImportRefuse as e:
        raise HTTPException(status_code=403, detail=e.message) from e
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e

    if should_launch:
        if not ctx.super_admin:
            # Les décisions d'effectifs du RH visent les salariés des écarts calculés.
            workforce_resolutions = service.aligner_les_resolutions_sur_les_ecarts(
                (service.lot_du_perimetre(batch_id, ctx) or {}).get("summary") or {},
                workforce_resolutions,
            )
        background_tasks.add_task(
            service.run_commit,
            batch_id,
            body.overrides,
            body.payload_edits,
            body.target_company_id,
            workforce_resolutions,
            ctx.user_id,
            body.remove_orphan_imported_employees,
            ctx,
            body.reprendre_les_cumuls,
        )

    return DsnImportCommitStartResponse(status="committing", batch_id=batch_id)


@router.get("/batches/{batch_id}/annulation", response_model=DsnImportAnnulationApercu)
def apercu_de_l_annulation(
    batch_id: str,
    ctx: PerimetreImport = Depends(verify_dsn_importer),
    current_user=Depends(get_current_user),
) -> DsnImportAnnulationApercu:
    """Ce que « Annuler ce dépôt » retirerait, ou pourquoi c'est refusé. Lecture seule."""
    try:
        apercu = annulation_depot.apercu(batch_id, perimetre=ctx)
    except LookupError:
        raise HTTPException(status_code=404, detail="Dépôt introuvable : rien à annuler.") from None
    except annulation_depot.AnnulationRefusee as e:
        raise HTTPException(status_code=409, detail=e.message) from e
    if apercu.get("company_id"):
        verifier_l_acces_import(current_user, apercu["company_id"])
    return DsnImportAnnulationApercu(**apercu)


@router.post("/batches/{batch_id}/annuler", response_model=DsnImportAnnulationResponse)
def annuler_le_depot(
    batch_id: str,
    body: DsnImportAnnulerBody,
    ctx: PerimetreImport = Depends(verify_dsn_importer),
    current_user=Depends(get_current_user),
) -> DsnImportAnnulationResponse:
    """Annule un dépôt qui a rempli une société vierge et la remet telle qu'avant ;
    les bulletins en brouillon de ses salariés partent avec eux.

    Refus (409, rien n'est écrit) : bulletin validé ou remis, DSN envoyée, saisie
    du mois, avance, saisie sur salaire, prêt, compte réel, autre dépôt, société
    qui n'était pas vierge, nom mal tapé. Dans une société de test, le refus
    propose « Réinitialiser cette société de test »."""
    try:
        company_id = annulation_depot.societe_du_lot(batch_id, perimetre=ctx)
        if company_id:
            verifier_l_acces_import(current_user, company_id)
        resultat = annulation_depot.annuler(
            batch_id, confirmation=body.confirmation, perimetre=ctx, user_id=ctx.user_id
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Dépôt introuvable : rien à annuler.") from None
    except annulation_depot.AnnulationRefusee as e:
        raise HTTPException(status_code=409, detail=e.message) from e
    except annulation_depot.AnnulationInterrompue as e:
        raise HTTPException(status_code=500, detail=e.message) from e
    return DsnImportAnnulationResponse(**resultat)


@router.get("/societes/{company_id}/societe-de-test", response_model=SocieteDeTestResponse)
def societe_de_test(
    company_id: str,
    ctx: PerimetreImport = Depends(verify_dsn_importer),
    current_user=Depends(get_current_user),
) -> SocieteDeTestResponse:
    """L'action « Réinitialiser cette société de test » s'affiche-t-elle ? Lecture seule."""
    verifier_l_acces_import(current_user, company_id)
    return SocieteDeTestResponse(
        company_id=company_id, societe_de_test=reinitialisation.est_de_test(company_id, perimetre=ctx)
    )


@router.get("/societes/{company_id}/reinitialisation", response_model=ReinitialisationApercu)
def apercu_de_la_reinitialisation(
    company_id: str,
    ctx: PerimetreImport = Depends(verify_dsn_importer),
    current_user=Depends(get_current_user),
) -> ReinitialisationApercu:
    """Ce que « Réinitialiser cette société de test » retirerait, compté, ou le refus
    (« Réservé aux sociétés de test »). Lecture seule."""
    verifier_l_acces_import(current_user, company_id)
    try:
        apercu = reinitialisation.apercu(company_id, perimetre=ctx)
    except LookupError:
        raise HTTPException(status_code=404, detail="Société introuvable : rien à réinitialiser.") from None
    return ReinitialisationApercu(**apercu)


@router.post("/societes/{company_id}/reinitialiser", response_model=ReinitialisationResponse)
def reinitialiser_la_societe(
    company_id: str,
    body: ReinitialiserSocieteBody,
    ctx: PerimetreImport = Depends(verify_dsn_importer),
    current_user=Depends(get_current_user),
) -> ReinitialisationResponse:
    """Remet une société de test entièrement à vide (salariés, bulletins validés
    compris, DSN de test, fichiers, dépôts, identité) ; le nom, la marque et les
    accès des autres comptes restent.

    Refus (409, rien n'est écrit) : société qui n'est pas de test, bulletin en
    cours de calcul, dépôt en cours de validation, nom mal tapé. Arrêt en route
    (500) : la phrase dit ce qui est déjà retiré, et qu'un nouveau clic finit."""
    verifier_l_acces_import(current_user, company_id)
    try:
        resultat = reinitialisation.reinitialiser(
            company_id, confirmation=body.confirmation, perimetre=ctx, user_id=ctx.user_id
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="Société introuvable : rien à réinitialiser.") from None
    except annulation_depot.AnnulationRefusee as e:
        raise HTTPException(status_code=409, detail=e.message) from e
    except annulation_depot.AnnulationInterrompue as e:
        raise HTTPException(status_code=500, detail=e.message) from e
    return ReinitialisationResponse(**resultat)


@router.post("/employees/activate", response_model=ActivateImportedEmployeeResponse)
def activate_imported_employee(
    body: ActivateImportedEmployeeBody,
    ctx: PerimetreImport = Depends(verify_dsn_importer),
    current_user=Depends(get_current_user),
) -> ActivateImportedEmployeeResponse:
    """Crée le compte Auth d'un salarié importé DSN (activation différée)."""
    verifier_l_acces_import(current_user, body.company_id)
    try:
        result = service.activate_imported_employee(
            employee_id=body.employee_id,
            company_id=body.company_id,
            email=body.email,
            granted_by_user_id=ctx.user_id,
        )
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

    return ActivateImportedEmployeeResponse(
        employee_id=str(result["employee_id"]),
        user_id=str(result["user_id"]),
        email=str(result["email"]),
        generated_password=str(result["generated_password"]),
    )
