"""
Router API du module employees.

Délègue toute la logique à la couche application. Aucune logique métier ni accès DB.
Comportement HTTP identique à api/routers/employees.py (legacy).
"""

import json
from io import BytesIO
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError

from app.core.security import get_current_user
from app.modules.access_control.application.service import access_control_service
from app.modules.employees.api.deps import (
    assert_can_read_employee_profile,
    assert_can_update_employee,
    require_rh_access,
)
from app.modules.employees.api.router_me import me_router
from app.modules.audit.application.commands import log_audit_event
from app.modules.webhooks.application.service import trigger_webhook_event
from app.modules.employees.application import (
    commands,
    contract_periods,
    contrat_en_cours,
    nouveau_contrat,
    queries,
)
from app.modules.employees.application.dto import EmployeeCreateValidationError
from app.modules.employees.schemas.requests import NewFullEmployee, UpdateEmployee
from app.modules.pas_rates.domain.saisie_manuelle import (
    REFUS_TAUX_SAISI_A_LA_MAIN,
    taux_fourni_a_la_creation,
)
from app.modules.documents.application.commands import generate_document
from app.modules.documents.schemas.requests import GenerateDocumentRequest
from app.modules.employees.schemas.salary import (
    ApplicationCollectiveRequest,
    ApplicationCollectiveResultat,
    EmployeSimule,
    GenerationAvenantsLotRequest,
    GenerationAvenantsLotResultat,
    SalaryHistoryEntry,
    SalaryUpdateResponse,
    SimulationAugmentationRequest,
    SimulationCollectiveRequest,
    SimulationCollectiveResultat,
    SimulationResultat,
    UpdateSalaryRequest,
)
from datetime import date as date_type

from app.modules.employees.domain.salary_augmentation import (
    calculer_nouveau_salaire_brut,
    enrichir_salaire_avec_augmentation,
)
from app.modules.employees.domain.salary_timeline import est_augmentation_planifiee
from app.modules.employees.schemas.responses import (
    ContractResponse,
    EmployeeDeletionImpact,
    EmployeeRhAccess,
    EmployeeSummary,
    FullEmployee,
    NewEmployeeResponse,
    PromotionListItem,
)
from app.modules.users.schemas.responses import User
from app.core.logging import get_logger

logger = get_logger(__name__)

router = APIRouter(prefix="/api/employees", tags=["Employees"])
router.include_router(me_router)


def _handle_application_errors(e: Exception) -> None:
    """Erreurs applicatives → HTTP (pattern modules documents)."""
    if isinstance(e, ValueError):
        raise HTTPException(status_code=400, detail=str(e)) from e
    logger.exception("Échec de _handle_application_errors")
    raise HTTPException(status_code=500, detail=str(e)) from e


def _valeur_salaire_float(salaire: Any) -> float:
    """Extrait la composante valeur pour la réponse métier."""
    if salaire is None:
        return 0.0
    if isinstance(salaire, dict) and "valeur" in salaire:
        try:
            return float(salaire["valeur"])
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def _ancien_salaire_dict(salaire_de_base: Any) -> Dict[str, Any]:
    """Normalise salaire_de_base employé pour historique."""
    if salaire_de_base is None:
        return {"valeur": 0.0}
    if isinstance(salaire_de_base, dict) and "valeur" in salaire_de_base:
        return dict(salaire_de_base)
    return {"valeur": 0.0}


TAUX_SALARIE = 0.2284  # ~22,84 % cotisations salariales moyennes (simulation)
TAUX_PATRONAL = 0.4200  # ~42 % cotisations patronales moyennes (simulation)


def _duree_hebdo_employe(employee: Dict[str, Any]) -> float | None:
    raw = employee.get("duree_hebdomadaire")
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _estimer_paie(salaire_brut: float, employee: Dict[str, Any]) -> Dict[str, float]:
    """
    Estimation rapide sans moteur paie ni fichier.
    employee réservé pour extensions futures (profil, région, etc.).
    """
    _ = employee
    net_estime = salaire_brut * (1 - TAUX_SALARIE)
    charges_patronales = salaire_brut * TAUX_PATRONAL
    cout_employeur = salaire_brut + charges_patronales
    return {
        "net_estime": net_estime,
        "charges_patronales": charges_patronales,
        "cout_employeur": cout_employeur,
    }


# ----- Liste et détail -----


@router.get("/summary", response_model=List[EmployeeSummary])
def get_employees_summary(
    status: Optional[str] = None,
    current_user: User = Depends(get_current_user),
):
    """Liste allégée des salariés (grilles, planning).

    ``status=payroll`` : collaborateurs actifs avec indicateurs d'éligibilité paie
    (``payroll_eligible``, ``missing_payroll_fields``), sans filtrer les fiches incomplètes.
    """
    try:
        company_id = current_user.active_company_id
        if not company_id:
            raise HTTPException(
                status_code=403,
                detail="Impossible de déterminer l'entreprise de l'utilisateur connecté.",
            )
        active_only = status is not None and status.lower() == "active"
        payroll_ready_only = status is not None and status.lower() == "payroll"
        return queries.get_employees_summary(
            company_id,
            active_only=active_only,
            payroll_ready_only=payroll_ready_only,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de get_employees_summary")
        raise HTTPException(
            status_code=500, detail=f"Erreur interne du serveur: {str(e)}"
        ) from e


@router.get("/valeurs-embauche")
def get_valeurs_embauche(current_user: User = Depends(get_current_user)):
    """Valeurs proposées à la création d'un salarié : celles de la société active
    (durée, convention, classification courante, mutuelle obligatoire, prévoyance)."""
    company_id = require_rh_access(current_user.active_company_id, current_user)
    try:
        return queries.get_valeurs_embauche(company_id)
    except Exception as e:
        logger.exception("Échec de get_valeurs_embauche")
        raise HTTPException(status_code=500, detail=f"Erreur interne du serveur: {str(e)}") from e


@router.get("", response_model=List[FullEmployee])
def get_employees(current_user: User = Depends(get_current_user)):
    """Récupère la liste de tous les salariés de l'entreprise active."""
    try:
        company_id = current_user.active_company_id
        if not company_id:
            raise HTTPException(
                status_code=403,
                detail="Impossible de déterminer l'entreprise de l'utilisateur connecté.",
            )
        return queries.get_employees(company_id)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de get_employees")
        raise HTTPException(
            status_code=500, detail=f"Erreur interne du serveur: {str(e)}"
        )


@router.post("/simulate-augmentation-collective", response_model=SimulationCollectiveResultat)
def simulate_augmentation_collective(
    body: SimulationCollectiveRequest,
    current_user: User = Depends(get_current_user),
):
    """Simulation d'impact sur une sélection filtrée de salariés actifs."""
    try:
        company_id = require_rh_access(current_user.active_company_id, current_user)
        f = body.filtres
        rows = queries.get_employees_filtered(
            company_id,
            service_id=f.service_id,
            statut=f.statut,
            contract_type=f.contract_type,
            anciennete_min_mois=f.anciennete_min_mois,
            salaire_min=f.salaire_min,
            salaire_max=f.salaire_max,
        )

        employes_simules: List[EmployeSimule] = []
        masse_avant = 0.0
        masse_apres = 0.0

        for emp in rows:
            ancien = _valeur_salaire_float(emp.get("salaire_de_base"))
            calc = calculer_nouveau_salaire_brut(
                ancien,
                _duree_hebdo_employe(emp),
                body.type_augmentation,
                body.valeur,
                body.perimetre_augmentation,
            )
            masse_avant += calc["ancien_salaire_brut"]
            masse_apres += calc["nouveau_salaire_brut"]
            fn = str(emp.get("first_name") or "").strip()
            ln = str(emp.get("last_name") or "").strip()
            nom_complet = f"{fn} {ln}".strip() or str(emp.get("id"))
            sid = emp.get("service_id")
            employes_simules.append(
                EmployeSimule(
                    employee_id=str(emp["id"]),
                    nom_complet=nom_complet,
                    poste=emp.get("job_title"),
                    service_id=str(sid) if sid else None,
                    ancien_salaire_brut=calc["ancien_salaire_brut"],
                    nouveau_salaire_brut=calc["nouveau_salaire_brut"],
                    difference_brut=calc["difference_brut"],
                    taux_augmentation_reel=calc["taux_augmentation_reel"],
                    a_hs_structurelles=calc["a_hs_structurelles"],
                    ancien_base_35h=calc["ancien_base_35h"],
                    ancien_part_hs=calc["ancien_part_hs"],
                    nouveau_base_35h=calc["nouveau_base_35h"],
                    nouveau_part_hs=calc["nouveau_part_hs"],
                )
            )

        diff_masse = masse_apres - masse_avant
        cout_charges_pat_supp = diff_masse * TAUX_PATRONAL
        cout_total_supp = diff_masse + cout_charges_pat_supp

        return SimulationCollectiveResultat(
            nb_employes=len(rows),
            employes=employes_simules,
            masse_salariale_avant=masse_avant,
            masse_salariale_apres=masse_apres,
            difference_masse_salariale=diff_masse,
            cout_charges_patronales_supplementaires=cout_charges_pat_supp,
            cout_total_supplementaire=cout_total_supp,
        )
    except HTTPException:
        raise
    except Exception as e:
        _handle_application_errors(e)


@router.post("/appliquer-augmentation-collective", response_model=ApplicationCollectiveResultat)
def appliquer_augmentation_collective(
    body: ApplicationCollectiveRequest,
    current_user: User = Depends(get_current_user),
):
    """Applique une augmentation aux salariés listés (best effort)."""
    try:
        company_id = require_rh_access(current_user.active_company_id, current_user)
        erreurs: List[str] = []
        nb_ok = 0
        created_by = str(current_user.id)
        eff = body.effective_date.isoformat()

        for eid in body.employee_ids:
            try:
                emp = queries.get_employee_row(eid, company_id)
                if emp is None:
                    erreurs.append(f"{eid}: employé introuvable.")
                    continue
                ancien = _valeur_salaire_float(emp.get("salaire_de_base"))
                calc = calculer_nouveau_salaire_brut(
                    ancien,
                    _duree_hebdo_employe(emp),
                    body.type_augmentation,
                    body.valeur,
                    body.perimetre_augmentation,
                )
                ancien_dict = _ancien_salaire_dict(emp.get("salaire_de_base"))
                nouveau_dict = enrichir_salaire_avec_augmentation(
                    {"valeur": calc["nouveau_salaire_brut"]},
                    body.type_augmentation,
                    body.valeur,
                    body.perimetre_augmentation,
                )
                commands.apply_salary_update(
                    employee_id=eid,
                    company_id=company_id,
                    ancien_salaire=ancien_dict,
                    nouveau_salaire=nouveau_dict,
                    motif=body.motif,
                    effective_date=eff,
                    created_by=created_by,
                )
                nb_ok += 1
            except Exception as ex:
                erreurs.append(f"{eid}: {ex}")

        return ApplicationCollectiveResultat(
            nb_appliques=nb_ok,
            nb_erreurs=len(erreurs),
            erreurs=erreurs,
        )
    except HTTPException:
        raise
    except Exception as e:
        _handle_application_errors(e)


@router.post("/generer-avenants-lot", response_model=GenerationAvenantsLotResultat)
def generer_avenants_lot(
    body: GenerationAvenantsLotRequest,
    current_user: User = Depends(get_current_user),
):
    """Génère des avenants salaire en lot (best effort)."""
    try:
        company_id = require_rh_access(current_user.active_company_id, current_user)
        uid = str(current_user.id)
        doc_ids: List[str] = []
        erreurs: List[str] = []
        ns_map = body.nouveau_salaire_par_employe or {}

        for eid in body.employee_ids:
            try:
                emp = queries.get_employee_row(eid, company_id)
                if emp is None:
                    erreurs.append(f"{eid}: employé introuvable.")
                    continue
                ns_raw = ns_map.get(eid)
                nouveau_opt = float(ns_raw) if ns_raw is not None else None
                req = GenerateDocumentRequest(
                    employee_id=eid,
                    document_type="avenant_salaire",
                    category="avenant",
                    date_effet=body.effective_date,
                    motif=body.motif,
                    template_id=body.template_id,
                    nouveau_salaire=nouveau_opt,
                )
                row = generate_document(company_id, uid, req)
                rid = row.get("id")
                if rid:
                    doc_ids.append(str(rid))
                else:
                    erreurs.append(f"{eid}: document sans identifiant.")
            except Exception as ex:
                erreurs.append(f"{eid}: {ex}")

        return GenerationAvenantsLotResultat(
            nb_generes=len(doc_ids),
            nb_erreurs=len(erreurs),
            document_ids=doc_ids,
            erreurs=erreurs,
        )
    except HTTPException:
        raise
    except Exception as e:
        _handle_application_errors(e)


@router.get("/{employee_id}", response_model=FullEmployee)
def get_employee_details(
    employee_id: str, current_user: User = Depends(get_current_user)
):
    """Récupère les détails complets d'un salarié."""
    try:
        company_id = current_user.active_company_id
        if not company_id:
            raise HTTPException(
                status_code=403,
                detail="Impossible de déterminer l'entreprise.",
            )
        assert_can_read_employee_profile(current_user, employee_id, company_id)
        data = queries.get_employee_by_id(employee_id, company_id)
        if data is None:
            raise HTTPException(status_code=404, detail="Employé non trouvé.")
        return data
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de get_employee_details")
        raise HTTPException(
            status_code=500, detail=f"Erreur interne du serveur: {str(e)}"
        )


# ----- Création (POST) -----


@router.post("", response_model=NewEmployeeResponse, status_code=201)
async def create_employee(
    request: Request,
    data: str = Form(...),
    file: Optional[UploadFile] = File(None),
    identity_file: Optional[UploadFile] = File(None),
    generate_pdf_contract: str = Form("false"),
    current_user: User = Depends(get_current_user),
):
    """Crée un nouvel employé (Auth + profil + employees + storage + PDF + RIB).

    Dans la société ACTIVE, par une RH de cette société : la route prenait la
    société principale du profil, sans contrôle RH — une RH de trois sociétés
    créait le salarié dans la mauvaise.
    """
    company_id = require_rh_access(current_user.active_company_id, current_user)

    data_dict = json.loads(data)
    for key in (
        "residence_permit_expiry_date",
        "residence_permit_type",
        "residence_permit_number",
        "date_conclusion_contrat",
        "date_debut_execution",
        "contract_end_date",
        # Facultatifs à l'embauche : vide = inconnu, jamais une chaîne vide
        # (le numéro de sécurité sociale est unique en base).
        "email",
        "nir",
        "date_naissance",
        "lieu_naissance",
        "nationalite",
    ):
        if key in data_dict and (data_dict[key] == "" or data_dict[key] is None):
            data_dict[key] = None
    cleaned_data = json.dumps(data_dict)

    try:
        employee_data = NewFullEmployee.model_validate_json(cleaned_data)
    except ValidationError as ve:
        validation_errors = {}
        for error in ve.errors():
            field_path = ".".join(str(loc) for loc in error["loc"])
            validation_errors[field_path] = error["msg"]
        return JSONResponse(
            status_code=422,
            content={
                "detail": "Erreur de validation des données JSON",
                "field_errors": validation_errors,
            },
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Données JSON invalides: {e}")

    # PAS-MANUEL (03/12) : plus de taux d'impôt saisi à la création, hors
    # administrateur de la plateforme ; il viendra de la DGFiP (DSN, CRM) ou de la grille.
    if not getattr(current_user, "is_platform_admin", False) and taux_fourni_a_la_creation(
        employee_data.specificites_paie
    ):
        raise HTTPException(status_code=403, detail=REFUS_TAUX_SAISI_A_LA_MAIN)

    contract_content: Optional[bytes] = None
    contract_content_type: Optional[str] = None
    if file:
        contract_content = await file.read()
        contract_content_type = file.content_type or "application/pdf"

    identity_content: Optional[bytes] = None
    identity_filename: Optional[str] = None
    identity_content_type: Optional[str] = None
    if identity_file:
        identity_content = await identity_file.read()
        identity_filename = identity_file.filename
        identity_content_type = identity_file.content_type

    try:
        result = await commands.create_employee(
            employee_data=employee_data.model_dump(),
            company_id=company_id,
            contract_file_content=contract_content,
            contract_content_type=contract_content_type,
            identity_file_content=identity_content,
            identity_filename=identity_filename,
            identity_content_type=identity_content_type,
            generate_pdf_contract=generate_pdf_contract.lower() == "true",
            granted_by_user_id=str(current_user.id),
        )
        eid = str(result.get("id") or "")
        if eid:
            log_audit_event(
                company_id=str(company_id),
                user_id=str(current_user.id),
                user_email=current_user.email,
                action="employee.create",
                resource_type="employee",
                resource_id=eid,
                details={"email": employee_data.email},
                ip_address=request.client.host if request.client else None,
            )
            trigger_webhook_event(
                str(company_id),
                "employee.hired",
                {"employee_id": eid, "email": employee_data.email},
            )
        return result
    except EmployeeCreateValidationError as e:
        return JSONResponse(
            status_code=400,
            content={
                "detail": e.message,
                "field_errors": e.field_errors,
            },
        )
    except HTTPException:
        raise


# ----- Mise à jour et suppression -----


@router.put("/{employee_id}", response_model=FullEmployee)
def update_employee(
    employee_id: str,
    employee_data: UpdateEmployee,
    current_user: User = Depends(get_current_user),
):
    """Met à jour les informations d'un salarié."""
    try:
        company_id = current_user.active_company_id
        if not company_id:
            raise HTTPException(status_code=400, detail="Aucune entreprise active.")
        # Avant toute écriture : RH de la société sur un de ses salariés, ou
        # le salarié sur sa propre fiche.
        assert_can_update_employee(current_user, employee_id, str(company_id))
        update_data = employee_data.model_dump(exclude_unset=True)
        # PAS-MANUEL (03/12) : le taux d'impôt vient de la DGFiP ; hors administrateur
        # de la plateforme, un taux changé à la main est refusé.
        specificites = update_data.get("specificites_paie")
        touche_au_pas = isinstance(specificites, dict) and "prelevement_a_la_source" in specificites
        if touche_au_pas and not getattr(current_user, "is_platform_admin", False):
            refus_pas = commands.refus_taux_pas_a_la_main(employee_id, update_data)
            if refus_pas:
                raise HTTPException(status_code=403, detail=str(refus_pas))
        if "salaire_de_base" in update_data:
            refus = commands.refus_salaire_sans_date(
                employee_id, str(company_id), update_data["salaire_de_base"]
            )
            if refus:
                raise HTTPException(status_code=400, detail=refus)
        commands.update_employee(employee_id, update_data)
        data = queries.get_employee_by_id(employee_id, company_id)
        if not data:
            raise HTTPException(status_code=404, detail="Employé non trouvé.")
        return data
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de update_employee")
        raise HTTPException(
            status_code=500, detail=f"Erreur interne du serveur: {str(e)}"
        )


@router.patch("/{employee_id}/trial-period/confirm", response_model=FullEmployee)
def confirm_trial_period(
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """Confirme l'embauche (fin de suivi période d'essai)."""
    try:
        company_id = require_rh_access(current_user.active_company_id, current_user)
        assert_can_read_employee_profile(current_user, employee_id, company_id)
        commands.confirm_trial_period(employee_id, company_id, str(current_user.id))
        data = queries.get_employee_by_id(employee_id, company_id)
        if not data:
            raise HTTPException(status_code=404, detail="Employé non trouvé.")
        return data
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de confirm_trial_period")
        raise HTTPException(
            status_code=500, detail=f"Erreur interne du serveur: {str(e)}"
        )


def _rh_employee(current_user: User, employee_id: str) -> str:
    company_id = require_rh_access(current_user.active_company_id, current_user)
    assert_can_read_employee_profile(current_user, employee_id, company_id)
    access_control_service.assert_employee_in_company(str(company_id), str(employee_id))
    return company_id


@router.get("/{employee_id}/contract-periods")
def get_contract_periods(
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """Contrats passés. Le contrat en cours reste sur la fiche."""
    company_id = _rh_employee(current_user, employee_id)
    return contract_periods.list_contract_periods(employee_id, company_id)


@router.post("/{employee_id}/contract-periods", status_code=201)
def post_contract_period(
    employee_id: str,
    payload: contract_periods.ContractPeriodIn,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    """Ajoute un contrat terminé. Ne modifie pas la date d'ancienneté."""
    company_id = _rh_employee(current_user, employee_id)
    try:
        ligne = contract_periods.add_contract_period(employee_id, company_id, payload)
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    log_audit_event(
        company_id=str(company_id),
        user_id=str(current_user.id),
        user_email=current_user.email,
        action="employee.contract_period.create",
        resource_type="employee",
        resource_id=employee_id,
        details={
            "period_id": ligne.get("id"),
            "contract_type": payload.contract_type,
            "date_debut": payload.date_debut.isoformat(),
            "date_fin": payload.date_fin.isoformat(),
        },
        ip_address=request.client.host if request.client else None,
    )
    return ligne


@router.delete("/{employee_id}/contract-periods/{period_id}", status_code=204)
def remove_contract_period(
    employee_id: str,
    period_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    company_id = _rh_employee(current_user, employee_id)
    try:
        contract_periods.delete_contract_period(employee_id, company_id, period_id)
    except contract_periods.ContractPeriodMissing as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    log_audit_event(
        company_id=str(company_id),
        user_id=str(current_user.id),
        user_email=current_user.email,
        action="employee.contract_period.delete",
        resource_type="employee",
        resource_id=employee_id,
        details={"period_id": period_id},
        ip_address=request.client.host if request.client else None,
    )


@router.post("/{employee_id}/contract/renewal")
def post_contract_renewal(
    employee_id: str,
    payload: contrat_en_cours.ProlongationIn,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    """Prolonge le CDD de la fiche (renouvellement) : même contrat, nouvelle date de fin."""
    company_id = _rh_employee(current_user, employee_id)
    try:
        resultat = contrat_en_cours.prolonger(employee_id, company_id, payload)
    except contrat_en_cours.GesteRefuse as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_audit_event(
        company_id=str(company_id),
        user_id=str(current_user.id),
        user_email=current_user.email,
        action="employee.contract.renewal",
        resource_type="employee",
        resource_id=employee_id,
        details={
            "nouvelle_fin": payload.nouvelle_fin.isoformat(),
            "date_avenant": payload.date_avenant.isoformat(),
            "avertissements": resultat["avertissements"],
        },
        ip_address=request.client.host if request.client else None,
    )
    return resultat


@router.post("/{employee_id}/contract/cdi")
def post_contract_cdi(
    employee_id: str,
    payload: contrat_en_cours.PassageCdiIn,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    """Le CDD de la fiche devient un CDI, sans coupure : même contrat, ancienneté gardée."""
    company_id = _rh_employee(current_user, employee_id)
    try:
        resultat = contrat_en_cours.passer_en_cdi(employee_id, company_id, payload)
    except contrat_en_cours.GesteRefuse as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_audit_event(
        company_id=str(company_id),
        user_id=str(current_user.id),
        user_email=current_user.email,
        action="employee.contract.cdi",
        resource_type="employee",
        resource_id=employee_id,
        details={
            "date_effet": payload.date_effet.isoformat(),
            "avertissements": resultat["avertissements"],
        },
        ip_address=request.client.host if request.client else None,
    )
    return resultat


@router.get("/{employee_id}/new-contract")
def get_new_contract(
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """Ce que « Nouveau contrat » propose pour un salarié parti, ou pourquoi rien."""
    company_id = _rh_employee(current_user, employee_id)
    return nouveau_contrat.apercu(employee_id, company_id)


@router.post("/{employee_id}/new-contract", status_code=201)
def post_new_contract(
    employee_id: str,
    payload: nouveau_contrat.NouveauContratIn,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    """Range le contrat précédent, porte le nouveau sur la fiche, qui redevient active."""
    company_id = _rh_employee(current_user, employee_id)
    try:
        resultat = nouveau_contrat.creer(employee_id, company_id, payload, str(current_user.id))
    except nouveau_contrat.NouveauContratRefuse as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except nouveau_contrat.FicheModifiee as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except nouveau_contrat.NonEnregistre as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    precedent = resultat.get("contrat_precedent") or {}
    log_audit_event(
        company_id=str(company_id),
        user_id=str(current_user.id),
        user_email=current_user.email,
        action="employee.contract.new",
        resource_type="employee",
        resource_id=employee_id,
        details={
            "contrat_precedent": {
                cle: precedent.get(cle) for cle in ("contract_type", "date_debut", "date_fin")
            },
            "nouveau_contrat": {
                "contract_type": payload.contract_type,
                "date_debut": payload.date_debut.isoformat(),
                "date_fin": payload.date_fin.isoformat() if payload.date_fin else None,
                "duree_hebdomadaire": float(payload.duree_hebdomadaire),
                "salaire_mensuel": float(payload.salaire_mensuel),
                "job_title": payload.job_title,
            },
            "reprendre_anciennete": payload.reprendre_anciennete,
            "date_anciennete": resultat.get("date_anciennete"),
            "avertissements": resultat.get("avertissements") or [],
        },
        ip_address=request.client.host if request.client else None,
    )
    return resultat


@router.get("/{employee_id}/deletion-impact", response_model=EmployeeDeletionImpact)
def get_employee_deletion_impact(
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """(RH) Résumé des données qui seront supprimées avec le collaborateur."""
    company_id = require_rh_access(current_user.active_company_id, current_user)
    assert_can_read_employee_profile(current_user, employee_id, company_id)
    from app.modules.employees.application.deletion_cleanup import get_deletion_impact

    impact = get_deletion_impact(employee_id, company_id)
    if not impact.employee_name:
        raise HTTPException(status_code=404, detail="Employé non trouvé.")
    return impact.to_dict()


@router.delete("/{employee_id}", status_code=204)
def delete_employee(
    request: Request,
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """(RH) Supprime un employé, ses données et son compte utilisateur si orphelin."""
    try:
        company_id = require_rh_access(current_user.active_company_id, current_user)
        assert_can_read_employee_profile(current_user, employee_id, company_id)
        commands.delete_employee(employee_id, company_id)
        log_audit_event(
            company_id=str(company_id),
            user_id=str(current_user.id),
            user_email=current_user.email,
            action="employee.delete",
            resource_type="employee",
            resource_id=employee_id,
            details={},
            ip_address=request.client.host if request.client else None,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("delete_employee endpoint failed")
        from app.shared.db_errors import raise_http_for_db_error

        raise_http_for_db_error(e)


# ----- URLs signées (contrat, credentials, pièce d'identité) -----


@router.get("/{employee_id}/credentials-pdf", response_model=ContractResponse)
def get_employee_credentials_pdf_url(
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """(Espace RH) URL signée du PDF de création de compte.

    ATTENTION : la chaîne appelée PROVISIONNE le compte si le salarié n'en a
    pas — donc réinitialise son mot de passe. Contrôle RH + périmètre société
    obligatoire (faille fermée le 23/08/2026, audit sécurité).
    """
    try:
        company_id = require_rh_access(current_user.active_company_id, current_user)
        access_control_service.require_employee_access(
            current_user, company_id, "employees.update", employee_id
        )
        url, preview_url = queries.get_credentials_pdf_urls(employee_id)
        return ContractResponse(url=url, preview_url=preview_url)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de get_employee_credentials_pdf_url")
        raise HTTPException(status_code=500, detail=f"Erreur interne: {str(e)}")


@router.get("/{employee_id}/credentials-pdf/content")
def stream_employee_credentials_pdf(
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """(Espace RH) Aperçu inline du PDF identifiants (proxy storage authentifié)."""
    try:
        company_id = require_rh_access(current_user.active_company_id, current_user)
        access_control_service.require_employee_access(
            current_user, company_id, "employees.update", employee_id
        )
        pdf_bytes, filename = queries.get_credentials_pdf_content(employee_id)
        return StreamingResponse(
            BytesIO(pdf_bytes),
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{filename}"'},
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de stream_employee_credentials_pdf")
        raise HTTPException(status_code=500, detail=f"Erreur interne: {str(e)}") from e


@router.get("/{employee_id}/identity-document", response_model=ContractResponse)
def get_employee_identity_document_url(
    employee_id: str, current_user: User = Depends(get_current_user)
):
    """URL signée de la pièce d'identité (RH ou collaborateur sur sa propre fiche)."""
    try:
        company_id = current_user.active_company_id
        if not company_id:
            raise HTTPException(
                status_code=403,
                detail="Impossible de déterminer l'entreprise.",
            )
        if not current_user.has_access_to_company(company_id):
            raise HTTPException(
                status_code=403,
                detail="Accès non autorisé pour cette entreprise.",
            )
        is_rh = current_user.has_rh_access_in_company(company_id)
        own_record = str(current_user.id) == str(employee_id)
        if not is_rh and not own_record:
            raise HTTPException(status_code=403, detail="Accès non autorisé.")
        if not own_record and not current_user.is_platform_admin:
            # La RH ne signe l'URL que pour un salarié de SA société : la
            # signature se fait dans la société du salarié, pas dans celle de
            # l'appelant (audit du 25/09/2026, E4). 404 comme
            # require_employee_access, sans exiger de permission fine : le
            # critère RH de la route reste celui d'avant.
            access_control_service.assert_employee_in_company(
                str(company_id), employee_id
            )
        url = queries.get_identity_document_url(employee_id)
        preview_url = queries.get_identity_document_preview_url(employee_id)
        return ContractResponse(url=url, preview_url=preview_url)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de get_employee_identity_document_url")
        raise HTTPException(status_code=500, detail=f"Erreur interne: {str(e)}")


@router.get("/{employee_id}/contract", response_model=ContractResponse)
def get_employee_contract_url(
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """(Espace RH) URL signée du contrat PDF."""
    try:
        company_id = require_rh_access(current_user.active_company_id, current_user)
        access_control_service.require_employee_access(
            current_user, company_id, "contracts.view_all", employee_id
        )
        url = queries.get_contract_url(employee_id)
        preview_url = queries.get_contract_preview_url(employee_id)
        return ContractResponse(url=url, preview_url=preview_url)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de get_employee_contract_url")
        raise HTTPException(status_code=500, detail=f"Erreur interne: {str(e)}")


@router.post("/{employee_id}/contract", response_model=ContractResponse)
async def upload_employee_contract(
    request: Request,
    employee_id: str,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    """(Espace RH) Dépose ou remplace le contrat PDF signé."""
    try:
        company_id = require_rh_access(current_user.active_company_id, current_user)
        access_control_service.require_employee_access(
            current_user, company_id, "contracts.update", employee_id
        )

        filename = (file.filename or "").lower()
        if not filename.endswith(".pdf"):
            raise HTTPException(
                status_code=400,
                detail="Seuls les fichiers PDF sont acceptés.",
            )

        content = await file.read()
        commands.upload_employee_contract(
            employee_id=employee_id,
            company_id=company_id,
            file_content=content,
            content_type=file.content_type or "application/pdf",
        )
        url = queries.get_contract_url(employee_id)
        preview_url = queries.get_contract_preview_url(employee_id)
        log_audit_event(
            company_id=str(company_id),
            user_id=str(current_user.id),
            user_email=current_user.email,
            action="employee.contract.upload",
            resource_type="employee",
            resource_id=employee_id,
            details={"file_name": file.filename},
            ip_address=request.client.host if request.client else None,
        )
        return ContractResponse(url=url, preview_url=preview_url)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de upload_employee_contract")
        raise HTTPException(status_code=500, detail=f"Erreur interne: {str(e)}")


# ----- Promotions et accès RH -----


@router.get("/{employee_id}/promotions", response_model=List[PromotionListItem])
def get_employee_promotions(
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """Liste des promotions d'un employé."""
    try:
        company_id = queries.get_employee_company_id(employee_id)
        if not company_id:
            raise HTTPException(status_code=404, detail="Employé non trouvé.")
        if current_user.active_company_id != company_id and not getattr(
            current_user, "is_platform_admin", False
        ):
            raise HTTPException(
                status_code=403, detail="Accès non autorisé à cet employé."
            )
        return queries.get_employee_promotions(company_id, employee_id)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de get_employee_promotions")
        raise HTTPException(status_code=500, detail=f"Erreur interne: {str(e)}")


@router.get("/{employee_id}/rh-access", response_model=EmployeeRhAccess)
def get_employee_rh_access_info(
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """Accès RH actuel et rôles disponibles pour un employé (RH uniquement)."""
    try:
        company_id = queries.get_employee_company_id(employee_id)
        if not company_id:
            raise HTTPException(status_code=404, detail="Employé non trouvé.")
        if current_user.active_company_id != company_id and not getattr(
            current_user, "is_platform_admin", False
        ):
            raise HTTPException(
                status_code=403, detail="Accès non autorisé à cet employé."
            )
        if not getattr(current_user, "has_rh_access_in_company", lambda _: False)(
            company_id
        ) and not getattr(current_user, 'is_platform_admin', False) or current_user.is_platform_admin:
            raise HTTPException(status_code=403, detail="Accès réservé aux RH.")
        return queries.get_employee_rh_access(employee_id, company_id)
    except HTTPException:
        raise
    except Exception as e:
        logger.exception("Échec de get_employee_rh_access_info")
        raise HTTPException(status_code=500, detail=f"Erreur interne: {str(e)}")


# ----- Salaire et historique (RH) -----


@router.put("/{employee_id}/salary", response_model=SalaryUpdateResponse)
def update_employee_salary(
    request: Request,
    employee_id: str,
    body: UpdateSalaryRequest,
    current_user: User = Depends(get_current_user),
):
    """Met à jour le salaire de base et enregistre une ligne d'historique."""
    try:
        company_id = require_rh_access(current_user.active_company_id, current_user)
        employee = queries.get_employee_row(employee_id, company_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="Employé non trouvé.")

        ancien_salaire = _ancien_salaire_dict(employee.get("salaire_de_base"))
        nouveau_salaire = enrichir_salaire_avec_augmentation(
            {"valeur": body.nouveau_salaire},
            body.type_augmentation,
            body.valeur_augmentation,
            body.perimetre_augmentation,
        )
        hist = commands.apply_salary_update(
            employee_id=employee_id,
            company_id=company_id,
            ancien_salaire=ancien_salaire,
            nouveau_salaire=nouveau_salaire,
            motif=body.motif,
            effective_date=body.effective_date.isoformat(),
            created_by=str(current_user.id),
        )
        log_audit_event(
            company_id=str(company_id),
            user_id=str(current_user.id),
            user_email=current_user.email,
            action="salary.update",
            resource_type="employee",
            resource_id=str(employee_id),
            details={
                "nouveau_salaire": body.nouveau_salaire,
                "history_entry_id": str(hist["id"]),
            },
            ip_address=request.client.host if request.client else None,
        )
        trigger_webhook_event(
            str(company_id),
            "employee.salary_updated",
            {
                "employee_id": str(employee_id),
                "history_entry_id": str(hist["id"]),
                "nouveau_salaire": body.nouveau_salaire,
            },
        )
        return SalaryUpdateResponse(
            success=True,
            ancien_salaire=_valeur_salaire_float(ancien_salaire),
            nouveau_salaire=body.nouveau_salaire,
            history_entry_id=str(hist["id"]),
        )
    except HTTPException:
        raise
    except Exception as e:
        _handle_application_errors(e)


@router.get("/{employee_id}/salary-history", response_model=List[SalaryHistoryEntry])
def get_employee_salary_history(
    employee_id: str,
    current_user: User = Depends(get_current_user),
):
    """Historique des évolutions de salaire pour un collaborateur."""
    try:
        company_id = require_rh_access(current_user.active_company_id, current_user)
        rows = queries.get_salary_history_rows(employee_id, company_id)
        out: List[SalaryHistoryEntry] = []
        today = date_type.today()
        for row in rows:
            eff = row["effective_date"]
            if hasattr(eff, "isoformat"):
                eff_date = (
                    date_type.fromisoformat(eff.isoformat()[:10])
                    if not isinstance(eff, date_type)
                    else eff
                )
            else:
                eff_date = date_type.fromisoformat(str(eff)[:10])
            out.append(
                SalaryHistoryEntry(
                    id=str(row["id"]),
                    ancien_salaire=dict(row["ancien_salaire"])
                    if isinstance(row.get("ancien_salaire"), dict)
                    else {},
                    nouveau_salaire=dict(row["nouveau_salaire"])
                    if isinstance(row.get("nouveau_salaire"), dict)
                    else {},
                    motif=row.get("motif"),
                    effective_date=eff_date,
                    created_at=row["created_at"],
                    planifiee=est_augmentation_planifiee(eff_date, today),
                )
            )
        return out
    except HTTPException:
        raise
    except Exception as e:
        _handle_application_errors(e)


@router.post("/{employee_id}/simulate-augmentation", response_model=SimulationResultat)
def simulate_augmentation(
    employee_id: str,
    body: SimulationAugmentationRequest,
    current_user: User = Depends(get_current_user),
):
    """Simulation d'augmentation (nets et charges estimés par taux moyens)."""
    try:
        company_id = require_rh_access(current_user.active_company_id, current_user)
        employee = queries.get_employee_row(employee_id, company_id)
        if employee is None:
            raise HTTPException(status_code=404, detail="Employé non trouvé.")

        salaire_brut_actuel = _valeur_salaire_float(employee.get("salaire_de_base"))
        calc = calculer_nouveau_salaire_brut(
            salaire_brut_actuel,
            _duree_hebdo_employe(employee),
            body.type_augmentation,
            body.valeur,
            body.perimetre_augmentation,
        )

        est_avant = _estimer_paie(calc["ancien_salaire_brut"], employee)
        est_apres = _estimer_paie(calc["nouveau_salaire_brut"], employee)

        return SimulationResultat(
            ancien_salaire_brut=calc["ancien_salaire_brut"],
            nouveau_salaire_brut=calc["nouveau_salaire_brut"],
            difference_brut=calc["difference_brut"],
            ancien_net_estime=est_avant["net_estime"],
            nouveau_net_estime=est_apres["net_estime"],
            difference_net=est_apres["net_estime"] - est_avant["net_estime"],
            anciennes_charges_patronales=est_avant["charges_patronales"],
            nouvelles_charges_patronales=est_apres["charges_patronales"],
            difference_charges_patronales=est_apres["charges_patronales"]
            - est_avant["charges_patronales"],
            cout_total_employeur_avant=est_avant["cout_employeur"],
            cout_total_employeur_apres=est_apres["cout_employeur"],
            difference_cout_employeur=est_apres["cout_employeur"]
            - est_avant["cout_employeur"],
            taux_augmentation_reel=calc["taux_augmentation_reel"],
            perimetre_augmentation=calc["perimetre_augmentation"],
            a_hs_structurelles=calc["a_hs_structurelles"],
            ancien_base_35h=calc["ancien_base_35h"],
            ancien_part_hs=calc["ancien_part_hs"],
            nouveau_base_35h=calc["nouveau_base_35h"],
            nouveau_part_hs=calc["nouveau_part_hs"],
            planifiee=est_augmentation_planifiee(body.effective_date, date_type.today()),
        )
    except HTTPException:
        raise
    except Exception as e:
        _handle_application_errors(e)
