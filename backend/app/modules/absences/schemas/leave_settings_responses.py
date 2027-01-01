"""Schémas réponse — paramètres congés / RTT."""

from datetime import date
from typing import List, Optional

from pydantic import BaseModel


class LeaveSettingsResponse(BaseModel):
    company_id: str
    cp_acquisition_days_per_month: float
    cp_counting_unit: str
    cp_reference_period_start_month: int
    cp_carryover_enabled: bool
    cp_carryover_max_days: Optional[float] = None
    cp_acquisition_rate_display: float
    cp_annual_days_display: float
    rtt_annual_days: Optional[float] = None
    rtt_use_calendar_formula: bool
    rtt_use_forfait_jours_formula: bool = False
    rtt_forfait_annual_days: int = 214
    rtt_forfait_cp_ouvres_deduction: float = 25.0
    rtt_forfait_cadres_only: bool = True
    rtt_annual_days_computed: float
    rtt_period_start_month: int
    rtt_period_end_month: int
    rtt_carryover_enabled: bool
    rtt_year_end_reminder_enabled: bool
    rtt_year_end_reminder_days_before: int
    jtc_enabled: bool = False
    jtc_annual_days: int = 3
    jtc_absence_threshold_days: int = 30
    repos_seniors_enabled: bool = False
    configured: bool = False


class EmployeeLeaveAdjustmentResponse(BaseModel):
    employee_id: str
    year: int
    cp_n1_opening_balance: float
    cp_n_opening_balance: float
    rtt_opening_balance: float
    rtt_forfeited_at: Optional[str] = None
    rtt_forfeited_days: float = 0.0
    jtc_opening_balance: float = 0.0
    note: Optional[str] = None


class CpRecalageResponse(BaseModel):
    """Le solde CP que le bulletin du mois imprimera, relu après le recalage."""

    employee_id: str
    date_reference: date
    #: None : le bulletin de ce mois n'imprime pas de compteur (salarié sorti).
    cp_n1_solde: Optional[float] = None
    cp_n_solde: Optional[float] = None


class JtcAnnualRunRow(BaseModel):
    employee_id: str
    first_name: str
    last_name: str
    presence_days: int
    absence_days: float
    acquired_days: int
    # Fiche sans le marqueur atelier : droit calculé, mais jamais écrit.
    perimetre_a_confirmer: bool = False


class JtcAnnualRunResponse(BaseModel):
    target_year: int
    reference_year: int
    rows: List[JtcAnnualRunRow]


class EmployeeLeaveBalanceOverviewItem(BaseModel):
    employee_id: str
    first_name: str
    last_name: str
    email: Optional[str] = None
    cp_n1_remaining: float
    cp_n_remaining: float
    cp_total_remaining: float
    cp_legal_days: float = 0.0
    cp_seniority_days: float = 0.0
    fractionnement_days: float = 0.0
    cp_seniority_status: Optional[str] = None
    rtt_remaining: float
    rtt_opening_balance: float = 0.0
    adjustment_note: Optional[str] = None


class LeaveBalancesOverviewResponse(BaseModel):
    year: int
    employees: List[EmployeeLeaveBalanceOverviewItem]


class RttYearEndOverviewItem(BaseModel):
    employee_id: str
    first_name: str
    last_name: str
    rtt_remaining: float
    already_closed: bool
    closure_required: bool
    #: Jours déjà reportés sur l'année suivante. Un RTT saisi ou annulé depuis :
    #: le report est à refaire (`closure_required`).
    rtt_reporte: Optional[float] = None


class RttYearEndOverviewResponse(BaseModel):
    year: int
    reminder_active: bool
    employees: List[RttYearEndOverviewItem]


class LeaveAdjustmentImportResult(BaseModel):
    imported: int
    errors: List[str]


class RttYearEndCloseResult(BaseModel):
    closed_count: int
    total_days_forfeited: float
    total_days_carried: float = 0.0


class LeaveNotificationSettingsResponse(BaseModel):
    company_id: str
    enabled: bool
    notify_on_employee_request: bool
    notify_after_manager_approval: bool
    recipient_roles: List[str]
    extra_recipient_emails: List[str]
    configured: bool = False
