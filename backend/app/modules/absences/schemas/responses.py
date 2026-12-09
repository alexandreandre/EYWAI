"""
Schémas Pydantic sortie API du module absences.

Migrés depuis schemas/absence.py — comportement identique.
"""

from datetime import date, datetime
from typing import List, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.absences.schemas.requests import AbsenceStatus, AbsenceType


class AbsenceRequest(BaseModel):
    """Schéma représentant une demande d'absence complète depuis la BDD."""

    model_config = ConfigDict(populate_by_name=True)

    id: str
    created_at: datetime = Field(..., alias="created_at")
    employee_id: str
    type: AbsenceType
    # On remplace start_date et end_date par la liste des jours
    selected_days: List[date]
    comment: str | None
    status: AbsenceStatus
    manager_id: str | None = None
    attachment_url: str | None = None
    filename: str | None = None
    event_subtype: str | None = None
    jours_payes: float | None = None  # Pour conge_paye : jours décomptés du solde (demande entière depuis le 12/10)
    demi_journees: dict[str, str] | None = None  # {"2026-09-14": "matin"} — demi-journées de CP
    arret_type: str | None = None
    # Subrogation d'un arrêt (None hors arrêt) : l'écran la montre et la modifie.
    subrogation_active: bool | None = None
    manager_approved_at: datetime | None = None
    manager_rejected_at: datetime | None = None
    manager_rejection_reason: str | None = None
    workflow_step: str | None = None
    # Saisie directe RH acceptée malgré un solde insuffisant (RTT, congés
    # payés) : à afficher.
    avertissement: str | None = None
    # Ce que l'écran dit en plus, sans rien bloquer : jours non posés (déjà
    # posés, avant l'entrée), bulletin validé qui ne change pas, jours rendus
    # au planning sans heures, mois créé à compléter.
    notes: List[str] = []


class SimpleEmployee(BaseModel):
    """Représentation simplifiée d'un employé pour l'imbrication."""

    id: str
    first_name: str
    last_name: str


class AbsencePendingManagerItem(AbsenceRequest):
    """Demande en attente manager avec libellé salarié (join employees)."""

    employee: SimpleEmployee


class AbsenceBalance(BaseModel):
    """Représente le solde pour un type d'absence."""

    type: str
    acquired: float
    taken: float
    remaining: float | Literal["N/A", "selon événement"]
    #: Congés payés repris d'un bulletin importé (« fidèle au bulletin ») : le
    #: solde ne reçoit plus d'acquisition et le recalage RH est refusé.
    suit_bulletin: bool = False
    #: Donnée manquante qui empêche le calcul du compteur (repos seniors sans
    #: date de naissance) : l'écran la montre sous la ligne.
    alerte: str | None = None


class AbsenceBalancesResponse(BaseModel):
    """La liste complète des soldes d'un employé."""

    balances: List[AbsenceBalance]


class CalendarDay(BaseModel):
    """Représente un jour dans le calendrier planifié."""

    jour: int
    type: str
    heures_prevues: float | None = None


class MonthlyCalendarResponse(BaseModel):
    """Représente les données d'un calendrier mensuel."""

    days: List[CalendarDay]


class AbsencePageData(BaseModel):
    """Regroupe toutes les données nécessaires pour la page d'absences de l'employé."""

    balances: List[AbsenceBalance]
    calendar_days: List[CalendarDay]
    history: List[AbsenceRequest]


class EvenementFamilialEvent(BaseModel):
    """Un événement familial avec son quota, solde restant et nombre de fois consommé entièrement."""

    code: str
    libelle: str
    duree_jours: int
    type_jours: str
    quota: int
    solde_restant: int
    taken: int
    cycles_completed: int = (
        0  # Nombre de fois que l'événement a été entièrement consommé
    )


class EvenementFamilialQuotaResponse(BaseModel):
    """Liste des événements familiaux disponibles pour l'employé."""

    events: List[EvenementFamilialEvent]


class SimpleEmployeeWithBalances(SimpleEmployee):
    """Représentation d'un employé avec ses soldes d'absence."""

    balances: List[AbsenceBalance]


class AbsenceRequestWithEmployee(AbsenceRequest):
    """Schéma d'une demande d'absence avec les détails ET soldes de l'employé."""

    employee: SimpleEmployeeWithBalances
    event_familial_cycles_consumed: int | None = (
        None  # Visible RH : nb fois cet événement consommé entièrement
    )


class SignedUploadURL(BaseModel):
    """Réponse URL signée pour upload d'un justificatif (POST /get-upload-url)."""

    path: str
    signedURL: str


class AbsenceBulkResultat(BaseModel):
    """Ce qu'est devenue la demande d'un salarié dans une pose groupée, lu en
    base après l'appel (relecture du 04/12) :
    - « cree » : posé et validé ;
    - « deja_pose » : tous les jours l'étaient déjà, rien de plus n'est posé ;
    - « en_attente » : la validation a échoué et la demande n'a pas pu être
      annulée, elle reste en attente (à valider ou refuser) ;
    - « refuse » : rien n'est posé."""

    employee_id: str
    statut: Literal["cree", "deja_pose", "en_attente", "refuse"]
    absence_id: str | None = None
    # Hors « cree » : la phrase que l'écran afficherait pour ce seul salarié.
    raison: str | None = None
    # Créée malgré un solde insuffisant (RH), ou validée sans son planning : le dire.
    avertissement: str | None = None
    # Jours non posés (déjà posés, avant l'entrée), bulletin validé…
    notes: List[str] = []


class AbsenceBulkCreateResponse(BaseModel):
    resultats: List[AbsenceBulkResultat]
    crees: int
    refuses: int
    deja_poses: int = 0
    en_attente: int = 0
    # Ce qui vaut pour tout le lot (le justificatif joint à chaque demande).
    notes: List[str] = []
