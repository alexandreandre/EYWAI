"""Lectures du lien d'activation (état d'invitation côté fiche RH)."""

from __future__ import annotations

from typing import Any, Dict

from app.modules.activation.application.commands import (
    ActivationError,
    EmployeeNotFoundError,
    compte_deja_active,
    controler_invitation,
)
from app.modules.activation.domain.rules import is_token_expired, mask_email
from app.modules.activation.infrastructure import providers
from app.modules.activation.infrastructure.repository import (
    ActivationTokenRepository,
)

_token_repository = ActivationTokenRepository()


def get_invitation_status(employee_id: str, company_id: str) -> Dict[str, Any]:
    """
    État de l'accès pour la fiche RH :
    - "active"        : le salarié utilise son compte ;
    - "invite"        : un jeton existe (invited_at, expired) ;
    - "compte_cree"   : un compte existe (reprise, création), jamais ouvert ;
    - "jamais_invite" : ni compte, ni invitation.

    `blocage` : la raison qui empêche d'inviter aujourd'hui, None si on peut inviter.
    """
    employee = providers.get_employee_for_activation(employee_id)
    if not employee or str(employee.get("company_id")) != str(company_id):
        raise EmployeeNotFoundError("Salarié introuvable.")

    email = (employee.get("email") or "").strip()

    latest = _token_repository.get_latest_for_employee(str(employee["id"]))
    # Mot de passe choisi par le lien : le compte est à lui, même avant sa première connexion.
    if compte_deja_active(employee) or (employee.get("user_id") and (latest or {}).get("used_at")):
        return {
            "status": "active",
            "invited_at": None,
            "expires_at": None,
            "expired": False,
            "email": mask_email(email) if email else None,
            "blocage": None,
        }

    try:
        controler_invitation(employee, str(company_id))
        blocage = None
    except ActivationError as exc:
        blocage = exc.message

    if not latest:
        return {
            "status": "compte_cree" if employee.get("user_id") else "jamais_invite",
            "invited_at": None,
            "expires_at": None,
            "expired": False,
            "email": mask_email(email) if email else None,
            "blocage": blocage,
        }

    return {
        "status": "invite",
        "invited_at": latest.get("created_at"),
        "expires_at": latest.get("expires_at"),
        "expired": is_token_expired(latest),
        "email": mask_email(latest.get("email_envoye") or email or ""),
        "blocage": blocage,
    }
