"""
Cas d'usage en lecture du module employees.

Délègue au repository, storage provider et queries infrastructure.
Comportement identique au router legacy. Aucun accès DB direct.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.modules.employees.application.service import (
    enrich_employee_with_annual_review,
    enrich_employee_with_exit_context,
    enrich_employee_with_residence_permit_status,
    enrich_employee_with_trial_period_status,
)
from app.modules.employees.infrastructure.providers import (
    get_employee_rh_access as provider_get_employee_rh_access,
    get_promotions as provider_get_promotions,
    get_storage_provider,
)
from app.modules.employees.infrastructure.queries import (
    fetch_published_exit_documents,
    get_company_id_for_user_from_profile,
    get_employee_company_id,
    resolve_employee_id_for_user_account,
)
from app.core.database import supabase
from app.modules.employees.infrastructure.repository import EmployeeRepository
from app.modules.onboarding.domain.profile import enrich_employee_profile_completeness
from app.modules.collective_agreements.application.idcc_resolution import resolve_employee_idcc
from app.shared.domain.prevoyance_obligatoire import (
    alertes_prevoyance_de_la_fiche,
    dernier_jour_du_mois,
    idcc_de_la_classification,
)
from app.core.logging import get_logger
from app.shared.domain.temps_local import aujourd_hui_local
from app.shared.utils.iban import alerte_iban

logger = get_logger(__name__)

# Repository partagé (pas d'injection pour l'instant, comportement identique)
_employee_repository = EmployeeRepository()


def _plafond_mensuel_de_l_annee(annee: int) -> float:
    from app.modules.payroll.engine.legal_constants import PSS_MENSUEL_PAR_ANNEE

    return float(PSS_MENSUEL_PAR_ANNEE.get(annee) or PSS_MENSUEL_PAR_ANNEE[max(PSS_MENSUEL_PAR_ANNEE)])


def _part_patronale_sante_de_la_fiche(employee: Dict[str, Any]) -> Optional[float]:
    """La part patronale de la mutuelle de la fiche, en euros ; None si illisible.

    Sans adhésion, rien (cadre dispensé du régime : sa part ne compte pas). None
    évite une fausse alerte : le bulletin refera le contrôle avec les vrais montants.
    """
    specificites = employee.get("specificites_paie") or {}
    mutuelle = specificites.get("mutuelle") if isinstance(specificites, dict) else None
    if not isinstance(mutuelle, dict) or not mutuelle.get("adhesion"):
        return 0.0
    try:
        total = 0.0
        ids = mutuelle.get("mutuelle_type_ids") or []
        if ids:
            from types import SimpleNamespace

            from app.modules.payroll.engine.mutuelles import mutuelles_du_salarie

            total += sum(float(m.get("montant_patronal") or 0.0) for m in mutuelles_du_salarie(SimpleNamespace(), ids))
        lignes = mutuelle.get("lignes_specifiques") or []
        total += sum(float(l.get("montant_patronal") or 0.0) for l in lignes if isinstance(l, dict))
        if not ids and not lignes:
            total += float(mutuelle.get("montant_patronal") or 0.0)
        return round(total, 2)
    except Exception:  # noqa: BLE001 — pas de lecture, pas d'alerte sur la fiche
        logger.warning("Part patronale de mutuelle illisible sur la fiche", exc_info=True)
        return None


def _storage_signed_urls(
    bucket: str, path: str, *, expiry_seconds: int = 3600
) -> tuple[Optional[str], Optional[str]]:
    storage = get_storage_provider()
    return (
        storage.create_signed_url(
            bucket, path, expiry_seconds=expiry_seconds, download=True
        ),
        storage.create_signed_url(
            bucket, path, expiry_seconds=expiry_seconds, download=False
        ),
    )


def get_contract_urls(employee_id: str) -> tuple[Optional[str], Optional[str]]:
    """URLs signées (téléchargement, aperçu) du contrat PDF."""
    company_id = get_employee_company_id(employee_id)
    if not company_id:
        return None, None
    storage = get_storage_provider()
    list_response = storage.list_files("contracts", f"{company_id}/{employee_id}")
    if not any(f.get("name") == "contrat.pdf" for f in list_response):
        return None, None
    return _storage_signed_urls(
        "contracts", f"{company_id}/{employee_id}/contrat.pdf"
    )


def get_identity_document_urls(employee_id: str) -> tuple[Optional[str], Optional[str]]:
    """URLs signées (téléchargement, aperçu) de la pièce d'identité."""
    company_id = get_employee_company_id(employee_id)
    if not company_id:
        return None, None
    storage = get_storage_provider()
    list_response = storage.list_files("piece_identite", f"{company_id}/{employee_id}")
    for ext in [".pdf", ".jpg", ".jpeg", ".png"]:
        name = f"piece_identite{ext}"
        if any(f.get("name") == name for f in list_response):
            return _storage_signed_urls(
                "piece_identite", f"{company_id}/{employee_id}/{name}"
            )
    return None, None


def get_credentials_pdf_urls(
    employee_id: str,
    *,
    preview_path: str | None = None,
) -> tuple[Optional[str], Optional[str]]:
    """URLs signées (téléchargement) + chemin API pour l'aperçu inline."""
    from app.modules.employees.application.credentials_pdf import (
        CREDENTIALS_BUCKET,
        ensure_credentials_pdf,
    )

    path = ensure_credentials_pdf(employee_id)
    if not path:
        return None, None

    download_url, _ = _storage_signed_urls(CREDENTIALS_BUCKET, path)
    preview_url = preview_path or f"/api/employees/{employee_id}/credentials-pdf/content"
    return download_url, preview_url


def get_credentials_pdf_content(employee_id: str) -> tuple[bytes, str]:
    """Contenu binaire du PDF identifiants et nom de fichier suggéré."""
    from app.modules.employees.application.credentials_pdf import (
        CREDENTIALS_BUCKET,
        ensure_credentials_pdf,
    )

    path = ensure_credentials_pdf(employee_id)
    if not path:
        raise LookupError("PDF identifiants introuvable pour ce salarié.")

    content = get_storage_provider().download(CREDENTIALS_BUCKET, path)
    if not content or not content.startswith(b"%PDF"):
        raise ValueError("Le fichier PDF identifiants est absent ou invalide.")

    employee = _employee_repository.get_by_id_only(employee_id) or {}
    first_name = str(employee.get("first_name") or "").strip()
    last_name = str(employee.get("last_name") or "").strip()
    if first_name or last_name:
        safe_name = "_".join(part for part in (first_name, last_name) if part).replace(" ", "_")
        filename = f"Compte_{safe_name}.pdf"
    else:
        filename = "creation_compte.pdf"
    return content, filename


def employee_has_work_contract(employee_id: str, company_id: str) -> bool:
    """
    True si un contrat de travail existe pour le salarié :
    fichier signé (contrat.pdf) ou document généré (catégorie contrat).
    """
    storage = get_storage_provider()
    list_response = storage.list_files("contracts", f"{company_id}/{employee_id}")
    if any(f.get("name") == "contrat.pdf" for f in list_response):
        return True
    response = (
        supabase.table("generated_documents")
        .select("id")
        .eq("company_id", company_id)
        .eq("employee_id", employee_id)
        .eq("category", "contrat")
        .limit(1)
        .execute()
    )
    return bool(response.data)


def _bulk_exit_last_working_days(company_id: str) -> Dict[str, str]:
    """Dernier jour travaillé le plus récent par salarié (sorties non annulées).

    Indépendant de current_exit_id, effacé à l'archivage : c'est ce qui permet
    d'afficher un salarié parti sur les mois où il était encore présent
    (calendrier et paie de son dernier mois — retour Gaëlle 07/09, salarié 086).
    """
    try:
        r = (
            supabase.table("employee_exits")
            .select("employee_id, last_working_day, status")
            .eq("company_id", company_id)
            .not_.in_("status", ["annulee", "annule", "cancelled", "canceled"])
            .execute()
        )
    except Exception:
        return {}
    out: Dict[str, str] = {}
    for row in r.data or []:
        emp = str(row.get("employee_id") or "")
        lwd = row.get("last_working_day")
        if not emp or not lwd:
            continue
        lwd_str = str(lwd)[:10]
        if emp not in out or lwd_str > out[emp]:
            out[emp] = lwd_str
    return out


def get_employees(company_id: str) -> List[Dict[str, Any]]:
    """
    Liste des employés de l'entreprise (enrichis titre de séjour).
    Comportement identique à get_employees (router legacy).
    """
    rows = _employee_repository.get_by_company(company_id)
    exit_lwd_by_employee = _bulk_exit_last_working_days(company_id)
    enriched = []
    for row in rows:
        row = enrich_employee_with_trial_period_status(
            enrich_employee_with_residence_permit_status(row)
        )
        if not row.get("exit_last_working_day"):
            row["exit_last_working_day"] = exit_lwd_by_employee.get(
                str(row.get("id") or "")
            )
        enriched.append(row)
    return enriched


def get_employees_summary(
    company_id: str,
    *,
    active_only: bool = False,
    payroll_ready_only: bool = False,
) -> List[Dict[str, Any]]:
    """Liste légère sans enrichissement (grilles RH, planning).

    En mode paie, un salarié parti n'est gardé que si sa sortie est datée :
    la liste porte alors `exit_last_working_day`, et l'écran le montre sur
    les seuls mois où il était présent (bulletins passés, dernier mois payé).
    """
    rows = _employee_repository.get_summary_by_company(
        company_id,
        active_only=active_only,
        payroll_ready_only=payroll_ready_only,
    )
    if not payroll_ready_only:
        return rows
    sorties = _bulk_exit_last_working_days(company_id)
    gardes: List[Dict[str, Any]] = []
    for row in rows:
        # Sans dossier de départ (CDD arrivé à son terme, sortie annulée),
        # la fin de contrat de la fiche date la sortie — même repli que les
        # gardes de génération.
        dernier_jour = sorties.get(str(row.get("id") or "")) or (
            str(row["contract_end_date"])[:10] if row.get("contract_end_date") else None
        )
        row["exit_last_working_day"] = dernier_jour
        if _est_parti(row.get("employment_status")) and not dernier_jour:
            continue
        gardes.append(row)
    return gardes


def _est_parti(employment_status: Any) -> bool:
    return str(employment_status or "actif").lower() in ("en_sortie", "parti", "sorti", "inactif")


def _idcc_de_la_fiche(employee: Dict[str, Any]) -> Optional[str]:
    try:
        idcc = resolve_employee_idcc(employee, {"id": employee.get("company_id")})
    except Exception:  # noqa: BLE001 — l'alerte se lit alors sur la classification
        idcc = None
    return idcc or idcc_de_la_classification(employee) or None


def _lecteur_de_la_formule(employee: dict[str, Any]):
    """La formule de prévoyance de sa catégorie, lue seulement si la fiche n'en a pas."""
    from app.modules.prevoyance_formules.application.d_office import (
        lecteur_de_la_formule,
    )

    return lecteur_de_la_formule(employee)


def get_employee_by_id(employee_id: str, company_id: str) -> Optional[Dict[str, Any]]:
    """
    Détail d'un employé (enrichi titre de séjour + entretien annuel).
    Comportement identique à get_employee_details (router legacy).
    """
    data = _employee_repository.get_by_id(employee_id, company_id)
    if not data:
        return None
    data = enrich_employee_with_residence_permit_status(data)
    data = enrich_employee_with_trial_period_status(data)
    data = enrich_employee_with_annual_review(data)
    data = enrich_employee_with_exit_context(data)
    aujourd_hui = aujourd_hui_local()
    from app.shared.infrastructure.conge_parental import jours_neutralises_du_salarie
    from app.shared.seniority_reference import depart_de_l_anciennete

    data["alertes_paie"] = alertes_prevoyance_de_la_fiche(
        {
            **data,
            "jours_anciennete_neutralises": lambda: jours_neutralises_du_salarie(
                data.get("id"),
                dernier_jour_du_mois(aujourd_hui.year, aujourd_hui.month),
                supabase,
                depart_de_l_anciennete(data),
            ),
        },
        idcc=lambda: _idcc_de_la_fiche(data),
        fin_du_mois=dernier_jour_du_mois(aujourd_hui.year, aujourd_hui.month),
        plafond_mensuel=_plafond_mensuel_de_l_annee(aujourd_hui.year),
        sante_patronale=lambda: _part_patronale_sante_de_la_fiche(data),
        formule_de_la_categorie=_lecteur_de_la_formule(data),
    )
    # IBAN saisi ou importé mais faux : la fiche le dit (04/12/2026).
    iban = alerte_iban(data.get("coordonnees_bancaires"), data.get("salary_payment_method"))
    if iban:
        data["alertes_paie"] = [*data["alertes_paie"], iban]
    return enrich_employee_profile_completeness(data)


def get_my_employee_profile(user_id: str, company_id: str) -> Optional[Dict[str, Any]]:
    """
    Fiche collaborateur de l'utilisateur connecté (résolution user_id → employees.id).
    """
    employee_id = resolve_employee_id_for_user_account(user_id, company_id)
    if not employee_id:
        return None
    return get_employee_by_id(employee_id, company_id)


def get_my_contract_url(employee_id: str) -> Optional[str]:
    """
    URL signée de téléchargement du contrat (espace employé).
    Comportement identique à get_my_contract (router legacy).
    """
    download_url, _ = get_contract_urls(employee_id)
    return download_url


def get_my_contract_preview_url(employee_id: str) -> Optional[str]:
    """URL signée d'aperçu inline du contrat."""
    _, preview_url = get_contract_urls(employee_id)
    return preview_url


def get_my_published_exit_documents(
    employee_id: str,
) -> List[Dict[str, Any]]:
    """
    Documents de sortie visibles par l'employé (publiés ou générés dès l'ouverture du départ).
    """
    company_id = get_employee_company_id(employee_id)
    if not company_id:
        return []
    return fetch_published_exit_documents(employee_id, company_id)


def get_credentials_pdf_url(employee_id: str) -> Optional[str]:
    """
    URL signée du PDF de création de compte (espace RH).
    Génère le PDF s'il est absent (nouveau mot de passe temporaire).
    """
    download_url, _ = get_credentials_pdf_urls(employee_id)
    return download_url


def get_credentials_pdf_preview_url(employee_id: str) -> Optional[str]:
    """URL signée d'aperçu inline du PDF identifiants."""
    _, preview_url = get_credentials_pdf_urls(employee_id)
    return preview_url


def get_identity_document_url(employee_id: str) -> Optional[str]:
    """
    URL signée de la pièce d'identité (espace RH).
    Comportement identique à get_employee_identity_document_url (router legacy).
    """
    download_url, _ = get_identity_document_urls(employee_id)
    return download_url


def get_identity_document_preview_url(employee_id: str) -> Optional[str]:
    """URL signée d'aperçu inline de la pièce d'identité."""
    _, preview_url = get_identity_document_urls(employee_id)
    return preview_url


def get_contract_url(employee_id: str) -> Optional[str]:
    """
    URL signée du contrat PDF (espace RH).
    Comportement identique à get_employee_contract_url (router legacy).
    """
    download_url, _ = get_contract_urls(employee_id)
    return download_url


def get_contract_preview_url(employee_id: str) -> Optional[str]:
    """URL signée d'aperçu inline du contrat PDF."""
    _, preview_url = get_contract_urls(employee_id)
    return preview_url


def get_employee_promotions(company_id: str, employee_id: str) -> List[Dict[str, Any]]:
    """
    Liste des promotions d'un employé. Délègue au service promotions.
    Comportement identique à get_employee_promotions (router legacy).
    """
    return provider_get_promotions(company_id=company_id, employee_id=employee_id)


def get_company_id_for_creator(user_id: str) -> Optional[str]:
    """Company_id de l'utilisateur connecté (depuis profil) pour la création d'employé."""
    return get_company_id_for_user_from_profile(user_id)


def get_employee_rh_access(employee_id: str, company_id: str) -> Dict[str, Any]:
    """
    Accès RH actuel et rôles disponibles pour un employé.
    Comportement identique à get_employee_rh_access_info (router legacy).
    """
    return provider_get_employee_rh_access(
        employee_id=employee_id, company_id=company_id
    )


def employee_belongs_to_company(employee_id: str, company_id: str) -> bool:
    """Indique si l'employé appartient bien à l'entreprise (ex. contrôle d'accès onboarding)."""
    cid = get_employee_company_id(employee_id)
    return cid is not None and str(cid) == str(company_id)


def get_employees_filtered(
    company_id: str,
    service_id: str | None = None,
    statut: str | None = None,
    contract_type: str | None = None,
    anciennete_min_mois: int | None = None,
    salaire_min: float | None = None,
    salaire_max: float | None = None,
) -> List[Dict[str, Any]]:
    """Employés actifs filtrés (simulation / augmentation collective)."""
    return _employee_repository.get_employees_filtered(
        company_id,
        service_id=service_id,
        statut=statut,
        contract_type=contract_type,
        anciennete_min_mois=anciennete_min_mois,
        salaire_min=salaire_min,
        salaire_max=salaire_max,
    )


def get_employee_row(employee_id: str, company_id: str) -> Optional[Dict[str, Any]]:
    """Ligne employé brute (salaire, etc.) sans enrichissement pour opérations RH."""
    return _employee_repository.get_by_id(employee_id, company_id)


def get_salary_history_rows(
    employee_id: str,
    company_id: str,
) -> List[Dict[str, Any]]:
    """Historique des salaires (table salary_history)."""
    return _employee_repository.get_salary_history(employee_id, company_id)


def get_valeurs_embauche(company_id: str) -> Dict[str, Any]:
    """Les valeurs que la fenêtre de création propose pour cette société."""
    from app.modules.employees.domain.valeurs_embauche import valeurs_d_embauche

    employes = (
        supabase.table("employees")
        .select(
            "statut, employment_status, duree_hebdomadaire, collective_agreement_id, "
            "classification_conventionnelle, specificites_paie"
        )
        .eq("company_id", str(company_id))
        .execute()
        .data
    ) or []
    mutuelles = (
        supabase.table("company_mutuelle_types")
        .select("id, statut_categoriel, part_salariale_obligatoire, is_active")
        .eq("company_id", str(company_id))
        .execute()
        .data
    ) or []
    return valeurs_d_embauche(employes, mutuelles)

