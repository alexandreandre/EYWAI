"""
Cas d'usage en écriture du module employees.

Délègue au repository, auth, storage, company reader, mappers et domain rules.
Comportement identique au router legacy. Aucun accès DB direct.
"""

from __future__ import annotations
from app.core.logging import get_logger

logger = get_logger("modules.employees.application.commands")

import secrets
import string
import uuid
from datetime import date as _date
from pathlib import Path
from typing import Any, Dict, Iterator, Optional

from fastapi import HTTPException

from app.core.database import supabase
from app.modules.employees.application.auth_email_sync import sync_auth_email_for_employee
from app.modules.employees.application.dto import EmployeeCreateValidationError
from app.modules.employees.domain.rules import (
    build_dsn_import_auth_email,
    build_employee_folder_name,
    default_company_data_fallback,
    is_dsn_import_placeholder_email,
    normalize_temps_travail_fields,
)
from app.modules.employees.infrastructure.queries import allocate_collaborator_username
from app.modules.employees.domain.salary_timeline import est_augmentation_planifiee
from app.modules.pas_rates.domain.saisie_manuelle import (
    REFUS_TAUX_SAISI_A_LA_MAIN,
    bloc_pas_change,
)
from app.modules.onboarding.domain.profile import (
    enrich_employee_profile_completeness,
    fiche_suffit_au_bulletin,
    missing_payroll_fields,
)
from app.modules.employees.infrastructure.mappers import prepare_employee_insert_data
from app.modules.collective_agreements.domain.convention_datee import (
    CLE_CLASSIFICATION_AVANT,
    dater_changement_classification,
    jour,
)
from app.modules.dsn_export.domain.changement_convention import appliquer_changement_convention
from app.modules.dsn_export.domain.changement_nature import appliquer_changement_nature
from app.modules.dsn_export.domain.changement_temps_travail import (
    appliquer_changement_temps_travail,
    valeurs_dsn,
)
from app.modules.dsn_export.domain.contract_map import debut_du_contrat, map_contract_nature_to_dsn
from app.modules.employees.domain.contrat_en_cours import CHAMP_DATE_NATURE
from app.modules.employees.domain.duree_datee import (
    CHAMP_DATE_TEMPS_TRAVAIL,
    CLE_DUREES,
    noter_changement_de_duree,
)
from app.modules.dsn_export.infrastructure import settings_repository
from app.modules.payroll.engine.forfait_individuel import CLE_FORFAIT_INDIVIDUEL
from app.modules.pcs_ese.domain.changement import appliquer_changement_pcs
from app.modules.pcs_ese.domain.referentiel import code_valide
from app.modules.pcs_ese.infrastructure.transmissions import periodes_deposees
from app.modules.employees.infrastructure.providers import (
    generate_contract_pdf,
    generate_credentials_pdf,
    get_auth_provider,
    get_company_reader,
    get_storage_provider,
    on_rib_submitted,
    on_rib_updated,
    remove_accents,
)
from app.modules.employees.infrastructure.repository import (
    EmployeeRepository,
    ProfileRepository,
    _valeur_salaire_row,
)

_employee_repository = EmployeeRepository()
_profile_repository = ProfileRepository()


def _grant_collaborator_company_access(
    user_id: str,
    company_id: str,
    granted_by_user_id: Optional[str],
) -> None:
    """
    Lie le nouvel utilisateur à l'entreprise dans user_company_accesses (requis pour get_current_user).
    Aligné sur super_admin create_company_user et create_user_with_permissions (template collaborateur).
    """
    from app.modules.users.application.service import (
        copy_template_permissions_to_user,
        get_default_system_template_id,
        get_user_company_access_repository,
    )

    access_repo = get_user_company_access_repository()
    template_id = get_default_system_template_id("collaborateur")
    access_data: Dict[str, Any] = {
        "user_id": user_id,
        "company_id": company_id,
        "role": "collaborateur",
        "is_primary": True,
    }
    if template_id:
        access_data["role_template_id"] = str(template_id)

    existing = access_repo.get_by_user_and_company(user_id, company_id)
    if existing:
        update_payload: Dict[str, Any] = {
            "role": "collaborateur",
            "is_primary": True,
        }
        if template_id:
            update_payload["role_template_id"] = str(template_id)
        access_repo.update(user_id, company_id, update_payload)
    else:
        access_repo.create(access_data)

    if template_id and granted_by_user_id:
        copy_template_permissions_to_user(
            str(template_id),
            user_id,
            company_id,
            granted_by_user_id,
        )


def _create_trial_period_for_new_employee(
    employee_row: Dict[str, Any],
    company_id: str,
    requested: Optional[Dict[str, Any]],
    wanted: bool,
    created_by: Optional[str],
) -> None:
    """Pose la période d'essai du nouveau salarié, si son contrat en ouvre une."""
    from app.modules.trial_periods.application import commands as trial_commands
    from app.modules.trial_periods.application.creation import plan_trial_period
    from app.modules.trial_periods.application.queries import fetch_company_settings

    plan = plan_trial_period(
        employee_row,
        fetch_company_settings(company_id),
        requested,
        wanted=wanted,
    )
    if plan is None:
        return

    trial_commands.create_trial_period(
        company_id=company_id,
        employee_id=str(employee_row["id"]),
        created_by=created_by,
        **plan,
    )


def _create_user_with_technical_fallback(
    auth: Any,
    *,
    email: str,
    password: str,
    fallback_seed: str,
) -> tuple[str, str]:
    try:
        return auth.create_user(email=email, password=password), email
    except Exception:
        fallback_email = build_dsn_import_auth_email(fallback_seed)
        if fallback_email == email:
            raise
        return auth.create_user(email=fallback_email, password=password), fallback_email


def _planning_du_nouveau_salarie(
    company_id: str, employee_id: str, employee_data: Dict[str, Any]
) -> Dict[str, Any]:
    """Pose le planning du nouveau salarié depuis son embauche ; jamais bloquant."""
    from app.modules.schedules.application.calendar_generation import (
        appliquer_les_plans_a_un_salarie,
    )

    embauche = employee_data.get("hire_date")
    if isinstance(embauche, str):
        embauche = _date.fromisoformat(embauche[:10])
    if not isinstance(embauche, _date):
        return {"planning_mois": [], "planning_plans": []}
    try:
        resultat = appliquer_les_plans_a_un_salarie(str(company_id), employee_id, embauche)
    except Exception:
        logger.exception("Planning du nouveau salarié %s non posé", employee_id)
        return {"planning_mois": [], "planning_plans": []}
    return {"planning_mois": resultat["mois"], "planning_plans": resultat["plans"]}


def _refuser_nir_deja_connu(company_id: str, nir: Any) -> None:
    """R-318 : l'index unique ne compare que le texte exact. Un NIR saisi sans sa
    clé ferait une seconde fiche : un salarié repris de l'ancien logiciel embauché
    à nouveau partirait sans l'historique de sa fiche, le mois manquant sans blocage."""
    if not str(nir or "").strip():
        return
    from app.modules.dsn_import.infrastructure.repository import find_employee_by_nir

    if find_employee_by_nir(str(company_id), str(nir).strip()):
        raise EmployeeCreateValidationError(
            field_errors={
                "nir": (
                    "Ce numéro de sécurité sociale est déjà enregistré dans cette "
                    "société : s'il revient, utilisez « Nouveau contrat » sur sa fiche."
                )
            },
            message="Erreur lors de la création de l'employé",
        )


def _avec_prevoyance_d_office(company_id: str, employee_data: dict[str, Any]) -> dict[str, Any]:
    """La formule de prévoyance de sa catégorie, d'office si la fiche n'en choisit pas
    (04/12/2026). Ne bloque jamais la création."""
    from app.modules.prevoyance_formules.application.d_office import (
        prevoyance_a_la_creation,
    )

    try:
        return prevoyance_a_la_creation(company_id, employee_data)
    except Exception:  # la fiche se crée ; l'alerte de la fiche le dira
        logger.warning("Prévoyance d'office non posée à la création.", exc_info=True)
        return employee_data


def _avec_prevoyance_du_statut(
    employee_id: str, update_data: dict[str, Any], depuis_import: bool
) -> dict[str, Any]:
    """Statut changé sans que l'appelant envoie la prévoyance : la formule de la nouvelle
    catégorie, d'office (04/12/2026). L'import DSN a sa propre règle (`_commit_employee`)."""
    from app.modules.prevoyance_formules.application.d_office import (
        CHAMPS_DE_LA_CATEGORIE,
        prevoyance_au_changement_de_statut,
    )

    if depuis_import or not any(champ in update_data for champ in CHAMPS_DE_LA_CATEGORIE):
        return update_data
    entrantes = update_data.get("specificites_paie")
    if isinstance(entrantes, dict) and "prevoyance" in entrantes:
        return update_data
    try:
        fiche = _employee_repository.get_by_id_only(employee_id)
        return prevoyance_au_changement_de_statut(fiche, update_data) if fiche else update_data
    except Exception:  # l'enregistrement passe ; l'alerte de la fiche le dira
        logger.warning("Prévoyance d'office non posée au changement de statut.", exc_info=True)
        return update_data


async def create_employee(
    employee_data: Dict[str, Any],
    company_id: str,
    contract_file_content: Optional[bytes] = None,
    contract_content_type: Optional[str] = None,
    identity_file_content: Optional[bytes] = None,
    identity_filename: Optional[str] = None,
    identity_content_type: Optional[str] = None,
    generate_pdf_contract: bool = False,
    granted_by_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Crée un employé (Auth + profil + employees + storage + PDF + RIB).
    Comportement identique à create_employee (router legacy).
    Utilise IAuthProvider, IProfileRepository, IEmployeeRepository, IStorageProvider, ICompanyReader.
    """
    classification = employee_data.get("classification_conventionnelle")
    if isinstance(classification, dict):
        _refuser_pcs_hors_liste(str(classification.get("pcs") or "").strip())
    _refuser_nir_deja_connu(company_id, employee_data.get("nir"))
    employee_data = _avec_prevoyance_d_office(company_id, employee_data)
    new_user_id = None
    auth = get_auth_provider()
    storage = get_storage_provider()
    company_reader = get_company_reader()

    try:
        first_name = employee_data["first_name"]
        last_name = employee_data["last_name"]
        email = (employee_data.get("email") or "").strip() or None
        job_title = employee_data.get("job_title") or ""

        # La période d'essai vit dans sa propre table : on la sort du dict
        # d'insertion avant qu'il ne parte vers employees.
        employee_data = dict(employee_data)
        requested_trial = employee_data.pop("periode_essai", None)
        wanted_trial = bool(employee_data.pop("has_periode_essai", True))

        simple_punctuation = "!@#$%*?"
        alphabet = string.ascii_letters + string.digits + simple_punctuation
        password = "".join(secrets.choice(alphabet) for _ in range(12))

        username = allocate_collaborator_username(first_name, last_name)

        # Sans e-mail, le compte ne sert qu'à rattacher la fiche : une adresse
        # technique, jamais routable, comme pour un salarié repris de la DSN.
        auth_email = email or build_dsn_import_auth_email(uuid.uuid4().hex)
        try:
            new_user_id = auth.create_user(email=auth_email, password=password)
        except RuntimeError as auth_err:
            raise HTTPException(
                status_code=400,
                detail=f"Impossible de créer l'utilisateur. L'email '{email}' existe peut-être déjà ou une autre erreur est survenue.",
            ) from auth_err

        profile_data = {
            "id": str(new_user_id),
            "first_name": first_name,
            "last_name": last_name,
            "role": "collaborateur",
            "company_id": company_id,
            "job_title": job_title,
        }
        try:
            _profile_repository.upsert(profile_data)
        except RuntimeError:
            try:
                auth.delete_user(new_user_id)
            except Exception:
                pass
            raise HTTPException(
                status_code=500, detail="Échec de la création du profil utilisateur."
            )

        normalized_last_name = remove_accents(last_name).upper()
        normalized_first_name = remove_accents(first_name).capitalize()
        folder_name = build_employee_folder_name(
            normalized_last_name, normalized_first_name
        )

        db_insert_data = prepare_employee_insert_data(
            employee_data,
            new_user_id=str(new_user_id),
            company_id=company_id,
            username=username,
            folder_name=folder_name,
        )
        if not email:
            db_insert_data.pop("email", None)
        # Fiche incomplète : « en onboarding », la paie la refuse avec la liste de
        # ce qui manque ; elle passe active d'elle-même une fois complétée. Un RIB
        # seul manquant ne la retient pas : il sert au virement, pas au bulletin
        # (01/12/2026) ; le récapitulatif le dit quand même à compléter.
        a_completer = missing_payroll_fields(db_insert_data)
        db_insert_data["employment_status"] = (
            "actif" if fiche_suffit_au_bulletin(db_insert_data) else "en_onboarding"
        )

        try:
            new_employee_db = _employee_repository.create(db_insert_data)
        except RuntimeError:
            try:
                auth.delete_user(new_user_id)
            except Exception:
                pass
            raise HTTPException(
                status_code=500,
                detail="Échec de l'enregistrement de l'employé dans la base de données. Vérifiez les politiques RLS de la table 'employees' et les logs de la base de données Supabase.",
            )

        try:
            _grant_collaborator_company_access(
                str(new_user_id),
                company_id,
                granted_by_user_id,
            )
        except Exception as grant_err:
            logger.exception("Exception")
            try:
                _employee_repository.delete(new_employee_db["id"])
            except Exception:
                logger.exception("Exception")
            try:
                auth.delete_user(new_user_id)
            except Exception:
                logger.exception("Exception")
            raise HTTPException(
                status_code=500,
                detail="Échec de l'enregistrement de l'accès à l'entreprise pour le collaborateur.",
            ) from grant_err

        employee_id = str(new_employee_db["id"])

        # Période d'essai : le barème société propose, la saisie du formulaire
        # prime. Un échec ici ne doit pas annuler l'embauche — la période se
        # rattrape depuis la fiche ou la page de suivi.
        try:
            _create_trial_period_for_new_employee(
                new_employee_db,
                company_id,
                requested_trial,
                wanted_trial,
                granted_by_user_id,
            )
        except Exception:
            logger.exception("Création de la période d'essai impossible")

        storage_prefix = f"{company_id}/{employee_id}"
        company_data = company_reader.get_company_data(company_id)
        if not company_data:
            company_data = default_company_data_fallback()

        if generate_pdf_contract:
            try:
                contract_pdf_content = generate_contract_pdf(
                    employee_data=db_insert_data,
                    company_data=company_data,
                    logo_path="",
                )
                storage.upload(
                    "contracts",
                    f"{storage_prefix}/contrat.pdf",
                    contract_pdf_content,
                    "application/pdf",
                )
            except Exception as pdf_gen_error:
                logger.warning(f'ERROR: Échec de la génération du contrat PDF: {pdf_gen_error}')
                logger.exception("Exception")

        elif contract_file_content is not None:
            try:
                storage.upload(
                    "contracts",
                    f"{storage_prefix}/contrat.pdf",
                    contract_file_content,
                    contract_content_type or "application/pdf",
                )
            except Exception as storage_error:
                logger.warning(f"ERROR: Échec de l'upload du contrat PDF: {storage_error}")
                logger.exception("Exception")

        if identity_file_content is not None:
            file_extension = ".pdf"
            if identity_filename:
                lower = identity_filename.lower()
                if lower.endswith(".pdf"):
                    file_extension = ".pdf"
                elif lower.endswith((".jpg", ".jpeg")):
                    file_extension = ".jpg"
                elif lower.endswith(".png"):
                    file_extension = ".png"
                else:
                    file_extension = Path(identity_filename).suffix or ".pdf"
            else:
                ct = identity_content_type or ""
                if "pdf" in ct:
                    file_extension = ".pdf"
                elif "jpeg" in ct or "jpg" in ct:
                    file_extension = ".jpg"
                elif "png" in ct:
                    file_extension = ".png"
            content_type = identity_content_type
            if not content_type:
                content_type = (
                    "application/pdf"
                    if file_extension == ".pdf"
                    else "image/jpeg"
                    if file_extension in (".jpg", ".jpeg")
                    else "image/png"
                    if file_extension == ".png"
                    else "application/octet-stream"
                )
            try:
                storage.upload(
                    "piece_identite",
                    f"{storage_prefix}/piece_identite{file_extension}",
                    identity_file_content,
                    content_type,
                )
            except Exception as storage_error:
                logger.warning(f"ERROR: Échec de l'upload de la pièce d'identité: {storage_error}")
                logger.exception("Exception")

        try:
            pdf_content = generate_credentials_pdf(
                first_name=first_name,
                last_name=last_name,
                username=username,
                password=password,
                logo_path="",
                company_data=company_data,
            )
            storage.upload(
                "creation_compte",
                f"{storage_prefix}/creation_compte.pdf",
                pdf_content,
                "application/pdf",
            )
        except Exception as pdf_error:
            logger.warning(f'ERROR: Échec de la génération/upload du PDF de création de compte: {pdf_error}')
            logger.exception("Exception")

        response_data = dict(new_employee_db)
        response_data["generated_password"] = password
        response_data["a_completer"] = a_completer
        response_data["acces_application"] = bool(email)
        response_data.update(_planning_du_nouveau_salarie(company_id, employee_id, employee_data))

        try:
            coord = employee_data.get("coordonnees_bancaires") or {}
            new_iban = (coord.get("iban") or "").strip()
            if new_iban:
                duplicates = on_rib_submitted(
                    company_id,
                    str(new_employee_db.get("id")),
                    new_iban,
                    f"{first_name} {last_name}".strip(),
                )
                if duplicates:
                    names = [
                        f"{d.get('first_name', '')} {d.get('last_name', '')}".strip()
                        for d in duplicates
                    ]
                    response_data["warnings"] = [
                        f"RIB en doublon avec : {', '.join(names)}"
                    ]
        except Exception as rib_err:
            logger.warning(f'WARN: Vérification RIB doublon ignorée: {rib_err}')
            logger.exception("Exception")

        return response_data

    except HTTPException:
        if new_user_id:
            try:
                auth.delete_user(new_user_id)
            except Exception as delete_error:
                logger.warning(f"FATAL: Impossible de supprimer l'utilisateur orphelin {new_user_id}: {delete_error}")
        raise
    except EmployeeCreateValidationError:
        if new_user_id:
            try:
                auth.delete_user(new_user_id)
            except Exception as delete_error:
                logger.warning(f"FATAL: Impossible de supprimer l'utilisateur orphelin {new_user_id}: {delete_error}")
        raise
    except Exception as e:
        if new_user_id:
            try:
                auth.delete_user(new_user_id)
            except Exception as delete_error:
                logger.warning(f"FATAL: Impossible de supprimer l'utilisateur orphelin {new_user_id}: {delete_error}")
        error_message = str(e)
        field_errors = {}
        if "duplicate key" in error_message.lower():
            if "email" in error_message.lower():
                field_errors["email"] = "Cette adresse email est déjà utilisée"
            if "nir" in error_message.lower():
                field_errors["nir"] = (
                    "Ce numéro de sécurité sociale est déjà enregistré"
                )
        if field_errors:
            raise EmployeeCreateValidationError(
                field_errors=field_errors,
                message="Erreur lors de la création de l'employé",
            ) from e
        logger.exception("Exception")
        raise HTTPException(status_code=500, detail=f"Erreur interne : {str(e)}") from e


def create_employee_imported(
    employee_data: Dict[str, Any],
    company_id: str,
) -> Dict[str, Any]:
    """
    Crée un salarié importé (DSN) avec compte Auth collaborateur.
    Génère le PDF identifiants avec un mot de passe temporaire réel.
    """
    first_name = employee_data["first_name"]
    last_name = employee_data["last_name"]
    technical_email_seed = uuid.uuid4().hex
    email = employee_data.get("email") or build_dsn_import_auth_email(
        technical_email_seed
    )

    normalized_last_name = remove_accents(last_name).upper()
    normalized_first_name = remove_accents(first_name).capitalize()
    folder_name = build_employee_folder_name(normalized_last_name, normalized_first_name)
    username = allocate_collaborator_username(first_name, last_name)
    alphabet = string.ascii_letters + string.digits + "!@#$%*?"
    password = "".join(secrets.choice(alphabet) for _ in range(12))

    auth = get_auth_provider()
    new_user_id: Optional[str] = None
    try:
        new_user_id, email = _create_user_with_technical_fallback(
            auth,
            email=email,
            password=password,
            fallback_seed=technical_email_seed,
        )
    except RuntimeError as auth_err:
        raise HTTPException(
            status_code=400,
            detail=f"Impossible de créer le compte collaborateur importé : {auth_err}",
        ) from auth_err

    try:
        _profile_repository.upsert(
            {
                "id": str(new_user_id),
                "first_name": first_name,
                "last_name": last_name,
                "role": "collaborateur",
                "company_id": company_id,
                "job_title": employee_data.get("job_title") or "",
            }
        )
        _grant_collaborator_company_access(str(new_user_id), company_id, None)
    except Exception as access_err:
        try:
            auth.delete_user(str(new_user_id))
        except Exception:
            pass
        raise HTTPException(
            status_code=500,
            detail="Compte importé créé mais échec du profil ou de l'accès entreprise.",
        ) from access_err

    db_insert_data = prepare_employee_insert_data(
        employee_data,
        new_user_id=str(new_user_id),
        company_id=company_id,
        username=username,
        folder_name=folder_name,
    )
    db_insert_data["employment_status"] = employee_data.get("employment_status") or "actif"
    # Même règle qu'au provisionnement : seule une adresse réelle devient l'adresse de
    # contact. L'adresse technique reste cantonnée au compte Auth.
    if email and not is_dsn_import_placeholder_email(email):
        db_insert_data["email"] = email
    else:
        db_insert_data.pop("email", None)

    try:
        new_employee_db = _employee_repository.create(db_insert_data)
    except Exception:
        try:
            auth.delete_user(str(new_user_id))
        except Exception:
            pass
        raise

    employee_id = str(new_employee_db.get("id") or new_user_id)

    try:
        from app.modules.employees.application.credentials_pdf import (
            store_credentials_pdf_for_employee,
        )

        store_credentials_pdf_for_employee(
            employee_id,
            company_id,
            password=password,
            username=username,
        )
    except Exception as pdf_err:
        logger.warning(
            "Échec génération PDF identifiants pour salarié importé %s: %s",
            employee_id,
            pdf_err,
        )
    response = dict(new_employee_db)
    response["generated_password"] = password
    return response


def activate_imported_employee_account(
    employee_id: str,
    company_id: str,
    email: str,
    granted_by_user_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Crée le compte Auth pour un salarié importé et active son accès entreprise.
    """
    emp = _employee_repository.get_by_id(employee_id, company_id)
    if emp is None:
        raise HTTPException(status_code=404, detail="Employé non trouvé.")
    if emp.get("user_id"):
        raise HTTPException(
            status_code=400,
            detail="Ce salarié possède déjà un compte utilisateur.",
        )

    auth = get_auth_provider()
    alphabet = string.ascii_letters + string.digits + "!@#$%*?"
    password = "".join(secrets.choice(alphabet) for _ in range(12))

    try:
        new_user_id = auth.create_user(email=email, password=password)
    except RuntimeError as auth_err:
        raise HTTPException(
            status_code=400,
            detail=f"Impossible de créer le compte : {auth_err}",
        ) from auth_err

    profile_data = {
        "id": str(new_user_id),
        "first_name": emp.get("first_name", ""),
        "last_name": emp.get("last_name", ""),
        "role": "collaborateur",
        "company_id": company_id,
        "job_title": emp.get("job_title") or "",
    }
    try:
        _profile_repository.upsert(profile_data)
    except RuntimeError:
        try:
            auth.delete_user(new_user_id)
        except Exception:
            pass
        raise HTTPException(status_code=500, detail="Échec de la création du profil.")

    username = allocate_collaborator_username(
        str(emp.get("first_name") or ""),
        str(emp.get("last_name") or ""),
        exclude_employee_id=employee_id,
        existing=str(emp.get("username") or "") or None,
    )
    update_employee(
        employee_id,
        {
            "email": email,
            "username": username,
        },
    )
    _employee_repository.update(
        employee_id,
        {"user_id": str(new_user_id), "employment_status": "actif"},
    )

    try:
        _grant_collaborator_company_access(
            str(new_user_id),
            company_id,
            granted_by_user_id,
        )
    except Exception as grant_err:
        raise HTTPException(
            status_code=500,
            detail="Compte créé mais échec de l'accès entreprise.",
        ) from grant_err

    credentials_pdf_path: Optional[str] = None
    try:
        from app.modules.employees.application.credentials_pdf import (
            store_credentials_pdf_for_employee,
        )

        credentials_pdf_path = store_credentials_pdf_for_employee(
            employee_id,
            company_id,
            password=password,
            username=username,
        )
    except Exception as pdf_err:
        logger.warning(
            "Échec génération PDF identifiants après activation %s: %s",
            employee_id,
            pdf_err,
        )

    return {
        "employee_id": employee_id,
        "user_id": str(new_user_id),
        "email": email,
        "username": username,
        "generated_password": password,
        "credentials_pdf_path": credentials_pdf_path,
    }


def _maybe_activate_after_onboarding(employee_id: str) -> None:
    """Passe en actif un salarié en onboarding dont la fiche paie est complète."""
    emp = _employee_repository.get_by_id_only(employee_id)
    if not emp:
        return
    if str(emp.get("employment_status") or "").lower() != "en_onboarding":
        return
    if fiche_suffit_au_bulletin(emp):
        _employee_repository.update(employee_id, {"employment_status": "actif"})


def _merge_json_dicts(
    current: Dict[str, Any] | None, update: Dict[str, Any]
) -> Dict[str, Any]:
    merged = dict(current or {})
    for key, value in update.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = {**merged[key], **value}
        else:
            merged[key] = value
    return merged


def _taux_float(valeur: Any) -> float | None:
    try:
        return None if valeur in (None, "") else float(valeur)
    except (TypeError, ValueError):
        return None


def _demarquer_pas_saisi_a_la_main(
    merged: Dict[str, Any],
    incoming: Dict[str, Any],
    courant: Dict[str, Any] | None = None,
) -> Dict[str, Any]:
    """Un taux PAS saisi à la main n'hérite pas de la date du fichier précédent.

    La période dit de quel mois vient le taux, et le suivi des taux s'en sert
    pour juger sa fraîcheur. Sans cette remise à zéro, un taux corrigé au
    clavier garderait la date du dernier dépôt et passerait pour à jour.

    Seulement si le taux change ([B3], 12/10/2026) : le formulaire de fiche
    renvoyait le taux à chaque enregistrement, et la date s'effaçait sans que
    personne y ait touché. Sans date, le rafraîchissement par DSN ne sait plus
    refuser un taux plus ancien que celui détenu.
    """
    pas_entrant = incoming.get("prelevement_a_la_source")
    if not isinstance(pas_entrant, dict) or "taux" not in pas_entrant:
        return merged
    if pas_entrant.get("periode"):
        return merged
    pas_courant = (courant or {}).get("prelevement_a_la_source")
    if isinstance(pas_courant, dict):
        avant, apres = _taux_float(pas_courant.get("taux")), _taux_float(pas_entrant.get("taux"))
        if avant is not None and apres is not None and abs(avant - apres) < 0.0005:
            return merged

    pas_fusionne = merged.get("prelevement_a_la_source")
    if not isinstance(pas_fusionne, dict) or "periode" not in pas_fusionne:
        return merged

    pas_fusionne = {k: v for k, v in pas_fusionne.items() if k != "periode"}
    merged = dict(merged)
    merged["prelevement_a_la_source"] = pas_fusionne
    return merged


def _aujourd_hui() -> _date:
    return _date.today()


def _refuser_pcs_hors_liste(code: str) -> None:
    """CRE-11 (cahier technique DSN 2026.1.2, p. 183) : seules les 430 valeurs de la table
    PCSESE passent ; un code saisi hors liste ferait refuser la DSN."""
    if code and not code_valide(code):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Code PCS-ESE « {code} » absent de la liste officielle (table DSN PCSESE) : "
                "choisissez-le dans la liste. Rien n'a été enregistré."
            ),
        )


def _avec_changement_pcs(
    employee_id: str,
    update_data: Dict[str, Any],
    depuis_import: bool,
    date_effet: Optional[_date] = None,
) -> None:
    """Code PCS-ESE changé : l'ancien code et la date restent sur la fiche pour le bloc
    S21.G00.41 de la DSN (guide OETH de l'Urssaf, v2.5, p. 46). Un import DSN ne note rien
    (le cabinet a déjà déclaré) et ne remet jamais « 9999 » sur un vrai code."""
    apres = update_data.get("classification_conventionnelle")
    if not isinstance(apres, dict):
        return
    curr = _employee_repository.get_by_id_only(employee_id) or {}
    avant = curr.get("classification_conventionnelle")
    avant = avant if isinstance(avant, dict) else {}
    code_avant = str(avant.get("pcs") or "").strip()
    code_apres = str(apres.get("pcs") or "").strip()
    if not depuis_import and code_apres and code_apres != code_avant:
        _refuser_pcs_hors_liste(code_apres)
    deposees: frozenset = frozenset()
    if not depuis_import and code_apres and code_apres != code_avant and curr.get("company_id"):
        deposees = periodes_deposees(str(curr["company_id"]))
    update_data["classification_conventionnelle"] = appliquer_changement_pcs(
        avant,
        apres,
        aujourd_hui=date_effet or _aujourd_hui(),
        depuis_import=depuis_import,
        periodes_declarees=deposees,
        debut_contrat=debut_du_contrat(curr) if curr else None,
    )


def _avec_changement_convention(
    employee_id: str,
    update_data: Dict[str, Any],
    depuis_import: bool,
    date_effet: Optional[_date] = None,
) -> None:
    """Convention collective changée : l'ancienne reste sur la fiche pour le bloc S21.G00.41 de
    la DSN (R-462, comme le code PCS-ESE). Un import DSN ne note rien."""
    apres = update_data.get("classification_conventionnelle")
    if not isinstance(apres, dict):
        return
    curr = _employee_repository.get_by_id_only(employee_id) or {}
    avant = curr.get("classification_conventionnelle")
    avant = avant if isinstance(avant, dict) else {}
    a_change = str(apres.get("idcc") or "").strip() != str(avant.get("idcc") or "").strip()
    deposees: frozenset = frozenset()
    if not depuis_import and a_change and curr.get("company_id"):
        deposees = periodes_deposees(str(curr["company_id"]))
    update_data["classification_conventionnelle"] = appliquer_changement_convention(
        avant,
        apres,
        aujourd_hui=date_effet or _aujourd_hui(),
        depuis_import=depuis_import,
        periodes_declarees=deposees,
        debut_contrat=debut_du_contrat(curr) if curr else None,
    )


#: Champ de la mise à jour (pas une colonne) : la classification envoyée vaut
#: à partir de cette date ; les mois d'avant gardent celle enregistrée.
CHAMP_DATE_CLASSIFICATION = "classification_a_partir_du"


def _sans_note(classification: Any) -> Any:
    if not isinstance(classification, dict):
        return classification
    return {k: v for k, v in classification.items() if k != CLE_CLASSIFICATION_AVANT}


def _avec_classification_datee(
    employee_id: str, update_data: Dict[str, Any], date_effet: Optional[_date]
) -> None:
    """Classification changée avec une date d'effet : celle d'avant reste sur la
    fiche pour les mois antérieurs (bulletins, empreinte, DSN, sorties). Sans
    date, la note enregistrée est gardée ; celle que le client renvoie est ignorée."""
    apres = update_data.get("classification_conventionnelle")
    if not isinstance(apres, dict):
        return
    curr = _employee_repository.get_by_id_only(employee_id) or {}
    avant = curr.get("classification_conventionnelle")
    if date_effet is not None and _sans_note(apres) == _sans_note(avant):
        date_effet = None
    update_data["classification_conventionnelle"] = dater_changement_classification(
        avant, apres, date_effet
    )


_CHAMPS_TEMPS_TRAVAIL = (
    "is_forfait_jour",
    "is_temps_partiel",
    "duree_hebdomadaire",
)


def _quotite_forfait_jours(company_id: str) -> str:
    """La quotité déclarée des forfaits de la société ; vide si le paramétrage ne se lit pas
    (la fiche s'enregistre quand même, avec la quotité forfaitaire par défaut)."""
    try:
        return settings_repository.charger(company_id).quotite_forfait_jours
    except settings_repository.ParametrageDsnIllisible:
        return ""


def _avec_durees_datees(
    fiche_avant: Dict[str, Any], update_data: Dict[str, Any], date_effet: Optional[_date]
) -> None:
    """La liste des durées d'avant (horaire daté, `employees/domain/duree_datee`) :
    gardée telle quelle à chaque enregistrement, complétée quand la durée ou le
    temps partiel change. Sans date d'effet, le premier du mois."""
    if "classification_conventionnelle" not in update_data and not any(
        champ in update_data for champ in ("duree_hebdomadaire", "is_temps_partiel")
    ):
        return
    debut = jour(debut_du_contrat(fiche_avant)) if fiche_avant else None
    envoyee = "classification_conventionnelle" in update_data
    nouvelle = noter_changement_de_duree(
        fiche_avant,
        update_data.get(
            "classification_conventionnelle", fiche_avant.get("classification_conventionnelle")
        ),
        duree_apres=update_data.get("duree_hebdomadaire", fiche_avant.get("duree_hebdomadaire")),
        temps_partiel_apres=update_data.get(
            "is_temps_partiel", fiche_avant.get("is_temps_partiel")
        ),
        a_partir_du=date_effet or _aujourd_hui().replace(day=1),
        debut_contrat=debut,
    )
    # Classification non envoyée et rien de changé : rien à écrire (une
    # classification NULL ou en texte reste telle quelle).
    if envoyee or nouvelle != fiche_avant.get("classification_conventionnelle"):
        update_data["classification_conventionnelle"] = nouvelle


def _garder_la_liste_a_l_import(employee_id: str, update_data: Dict[str, Any]) -> None:
    """Un import DSN ne date rien, mais garde la liste des durées d'avant dans la
    classification qu'il envoie."""
    envoyee = update_data.get("classification_conventionnelle")
    if not isinstance(envoyee, dict):
        return
    stockee = (_employee_repository.get_by_id_only(employee_id) or {}).get(
        "classification_conventionnelle"
    )
    if isinstance(stockee, dict) and stockee.get(CLE_DUREES):
        update_data["classification_conventionnelle"] = {**envoyee, CLE_DUREES: stockee[CLE_DUREES]}


def _avec_changement_temps_travail(
    employee_id: str,
    update_data: Dict[str, Any],
    depuis_import: bool,
    date_effet: Optional[_date] = None,
) -> None:
    """Temps de travail changé : les valeurs d'avant restent sur la fiche pour le bloc
    S21.G00.41 de la DSN (R-462, comme le code PCS-ESE), et la durée d'avant pour les
    bulletins des mois d'avant (horaire daté). Un import DSN ne note rien."""
    if depuis_import:
        _garder_la_liste_a_l_import(employee_id, update_data)
    specificites = update_data.get("specificites_paie")
    forfait_touche = isinstance(specificites, dict) and CLE_FORFAIT_INDIVIDUEL in specificites
    if not forfait_touche and not any(champ in update_data for champ in _CHAMPS_TEMPS_TRAVAIL):
        if "classification_conventionnelle" in update_data and not depuis_import:
            _avec_durees_datees(
                _employee_repository.get_by_id_only(employee_id) or {}, update_data, None
            )
        return
    fiche_avant = _employee_repository.get_by_id_only(employee_id) or {}
    if not depuis_import:
        _avec_durees_datees(fiche_avant, update_data, date_effet)
    fiche_apres = {
        **fiche_avant,
        **{c: update_data[c] for c in _CHAMPS_TEMPS_TRAVAIL if c in update_data},
        **({"specificites_paie": specificites} if isinstance(specificites, dict) else {}),
    }
    # Le plus souvent rien n'a changé : on évite les lectures et on ne réécrit rien.
    change = valeurs_dsn(fiche_avant) != valeurs_dsn(fiche_apres)
    if not change or not fiche_avant.get("company_id"):
        return
    fiche_apres["classification_conventionnelle"] = update_data.get(
        "classification_conventionnelle", fiche_avant.get("classification_conventionnelle")
    )
    societe = str(fiche_avant["company_id"])
    update_data["classification_conventionnelle"] = appliquer_changement_temps_travail(
        fiche_avant,
        fiche_apres,
        aujourd_hui=_aujourd_hui(),
        depuis_import=depuis_import,
        periodes_declarees=frozenset() if depuis_import else periodes_deposees(societe),
        debut_contrat=debut_du_contrat(fiche_avant),
        quotite_forfait_jours="" if depuis_import else _quotite_forfait_jours(societe),
        date_effet=date_effet,
    )


def _avec_changement_nature(
    employee_id: str,
    update_data: Dict[str, Any],
    depuis_import: bool,
    date_effet: Optional[_date] = None,
) -> None:
    """Nature du contrat changée (un CDD passé en CDI, par le geste ou par « Corriger ») :
    l'ancienne reste sur la fiche pour le bloc S21.G00.41 de la DSN, avec la fin prévue et
    le motif du contrat d'avant. Sans date d'effet, le premier du mois. Un import DSN ne
    note rien."""
    if "contract_type" not in update_data:
        return
    fiche_avant = _employee_repository.get_by_id_only(employee_id) or {}
    if not fiche_avant.get("company_id"):
        return
    if map_contract_nature_to_dsn(fiche_avant.get("contract_type")) == map_contract_nature_to_dsn(
        update_data.get("contract_type")
    ):
        return
    jour_effet = date_effet or _aujourd_hui().replace(day=1)
    update_data["classification_conventionnelle"] = appliquer_changement_nature(
        fiche_avant,
        update_data.get("contract_type"),
        update_data.get("classification_conventionnelle"),
        date_effet=jour_effet,
        depuis_import=depuis_import,
        periodes_declarees=frozenset()
        if depuis_import
        else periodes_deposees(str(fiche_avant["company_id"])),
    )


def update_employee(
    employee_id: str, update_data: Dict[str, Any], *, depuis_import: bool = False
) -> Dict[str, Any]:
    """
    Met à jour un employé (dont alertes RIB si coordonnées bancaires modifiées).
    Comportement identique à update_employee (router legacy).

    `depuis_import` : la mise à jour vient d'une DSN importée (ce que le cabinet a déclaré).
    """
    for _key, _val in list(update_data.items()):
        if isinstance(_val, _date):
            update_data[_key] = _val.isoformat()

    # La date d'effet d'une nouvelle classification (Zone 404 : Syntec au
    # 01/11/2026) : pas une colonne, elle se pose dans la classification.
    date_classification = jour(update_data.pop(CHAMP_DATE_CLASSIFICATION, None))
    _avec_changement_pcs(employee_id, update_data, depuis_import, date_classification)
    _avec_changement_convention(employee_id, update_data, depuis_import, date_classification)
    _avec_classification_datee(employee_id, update_data, date_classification)
    # La date d'effet d'un changement de nature (« Passer en CDI ») : pas une colonne.
    date_nature = jour(update_data.pop(CHAMP_DATE_NATURE, None))
    _avec_changement_nature(employee_id, update_data, depuis_import, date_nature)

    if "is_temps_partiel" in update_data or "duree_hebdomadaire" in update_data:
        curr = _employee_repository.get_by_id_only(employee_id) or {}
        is_tp, duree = normalize_temps_travail_fields(
            update_data.get("is_temps_partiel", curr.get("is_temps_partiel")),
            update_data.get("duree_hebdomadaire", curr.get("duree_hebdomadaire")),
        )
        update_data["is_temps_partiel"] = is_tp
        update_data["duree_hebdomadaire"] = duree

    update_data = _avec_prevoyance_du_statut(employee_id, update_data, depuis_import)

    if "specificites_paie" in update_data:
        curr = _employee_repository.get_by_id_only(employee_id)
        current_spec = (curr or {}).get("specificites_paie") or {}
        if not isinstance(current_spec, dict):
            current_spec = {}
        incoming_spec = update_data.get("specificites_paie") or {}
        if not isinstance(incoming_spec, dict):
            incoming_spec = {}
        update_data["specificites_paie"] = _demarquer_pas_saisi_a_la_main(
            _merge_json_dicts(current_spec, incoming_spec), incoming_spec, current_spec
        )

    # La date d'effet d'un changement de durée (horaire daté) : pas une colonne.
    date_temps_travail = jour(update_data.pop(CHAMP_DATE_TEMPS_TRAVAIL, None))
    _avec_changement_temps_travail(employee_id, update_data, depuis_import, date_temps_travail)

    if "coordonnees_bancaires" in update_data:
        try:
            curr = _employee_repository.get_by_id_only(employee_id)
            if curr:
                company_id = curr.get("company_id")
                emp_name = (
                    f"{curr.get('first_name', '')} {curr.get('last_name', '')}".strip()
                )
                old_coord = curr.get("coordonnees_bancaires") or {}
                old_iban = (
                    (old_coord.get("iban") or "").strip()
                    if isinstance(old_coord, dict)
                    else ""
                )
                new_coord = update_data.get("coordonnees_bancaires") or {}
                new_iban = (
                    (new_coord.get("iban") or "").strip()
                    if isinstance(new_coord, dict)
                    else ""
                )
                if new_iban and company_id:
                    on_rib_updated(
                        company_id, employee_id, old_iban, new_iban, emp_name
                    )
                    on_rib_submitted(company_id, employee_id, new_iban, emp_name)
        except Exception as rib_err:
            logger.warning(f'WARN: Alertes RIB ignorées lors de la mise à jour: {rib_err}')
            logger.exception("Exception")

    try:
        updated = _employee_repository.update(employee_id, update_data)
    except Exception as e:
        error_message = str(e)
        if "duplicate key" in error_message.lower() and "nir" in error_message.lower():
            raise HTTPException(
                status_code=400,
                detail="Ce numéro de sécurité sociale est déjà enregistré.",
            ) from e
        raise
    if updated is None:
        raise HTTPException(
            status_code=404, detail="Employé non trouvé ou aucune donnée modifiée."
        )
    _maybe_activate_after_onboarding(employee_id)
    refreshed = _employee_repository.get_by_id_only(employee_id)
    result = refreshed if refreshed is not None else updated
    if "email" in update_data:
        # Point de passage unique des mises à jour : import d'enrichissement, saisie RH
        # ou script de reprise passent tous par ici.
        sync_auth_email_for_employee(result)
    return enrich_employee_profile_completeness(result)


MESSAGE_SALAIRE_DATE = (
    "Ce salarié a un historique de salaire : son salaire se change avec une date "
    "d'effet (bouton « Changer le salaire », rubrique Rémunération). Rien n'a été "
    "enregistré."
)


def refus_taux_pas_a_la_main(employee_id: str, update_data: dict[str, Any]) -> str | None:
    """Refus d'un prélèvement à la source changé à la main sur la fiche (PAS-MANUEL, 03/12).

    Le taux vient de la DGFiP (DSN, CRM) ou de la grille. Taux, case
    « personnalisé », période ou type changés : refusé. Le même bloc renvoyé par
    un formulaire passe. L'import d'une DSN n'appelle pas ce refus.
    """
    entrantes = update_data.get("specificites_paie")
    if not isinstance(entrantes, dict) or "prelevement_a_la_source" not in entrantes:
        return None
    fiche = _employee_repository.get_by_id_only(employee_id) or {}
    if bloc_pas_change(fiche.get("specificites_paie"), entrantes):
        return REFUS_TAUX_SAISI_A_LA_MAIN
    return None


def refus_salaire_sans_date(
    employee_id: str, company_id: str, salaire_de_base: Any
) -> str | None:
    """Refus d'un salaire changé sur la fiche d'un salarié qui a un historique.

    La génération remet sur la fiche le salaire de l'historique daté
    (`sync_employee_salaire_actif`) : un salaire tapé ici serait perdu au
    bulletin suivant. Le même salaire renvoyé par le formulaire passe, comme
    tout salaire d'une fiche sans historique.
    """
    if not isinstance(salaire_de_base, dict) or salaire_de_base.get("valeur") is None:
        return None
    try:
        demande = round(float(salaire_de_base["valeur"]), 2)
    except (TypeError, ValueError):
        return None
    fiche = _employee_repository.get_by_id(employee_id, company_id)
    if fiche is None:
        return None
    if demande == round(_valeur_salaire_row(fiche), 2):
        return None
    if not _employee_repository.get_salary_history(employee_id, company_id):
        return None
    return MESSAGE_SALAIRE_DATE


def apply_salary_update(
    employee_id: str,
    company_id: str,
    ancien_salaire: Dict[str, Any],
    nouveau_salaire: Dict[str, Any],
    motif: str | None,
    effective_date: str,
    created_by: str,
) -> Dict[str, Any]:
    """
    Insère salary_history. Met à jour salaire_de_base seulement si effective_date <= aujourd'hui.
    Retourne la ligne d'historique insérée.
    """
    eff = _date.fromisoformat(str(effective_date)[:10])
    row = _employee_repository.insert_salary_history(
        employee_id=employee_id,
        company_id=company_id,
        ancien_salaire=ancien_salaire,
        nouveau_salaire=nouveau_salaire,
        motif=motif,
        effective_date=effective_date,
        created_by=created_by,
    )
    if not est_augmentation_planifiee(eff, _date.today()):
        synced = _employee_repository.sync_salaire_actif(
            employee_id, company_id, _date.today()
        )
        if synced is None:
            raise HTTPException(
                status_code=404,
                detail="Employé introuvable lors de la synchronisation du salaire.",
            )
    _maybe_activate_after_onboarding(employee_id)
    return row


def sync_employee_salaire_actif(
    employee_id: str,
    company_id: str,
    as_of: _date | None = None,
) -> Optional[Dict[str, Any]]:
    """Synchronise employees.salaire_de_base depuis salary_history."""
    return _employee_repository.sync_salaire_actif(
        employee_id, company_id, as_of or _date.today()
    )


def upload_employee_contract(
    employee_id: str,
    company_id: str,
    file_content: bytes,
    content_type: Optional[str] = None,
) -> None:
    """Dépose ou remplace le contrat PDF signé d'un collaborateur existant."""
    if not file_content:
        raise HTTPException(status_code=400, detail="Fichier vide.")

    employee = _employee_repository.get_by_id(employee_id, company_id)
    if employee is None:
        raise HTTPException(status_code=404, detail="Employé non trouvé.")

    storage = get_storage_provider()
    storage_prefix = f"{company_id}/{employee_id}"
    try:
        storage.upload(
            "contracts",
            f"{storage_prefix}/contrat.pdf",
            file_content,
            content_type or "application/pdf",
        )
    except Exception as storage_error:
        logger.warning("ERROR: Échec de l'upload du contrat PDF: %s", storage_error)
        logger.exception("Exception")
        raise HTTPException(
            status_code=500,
            detail="Impossible d'enregistrer le contrat PDF.",
        ) from storage_error

    # Le dépôt du contrat peut être la dernière étape d'onboarding : si la fiche
    # paie est déjà complète, activer le salarié sans attendre une autre action.
    _maybe_activate_after_onboarding(employee_id)


_EMPLOYEE_DELETE_STEP_LABELS: Dict[str, str] = {
    "preparation": "Lecture de la fiche…",
    "storage": "Suppression des fichiers (contrats, bulletins…)…",
    "data": "Suppression des données (absences, paie, plannings…)…",
    "account": "Retrait des accès et du compte…",
    "finalize": "Finalisation…",
}


def _employee_display_name(emp: Dict[str, Any], employee_id: str) -> str:
    first = (emp.get("first_name") or "").strip()
    last = (emp.get("last_name") or "").strip()
    return f"{first} {last}".strip() or employee_id


def _employee_has_payslips(employee_id: str, company_id: str) -> bool:
    """True si le salarié possède au moins un bulletin dans l'entreprise active."""
    result = (
        supabase.table("payslips")
        .select("id")
        .eq("employee_id", employee_id)
        .eq("company_id", company_id)
        .limit(1)
        .execute()
    )
    return bool(result.data)


def _iter_employee_deletion(
    employee_id: str, company_id: str
) -> Iterator[Dict[str, Any]]:
    """Émet une étape NDJSON par phase réelle de suppression d'un salarié."""
    from app.modules.employees.application.deletion_cleanup import (
        cleanup_employee_orphan_rows,
        cleanup_employee_storage,
        cleanup_user_account_for_company,
    )
    from app.shared.db_errors import raise_http_for_db_error

    auth = get_auth_provider()

    yield {
        "event": "step",
        "step": "preparation",
        "label": _EMPLOYEE_DELETE_STEP_LABELS["preparation"],
    }
    emp = _employee_repository.get_by_id(employee_id, company_id)
    if emp is None:
        raise HTTPException(status_code=404, detail="Employé non trouvé.")
    if _employee_has_payslips(employee_id, company_id):
        raise HTTPException(
            status_code=409,
            detail=(
                "Suppression impossible : ce salarié possède des bulletins de paie. "
                "Supprimez d'abord les bulletins associés."
            ),
        )

    auth_uid = str(emp.get("user_id") or employee_id)

    try:
        yield {
            "event": "step",
            "step": "storage",
            "label": _EMPLOYEE_DELETE_STEP_LABELS["storage"],
        }
        cleanup_employee_storage(company_id, employee_id)

        yield {
            "event": "step",
            "step": "data",
            "label": _EMPLOYEE_DELETE_STEP_LABELS["data"],
        }
        cleanup_employee_orphan_rows(employee_id)

        yield {
            "event": "step",
            "step": "account",
            "label": _EMPLOYEE_DELETE_STEP_LABELS["account"],
        }
        delete_auth_account = cleanup_user_account_for_company(
            auth_uid, company_id, employee_id
        )
        _employee_repository.delete(employee_id)

        if delete_auth_account:
            try:
                auth.delete_user(auth_uid)
            except Exception as auth_exc:
                msg = str(auth_exc).lower()
                if "not found" not in msg:
                    raise

        yield {
            "event": "step",
            "step": "finalize",
            "label": _EMPLOYEE_DELETE_STEP_LABELS["finalize"],
        }
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("delete_employee failed for %s", employee_id)
        raise_http_for_db_error(exc)


def iter_delete_all_company_employees(
    company_id: str,
) -> Iterator[Dict[str, Any]]:
    """Supprime tous les employés et émet la progression (NDJSON)."""
    from app.core.database import supabase

    company_resp = (
        supabase.table("companies")
        .select("id, company_name")
        .eq("id", company_id)
        .maybe_single()
        .execute()
    )
    if company_resp is None or not company_resp.data:
        raise LookupError("Entreprise non trouvée")

    company_name = company_resp.data.get("company_name") or company_id
    employees = _employee_repository.get_by_company(company_id)
    total = len(employees)
    removed: list[Dict[str, str]] = []
    failed: list[Dict[str, str]] = []

    yield {
        "event": "started",
        "company_id": company_id,
        "company_name": company_name,
        "total": total,
    }

    for index, emp in enumerate(employees, start=1):
        employee_id = str(emp.get("id") or "")
        if not employee_id:
            continue
        display_name = _employee_display_name(emp, employee_id)
        context = {
            "index": index,
            "total": total,
            "employee_id": employee_id,
            "employee_name": display_name,
        }

        yield {"event": "employee_started", **context}

        try:
            for step_event in _iter_employee_deletion(employee_id, company_id):
                yield {**step_event, **context}
            removed.append(
                {"employee_id": employee_id, "employee_name": display_name}
            )
            yield {"event": "employee_done", **context}
        except HTTPException as exc:
            error = str(exc.detail)
            failed.append(
                {
                    "employee_id": employee_id,
                    "employee_name": display_name,
                    "error": error,
                }
            )
            yield {"event": "employee_failed", "error": error, **context}
        except Exception as exc:
            logger.warning(
                "Suppression employé %s échouée pour entreprise %s : %s",
                employee_id,
                company_id,
                exc,
            )
            error = str(exc)
            failed.append(
                {
                    "employee_id": employee_id,
                    "employee_name": display_name,
                    "error": error,
                }
            )
            yield {"event": "employee_failed", "error": error, **context}

    result = {
        "success": len(failed) == 0,
        "company_id": company_id,
        "company_name": company_name,
        "requested_count": total,
        "removed_count": len(removed),
        "removed": removed,
        "failed": failed,
    }

    if len(failed) == 0:
        from app.modules.employees.application.company_onboarding_reset import (
            reset_company_onboarding_after_employee_purge,
        )

        try:
            result["onboarding_reset"] = reset_company_onboarding_after_employee_purge(
                company_id
            )
        except Exception as exc:
            logger.warning(
                "Réinitialisation onboarding échouée pour entreprise %s : %s",
                company_id,
                exc,
            )
            result["onboarding_reset_error"] = str(exc)

    yield {"event": "completed", "result": result}


def delete_all_company_employees(company_id: str) -> Dict[str, Any]:
    """Supprime tous les employés d'une entreprise et leurs données liées."""
    result: Dict[str, Any] | None = None
    for event in iter_delete_all_company_employees(company_id):
        if event.get("event") == "completed":
            result = event.get("result")
    if result is None:
        raise RuntimeError("Suppression interrompue sans résultat final")
    return result


def delete_employee(employee_id: str, company_id: str) -> None:
    """
    Supprime un employé et toutes ses données liées (cascade DB + storage + compte).
    """
    for _ in _iter_employee_deletion(employee_id, company_id):
        pass


def confirm_trial_period(
    employee_id: str,
    company_id: str,
    confirmed_by: Optional[str] = None,
) -> Dict[str, Any]:
    """Confirme l'embauche en clôturant le suivi de période d'essai.

    Conservée pour la route historique de la fiche salarié ; l'écriture porte
    désormais sur la table trial_periods.
    """
    from app.modules.trial_periods.application import commands as trial_commands
    from app.modules.trial_periods.infrastructure.repository import (
        repository as trial_repository,
    )

    emp = _employee_repository.get_by_id(employee_id, company_id)
    if emp is None:
        raise HTTPException(status_code=404, detail="Employé non trouvé.")

    active = trial_repository.get_active_for_employee(employee_id)
    if active is None:
        raise HTTPException(
            status_code=400,
            detail="Aucune période d'essai en cours pour ce collaborateur.",
        )

    trial_commands.confirm_trial_period(str(active["id"]), confirmed_by)

    updated = _employee_repository.get_by_id(employee_id, company_id)
    if updated is None:
        raise HTTPException(status_code=404, detail="Employé non trouvé.")
    return updated
