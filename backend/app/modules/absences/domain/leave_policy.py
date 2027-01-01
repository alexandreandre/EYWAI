"""Paramètres congés / RTT — value objects domaine pur."""

from __future__ import annotations

from datetime import date
from dataclasses import dataclass
from typing import Literal

from app.modules.absences.domain.cp_arret_maladie import AssimilationMaladie
from app.modules.absences.domain.jtc import (
    JTC_ABSENCE_THRESHOLD_DAYS_DEFAULT,
    JTC_ABSENCE_TYPES_DEFAULT,
    JTC_ANNUAL_DAYS_DEFAULT,
    JtcSettings,
)

CpCountingUnit = Literal["ouvrable", "ouvre"]

CP_ACQUISITION_DAYS_PER_MONTH_DEFAULT = 2.5
# Jours ouvrés : 25 j/an, soit 2,083 j/mois (troncature au millième, comme
# les cabinets : 3 mois = 6,24).
CP_ACQUISITION_DAYS_PER_MONTH_OUVRE = 2.083
CP_REFERENCE_PERIOD_START_MONTH_DEFAULT = 6
# Aucun texte ne fixe un nombre de RTT : ils n'existent qu'en vertu d'un accord
# qui compense en repos les heures au-delà de 35 h, ou du forfait-jours. Une
# entreprise qui n'a rien paramétré n'en accorde donc aucun — un repli non nul
# en distribuerait à des salariés à 35 h, qui ne peuvent pas y avoir droit.
RTT_ANNUAL_DAYS_DEFAULT = 0.0
RTT_PERIOD_START_MONTH_DEFAULT = 1
RTT_PERIOD_END_MONTH_DEFAULT = 12
RTT_YEAR_END_REMINDER_DAYS_DEFAULT = 15
RTT_FORFAIT_ANNUAL_DAYS_DEFAULT = 214
RTT_FORFAIT_CP_OUVRES_DEDUCTION_DEFAULT = 25.0

# Affichage ouvrés : 25 j/an ≈ 2,08 j/mois (équivalent légal des 2,5 ouvrables).
CP_DAYS_PER_MONTH_OUVRE_DISPLAY = 25.0 / 12.0


@dataclass(frozen=True)
class LeavePolicySettings:
    """Politique congés / RTT entreprise. Defaults = comportement historique MARTINE."""

    cp_acquisition_days_per_month: float = CP_ACQUISITION_DAYS_PER_MONTH_DEFAULT
    cp_counting_unit: CpCountingUnit = "ouvrable"
    cp_reference_period_start_month: int = CP_REFERENCE_PERIOD_START_MONTH_DEFAULT
    cp_carryover_enabled: bool = False
    cp_carryover_max_days: float | None = None
    rtt_annual_days: float | None = None
    rtt_use_calendar_formula: bool = False
    rtt_use_forfait_jours_formula: bool = False
    rtt_forfait_annual_days: int = RTT_FORFAIT_ANNUAL_DAYS_DEFAULT
    rtt_forfait_cp_ouvres_deduction: float = RTT_FORFAIT_CP_OUVRES_DEDUCTION_DEFAULT
    rtt_forfait_cadres_only: bool = True
    rtt_period_start_month: int = RTT_PERIOD_START_MONTH_DEFAULT
    rtt_period_end_month: int = RTT_PERIOD_END_MONTH_DEFAULT
    rtt_carryover_enabled: bool = False
    rtt_year_end_reminder_enabled: bool = False
    rtt_year_end_reminder_days_before: int = RTT_YEAR_END_REMINDER_DAYS_DEFAULT
    jtc_enabled: bool = False
    jtc_annual_days: int = JTC_ANNUAL_DAYS_DEFAULT
    jtc_absence_threshold_days: int = JTC_ABSENCE_THRESHOLD_DAYS_DEFAULT
    jtc_absence_types: tuple[str, ...] = JTC_ABSENCE_TYPES_DEFAULT
    #: Jours de repos seniors de la plasturgie (accord du 18/04/2025). Éteint
    #: par défaut : décision du client du 23/11/2026, allumé nulle part.
    repos_seniors_enabled: bool = False
    #: Arrêt maladie ordinaire compté comme travail effectif par la convention
    #: de la société (métallurgie, art. 84) ; None : la loi seule, 2 jours
    #: ouvrables par mois d'arrêt (C. trav. L3141-5-1).
    cp_maladie_assimilation: AssimilationMaladie | None = None
    #: Plus ancienne reprise de soldes de la société : un salarié entré après a
    #: tous ses congés dans Martine. None : aucune reprise connue.
    cp_suivi_depuis: date | None = None

    @property
    def cp_acquisition_rate_internal(self) -> float:
        """Taux mensuel utilisé pour le calcul, dans l'unité de décompte.

        Les soldes, les jours posés et l'acquisition parlent la même unité :
        une semaine posée en jours ouvrés retire 5 jours d'un droit acquis à
        2,083 j/mois (25 j/an). Forcer 2,5 en interne quand l'unité est
        « ouvré » donnait 30 jours pour 25 (retour Gaëlle 12/09, salarié 146).
        """
        return self.cp_acquisition_days_per_month

    @property
    def cp_arrondi_mensuel_superieur(self) -> bool:
        """En ouvrables, l'acquis est arrondi à l'entier supérieur à chaque
        mois (comportement historique). En ouvrés, il se cumule au centième
        et n'est arrondi qu'à la clôture de la période (2 mois = 4,16)."""
        return self.cp_counting_unit != "ouvre"

    @property
    def cp_acquisition_rate_display(self) -> float:
        """Taux affiché aux RH / salariés."""
        return round(self.cp_acquisition_days_per_month, 2)

    @property
    def cp_annual_days_display(self) -> float:
        return round(self.cp_acquisition_days_per_month * 12, 2)

    @property
    def jtc_settings(self) -> JtcSettings:
        """Vue domaine du paramétrage JTC, pour le calcul du droit annuel."""
        return JtcSettings(
            enabled=self.jtc_enabled,
            annual_days=self.jtc_annual_days,
            absence_threshold_days=self.jtc_absence_threshold_days,
            absence_types=self.jtc_absence_types,
        )


@dataclass(frozen=True)
class EmployeeLeaveAdjustment:
    """Ajustement manuel / import historique pour un salarié sur une année."""

    cp_n1_opening_balance: float = 0.0
    cp_n_opening_balance: float = 0.0
    rtt_opening_balance: float = 0.0
    rtt_forfeited_at: str | None = None
    rtt_forfeited_days: float = 0.0
    jtc_opening_balance: float = 0.0
    note: str | None = None
    #: Date de référence d'une reprise de soldes (fin du bulletin repris).
    #: Absente pour un ajustement saisi à la main : il vaut pour son année.
    cp_opening_reference_date: date | None = None
    #: Jours de fractionnement validés par les RH : (jour où ils s'ajoutent, nombre).
    cp_fractionnement: tuple[tuple[date, float], ...] = ()

    @staticmethod
    def empty() -> "EmployeeLeaveAdjustment":
        return EmployeeLeaveAdjustment()


DEFAULT_LEAVE_POLICY = LeavePolicySettings()
