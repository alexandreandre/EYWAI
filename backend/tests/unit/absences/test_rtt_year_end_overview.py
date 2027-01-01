"""Tests unitaires — clôture RTT fin d'année (overview RH)."""

from unittest.mock import patch

import pytest

from app.modules.absences.application.leave_settings_queries import (
    get_leave_balances_overview,
    get_rtt_year_end_overview,
)
from app.modules.absences.domain.cp_seniority import CpSenioritySettings
from app.modules.absences.domain.leave_policy import (
    EmployeeLeaveAdjustment,
    LeavePolicySettings,
)


LECTURES = "app.modules.absences.application.leave_settings_queries"


@pytest.fixture(autouse=True)
def _reglages_de_la_societe():
    with patch(f"{LECTURES}._load_observed_holiday_ids", return_value=None), patch(
        f"{LECTURES}.get_cp_seniority_settings", return_value=CpSenioritySettings.disabled()
    ):
        yield


def test_la_cloture_compte_le_forfait_reduit_de_la_fiche():
    def restants(specificites):
        salarie = {
            "id": "e", "first_name": "A", "last_name": "B", "statut": "Cadre", "is_forfait_jour": True,
            "hire_date": "2020-01-01", "prior_service_months": 0, "specificites_paie": specificites,
        }
        with patch(f"{LECTURES}.get_leave_policy", return_value=LeavePolicySettings(
            rtt_use_forfait_jours_formula=True, rtt_forfait_cadres_only=True, rtt_forfait_annual_days=216
        )), patch(f"{LECTURES}._list_active_employees", return_value=[salarie]), patch(
            f"{LECTURES}.get_employees_hire_dates_batch", return_value={"e": "2020-01-01"}
        ), patch(f"{LECTURES}.absence_repository") as absences, patch(
            f"{LECTURES}.get_adjustments_by_employees_year", return_value={}
        ):
            absences.list_validated_for_employees.return_value = []
            return get_rtt_year_end_overview("c", 2026).employees[0].rtt_remaining

    plein = restants({})
    assert restants({"forfait_annual_days": 43}) == pytest.approx(round(plein * 43 / 216, 2))


def test_un_report_qui_ne_vaut_plus_ce_qui_reste_revient_a_cloturer():
    salarie = {
        "id": "e", "first_name": "A", "last_name": "B", "statut": "Cadre", "is_forfait_jour": True,
        "hire_date": "2020-01-01", "prior_service_months": 0, "specificites_paie": {},
    }
    lignes = {
        2026: {"e": EmployeeLeaveAdjustment(rtt_forfeited_at="2027-01-08")},
        2027: {"e": EmployeeLeaveAdjustment(rtt_opening_balance=13, note="Report des RTT 2026 : 13 j (0 pris)")},
    }

    def lire(poses):
        with patch(f"{LECTURES}.get_leave_policy", return_value=LeavePolicySettings(rtt_annual_days=13)), patch(
            f"{LECTURES}._list_active_employees", return_value=[salarie]
        ) as lister, patch(f"{LECTURES}.get_employees_hire_dates_batch", return_value={"e": "2020-01-01"}), patch(
            f"{LECTURES}.absence_repository"
        ) as absences, patch(
            f"{LECTURES}.get_adjustments_by_employees_year", side_effect=lambda _ids, an: lignes[an]
        ):
            absences.list_validated_for_employees.return_value = [
                {"employee_id": "e", "type": "rtt", "status": "validated", "selected_days": poses}
            ]
            ligne = get_rtt_year_end_overview("c", 2026).employees[0]
            # Un départ déjà saisi ne fait pas disparaître le salarié de la clôture.
            assert "en_sortie" in lister.call_args.args[1]
            return ligne.rtt_remaining, ligne.rtt_reporte, ligne.closure_required

    assert lire([]) == (13.0, 13.0, False)
    assert lire(["2026-12-28"]) == (12.0, 13.0, True)


class TestGetRttYearEndOverview:
    @patch(
        "app.modules.absences.application.leave_settings_queries.should_show_rtt_year_end_reminder",
        return_value=False,
    )
    @patch(
        "app.modules.absences.application.leave_settings_queries.get_adjustments_by_employees_year",
        return_value={},
    )
    @patch(
        "app.modules.absences.application.leave_settings_queries.absence_repository"
    )
    @patch(
        "app.modules.absences.application.leave_settings_queries.get_employees_hire_dates_batch",
        return_value={"emp-forfait": "2020-01-01", "emp-non-forfait": "2020-01-01"},
    )
    @patch(
        "app.modules.absences.application.leave_settings_queries._list_active_employees"
    )
    @patch(
        "app.modules.absences.application.leave_settings_queries.get_leave_policy"
    )
    def test_includes_forfait_cadre_with_forfait_formula_policy(
        self,
        mock_get_policy,
        mock_list_employees,
        _mock_hire_dates,
        mock_absence_repo,
        _mock_adjustments,
        _mock_reminder,
    ):
        mock_get_policy.return_value = LeavePolicySettings(
            rtt_use_forfait_jours_formula=True,
            rtt_forfait_cadres_only=True,
        )
        mock_list_employees.return_value = [
            {
                "id": "emp-forfait",
                "first_name": "Elsa",
                "last_name": "ANDRE",
                "statut": "Cadre forfait jour",
                "hire_date": "2020-01-01",
                "prior_service_months": 0,
                "specificites_paie": {},
            },
            {
                "id": "emp-non-forfait",
                "first_name": "Jean",
                "last_name": "DUPONT",
                "statut": "Employé",
                "hire_date": "2020-01-01",
                "prior_service_months": 0,
                "specificites_paie": {},
            },
        ]
        mock_absence_repo.list_validated_for_employees.return_value = []

        result = get_rtt_year_end_overview("co-1", year=2026)

        assert result.year == 2026
        assert len(result.employees) == 1
        assert result.employees[0].employee_id == "emp-forfait"
        assert result.employees[0].first_name == "Elsa"
        assert result.employees[0].last_name == "ANDRE"
        assert result.employees[0].rtt_remaining > 0
        assert result.employees[0].closure_required is True

    @patch(
        "app.modules.absences.application.leave_settings_queries.should_show_rtt_year_end_reminder",
        return_value=False,
    )
    @patch(
        "app.modules.absences.application.leave_settings_queries.get_adjustments_by_employees_year"
    )
    @patch(
        "app.modules.absences.application.leave_settings_queries.absence_repository"
    )
    @patch(
        "app.modules.absences.application.leave_settings_queries.get_employees_hire_dates_batch",
        return_value={"emp-forfait": "2020-01-01"},
    )
    @patch(
        "app.modules.absences.application.leave_settings_queries._list_active_employees"
    )
    @patch(
        "app.modules.absences.application.leave_settings_queries.get_leave_policy"
    )
    def test_keeps_already_closed_employee_with_positive_remaining(
        self,
        mock_get_policy,
        mock_list_employees,
        _mock_hire_dates,
        mock_absence_repo,
        mock_adjustments,
        _mock_reminder,
    ):
        mock_get_policy.return_value = LeavePolicySettings(
            rtt_use_forfait_jours_formula=True,
            rtt_forfait_cadres_only=True,
        )
        mock_list_employees.return_value = [
            {
                "id": "emp-forfait",
                "first_name": "Elsa",
                "last_name": "ANDRE",
                "statut": "Cadre forfait jour",
                "hire_date": "2020-01-01",
                "prior_service_months": 0,
                "specificites_paie": {},
            },
        ]
        mock_absence_repo.list_validated_for_employees.return_value = []
        mock_adjustments.return_value = {
            "emp-forfait": EmployeeLeaveAdjustment(
                rtt_forfeited_at="2026-12-15T00:00:00Z",
                rtt_forfeited_days=5.0,
            )
        }

        result = get_rtt_year_end_overview("co-1", year=2026)

        assert len(result.employees) == 1
        assert result.employees[0].already_closed is True
        assert result.employees[0].closure_required is False


def test_l_ecran_des_soldes_lit_une_annee_finie_a_son_31_decembre():
    """Le solde tapé pour 2025 se relit tel quel : droit et jours pris de 2025."""
    salarie = {"id": "e", "first_name": "A", "last_name": "B", "statut": "Cadre", "hire_date": "2020-01-01",
               "prior_service_months": 0, "specificites_paie": {}}
    with patch(f"{LECTURES}.get_leave_policy", return_value=LeavePolicySettings(rtt_annual_days=13)), patch(
        f"{LECTURES}._list_active_employees", return_value=[salarie]
    ), patch(f"{LECTURES}.get_employees_hire_dates_batch", return_value={"e": "2020-01-01"}), patch(
        f"{LECTURES}.absence_repository"
    ) as absences, patch(
        f"{LECTURES}.get_applicable_adjustments_by_employees",
        return_value={"e": EmployeeLeaveAdjustment(rtt_opening_balance=-6)},
    ), patch(f"{LECTURES}.get_repos_credits_by_employee_year", return_value={}), patch(
        f"{LECTURES}._hours_per_rest_day_overview", return_value=7.0
    ), patch(f"{LECTURES}.get_cp_seniority_grant", return_value=None), patch(
        f"{LECTURES}.droit_de_fractionnement_effectif", return_value=None
    ):
        absences.list_validated_for_employees.return_value = [
            {"employee_id": "e", "type": "rtt", "status": "validated", "selected_days": ["2025-03-03", "2025-03-04"]}
        ]
        assert get_leave_balances_overview("c", 2025).employees[0].rtt_remaining == 5.0
