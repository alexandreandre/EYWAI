"""
Commandes du module saisies_avances.

Chaque commande délègue au service. Le router (lors de la migration) appellera
ces fonctions et convertira les exceptions applicatives en HTTPException.
"""

from typing import Any

from . import service
from .dto import UserContext
from .regeneration import apres_le_geste


def create_salary_seizure(seizure_data: Any, created_by_id: Any) -> Any:
    """Crée une saisie sur salaire."""
    return service.create_salary_seizure(seizure_data, created_by_id)


def update_salary_seizure(seizure_id: str, update_data: Any) -> Any:
    """Met à jour une saisie."""
    return service.update_salary_seizure(seizure_id, update_data)


def delete_salary_seizure(seizure_id: str) -> None:
    """Supprime une saisie."""
    return service.delete_salary_seizure(seizure_id)


def create_salary_advance(advance_data: Any, ctx: UserContext) -> Any:
    """Crée une demande d'avance (employé ou RH) ; déjà versée, le brouillon
    du mois est régénéré juste après (S1b)."""
    return apres_le_geste(service.create_salary_advance(advance_data, ctx), ctx.user_id)


def approve_salary_advance(advance_id: str, approved_by_id: Any) -> Any:
    """Approuve une avance."""
    return service.approve_salary_advance(advance_id, approved_by_id)


def reject_salary_advance(advance_id: str, rejection_reason: str) -> Any:
    """Rejette une avance."""
    return service.reject_salary_advance(advance_id, rejection_reason)


def update_salary_advance(advance_id: str, update_data: Any, demande_par: Any = None) -> Any:
    """Corrige le montant ou la date de versement d'une avance ; les brouillons
    concernés sont régénérés juste après (S1b), au nom de l'auteur du geste."""
    return apres_le_geste(service.update_salary_advance(advance_id, update_data), demande_par)


def cancel_salary_advance(advance_id: str, motif: Any = None, demande_par: Any = None) -> Any:
    """Annule une avance, quel que soit son statut ; les brouillons qui la
    retenaient sont régénérés juste après (S1b), au nom de l'auteur du geste."""
    return apres_le_geste(service.cancel_salary_advance(advance_id, motif), demande_par)


def get_payment_upload_url(filename: str, user_id: Any) -> Any:
    """Génère une URL signée pour upload de preuve de paiement."""
    return service.get_payment_upload_url(filename, user_id)


def create_advance_payment(payment_data: Any, created_by_id: Any) -> Any:
    """Crée un paiement d'avance ; le brouillon concerné est régénéré juste après (S1b)."""
    return apres_le_geste(service.create_advance_payment(payment_data, created_by_id), created_by_id)


def delete_advance_payment(payment_id: str, demande_par: Any = None) -> Any:
    """Supprime un paiement d'avance ; le brouillon concerné est régénéré juste
    après (S1b), au nom de l'auteur du geste."""
    return apres_le_geste(service.delete_advance_payment(payment_id), demande_par)


def reconcile_acompte_prime(advance_id: str, reconcile_data: Any) -> Any:
    """Réconcilie un acompte sur prime avec le montant définitif."""
    return service.reconcile_acompte_prime(advance_id, reconcile_data)
