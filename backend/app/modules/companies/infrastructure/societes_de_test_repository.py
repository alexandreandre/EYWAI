"""Accès base des sociétés de test (tables companies et user_company_accesses)."""

from __future__ import annotations

from typing import Any

from app.core.database import supabase

COLONNES = "id, company_name, is_active, group_id, societe_de_test, societe_de_test_creee_par"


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


def supprimer_societe_de_test(company_id: str) -> bool:
    """Une seule instruction DELETE, donc atomique.

    Les tables rattachées en cascade (accès, réglages, journaux d'import…) partent
    avec la société. Une ligne rattachée sans cascade (salarié, bulletin, ticket de
    support, profil) fait échouer l'instruction entière : rien n'est supprimé.
    Le filtre sur la marque interdit, ici aussi, de supprimer une vraie société.
    """
    reponse = (
        supabase.table("companies")
        .delete()
        .eq("id", company_id)
        .eq("societe_de_test", True)
        .execute()
    )
    return bool(reponse.data)
