"""
Queries infrastructure payslips : lecture BDD + URLs signées.

Logique alignée sur le router legacy (get_my_payslips, get_employee_payslips,
get_payslip_details, get_payslip_history). Utilise app.core.database.supabase.
"""

from __future__ import annotations

import logging
from typing import Any

from app.core.database import supabase
from app.modules.payroll.documents.pdf_du_bulletin import nom_affiche
from app.modules.payroll.domain.report_nap_negatif import statut_qui_verrouille
from app.shared.domain.employment_rules import effective_statut_for_payroll

from app.modules.payslips.domain.corrections import apercu_de_restauration, contenu_de_version
from app.modules.payslips.domain.mise_a_disposition import bulletins_remis
from app.modules.payslips.infrastructure.mise_a_disposition_queries import jour_de_la_societe
from app.shared.domain.temps_local import aujourd_hui_local
from app.modules.payslips.infrastructure.mappers import build_payslip_detail
from app.modules.payslips.infrastructure.payslip_list_meta import payslip_list_meta
from app.modules.payslips.infrastructure.storage_urls import (
    create_payslip_signed_urls,
    create_payslip_url_maps,
    preview_url_with_download_fallback,
)

logger = logging.getLogger(__name__)


def get_employee_statut(employee_id: str) -> str | None:
    """Récupère le statut de l'employé (pour décision forfait jour vs heures)."""
    r = (
        supabase.table("employees")
        .select("statut, is_forfait_jour")
        .eq("id", employee_id)
        .single()
        .execute()
    )
    data = r.data or {}
    return effective_statut_for_payroll(
        data.get("statut"), data.get("is_forfait_jour")
    ) if r else None


def get_payslip_meta(payslip_id: str) -> dict[str, Any] | None:
    """Récupère les champs minimaux d'un bulletin pour les contrôles d'accès.

    None si le bulletin n'existe plus (supprimé, ou remplacé par une nouvelle
    génération) : la route répond alors 404, et non 500.
    """
    r = (
        supabase.table("payslips")
        .select(
            "company_id, employee_id, year, month, status, validated_at, "
            "bulletin_de_sortie:payslip_data->bulletin_de_sortie"
        )
        .eq("id", payslip_id)
        .maybe_single()
        .execute()
    )
    return r.data if r else None


def get_payslip_net_a_payer(payslip_id: str) -> float | None:
    r = (
        supabase.table("payslips")
        .select("payslip_data")
        .eq("id", payslip_id)
        .maybe_single()
        .execute()
    )
    data = ((r.data if r else None) or {}).get("payslip_data") or {}
    net = data.get("net_a_payer") if isinstance(data, dict) else None
    return float(net) if isinstance(net, (int, float)) else None


def get_payslip_status_for_period(
    employee_id: str, company_id: str, year: int, month: int
) -> str | None:
    """Si un bulletin validé existe, c'est lui qui verrouille, même à côté d'un brouillon."""
    r = (
        supabase.table("payslips")
        .select("status")
        .match({"employee_id": employee_id, "company_id": company_id, "year": year, "month": month})
        .execute()
    )
    rows = (r.data if r else None) or []
    return statut_qui_verrouille(str(row.get("status") or "") for row in rows)


def get_payslip_statuses_by_employee_for_period(
    company_id: str, year: int, month: int
) -> dict[str, list[str]]:
    r = (
        supabase.table("payslips")
        .select("employee_id, status")
        .match({"company_id": company_id, "year": year, "month": month})
        .execute()
    )
    par_employe: dict[str, list[str]] = {}
    for row in (r.data if r else None) or []:
        par_employe.setdefault(str(row.get("employee_id") or ""), []).append(
            str(row.get("status") or "")
        )
    return par_employe


def get_payslips_meta_for_period(
    company_id: str, year: int, month: int
) -> list[dict[str, Any]]:
    """Bulletins du mois de paie : identifiants, salarié, net à payer."""
    r = (
        supabase.table("payslips")
        .select("id, company_id, employee_id, year, month, payslip_data")
        .match({"company_id": company_id, "year": year, "month": month})
        .execute()
    )
    result: list[dict[str, Any]] = []
    for row in (r.data if r else None) or []:
        data = row.get("payslip_data") or {}
        net = data.get("net_a_payer") if isinstance(data, dict) else None
        result.append(
            {
                "id": row["id"],
                "company_id": str(row.get("company_id") or company_id),
                "employee_id": str(row.get("employee_id") or ""),
                "year": int(row["year"]),
                "month": int(row["month"]),
                "net_a_payer": float(net) if isinstance(net, (int, float)) else None,
            }
        )
    return result


def get_report_candidates_for_period(
    employee_id: str, company_id: str, year: int, month: int
) -> list[dict[str, Any]]:
    """Saisies du mois : le report d'un net négatif en fait partie."""
    r = (
        supabase.table("monthly_inputs")
        .select("id, name, amount, catalog_prime_id, sur_le_net")
        .match({"employee_id": employee_id, "company_id": company_id, "year": year, "month": month})
        .order("created_at")
        .execute()
    )
    return (r.data if r else None) or []


def get_report_candidates_for_company_period(
    company_id: str, year: int, month: int
) -> list[dict[str, Any]]:
    """Saisies du mois pour toute la société (lecture groupée du report)."""
    r = (
        supabase.table("monthly_inputs")
        .select("id, employee_id, name, amount, catalog_prime_id, sur_le_net")
        .match({"company_id": company_id, "year": year, "month": month})
        .order("created_at")
        .execute()
    )
    return (r.data if r else None) or []


def get_my_payslips(employee_id: str) -> list[dict[str, Any]]:
    """Liste des bulletins REMIS de l'employé (net_a_payer, URLs signées).

    Contrat vague 3 du design d'intégration : un salarié ne voit jamais un
    brouillon. Tant que la RH ne valide pas, son espace est vide — c'est
    voulu (au 21/08/2026 : 1308/1308 bulletins en brouillon, aucun salarié
    connecté). Un bulletin validé n'apparaît qu'à sa date de mise à
    disposition, réglée par la société (D5, 31/10/2026).
    """
    r = (
        supabase.table("payslips")
        .select("id, company_id, month, year, status, validated_at, pdf_storage_path, payslip_data")
        .eq("employee_id", employee_id)
        .eq("status", "valide")
        .order("year", desc=True)
        .order("month", desc=True)
        .execute()
    )
    payslips_db = (r.data or []) if r else []
    if not payslips_db:
        return []
    payslips_db = bulletins_remis(
        payslips_db,
        jour=jour_de_la_societe(payslips_db[0].get("company_id")),
        aujourd_hui=aujourd_hui_local(),
    )

    paths = [p["pdf_storage_path"] for p in payslips_db if p.get("pdf_storage_path")]
    if not paths:
        return []

    signed = create_payslip_url_maps(paths, 3600)
    download_map, preview_map = signed

    result = []
    for p in payslips_db:
        storage_path = p.get("pdf_storage_path")
        if storage_path not in download_map:
            continue
        file_name = nom_affiche(storage_path)
        meta = payslip_list_meta(p.get("payslip_data"))
        result.append(
            {
                "id": p["id"],
                "name": file_name,
                "month": p["month"],
                "year": p["year"],
                "url": download_map[storage_path],
                "preview_url": preview_url_with_download_fallback(
                    preview_map, download_map, storage_path
                ),
                "net_a_payer": meta["net_a_payer"],
                "warnings": meta["warnings"],
            }
        )
    return result


def get_employee_payslips(employee_id: str) -> list[dict[str, Any]]:
    """Liste des bulletins d'un employé (net, alertes RH, URLs signées)."""
    base = (
        "id, month, year, pdf_storage_path, payslip_data, status, "
        "manually_edited, edit_count, edited_at, edited_by, contract_period_id"
    )
    # `origine` vient de la migration de reprise (20260917090000), pas encore
    # appliquée partout : sans elle on lit la liste sans la colonne.
    payslips_db: list[dict[str, Any]] = []
    for colonnes in (base + ", origine", base):
        try:
            r = (
                supabase.table("payslips")
                .select(colonnes)
                .eq("employee_id", employee_id)
                .order("year", desc=True)
                .order("month", desc=True)
                .execute()
            )
        except Exception as exc:  # noqa: BLE001 — colonne absente : on réessaie sans
            if "origine" not in colonnes:
                raise
            logger.warning(
                "Colonne payslips.origine absente : liste des bulletins sans l'origine. %s",
                exc,
            )
            continue
        payslips_db = (r.data or []) if r else []
        break
    if not payslips_db:
        return []

    paths = [p["pdf_storage_path"] for p in payslips_db if p.get("pdf_storage_path")]
    if not paths:
        return []

    download_map, preview_map = create_payslip_url_maps(paths, 3600)
    fins = _fins_des_contrats_ranges(payslips_db)

    result = []
    for p in payslips_db:
        storage_path = p.get("pdf_storage_path")
        if storage_path not in download_map:
            continue
        meta = payslip_list_meta(p.get("payslip_data"))
        result.append(
            {
                "id": p["id"],
                "name": nom_affiche(storage_path),
                "month": p["month"],
                "year": p["year"],
                "url": download_map[storage_path],
                "preview_url": preview_url_with_download_fallback(
                    preview_map, download_map, storage_path
                ),
                "net_a_payer": meta["net_a_payer"],
                "salaire_brut": meta.get("salaire_brut"),
                "heures_sup": meta.get("heures_sup"),
                "frais_professionnels": meta.get("frais_professionnels", 0.0),
                "empreinte_entrees": meta.get("empreinte_entrees"),
                "empreinte_cumuls_precedents": meta.get("empreinte_cumuls_precedents"),
                "empreinte_complementaire": meta.get("empreinte_complementaire"),
                "compteur_solde_avant": meta.get("compteur_solde_avant"),
                "compteur_solde_apres": meta.get("compteur_solde_apres"),
                "compteur_solde_verifie": meta.get("compteur_solde_verifie"),
                "compteur_du_bulletin": meta.get("compteur_du_bulletin"),
                "regularisations": meta.get("regularisations", []),
                "lignes_corrigees": meta.get("lignes_corrigees", []),
                "corrections_en_attente": meta.get("corrections_en_attente", 0),
                "warnings": meta["warnings"],
                "codes_des_alertes": meta.get("codes_des_alertes") or {},
                "alertes_critiques": meta.get("alertes_critiques") or [],
                "points_a_arbitrer": meta.get("points_a_arbitrer") or [],
                "alertes_acquittees": meta.get("alertes_acquittees") or [],
                "origine": str(p.get("origine") or "calcule"),
                # Validé : une fiche modifiée depuis ne le met pas « À recalculer ».
                "status": p.get("status"),
                "manually_edited": bool(p.get("manually_edited")),
                "edit_count": int(p.get("edit_count") or 0),
                "edited_at": p.get("edited_at"),
                "edited_by": p.get("edited_by"),
                # Mois à deux contrats : le bulletin du contrat rangé, et sa fin (D3).
                "contract_period_id": p.get("contract_period_id"),
                "contrat_jusqu_au": fins.get(str(p.get("contract_period_id") or "")),
            }
        )
    return result


def _fins_des_contrats_ranges(payslips_db: list[dict[str, Any]]) -> dict[str, str]:
    """La fin du contrat rangé de chaque bulletin d'un mois à deux contrats (D3)."""
    ids = sorted({str(p["contract_period_id"]) for p in payslips_db if p.get("contract_period_id")})
    if not ids:
        return {}
    lignes = (
        supabase.table("employee_contract_periods")
        .select("id, date_fin")
        .in_("id", ids)
        .execute()
        .data
    ) or []
    return {str(l["id"]): str(l.get("date_fin") or "")[:10] for l in lignes}


def avec_liens_des_versions(historique: Any) -> list[dict[str, Any]]:
    """L'historique, avec un lien frais vers le PDF de chaque version gardée.

    Le lien enregistré à l'archivage expire au bout d'une heure ; le PDF de la
    version, lui, reste dans le stockage (`pdf_storage_path`).
    """
    if not isinstance(historique, list):
        return []
    chemins = [
        str(e["pdf_storage_path"])
        for e in historique
        if isinstance(e, dict) and e.get("pdf_storage_path")
    ]
    liens: dict[str, str] = {}
    if chemins:
        try:
            liens, _ = create_payslip_url_maps(chemins, 3600)
        except Exception:  # noqa: BLE001 — l'historique s'affiche sans lien frais
            logger.warning("Liens des PDF de versions non signés", exc_info=True)
    servi = []
    for entree in historique:
        if not isinstance(entree, dict):
            continue
        chemin = entree.get("pdf_storage_path")
        if chemin and liens.get(str(chemin)):
            entree = {**entree, "previous_pdf_url": liens[str(chemin)]}
        servi.append(entree)
    return servi


def _cumuls_du_mois(row: dict[str, Any]) -> dict[str, Any] | None:
    # Le bulletin d'un contrat rangé (mois à deux contrats) garde ses cumuls dans
    # son contenu : ceux du planning du mois sont ceux du contrat qui continue [D3].
    if row.get("contract_period_id"):
        donnees = row.get("payslip_data") or {}
        return donnees.get("cumuls") if isinstance(donnees, dict) else None
    emp_id = row.get("employee_id")
    year = row.get("year")
    month = row.get("month")
    if emp_id is None or year is None or month is None:
        return None
    cumuls_res = (
        supabase.table("employee_schedules")
        .select("cumuls")
        .match({"employee_id": emp_id, "year": year, "month": month})
        .maybe_single()
        .execute()
    )
    return (
        (cumuls_res.data or {}).get("cumuls")
        if cumuls_res and cumuls_res.data
        else None
    )


def get_payslip_for_preview(payslip_id: str) -> dict[str, Any] | None:
    """Le bulletin enregistré et ses cumuls, pour l'aperçu : rien du stockage.

    L'aperçu se rend depuis les données enregistrées ; il n'a besoin ni du lien
    du PDF ni de ceux des versions. Il passait par `get_payslip_details`, qui en
    signe quatre : un appel au stockage qui échouait rendait « Aperçu
    indisponible pour le moment » (tournage B.1-B.4, 19/10/2026).
    """
    r = (
        supabase.table("payslips")
        .select("id, employee_id, year, month, payslip_data, contract_period_id")
        .eq("id", payslip_id)
        .maybe_single()
        .execute()
    )
    row = r.data if r else None
    if not row:
        return None
    return {**row, "cumuls": _cumuls_du_mois(row)}


def get_payslip_for_detail(payslip_id: str) -> dict[str, Any] | None:
    """Le bulletin enregistré, son statut et ses cumuls, pour l'onglet « Détail »."""
    r = (
        supabase.table("payslips")
        .select("id, employee_id, year, month, status, payslip_data, contract_period_id")
        .eq("id", payslip_id)
        .maybe_single()
        .execute()
    )
    row = r.data if r else None
    if not row:
        return None
    return {**row, "cumuls": _cumuls_du_mois(row)}


def get_payslip_details(payslip_id: str) -> dict[str, Any] | None:
    """Détail complet d'un bulletin (dont cumuls, url signée). Utilise le mapper pour la structure."""
    # `maybe_single` : un bulletin inconnu rend None (404), pas une erreur 500.
    r = (
        supabase.table("payslips")
        .select("*")
        .eq("id", payslip_id)
        .maybe_single()
        .execute()
    )
    row = r.data if r else None
    if not row:
        return None

    signed_url = ""
    preview_url = ""
    storage_path = row.get("pdf_storage_path")
    if storage_path:
        signed_url, preview_url = create_payslip_signed_urls(storage_path, 3600)

    cumuls = _cumuls_du_mois(row)

    row = {**row, "edit_history": avec_liens_des_versions(row.get("edit_history"))}
    return build_payslip_detail(row, signed_url, cumuls, preview_url)


def get_payslip_data_du_mois(
    employee_id: str, year: int, month: int
) -> dict[str, Any] | None:
    """Bulletin du salarié pour un mois civil, ou None s'il n'existe pas.

    Celui du contrat de la fiche : dans un mois à deux contrats, l'autre est
    celui du contrat rangé [D3].
    """
    r = (
        supabase.table("payslips")
        .select("payslip_data")
        .eq("employee_id", employee_id)
        .eq("year", year)
        .eq("month", month)
        .is_("contract_period_id", "null")
        .maybe_single()
        .execute()
    )
    row = r.data if r else None
    if not row:
        return None
    data = row.get("payslip_data")
    return data if isinstance(data, dict) else None


def avec_apercus_de_restauration(historique: list[dict[str, Any]], courant: Any) -> list[dict[str, Any]]:
    """Chaque version, avec ce qu'elle contient et ce que sa restauration ferait au bulletin du moment.

    Une version illisible reste servie sans aperçu : l'écran dit alors qu'il
    n'a pas pu le lire, plutôt que de taire l'historique.
    """
    courant = courant if isinstance(courant, dict) else {}
    servi = []
    for entree in historique:
        cible = entree.get("previous_payslip_data")
        if isinstance(cible, dict) and cible:
            try:
                entree = {
                    **entree,
                    "contenu": contenu_de_version(cible),
                    "restauration": apercu_de_restauration(courant, cible),
                }
            except Exception:  # la version s’affiche sans son aperçu
                logger.warning("Aperçu de la version %s non calculé", entree.get("version"), exc_info=True)
        servi.append(entree)
    return servi


def get_payslip_history(payslip_id: str) -> list[dict[str, Any]]:
    """Historique d'édition d'un bulletin, avec le contenu de chaque version."""
    r = (
        supabase.table("payslips")
        .select("edit_history, payslip_data")
        .eq("id", payslip_id)
        .maybe_single()
        .execute()
    )
    payslip = r.data if r else None
    if not payslip:
        return []
    return avec_apercus_de_restauration(
        avec_liens_des_versions(payslip.get("edit_history")), payslip.get("payslip_data")
    )
