"""Dépendances FastAPI import DSN."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Query, status

from app.core.database import supabase
from app.core.security import get_current_user
from app.modules.companies.application.service import resolve_company_id_for_user
from app.modules.dsn_import.application.perimetre import (
    MESSAGE_SANS_DROIT,
    MESSAGE_SOCIETE_CIBLE_HORS_PERIMETRE,
    ROLES_QUI_IMPORTENT,
    PerimetreImport,
    perimetre_de_l_utilisateur,
)
from app.modules.dsn_import.infrastructure import repository as repo
from app.shared.infrastructure import societe_de_test as marque


async def verify_super_admin(current_user=Depends(get_current_user)) -> dict:
    try:
        result = (
            supabase.table("super_admins")
            .select("*")
            .eq("user_id", current_user.id)
            .eq("is_active", True)
            .execute()
        )
        if not result.data:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Accès refusé : super administrateur requis",
            )
        return result.data[0]
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Erreur lors de la vérification : {e}",
        ) from e


async def verify_super_admin_or_company_access(
    company_id: str = Query(..., description="Identifiant entreprise"),
    current_user=Depends(get_current_user),
) -> dict:
    """Super-admin ou utilisateur RH avec accès à l'entreprise."""
    try:
        result = (
            supabase.table("super_admins")
            .select("*")
            .eq("user_id", current_user.id)
            .eq("is_active", True)
            .execute()
        )
        if result.data:
            return {"role": "super_admin", "company_id": company_id}
    except Exception:
        pass

    active = resolve_company_id_for_user(current_user)
    target = company_id or active
    if not target:
        raise HTTPException(status_code=400, detail="Aucune entreprise spécifiée")
    if not current_user.has_access_to_company(target):
        raise HTTPException(status_code=403, detail="Accès non autorisé pour cette entreprise")
    company = repo.find_company_by_id(target)
    if not company:
        raise HTTPException(status_code=404, detail="Entreprise introuvable")
    return {"role": "company_user", "company_id": target, "company": company}


async def verify_dsn_importer(current_user=Depends(get_current_user)) -> PerimetreImport:
    """Super admin (partout, comme avant) ou RH / administrateur de sa société active.

    Rend le périmètre de l'import : les sociétés où le compte importe, et sa
    société active, dont une société créée par l'import recevra les accès.
    """
    perimetre = perimetre_de_l_utilisateur(current_user)
    if perimetre is None:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=MESSAGE_SANS_DROIT)
    # Société active de test : le dépôt va dans elle seule, super admin compris.
    active = str(current_user.active_company_id or "")
    if active and marque.est_societe_de_test(active):
        perimetre.societe_de_test = active
    return perimetre


def verifier_l_acces_import(current_user, company_id) -> None:
    """Une société envoyée par l'écran (rattachement, activation d'un salarié) :
    le compte doit y être RH ou administrateur, sinon refus avant tout travail."""
    if not company_id or current_user.is_platform_admin:
        return
    acces = next(
        (a for a in current_user.accessible_companies if a.company_id == str(company_id)),
        None,
    )
    if (
        current_user.get_role_in_company(str(company_id)) not in ROLES_QUI_IMPORTENT
        or acces is None
        or acces.lecture_seule
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail=MESSAGE_SOCIETE_CIBLE_HORS_PERIMETRE
        )
