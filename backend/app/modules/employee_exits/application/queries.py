"""
Requêtes (cas d'usage lecture) du module employee_exits.

Délèguent à domain + infrastructure. Comportement identique au router legacy.
"""
from app.core.logging import get_logger, log_app_debug

logger = get_logger("modules.employee_exits.application.queries")

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from app.core.database import supabase

from app.modules.employee_exits.application.dto import EmployeeExitApplicationError
from app.modules.employee_exits.application.service import (
    enrich_exit_with_documents_and_checklist,
)
from app.modules.employee_exits.infrastructure.mappers import (
    build_document_data_from_exit,
)
from app.modules.payroll.documents.attestation_employeur_salary_history import (
    get_salary_history,
)
from app.modules.employee_exits.infrastructure.providers import (
    get_exit_storage_provider,
    get_indemnity_calculator,
)
from app.modules.employee_exits.infrastructure.queries import (
    get_company_by_id,
    get_employee_by_id as infra_get_employee_by_id,
    get_employee_full,
)
from app.modules.employee_exits.infrastructure.repository import (
    EmployeeExitRepository,
    ExitDocumentRepository,
    ExitChecklistRepository,
)
from app.modules.employees.application.queries import employee_has_work_contract
from app.modules.employees.infrastructure.repository import EmployeeRepository
from app.modules.employee_exits.domain.notice_period import compute_notice_period
from app.shared.domain.conge_parental import decaler_l_anciennete
from app.shared.infrastructure.conge_parental import jours_neutralises_du_salarie
from app.shared.seniority_reference import resolve_seniority_reference_date
from app.modules.employee_exits.domain.rules import exit_block_reason
from app.modules.dsn_export.domain.motif_rupture import resume_du_dossier
from app.modules.collective_agreements.application.idcc_resolution import (
    employee_agreement_id_a_la_date,
)
from app.modules.collective_agreements.rules.repository import CCRulesRepository


def get_employee_company_id(employee_id: str, supabase_client: Any = None) -> str:
    """Retourne le company_id d'un employé. Lève EmployeeExitApplicationError(404) si non trouvé."""
    sb = supabase_client or supabase
    employee = infra_get_employee_by_id(employee_id, sb)
    if not employee:
        raise EmployeeExitApplicationError(404, "Employé non trouvé")
    return str(employee["company_id"])


def list_exit_eligible_employees(
    company_id: str,
    supabase_client: Any = None,
) -> List[Dict[str, Any]]:
    """Salariés actifs éligibles à un nouveau départ.

    ``contrat_absent`` signale un salarié sans contrat généré par MARTINE (repris de
    l'ancien logiciel) : information seulement, le départ reste possible.
    """
    _ = supabase_client  # réservé pour tests / injection future
    repo = EmployeeRepository()
    # Toute la société : la règle de départ décide (une fiche incomplète peut partir).
    rows = repo.get_summary_by_company(company_id)
    eligible: List[Dict[str, Any]] = []
    for employee in rows:
        if exit_block_reason(employee) is not None:
            continue
        has_contract = employee_has_work_contract(str(employee["id"]), company_id)
        eligible.append(
            {
                "id": str(employee["id"]),
                "first_name": employee.get("first_name") or "",
                "last_name": employee.get("last_name") or "",
                "nom_usage": employee.get("nom_usage"),
                "job_title": employee.get("job_title"),
                "contrat_absent": not has_contract,
                # Le formulaire propose « Fin de CDD » à la date de fin d'un CDD.
                "contract_type": employee.get("contract_type"),
                "contract_end_date": employee.get("contract_end_date"),
            }
        )
    return eligible


def _parse_iso_date(value: Any) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


def _debut_anciennete_preavis(employee: Dict[str, Any]) -> Optional[date]:
    """L'embauche, ou la date d'ancienneté de la fiche quand elle la précède."""
    embauche = _parse_iso_date(employee.get("hire_date"))
    reprise = _parse_iso_date(resolve_seniority_reference_date(employee))
    if embauche and reprise and reprise < embauche:
        return reprise
    return embauche


def _resolve_employee_collective_agreement(
    employee: Dict[str, Any],
    company_id: str,
    supabase_client: Any,
    a_la_date: Optional[date] = None,
) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Retourne (agreement_id, idcc, name) pour l'employé ou l'entreprise.

    La convention de l'entreprise est celle en vigueur à `a_la_date` (date de
    référence du départ) ; sans date d'effet en base, la première, comme avant."""
    sb = supabase_client
    agreement_id = employee_agreement_id_a_la_date(
        employee, company_id, a_la_date, supabase_client=sb
    )

    if not agreement_id:
        return None, None, None

    try:
        catalog = (
            sb.table("collective_agreements_catalog")
            .select("id, idcc, name")
            .eq("id", agreement_id)
            .maybe_single()
            .execute()
        )
        if catalog and catalog.data:
            row = catalog.data
            return (
                str(row.get("id") or agreement_id),
                str(row["idcc"]) if row.get("idcc") is not None else None,
                str(row.get("name") or "").strip() or None,
            )
    except Exception:
        pass
    return str(agreement_id), None, None


def get_notice_period_preview(
    employee_id: str,
    company_id: str,
    exit_type: str,
    reference_date: date,
    *,
    is_gross_misconduct: bool = False,
    supabase_client: Any = None,
) -> Dict[str, Any]:
    """Prévisualise le préavis applicable pour un collaborateur et un type de départ."""
    sb = supabase_client or supabase
    employee = get_employee_full(employee_id, sb)
    if not employee:
        raise EmployeeExitApplicationError(404, "Employé non trouvé")
    if str(employee.get("company_id")) != str(company_id):
        raise EmployeeExitApplicationError(404, "Employé non trouvé")

    agreement_id, idcc, agreement_name = _resolve_employee_collective_agreement(
        employee, company_id, sb, reference_date
    )
    cc_rules: Optional[Dict[str, Any]] = None
    if agreement_id or idcc:
        rules_repo = CCRulesRepository(sb)
        rules_row = None
        if agreement_id:
            rules_row = rules_repo.get_rules_by_agreement_id(agreement_id)
        if not rules_row and idcc:
            rules_row = rules_repo.get_rules_by_idcc(idcc)
        if rules_row and isinstance(rules_row.get("rules"), dict):
            cc_rules = rules_row["rules"]

    result = compute_notice_period(
        exit_type=exit_type,
        # L1234-1 : l'ancienneté de services, reprise comprise quand la fiche en
        # porte une ; un congé parental à temps plein compte pour moitié (L1225-54).
        hire_date=decaler_l_anciennete(
            _debut_anciennete_preavis(employee),
            jours_neutralises_du_salarie(
                str(employee_id), reference_date, sb, _debut_anciennete_preavis(employee)
            ),
        ),
        reference_date=reference_date,
        statut=employee.get("statut"),
        is_gross_misconduct=is_gross_misconduct,
        collective_agreement_name=agreement_name,
        collective_agreement_idcc=idcc,
        cc_rules=cc_rules,
    )
    return {
        "employee_id": str(employee_id),
        "exit_type": exit_type,
        "reference_date": reference_date.isoformat(),
        "notice_period_days": result.days,
        "source": result.source,
        "label": result.label,
        "detail": result.detail,
        "warnings": list(result.warnings),
        "applicable": result.applicable,
        "collective_agreement_name": result.collective_agreement_name,
        "collective_agreement_idcc": result.collective_agreement_idcc,
        "seniority_months": result.seniority_months,
        "employee_category": result.employee_category,
        "has_collective_agreement": bool(agreement_id or agreement_name or idcc),
    }


def list_employee_exits(
    company_id: str,
    status: Optional[str] = None,
    exit_type: Optional[str] = None,
    employee_id: Optional[str] = None,
    supabase_client: Any = None,
) -> List[Dict[str, Any]]:
    """Liste les sorties enrichies (documents, checklist, completion_rate)."""
    sb = supabase_client or supabase
    exit_repo = EmployeeExitRepository(sb)
    rows = exit_repo.list(
        company_id,
        status=status,
        exit_type=exit_type,
        employee_id=employee_id,
    )
    enriched = []
    for exit_record in rows:
        enrich_exit_with_documents_and_checklist(exit_record, 3600, sb)
        enriched.append(exit_record)
    return enriched


def get_employee_exit(
    exit_id: str,
    company_id: str,
    supabase_client: Any = None,
) -> Dict[str, Any]:
    """Récupère une sortie par id avec documents et checklist."""
    sb = supabase_client or supabase
    exit_repo = EmployeeExitRepository(sb)
    exit_record = exit_repo.get_with_employee(
        exit_id, company_id, "id, first_name, last_name, email, job_title, hire_date"
    )
    if not exit_record:
        raise EmployeeExitApplicationError(404, "Départ non trouvé")
    enrich_exit_with_documents_and_checklist(exit_record, 3600, sb)
    try:
        from app.modules.employee_loans.infrastructure.payroll_queries import (
            get_employee_outstanding_loans,
        )

        employee_id = exit_record.get("employee_id")
        if employee_id:
            exit_record["outstanding_loans"] = get_employee_outstanding_loans(
                str(employee_id)
            )
    except Exception as exc:
        log_app_debug(logger, f"Prêts employeur non chargés pour sortie: {exc}")
    exit_record["bulletin_de_sortie"] = _ce_que_le_bulletin_de_sortie_a_verse(exit_record, sb)
    if exit_record.get("employee_id"):
        exit_record["motif_dsn"] = resume_du_dossier(
            exit_record, get_employee_full(str(exit_record["employee_id"]), sb) or {}
        )
    return exit_record


def _ce_que_le_bulletin_de_sortie_a_verse(
    exit_record: Dict[str, Any], sb: Any
) -> Optional[Dict[str, Any]]:
    """Les sommes du bulletin du mois de sortie, celles que reprennent les documents.

    Le calcul d'indemnités du dossier est une estimation faite à l'ouverture ;
    quand le bulletin existe (calculé ou repris d'un autre logiciel), c'est lui
    qui a été payé, et l'onglet Indemnités doit le dire.
    """
    from app.modules.payroll.solde_de_tout_compte.common.bulletin_de_sortie import (
        bulletin_du_mois_de_sortie,
        indemnite_de_conges_du_bulletin,
        sommes_de_rupture_du_bulletin,
    )

    try:
        bulletin = bulletin_du_mois_de_sortie(exit_record.get("employee_id"), exit_record, sb)
    except Exception as exc:
        log_app_debug(logger, f"Bulletin de sortie non lu: {exc}")
        return None
    if bulletin is None:
        return None
    fin = str(exit_record.get("last_working_day") or "")[:10]
    return {
        "mois": f"{fin[5:7]}/{fin[:4]}" if len(fin) == 10 else "",
        "salaire_brut": bulletin.get("salaire_brut"),
        "net_a_payer": bulletin.get("net_a_payer"),
        "sommes_de_rupture": [
            {"libelle": s["libelle"], "montant": s["montant"]}
            for s in sommes_de_rupture_du_bulletin(bulletin)
        ],
        # Ce que le bulletin a versé d'indemnité de congés : l'onglet le montre
        # à la place de l'estimation faite à l'ouverture du dossier.
        "indemnite_conges": indemnite_de_conges_du_bulletin(bulletin),
        # Et le calcul que le bulletin imprime (dixième contre maintien, par
        # période) : l'onglet montrait celui de l'estimation, d'un autre dixième.
        "calcul_conges": _calcul_des_conges_du_bulletin(bulletin),
    }


def _calcul_des_conges_du_bulletin(bulletin: Dict[str, Any]) -> Optional[str]:
    """La phrase d'indemnité de congés imprimée par le bulletin, ou None.

    Un bulletin repris d'un autre logiciel garde les sections de détail de notre
    recalcul, qui ne font pas foi : sa phrase contredirait le montant repris.
    """
    if bulletin.get("reprise"):
        return None
    fin_contrat = bulletin.get("indemnite_cp_fin_contrat")
    if isinstance(fin_contrat, dict) and fin_contrat.get("mention"):
        return str(fin_contrat["mention"])
    arbitrage = bulletin.get("arbitrage_conges")
    return str(arbitrage) if arbitrage else None


def calculate_exit_indemnities(
    exit_id: str,
    company_id: str,
    supabase_client: Any = None,
) -> Dict[str, Any]:
    """Calcule les indemnités et met à jour l'enregistrement sortie. Retourne le dict indemnités."""
    sb = supabase_client or supabase
    exit_repo = EmployeeExitRepository(sb)
    calculator = get_indemnity_calculator()
    exit_data = exit_repo.get_with_employee(
        exit_id,
        company_id,
        # date_naissance : âge de la retraite (alertes du dossier).
        "id, first_name, last_name, hire_date, salaire_de_base, job_title, contract_type, company_id, specificites_paie, duree_hebdomadaire, date_naissance, seniority_reference_date",
    )
    if not exit_data:
        raise EmployeeExitApplicationError(404, "Départ non trouvé")
    if str(exit_data.get("exit_type") or "") == "transfert":
        raise EmployeeExitApplicationError(
            400,
            "Un transfert intra-groupe n'a pas d'indemnités de sortie : le solde "
            "de congés et l'ancienneté suivent le salarié dans la société d'arrivée.",
        )
    employee_data = exit_data.get("employees") or {}
    try:
        indemnities = calculator.calculate(employee_data, exit_data, sb)
    except ImportError as e:
        raise EmployeeExitApplicationError(
            500, f"Module de calcul non disponible: {str(e)}"
        )
    except Exception as e:
        logger.warning(f'✗ Erreur calcul: {e}')
        raise EmployeeExitApplicationError(
            500, f"Erreur lors du calcul des indemnités: {str(e)}"
        )
    exit_repo.update(
        exit_id,
        company_id,
        {
            "calculated_indemnities": indemnities,
            "remaining_vacation_days": indemnities.get("indemnite_conges", {}).get(
                "jours_restants", 0
            ),
            "final_net_amount": indemnities.get("total_net_indemnities", 0),
        },
    )
    return indemnities


def get_document_upload_url(
    exit_id: str,
    company_id: str,
    filename: str,
    supabase_client: Any = None,
) -> Dict[str, Any]:
    """Génère une URL signée pour upload. Retourne upload_url, storage_path, expires_in."""
    sb = supabase_client or supabase
    exit_repo = EmployeeExitRepository(sb)
    if not exit_repo.get_by_id(exit_id, company_id):
        raise EmployeeExitApplicationError(404, "Départ non trouvé")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    storage_path = f"exits/{exit_id}/{ts}_{filename}"
    try:
        upload_url = get_exit_storage_provider(sb).create_signed_upload_url(
            storage_path
        )
        return {
            "upload_url": upload_url,
            "storage_path": storage_path,
            "expires_in": 3600,
        }
    except Exception as e:
        logger.warning(f'✗ Erreur génération URL upload: {e}')
        raise EmployeeExitApplicationError(500, f"Erreur génération URL: {str(e)}")


def list_exit_documents(
    exit_id: str,
    company_id: str,
    supabase_client: Any = None,
) -> List[Dict[str, Any]]:
    """Liste les documents d'une sortie avec download_url."""
    sb = supabase_client or supabase
    doc_repo = ExitDocumentRepository(sb)
    storage = get_exit_storage_provider(sb)
    documents = doc_repo.list_by_exit(exit_id, company_id)
    for doc in documents:
        try:
            doc["download_url"] = storage.create_signed_url(doc["storage_path"], 3600)
        except Exception:
            doc["download_url"] = None
    return documents


EDIT_HISTORY_META_KEY = "_edit_history"


def _coerce_edit_history(raw: Any) -> List[Dict[str, Any]]:
    if isinstance(raw, list):
        return [entry for entry in raw if isinstance(entry, dict)]
    return []


def _stored_edit_history(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Lit l'historique : colonne dédiée si elle existe, sinon les données du
    document (generation_data, où l'édition l'enregistre)."""
    history = _coerce_edit_history(doc.get("edit_history"))
    if history:
        return history
    for cle in ("document_data", "generation_data"):
        donnees = doc.get(cle)
        if isinstance(donnees, dict) and donnees.get(EDIT_HISTORY_META_KEY):
            return _coerce_edit_history(donnees.get(EDIT_HISTORY_META_KEY))
    return []


def _strip_edit_history_meta(document_data: Any) -> Any:
    if not isinstance(document_data, dict):
        return document_data
    if EDIT_HISTORY_META_KEY not in document_data:
        return document_data
    return {k: v for k, v in document_data.items() if k != EDIT_HISTORY_META_KEY}


def document_edit_history_entries(doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Historique persisté, avec repli sur last_edited_* pour les anciens enregistrements."""
    history = _stored_edit_history(doc)
    if history:
        return history
    if doc.get("manually_edited") and doc.get("last_edited_at"):
        return [
            {
                "version": doc.get("version", 1),
                "edited_by": doc.get("last_edited_by"),
                "edited_at": doc.get("last_edited_at"),
                "changes_summary": "Document modifié",
            }
        ]
    return []


def _enrich_attestation_document_data(
    document_data: Dict[str, Any],
    employee_data: Dict[str, Any],
    exit_data: Dict[str, Any],
    supabase_client: Any,
) -> Dict[str, Any]:
    """Pré-remplit salary_history et primes_lines si absents."""
    if document_data.get("salary_history"):
        return document_data
    employee_id = str(employee_data.get("id") or exit_data.get("employee_id") or "")
    history = get_salary_history(
        employee_id=employee_id,
        employee_data=employee_data,
        end_date=exit_data.get("last_working_day"),
        supabase_client=supabase_client,
    )
    enriched = dict(document_data)
    enriched["salary_history"] = history.get("months") or []
    enriched["salary_month_count"] = history.get("month_count", 25)
    enriched["primes_lines"] = history.get("primes_lines") or []
    if not enriched.get("indemnities") and exit_data.get("calculated_indemnities"):
        enriched["indemnities"] = exit_data.get("calculated_indemnities")
    return enriched


def _avec_l_adresse_de_l_employeur(
    document_data: Any, company_data: Dict[str, Any]
) -> Any:
    """L'adresse et la ville de l'employeur, lues comme le PDF les imprime.

    Les données éditables lisaient `address` et `city` sur la société, qui porte
    `adresse_rue`, `adresse_code_postal` et `adresse_ville` : l'éditeur montrait
    deux champs vides alors que le PDF imprimait l'adresse (tournage H.4, scène 9).
    Le PDF lit la société complétée du document (`get_company_address`,
    `get_company_city`) ; une adresse saisie à l'éditeur reste la sienne.
    """
    from app.shared.infrastructure.pdf.helpers import get_company_address, get_company_city

    if not isinstance(document_data, dict) or not isinstance(document_data.get("company"), dict):
        return document_data
    societe = dict(document_data["company"])
    imprimee = {**company_data, **{k: v for k, v in societe.items() if v not in (None, "")}}
    lues = {"address": get_company_address(imprimee), "city": get_company_city(imprimee)}
    completees = {
        cle: valeur
        for cle, valeur in lues.items()
        if valeur and not str(societe.get(cle) or "").strip()
    }
    if not completees:
        return document_data
    return {**document_data, "company": {**societe, **completees}}


def get_exit_document_details(
    exit_id: str,
    document_id: str,
    company_id: str,
    supabase_client: Any = None,
) -> Dict[str, Any]:
    """Détails complets d'un document avec document_data (éditable) et download_url."""
    sb = supabase_client or supabase
    doc_repo = ExitDocumentRepository(sb)
    exit_repo = EmployeeExitRepository(sb)
    storage = get_exit_storage_provider(sb)
    doc = doc_repo.get_by_id(document_id, exit_id, company_id)
    if not doc:
        raise EmployeeExitApplicationError(404, "Document non trouvé")
    document_data = doc.get("document_data") or doc.get("generation_data")
    if not document_data:
        exit_data = exit_repo.get_by_id(exit_id, company_id)
        if not exit_data:
            raise EmployeeExitApplicationError(404, "Départ non trouvé")
        emp_id = exit_data.get("employee_id")
        employee_data = get_employee_full(str(emp_id), sb) if emp_id else {}
        company_data = get_company_by_id(company_id, sb) or {}
        document_data = build_document_data_from_exit(
            employee_data,
            company_data,
            exit_data,
            include_indemnities=(
                doc.get("document_type")
                in ("solde_tout_compte", "attestation_pole_emploi")
            ),
        )
    if doc.get("document_type") == "attestation_pole_emploi":
        exit_data = exit_repo.get_by_id(exit_id, company_id) or {}
        emp_id = exit_data.get("employee_id")
        employee_data = (
            get_employee_full(str(emp_id), sb) if emp_id else {}
        )
        document_data = _enrich_attestation_document_data(
            document_data if isinstance(document_data, dict) else {},
            employee_data,
            exit_data,
            sb,
        )
    document_data = _avec_l_adresse_de_l_employeur(
        document_data, get_company_by_id(company_id, sb) or {}
    )
    edit_history = document_edit_history_entries(doc)
    download_url = None
    if doc.get("storage_path"):
        try:
            download_url = storage.create_signed_url(doc["storage_path"], 3600)
        except Exception as e:
            logger.warning(f'⚠ Erreur génération URL signée: {e}')
    result = dict(doc)
    result["document_data"] = _strip_edit_history_meta(document_data)
    if doc.get("document_type") == "solde_tout_compte":
        _signaler_le_bulletin_de_sortie(result, exit_id, company_id, exit_repo, sb)
    result["edit_history"] = edit_history if edit_history else None
    result["download_url"] = download_url
    dernier = edit_history[-1] if edit_history else {}
    result.setdefault("version", len(edit_history) + 1)
    result.setdefault("manually_edited", bool(edit_history))
    result.setdefault("last_edited_by", dernier.get("edited_by"))
    result.setdefault("last_edited_at", dernier.get("edited_at"))
    return result


def _signaler_le_bulletin_de_sortie(
    result: Dict[str, Any], exit_id: str, company_id: str, exit_repo: Any, sb: Any
) -> None:
    """Le reçu reprend le bulletin du mois de sortie : l'écran d'édition le dit,
    au lieu d'offrir des montants que la régénération ignorerait."""
    from app.modules.payroll.solde_de_tout_compte.common.bulletin_de_sortie import (
        bulletin_du_mois_de_sortie,
    )

    exit_data = exit_repo.get_by_id(exit_id, company_id) or {}
    bulletin = bulletin_du_mois_de_sortie(exit_data.get("employee_id"), exit_data, sb)
    if bulletin is None:
        return
    fin = str(exit_data.get("last_working_day") or "")[:10]
    donnees = dict(result.get("document_data") or {})
    donnees["_bulletin_de_sortie"] = {
        "mois": f"{fin[5:7]}/{fin[:4]}" if len(fin) == 10 else "",
        "net_a_payer": bulletin.get("net_a_payer"),
    }
    result["document_data"] = donnees


def get_document_edit_history(
    exit_id: str,
    document_id: str,
    company_id: str,
    supabase_client: Any = None,
) -> Dict[str, Any]:
    """Historique des modifications d'un document (métadonnées)."""
    sb = supabase_client or supabase
    doc_repo = ExitDocumentRepository(sb)
    doc = doc_repo.get_by_id(document_id, exit_id, company_id)
    if not doc:
        raise EmployeeExitApplicationError(404, "Document non trouvé")
    history = document_edit_history_entries(doc)
    return {
        "document_id": document_id,
        "total_versions": doc.get("version", 1),
        "history": history,
    }


def get_exit_checklist(
    exit_id: str,
    company_id: str,
    supabase_client: Any = None,
) -> List[Dict[str, Any]]:
    """Récupère la checklist d'une sortie (ordre display_order)."""
    sb = supabase_client or supabase
    checklist_repo = ExitChecklistRepository(sb)
    return checklist_repo.list_by_exit(exit_id, company_id)
