"""Schémas API — paramètres congés / RTT."""

from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


CpCountingUnit = Literal["ouvrable", "ouvre"]
LeaveNotificationRole = Literal["admin", "rh", "collaborateur_rh"]


class LeaveSettingsUpdate(BaseModel):
    cp_acquisition_days_per_month: Optional[float] = Field(None, ge=0, le=10)
    cp_counting_unit: Optional[CpCountingUnit] = None
    cp_reference_period_start_month: Optional[int] = Field(None, ge=1, le=12)
    cp_carryover_enabled: Optional[bool] = None
    cp_carryover_max_days: Optional[float] = Field(None, ge=0, le=60)
    rtt_annual_days: Optional[float] = Field(None, ge=0, le=40)
    rtt_use_calendar_formula: Optional[bool] = None
    rtt_use_forfait_jours_formula: Optional[bool] = None
    rtt_forfait_annual_days: Optional[int] = Field(None, ge=180, le=250)
    rtt_forfait_cp_ouvres_deduction: Optional[float] = Field(None, ge=0, le=30)
    rtt_forfait_cadres_only: Optional[bool] = None
    rtt_period_start_month: Optional[int] = Field(None, ge=1, le=12)
    rtt_period_end_month: Optional[int] = Field(None, ge=1, le=12)
    rtt_carryover_enabled: Optional[bool] = None
    rtt_year_end_reminder_enabled: Optional[bool] = None
    rtt_year_end_reminder_days_before: Optional[int] = Field(None, ge=1, le=60)
    jtc_enabled: Optional[bool] = None
    jtc_annual_days: Optional[int] = Field(None, ge=0, le=30)
    jtc_absence_threshold_days: Optional[int] = Field(None, ge=0, le=365)
    repos_seniors_enabled: bool | None = None


class EmployeeLeaveAdjustmentUpdate(BaseModel):
    cp_n1_opening_balance: Optional[float] = Field(None, ge=-100, le=100)
    cp_n_opening_balance: Optional[float] = Field(None, ge=-100, le=100)
    rtt_opening_balance: Optional[float] = Field(None, ge=-100, le=100)
    jtc_opening_balance: Optional[float] = Field(None, ge=0, le=30)
    note: Optional[str] = Field(None, max_length=2000)


class EmployeeRttSoldeUpdate(BaseModel):
    rtt_solde: float = Field(..., ge=0, le=100)
    note: Optional[str] = Field(None, max_length=2000)


class EmployeeLeaveSoldeUpdate(BaseModel):
    """Saisie RH d'un solde AFFICHÉ cible pour un compteur (converti en écart).

    Limité à RTT, JTC et repos compensateur : l'inversion cible→écart des CP est
    piégeuse (bascule N→N-1 du 1er juin, mode « fidèle au bulletin », CP pris
    au planning, ancienneté) — le recalage des CP passe par la reprise
    d'un bulletin (apply_cp_solde_import), qui gère tout ça correctement ;
    côté RH, par `EmployeeCpRecalage` (N-1 et N à la fin d'un mois).
    """

    #: Le repos compensateur se saisit en heures (décision du 12/10/2026).
    compteur: Literal["rtt", "jtc", "repos_compensateur"]
    solde_cible: float = Field(..., ge=0, le=1000)
    note: Optional[str] = Field(None, max_length=2000)


class EmployeeCpRecalage(BaseModel):
    """Recalage RH des CP N-1 et N tels qu'ils doivent figurer en pied de
    bulletin à la fin d'un mois écoulé — une reprise datée, comme l'import d'un
    bulletin (apply_cp_solde_import), qui gère la bascule du 1er juin, le CP du
    planning et l'ancienneté. Commentaire obligatoire : il reste dans la note."""

    year: int = Field(..., ge=2000, le=2100)
    month: int = Field(..., ge=1, le=12)
    cp_n1_solde: float = Field(..., ge=-100, le=200)
    cp_n_solde: float = Field(..., ge=-100, le=200)
    note: str = Field(..., max_length=1000)

    @field_validator("note")
    @classmethod
    def commentaire_obligatoire(cls, valeur: str) -> str:
        valeur = (valeur or "").strip()
        if not valeur:
            raise ValueError("Le commentaire est obligatoire : dites pourquoi vous recalez.")
        return valeur


class LeaveAdjustmentImportRow(BaseModel):
    email: Optional[str] = None
    matricule: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    cp_n1_solde: float = 0.0
    cp_n_solde: float = 0.0
    rtt_solde: Optional[float] = None  # absent : les RTT ne bougent pas
    jtc_solde: float = 0.0
    year: int


class LeaveAdjustmentImportRequest(BaseModel):
    rows: List[LeaveAdjustmentImportRow]


class RttYearEndCloseRequest(BaseModel):
    year: int = Field(..., ge=2000, le=2100)
    employee_ids: List[str] = Field(..., min_length=1)
    reporter: bool = False  # vrai : jours reportés sur l'année suivante, sinon perdus


class LeaveNotificationSettingsUpdate(BaseModel):
    enabled: Optional[bool] = None
    notify_on_employee_request: Optional[bool] = None
    notify_after_manager_approval: Optional[bool] = None
    recipient_roles: Optional[List[LeaveNotificationRole]] = None
    extra_recipient_emails: Optional[List[str]] = None

    model_config = {"extra": "ignore"}
