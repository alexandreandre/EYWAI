"""
Schémas de réponse du module users (définitions canoniques).

Migrés depuis schemas/user.py — comportement identique.
Compatibilité : schemas.user réexporte depuis ce module.
"""

import logging
from datetime import datetime
from typing import Any, List, Optional

from pydantic import BaseModel, computed_field, model_validator


class CompanyAccess(BaseModel):
    """Représente l'accès d'un utilisateur à une entreprise"""

    company_id: str
    company_name: str
    role: str  # admin, rh, collaborateur, collaborateur_rh, custom
    is_primary: bool
    # Rôle `custom` uniquement : ses droits ne viennent pas de son nom mais de
    # ses permissions, qui se lisent en base. L'information est résolue une fois,
    # à la construction de l'utilisateur (app/core/security.py), pour que
    # `has_rh_access_in_company` puisse répondre juste sans accès base.
    # `None` = non résolu ; l'accès est alors refusé (fail-closed).
    has_rh_permissions: Optional[bool] = None
    # Accès en consultation : voit tout ce que son rôle voit, ne modifie rien
    # (colonne user_company_accesses.lecture_seule, app/core/consultation.py).
    lecture_seule: bool = False
    siret: Optional[str] = None
    logo_url: Optional[str] = None
    logo_scale: Optional[float] = 1.0
    group_id: Optional[str] = None
    group_name: Optional[str] = None
    group_logo_url: Optional[str] = None
    group_logo_scale: Optional[float] = 1.0
    # Société fictive d'essai (companies.societe_de_test), et le compte qui l'a
    # créée en libre-service (vide pour celles créées par nos scripts).
    societe_de_test: bool = False
    societe_de_test_creee_par: Optional[str] = None

    class Config:
        json_schema_extra = {
            "example": {
                "company_id": "550e8400-e29b-41d4-a716-446655440000",
                "company_name": "Ma Société SARL",
                "role": "admin",
                "is_primary": True,
                "siret": "12345678901234",
                "logo_url": None,
                "logo_scale": 1.0,
                "group_id": None,
                "group_name": None,
                "group_logo_url": None,
                "group_logo_scale": 1.0,
            }
        }


class User(BaseModel):
    """
    Modèle utilisateur étendu pour le système multi-entreprises.

    Un utilisateur peut avoir accès à plusieurs entreprises avec des rôles différents.
    L'entreprise active (active_company_id) détermine le contexte de travail actuel.
    """

    id: str
    email: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_platform_admin: bool = False
    is_group_admin: bool = False
    must_change_password: bool = False

    # Multi-entreprises
    accessible_companies: List[CompanyAccess] = []
    active_company_id: Optional[str] = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_platform_admin(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if "is_super_admin" in data:
                if "is_platform_admin" not in data:
                    data["is_platform_admin"] = data["is_super_admin"]
                data.pop("is_super_admin", None)
        return data

    @computed_field
    @property
    def is_super_admin(self) -> bool:
        """@deprecated Utiliser is_platform_admin."""
        return self.is_platform_admin

    @computed_field
    @property
    def role(self) -> str:
        """
        Retourne le rôle de l'utilisateur pour l'entreprise active.
        Permet la compatibilité avec l'ancien code qui utilise user.role.
        """
        if self.is_platform_admin:
            return "admin"

        if not self.active_company_id:
            # Si pas d'entreprise active, retourner le rôle de l'entreprise primaire
            for access in self.accessible_companies:
                if access.is_primary:
                    return access.role
            # Si aucune entreprise primaire, retourner le premier rôle
            if self.accessible_companies:
                return self.accessible_companies[0].role
            return "collaborateur"  # Fallback

        # Retourner le rôle pour l'entreprise active
        for access in self.accessible_companies:
            if access.company_id == self.active_company_id:
                return access.role

        return "collaborateur"  # Fallback

    @computed_field
    @property
    def consultation(self) -> bool:
        """Compte en consultation : le serveur lui refuse toute modification.

        Un seul accès en consultation suffit : un `company_id` passé en paramètre
        pourrait sinon viser une autre société du compte.
        """
        if self.is_platform_admin:
            return False
        return any(acces.lecture_seule for acces in self.accessible_companies)

    @computed_field
    @property
    def company_id(self) -> Optional[str]:
        """
        Retourne l'ID de l'entreprise active.
        Propriété pour compatibilité avec l'ancien code.
        """
        return self.active_company_id

    def has_access_to_company(self, company_id: str) -> bool:
        """Vérifie si l'utilisateur a accès à une entreprise"""
        if self.is_platform_admin:
            return True
        return any(
            access.company_id == company_id for access in self.accessible_companies
        )

    def get_role_in_company(self, company_id: str) -> Optional[str]:
        """Retourne le rôle de l'utilisateur dans une entreprise spécifique"""
        if self.is_platform_admin:
            return "admin"

        for access in self.accessible_companies:
            if access.company_id == company_id:
                return access.role
        return None

    def is_admin_in_company(self, company_id: str) -> bool:
        """Vérifie si l'utilisateur est admin dans une entreprise"""
        if self.is_platform_admin:
            return True
        return self.get_role_in_company(company_id) == "admin"

    def is_rh_in_company(self, company_id: str) -> bool:
        """Vérifie si l'utilisateur est RH dans une entreprise"""
        role = self.get_role_in_company(company_id)
        return role == "rh"

    def is_collaborateur_rh_in_company(self, company_id: str) -> bool:
        """Vérifie si l'utilisateur est collaborateur_rh dans une entreprise"""
        return self.get_role_in_company(company_id) == "collaborateur_rh"

    def has_rh_access_in_company(self, company_id: str) -> bool:
        """
        Vérifie si l'utilisateur a accès RH dans une entreprise.
        Inclut: admin, rh, collaborateur_rh, et custom avec permissions RH.

        Le cas `custom` renvoyait autrefois `False` en toutes circonstances, à
        charge pour l'appelant de compléter le contrôle avec
        `has_any_rh_permission()`. Ce contrat tacite était oublié par 123 appels
        sur 127 — y compris par le service d'access control lui-même. Résultat :
        cinq directeurs et responsables de sites, dont 100 % des permissions
        sont de niveau RH, auraient été refusés sur presque toute l'application.

        L'accès RH d'un rôle `custom` est désormais résolu une seule fois, à la
        construction de l'utilisateur, et porté par `CompanyAccess`. La méthode
        redevient donc exacte pour tous ses appelants, sans qu'aucun n'ait à
        savoir que le cas existe.
        """
        if self.is_platform_admin:
            return True
        acces = self._get_access(company_id)
        if acces is None:
            return False
        if acces.role in ("admin", "rh", "collaborateur_rh"):
            return True
        if acces.role == "custom":
            if acces.has_rh_permissions is None:
                # Non résolu : on refuse, mais on le DIT. C'est le silence qui a
                # rendu le défaut d'origine indétectable pendant si longtemps.
                # Un utilisateur construit hors de `get_current_user` tomberait
                # ici — le message donne alors directement la piste.
                logging.getLogger(__name__).warning(
                    "Accès RH refusé pour un rôle custom non résolu "
                    "(utilisateur=%s, entreprise=%s). L'utilisateur a-t-il été "
                    "construit hors de get_current_user ?",
                    self.id,
                    company_id,
                )
                return False
            return acces.has_rh_permissions
        return False

    def _get_access(self, company_id: str) -> Optional[CompanyAccess]:
        """Accès de l'utilisateur à une entreprise, ou None."""
        for access in self.accessible_companies:
            if access.company_id == company_id:
                return access
        return None

    class Config:
        json_schema_extra = {
            "example": {
                "id": "550e8400-e29b-41d4-a716-446655440000",
                "email": "user@example.com",
                "first_name": "Jean",
                "last_name": "Dupont",
                "is_platform_admin": False,
                "is_group_admin": False,
                "accessible_companies": [
                    {
                        "company_id": "660e8400-e29b-41d4-a716-446655440001",
                        "company_name": "Société A",
                        "role": "admin",
                        "is_primary": True,
                    },
                    {
                        "company_id": "660e8400-e29b-41d4-a716-446655440002",
                        "company_name": "Société B",
                        "role": "rh",
                        "is_primary": False,
                    },
                ],
                "active_company_id": "660e8400-e29b-41d4-a716-446655440001",
            }
        }


class UserSimple(BaseModel):
    """Modèle simplifié pour compatibilité avec l'ancien code"""

    id: str
    email: Optional[str] = None
    role: str
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    is_platform_admin: bool = False

    @computed_field
    @property
    def is_super_admin(self) -> bool:
        return self.is_platform_admin


class UserDetail(BaseModel):
    """Modèle détaillé pour affichage d'un utilisateur"""

    id: str
    email: str
    first_name: str
    last_name: str
    job_title: Optional[str] = None
    company_id: str
    role: str
    role_template_name: Optional[str] = (
        None  # Nom du template de rôle pour les rôles custom
    )
    created_at: Optional[datetime] = None
    can_edit: bool = (
        False  # Indique si l'utilisateur courant peut modifier cet utilisateur
    )

    class Config:
        from_attributes = True


__all__ = [
    "CompanyAccess",
    "User",
    "UserDetail",
    "UserSimple",
]
