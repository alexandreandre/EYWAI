# Service applicatif exports — orchestration des cas d'usage.
# Logique migrée depuis api/routers/exports.py ; les routers ne font qu'appeler ce service.
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Union

from app.modules.dsn_export.domain.norme import norme_de_la_periode
from app.modules.dsn_export.domain.rectification import lire_numero_ordre
from app.modules.dsn_export.domain.societe_de_test import essai_impose, est_societe_de_test
from app.modules.exports.application import commands
from app.modules.exports.application import queries
from app.modules.exports.application.dto import ExportRecordForInsert
from app.modules.exports.infrastructure import providers
from app.modules.exports.infrastructure.storage import (
    upload_export_file,
    create_signed_url,
)
from app.modules.exports.domain import rules as domain_rules
from app.modules.exports.domain.formats_cabinet import nom_fichier_cabinet
from app.modules.exports.infrastructure.queries import get_user_display_name
from app.modules.exports.schemas import (
    ExportPreviewRequest,
    ExportPreviewResponse,
    ExportGenerateRequest,
    ExportGenerateResponse,
    ExportTotals,
    ExportAnomaly,
    ExportFileInfo,
    ExportReport,
    DSNReport,
    DSNGenerateResponse,
    ExportHistoryResponse,
)

BUCKET = "exports"


def _horodater(nom: str, instant: int | None = None) -> str:
    """« virement_salaires_2026_06.csv » → « virement_salaires_2026_06_1781258400.csv ».

    Un nom fixé par la seule période faisait écraser, en dépôt `upsert`, le
    fichier d'un export par celui de l'export suivant du même mois [I16].
    `instant` commun aux fichiers d'un même export.
    """
    horodatage = int(time.time()) if instant is None else instant
    base, point, extension = nom.rpartition(".")
    if not point:
        return f"{nom}_{horodatage}"
    return f"{base}_{horodatage}.{extension}"


#: Les exports en tableau : leur Excel se met en PDF (Elsa, 17/11). Les fichiers
#: à format imposé (DSN, FEC, Quadra, Sage, SEPA) n'ont pas de PDF.
TYPES_EN_PDF = frozenset(
    {
        "journal_paie",
        "charges_sociales",
        "od_salaires",
        "od_charges_sociales",
        "od_pas",
        "od_globale",
        "export_cabinet_generique",
        "notes_frais",
        "acomptes",
        "saisies",
        "virement_salaires",
        "virement_acomptes",
        "paiement_organismes",
        "prets_employeur",
        "attestations_annexes",
        "conges_absences",
        "provision_cp",
        "recapitulatif_montants",
    }
)


def _assert_can_generate(company_id: str, request: ExportGenerateRequest) -> None:
    """Vérifie via preview que la génération est autorisée (sauf DSN : accept_warnings)."""
    if request.export_type == "dsn_mensuelle":
        return
    preview_req = ExportPreviewRequest(
        export_type=request.export_type,
        period=request.period,
        company_id=request.company_id,
        employee_ids=request.employee_ids,
        filters=request.filters,
        excluded_employee_ids=request.excluded_employee_ids,
        execution_date=request.execution_date,
        payment_label=request.payment_label,
    )
    preview = queries.preview_export(company_id, preview_req)
    if preview.can_generate:
        return
    blocking = [
        a
        for a in preview.anomalies
        if a.severity == "blocking" or a.type == "error"
    ]
    if blocking:
        first = blocking[0]
        detail = first.message
        if first.employee_name:
            detail = f"{first.employee_name} — {detail}"
        raise ValueError(f"Génération impossible : {detail}")
    raise ValueError(
        "Génération impossible : vérifiez les anomalies sur la période sélectionnée."
    )


def preview_export(
    company_id: str, request: ExportPreviewRequest
) -> ExportPreviewResponse:
    """Prévisualise un export sans générer de fichier."""
    return queries.preview_export(company_id, request)


def marquer_dsn_hors_martine(
    company_id: str, user_id: str, period: str, note: Optional[str] = None
) -> Dict[str, str]:
    """Marque à la main l'étape « DSN et export comptable faits » du mois : la
    DSN est déposée hors de Martine (décision du 12/10/2026). L'historique des
    exports garde qui, quand et pour quel mois ; aucun fichier."""
    try:
        datetime.strptime(str(period), "%Y-%m")
    except ValueError:
        raise ValueError("Le mois doit s'écrire AAAA-MM.") from None
    note_propre = (note or "").strip()
    record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": "dsn_hors_martine",
        "period": period,
        "parameters": {"note": note_propre} if note_propre else {},
        "file_paths": [],
        "report": {},
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(record)
    return {"export_id": export_id, "period": period}


def get_export_history(
    company_id: str,
    export_type: Optional[str] = None,
    period: Optional[str] = None,
) -> ExportHistoryResponse:
    """Récupère l'historique des exports."""
    return queries.get_export_history(company_id, export_type, period)


def get_export_download_url(
    company_id: str, export_id: str, file_index: int = 0
) -> str:
    """Retourne l'URL signée pour télécharger un fichier d'un export."""
    return queries.get_export_for_download(company_id, export_id, file_index)


def get_export_download_files(company_id: str, export_id: str) -> list[dict[str, str]]:
    """Retourne les URLs signées de tous les fichiers d'un export."""
    return queries.get_export_download_files(company_id, export_id)


def generate_export(
    company_id: str,
    user_id: str,
    request: ExportGenerateRequest,
) -> Union[ExportGenerateResponse, DSNGenerateResponse]:
    """
    Génère un export et enregistre l'historique.
    Comportement identique à l'ancien router POST /generate.
    """
    company_id = request.company_id or company_id
    if not domain_rules.is_supported_export_type_for_generate(request.export_type):
        raise ValueError(f"Type d'export '{request.export_type}' non implémenté")
    if request.format == "pdf" and request.export_type not in TYPES_EN_PDF:
        raise ValueError("Cet export ne sort pas en PDF : choisissez CSV ou Excel.")
    _assert_can_generate(company_id, request)
    user_name = get_user_display_name(user_id)

    if request.export_type == "journal_paie":
        return _generate_journal_paie(company_id, user_id, user_name, request)
    elif request.export_type in [
        "od_salaires",
        "od_charges_sociales",
        "od_pas",
        "od_globale",
    ]:
        return _generate_od(company_id, user_id, user_name, request)
    elif request.export_type in [
        "export_cabinet_generique",
        "export_cabinet_quadra",
        "export_cabinet_sage",
    ]:
        return _generate_cabinet(company_id, user_id, user_name, request)
    elif request.export_type == "dsn_mensuelle":
        return _generate_dsn(company_id, user_id, user_name, request)
    elif request.export_type == "virement_salaires":
        return _generate_virement_salaires(company_id, user_id, user_name, request)
    elif request.export_type == "virement_acomptes":
        return _generate_virement_acomptes(company_id, user_id, user_name, request)
    elif request.export_type == "charges_sociales":
        return _generate_charges_sociales(company_id, user_id, user_name, request)
    elif request.export_type == "notes_frais":
        return _generate_notes_frais(company_id, user_id, user_name, request)
    elif request.export_type == "acomptes":
        return _generate_acomptes(company_id, user_id, user_name, request)
    elif request.export_type == "saisies":
        return _generate_saisies(company_id, user_id, user_name, request)
    elif request.export_type == "fec":
        return _generate_fec(company_id, user_id, user_name, request)
    elif request.export_type == "prets_employeur":
        return _generate_prets_employeur(company_id, user_id, user_name, request)
    elif request.export_type == "paiement_organismes":
        return _generate_paiement_organismes(company_id, user_id, user_name, request)
    elif request.export_type == "attestations_annexes":
        return _generate_attestations(company_id, user_id, user_name, request)
    elif request.export_type == "conges_absences":
        return _generate_conges_absences(company_id, user_id, user_name, request)
    elif request.export_type == "provision_cp":
        return _generate_provision_cp(company_id, user_id, user_name, request)
    elif request.export_type == "recapitulatif_montants":
        return _generate_recapitulatif_montants(company_id, user_id, user_name, request)
    else:
        raise ValueError(f"Type d'export '{request.export_type}' non implémenté")


def _content_type(extension: str) -> str:
    if extension == "pdf":
        return "application/pdf"
    if extension == "xlsx":
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if extension == "xml":
        return "application/xml"
    if extension == "txt":
        return "text/plain"
    return "text/csv"


def _generate_journal_paie(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    file_content = providers.generate_journal_paie_export(
        company_id, request.period, request.employee_ids, request.format
    )
    period_formatted = request.period.replace("-", "_")
    extension = request.format
    filename = _horodater(f"journal_paie_{period_formatted}.{extension}")
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(extension)
    )
    signed_url = create_signed_url(final_storage_path, 3600)

    _, totals = providers.get_journal_paie_data(
        company_id, request.period, request.employee_ids
    )
    parameters = {"employee_ids": request.employee_ids, "filters": request.filters}
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "employees_count": totals.get("employees_count", 0),
            "totals": totals,
            "anomalies": [],
            "warnings": [],
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)

    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(file_content),
                format=request.format,
            )
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=totals.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[],
            warnings=[],
            parameters=parameters,
        ),
        download_urls={filename: signed_url},
    )


def _generate_charges_sociales(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    caisses = request.filters.get("caisses") if request.filters else None
    include_consolidated = (
        request.filters.get("include_consolidated", True) if request.filters else True
    )
    preview = providers.preview_charges_sociales(
        company_id,
        request.period,
        request.employee_ids,
        caisses,
        include_consolidated,
    )
    if not preview["can_generate"]:
        raise ValueError("Impossible de générer l'export. Vérifiez les anomalies bloquantes.")

    modele_tableau = (request.filters or {}).get("modele_tableau") or "quadra"
    file_content = providers.generate_charges_sociales_export(
        company_id,
        request.period,
        request.employee_ids,
        request.format,
        caisses,
        include_consolidated,
        modele_tableau=modele_tableau,
    )
    period_formatted = request.period.replace("-", "_")
    extension = request.format
    filename = _horodater(f"charges_sociales_{period_formatted}.{extension}")
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(extension)
    )
    signed_url = create_signed_url(final_storage_path, 3600)

    parameters = {
        "employee_ids": request.employee_ids,
        "filters": request.filters,
        "caisses": caisses,
        "include_consolidated": include_consolidated,
        "modele_tableau": modele_tableau,
    }
    totals = preview["totals"]
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "employees_count": totals.get("employees_count", 0),
            "totals": totals,
            "anomalies": preview.get("anomalies", []),
            "warnings": preview.get("warnings", []),
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)

    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(file_content),
                format=request.format,
            )
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=totals.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[ExportAnomaly(**a) for a in preview.get("anomalies", [])],
            warnings=preview.get("warnings", []),
            parameters=parameters,
        ),
        download_urls={filename: signed_url},
    )


def _generate_notes_frais(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    cabinet_format = (
        request.filters.get("cabinet_format", "generique") if request.filters else "generique"
    )
    expense_types = request.filters.get("expense_types") if request.filters else None

    preview = providers.preview_notes_frais(
        company_id,
        request.period,
        request.employee_ids,
        expense_types,
    )
    if not preview["can_generate"]:
        raise ValueError("Impossible de générer l'export. Vérifiez les anomalies bloquantes.")

    file_content = providers.generate_notes_frais_export(
        company_id,
        request.period,
        request.employee_ids,
        request.format,
        cabinet_format,
        expense_types,
    )
    period_formatted = request.period.replace("-", "_")
    extension = request.format
    filename = _horodater(f"notes_frais_{cabinet_format}_{period_formatted}.{extension}")
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(extension)
    )
    signed_url = create_signed_url(final_storage_path, 3600)

    parameters = {
        "employee_ids": request.employee_ids,
        "filters": request.filters,
        "cabinet_format": cabinet_format,
        "expense_types": expense_types,
    }
    totals = preview["totals"]
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "employees_count": preview.get("employees_count", 0),
            "totals": totals,
            "anomalies": preview.get("anomalies", []),
            "warnings": preview.get("warnings", []),
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)

    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(file_content),
                format=request.format,
            )
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=preview.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[ExportAnomaly(**a) for a in preview.get("anomalies", [])],
            warnings=preview.get("warnings", []),
            parameters=parameters,
        ),
        download_urls={filename: signed_url},
    )


def _generate_conges_absences(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    absence_types = (
        request.filters.get("absence_types") if request.filters else None
    )
    preview = providers.preview_conges_absences(
        company_id,
        request.period,
        request.employee_ids,
        absence_types,
    )
    if not preview["can_generate"]:
        raise ValueError("Impossible de générer l'export. Vérifiez les anomalies bloquantes.")

    file_content = providers.generate_conges_absences_export(
        company_id,
        request.period,
        request.employee_ids,
        request.format,
        absence_types,
    )
    period_formatted = request.period.replace("-", "_")
    extension = request.format
    filename = _horodater(f"conges_absences_{period_formatted}.{extension}")
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(extension)
    )
    signed_url = create_signed_url(final_storage_path, 3600)

    parameters = {
        "employee_ids": request.employee_ids,
        "filters": request.filters,
        "absence_types": absence_types,
    }
    totals = preview["totals"]
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "employees_count": preview.get("employees_count", 0),
            "totals": totals,
            "anomalies": preview.get("anomalies", []),
            "warnings": preview.get("warnings", []),
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)

    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(file_content),
                format=request.format,
            )
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=preview.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[ExportAnomaly(**a) for a in preview.get("anomalies", [])],
            warnings=preview.get("warnings", []),
            parameters=parameters,
        ),
        download_urls={filename: signed_url},
    )


def _generate_provision_cp(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    preview = providers.preview_provision_cp(
        company_id,
        request.period,
        request.employee_ids,
    )
    if not preview["can_generate"]:
        raise ValueError("Impossible de générer l'export. Vérifiez les anomalies bloquantes.")

    file_content = providers.generate_provision_cp_export(
        company_id,
        request.period,
        request.employee_ids,
        request.format,
    )
    period_formatted = request.period.replace("-", "_")
    extension = request.format
    filename = _horodater(f"provision_cp_{period_formatted}.{extension}")
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(extension)
    )
    signed_url = create_signed_url(final_storage_path, 3600)

    parameters = {
        "employee_ids": request.employee_ids,
        "filters": request.filters,
    }
    totals = preview["totals"]
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "employees_count": preview.get("employees_count", 0),
            "totals": totals,
            "anomalies": preview.get("anomalies", []),
            "warnings": preview.get("warnings", []),
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)

    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(file_content),
                format=request.format,
            )
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=preview.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[ExportAnomaly(**a) for a in preview.get("anomalies", [])],
            warnings=preview.get("warnings", []),
            parameters=parameters,
        ),
        download_urls={filename: signed_url},
    )


def _generate_recapitulatif_montants(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    preview = providers.preview_recapitulatif_montants(
        company_id,
        request.period,
        request.employee_ids,
        request.excluded_employee_ids,
        request.execution_date,
        request.payment_label,
    )
    if not preview["can_generate"]:
        raise ValueError("Impossible de générer l'export. Vérifiez les anomalies bloquantes.")

    file_content = providers.generate_recapitulatif_montants_export(
        company_id,
        request.period,
        request.employee_ids,
        request.excluded_employee_ids,
        request.execution_date,
        request.payment_label,
        request.format,
    )
    period_formatted = request.period.replace("-", "_")
    extension = request.format
    filename = _horodater(f"recapitulatif_montants_{period_formatted}.{extension}")
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(extension)
    )
    signed_url = create_signed_url(final_storage_path, 3600)

    parameters = {
        "employee_ids": request.employee_ids,
        "excluded_employee_ids": request.excluded_employee_ids,
        "execution_date": request.execution_date,
        "payment_label": request.payment_label,
        "filters": request.filters,
    }
    totals = preview["totals"]
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "employees_count": preview.get("employees_count", 0),
            "totals": totals,
            "anomalies": preview.get("anomalies", []),
            "warnings": preview.get("warnings", []),
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)

    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(file_content),
                format=request.format,
            )
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=preview.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[ExportAnomaly(**a) for a in preview.get("anomalies", [])],
            warnings=preview.get("warnings", []),
            parameters=parameters,
        ),
        download_urls={filename: signed_url},
    )


def _generate_acomptes(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    preview = providers.preview_acomptes(company_id, request.period)
    if not preview["can_generate"]:
        raise ValueError("Impossible de générer l'export. Vérifiez les anomalies bloquantes.")

    list_content = providers.generate_acomptes_export(
        company_id, request.period, request.format
    )
    ecritures_content = providers.generate_acomptes_ecritures_export(
        company_id, request.period, request.format
    )

    period_formatted = request.period.replace("-", "_")
    extension = request.format
    instant = int(time.time())
    list_filename = _horodater(f"acomptes_liste_{period_formatted}.{extension}", instant)
    ecritures_filename = _horodater(
        f"acomptes_ecritures_{period_formatted}.{extension}", instant
    )
    list_storage_path = f"exports/{company_id}/{request.export_type}/{list_filename}"
    ecritures_storage_path = (
        f"exports/{company_id}/{request.export_type}/{ecritures_filename}"
    )

    final_list_path = upload_export_file(
        BUCKET, list_storage_path, list_content, _content_type(extension)
    )
    final_ecritures_path = upload_export_file(
        BUCKET, ecritures_storage_path, ecritures_content, _content_type(extension)
    )
    list_signed_url = create_signed_url(final_list_path, 3600)
    ecritures_signed_url = create_signed_url(final_ecritures_path, 3600)

    parameters = {
        "employee_ids": request.employee_ids,
        "filters": request.filters,
    }
    totals = preview["totals"]
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_list_path, final_ecritures_path],
        "report": {
            "employees_count": preview.get("employees_count", 0),
            "totals": totals,
            "anomalies": preview.get("anomalies", []),
            "warnings": preview.get("warnings", []),
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)

    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=list_filename,
                path=final_list_path,
                size=len(list_content),
                format=request.format,
            ),
            ExportFileInfo(
                filename=ecritures_filename,
                path=final_ecritures_path,
                size=len(ecritures_content),
                format=request.format,
            ),
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=preview.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[ExportAnomaly(**a) for a in preview.get("anomalies", [])],
            warnings=preview.get("warnings", []),
            parameters=parameters,
        ),
        download_urls={
            list_filename: list_signed_url,
            ecritures_filename: ecritures_signed_url,
        },
    )


def _generate_saisies(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    preview = providers.preview_saisies(company_id, request.period)
    if not preview["can_generate"]:
        raise ValueError("Impossible de générer l'export. Vérifiez les anomalies bloquantes.")

    list_content = providers.generate_saisies_export(
        company_id, request.period, request.format
    )
    ecritures_content = providers.generate_saisies_ecritures_export(
        company_id, request.period, request.format
    )

    period_formatted = request.period.replace("-", "_")
    extension = request.format
    instant = int(time.time())
    list_filename = _horodater(f"saisies_liste_{period_formatted}.{extension}", instant)
    ecritures_filename = _horodater(
        f"saisies_ecritures_{period_formatted}.{extension}", instant
    )
    list_storage_path = f"exports/{company_id}/{request.export_type}/{list_filename}"
    ecritures_storage_path = (
        f"exports/{company_id}/{request.export_type}/{ecritures_filename}"
    )

    final_list_path = upload_export_file(
        BUCKET, list_storage_path, list_content, _content_type(extension)
    )
    final_ecritures_path = upload_export_file(
        BUCKET, ecritures_storage_path, ecritures_content, _content_type(extension)
    )
    list_signed_url = create_signed_url(final_list_path, 3600)
    ecritures_signed_url = create_signed_url(final_ecritures_path, 3600)

    parameters = {
        "employee_ids": request.employee_ids,
        "filters": request.filters,
    }
    totals = preview["totals"]
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_list_path, final_ecritures_path],
        "report": {
            "employees_count": preview.get("employees_count", 0),
            "totals": totals,
            "anomalies": preview.get("anomalies", []),
            "warnings": preview.get("warnings", []),
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)

    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=list_filename,
                path=final_list_path,
                size=len(list_content),
                format=request.format,
            ),
            ExportFileInfo(
                filename=ecritures_filename,
                path=final_ecritures_path,
                size=len(ecritures_content),
                format=request.format,
            ),
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=preview.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[ExportAnomaly(**a) for a in preview.get("anomalies", [])],
            warnings=preview.get("warnings", []),
            parameters=parameters,
        ),
        download_urls={
            list_filename: list_signed_url,
            ecritures_filename: ecritures_signed_url,
        },
    )


def _generate_od(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    date_ecriture = request.filters.get("date_ecriture") if request.filters else None
    regroupement = (
        request.filters.get("regroupement", "global") if request.filters else "global"
    )
    if request.export_type == "od_salaires":
        ecritures, od_totals, mappings = providers.generate_od_salaires(
            company_id, request.period, request.employee_ids, date_ecriture, regroupement
        )
    elif request.export_type == "od_charges_sociales":
        ecritures, od_totals, mappings = providers.generate_od_charges_sociales(
            company_id, request.period, request.employee_ids, date_ecriture, regroupement
        )
    elif request.export_type == "od_pas":
        ecritures, od_totals, mappings = providers.generate_od_pas(
            company_id, request.period, request.employee_ids, date_ecriture, regroupement
        )
    elif request.export_type == "od_globale":
        ecritures, od_totals, mappings = providers.generate_od_globale(
            company_id, request.period, request.employee_ids, date_ecriture, regroupement
        )
    else:
        ecritures, od_totals, mappings = providers.generate_od_salaires(
            company_id, request.period, request.employee_ids, date_ecriture, regroupement
        )

    file_content = providers.generate_od_export_file(
        ecritures, request.export_type, request.period, request.format, company_id=company_id
    )
    period_formatted = request.period.replace("-", "_")
    type_label = {
        "od_salaires": "od_salaires",
        "od_charges_sociales": "od_charges",
        "od_pas": "od_pas",
        "od_globale": "od_globale",
    }.get(request.export_type, "od")
    filename = _horodater(f"{type_label}_{period_formatted}.{request.format}")
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(request.format)
    )
    signed_url = create_signed_url(final_storage_path, 3600)

    parameters = {
        "employee_ids": request.employee_ids,
        "filters": request.filters,
        "date_ecriture": date_ecriture,
    }
    anomalies_list: List[Dict[str, Any]] = []
    warnings_list: List[str] = []
    if not od_totals["equilibre"]:
        anomalies_list.append(
            {
                "type": "error",
                "message": f"OD non équilibrée: écart de {od_totals['ecart']:.2f}€",
                "severity": "blocking",
            }
        )
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "nombre_lignes": len(ecritures),
            "total_debit": od_totals["total_debit"],
            "total_credit": od_totals["total_credit"],
            "equilibre": od_totals["equilibre"],
            "ecart": od_totals["ecart"],
            "anomalies": anomalies_list,
            "warnings": warnings_list,
            "mapping_utilise": mappings,
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)
    nombre_salaries = int(od_totals.get("employees_count") or 0)
    totals_export = ExportTotals(
        employees_count=nombre_salaries, total_amount=od_totals["total_debit"]
    )

    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(file_content),
                format=request.format,
            )
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=nombre_salaries,
            totals=totals_export,
            anomalies=[ExportAnomaly(**a) for a in anomalies_list],
            warnings=warnings_list,
            parameters=parameters,
        ),
        download_urls={filename: signed_url},
    )


def _generate_cabinet(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    if request.export_type == "export_cabinet_generique":
        file_content = providers.generate_cabinet_generic_export(
            company_id, request.period, request.employee_ids, request.format
        )
    elif request.export_type == "export_cabinet_quadra":
        file_content = providers.generate_cabinet_quadra_export(
            company_id, request.period, request.employee_ids, request.format
        )
    else:
        file_content = providers.generate_cabinet_sage_export(
            company_id, request.period, request.employee_ids, request.format
        )
    filename, extension = nom_fichier_cabinet(
        request.export_type, request.period, request.format
    )
    filename = _horodater(filename)
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(extension)
    )
    signed_url = create_signed_url(final_storage_path, 3600)

    _, totals = providers.get_payslip_data_for_od(
        company_id, request.period, request.employee_ids
    )
    parameters = {"employee_ids": request.employee_ids, "filters": request.filters}
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "employees_count": totals.get("employees_count", 0),
            "totals": totals,
            "anomalies": [],
            "warnings": [],
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)

    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(file_content),
                format=extension,
            )
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=totals.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[],
            warnings=[],
            parameters=parameters,
        ),
        download_urls={filename: signed_url},
    )


def _generate_dsn(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> DSNGenerateResponse:
    dsn_type = (
        request.filters.get("dsn_type", "dsn_mensuelle_normale")
        if request.filters
        else "dsn_mensuelle_normale"
    )
    establishment_id = (
        request.filters.get("establishment_id") if request.filters else None
    )
    # Fichier d'essai : il passe le verrou du dépôt réel, ne compte pas comme
    # la DSN du mois et ne crée pas de suivi de dépôt. Une société de test ne
    # produit que des fichiers d'essai, quel que soit le choix de l'appelant.
    company_data = providers.get_company_data(company_id)
    essai = essai_impose(
        company_data, bool(request.filters.get("essai")) if request.filters else False
    )
    # Annule et remplace : seulement si l'appel désigne la DSN à remplacer (R-174).
    a_remplacer = request.filters.get("annule_remplace") if request.filters else None
    remplace = lire_numero_ordre(a_remplacer) if a_remplacer is not None else None
    preview_data = providers.preview_dsn(
        company_id,
        request.period,
        dsn_type,
        request.employee_ids,
        establishment_id,
        essai=essai,
    )
    accept_warnings = bool(
        request.filters.get("accept_warnings", False) if request.filters else False
    )
    domain_rules.validate_dsn_can_generate(preview_data, accept_warnings)

    dsn_xml_content = providers.generate_dsn_xml(
        company_id,
        request.period,
        dsn_type,
        request.employee_ids,
        establishment_id,
        essai=essai,
        remplace=remplace,
    )
    if isinstance(dsn_xml_content, str):
        dsn_xml_content = dsn_xml_content.encode("utf-8")

    period_formatted = request.period.replace("-", "_")
    genre = "annule_remplace" if remplace else "mensuelle"
    prefixe = f"dsn_essai_{genre}" if essai else f"dsn_{genre}"
    filename = _horodater(f"{prefixe}_{period_formatted}.dsn")
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, dsn_xml_content, "text/plain; charset=iso-8859-15"
    )
    signed_url = create_signed_url(final_storage_path, 3600)

    _, totals = providers.get_dsn_employees_data(
        company_id, request.period, request.employee_ids
    )
    parameters = {
        "employee_ids": request.employee_ids,
        "filters": request.filters,
        "dsn_type": dsn_type,
        "establishment_id": establishment_id,
        "essai": essai,
    }
    dsn_report = DSNReport(
        period=request.period,
        dsn_type=parameters["dsn_type"],
        establishment_siret=company_data.get("siret"),
        nombre_salaries=totals["nombre_salaries"],
        totaux_financiers={
            "masse_salariale_brute": totals["masse_salariale_brute"],
            "total_charges": totals["total_charges"],
            "total_net_imposable": totals["total_net_imposable"],
            "total_pas": totals["total_pas"],
        },
        controles=[ExportAnomaly(**a) for a in preview_data["anomalies"]],
        avertissements_acceptes=preview_data["warnings"]
        if request.filters.get("accept_warnings", False)
        else [],
        utilisateur_generateur=user_name,
        date_generation=datetime.now(),
        version_norme_dsn=norme_de_la_periode(request.period),
    )
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "nombre_salaries": totals["nombre_salaries"],
            "totaux_financiers": dsn_report.totaux_financiers,
            "controles": [
                (a.model_dump() if hasattr(a, "model_dump") else a.dict())
                for a in dsn_report.controles
            ],
            "avertissements_acceptes": dsn_report.avertissements_acceptes,
            "version_norme_dsn": dsn_report.version_norme_dsn,
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)

    # Suivi de télétransmission Net-entreprises. Tolérant aux pannes : en cas
    # d'erreur ou d'API non branchée, on retombe sur le mode manuel sans casser
    # la génération de la DSN.
    if essai:
        transmission = {
            "transmission_id": None,
            "status": "manual",
            "mode": "manual",
            "message": (
                ("Société de test : fichier d'essai. " if est_societe_de_test(company_data) else "Fichier d'essai : ")
                + "déposez-le en mode test sur net-entreprises.fr. Il ne vaut pas déclaration."
            ),
        }
    else:
        transmission = _record_dsn_transmission(
            company_id, export_id, request.period, dsn_type, dsn_xml_content, user_id
        )

    return DSNGenerateResponse(
        export_id=export_id,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(dsn_xml_content),
                format="dsn",
            )
        ],
        report=dsn_report,
        download_urls={filename: signed_url},
        message_teletransmission=transmission["message"],
        transmission_id=transmission["transmission_id"],
        transmission_status=transmission["status"],
        transmission_mode=transmission["mode"],
    )


def _record_dsn_transmission(
    company_id: str,
    export_id: str,
    period: str,
    dsn_type: str,
    xml_content: bytes,
    user_id: str,
) -> Dict[str, Any]:
    """Crée le suivi de transmission DSN (mode manuel par défaut).

    N'interrompt jamais la génération : tout échec retombe sur le message manuel.
    """
    default = {
        "transmission_id": None,
        "status": "manual",
        "mode": "manual",
        "message": "Ce fichier doit être télétransmis manuellement sur net-entreprises.fr",
    }
    try:
        from app.modules.net_entreprises.application import service as ne_service

        return ne_service.record_and_transmit_dsn(
            company_id=company_id,
            export_id=export_id or None,
            period=period,
            dsn_type=dsn_type,
            xml_content=xml_content,
            user_id=user_id,
        )
    except Exception:
        return default


def _generate_fec(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    preview = providers.preview_fec(company_id, request.period, request.employee_ids)
    if not preview["can_generate"]:
        raise ValueError("Impossible de générer le FEC. Vérifiez les anomalies bloquantes.")

    file_content = providers.generate_fec_export(
        company_id, request.period, request.employee_ids
    )
    period_formatted = request.period.replace("-", "_")
    filename = _horodater(f"fec_{period_formatted}.txt")
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, "text/plain; charset=utf-8"
    )
    signed_url = create_signed_url(final_storage_path, 3600)
    parameters = {"employee_ids": request.employee_ids, "filters": request.filters}
    totals = preview["totals"]
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "employees_count": totals.get("employees_count", 0),
            "totals": totals,
            "anomalies": preview.get("anomalies", []),
            "warnings": preview.get("warnings", []),
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)
    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(file_content),
                format="csv",
            )
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=totals.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[ExportAnomaly(**a) for a in preview.get("anomalies", [])],
            warnings=preview.get("warnings", []),
            parameters=parameters,
        ),
        download_urls={filename: signed_url},
    )


def _generate_prets_employeur(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    preview = providers.preview_prets_employeur(company_id, request.period)
    file_content = providers.generate_prets_employeur_export(
        company_id, request.period, request.format
    )
    period_formatted = request.period.replace("-", "_")
    filename = _horodater(f"prets_employeur_{period_formatted}.{request.format}")
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(request.format)
    )
    signed_url = create_signed_url(final_storage_path, 3600)
    parameters = {"filters": request.filters}
    totals = preview["totals"]
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "employees_count": preview.get("employees_count", 0),
            "totals": totals,
            "anomalies": preview.get("anomalies", []),
            "warnings": preview.get("warnings", []),
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)
    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(file_content),
                format=request.format,
            )
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=preview.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[ExportAnomaly(**a) for a in preview.get("anomalies", [])],
            warnings=preview.get("warnings", []),
            parameters=parameters,
        ),
        download_urls={filename: signed_url},
    )


def _generate_paiement_organismes(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    preview = providers.preview_paiement_organismes(
        company_id, request.period, request.employee_ids
    )
    file_content = providers.generate_paiement_organismes_export(
        company_id, request.period, request.employee_ids, request.format
    )
    period_formatted = request.period.replace("-", "_")
    filename = _horodater(f"paiement_organismes_{period_formatted}.{request.format}")
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(request.format)
    )
    signed_url = create_signed_url(final_storage_path, 3600)
    parameters = {"employee_ids": request.employee_ids, "filters": request.filters}
    totals = preview["totals"]
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "employees_count": preview.get("employees_count", 0),
            "totals": totals,
            "anomalies": preview.get("anomalies", []),
            "warnings": preview.get("warnings", []),
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)
    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(file_content),
                format=request.format,
            )
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=preview.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[ExportAnomaly(**a) for a in preview.get("anomalies", [])],
            warnings=preview.get("warnings", []),
            parameters=parameters,
        ),
        download_urls={filename: signed_url},
    )


def _generate_attestations(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    preview = providers.preview_attestations(
        company_id, request.period, request.employee_ids
    )
    file_content = providers.generate_attestations_export(
        company_id, request.period, request.employee_ids, request.format
    )
    period_formatted = request.period.replace("-", "_")
    filename = _horodater(f"recapitulatif_salaires_{period_formatted}.{request.format}")
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(request.format)
    )
    signed_url = create_signed_url(final_storage_path, 3600)
    parameters = {"employee_ids": request.employee_ids, "filters": request.filters}
    totals = preview["totals"]
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path],
        "report": {
            "employees_count": preview.get("employees_count", 0),
            "totals": totals,
            "anomalies": preview.get("anomalies", []),
            "warnings": preview.get("warnings", []),
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)
    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=[
            ExportFileInfo(
                filename=filename,
                path=final_storage_path,
                size=len(file_content),
                format=request.format,
            )
        ],
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=preview.get("employees_count", 0),
            totals=ExportTotals(**totals),
            anomalies=[ExportAnomaly(**a) for a in preview.get("anomalies", [])],
            warnings=preview.get("warnings", []),
            parameters=parameters,
        ),
        download_urls={filename: signed_url},
    )


def _generate_virement_salaires(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    bank_format = (
        request.filters.get("bank_format", "sepa") if request.filters else "sepa"
    )
    instant = int(time.time())
    file_content = providers.generate_paiement_salaires_export(
        company_id,
        request.period,
        request.employee_ids,
        request.excluded_employee_ids,
        request.execution_date,
        request.payment_label,
        request.format,
    )
    if bank_format == "csv":
        bank_file_content = providers.generate_bank_file(
            company_id,
            request.period,
            request.employee_ids,
            request.excluded_employee_ids,
            request.execution_date,
            request.payment_label,
        )
        bank_filename = _horodater(
            f"virement_salaires_bancaire_{request.period.replace('-', '_')}.csv", instant
        )
        bank_content_type = "text/csv"
    else:
        bank_file_content = providers.generate_sepa_bank_file(
            company_id,
            request.period,
            request.employee_ids,
            request.excluded_employee_ids,
            request.execution_date,
            request.payment_label,
        )
        bank_filename = _horodater(
            f"virement_salaires_sepa_{request.period.replace('-', '_')}.xml", instant
        )
        bank_content_type = "application/xml"
    period_formatted = request.period.replace("-", "_")
    filename = _horodater(f"virement_salaires_{period_formatted}.{request.format}", instant)
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    bank_storage_path = f"exports/{company_id}/{request.export_type}/{bank_filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(request.format)
    )
    final_bank_storage_path = upload_export_file(
        BUCKET, bank_storage_path, bank_file_content, bank_content_type
    )
    signed_url = create_signed_url(final_storage_path, 3600)
    bank_signed_url = create_signed_url(final_bank_storage_path, 3600)

    _, totals, anomalies, warnings = providers.get_paiement_salaires_data(
        company_id,
        request.period,
        request.employee_ids,
        request.excluded_employee_ids,
        request.execution_date,
        request.payment_label,
    )
    parameters = {
        "employee_ids": request.employee_ids,
        "excluded_employee_ids": request.excluded_employee_ids,
        "execution_date": request.execution_date,
        "payment_label": request.payment_label,
        "filters": request.filters,
    }
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path, final_bank_storage_path],
        "report": {
            "employees_count": totals.get(
                "employees_count", totals.get("virements_count", 0)
            ),
            "totals": totals,
            "anomalies": [a for a in anomalies],
            "warnings": warnings,
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)
    files_list = [
        ExportFileInfo(
            filename=filename,
            path=final_storage_path,
            size=len(file_content),
            format=request.format,
        ),
        ExportFileInfo(
            filename=bank_filename,
            path=final_bank_storage_path,
            size=len(bank_file_content),
            format="csv",
        ),
    ]
    download_urls = {filename: signed_url, bank_filename: bank_signed_url}
    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=files_list,
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=totals.get(
                "employees_count", totals.get("virements_count", 0)
            ),
            totals=ExportTotals(
                employees_count=totals.get(
                    "employees_count", totals.get("virements_count", 0)
                ),
                total_amount=totals.get("total_amount"),
            ),
            anomalies=[ExportAnomaly(**a) for a in anomalies],
            warnings=warnings,
            parameters=parameters,
        ),
        download_urls=download_urls,
    )


def _generate_virement_acomptes(
    company_id: str,
    user_id: str,
    user_name: str,
    request: ExportGenerateRequest,
) -> ExportGenerateResponse:
    """
    Remise bancaire des acomptes — campagne distincte de celle des salaires.

    Ne modifie aucun statut d'acompte et ne crée aucun versement : c'est un
    document à transmettre à la banque, pas une confirmation de paiement.
    """
    filters = request.filters or {}
    bank_format = filters.get("bank_format", "sepa")

    file_content = providers.generate_virement_acomptes_export(
        company_id,
        request.period,
        request.employee_ids,
        request.excluded_employee_ids,
        request.execution_date,
        request.payment_label,
        filters,
        request.format,
    )
    period_formatted = request.period.replace("-", "_")
    instant = int(time.time())

    if bank_format == "csv":
        bank_file_content = providers.generate_virement_acomptes_bank_file(
            company_id,
            request.period,
            request.employee_ids,
            request.excluded_employee_ids,
            request.execution_date,
            request.payment_label,
            filters,
        )
        bank_filename = _horodater(f"virement_acomptes_bancaire_{period_formatted}.csv", instant)
        bank_content_type = "text/csv"
        bank_extension = "csv"
    else:
        bank_file_content = providers.generate_virement_acomptes_sepa(
            company_id,
            request.period,
            request.employee_ids,
            request.excluded_employee_ids,
            request.execution_date,
            request.payment_label,
            filters,
        )
        bank_filename = _horodater(f"virement_acomptes_sepa_{period_formatted}.xml", instant)
        bank_content_type = "application/xml"
        bank_extension = "xml"

    filename = _horodater(f"virement_acomptes_{period_formatted}.{request.format}", instant)
    storage_path = f"exports/{company_id}/{request.export_type}/{filename}"
    bank_storage_path = f"exports/{company_id}/{request.export_type}/{bank_filename}"
    final_storage_path = upload_export_file(
        BUCKET, storage_path, file_content, _content_type(request.format)
    )
    final_bank_storage_path = upload_export_file(
        BUCKET, bank_storage_path, bank_file_content, bank_content_type
    )
    signed_url = create_signed_url(final_storage_path, 3600)
    bank_signed_url = create_signed_url(final_bank_storage_path, 3600)

    _, totals, anomalies, warnings = providers.get_virement_acomptes_data(
        company_id,
        request.period,
        request.employee_ids,
        request.excluded_employee_ids,
        request.execution_date,
        request.payment_label,
        filters,
    )
    parameters = {
        "employee_ids": request.employee_ids,
        "excluded_employee_ids": request.excluded_employee_ids,
        "execution_date": request.execution_date,
        "payment_label": request.payment_label,
        "filters": filters,
    }
    export_record: ExportRecordForInsert = {
        "company_id": company_id,
        "export_type": request.export_type,
        "period": request.period,
        "parameters": parameters,
        "file_paths": [final_storage_path, final_bank_storage_path],
        "report": {
            "employees_count": totals.get("employees_count", 0),
            "totals": totals,
            "anomalies": anomalies,
            "warnings": warnings,
        },
        "status": "generated",
        "generated_by": user_id,
    }
    export_id = commands.record_export_history(export_record)
    files_list = [
        ExportFileInfo(
            filename=filename,
            path=final_storage_path,
            size=len(file_content),
            format=request.format,
        ),
        ExportFileInfo(
            filename=bank_filename,
            path=final_bank_storage_path,
            size=len(bank_file_content),
            format=bank_extension,
        ),
    ]
    return ExportGenerateResponse(
        export_id=export_id,
        export_type=request.export_type,
        period=request.period,
        status="generated",
        files=files_list,
        report=ExportReport(
            export_type=request.export_type,
            period=request.period,
            generated_at=datetime.now(),
            generated_by=user_name,
            employees_count=totals.get("employees_count", 0),
            totals=ExportTotals(
                employees_count=totals.get("employees_count", 0),
                total_amount=totals.get("total_amount"),
            ),
            anomalies=[ExportAnomaly(**a) for a in anomalies],
            warnings=warnings,
            parameters=parameters,
        ),
        download_urls={filename: signed_url, bank_filename: bank_signed_url},
    )


def generate_fiche_individuelle(
    company_id: str,
    employee_id: str,
    debut: Optional[str] = None,
    fin: Optional[str] = None,
    *,
    mode: str = "simple",
    format: str = "xlsx",
    brouillons: bool = True,
) -> tuple:
    """Fiche individuelle d'un salarié, Excel ou PDF, simple ou détaillée :
    (contenu, nom du fichier)."""
    from app.modules.exports.infrastructure.export_fiche_individuelle import (
        generer_fiche_individuelle,
    )

    return generer_fiche_individuelle(
        company_id, employee_id, debut, fin, mode=mode, format=format, brouillons=brouillons
    )


def generate_etat_recapitulatif(
    company_id: str,
    period: str,
    *,
    format: str = "xlsx",
    brouillons: bool = True,
) -> tuple:
    """État récapitulatif du mois (heures, salaire de base, primes, brut,
    cotisations, net, impôt, par salarié), Excel ou PDF : (contenu, nom)."""
    from app.modules.exports.infrastructure.export_etat_recapitulatif import (
        generer_etat_recapitulatif,
    )

    return generer_etat_recapitulatif(company_id, period, format=format, brouillons=brouillons)
