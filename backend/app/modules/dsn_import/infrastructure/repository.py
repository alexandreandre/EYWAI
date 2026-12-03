"""Persistance Supabase pour l'import DSN."""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.database import get_supabase_admin_client
from app.core.logging import get_logger
from app.modules.dsn_import.application.perimetre import (
    ImportRefuse,
    message_siret_d_un_autre_compte,
    perimetre_courant,
)
from app.modules.dsn_import.domain.normalize import nir_match_key

logger = get_logger("modules.dsn_import.repository")

BATCHES_TABLE = "dsn_import_batches"
ITEMS_TABLE = "dsn_import_items"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# Cache : présence des colonnes "fiche salarié" optionnelles (ajoutées par migration).
# Évite de casser l'insert si la migration d'état civil DSN n'est pas encore appliquée.
_employee_column_cache: Dict[str, bool] = {}


def employee_has_column(column: str) -> bool:
    """Indique si la colonne existe sur la table employees (résultat mis en cache)."""
    if column in _employee_column_cache:
        return _employee_column_cache[column]
    exists = True
    try:
        get_supabase_admin_client().table("employees").select(column).limit(1).execute()
    except Exception as exc:  # noqa: BLE001 — on n'attrape que l'absence de colonne
        if "42703" in str(exc) or "does not exist" in str(exc):
            exists = False
        else:
            # Erreur réseau/autre : on ne fait pas de rétention négative
            return True
    _employee_column_cache[column] = exists
    return exists


def _is_transient_db_error(exc: Exception) -> bool:
    raw = str(exc)
    return any(
        token in raw
        for token in ("SSL", "BAD_RECORD_MAC", "ReadError", "Connection reset")
    )


def insert_batch(record: Dict[str, Any]) -> Optional[str]:
    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            client = get_supabase_admin_client()
            resp = client.table(BATCHES_TABLE).insert(record).execute()
            if resp.data:
                return str(resp.data[0]["id"])
        except Exception as exc:
            last_exc = exc
            if attempt < 2 and _is_transient_db_error(exc):
                time.sleep(0.5 * (attempt + 1))
                continue
            logger.exception("Insertion dsn_import_batches échouée")
            return None
    if last_exc:
        logger.exception("Insertion dsn_import_batches échouée après retries")
    return None


def update_batch(batch_id: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    client = get_supabase_admin_client()
    payload = {**fields, "updated_at": _now_iso()}
    resp = client.table(BATCHES_TABLE).update(payload).eq("id", batch_id).execute()
    return resp.data[0] if resp.data else None


def get_batch(batch_id: str) -> Optional[Dict[str, Any]]:
    try:
        client = get_supabase_admin_client()
        resp = client.table(BATCHES_TABLE).select("*").eq("id", batch_id).limit(1).execute()
        return resp.data[0] if resp.data else None
    except Exception:
        logger.exception("Lecture batch %s échouée", batch_id)
        return None


def list_batches(limit: int = 50, status: Optional[str] = None) -> List[Dict[str, Any]]:
    try:
        client = get_supabase_admin_client()
        q = client.table(BATCHES_TABLE).select("*").order("created_at", desc=True).limit(limit)
        if status:
            q = q.eq("status", status)
        resp = q.execute()
        return resp.data or []
    except Exception:
        logger.exception("Liste batches échouée")
        return []


def list_committed_batches(limit: int = 500) -> List[Dict[str, Any]]:
    return list_batches(limit=limit, status="committed")


def list_batches_by_statuses(statuses: List[str], limit: int = 100) -> List[Dict[str, Any]]:
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table(BATCHES_TABLE)
            .select("*")
            .in_("status", statuses)
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return resp.data or []
    except Exception:
        logger.exception("Liste batches par statuts échouée")
        return []


def list_companies_with_dsn_mode() -> List[Dict[str, Any]]:
    try:
        client = get_supabase_admin_client()
        companies = (
            client.table("companies")
            .select(
                "id, company_name, siret, siren, dsn_sync_mode, "
                "paie_occurrence, paie_jour_de_fin, taux_at_mp, group_id, is_active"
            )
            .order("company_name")
            .execute()
        ).data or []
        groups = (
            client.table("company_groups").select("id, group_name").execute()
        ).data or []
        group_names = {str(g["id"]): g.get("group_name") for g in groups}
        out: List[Dict[str, Any]] = []
        for c in companies:
            gid = str(c["group_id"]) if c.get("group_id") else None
            row = dict(c)
            row["id"] = str(c["id"])
            row["group_name"] = group_names.get(gid) if gid else None
            out.append(row)
        return out
    except Exception:
        logger.exception("Liste entreprises dsn_sync_mode échouée")
        return []


def update_company_dsn_sync_mode(company_id: str, mode: str) -> None:
    client = get_supabase_admin_client()
    client.table("companies").update({"dsn_sync_mode": mode}).eq("id", company_id).execute()


def update_company_dsn_sync_mode_if_native(company_id: str, mode: str) -> None:
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table("companies")
            .select("dsn_sync_mode")
            .eq("id", company_id)
            .limit(1)
            .execute()
        )
        row = (resp.data or [None])[0]
        if not row:
            return
        current = (row.get("dsn_sync_mode") or "native").strip().lower()
        if current in ("", "native", None):
            client.table("companies").update({"dsn_sync_mode": mode}).eq("id", company_id).execute()
    except Exception:
        logger.exception("MAJ conditionnelle dsn_sync_mode %s échouée", company_id)
        raise


def insert_items(items: List[Dict[str, Any]]) -> int:
    if not items:
        return 0
    client = get_supabase_admin_client()

    def _insert(rows: List[Dict[str, Any]]) -> int:
        resp = client.table(ITEMS_TABLE).insert(rows).execute()
        return len(resp.data or [])

    try:
        return _insert(items)
    except Exception:
        logger.exception("Insertion dsn_import_items échouée")
        deferred_types = {"absence", "exit"}
        filtered = [row for row in items if row.get("item_type") not in deferred_types]
        if len(filtered) == len(items):
            return 0
        skipped = len(items) - len(filtered)
        logger.warning(
            "Retry insertion dsn_import_items sans absence/exit (%d items ignorés)",
            skipped,
        )
        try:
            return _insert(filtered)
        except Exception:
            logger.exception("Insertion dsn_import_items (sans absence/exit) échouée")
            return 0


#: Lignes rendues par page : PostgREST n'en rend jamais plus de 1 000 à la fois.
_PAGE_ITEMS = 1000


def list_items(batch_id: str) -> List[Dict[str, Any]]:
    """Tous les éléments du lot, page par page.

    Une seule requête s'arrêtait à 1 000 lignes (plafond PostgREST) : 95
    salariés sur 11 mois en font plus, et la validation en perdait une partie,
    au hasard (même `created_at` pour tout le lot). Tri stable par identifiant."""
    try:
        client = get_supabase_admin_client()
        lignes: List[Dict[str, Any]] = []
        debut = 0
        while True:
            page = (
                client.table(ITEMS_TABLE)
                .select("*")
                .eq("batch_id", batch_id)
                .order("created_at")
                .order("id")
                .range(debut, debut + _PAGE_ITEMS - 1)
                .execute()
                .data
                or []
            )
            lignes.extend(page)
            if len(page) < _PAGE_ITEMS:
                return lignes
            debut += _PAGE_ITEMS
    except Exception:
        logger.exception("Liste items batch %s échouée", batch_id)
        return []


def update_item(item_id: str, fields: Dict[str, Any]) -> None:
    try:
        client = get_supabase_admin_client()
        client.table(ITEMS_TABLE).update({**fields, "updated_at": _now_iso()}).eq(
            "id", item_id
        ).execute()
    except Exception:
        logger.exception("MAJ item %s échouée", item_id)


def find_group_by_siren(siren: str) -> Optional[Dict[str, Any]]:
    if not siren:
        return None
    if perimetre_courant() is not None:
        # Import d'un RH : jamais de groupe (une société créée l'est sans groupe,
        # et le groupe d'un SIREN appartient peut-être à un autre client).
        return None
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table("company_groups")
            .select("*")
            .eq("siren", siren)
            .limit(1)
            .execute()
        )
        return resp.data[0] if resp.data else None
    except Exception:
        logger.exception("Recherche groupe SIREN %s échouée", siren)
        return None


def find_company_by_siret_sans_perimetre(siret: str) -> Optional[Dict[str, Any]]:
    """La société d'un SIRET, où qu'elle soit : seul le contrôle des SIRET d'un
    import (`perimetre.verifier_les_sirets`) a besoin de savoir qu'elle existe.

    Une société de test n'est jamais trouvée par son SIRET : elle a pu prendre
    celui d'une vraie société par un dépôt (le SIRET n'y est pas unique)."""
    if not siret:
        return None
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table("companies")
            .select("*")
            .eq("siret", siret)
            .limit(50)
            .execute()
        )
        return next((c for c in resp.data or [] if not c.get("societe_de_test")), None)
    except Exception:
        logger.exception("Recherche entreprise SIRET %s échouée", siret)
        return None


def find_company_by_siret(siret: str) -> Optional[Dict[str, Any]]:
    """La société d'un SIRET. Pendant l'import d'un RH, une société hors de son
    périmètre arrête l'import (`ImportRefuse`) : aucune écriture ne peut la viser."""
    societe = find_company_by_siret_sans_perimetre(siret)
    perimetre = perimetre_courant()
    if societe and perimetre is not None and not perimetre.couvre(societe.get("id")):
        raise ImportRefuse(message_siret_d_un_autre_compte(siret))
    return societe


def find_company_by_id(company_id: str) -> Optional[Dict[str, Any]]:
    if not company_id:
        return None
    perimetre = perimetre_courant()
    if perimetre is not None and not perimetre.couvre(company_id):
        # Import d'un RH : une société d'un autre client n'existe pas pour lui
        # (ni son nom dans un message, ni comme cible).
        return None
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table("companies")
            .select("*")
            .eq("id", company_id)
            .limit(1)
            .execute()
        )
        return resp.data[0] if resp.data else None
    except Exception:
        logger.exception("Recherche entreprise id %s échouée", company_id)
        return None



def societe_est_vierge(company_id: str) -> bool:
    """Une coquille vide : ni SIRET, ni salarié, ni bulletin (dépôt dans une
    société vierge, 01/12). Une société qui a déjà son SIRET garde son identité.

    En cas d'erreur de lecture : non (on ne remplit pas une société qu'on n'a
    pas pu lire)."""
    if not company_id:
        return False
    try:
        client = get_supabase_admin_client()
        societe = client.table("companies").select("id,siret").eq("id", company_id).limit(1).execute()
        if not societe.data or str(societe.data[0].get("siret") or "").strip():
            return False
        for table in ("employees", "payslips"):
            resp = client.table(table).select("id").eq("company_id", company_id).limit(1).execute()
            if resp.data:
                return False
        return True
    except Exception:
        logger.exception("Lecture de la société %s (vierge ?) échouée", company_id)
        return False


def list_companies_for_attribution() -> List[Dict[str, Any]]:
    """
    Liste les entreprises existantes (avec leur groupe) pour proposer le
    rattachement manuel d'un import DSN. Lecture seule, super-admin.

    Sans les sociétés de test : une DSN s'y dépose depuis la société elle-même.
    """
    try:
        client = get_supabase_admin_client()
        companies = [
            c
            for c in (
                client.table("companies").select("*").order("company_name").execute()
            ).data
            or []
            if not c.get("societe_de_test")
        ]
        groups = (
            client.table("company_groups").select("id, group_name").execute()
        ).data or []
        group_names = {str(g["id"]): g.get("group_name") for g in groups}
        out: List[Dict[str, Any]] = []
        for c in companies:
            gid = str(c["group_id"]) if c.get("group_id") else None
            out.append(
                {
                    "id": str(c["id"]),
                    "company_name": c.get("company_name") or "Entreprise",
                    "siret": c.get("siret"),
                    "siren": c.get("siren"),
                    "group_id": gid,
                    "group_name": group_names.get(gid) if gid else None,
                    "is_active": c.get("is_active", True),
                }
            )
        return out
    except Exception:
        logger.exception("Liste entreprises pour rattachement échouée")
        return []


def _find_employee_by_nir_key(
    client: Any,
    nir: str,
    *,
    company_id: Optional[str] = None,
    company_ids: Optional[List[str]] = None,
) -> Optional[Dict[str, Any]]:
    """Repli tolérant à la clé NIR : la DSN émet souvent 13 chiffres, la base 15.

    On rapproche sur les 13 premiers caractères (clé de contrôle mise à part) via un
    préfixe SQL, puis on vérifie chaque candidat avec ``nir_match_key`` (les 13 premiers
    caractères identifient de façon unique une personne).
    """
    key = nir_match_key(nir)
    if not key:
        return None
    query = client.table("employees").select("*").ilike("nir", f"{key}%")
    if company_id:
        query = query.eq("company_id", company_id)
    elif company_ids is not None:
        query = query.in_("company_id", company_ids)
    resp = query.limit(5).execute()
    for row in resp.data or []:
        if nir_match_key(row.get("nir")) == key:
            return row
    return None


def find_employee_by_nir(company_id: str, nir: str) -> Optional[Dict[str, Any]]:
    if not company_id or not nir:
        return None
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table("employees")
            .select("*")
            .eq("company_id", company_id)
            .eq("nir", nir)
            .limit(1)
            .execute()
        )
        if resp.data:
            return resp.data[0]
        return _find_employee_by_nir_key(client, nir, company_id=company_id)
    except Exception:
        logger.exception("Recherche salarié NIR échouée")
        return None


def find_employee_by_nir_global(nir: str) -> Optional[Dict[str, Any]]:
    """Recherche un salarié par NIR (contrainte unique globale sur employees.nir)."""
    if not nir:
        return None
    perimetre = perimetre_courant()
    # Import d'un RH : seulement dans ses sociétés (et celles que l'import crée).
    # Un salarié d'un autre client n'est ni montré, ni mis à jour.
    societes = sorted(perimetre.societes_visibles()) if perimetre is not None else None
    if societes is not None and not societes:
        return None
    try:
        client = get_supabase_admin_client()
        query = client.table("employees").select("*").eq("nir", nir)
        if societes is not None:
            query = query.in_("company_id", societes)
        resp = query.limit(1).execute()
        if resp.data:
            return resp.data[0]
        return _find_employee_by_nir_key(client, nir, company_ids=societes)
    except Exception:
        logger.exception("Recherche salarié NIR (global) échouée")
        return None


def list_active_employees_with_nir(company_id: str) -> List[Dict[str, Any]]:
    """Salariés actifs de l'entreprise porteurs d'un NIR (réconciliation effectifs DSN)."""
    if not company_id:
        return []
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table("employees")
            .select(
                "id, first_name, last_name, nir, employment_status, "
                "contract_end_date, hire_date"
            )
            .eq("company_id", company_id)
            .not_.is_("nir", "null")
            .neq("nir", "")
            .order("last_name")
            .execute()
        )
        active_statuses = {"actif", "active"}
        return [
            dict(row)
            for row in (resp.data or [])
            if (row.get("employment_status") or "actif").lower() in active_statuses
        ]
    except Exception:
        logger.exception("Liste salariés actifs NIR échouée pour %s", company_id)
        return []


def list_active_employees_without_nir(company_id: str) -> List[Dict[str, Any]]:
    """Salariés actifs sans NIR (hors comparaison NIR, signal informatif)."""
    if not company_id:
        return []
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table("employees")
            .select("id, first_name, last_name, employment_status")
            .eq("company_id", company_id)
            .order("last_name")
            .execute()
        )
        active_statuses = {"actif", "active"}
        out: List[Dict[str, Any]] = []
        for row in resp.data or []:
            if (row.get("employment_status") or "actif").lower() not in active_statuses:
                continue
            nir = (row.get("nir") or "").strip()
            if not nir:
                out.append(dict(row))
        return out
    except Exception:
        logger.exception("Liste salariés actifs sans NIR échouée pour %s", company_id)
        return []


def list_dsn_placeholder_employees(company_id: str) -> List[Dict[str, Any]]:
    """Salariés créés via import DSN (email *.dsn-import.local), sans compte activé."""
    if not company_id:
        return []
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table("employees")
            .select("id, first_name, last_name, nir, user_id, email, employment_status")
            .eq("company_id", company_id)
            .is_("user_id", "null")
            .like("email", "%.dsn-import.local")
            .order("last_name")
            .execute()
        )
        return [dict(row) for row in (resp.data or [])]
    except Exception:
        logger.exception("Liste salariés placeholder DSN échouée pour %s", company_id)
        return []


def resolve_collective_agreement_id(idcc: str) -> Optional[str]:
    if not idcc:
        return None
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table("collective_agreements_catalog")
            .select("id")
            .eq("idcc", idcc.strip())
            .limit(1)
            .execute()
        )
        return str(resp.data[0]["id"]) if resp.data else None
    except Exception:
        logger.exception("Recherche IDCC %s échouée", idcc)
        return None


def upsert_company_collective_agreement(company_id: str, agreement_id: str) -> None:
    try:
        client = get_supabase_admin_client()
        existing = (
            client.table("company_collective_agreements")
            .select("id")
            .eq("company_id", company_id)
            .eq("collective_agreement_id", agreement_id)
            .limit(1)
            .execute()
        )
        if existing.data:
            return
        client.table("company_collective_agreements").insert(
            {"company_id": company_id, "collective_agreement_id": agreement_id}
        ).execute()
    except Exception:
        logger.exception("Assignation CC entreprise échouée")


REVOCATIONS_TABLE = "dsn_import_period_revocations"


def list_employees_with_folder(company_id: str) -> List[Dict[str, Any]]:
    """Salariés de l'entreprise disposant d'un dossier paie sur disque."""
    if not company_id:
        return []
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table("employees")
            .select("id, employee_folder_name")
            .eq("company_id", company_id)
            .not_.is_("employee_folder_name", "null")
            .neq("employee_folder_name", "")
            .execute()
        )
        return [dict(row) for row in (resp.data or [])]
    except Exception:
        logger.exception("Liste salariés avec dossier paie échouée pour %s", company_id)
        return []


def list_revoked_periods(company_id: str) -> List[str]:
    if not company_id:
        return []
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table(REVOCATIONS_TABLE)
            .select("period")
            .eq("company_id", company_id)
            .execute()
        )
        return sorted(str(row["period"]) for row in (resp.data or []) if row.get("period"))
    except Exception:
        logger.exception("Liste révocations DSN échouée pour %s", company_id)
        return []


def list_revoked_periods_by_company(company_ids: List[str]) -> Dict[str, List[str]]:
    if not company_ids:
        return {}
    try:
        client = get_supabase_admin_client()
        resp = (
            client.table(REVOCATIONS_TABLE)
            .select("company_id, period")
            .in_("company_id", company_ids)
            .execute()
        )
        out: Dict[str, List[str]] = {}
        for row in resp.data or []:
            cid = str(row.get("company_id") or "")
            period = row.get("period")
            if cid and period:
                out.setdefault(cid, []).append(str(period))
        for cid in out:
            out[cid] = sorted(set(out[cid]))
        return out
    except Exception:
        logger.exception("Liste révocations DSN par entreprise échouée")
        return {}


def upsert_period_revocation(
    company_id: str,
    period: str,
    *,
    revoked_by: Optional[str] = None,
) -> None:
    client = get_supabase_admin_client()
    payload: Dict[str, Any] = {
        "company_id": company_id,
        "period": period,
        "revoked_at": _now_iso(),
    }
    if revoked_by:
        payload["revoked_by"] = revoked_by
    client.table(REVOCATIONS_TABLE).upsert(
        payload,
        on_conflict="company_id,period",
    ).execute()


def clear_period_revocations(company_id: str, periods: List[str]) -> None:
    if not company_id or not periods:
        return
    try:
        client = get_supabase_admin_client()
        client.table(REVOCATIONS_TABLE).delete().eq("company_id", company_id).in_(
            "period", periods
        ).execute()
    except Exception:
        logger.exception(
            "Suppression révocations DSN échouée pour %s périodes %s",
            company_id,
            periods,
        )


# --- Import par un RH (E4, 30/11/2026) ---------------------------------------


def list_batches_of_uploader(
    user_id: str, limit: int = 50, statuses: Optional[List[str]] = None
) -> List[Dict[str, Any]]:
    """Les lots déposés par ce compte, les plus récents d'abord."""
    if not user_id:
        return []
    try:
        client = get_supabase_admin_client()
        q = client.table(BATCHES_TABLE).select("*").eq("uploaded_by", user_id)
        if statuses:
            q = q.in_("status", statuses)
        return q.order("created_at", desc=True).limit(limit).execute().data or []
    except Exception:
        logger.exception("Liste des lots du compte %s échouée", user_id)
        return []


def list_batches_by_sirens(
    sirens: List[str], limit: int = 50, statuses: Optional[List[str]] = None
) -> List[Dict[str, Any]]:
    """Les lots dont le SIREN est l'un de ceux-ci (candidats, à filtrer ensuite
    société par société : un SIREN couvre plusieurs établissements)."""
    if not sirens:
        return []
    try:
        client = get_supabase_admin_client()
        q = client.table(BATCHES_TABLE).select("*").in_("siren", sirens)
        if statuses:
            q = q.in_("status", statuses)
        return q.order("created_at", desc=True).limit(limit).execute().data or []
    except Exception:
        logger.exception("Liste des lots par SIREN échouée")
        return []


def list_companies_by_ids(company_ids: List[str]) -> List[Dict[str, Any]]:
    """Les sociétés de ces identifiants (rattachement proposé à un RH)."""
    if not company_ids:
        return []
    try:
        client = get_supabase_admin_client()
        return (
            client.table("companies")
            .select("id, company_name, siret, siren, group_id, is_active")
            .in_("id", company_ids)
            .order("company_name")
            .execute()
            .data
            or []
        )
    except Exception:
        logger.exception("Liste des sociétés du périmètre échouée")
        return []


def comptes_a_partager(source_company_id: str) -> List[Dict[str, Any]]:
    """Les accès de `source` qu'une société créée par l'import d'un RH reçoit :
    actifs, un par compte, hors comptes salariés (rôle « collaborateur ») — ce
    sont les salariés d'une société, pas l'équipe qui gère ses clients. La boîte
    de validation les nomme, la copie les donne : une seule liste.

    Les permissions d'un rôle personnalisé (`user_permissions`) ne suivent pas :
    un tel accès reste sans droit RH (refus par défaut de la lecture des droits).
    """
    if not source_company_id:
        return []
    client = get_supabase_admin_client()
    lignes = (
        client.table("user_company_accesses")
        .select("user_id, role, lecture_seule, is_active")
        .eq("company_id", source_company_id)
        .execute()
        .data
        or []
    )
    comptes: Dict[str, Dict[str, Any]] = {}
    for acces in lignes:
        user_id = str(acces.get("user_id") or "")
        role = acces.get("role") or "collaborateur"
        if not user_id or acces.get("is_active") is False or role == "collaborateur":
            continue
        comptes.setdefault(
            user_id,
            {"user_id": user_id, "role": role, "lecture_seule": bool(acces.get("lecture_seule"))},
        )
    return list(comptes.values())


def noms_des_comptes(user_ids: List[str]) -> List[str]:
    """« Prénom Nom » de chaque compte, dans l'ordre alphabétique."""
    if not user_ids:
        return []
    profils = (
        get_supabase_admin_client()
        .table("profiles")
        .select("id, first_name, last_name")
        .in_("id", list(user_ids))
        .execute()
        .data
        or []
    )
    par_id = {str(p.get("id")): p for p in profils}
    noms = []
    for user_id in user_ids:
        profil = par_id.get(str(user_id)) or {}
        nom = f"{profil.get('first_name') or ''} {profil.get('last_name') or ''}".strip()
        noms.append(nom or "Compte sans nom")
    return sorted(noms, key=str.lower)


def copy_company_accesses(source_company_id: str, target_company_id: str) -> int:
    """Donne à `target` les accès de `comptes_a_partager(source)` : mêmes
    utilisateurs, mêmes rôles, même consultation, jamais société principale. Un
    accès déjà présent n'est pas touché. Rend le nombre d'accès ajoutés."""
    if not source_company_id or not target_company_id:
        return 0
    client = get_supabase_admin_client()
    deja = {
        str(r.get("user_id"))
        for r in (
            client.table("user_company_accesses")
            .select("user_id")
            .eq("company_id", target_company_id)
            .execute()
            .data
            or []
        )
    }
    lignes = [
        {
            "user_id": compte["user_id"],
            "company_id": target_company_id,
            "role": compte["role"],
            "is_primary": False,
            "lecture_seule": compte["lecture_seule"],
        }
        for compte in comptes_a_partager(source_company_id)
        if compte["user_id"] not in deja
    ]
    if lignes:
        client.table("user_company_accesses").insert(lignes).execute()
    return len(lignes)


def delete_company(company_id: str) -> None:
    """Retire une société que l'import vient de créer et n'a pas pu partager
    (sans accès, personne ne la verrait, et un nouvel import serait refusé)."""
    if not company_id:
        return
    get_supabase_admin_client().table("companies").delete().eq("id", company_id).execute()


# --- Annulation d'un dépôt (V2, 02/12/2026) ------------------------------------
# Lectures et retraits de `application/annulation_depot.py`. Les lectures lèvent
# en cas d'erreur : une table illisible ne doit jamais passer pour vide.

_PAGE_IDS = 1000
_PAQUET_IDS = 200


def ids_des_lignes(table: str, company_id: str) -> List[str]:
    """Les identifiants des lignes de la société dans cette table, page par page."""
    client = get_supabase_admin_client()
    ids: List[str] = []
    debut = 0
    while True:
        page = (
            client.table(table)
            .select("id")
            .eq("company_id", company_id)
            .order("id")
            .range(debut, debut + _PAGE_IDS - 1)
            .execute()
            .data
            or []
        )
        ids.extend(str(l["id"]) for l in page if l.get("id") is not None)
        if len(page) < _PAGE_IDS:
            return ids
        debut += _PAGE_IDS


def nombre_de_lignes(table: str, company_id: str) -> int:
    """Le nombre de lignes de la société dans cette table."""
    resp = (
        get_supabase_admin_client()
        .table(table)
        .select("company_id", count="exact", head=True)
        .eq("company_id", company_id)
        .execute()
    )
    return int(resp.count or 0)


def retirer_les_lignes(table: str, company_id: str, ids: Optional[List[str]]) -> int:
    """Retire ces lignes de la société (toutes si `ids` est None). Lève si la base
    refuse (clé étrangère) : l'appelant réessaie après les autres tables."""
    client = get_supabase_admin_client()
    if ids is None:
        resp = client.table(table).delete().eq("company_id", company_id).execute()
        return len(resp.data or [])
    retirees = 0
    for i in range(0, len(ids), _PAQUET_IDS):
        resp = (
            client.table(table)
            .delete()
            .eq("company_id", company_id)
            .in_("id", ids[i : i + _PAQUET_IDS])
            .execute()
        )
        retirees += len(resp.data or [])
    return retirees


def retirer_par_salarie(table: str, employee_ids: List[str]) -> None:
    """Lignes d'une table sans `company_id`, rattachées aux salariés retirés."""
    client = get_supabase_admin_client()
    for i in range(0, len(employee_ids), _PAQUET_IDS):
        client.table(table).delete().in_("employee_id", employee_ids[i : i + _PAQUET_IDS]).execute()


#: Ce qu'une annulation ne défait jamais : la paie faite dans Martine.
TABLES_DE_PAIE = (
    "payslips",
    "dsn_transmissions",
    "monthly_inputs",
    "salary_advances",
    "salary_seizures",
    "employee_loans",
)


def lignes_de_paie(company_id: str) -> Dict[str, int]:
    """Le nombre de lignes de la société dans chaque table de paie (gardes)."""
    return {table: nombre_de_lignes(table, company_id) for table in TABLES_DE_PAIE}


#: Le statut d'un bulletin pas encore validé (`payslips.status`).
BULLETIN_BROUILLON = "brouillon"


def bulletins_de_la_societe(company_id: str) -> List[Dict[str, Any]]:
    """Les bulletins de la société : identifiant, salarié, statut. Lève en cas
    d'erreur (une lecture ratée ne doit jamais faire passer un bulletin validé
    pour un brouillon)."""
    client = get_supabase_admin_client()
    lignes: List[Dict[str, Any]] = []
    debut = 0
    while True:
        page = (
            client.table("payslips")
            .select("id, employee_id, status")
            .eq("company_id", company_id)
            .order("id")
            .range(debut, debut + _PAGE_IDS - 1)
            .execute()
            .data
            or []
        )
        lignes.extend(page)
        if len(page) < _PAGE_IDS:
            return lignes
        debut += _PAGE_IDS


def retirer_les_brouillons(company_id: str, ids: List[str]) -> int:
    """Retire ces bulletins s'ils sont encore en brouillon : un bulletin validé
    entre-temps reste (la garde suivante le voit et refuse)."""
    client = get_supabase_admin_client()
    retires = 0
    for i in range(0, len(ids), _PAQUET_IDS):
        resp = (
            client.table("payslips")
            .delete()
            .eq("company_id", company_id)
            .eq("status", BULLETIN_BROUILLON)
            .in_("id", ids[i : i + _PAQUET_IDS])
            .execute()
        )
        retires += len(resp.data or [])
    return retires


def salaries_de_la_societe(company_id: str) -> List[Dict[str, Any]]:
    """Les fiches de la société : identifiant, nom, compte, dossier sur le disque."""
    client = get_supabase_admin_client()
    lignes: List[Dict[str, Any]] = []
    debut = 0
    while True:
        page = (
            client.table("employees")
            .select("id, user_id, employee_folder_name, first_name, last_name")
            .eq("company_id", company_id)
            .order("id")
            .range(debut, debut + _PAGE_IDS - 1)
            .execute()
            .data
            or []
        )
        lignes.extend(page)
        if len(page) < _PAGE_IDS:
            return lignes
        debut += _PAGE_IDS


def salaries_du_dossier(folder_name: str) -> List[str]:
    """Les fiches, toutes sociétés, qui écrivent dans ce dossier du disque
    (`NOM_Prenom` : deux homonymes de deux sociétés le partagent)."""
    if not folder_name:
        return []
    lignes = (
        get_supabase_admin_client()
        .table("employees")
        .select("id")
        .eq("employee_folder_name", folder_name)
        .execute()
        .data
        or []
    )
    return [str(l["id"]) for l in lignes if l.get("id")]


def acces_de_la_societe(company_id: str) -> List[Dict[str, Any]]:
    """Les accès à la société (tous les comptes)."""
    return (
        get_supabase_admin_client()
        .table("user_company_accesses")
        .select("user_id, role")
        .eq("company_id", company_id)
        .execute()
        .data
        or []
    )


def email_du_compte(user_id: str) -> Optional[str]:
    """L'adresse du compte de connexion ; None si le compte n'existe plus.
    Lève si le service des comptes ne répond pas."""
    try:
        reponse = get_supabase_admin_client().auth.admin.get_user_by_id(user_id)
    except Exception as exc:  # noqa: BLE001
        if "not found" in str(exc).lower() or "user_not_found" in str(exc).lower():
            return None
        raise
    compte = getattr(reponse, "user", None) or reponse
    return getattr(compte, "email", None) or ""


def supprimer_le_compte_de_connexion(user_id: str) -> None:
    """Supprime le compte de connexion (déjà absent : rien à faire)."""
    try:
        get_supabase_admin_client().auth.admin.delete_user(user_id)
    except Exception as exc:  # noqa: BLE001
        if "not found" not in str(exc).lower() and "user_not_found" not in str(exc).lower():
            raise


#: Ce que `retirer_le_compte_importe` a fait du compte.
COMPTE_SUPPRIME = "supprime"
COMPTE_GARDE_ACCES_AILLEURS = "acces_ailleurs"
COMPTE_GARDE_ADRESSE_REELLE = "adresse_reelle"


def retirer_le_compte_importe(user_id: str, company_id: str) -> str:
    """Retire l'accès et les droits d'un compte créé par l'import ; s'il n'a plus
    d'accès ailleurs, son profil et son compte de connexion aussi.

    L'adresse est relue juste avant : un compte activé entre-temps à une vraie
    adresse n'est pas touché (`COMPTE_GARDE_ADRESSE_REELLE`)."""
    from app.modules.employees.domain.rules import DSN_IMPORT_AUTH_EMAIL_DOMAIN

    email = email_du_compte(user_id)
    if email is not None and not str(email).strip().lower().endswith(f"@{DSN_IMPORT_AUTH_EMAIL_DOMAIN}"):
        return COMPTE_GARDE_ADRESSE_REELLE
    client = get_supabase_admin_client()
    client.table("user_permissions").delete().eq("user_id", user_id).eq("company_id", company_id).execute()
    client.table("user_company_accesses").delete().eq("user_id", user_id).eq("company_id", company_id).execute()
    ailleurs = (
        client.table("user_company_accesses").select("company_id").eq("user_id", user_id).limit(1).execute().data
        or []
    )
    if ailleurs:
        return COMPTE_GARDE_ACCES_AILLEURS
    client.table("profiles").delete().eq("id", user_id).execute()
    supprimer_le_compte_de_connexion(user_id)
    return COMPTE_SUPPRIME


def chemins_des_documents(table: str, colonne: str, company_id: str, ids: List[str]) -> List[str]:
    """Les chemins de stockage des documents de ces lignes (sorties, documents générés)."""
    if not ids:
        return []
    client = get_supabase_admin_client()
    chemins: List[str] = []
    for i in range(0, len(ids), _PAQUET_IDS):
        lignes = (
            client.table(table)
            .select(f"id, {colonne}")
            .eq("company_id", company_id)
            .in_("id", ids[i : i + _PAQUET_IDS])
            .execute()
            .data
            or []
        )
        chemins.extend(str(l[colonne]) for l in lignes if l.get(colonne))
    return chemins


def fichiers_du_dossier(bucket: str, prefixe: str) -> List[str]:
    """Les fichiers d'un dossier du stockage, sous-dossiers compris."""
    stockage = get_supabase_admin_client().storage.from_(bucket)
    fichiers: List[str] = []
    pile = [prefixe.strip("/")]
    while pile:
        dossier = pile.pop()
        debut = 0
        while True:
            entrees = stockage.list(dossier, {"limit": 100, "offset": debut}) or []
            for entree in entrees:
                nom = entree.get("name")
                if not nom:
                    continue
                chemin = f"{dossier}/{nom}"
                # Un dossier n'a pas d'identifiant ; un fichier en a un.
                (fichiers if entree.get("id") else pile).append(chemin)
            if len(entrees) < 100:
                break
            debut += 100
    return fichiers


def retirer_les_fichiers(bucket: str, chemins: List[str]) -> int:
    """Retire ces fichiers du stockage, par paquets de 100."""
    stockage = get_supabase_admin_client().storage.from_(bucket)
    for i in range(0, len(chemins), 100):
        stockage.remove(chemins[i : i + 100])
    return len(chemins)


def restaurer_l_identite(company_id: str, colonnes: Dict[str, Any], *, societe_de_test: bool = False) -> None:
    """Remet ces colonnes de `companies` (l'identité d'avant le dépôt). Pour une
    réinitialisation (`societe_de_test`), seulement si la société porte encore la
    marque : sinon rien n'est écrit et `RuntimeError`."""
    requete = get_supabase_admin_client().table("companies").update(colonnes).eq("id", company_id)
    if societe_de_test:
        if not requete.eq("societe_de_test", True).execute().data:
            raise RuntimeError("la société n'est plus une société de test : identité non vidée")
        return
    requete.execute()


def lots_valides_et_leurs_societes(limit: int = 500) -> List[Dict[str, Any]]:
    """Les lots validés, réduits à ce qui dit où ils ont écrit : ni aperçu, ni
    éléments (un aperçu porte tous les salariés du lot). Lève en cas d'erreur."""
    lignes = (
        get_supabase_admin_client()
        .table(BATCHES_TABLE)
        .select(
            "id, created_at, cible:summary->>target_company_id, "
            "rapport_cible:summary->commit_report->>target_company_id, "
            "remplie:summary->commit_report->societe_remplie->>company_id, "
            "creees:summary->commit_report->companies, "
            "annulation:summary->annulation, "
            "photo:summary->photo_avant_depot->>company_id, "
            "valide_le:summary->>valide_le, "
            "mode:summary->>import_mode, "
            "reinitialisees:summary->societes_reinitialisees"
        )
        .eq("status", "committed")
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
        .data
        or []
    )
    return [
        {
            "id": l.get("id"),
            "created_at": l.get("created_at"),
            "summary": {
                "target_company_id": l.get("cible"),
                "annulation": l.get("annulation"),
                "valide_le": l.get("valide_le"),
                "import_mode": l.get("mode"),
                "societes_reinitialisees": l.get("reinitialisees") or [],
                # Seulement la société de la photo : de quoi savoir s'il s'annule.
                **({"photo_avant_depot": {"company_id": l.get("photo")}} if l.get("photo") else {}),
                "commit_report": {
                    "target_company_id": l.get("rapport_cible"),
                    "societe_remplie": {"company_id": l.get("remplie")},
                    "companies": l.get("creees") if isinstance(l.get("creees"), dict) else {},
                },
            },
        }
        for l in lignes
    ]



def lire_le_lot(batch_id: str) -> Optional[Dict[str, Any]]:
    """Le lot, ou None s'il n'existe pas. Lève si la base ne répond pas : une
    écriture fondée sur un lot mal lu effacerait son résumé (photo comprise)."""
    resp = get_supabase_admin_client().table(BATCHES_TABLE).select("*").eq("id", batch_id).limit(1).execute()
    return resp.data[0] if resp.data else None


def maj_du_lot_si_inchange(batch_id: str, champs: Dict[str, Any], maj_le: Optional[str]) -> bool:
    """Écrit ces champs seulement si le lot n'a pas changé depuis sa lecture
    (`updated_at` lu) ; rend faux si une autre écriture est passée entre-temps."""
    requete = (
        get_supabase_admin_client()
        .table(BATCHES_TABLE)
        .update({**champs, "updated_at": _now_iso()})
        .eq("id", batch_id)
    )
    requete = requete.eq("updated_at", maj_le) if maj_le else requete.is_("updated_at", "null")
    return bool(requete.execute().data)


def equipes_avec_des_droits(company_id: str, team_ids: List[str], sauf_comptes: List[str]) -> List[str]:
    """Parmi ces équipes, celles qui portent des droits (`user_permission_team_scopes`)
    d'un compte qui n'est pas parmi `sauf_comptes` : les retirer emporterait ses droits."""
    if not team_ids:
        return []
    client = get_supabase_admin_client()
    portees = (
        client.table("user_permission_team_scopes")
        .select("team_id, user_permission_id")
        .eq("company_id", company_id)
        .in_("team_id", team_ids)
        .execute()
        .data
        or []
    )
    droits = sorted({str(p["user_permission_id"]) for p in portees if p.get("user_permission_id")})
    if not droits:
        return []
    titulaires = {
        str(d["id"]): str(d.get("user_id") or "")
        for d in (
            client.table("user_permissions").select("id, user_id").in_("id", droits).execute().data or []
        )
    }
    exclus = set(sauf_comptes)
    return sorted(
        {
            str(p["team_id"])
            for p in portees
            if titulaires.get(str(p.get("user_permission_id")), "") not in exclus
        }
    )


def elements_du_lot(batch_id: str) -> List[Dict[str, Any]]:
    """Les éléments du lot, page par page, comme `list_items`, mais une lecture
    ratée lève : elle ne doit jamais faire passer les salariés du dépôt pour des
    salariés créés à la main."""
    client = get_supabase_admin_client()
    lignes: List[Dict[str, Any]] = []
    debut = 0
    while True:
        page = (
            client.table(ITEMS_TABLE)
            .select("id, item_type, target_id, status")
            .eq("batch_id", batch_id)
            .order("id")
            .range(debut, debut + _PAGE_ITEMS - 1)
            .execute()
            .data
            or []
        )
        lignes.extend(page)
        if len(page) < _PAGE_ITEMS:
            return lignes
        debut += _PAGE_ITEMS


def verrous_de_generation_actifs(employee_ids: List[str]) -> int:
    """Le nombre de générations de bulletin en cours (verrous non expirés) pour ces
    salariés. Lève si la base ne répond pas."""
    if not employee_ids:
        return 0
    client = get_supabase_admin_client()
    maintenant = _now_iso()
    actifs = 0
    for i in range(0, len(employee_ids), _PAQUET_IDS):
        actifs += len(
            client.table("payslip_generation_locks")
            .select("employee_id")
            .in_("employee_id", employee_ids[i : i + _PAQUET_IDS])
            .gt("locked_until", maintenant)
            .execute()
            .data
            or []
        )
    return actifs


# --- Réinitialiser une société de test (02/12/2026) ------------------------------


def lire_la_societe(company_id: str) -> Optional[Dict[str, Any]]:
    """La société, ou None si elle n'existe pas. Lève si la base ne répond pas
    (`find_company_by_id` rend None : une marque écrite sur une société mal lue
    effacerait ses réglages)."""
    resp = get_supabase_admin_client().table("companies").select("*").eq("id", company_id).limit(1).execute()
    return resp.data[0] if resp.data else None


def maj_de_la_societe_si_inchangee(company_id: str, champs: Dict[str, Any], maj_le: Optional[str]) -> bool:
    """Écrit ces colonnes d'une société de test seulement si elle n'a pas changé
    depuis sa lecture (`updated_at` lu) et porte encore la marque ; rend faux sinon."""
    requete = (
        get_supabase_admin_client()
        .table("companies")
        .update({**champs, "updated_at": _now_iso()})
        .eq("id", company_id)
        .eq("societe_de_test", True)
    )
    requete = requete.eq("updated_at", maj_le) if maj_le else requete.is_("updated_at", "null")
    return bool(requete.execute().data)


def lots_et_leurs_societes(limit: int = 2000) -> List[Dict[str, Any]]:
    """Tous les lots (tout statut), réduits à ce qui dit où ils ont écrit ou
    voulaient écrire. Lève en cas d'erreur."""
    lignes = (
        get_supabase_admin_client()
        .table(BATCHES_TABLE)
        .select(
            "id, status, created_at, updated_at, cible:summary->>target_company_id, "
            "rapport_cible:summary->commit_report->>target_company_id, "
            "remplie:summary->commit_report->societe_remplie->>company_id, "
            "creees:summary->commit_report->companies, "
            "a_remplir:summary->remplit_la_societe_active->>company_id, "
            "resolus:summary->sirets_resolus, "
            "photo:summary->photo_avant_depot->>company_id, "
            "nom_avant:summary->photo_avant_depot->identite->>company_name, "
            "photo_prise_le:summary->photo_avant_depot->>prise_le, "
            "reinitialisees:summary->societes_reinitialisees"
        )
        .order("created_at", desc=True)
        .limit(limit)
        .execute()
        .data
        or []
    )
    return [
        {
            "id": l.get("id"),
            "status": l.get("status"),
            "created_at": l.get("created_at"),
            "updated_at": l.get("updated_at"),
            "summary": {
                "target_company_id": l.get("cible"),
                "societes_reinitialisees": l.get("reinitialisees") or [],
                "remplit_la_societe_active": {"company_id": l.get("a_remplir")},
                "sirets_resolus": l.get("resolus") if isinstance(l.get("resolus"), dict) else {},
                **(
                    {
                        "photo_avant_depot": {
                            "company_id": l.get("photo"),
                            "prise_le": l.get("photo_prise_le"),
                            "identite": {"company_name": l.get("nom_avant")},
                        }
                    }
                    if l.get("photo")
                    else {}
                ),
                "commit_report": {
                    "target_company_id": l.get("rapport_cible"),
                    "societe_remplie": {"company_id": l.get("remplie")},
                    "companies": l.get("creees") if isinstance(l.get("creees"), dict) else {},
                },
            },
        }
        for l in lignes
    ]


def retirer_l_acces_du_salarie(user_id: str, company_id: str, roles_gardes: List[str]) -> bool:
    """Retire l'accès à cette société (et les droits qui y sont) d'un compte dont
    la fiche est partie, sauf s'il y a l'un des `roles_gardes` (RH, administrateur,
    expert-comptable) ; le compte lui-même reste. Rend vrai si l'accès est parti."""
    client = get_supabase_admin_client()
    retires = (
        client.table("user_company_accesses")
        .delete()
        .eq("user_id", user_id)
        .eq("company_id", company_id)
        .not_.in_("role", list(roles_gardes))
        .execute()
        .data
        or []
    )
    if not retires:
        return False
    client.table("user_permissions").delete().eq("user_id", user_id).eq("company_id", company_id).execute()
    return True


def retirer_les_lots(batch_ids: List[str]) -> int:
    """Retire ces lots de l'historique (leurs éléments partent avec eux)."""
    client = get_supabase_admin_client()
    retires = 0
    for i in range(0, len(batch_ids), _PAQUET_IDS):
        paquet = batch_ids[i : i + _PAQUET_IDS]
        client.table(ITEMS_TABLE).delete().in_("batch_id", paquet).execute()
        resp = client.table(BATCHES_TABLE).delete().in_("id", paquet).execute()
        retires += len(resp.data or [])
    return retires


def noter_la_societe_reinitialisee(batch_id: str, company_id: str) -> None:
    """Un lot qui a aussi écrit ailleurs reste dans l'historique : il ne compte
    plus pour cette société (`summary.societes_reinitialisees`)."""
    for _ in range(3):
        lot = lire_le_lot(batch_id)
        if not lot:
            return
        summary = dict(lot.get("summary") or {})
        deja = [str(c) for c in summary.get("societes_reinitialisees") or []]
        if company_id in deja:
            return
        summary["societes_reinitialisees"] = [*deja, company_id]
        if maj_du_lot_si_inchange(batch_id, {"summary": summary}, lot.get("updated_at")):
            return
    raise RuntimeError("le dépôt change sans cesse : société réinitialisée non notée")


def a_un_acces_ailleurs(user_id: str, company_id: str) -> bool:
    """Le compte a-t-il un accès à une autre société ? (il sera gardé, l'accès à
    celle-ci seul retiré). Lève si la base ne répond pas."""
    lignes = (
        get_supabase_admin_client()
        .table("user_company_accesses")
        .select("company_id")
        .eq("user_id", user_id)
        .neq("company_id", company_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    return bool(lignes)
