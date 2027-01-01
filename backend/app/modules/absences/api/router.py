"""
Router API du module absences.

Délègue toute la logique à la couche application (commands, queries).
Validation des entrées (schémas), résolution utilisateur (Depends), appel application, retour HTTP.
Comportement HTTP identique à api/routers/absences.py.
"""

import logging
from typing import List, Literal

from postgrest.exceptions import APIError
from pydantic import ValidationError
from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from app.core.security import get_current_user
from app.modules.access_control.application.service import access_control_service
from app.modules.employees.api.deps import assert_can_read_employee_profile
from app.modules.absences.application import router_support as absence_router
from app.modules.audit.application.commands import log_audit_event
from app.modules.webhooks.application.service import trigger_webhook_event
from app.modules.users.schemas.responses import User

from app.modules.absences.schemas.fractionnement import (
    FractionnementActifUpdate,
    FractionnementInputUpdate,
    FractionnementPreviewRow,
    FractionnementSettingsResponse,
    FractionnementSettingsUpdate,
    FractionnementValidateResult,
    LeaveCampaignDashboard,
)
from app.modules.absences.schemas.cp_seniority import (
    CpSeniorityGrantOverride,
    CpSeniorityPreviewRow,
    CpSenioritySettingsResponse,
    CpSenioritySettingsUpdate,
    CpSeniorityValidateResult,
)
from app.modules.absences.application import (
    commands,
    cp_seniority_commands,
    cp_seniority_queries,
    fractionnement_queries,
    leave_campaign_queries,
    leave_notification_settings,
    leave_settings_commands,
    leave_settings_queries,
    notifications as absence_notif,
    queries,
    recap_conges,
)
from app.modules.absences.application.bulletins_valides import note_bulletins_valides
from app.modules.absences.domain.enums import SALARY_CERTIFICATE_ABSENCE_TYPES
from app.modules.absences.domain.jours_deja_poses import (
    phrase_jours_non_poses,
    phrase_rien_a_poser,
)
from app.shared.domain.pluriel import pluriel
from app.modules.absences.schemas.leave_settings import (
    EmployeeCpRecalage,
    EmployeeLeaveAdjustmentUpdate,
    EmployeeLeaveSoldeUpdate,
    EmployeeRttSoldeUpdate,
    LeaveAdjustmentImportRequest,
    LeaveNotificationSettingsUpdate,
    LeaveSettingsUpdate,
    RttYearEndCloseRequest,
)
from app.modules.absences.schemas.leave_settings_responses import (
    CpRecalageResponse,
    EmployeeLeaveAdjustmentResponse,
    JtcAnnualRunResponse,
    LeaveAdjustmentImportResult,
    LeaveBalancesOverviewResponse,
    LeaveNotificationSettingsResponse,
    LeaveSettingsResponse,
    RttYearEndCloseResult,
    RttYearEndOverviewResponse,
)
from app.modules.absences.domain.recap_conges import lire_periode as lire_periode_du_recap
from app.modules.absences.schemas.recap_conges import RecapCongesResponse
from app.modules.absences.schemas.requests import (
    AbsenceRequestBulkCreate,
    AbsenceRequestCreate,
    AbsenceRequestModification,
    AbsenceArretUpdate,
    AbsenceDateAccidentUpdate,
    AbsenceRequestStatusUpdate,
    ManagerApprovalRequest,
)
from app.modules.absences.schemas.responses import (
    AbsenceBulkCreateResponse,
    AbsenceBulkResultat,
    AbsenceBalancesResponse,
    AbsencePageData,
    AbsencePendingManagerItem,
    AbsenceRequest,
    AbsenceRequestWithEmployee,
    EvenementFamilialEvent,
    EvenementFamilialQuotaResponse,
    MonthlyCalendarResponse,
    SignedUploadURL,
)

from app.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(
    prefix="/api/absences",
    tags=["Absences"],
)

_log = logging.getLogger(__name__)


def _notify_rh_status_change(req: dict, new_status: str) -> None:
    """Best effort — après validation / refus RH."""
    if new_status not in ("validated", "rejected"):
        return
    try:
        d0, d1 = absence_notif.absence_date_range_iso(req)
        eid = str(req["employee_id"])
        cid = str(req["company_id"])
        at = str(req.get("type") or "")
        if new_status == "validated":
            absence_notif.notify_absence_approved(eid, cid, at, d0, d1)
        else:
            absence_notif.notify_absence_rejected(eid, cid, at, d0, d1, None)
    except Exception:
        _log.exception("[absences] notification RH (statut) ignorée")


def _handle_application_errors(e: Exception) -> None:
    """Traduit ValueError/LookupError/RuntimeError/PermissionError en HTTPException."""
    if isinstance(e, ValueError):
        raise HTTPException(status_code=400, detail=str(e))
    if isinstance(e, LookupError):
        raise HTTPException(status_code=404, detail=str(e))
    if isinstance(e, PermissionError):
        raise HTTPException(status_code=403, detail=str(e))
    if isinstance(e, RuntimeError):
        raise HTTPException(status_code=500, detail=str(e))
    raise


def _require_active_company_absences(current_user: User) -> str:
    cid = current_user.active_company_id
    if not cid:
        raise HTTPException(status_code=400, detail="Entreprise active requise.")
    return str(cid)


def _require_rh_company_context(current_user: User) -> str:
    """Entreprise active + droits RH (ou super admin)."""
    company_id = _require_active_company_absences(current_user)
    if current_user.is_platform_admin:
        return company_id
    if not current_user.has_rh_access_in_company(company_id):
        raise HTTPException(status_code=403, detail="Accès non autorisé")
    return company_id


def _societe_lisible(company_id: str | None, current_user: User) -> str:
    """Société visée par une lecture de réglages ; le company_id vient du client.

    Refuse une société où l'appelant n'a aucun accès (R-620, 09/11/2026).
    """
    cid = company_id or _require_active_company_absences(current_user)
    if not current_user.is_platform_admin and not current_user.has_access_to_company(
        str(cid)
    ):
        raise HTTPException(status_code=403, detail="Accès non autorisé")
    return str(cid)


def _require_leave_notification_settings_write(current_user: User) -> str:
    company_id = _require_rh_company_context(current_user)
    if current_user.is_platform_admin:
        return company_id
    role = current_user.get_role_in_company(company_id)
    if role not in ("admin", "rh"):
        raise HTTPException(status_code=403, detail="Accès non autorisé")
    return company_id


def _ensure_absence_in_active_company(request_id: str, company_id: str) -> dict:
    row = absence_router.get_absence_by_id(request_id)
    if not row:
        raise LookupError(f"Demande {request_id} non trouvée.")
    if str(row.get("company_id") or "") != company_id:
        raise HTTPException(
            status_code=403, detail="Demande hors périmètre entreprise."
        )
    return row


def _enrich_single_absence_row(row: dict) -> dict:
    r = {k: v for k, v in row.items() if k != "employee"}
    queries._enrich_with_signed_urls([r])
    return r


def _enrich_absence_row_keep_employee(row: dict) -> dict:
    r = dict(row)
    emp = r.get("employee")
    if isinstance(emp, list) and emp:
        r["employee"] = emp[0]
    queries._enrich_with_signed_urls([r])
    return r


def _resolve_employee_id_for_current_user(current_user: User) -> str:
    """Résout employees.id pour le compte connecté (user_id ou id = auth uid)."""
    company_id = current_user.active_company_id
    if not company_id:
        raise HTTPException(
            status_code=400,
            detail="Aucune entreprise active.",
        )
    employee_id = absence_router.resolve_employee_id_for_user(
        str(current_user.id), str(company_id)
    )
    if not employee_id:
        raise HTTPException(
            status_code=404,
            detail="Profil collaborateur sans employé associé.",
        )
    return employee_id


def _resolve_create_absence_employee_id(
    current_user: User, requested_employee_id: str
) -> str:
    """
    Collaborateur : uniquement sa fiche (accepte encore employee_id = auth uid).
    RH / super admin : employé de l'entreprise active.
    """
    target = str(requested_employee_id)
    company_id = current_user.active_company_id
    is_rh = current_user.is_platform_admin or (
        company_id is not None
        and current_user.has_rh_access_in_company(str(company_id))
    )
    if is_rh:
        emp_company = absence_router.employee_company_id(target)
        if not emp_company:
            raise HTTPException(status_code=404, detail="Employé non trouvé.")
        if (
            company_id
            and str(emp_company) != str(company_id)
            and not current_user.is_platform_admin
        ):
            raise HTTPException(
                status_code=403, detail="Employé hors périmètre entreprise."
            )
        return target

    company_id = current_user.active_company_id
    if not company_id:
        raise HTTPException(status_code=400, detail="Aucune entreprise active.")
    my_id = absence_router.resolve_employee_id_for_user(
        str(current_user.id), str(company_id)
    )
    if not my_id:
        raise HTTPException(
            status_code=404,
            detail="Profil collaborateur sans employé associé.",
        )
    uid = str(current_user.id)
    if target not in (str(my_id), uid):
        raise HTTPException(
            status_code=403,
            detail="Vous ne pouvez créer une demande que pour votre propre fiche.",
        )
    return str(my_id)


# ----- Upload URL -----


@router.post("/get-upload-url", response_model=SignedUploadURL)
def get_upload_url(
    filename: str = Body(..., embed=True),
    current_user: User = Depends(get_current_user),
):
    """Génère une URL signée pour uploader un justificatif de congé."""
    try:
        result = queries.get_upload_url_signed(str(current_user.id), filename)
        return SignedUploadURL(**result)
    except Exception as e:
        logger.exception("Échec de get_upload_url")
        raise HTTPException(status_code=500, detail=f"Erreur de stockage Supabase: {e}")


# ----- Création / mise à jour demandes -----


class _RienAPoser(HTTPException):
    """Tous les jours de la pose sont déjà posés (ou avant l'entrée) : rien
    n'est créé. Une pose relancée ne débite plus deux fois le solde."""

    def __init__(self, detail: str) -> None:
        super().__init__(status_code=409, detail=detail)


class _PoseInachevee(HTTPException):
    """La demande d'une saisie RH est créée mais sa validation a échoué.
    `statut` dit ce qui reste en base, après la tentative d'annulation :
    « refuse » (rien), « en_attente », ou « cree » (validée, planning à
    vérifier)."""

    def __init__(
        self, status_code: int, detail: str, *, statut: str, absence_id: str | None
    ) -> None:
        super().__init__(status_code=status_code, detail=detail)
        self.statut = statut
        self.absence_id = absence_id


def _phrase(texte: str) -> str:
    texte = texte.strip()
    return texte if texte.endswith((".", "!", "?")) else f"{texte}."


def _pose_inachevee(absence_id: str, cause: Exception) -> _PoseInachevee:
    """Annule la demande dont la validation a échoué, et dit ce qui reste."""
    if isinstance(cause, HTTPException) and cause.status_code < 500 and isinstance(cause.detail, str):
        raison, code = _phrase(cause.detail), cause.status_code
    elif isinstance(cause, (ValueError, LookupError)) and str(cause).strip():
        raison, code = _phrase(str(cause)), 400
    else:
        raison, code = "La validation n'a pas abouti.", 500
    reste = commands.annuler_une_pose_inachevee(absence_id)
    if reste in (None, "cancelled", "rejected"):
        return _PoseInachevee(
            code, f"{raison} Rien n'est posé.", statut="refuse", absence_id=None
        )
    if reste == "validated":
        return _PoseInachevee(
            code,
            f"{raison} Le congé est validé mais son planning n'a peut-être pas été mis "
            "à jour : vérifiez le calendrier du salarié, ou annulez ce congé puis "
            "posez-le de nouveau.",
            statut="cree",
            absence_id=absence_id,
        )
    if reste == "pending":
        return _PoseInachevee(
            code,
            f"{raison} La demande est restée en attente et n'a pas pu être annulée : "
            "validez-la ou refusez-la dans Gestion des congés avant de la reposer.",
            statut="en_attente",
            absence_id=absence_id,
        )
    return _PoseInachevee(
        code,
        f"{raison} L'état de la demande n'a pas pu être relu : vérifiez-la dans "
        "Gestion des congés avant de reposer ce congé.",
        statut="en_attente",
        absence_id=absence_id,
    )


def _sans_les_jours_deja_poses(
    request_data: AbsenceRequestCreate,
) -> tuple[AbsenceRequestCreate, str | None]:
    """Retire de la pose les jours déjà posés pour ce salarié (ou d'avant son
    entrée) et rend la phrase qui le dit. Lève `_RienAPoser` s'il ne reste
    rien. Relecture du 04/12 : un congé posé deux fois débitait deux fois."""
    try:
        non_poses = commands.jours_a_ne_pas_poser(request_data)
    except Exception:
        logger.warning("Congés déjà posés illisibles avant une pose", exc_info=True)
        return (
            request_data,
            "Les congés déjà posés de ce salarié n'ont pas pu être relus : vérifiez "
            "qu'aucun jour n'est posé deux fois.",
        )
    if not non_poses:
        return request_data, None
    restants = [d for d in request_data.selected_days if d not in non_poses]
    if not restants:
        raise _RienAPoser(phrase_rien_a_poser(non_poses))
    gardes = set(restants)
    demi = {d: v for d, v in (request_data.demi_journees or {}).items() if d in gardes}
    return (
        request_data.model_copy(
            update={"selected_days": restants, "demi_journees": demi or None}
        ),
        phrase_jours_non_poses(non_poses),
    )


def _avertissement_de_solde(request_data: AbsenceRequestCreate) -> str | None:
    """Saisie RH au-delà du solde (RTT, congés payés) : la pose est faite,
    l'écran le dit. Un solde illisible ne bloque pas la pose : il est dit."""
    try:
        if request_data.type == "rtt":
            return queries.rtt_shortfall_message(
                request_data.employee_id,
                request_data.selected_days,
                demi_journees=request_data.demi_journees,
            )
        if request_data.type == "conge_paye":
            return queries.cp_shortfall_message(
                request_data.employee_id,
                request_data.selected_days,
                demi_journees=request_data.demi_journees,
            )
    except Exception:
        logger.warning("Solde illisible pour l'avertissement de pose", exc_info=True)
        return "Solde non vérifié : il n'a pas pu être relu"
    return None


def _creer_une_demande(
    request_data: AbsenceRequestCreate, current_user: User
) -> dict:
    """Crée une demande d'absence : contrôles, validation immédiate d'une
    saisie RH, notifications. Partagé par la création unitaire et la création
    pour plusieurs salariés (mêmes contrôles). Lève HTTPException au refus ;
    `_RienAPoser` quand tout est déjà posé, `_PoseInachevee` quand la
    validation d'une saisie RH échoue (ce qui reste est dit)."""
    try:
        company_id = current_user.active_company_id
        is_rh = current_user.is_platform_admin or (
            company_id is not None
            and current_user.has_rh_access_in_company(str(company_id))
        )
        if not is_rh and request_data.type in SALARY_CERTIFICATE_ABSENCE_TYPES:
            raise HTTPException(
                status_code=403,
                detail=(
                    "Les arrêts maladie, accidents du travail, congés maternité et "
                    "paternité (délais selon la convention collective) et maladies "
                    "professionnelles ne se déclarent pas par le salarié. Contactez "
                    "votre employeur ou remettez vos justificatifs : c'est lui qui "
                    "enregistre l'absence."
                ),
            )

        employee_id = _resolve_create_absence_employee_id(
            current_user, request_data.employee_id
        )
        if employee_id != request_data.employee_id:
            request_data = request_data.model_copy(update={"employee_id": employee_id})
        notes: list[str] = []
        request_data, note_jours = _sans_les_jours_deja_poses(request_data)
        if note_jours:
            notes.append(note_jours)
        avertissement = _avertissement_de_solde(request_data) if is_rh else None
        data = commands.create_absence_request(
            request_data,
            enforce_conge_paye_balance=not is_rh,
        )
        rid = str(data["id"])
        eid = str(data["employee_id"])
        # Toute saisie RH est validée immédiatement (arrêt comme congé) :
        # la RH enregistre un fait déjà accordé, pas une demande à s'auto-approuver.
        if is_rh:
            req_before = dict(data)
            try:
                data = commands.update_absence_request_status(
                    rid,
                    "validated",
                    current_user_id=str(current_user.id),
                    subrogation_active=(
                        request_data.subrogation_active
                        if request_data.type in SALARY_CERTIFICATE_ABSENCE_TYPES
                        else None
                    ),
                )
            except Exception as exc:
                # Jamais de demande orpheline : celle qui vient d'être créée
                # est annulée, et l'écran dit ce qui reste (relecture du 04/12).
                logger.exception("Validation de la saisie RH %s échouée", rid)
                raise _pose_inachevee(rid, exc) from exc
            notes.extend(data.get("notes") or [])
            try:
                data2 = absence_router.update_absence(rid, {"workflow_step": "approved_rh"})
                data = data2 or data
            except Exception:
                # La demande est validée et projetée : l'étape de circuit n'est
                # qu'un libellé, son échec ne défait rien.
                logger.exception("Étape « approuvée RH » non écrite pour %s", rid)
            if not data.get("heures_par_jour"):
                note_bulletin = note_bulletins_valides(
                    eid, data.get("company_id"), data.get("selected_days") or []
                )
                if note_bulletin:
                    notes.append(note_bulletin)
            try:
                _notify_rh_status_change(req_before, "validated")
            except Exception:
                _log.exception("[absences] notifications saisie directe RH ignorées")
        else:
            mgr = absence_router.get_team_manager_employee_id(eid)
            wf = "pending_manager" if mgr else "pending"
            data2 = absence_router.update_absence(rid, {"workflow_step": wf})
            data = data2 or data
            try:
                d0, d1 = absence_notif.absence_date_range_iso(data)
                absence_notif.notify_absence_submitted(
                    eid,
                    str(data["company_id"]),
                    str(data.get("type") or ""),
                    d0,
                    d1,
                )
                if wf == "pending_manager" and mgr:
                    absence_notif.notify_manager_new_request(
                        str(mgr),
                        str(data["company_id"]),
                        absence_notif.employee_display_name(eid),
                        str(data.get("type") or ""),
                        d0,
                        d1,
                    )
                absence_notif.notify_leave_request_email(
                    data,
                    event="employee_request",
                )
            except Exception:
                _log.exception("[absences] notifications création ignorées")
        r = _enrich_single_absence_row(dict(data))
        if avertissement:
            r["avertissement"] = avertissement
        r["notes"] = notes
        return r
    except HTTPException:
        raise
    except APIError as e:
        # Refus d'un déclencheur de la base (check_violation) : sa phrase est
        # écrite pour l'écran (jour après le dernier jour travaillé).
        if getattr(e, "code", None) == "23514" and getattr(e, "message", None):
            raise HTTPException(status_code=400, detail=e.message) from e
        logger.exception("Échec de create_absence_request")
        raise HTTPException(status_code=500, detail="La demande d'absence n'a pas été enregistrée.") from e
    except (ValueError, LookupError, RuntimeError) as e:
        _handle_application_errors(e)
    except Exception as e:
        logger.exception("Échec de create_absence_request")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/requests", response_model=AbsenceRequest, status_code=201)
def create_absence_request(
    request_data: AbsenceRequestCreate,
    current_user: User = Depends(get_current_user),
):
    """Crée une nouvelle demande d'absence à partir d'une liste de jours."""
    return _creer_une_demande(request_data, current_user)


def _raison_du_refus(exc: Exception) -> str:
    """La phrase d'un refus, telle que l'écran l'affiche pour un seul salarié."""
    if isinstance(exc, HTTPException):
        detail = exc.detail
        # Une panne (500) n'a pas de phrase pour l'écran : le message simple.
        if exc.status_code < 500 and isinstance(detail, str) and detail.strip():
            return detail
        return "La demande n'a pas été enregistrée."
    if isinstance(exc, ValidationError):
        messages = [
            str(err.get("msg") or "").removeprefix("Value error, ")
            for err in exc.errors()
        ]
        return " ".join(m for m in messages if m) or "La demande n'est pas valide."
    return "La demande n'a pas été enregistrée."


@router.post("/requests/bulk", response_model=AbsenceBulkCreateResponse)
def create_absence_requests_bulk(
    payload: AbsenceRequestBulkCreate,
    current_user: User = Depends(get_current_user),
):
    """Pose une même absence à plusieurs salariés (un pont payé en CP, 04/12).

    Réservé à la RH. Chaque salarié passe par les mêmes contrôles que la
    création unitaire ; un refus n'empêche pas les autres. La réponse dit,
    salarié par salarié, ce qui a été créé et ce qui a été refusé, et pourquoi.
    """
    _require_rh_company_context(current_user)
    demande = payload.model_dump(exclude={"employee_ids", "employee_id"})
    resultats: list[AbsenceBulkResultat] = []
    # Identifiants déjà nettoyés par le schéma (ni vide, ni doublon).
    for employee_id in payload.employee_ids:
        try:
            unitaire = AbsenceRequestCreate(**demande, employee_id=employee_id)
            ligne = _creer_une_demande(unitaire, current_user)
            resultats.append(
                AbsenceBulkResultat(
                    employee_id=employee_id,
                    statut="cree",
                    absence_id=str(ligne.get("id")) if ligne.get("id") else None,
                    avertissement=ligne.get("avertissement"),
                    notes=list(ligne.get("notes") or []),
                )
            )
        except _RienAPoser as exc:
            resultats.append(
                AbsenceBulkResultat(
                    employee_id=employee_id, statut="deja_pose", raison=str(exc.detail)
                )
            )
        except _PoseInachevee as exc:
            # Le statut dit ce qui reste en base après la tentative d'annulation.
            cree = exc.statut == "cree"
            resultats.append(
                AbsenceBulkResultat(
                    employee_id=employee_id,
                    statut=exc.statut,
                    absence_id=exc.absence_id,
                    raison=None if cree else str(exc.detail),
                    avertissement=str(exc.detail) if cree else None,
                )
            )
        except Exception as exc:  # noqa: BLE001 — un refus par salarié, jamais tout le lot
            if not isinstance(exc, (HTTPException, ValidationError)):
                logger.exception("Pose groupée : échec pour un salarié")
            resultats.append(
                AbsenceBulkResultat(
                    employee_id=employee_id,
                    statut="refuse",
                    raison=_raison_du_refus(exc),
                )
            )
    compte = {s: sum(1 for r in resultats if r.statut == s) for s in ("cree", "deja_pose", "en_attente", "refuse")}
    notes: list[str] = []
    demandes_creees = compte["cree"] + compte["en_attente"]
    if payload.attachment_url and demandes_creees:
        notes.append(
            "Le justificatif est joint à la demande de chaque salarié "
            f"({pluriel(demandes_creees, 'demande')})."
        )
    return AbsenceBulkCreateResponse(
        resultats=resultats,
        crees=compte["cree"],
        refuses=compte["refuse"],
        deja_poses=compte["deja_pose"],
        en_attente=compte["en_attente"],
        notes=notes,
    )


@router.patch("/requests/{request_id}/status", response_model=AbsenceRequest)
def update_absence_request_status(
    request_id: str,
    http_request: Request,
    status_update: AbsenceRequestStatusUpdate,
    current_user: User = Depends(get_current_user),
):
    """Met à jour le statut d'une demande (utilisateur connecté). Génère l'attestation si nécessaire."""
    try:
        company_id = _require_active_company_absences(current_user)
        if status_update.status in ("validated", "rejected", "cancelled"):
            # « cancelled » restaure le calendrier : même garde RH + périmètre
            # société que la validation (aucun parcours salarié ne l'envoie).
            _require_rh_company_context(current_user)
            req_before = _ensure_absence_in_active_company(request_id, company_id)
        else:
            # Repasser en attente : même périmètre société que la validation.
            req_before = _ensure_absence_in_active_company(request_id, company_id)
        if (
            req_before
            and req_before.get("workflow_step") == "pending_manager"
            and req_before.get("status") == "pending"
            and status_update.status in ("validated", "rejected")
        ):
            raise HTTPException(
                status_code=400,
                detail="La demande doit d'abord être validée par le manager.",
            )
        data = commands.update_absence_request_status(
            request_id,
            status_update.status,
            current_user_id=str(current_user.id),
            subrogation_active=status_update.subrogation_active,
        )
        notes = list(data.get("notes") or [])
        planning_touche = (
            status_update.status == "validated" and not req_before.get("heures_par_jour")
        ) or (
            status_update.status == "cancelled"
            and req_before.get("status") == "validated"
            and not req_before.get("heures_par_jour")
        )
        if planning_touche:
            note_bulletin = note_bulletins_valides(
                str(req_before.get("employee_id") or ""),
                company_id,
                req_before.get("selected_days") or [],
                annulation=status_update.status == "cancelled",
            )
            if note_bulletin:
                notes.append(note_bulletin)
        extra_ws: dict = {}
        if status_update.status == "validated":
            extra_ws["workflow_step"] = "approved_rh"
        elif status_update.status == "rejected":
            extra_ws["workflow_step"] = "rejected_rh"
        if extra_ws:
            merged = absence_router.update_absence(request_id, extra_ws)
            if merged:
                data = merged
        _notify_rh_status_change(req_before, status_update.status)
        enriched = queries.update_absence_request_signed_url_single(request_id)
        out = enriched if enriched is not None else data
        if notes:
            out = {**out, "notes": notes}
        cid = str((out or data).get("company_id") or "")
        if cid and status_update.status in ("validated", "rejected"):
            log_audit_event(
                company_id=cid,
                user_id=str(current_user.id),
                user_email=current_user.email,
                action=(
                    "absence.validate"
                    if status_update.status == "validated"
                    else "absence.reject"
                ),
                resource_type="absence_request",
                resource_id=str(request_id),
                details={"employee_id": str((out or data).get("employee_id") or "")},
                ip_address=http_request.client.host if http_request.client else None,
            )
        if status_update.status == "validated" and cid:
            trigger_webhook_event(
                cid,
                "absence.approved",
                {
                    "request_id": str(request_id),
                    "employee_id": str((out or data).get("employee_id") or ""),
                },
            )
        return out
    except HTTPException:
        raise
    except (ValueError, LookupError, RuntimeError) as e:
        _handle_application_errors(e)
    except Exception as e:
        logger.exception("Échec de update_absence_request_status")
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/requests/{request_id}/date-accident", response_model=AbsenceRequest)
def update_absence_date_accident(
    request_id: str,
    payload: AbsenceDateAccidentUpdate,
    current_user: User = Depends(get_current_user),
):
    """Date de l'accident ou de la première constatation d'un arrêt déjà saisi (RH)."""
    company_id = _require_rh_company_context(current_user)
    try:
        ligne = commands.definir_date_accident(request_id, company_id, payload.date_accident)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _enrich_single_absence_row(ligne)


@router.patch("/requests/{request_id}/arret", response_model=AbsenceRequest)
def modifier_arret_pose(
    request_id: str,
    payload: AbsenceArretUpdate,
    http_request: Request,
    current_user: User = Depends(get_current_user),
):
    """Nature, type d'arrêt ou subrogation d'un arrêt déjà posé, sans l'annuler (RH).

    Retour d'Elsa du 09/12 : annuler puis ressaisir pour changer la subrogation
    avait changé la nature de l'arrêt. Les jours, pièces et IJ saisies restent.
    """
    from app.modules.absences.application.modifier_arret import modifier_arret

    company_id = _require_rh_company_context(current_user)
    avant = absence_router.get_absence_by_id(request_id) or {}
    try:
        ligne = modifier_arret(
            request_id,
            company_id,
            type_=payload.type,
            arret_type=payload.arret_type,
            subrogation_active=payload.subrogation_active,
        )
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=409, detail=str(e))
    try:
        log_audit_event(
            company_id=company_id,
            user_id=str(current_user.id),
            user_email=current_user.email,
            action="absence.arret.update",
            resource_type="absence_request",
            resource_id=str(request_id),
            details={
                "employee_id": str(ligne.get("employee_id") or ""),
                "avant": {k: avant.get(k) for k in ("type", "arret_type", "subrogation_active")},
                "apres": {k: ligne.get(k) for k in ("type", "arret_type", "subrogation_active")},
            },
            ip_address=http_request.client.host if http_request.client else None,
        )
    except Exception:
        logger.exception("Journal d'audit non écrit pour la modification de l'arrêt %s", request_id)
    notes = list(ligne.get("notes") or [])
    return {**_enrich_single_absence_row(ligne), "notes": notes}


@router.put("/requests/{request_id}/jours", response_model=AbsenceRequest)
def modifier_jours_absence(
    request_id: str,
    modification: AbsenceRequestModification,
    current_user: User = Depends(get_current_user),
):
    """Modifie les jours d'un congé déjà saisi (RH) : dates et demi-journées.

    L'ancienne demande est annulée (planning restauré) et une nouvelle est
    créée par le même chemin que « Saisir les congés », donc avec les mêmes
    contrôles ; si elle est refusée, l'ancienne est rétablie.
    """
    from app.modules.absences.application.modification import (
        refus_modification,
        remplacer_absence,
    )

    company_id = _require_rh_company_context(current_user)
    try:
        ancienne = _ensure_absence_in_active_company(request_id, company_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    refus = refus_modification(ancienne)
    if refus:
        raise HTTPException(status_code=400, detail=refus)
    if not modification.selected_days:
        raise HTTPException(status_code=400, detail="Choisissez au moins un jour.")
    try:
        nouvelle = AbsenceRequestCreate(
            employee_id=str(ancienne["employee_id"]),
            type=ancienne["type"],
            selected_days=modification.selected_days,
            demi_journees=modification.demi_journees,
            heures_par_jour=modification.heures_par_jour,
            comment=(
                modification.comment
                if modification.comment is not None
                else ancienne.get("comment")
            ),
            attachment_url=ancienne.get("attachment_url"),
            filename=ancienne.get("filename"),
            event_subtype=ancienne.get("event_subtype"),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    utilisateur = str(current_user.id)

    def retablir() -> None:
        commands.update_absence_request_status(
            request_id, "validated", current_user_id=utilisateur
        )
        absence_router.update_absence(request_id, {"workflow_step": "approved_rh"})

    def creer() -> dict:
        try:
            return create_absence_request(nouvelle, current_user)
        except _PoseInachevee as exc:
            if exc.statut != "cree" or not exc.absence_id:
                raise
            # La nouvelle demande reste validée (son planning est à vérifier) :
            # rétablir l'ancienne poserait les deux. On la garde, et on le dit.
            ligne = absence_router.get_absence_by_id(exc.absence_id) or {}
            if not ligne:
                raise
            return {**_enrich_single_absence_row(ligne), "avertissement": str(exc.detail).rstrip(".")}

    try:
        resultat = remplacer_absence(
            annuler=lambda: commands.update_absence_request_status(
                request_id, "cancelled", current_user_id=utilisateur
            ),
            creer=creer,
            retablir=retablir,
        )
    except HTTPException:
        raise
    except (ValueError, LookupError, RuntimeError) as e:
        _handle_application_errors(e)
    try:
        log_audit_event(
            company_id=company_id,
            user_id=utilisateur,
            user_email=current_user.email,
            action="absence.modify",
            resource_type="absence_request",
            resource_id=str(resultat.get("id") or ""),
            details={
                "employee_id": str(ancienne.get("employee_id") or ""),
                "remplace": str(request_id),
            },
            ip_address=None,
        )
    except Exception:
        logger.exception("Journal d'audit de la modification de congé ignoré")
    return resultat


# ----- Liste globale (RH) -----


@router.get("/", response_model=List[AbsenceRequestWithEmployee])
def get_absence_requests(
    status: Literal["pending", "validated", "rejected", "cancelled"] | None = None,
    current_user: User = Depends(get_current_user),
):
    """Récupère les demandes d'absence de l'entreprise active (RH)."""
    try:
        company_id = _require_rh_company_context(current_user)
        return queries.get_absence_requests(status, company_id=company_id)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de get_absence_requests")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/pending-manager-approval", response_model=List[AbsencePendingManagerItem])
def list_pending_manager_approval(
    current_user: User = Depends(get_current_user),
):
    """Demandes en attente de validation manager (périmètre RH ou équipe du manager)."""
    try:
        company_id = _require_active_company_absences(current_user)
        rows = absence_router.list_pending_manager_approval(company_id)
        if not current_user.has_rh_access_in_company(company_id):
            me = absence_router.resolve_employee_id_for_user(
                str(current_user.id), str(company_id)
            )
            if not me:
                raise HTTPException(
                    status_code=403,
                    detail="Profil employé requis pour consulter ces demandes.",
                )
            managed = absence_router.list_employee_ids_managed_by_manager(
                me, company_id
            )
            managed_set = set(managed)
            rows = [r for r in rows if r.get("employee_id") in managed_set]
        out: List[dict] = []
        for row in rows:
            out.append(_enrich_absence_row_keep_employee(dict(row)))
        return out
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de list_pending_manager_approval")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{absence_id}/manager-approve", response_model=AbsenceRequest)
def manager_approve_absence(
    absence_id: str,
    body: ManagerApprovalRequest,
    current_user: User = Depends(get_current_user),
):
    """Approuve ou refuse au niveau manager (avant validation RH)."""
    try:
        company_id = _require_active_company_absences(current_user)
        if not body.approved:
            if body.rejection_reason is None or not str(body.rejection_reason).strip():
                raise ValueError("Un motif de refus est requis.")

        if not current_user.has_rh_access_in_company(company_id):
            me = absence_router.resolve_employee_id_for_user(
                str(current_user.id), str(company_id)
            )
            if not me:
                raise HTTPException(
                    status_code=403,
                    detail="Profil employé requis pour cette action.",
                )
            row = absence_router.get_absence_by_id(absence_id)
            if not row:
                raise LookupError("Demande introuvable.")
            mgr = absence_router.get_team_manager_employee_id(str(row["employee_id"]))
            if mgr != me:
                raise HTTPException(
                    status_code=403,
                    detail="Vous n'êtes pas le manager de l'équipe de ce collaborateur.",
                )

        data = absence_router.approve_absence_by_manager(
            absence_id,
            company_id,
            str(current_user.id),
            body.approved,
            body.rejection_reason.strip() if body.rejection_reason else None,
        )
        try:
            d0, d1 = absence_notif.absence_date_range_iso(data)
            eid = str(data["employee_id"])
            cid = str(data["company_id"])
            at = str(data.get("type") or "")
            if body.approved:
                absence_notif.notify_absence_approved(eid, cid, at, d0, d1)
                absence_notif.notify_leave_request_email(
                    data,
                    event="manager_approval",
                )
            else:
                absence_notif.notify_absence_rejected(
                    eid,
                    cid,
                    at,
                    d0,
                    d1,
                    body.rejection_reason.strip() if body.rejection_reason else None,
                )
        except Exception:
            _log.exception("[absences] notifications manager-approve ignorées")
        enriched = queries.update_absence_request_signed_url_single(absence_id)
        if enriched is not None:
            return enriched
        return _enrich_single_absence_row(dict(data))
    except HTTPException:
        raise
    except (ValueError, LookupError, RuntimeError) as e:
        _handle_application_errors(e)
    except Exception as e:
        logger.exception("Échec de manager_approve_absence")
        raise HTTPException(status_code=500, detail=str(e))


# ----- Employé spécifique (RH) -----


@router.get("/employees/{employee_id}", response_model=List[AbsenceRequest])
def get_absences_for_employee(
    employee_id: str, current_user: User = Depends(get_current_user)
):
    """Demandes d'absence d'un salarié (arrêts maladie, justificatifs signés).

    RH de la société, ou le salarié lui-même — le contrôle précède la
    génération des URLs signées des justificatifs.
    """
    company_id = current_user.active_company_id
    if not company_id:
        raise HTTPException(
            status_code=403, detail="Impossible de déterminer l'entreprise."
        )
    assert_can_read_employee_profile(current_user, employee_id, str(company_id))
    try:
        return queries.get_absences_for_employee(employee_id)
    except Exception as e:
        logger.exception("Échec de get_absences_for_employee")
        raise HTTPException(
            status_code=500, detail=f"Erreur interne du serveur: {str(e)}"
        )


# ----- Routes "me" (utilisateur connecté) -----


@router.get(
    "/employees/me/evenements-familiaux",
    response_model=EvenementFamilialQuotaResponse,
)
def get_my_evenements_familiaux(
    current_user: User = Depends(get_current_user),
):
    """Récupère la liste des événements familiaux disponibles avec quota et solde restant."""
    try:
        company_id = _require_active_company_absences(current_user)
        events = queries.get_my_evenements_familiaux(
            str(current_user.id), str(company_id)
        )
        return EvenementFamilialQuotaResponse(
            events=[EvenementFamilialEvent(**e) for e in events]
        )
    except Exception as e:
        logger.exception("Échec de get_my_evenements_familiaux")
        raise HTTPException(status_code=500, detail=str(e))


@router.get(
    "/employees/{employee_id}/evenements-familiaux",
    response_model=EvenementFamilialQuotaResponse,
)
def get_evenements_familiaux_du_salarie(
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """Événements familiaux d'un salarié, pour la saisie par la RH.

    Déclarée après la route « /employees/me/... » : « me » n'est pas un identifiant.
    """
    company_id = current_user.active_company_id
    if not company_id:
        raise HTTPException(status_code=403, detail="Impossible de déterminer l'entreprise.")
    assert_can_read_employee_profile(current_user, employee_id, str(company_id))
    events = queries.get_evenements_familiaux_du_salarie(employee_id, str(company_id))
    if events is None:
        raise HTTPException(status_code=404, detail="Salarié introuvable dans cette entreprise.")
    return EvenementFamilialQuotaResponse(events=[EvenementFamilialEvent(**e) for e in events])


@router.get("/employees/me/balances", response_model=AbsenceBalancesResponse)
def get_my_absence_balances(
    current_user: User = Depends(get_current_user),
):
    """Récupère les soldes de congés calculés pour l'utilisateur connecté."""
    try:
        employee_id = _resolve_employee_id_for_current_user(current_user)
        balances = queries.get_my_absence_balances(employee_id)
        return AbsenceBalancesResponse(balances=balances)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception:
        logger.exception("Échec de get_my_absence_balances")
        raise HTTPException(status_code=500, detail="Erreur lors du calcul des soldes.")


@router.get("/employees/me/calendar", response_model=MonthlyCalendarResponse)
def get_my_monthly_calendar(
    year: int,
    month: int,
    current_user: User = Depends(get_current_user),
):
    """Récupère le calendrier planifié pour un mois donné pour l'utilisateur connecté."""
    try:
        employee_id = _resolve_employee_id_for_current_user(current_user)
        days = queries.get_my_monthly_calendar(employee_id, year, month)
        return MonthlyCalendarResponse(days=days)
    except Exception:
        logger.exception("Échec de get_my_monthly_calendar")
        raise HTTPException(
            status_code=500,
            detail="Erreur lors de la récupération du calendrier.",
        )


@router.get("/employees/me/history", response_model=List[AbsenceRequest])
def get_my_absences_history(
    current_user: User = Depends(get_current_user),
):
    """Récupère l'historique des demandes d'absence pour l'utilisateur connecté avec URLs des justificatifs."""
    try:
        employee_id = _resolve_employee_id_for_current_user(current_user)
        return queries.get_my_absences_history(employee_id)
    except Exception as e:
        logger.exception("Échec de get_my_absences_history")
        raise HTTPException(
            status_code=500,
            detail=f"Erreur interne du serveur: {str(e)}",
        )


@router.get("/employees/me/page-data", response_model=AbsencePageData)
def get_my_absences_page_data(
    year: int,
    month: int,
    current_user: User = Depends(get_current_user),
):
    """Récupère toutes les données pour la page absences (soldes, calendrier, historique)."""
    try:
        employee_id = _resolve_employee_id_for_current_user(current_user)
        data = queries.get_my_absences_page_data(employee_id, year, month)
        return AbsencePageData(**data)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception:
        logger.exception("Échec de get_my_absences_page_data")
        raise HTTPException(
            status_code=500, detail="Erreur de récupération des données."
        )


@router.get(
    "/employees/{employee_id}/balances",
    response_model=AbsenceBalancesResponse,
)
def get_employee_absence_balances_route(
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """Soldes de congés d'un collaborateur (vue RH — fiche employé)."""
    cid = _require_rh_company_context(current_user)
    try:
        balances = queries.get_employee_absence_balances_for_rh(str(cid), employee_id)
        balances = leave_settings_commands.marquer_cp_suivant_le_bulletin(
            employee_id, balances
        )
        return AbsenceBalancesResponse(balances=balances)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception:
        logger.exception("Échec de get_employee_absence_balances_route")
        raise HTTPException(status_code=500, detail="Erreur lors du calcul des soldes.")


# ----- Aperçu maintien de salaire -----


@router.get("/{absence_id}/maintenance-preview")
def get_absence_maintenance_preview(
    absence_id: str,
    subrogation_active: bool | None = Query(
        None,
        description="Surcharge subrogation (ex. mode entreprise « par cas »).",
    ),
    current_user: User = Depends(get_current_user),
):
    """Calcule un aperçu maintien / IJSS pour une absence d'arrêt qualifiée."""
    try:
        return queries.get_absence_maintenance_preview(
            absence_id,
            current_user,
            subrogation_active=subrogation_active,
        )
    except (ValueError, LookupError, RuntimeError, PermissionError) as e:
        _handle_application_errors(e)
    except Exception as e:
        logger.exception("Échec de get_absence_maintenance_preview")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{absence_id}/regularisation-at")
def post_absence_regularisation_at(
    absence_id: str,
    current_user: User = Depends(get_current_user),
):
    """
    Compare maintien / IJSS maladie simple vs AT pour une absence déjà requalifiée en AT (RH uniquement).
    """
    try:
        return queries.get_absence_regularisation_at(absence_id, current_user)
    except (ValueError, LookupError, RuntimeError, PermissionError) as e:
        _handle_application_errors(e)
    except Exception as e:
        logger.exception("Échec de post_absence_regularisation_at")
        raise HTTPException(status_code=500, detail=str(e))


# ----- Paramètres congés / RTT -----


@router.get(
    "/leave-notification-settings",
    response_model=LeaveNotificationSettingsResponse,
)
def get_leave_notification_settings_route(
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    return leave_notification_settings.get_settings(str(cid))


@router.put(
    "/leave-notification-settings",
    response_model=LeaveNotificationSettingsResponse,
)
def update_leave_notification_settings_route(
    body: LeaveNotificationSettingsUpdate,
    current_user: User = Depends(get_current_user),
):
    cid = _require_leave_notification_settings_write(current_user)
    try:
        return leave_notification_settings.update_settings(
            str(cid),
            body,
            updated_by=str(current_user.id),
        )
    except (ValueError, LookupError, RuntimeError) as e:
        _handle_application_errors(e)


@router.get("/leave-settings", response_model=LeaveSettingsResponse)
def get_leave_settings_route(
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _societe_lisible(company_id, current_user)
    if company_id and not current_user.is_platform_admin:
        _require_rh_company_context(current_user)
    return leave_settings_queries.get_leave_settings(str(cid))


@router.patch("/leave-settings", response_model=LeaveSettingsResponse)
def update_leave_settings_route(
    body: LeaveSettingsUpdate,
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    try:
        return leave_settings_commands.update_leave_settings(str(cid), body)
    except (ValueError, LookupError) as e:
        _handle_application_errors(e)


@router.get("/leave-settings/jtc/annual-run", response_model=JtcAnnualRunResponse)
def get_jtc_annual_run_route(
    year: int = Query(..., ge=2000, le=2100),
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    """Aperçu des droits JTC de l'année, calculés sur l'année précédente."""
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    return leave_settings_queries.get_jtc_annual_run(str(cid), year)


@router.post("/leave-settings/jtc/annual-run", response_model=JtcAnnualRunResponse)
def apply_jtc_annual_run_route(
    year: int = Query(..., ge=2000, le=2100),
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    """Écrit les droits JTC de l'année. Renvoie ce qui a été appliqué."""
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    try:
        leave_settings_commands.apply_jtc_annual_run(str(cid), year)
    except (ValueError, LookupError) as e:
        _handle_application_errors(e)
    return leave_settings_queries.get_jtc_annual_run(str(cid), year)


@router.get(
    "/leave-settings/balances-overview",
    response_model=LeaveBalancesOverviewResponse,
)
def get_leave_balances_overview_route(
    year: int | None = Query(None, ge=2000, le=2100),
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    return leave_settings_queries.get_leave_balances_overview(str(cid), year)


@router.get(
    "/leave-settings/employees/{employee_id}/adjustment",
    response_model=EmployeeLeaveAdjustmentResponse,
)
def get_employee_leave_adjustment_route(
    employee_id: str,
    year: int = Query(..., ge=2000, le=2100),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    try:
        return leave_settings_queries.get_employee_leave_adjustment(
            str(cid), employee_id, year
        )
    except LookupError as e:
        _handle_application_errors(e)


@router.patch(
    "/leave-settings/employees/{employee_id}/adjustment",
    response_model=EmployeeLeaveAdjustmentResponse,
)
def update_employee_leave_adjustment_route(
    employee_id: str,
    body: EmployeeLeaveAdjustmentUpdate,
    year: int = Query(..., ge=2000, le=2100),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    try:
        return leave_settings_commands.update_employee_leave_adjustment(
            str(cid), employee_id, year, body
        )
    except (ValueError, LookupError) as e:
        _handle_application_errors(e)


@router.patch(
    "/leave-settings/employees/{employee_id}/solde",
    response_model=EmployeeLeaveAdjustmentResponse,
)
def update_employee_leave_solde_route(
    employee_id: str,
    body: EmployeeLeaveSoldeUpdate,
    year: int = Query(..., ge=2000, le=2100),
    current_user: User = Depends(get_current_user),
):
    """Saisie RH d'un solde cible (CP N-1 / CP N / RTT / JTC) converti en écart."""
    cid = _require_rh_company_context(current_user)
    try:
        return leave_settings_commands.apply_leave_solde_manual(
            str(cid),
            employee_id,
            year,
            compteur=body.compteur,
            solde_cible=body.solde_cible,
            note=body.note,
        )
    except (ValueError, LookupError) as e:
        _handle_application_errors(e)


@router.put(
    "/leave-settings/employees/{employee_id}/soldes-cp",
    response_model=CpRecalageResponse,
)
def recaler_soldes_cp_route(
    employee_id: str,
    body: EmployeeCpRecalage,
    current_user: User = Depends(get_current_user),
):
    """Recalage RH des CP N-1 et N à la fin d'un mois écoulé (reprise datée).

    Rend le solde que le bulletin de ce mois imprimera, relu après l'écriture.
    """
    cid = _require_rh_company_context(current_user)
    try:
        return leave_settings_commands.recaler_cp_rh(str(cid), employee_id, body)
    except (ValueError, LookupError) as e:
        _handle_application_errors(e)


@router.patch(
    "/leave-settings/employees/{employee_id}/rtt-solde",
    response_model=EmployeeLeaveAdjustmentResponse,
)
def update_employee_rtt_solde_route(
    employee_id: str,
    body: EmployeeRttSoldeUpdate,
    year: int = Query(..., ge=2000, le=2100),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    try:
        return leave_settings_commands.apply_rtt_solde_manual(
            str(cid),
            employee_id,
            year,
            rtt_solde=body.rtt_solde,
            note=body.note,
        )
    except (ValueError, LookupError) as e:
        _handle_application_errors(e)


@router.post(
    "/leave-settings/adjustments/import",
    response_model=LeaveAdjustmentImportResult,
)
def import_leave_adjustments_route(
    body: LeaveAdjustmentImportRequest,
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    return leave_settings_commands.import_leave_adjustments(str(cid), body)


@router.get("/rtt-year-end/overview", response_model=RttYearEndOverviewResponse)
def get_rtt_year_end_overview_route(
    year: int | None = Query(None, ge=2000, le=2100),
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    return leave_settings_queries.get_rtt_year_end_overview(str(cid), year)


@router.post("/rtt-year-end/close", response_model=RttYearEndCloseResult)
def close_rtt_year_end_route(
    body: RttYearEndCloseRequest,
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    try:
        return leave_settings_commands.close_rtt_year_end(
            str(cid), body, str(current_user.id)
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get(
    "/fractionnement/settings",
    response_model=FractionnementSettingsResponse,
)
def get_fractionnement_settings(
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _societe_lisible(company_id, current_user)
    return FractionnementSettingsResponse(
        **fractionnement_queries.get_fractionnement_settings(str(cid))
    )


@router.put(
    "/fractionnement/settings",
    response_model=FractionnementSettingsResponse,
)
def update_fractionnement_settings(
    body: FractionnementSettingsUpdate,
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    payload = body.model_dump(exclude_unset=True)
    return FractionnementSettingsResponse(
        **fractionnement_queries.update_fractionnement_settings(str(cid), payload)
    )


@router.get(
    "/fractionnement/preview",
    response_model=list[FractionnementPreviewRow],
)
def get_fractionnement_preview(
    grant_year: int = Query(..., ge=2000, le=2100),
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    rows = fractionnement_queries.list_fractionnement_preview(str(cid), grant_year)
    return [FractionnementPreviewRow(**r) for r in rows]


@router.put("/fractionnement/inputs/{employee_id}")
def upsert_fractionnement_input(
    employee_id: str,
    body: FractionnementInputUpdate,
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    return fractionnement_queries.upsert_fractionnement_input(
        str(cid),
        employee_id,
        body.grant_year,
        body.cp_reported_june_ouvres,
        body.cp_seniority_deduction_ouvres,
        report_june_manual_override=body.report_june_manual_override,
        seniority_manual_override=body.seniority_manual_override,
        manual_solde_ouvrables=body.manual_solde_ouvrables,
    )


@router.put("/fractionnement/employees/{employee_id}/actif")
def set_fractionnement_actif_route(
    employee_id: str,
    body: FractionnementActifUpdate,
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    """Coche ou décoche le fractionnement d'un salarié (renonciation écrite)."""
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    try:
        UUID(employee_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="Salarié introuvable.")
    res = fractionnement_queries.set_fractionnement_actif(str(cid), employee_id, body.actif)
    if res is None:
        raise HTTPException(status_code=404, detail="Salarié introuvable dans cette société.")
    return res


@router.post(
    "/fractionnement/inputs/{employee_id}/reset-auto",
)
def reset_fractionnement_input_auto(
    employee_id: str,
    grant_year: int = Query(..., ge=2000, le=2100),
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    return fractionnement_queries.reset_fractionnement_input_to_auto(
        str(cid), employee_id, grant_year
    )


@router.post(
    "/fractionnement/validate",
    response_model=FractionnementValidateResult,
)
def validate_fractionnement_route(
    grant_year: int = Query(..., ge=2000, le=2100),
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    return FractionnementValidateResult(
        **fractionnement_queries.validate_fractionnement_grants(
            str(cid), grant_year, validated_by=str(current_user.id)
        )
    )


@router.get(
    "/leave-campaign/dashboard",
    response_model=LeaveCampaignDashboard,
)
def get_leave_campaign_dashboard_route(
    grant_year: int | None = Query(None, ge=2000, le=2100),
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    return LeaveCampaignDashboard(
        **leave_campaign_queries.get_leave_campaign_dashboard(
            str(cid), grant_year=grant_year
        )
    )


@router.get(
    "/cp-seniority-settings",
    response_model=CpSenioritySettingsResponse,
)
def get_cp_seniority_settings_route(
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _societe_lisible(company_id, current_user)
    return CpSenioritySettingsResponse(
        **cp_seniority_queries.get_cp_seniority_settings(str(cid))
    )


@router.patch(
    "/cp-seniority-settings",
    response_model=CpSenioritySettingsResponse,
)
def update_cp_seniority_settings_route(
    body: CpSenioritySettingsUpdate,
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    payload = body.model_dump(exclude_unset=True)
    try:
        return CpSenioritySettingsResponse(
            **cp_seniority_commands.update_cp_seniority_settings(str(cid), payload)
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.post(
    "/cp-seniority-settings/apply-preset/{preset}",
    response_model=CpSenioritySettingsResponse,
)
def apply_cp_seniority_preset_route(
    preset: str,
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    try:
        return CpSenioritySettingsResponse(
            **cp_seniority_commands.apply_cp_seniority_preset(str(cid), preset)
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


@router.get(
    "/cp-seniority-settings/preview",
    response_model=list[CpSeniorityPreviewRow],
)
def get_cp_seniority_preview_route(
    grant_year: int = Query(..., ge=2000, le=2100),
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    rows = cp_seniority_queries.list_cp_seniority_preview(str(cid), grant_year)
    return [CpSeniorityPreviewRow(**r) for r in rows]


@router.post(
    "/cp-seniority-settings/validate",
    response_model=CpSeniorityValidateResult,
)
def validate_cp_seniority_route(
    grant_year: int = Query(..., ge=2000, le=2100),
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    return CpSeniorityValidateResult(
        **cp_seniority_commands.validate_cp_seniority_grants(
            str(cid), grant_year, validated_by=str(current_user.id)
        )
    )


@router.patch("/cp-seniority-grants/{employee_id}")
def override_cp_seniority_grant_route(
    employee_id: str,
    body: CpSeniorityGrantOverride,
    company_id: str | None = Query(None),
    current_user: User = Depends(get_current_user),
):
    cid = _require_rh_company_context(current_user)
    if company_id and str(company_id) != str(cid):
        raise HTTPException(status_code=403, detail="Accès non autorisé.")
    return cp_seniority_commands.override_cp_seniority_grant(
        str(cid),
        employee_id,
        body.grant_year,
        body.days_granted,
        validated_by=str(current_user.id),
        note=body.note,
    )


# ----- Récapitulatif des congés de la société (lot L21) -----

_RECAP_PERMISSION = "schedules.view_all"


def _employes_du_perimetre(current_user: User, company_id: str) -> set[str] | None:
    """Salariés que l'appelant peut voir ; None = toute la société.

    Même règle que les vues planning : un grant scopé (équipes) restreint la
    population ; une RH sans grant voit toute la société.
    """
    if current_user.is_platform_admin:
        return None
    autorises = access_control_service.filter_allowed_employee_ids(
        str(current_user.id), company_id, _RECAP_PERMISSION
    )
    if not autorises and current_user.has_rh_access_in_company(company_id):
        return None
    return {str(e) for e in autorises}


def _periode_du_recap(debut: str | None, fin: str | None):
    """400 pour une période refusée, et seulement pour elle."""
    try:
        return lire_periode_du_recap(debut, fin)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/recap-societe", response_model=RecapCongesResponse)
def get_recap_conges_route(
    debut: str | None = Query(None, description="AAAA-MM-JJ"),
    fin: str | None = Query(None, description="AAAA-MM-JJ"),
    current_user: User = Depends(get_current_user),
):
    """Congés et absences de chaque salarié sur la période, avec ses soldes CP.

    Lecture seule. RH de la société active, périmètre d'équipes respecté.
    """
    cid = _require_rh_company_context(current_user)
    d0, d1 = _periode_du_recap(debut, fin)
    return recap_conges.get_recap_conges(cid, d0, d1, _employes_du_perimetre(current_user, cid))


@router.get("/recap-societe/excel")
def get_recap_conges_excel_route(
    debut: str | None = Query(None, description="AAAA-MM-JJ"),
    fin: str | None = Query(None, description="AAAA-MM-JJ"),
    current_user: User = Depends(get_current_user),
):
    """Le même récapitulatif en Excel (une ligne par salarié, une feuille des sources)."""
    cid = _require_rh_company_context(current_user)
    d0, d1 = _periode_du_recap(debut, fin)
    recap = recap_conges.get_recap_conges(cid, d0, d1, _employes_du_perimetre(current_user, cid))
    return Response(
        content=recap_conges.recap_en_xlsx(recap),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f'attachment; filename="{recap_conges.nom_du_fichier(recap)}"'
        },
    )


@router.get("/{absence_id}", response_model=AbsenceRequest)
def get_absence_request_detail_for_user(
    absence_id: str,
    current_user: User = Depends(get_current_user),
):
    """Détail d'une absence (collaborateur) avec statut attestation IJSS."""
    try:
        company_id = _require_active_company_absences(current_user)
        return queries.get_absence_request_detail(
            str(current_user.id), str(company_id), absence_id
        )
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        logger.exception("Échec de get_absence_request_detail_for_user")
        raise HTTPException(status_code=500, detail=str(e))


# Doit rester la dernière route PATCH : « /{request_id} » prendrait sinon « /leave-settings » pour un identifiant.
@router.patch("/{request_id}", response_model=AbsenceRequest)
async def update_absence_request(
    request_id: str,
    http_request: Request,
    status_update: AbsenceRequestStatusUpdate,
    current_user: User = Depends(get_current_user),
):
    """Met à jour le statut d'une demande d'absence (RH). Alias de PATCH .../requests/{id}/status."""
    if status_update.status in ("validated", "rejected"):
        _require_rh_company_context(current_user)
    return await update_absence_request_status(
        request_id, http_request, status_update, current_user
    )
