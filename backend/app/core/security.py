"""
Logique transverse de sécurité : authentification, contexte utilisateur et entreprise.

Contenu :
- get_current_user : validation JWT, chargement profil + accès multi-entreprises, entreprise active.
- get_current_user_role : dépendance dérivée (rôle pour l'entreprise active).
- oauth2_scheme : schéma OAuth2 pour extraction du token.

Les permissions métier spécifiques (vérifications par module) restent dans les routers
ou seront migrées plus tard dans les modules. Ne pas les déplacer ici.
"""

from __future__ import annotations

import time
from typing import Annotated, Optional

from fastapi import Depends, HTTPException, Header, Request, status
from fastapi.security import OAuth2PasswordBearer

try:
    from supabase_auth.errors import AuthApiError
except ImportError:  # compat anciennes installs
    from gotrue.errors import AuthApiError  # type: ignore[no-redef]

from app.core.consultation import MESSAGE_CONSULTATION, permis_en_consultation
from app.core.database import get_supabase_admin_client, supabase
from app.core.logging import get_logger, is_app_debug_enabled
from app.core.supabase_resilience import (
    execute_with_retry,
    is_transient_supabase_error,
)
from app.modules.users.schemas.responses import CompanyAccess, User

logger = get_logger("core.security")

# Schéma OAuth2 pour l'endpoint de login
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

# Marque des sociétés de test, lue avec chaque accès (migration
# supabase/migrations/20261203000000_societe_de_test.sql). Tant que la migration
# n'est pas appliquée, la lecture se fait sans elle : une colonne absente ne doit
# pas fermer la connexion. Le constat est gardé une minute, pour ne pas échouer à
# chaque requête, puis la colonne est relue : une migration appliquée entre-temps
# est vue sans redémarrage.
_COLONNES_MARQUE_DE_TEST = ", societe_de_test, societe_de_test_creee_par"
_DUREE_DU_CONSTAT = 60.0
_marque_absente_depuis: Optional[float] = None


def _marque_de_test_absente() -> bool:
    return (
        _marque_absente_depuis is not None
        and time.monotonic() - _marque_absente_depuis < _DUREE_DU_CONSTAT
    )


def _colonnes_des_acces() -> str:
    marque = "" if _marque_de_test_absente() else _COLONNES_MARQUE_DE_TEST
    return (
        "company_id, role, is_primary, lecture_seule, companies(id, company_name, siret, "
        f"logo_url, logo_scale, group_id{marque}, company_groups(group_name, logo_url, logo_scale))"
    )


def _resoudre_acces_rh_custom(
    user_id: str, accesses: list[CompanyAccess]
) -> None:
    """Renseigne ``has_rh_permissions`` sur les accès de rôle ``custom``.

    Un échec de lecture laisse le drapeau à ``None``, donc l'accès refusé : sur
    un contrôle de droits, l'indisponibilité doit fermer, jamais ouvrir.
    """
    custom = [acces for acces in accesses if acces.role == "custom"]
    if not custom:
        return

    # Une seule lecture pour toutes les entreprises concernées : cette fonction
    # tourne à CHAQUE requête authentifiée, une requête par entreprise y serait
    # payée en permanence.
    try:
        lignes = (
            supabase.table("user_permissions")
            .select("company_id, permissions(required_role, is_active)")
            .eq("user_id", user_id)
            .in_("company_id", [acces.company_id for acces in custom])
            .execute()
            .data
            or []
        )
    except Exception as exc:  # noqa: BLE001 - fail-closed, jamais bloquant
        # Les drapeaux restent à None, donc l'accès refusé : sur un contrôle de
        # droits, l'indisponibilité doit fermer, jamais ouvrir. Le refus est
        # tracé pour ne pas ressembler à une absence de droits.
        logger.warning(
            "Accès RH des rôles custom non résolu (user=%s) : accès refusé par "
            "défaut. %s",
            user_id,
            exc,
        )
        return

    avec_droits_rh = {
        str(ligne.get("company_id"))
        for ligne in lignes
        if (perm := ligne.get("permissions"))
        and perm.get("is_active", False)
        and perm.get("required_role") in ("rh", "admin")
    }
    for acces in custom:
        acces.has_rh_permissions = acces.company_id in avec_droits_rh


def get_current_user(
    token: str = Depends(oauth2_scheme),
    x_active_company: Annotated[Optional[str], Header(alias="X-Active-Company")] = None,
    request: Request = None,  # type: ignore[assignment]  # injectée par FastAPI
) -> User:
    """
    Valide le token JWT, récupère l'utilisateur depuis Supabase Auth,
    charge ses accès multi-entreprises et définit le contexte d'entreprise active.

    Args:
        token: JWT token from Authorization header
        x_active_company: Optional company ID from X-Active-Company header

    Returns:
        User object with all company accesses and active company context
    """
    global _marque_absente_depuis
    debug = is_app_debug_enabled()
    try:
        if debug:

            logger.debug(
                "Validation token (X-Active-Company=%s)",
                x_active_company,
            )

        # 1. Authentifier l'utilisateur
        user_response = execute_with_retry(lambda: supabase.auth.get_user(token))
        user = user_response.user
        if not user:
            raise HTTPException(status_code=401, detail="Utilisateur non trouvé")

        data_client = get_supabase_admin_client()

        # 2. Récupérer le profil de base
        # must_change_password : colonne ajoutée par
        # supabase/migrations/20260722140000_user_permission_scopes.sql
        # Fallback si la migration n'est pas encore appliquée (évite un 500 login).
        try:
            profile_response = execute_with_retry(
                lambda: data_client.table("profiles")
                .select("first_name, last_name, must_change_password")
                .eq("id", user.id)
                .execute()
            )
        except Exception as profile_exc:
            missing_col = "must_change_password" in str(profile_exc)
            if not missing_col:
                raise
            logger.warning(
                "Colonne profiles.must_change_password absente — "
                "appliquer la migration 20260722140000_user_permission_scopes"
            )
            profile_response = execute_with_retry(
                lambda: data_client.table("profiles")
                .select("first_name, last_name")
                .eq("id", user.id)
                .execute()
            )

        if not profile_response.data or len(profile_response.data) == 0:
            raise HTTPException(status_code=404, detail="Profil utilisateur non trouvé")

        profile_data = profile_response.data[0]

        # 3. Vérifier si super admin
        super_admin_response = execute_with_retry(
            lambda: data_client.table("super_admins")
            .select("*")
            .eq("user_id", user.id)
            .eq("is_active", True)
            .execute()
        )
        is_platform_admin = bool(
            super_admin_response.data and len(super_admin_response.data) > 0
        )

        # 4. Charger les accès multi-entreprises (accès révoqués exclus)
        # is_active : colonne ajoutée par
        # supabase/migrations/20260722140000_user_permission_scopes.sql (NOT NULL
        # DEFAULT true, index idx_uca_user_active). Sans ce filtre, un accès révoqué
        # par le provisioning resterait effectif.
        # Fallback si la migration n'est pas encore appliquée (évite un 500 login).
        _accesses_select = _colonnes_des_acces()
        try:
            try:
                accesses_response = execute_with_retry(
                    lambda: data_client.table("user_company_accesses")
                    .select(_accesses_select)
                    .eq("user_id", user.id)
                    .eq("is_active", True)
                    .execute()
                )
            except Exception as marque_exc:
                if _marque_de_test_absente() or "societe_de_test" not in str(marque_exc):
                    raise
                logger.warning(
                    "Colonne companies.societe_de_test absente — "
                    "appliquer la migration 20261203000000_societe_de_test"
                )
                _marque_absente_depuis = time.monotonic()
                _accesses_select = _colonnes_des_acces()
                accesses_response = execute_with_retry(
                    lambda: data_client.table("user_company_accesses")
                    .select(_accesses_select)
                    .eq("user_id", user.id)
                    .eq("is_active", True)
                    .execute()
                )
        except Exception as accesses_exc:
            if "is_active" not in str(accesses_exc):
                raise
            logger.warning(
                "Colonne user_company_accesses.is_active absente — "
                "appliquer la migration 20260722140000_user_permission_scopes"
            )
            accesses_response = execute_with_retry(
                lambda: data_client.table("user_company_accesses")
                .select(_accesses_select)
                .eq("user_id", user.id)
                .execute()
            )

        accessible_companies = []
        for acc in accesses_response.data:
            company_data = acc.get("companies", {})
            if company_data:
                group_name = None
                group_logo_url = None
                group_logo_scale = 1.0
                if company_data.get("company_groups"):
                    group_name = company_data["company_groups"].get("group_name")
                    group_logo_url = company_data["company_groups"].get("logo_url")
                    group_logo_scale = company_data["company_groups"].get(
                        "logo_scale", 1.0
                    )

                accessible_companies.append(
                    CompanyAccess(
                        company_id=acc["company_id"],
                        company_name=company_data.get("company_name", "Unknown"),
                        role=acc["role"],
                        is_primary=acc["is_primary"],
                        lecture_seule=bool(acc.get("lecture_seule")),
                        siret=company_data.get("siret"),
                        logo_url=company_data.get("logo_url"),
                        logo_scale=company_data.get("logo_scale", 1.0),
                        group_id=company_data.get("group_id"),
                        group_name=group_name,
                        group_logo_url=group_logo_url,
                        group_logo_scale=group_logo_scale,
                        societe_de_test=bool(company_data.get("societe_de_test")),
                        societe_de_test_creee_par=(
                            str(company_data["societe_de_test_creee_par"])
                            if company_data.get("societe_de_test_creee_par")
                            else None
                        ),
                    )
                )

        # 4bis. Résoudre l'accès RH des rôles `custom`.
        #
        # Un rôle `custom` ne tient pas ses droits de son nom : ils viennent de
        # ses permissions, qui se lisent en base. `has_rh_access_in_company` ne
        # peut donc pas trancher seule — elle renvoyait `False` en attendant que
        # l'appelant complète, ce que presque personne ne faisait. On résout ici,
        # une fois, pour que la méthode soit exacte partout ensuite.
        #
        # Coût : une requête par accès `custom`, et zéro pour tous les autres
        # utilisateurs. En production, 8 accès sur 323 sont concernés.
        _resoudre_acces_rh_custom(str(user.id), accessible_companies)

        # 5. Déterminer l'entreprise active
        active_company_id = None

        if is_platform_admin and x_active_company:
            active_company_id = x_active_company
        elif x_active_company:
            if any(acc.company_id == x_active_company for acc in accessible_companies):
                active_company_id = x_active_company
            elif debug:

                logger.debug(
                    "X-Active-Company ignoré (non accessible): %s",
                    x_active_company,
                )

        if not active_company_id and accessible_companies:
            primary = next(
                (acc for acc in accessible_companies if acc.is_primary), None
            )
            if primary:
                active_company_id = primary.company_id
            else:
                active_company_id = accessible_companies[0].company_id

        # 6. Plus de contexte d'entreprise posé en base : l'appel RPC
        # `set_session_company`, sous un verrou commun à toutes les requêtes,
        # ne servait à rien (le backend lit en service_role, qui passe outre la
        # RLS ; anon et authenticated n'ont plus aucun droit sur les tables) et
        # posait le réglage pour toute la connexion du pool (audit du 03/11/2026,
        # 37 727 appels par jour).
        if not active_company_id and debug:

            logger.debug("Aucune entreprise active pour user_id=%s", user.id)

        # 7. Vérifier si group admin
        is_group_admin = False
        if not is_platform_admin and len(accessible_companies) > 1:
            admin_companies = [
                acc for acc in accessible_companies if acc.role == "admin"
            ]
            if len(admin_companies) >= 2:
                groups = set(acc.group_id for acc in admin_companies if acc.group_id)
                is_group_admin = len(groups) > 0

        # 8. Construire l'objet User complet
        user_data = User(
            id=str(user.id),
            email=user.email,
            first_name=profile_data.get("first_name"),
            last_name=profile_data.get("last_name"),
            is_platform_admin=is_platform_admin,
            is_group_admin=is_group_admin,
            must_change_password=bool(profile_data.get("must_change_password", False)),
            accessible_companies=accessible_companies,
            active_company_id=active_company_id,
        )

        # 9. Accès en consultation : toute modification est refusée ici, pour
        # toutes les routes à la fois (app/core/consultation.py).
        if (
            request is not None
            and user_data.consultation
            and not permis_en_consultation(
                request.method, request.scope["path"], request.query_params
            )
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN, detail=MESSAGE_CONSULTATION
            )

        if debug:

            logger.debug(
                "Utilisateur chargé role=%s company=%s",
                user_data.role,
                active_company_id,
            )
        return user_data

    except HTTPException:
        raise
    except AuthApiError as e:

        logger.info("Auth Supabase refusée: %s", e)
        detail = getattr(e, "message", None) or str(e)
        if "expired" in detail.lower():
            detail = "Session expirée. Veuillez vous reconnecter."
        else:
            detail = f"Token invalide ou expiré : {detail}"
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=detail,
        )
    except Exception as e:
        if is_transient_supabase_error(e):
            logger.warning("get_current_user: erreur réseau transitoire Supabase: %s", e)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Connexion à la base temporairement indisponible. "
                    "Réessayez dans quelques secondes."
                ),
            ) from e
        logger.exception("get_current_user: erreur inattendue")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Erreur interne du serveur: {str(e)}",
        )


def get_current_user_role(current_user: User = Depends(get_current_user)) -> str:
    """
    Dépendance qui retourne uniquement le rôle de l'utilisateur connecté
    pour l'entreprise active. Utile pour les vérifications de rôle dans les endpoints.
    """
    return current_user.role
