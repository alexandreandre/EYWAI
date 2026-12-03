"""Accès base des sociétés de test (tables companies et user_company_accesses)."""

from __future__ import annotations

from typing import Any

from postgrest.exceptions import APIError

from app.core.database import supabase
from app.core.logging import get_logger

logger = get_logger("modules.companies.infrastructure.societes_de_test")

COLONNES = (
    "id, company_name, is_active, group_id, logo_url, societe_de_test, societe_de_test_creee_par"
)

#: Refus attendus de `supprimer_societe_de_test` (migration 20261203000000) : pas une
#: société de test, DSN envoyée, salariés ou bulletins, ligne rattachée sans cascade,
#: fonction absente (migration non appliquée). Toute autre erreur (réseau…) remonte.
CODES_ATTENDUS = frozenset({"MTS01", "MTS02", "MTS03", "23503", "PGRST202", "42883"})


class RefusDeLaBase(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def compter_creees_par(user_id: str) -> int:
    """Sociétés de test créées en libre-service par ce compte (actives ou non)."""
    reponse = (
        supabase.table("companies")
        .select("id", count="exact")
        .eq("societe_de_test_creee_par", str(user_id))
        .execute()
    )
    if reponse.count is not None:
        return int(reponse.count)
    return len(reponse.data or [])


def inserer_societe(ligne: dict[str, Any]) -> dict[str, Any]:
    reponse = supabase.table("companies").insert(ligne).execute()
    if not reponse.data:
        raise RuntimeError("La société de test n'a pas été créée.")
    return reponse.data[0]


def inserer_acces(ligne: dict[str, Any]) -> dict[str, Any]:
    reponse = supabase.table("user_company_accesses").insert(ligne).execute()
    if not reponse.data:
        raise RuntimeError("L'accès à la société de test n'a pas été créé.")
    return reponse.data[0]


def lire_societe(company_id: str) -> dict[str, Any] | None:
    reponse = (
        supabase.table("companies").select(COLONNES).eq("id", company_id).limit(1).execute()
    )
    return (reponse.data or [None])[0]


def a_des_lignes(table: str, company_id: str) -> bool:
    """Au moins une ligne de cette table rattachée à la société."""
    reponse = (
        supabase.table(table).select("id").eq("company_id", company_id).limit(1).execute()
    )
    return bool(reponse.data)


def supprimer_societe_de_test(company_id: str) -> str:
    """La fonction SQL `supprimer_societe_de_test`, en une transaction : elle vérifie la
    marque, refuse une DSN envoyée, des salariés ou des bulletins, détache les profils,
    retire tickets, tables sans clé étrangère et lots de dépôt qui ne visent qu'elle.

    Lève `RefusDeLaBase` pour un refus attendu ; toute autre erreur remonte telle quelle."""
    try:
        reponse = supabase.rpc(
            "supprimer_societe_de_test", {"p_company_id": str(company_id)}
        ).execute()
    except APIError as exc:
        code = str(getattr(exc, "code", "") or "")
        if code in CODES_ATTENDUS:
            raise RefusDeLaBase(code, str(getattr(exc, "message", "") or exc)) from exc
        raise
    return str(reponse.data or "")


def retirer_la_societe_creee(company_id: str) -> bool:
    """Retire une société de test qui vient d'être créée (accès du créateur en échec).

    Une seule instruction DELETE, filtrée sur la marque : jamais une vraie société.
    """
    reponse = (
        supabase.table("companies")
        .delete()
        .eq("id", company_id)
        .eq("societe_de_test", True)
        .execute()
    )
    return bool(reponse.data)
