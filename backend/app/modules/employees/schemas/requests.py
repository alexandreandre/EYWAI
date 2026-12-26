"""
Schémas Pydantic entrée API du module employees.

Définitions canoniques : création et mise à jour d'un employé.
Comportement identique à l'ancien schemas.employee (NewFullEmployee, UpdateEmployee).
"""

from datetime import date
from typing import Any, Dict

from pydantic import BaseModel, EmailStr

# L'IBAN n'est pas contrôlé ici : une clé fausse ne doit pas empêcher d'enregistrer
# les autres changements de la fiche (12/10/2026). L'écran l'avertit, l'aperçu du
# virement le bloque.


class NewFullEmployee(BaseModel):
    """Données requises pour la création d'un employé."""

    # Salarié. L'état civil complet, le numéro de sécurité sociale et le RIB
    # manquent souvent le jour de l'embauche : ils se complètent ensuite, la
    # fiche reste « en onboarding » et la paie bloquée tant qu'ils manquent —
    # sauf le RIB, qui ne retient que le virement (01/12/2026).
    first_name: str
    last_name: str
    email: EmailStr | None = None
    nir: str | None = None
    date_naissance: date | None = None
    lieu_naissance: str | None = None
    nationalite: str | None = None
    adresse: Dict[str, Any] | None = None
    coordonnees_bancaires: Dict[str, Any] | None = None
    # Titre de séjour (optionnel)
    is_subject_to_residence_permit: bool | None = None
    residence_permit_expiry_date: date | None = None
    residence_permit_type: str | None = None
    residence_permit_number: str | None = None
    # Contrat
    hire_date: date
    contract_type: str
    # Dates spécifiques alternance (optionnelles) : la date de début d'exécution
    # est le fait générateur du régime apprenti ; la date de conclusion sert à
    # l'option de maintien de l'ancien régime.
    date_conclusion_contrat: date | None = None
    date_debut_execution: date | None = None
    # Fin de contrat planifiée (CDD, stage) : précarité CDD et prorata de sortie.
    contract_end_date: date | None = None
    statut: str
    is_forfait_jour: bool = False
    job_title: str
    # Période d'essai souhaitée à l'embauche : elle n'est pas stockée sur la
    # fiche mais sert à créer la ligne trial_periods. Sans saisie, le barème
    # société s'applique ; has_periode_essai à False n'en crée aucune.
    has_periode_essai: bool = True
    periode_essai: Dict[str, Any] | None = None
    is_temps_partiel: bool
    duree_hebdomadaire: float
    # Rémunération
    salaire_de_base: Dict[str, Any]
    classification_conventionnelle: Dict[str, Any]
    elements_variables: Dict[str, Any] | None = None
    avantages_en_nature: Dict[str, Any] | None = None
    # Spécificités
    specificites_paie: Dict[str, Any]
    # Convention collective (optionnel: si null, utilise celle de l'entreprise)
    collective_agreement_id: str | None = None
    # Équipe (optionnel, FK teams)
    team_id: str | None = None


class UpdateEmployee(BaseModel):
    """
    Modèle pour la mise à jour des informations d'un salarié.
    Tous les champs sont optionnels (y compris coordonnées bancaires pour l'édition RH).
    """

    first_name: str | None = None
    last_name: str | None = None
    # Nom d'usage (marital…) : imprimé sur le bulletin et affiché à la place du
    # nom de naissance ; la DSN déclare les deux (S21.G00.30.002 et .003).
    nom_usage: str | None = None
    collective_agreement_id: str | None = None
    email: EmailStr | None = None
    phone_number: str | None = None
    nir: str | None = None
    date_naissance: date | None = None
    lieu_naissance: str | None = None
    nationalite: str | None = None
    adresse: Dict[str, Any] | None = None
    coordonnees_bancaires: Dict[str, Any] | None = None
    salaire_de_base: Dict[str, Any] | None = None
    contract_end_date: date | None = None
    date_debut_execution: date | None = None
    date_conclusion_contrat: date | None = None
    prior_service_months: int | None = None
    seniority_reference_date: date | None = None
    specificites_paie: Dict[str, Any] | None = None
    hire_date: date | None = None
    job_title: str | None = None
    contract_type: str | None = None
    statut: str | None = None
    is_forfait_jour: bool | None = None
    is_temps_partiel: bool | None = None
    duree_hebdomadaire: float | None = None
    classification_conventionnelle: Dict[str, Any] | None = None
    # La classification envoyée vaut à partir de cette date ; les mois d'avant
    # gardent celle enregistrée (changement de convention daté, Zone 404).
    classification_a_partir_du: date | None = None
    # La nouvelle durée hebdomadaire vaut à partir de cette date (horaire daté) ;
    # vide : le 1er du mois de l'enregistrement.
    temps_travail_a_partir_du: date | None = None
    team_id: str | None = None
    salary_payment_method: str | None = None
    is_subject_to_residence_permit: bool | None = None
    residence_permit_expiry_date: date | None = None
    residence_permit_type: str | None = None
    residence_permit_number: str | None = None
    time_tracking_id: str | None = None


__all__ = ["NewFullEmployee", "UpdateEmployee"]
