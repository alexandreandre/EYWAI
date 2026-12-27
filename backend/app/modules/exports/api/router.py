# Router exports — délégation à la couche application uniquement.
# Comportement HTTP identique à api/routers/exports.py (prefix=/api/exports).
from typing import List, Optional, Union

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from app.core.security import get_current_user
from app.modules.access_control.application.service import access_control_service
from app.modules.users.schemas.responses import User
from app.modules.exports.api.dependencies import get_active_company_id
from app.modules.exports.application import service as export_service
from app.core.consultation import EXPORTS_REFUSES_EN_CONSULTATION
from app.modules.exports.application.commands import exports_sans_trace
from app.modules.exports.application import scheduled_exports as scheduled_export_service
from app.modules.exports.application import dispatch as dispatch_service
from app.modules.exports.application import signalements as signalements_service
from app.modules.exports.schemas import (
    ExportPreviewRequest,
    ExportPreviewResponse,
    ExportGenerateRequest,
    ExportGenerateResponse,
    ExportHistoryResponse,
    DSNGenerateResponse,
)
from app.modules.exports.schemas.scheduled_exports import (
    ScheduledExportCreate,
    ScheduledExportOut,
    ScheduledExportRunNowResponse,
    ScheduledExportUpdate,
)
from app.modules.exports.application import accounting_mappings as accounting_mappings_service
from app.modules.exports.infrastructure.payroll_ledger import LedgerImbalanceError
from app.modules.exports.schemas.accounting_mappings import (
    AccountingMappingOut,
    AccountingMappingUpsert,
    AccountingMappingsListResponse,
)
from app.modules.exports.schemas.dispatch import (
    DispatchBanqueRequest,
    DispatchComptaRequest,
    DispatchHistoryResponse,
    DispatchResultResponse,
    DispatchSchedulesResponse,
    DispatchScheduleOut,
    DispatchScheduleRunResponse,
    DispatchScheduleUpsert,
    DispatchStatusResponse,
    MarkDispatchTransmittedRequest,
    MarkDispatchTransmittedResponse,
)

from app.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(
    prefix="/api/exports",
    tags=["Exports"],
)


def _require_rh_exports(current_user: User, company_id: str) -> None:
    if not current_user.has_rh_access_in_company(company_id):
        raise HTTPException(status_code=403, detail="Accès réservé au profil RH.")


def _require_exports_company_access(current_user: User, company_id: str) -> None:
    """Vérifie l'accès RH et l'alignement entreprise active / header."""
    _require_rh_exports(current_user, company_id)
    if current_user.is_platform_admin:
        return
    if str(current_user.active_company_id or "") != str(company_id):
        raise HTTPException(status_code=404, detail="Ressource introuvable")


def _require_bank_dispatch_permission(current_user: User, company_id: str) -> None:
    """Protège l'envoi banque par le droit explicite dédié."""
    if current_user.is_platform_admin:
        return
    if not access_control_service.check_user_has_permission(
        str(current_user.id), company_id, "bank_dispatch.send"
    ):
        raise HTTPException(
            status_code=403,
            detail="Permission d'envoi bancaire requise.",
        )


def _value_error_to_http(e: ValueError) -> HTTPException:
    """Traduit les ValueError du service en HTTPException (400, 404 ou 422)."""
    msg = str(e)
    # Une OD déséquilibrée n'est pas une requête invalide : les données sont
    # correctes, il manque un paramétrage comptable. 422 permet à l'écran de
    # présenter la liste des comptes à renseigner plutôt qu'une erreur générique.
    if isinstance(e, LedgerImbalanceError):
        return HTTPException(status_code=422, detail=msg)
    if "non trouvé" in msg.lower() or "aucun fichier" in msg.lower():
        return HTTPException(status_code=404, detail=msg)
    return HTTPException(status_code=400, detail=msg)


def _exiger_la_societe_active(demandee: Optional[str], active: str) -> None:
    """Un export ne vise que la société active, dont l'accès vient d'être vérifié."""
    if demandee and demandee != active:
        raise HTTPException(
            status_code=403,
            detail="Cet export vise une autre société que la société affichée : "
            "changez de société en haut de l'écran.",
        )


@router.post("/preview", response_model=ExportPreviewResponse)
def preview_export(
    request: ExportPreviewRequest,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    """Prévisualise un export sans générer de fichier."""
    try:
        _require_exports_company_access(current_user, company_id)
        _exiger_la_societe_active(request.company_id, company_id)
        return export_service.preview_export(company_id, request)
    except HTTPException:
        raise
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de preview_export")
        raise HTTPException(status_code=500, detail=str(e))


@router.post(
    "/generate", response_model=Union[ExportGenerateResponse, DSNGenerateResponse]
)
def generate_export(
    request: ExportGenerateRequest,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    """Génère un export et retourne les fichiers.

    Pour un compte en consultation, l'export ne laisse aucune trace dans
    l'historique de la société, et la DSN sort toujours en fichier d'essai.
    """
    try:
        _require_exports_company_access(current_user, company_id)
        _exiger_la_societe_active(request.company_id, company_id)
        if current_user.consultation:
            if request.export_type in EXPORTS_REFUSES_EN_CONSULTATION:
                raise HTTPException(
                    status_code=403,
                    detail="Accès en consultation : les fichiers de virement bancaire "
                    "restent réservés à la société.",
                )
            if request.export_type == "dsn_mensuelle":
                request.filters = {**(request.filters or {}), "essai": True}
            with exports_sans_trace():
                return export_service.generate_export(
                    company_id, current_user.id, request
                )
        return export_service.generate_export(company_id, current_user.id, request)
    except HTTPException:
        raise
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de generate_export")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/fiche-individuelle/{employee_id}")
def fiche_individuelle(
    employee_id: str,
    debut: Optional[str] = None,
    fin: Optional[str] = None,
    mode: str = "simple",
    format: str = "xlsx",
    brouillons: bool = True,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    """Fiche individuelle d'un salarié : ses cumuls mois par mois, du mois
    `debut` au mois `fin` (AAAA-MM), l'année civile en cours sinon.

    `mode` : « simple » ou « detaille » (chaque rubrique et chaque cotisation
    avec base, taux et montants) ; `format` : « xlsx » ou « pdf » ;
    `brouillons` faux : bulletins validés seulement.

    Mêmes droits que les autres exports RH de la société. Lecture seule : rien
    n'est enregistré, pas même dans l'historique des exports."""
    try:
        _require_exports_company_access(current_user, company_id)
        # Les bulletins d'un salarié : même périmètre que leur lecture (équipes).
        access_control_service.require_employee_access(
            current_user, company_id, "payslips.view_all", employee_id
        )
        contenu, nom = export_service.generate_fiche_individuelle(
            company_id, employee_id, debut, fin, mode=mode, format=format, brouillons=brouillons
        )
    except HTTPException:
        raise
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de fiche_individuelle")
        raise HTTPException(status_code=500, detail=str(e))
    return Response(
        content=contenu,
        media_type=(
            "application/pdf"
            if nom.endswith(".pdf")
            else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={"Content-Disposition": f'attachment; filename="{nom}"'},
    )


@router.get("/etat-recapitulatif")
def etat_recapitulatif(
    period: str,
    format: str = "xlsx",
    brouillons: bool = True,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    """État récapitulatif du mois (AAAA-MM) : une ligne par salarié, avec ses
    heures, son salaire de base, chaque prime, le brut, les cotisations, le net
    imposable, l'impôt et le net à payer. `format` : « xlsx » ou « pdf » ;
    `brouillons` faux : bulletins validés seulement.

    Mêmes droits que le journal de paie. Lecture seule : rien n'est enregistré."""
    try:
        _require_exports_company_access(current_user, company_id)
        contenu, nom = export_service.generate_etat_recapitulatif(
            company_id, period, format=format, brouillons=brouillons
        )
    except HTTPException:
        raise
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception:
        logger.exception("Échec de etat_recapitulatif")
        raise HTTPException(status_code=500, detail="L'état récapitulatif n'a pas pu être préparé. Réessayez.")
    return Response(
        content=contenu,
        media_type=(
            "application/pdf"
            if nom.endswith(".pdf")
            else "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
        headers={"Content-Disposition": f'attachment; filename="{nom}"'},
    )


class DsnHorsMartineRequest(BaseModel):
    """Mois (AAAA-MM) dont la DSN a été déposée depuis l'ancien logiciel."""

    period: str
    note: Optional[str] = None


@router.post("/dsn-hors-martine")
def marquer_dsn_hors_martine(
    request: DsnHorsMartineRequest,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    """Marque faite à la main l'étape « DSN et export comptable faits » du mois."""
    try:
        _require_exports_company_access(current_user, company_id)
        return export_service.marquer_dsn_hors_martine(
            company_id, current_user.id, request.period, request.note
        )
    except HTTPException:
        raise
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception:
        logger.exception("Échec de marquer_dsn_hors_martine")
        raise HTTPException(
            status_code=500,
            detail="La marque « DSN déposée hors de Martine » n'a pas été enregistrée : réessayez.",
        )


class SignalementRequest(BaseModel):
    """Signalement DSN à générer : le salarié, la nature (04 ou 05), le début de l'arrêt."""

    employee_id: str
    nature: str
    debut: str
    essai: bool = True


@router.get("/dsn-signalements")
def lister_signalements(
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    """Arrêts à signaler et reprises anticipées, avec la date limite ; signalements générés."""
    try:
        _require_exports_company_access(current_user, company_id)
        return signalements_service.lister(company_id)
    except HTTPException:
        raise
    except Exception:
        logger.exception("Échec de lister_signalements")
        raise HTTPException(
            status_code=500,
            detail="La liste des signalements n'a pas pu être lue : réessayez.",
        )


@router.get("/dsn-signalements/apercu")
def apercu_signalement(
    employee_id: str,
    nature: str,
    debut: str,
    essai: bool = False,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    """Le fichier d'un signalement à faire, lu en clair avant tout dépôt.

    Lecture seule : rien n'est rangé, inscrit à l'historique ni déposé.
    """
    try:
        _require_exports_company_access(current_user, company_id)
        return signalements_service.apercu(
            company_id,
            employee_id=employee_id,
            nature=nature,
            debut=debut,
            essai=essai,
        )
    except HTTPException:
        raise
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception:
        logger.exception("Échec de apercu_signalement")
        raise HTTPException(
            status_code=500,
            detail="L'aperçu n'a pas pu être construit : réessayez.",
        )


@router.post("/dsn-signalements")
def generer_signalement(
    request: SignalementRequest,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    """Génère le fichier d'un signalement encore à faire (essai, ou réel une fois ouvert)."""
    try:
        _require_exports_company_access(current_user, company_id)
        return signalements_service.generer(
            company_id,
            current_user.id,
            employee_id=request.employee_id,
            nature=request.nature,
            debut=request.debut,
            essai=request.essai,
        )
    except HTTPException:
        raise
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception:
        logger.exception("Échec de generer_signalement")
        raise HTTPException(
            status_code=500,
            detail="Le signalement n'a pas été généré : réessayez.",
        )


class AmorcageRequest(BaseModel):
    """Signalements d'amorçage : ``motif`` 07, tous les salariés de la DSN du mois
    (changement de logiciel) ; 01, les salariés entrés dans le mois (embauche)."""

    period: str
    essai: bool = True
    motif: str = "07"


@router.post("/dsn-amorcage")
def generer_amorcage(
    request: AmorcageRequest,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    """Un signalement d'amorçage par salarié, dans un seul fichier. Rien n'est déposé."""
    from app.modules.exports.application import amorcage as amorcage_service

    try:
        _require_exports_company_access(current_user, company_id)
        return amorcage_service.signalements(
            company_id, request.period, motif=request.motif, essai=request.essai
        )
    except HTTPException:
        raise
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception:
        logger.exception("Échec de generer_amorcage")
        raise HTTPException(
            status_code=500,
            detail="Les signalements d'amorçage n'ont pas pu être construits : réessayez.",
        )


@router.get("/history", response_model=ExportHistoryResponse)
def get_export_history(
    export_type: Optional[str] = None,
    period: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    """Récupère l'historique des exports."""
    try:
        _require_exports_company_access(current_user, company_id)
        return export_service.get_export_history(company_id, export_type, period)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de get_export_history")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/download/{export_id}")
def download_export(
    export_id: str,
    file_index: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    """Retourne l'URL signée d'un fichier export (file_index) ou la liste de tous les fichiers."""
    try:
        _require_exports_company_access(current_user, company_id)
        if file_index is None:
            files = export_service.get_export_download_files(company_id, export_id)
            return {"files": files}
        download_url = export_service.get_export_download_url(
            company_id, export_id, file_index
        )
        return {"download_url": download_url}
    except HTTPException:
        raise
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de download_export")
        raise HTTPException(status_code=500, detail=str(e))


# --- Exports planifiés (RH) ---


@router.get("/scheduled", response_model=List[ScheduledExportOut])
def list_scheduled_exports(
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return scheduled_export_service.list_scheduled(company_id)
    except Exception as e:
        logger.exception("Échec de list_scheduled_exports")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/scheduled", response_model=ScheduledExportOut)
def create_scheduled_export(
    body: ScheduledExportCreate,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return scheduled_export_service.create_scheduled(
            company_id, body, created_by=str(current_user.id)
        )
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de create_scheduled_export")
        raise HTTPException(status_code=500, detail=str(e))


@router.get(
    "/scheduled/{schedule_id}/history",
    response_model=ExportHistoryResponse,
)
def scheduled_export_history(
    schedule_id: str,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return scheduled_export_service.history_for_schedule(schedule_id, company_id)
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de scheduled_export_history")
        raise HTTPException(status_code=500, detail=str(e))


@router.post(
    "/scheduled/{schedule_id}/run-now",
    response_model=ScheduledExportRunNowResponse,
)
def run_scheduled_export_now(
    schedule_id: str,
    period: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return scheduled_export_service.run_scheduled_now(
            schedule_id, company_id, str(current_user.id), period=period
        )
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de run_scheduled_export_now")
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/scheduled/{schedule_id}", response_model=ScheduledExportOut)
def update_scheduled_export(
    schedule_id: str,
    body: ScheduledExportUpdate,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return scheduled_export_service.update_scheduled(schedule_id, company_id, body)
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de update_scheduled_export")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/scheduled/{schedule_id}", status_code=204)
def delete_scheduled_export(
    schedule_id: str,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        scheduled_export_service.delete_scheduled(schedule_id, company_id)
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de delete_scheduled_export")
        raise HTTPException(status_code=500, detail=str(e))


# --- Envois compta / banque (dispatch) ---


@router.get("/dispatch/status", response_model=DispatchStatusResponse)
def get_dispatch_status(
    period: str,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return dispatch_service.get_dispatch_status(company_id, period)
    except Exception as e:
        logger.exception("Échec de get_dispatch_status")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/dispatch/compta", response_model=DispatchResultResponse)
def dispatch_compta(
    body: DispatchComptaRequest,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return dispatch_service.dispatch_compta(company_id, str(current_user.id), body)
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de dispatch_compta")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/dispatch/banque", response_model=DispatchResultResponse)
def dispatch_banque(
    body: DispatchBanqueRequest,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    _require_bank_dispatch_permission(current_user, company_id)
    try:
        return dispatch_service.dispatch_banque(company_id, str(current_user.id), body)
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de dispatch_banque")
        raise HTTPException(status_code=500, detail=str(e))


@router.post(
    "/dispatch/{dispatch_id}/mark-transmitted",
    response_model=MarkDispatchTransmittedResponse,
)
def mark_dispatch_transmitted(
    dispatch_id: str,
    body: MarkDispatchTransmittedRequest,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return dispatch_service.mark_transmitted(
            dispatch_id, company_id, str(current_user.id), body.note
        )
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de mark_dispatch_transmitted")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/dispatch/history", response_model=DispatchHistoryResponse)
def get_dispatch_history(
    channel: Optional[str] = None,
    limit: int = 10,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return dispatch_service.get_dispatch_history(company_id, channel, limit)
    except Exception as e:
        logger.exception("Échec de get_dispatch_history")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/dispatch/schedules", response_model=DispatchSchedulesResponse)
def list_dispatch_schedules(
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return scheduled_export_service.list_channel_schedules(company_id)
    except Exception as e:
        logger.exception("Échec de list_dispatch_schedules")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/dispatch/schedules/{channel}", response_model=DispatchScheduleOut)
def upsert_dispatch_schedule(
    channel: str,
    body: DispatchScheduleUpsert,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return scheduled_export_service.upsert_channel_schedule(
            company_id, channel, body, created_by=str(current_user.id)
        )
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de upsert_dispatch_schedule")
        raise HTTPException(status_code=500, detail=str(e))


@router.post(
    "/dispatch/schedules/{channel}/run-now",
    response_model=DispatchScheduleRunResponse,
)
def run_dispatch_schedule_now(
    channel: str,
    period: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return scheduled_export_service.run_channel_schedule_now(
            company_id, channel, str(current_user.id), period
        )
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de run_dispatch_schedule_now")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/accounting-mappings", response_model=AccountingMappingsListResponse)
def list_accounting_mappings(
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return accounting_mappings_service.list_accounting_mappings(company_id)
    except Exception as e:
        logger.exception("Échec de list_accounting_mappings")
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/accounting-mappings", response_model=AccountingMappingOut)
def upsert_accounting_mapping(
    body: AccountingMappingUpsert,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        return accounting_mappings_service.upsert_company_mapping(company_id, body)
    except ValueError as e:
        raise _value_error_to_http(e)
    except Exception as e:
        logger.exception("Échec de upsert_accounting_mapping")
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/accounting-mappings/{rubrique_code}")
def delete_accounting_mapping(
    rubrique_code: str,
    current_user: User = Depends(get_current_user),
    company_id: str = Depends(get_active_company_id),
):
    _require_exports_company_access(current_user, company_id)
    try:
        accounting_mappings_service.delete_company_mapping(company_id, rubrique_code)
        return {"status": "deleted", "rubrique_code": rubrique_code}
    except Exception as e:
        logger.exception("Échec de delete_accounting_mapping")
        raise HTTPException(status_code=500, detail=str(e))
