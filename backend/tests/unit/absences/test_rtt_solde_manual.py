"""Tests unitaires — saisie manuelle solde RTT absolu."""

from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from app.modules.absences.application.leave_settings_commands import apply_rtt_solde_manual
from app.modules.absences.domain.leave_policy import EmployeeLeaveAdjustment, LeavePolicySettings


ICI = "app.modules.absences.application.leave_settings_commands"


@pytest.fixture(autouse=True)
def _droit_de_la_fiche():
    with patch(f"{ICI}._resolve_employee_rtt_base", return_value=13.0), patch(
        f"{ICI}.get_employee_adjustment", return_value=EmployeeLeaveAdjustment.empty()
    ):
        yield


def _ecrit(policy, *, droit, solde, poses=(), ligne=EmployeeLeaveAdjustment.empty()):
    with patch(f"{ICI}._ensure_employee_in_company"), patch(
        f"{ICI}.get_employee_hire_date", return_value="2020-01-01"
    ), patch(f"{ICI}._contexte_du_salarie", return_value=MagicMock(is_forfait=True)), patch(
        f"{ICI}.get_leave_policy", return_value=policy
    ), patch(f"{ICI}.absence_repository") as absences, patch(
        f"{ICI}._resolve_employee_rtt_base", return_value=droit
    ), patch(f"{ICI}.get_employee_adjustment", return_value=ligne), patch(f"{ICI}.upsert_employee_adjustment", return_value={}) as ecrire:
        absences.list_validated_for_employees.return_value = [
            {"type": "rtt", "status": "validated", "selected_days": list(poses)}
        ]
        apply_rtt_solde_manual("co-1", "emp-1", 2025, rtt_solde=solde)
    return ecrire.call_args.args[3]


def _ouverture_ecrite(policy, **cas):
    return _ecrit(policy, **cas)["rtt_opening_balance"]


def test_le_solde_tape_se_mesure_au_forfait_de_la_fiche():
    """43 jours donnent 1,46 RTT, pas 7,33 : le solde relu est celui tapé."""
    policy = LeavePolicySettings(rtt_annual_days=7.33)
    assert _ouverture_ecrite(policy, droit=1.46, solde=1.0) == -0.46


def test_des_rtt_pris_au_dela_du_droit_ne_comptent_pas_deux_fois():
    policy = LeavePolicySettings(rtt_annual_days=7.33)
    poses = ("2025-03-03", "2025-03-04", "2025-03-05")
    # Droit 1,46, 3 jours pris : - 1,54 ; pour afficher 2, l'ouverture est 3,54.
    assert _ouverture_ecrite(policy, droit=1.46, solde=2.0, poses=poses) == 3.54


def test_les_jours_deja_perdus_de_l_annee_se_retirent_aussi():
    """13 jours dont la perte est validée, solde tapé 2 : relu 2, pas 0."""
    ligne = EmployeeLeaveAdjustment(rtt_forfeited_at="2026-01-05", rtt_forfeited_days=13)
    policy = LeavePolicySettings(rtt_annual_days=13)
    assert _ouverture_ecrite(policy, droit=13.0, solde=2.0, ligne=ligne) == 2.0


def test_un_solde_tape_remplace_le_report_de_l_annee_d_avant():
    """Sa trace part : un RTT de décembre saisi ensuite ne touche plus ce solde."""
    ligne = EmployeeLeaveAdjustment(
        rtt_opening_balance=13, note="Import CP bulletin 09/2024 | Report des RTT 2024 : 13 j (0 pris)"
    )
    ecrit = _ecrit(LeavePolicySettings(rtt_annual_days=13), droit=13.0, solde=13.0, ligne=ligne)
    assert ecrit == {"rtt_opening_balance": 0.0, "note": "Import CP bulletin 09/2024"}


class TestApplyRttSoldeManual:
    @patch(
        "app.modules.absences.application.leave_settings_commands.upsert_employee_adjustment"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.compute_rtt_balance"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands._rtt_eligible_for_employee",
        return_value=True,
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.build_employee_cp_seniority_context"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.get_leave_policy"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.absence_repository"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.get_employee_hire_date",
        return_value="2020-01-01",
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands._ensure_employee_in_company"
    )
    @patch("app.modules.absences.application.leave_settings_commands.supabase")
    def test_converts_absolute_solde_to_opening_balance(
        self,
        mock_supabase,
        _mock_ensure,
        _mock_hire,
        mock_absence_repo,
        _mock_policy,
        mock_build_ctx,
        _mock_eligible,
        mock_compute_rtt,
        mock_upsert,
    ):
        mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
            data=[{"id": "emp-1", "statut": "Cadre"}]
        )
        mock_build_ctx.return_value = MagicMock(is_forfait=True)
        mock_absence_repo.list_validated_for_employees.return_value = []
        mock_compute_rtt.return_value = {"acquis": 3.0, "pris": 0.0, "solde": 3.0}
        mock_upsert.return_value = {
            "cp_n1_opening_balance": 5.0,
            "cp_n_opening_balance": 2.0,
            "rtt_opening_balance": 2.0,
            "rtt_forfeited_days": 0,
            "note": None,
        }

        result = apply_rtt_solde_manual(
            "co-1",
            "emp-1",
            2026,
            rtt_solde=5.0,
        )

        mock_upsert.assert_called_once()
        payload = mock_upsert.call_args.args[3]
        assert payload == {"rtt_opening_balance": 2.0}
        assert result.rtt_opening_balance == 2.0
        assert result.cp_n1_opening_balance == 5.0
        assert result.cp_n_opening_balance == 2.0

    @patch(
        "app.modules.absences.application.leave_settings_commands._ensure_employee_in_company"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.get_employee_hire_date",
        return_value=None,
    )
    def test_missing_hire_date_raises(self, _mock_hire, _mock_ensure):
        with pytest.raises(ValueError, match="Date d'embauche manquante"):
            apply_rtt_solde_manual("co-1", "emp-1", 2026, rtt_solde=1.0)

    @patch(
        "app.modules.absences.application.leave_settings_commands._rtt_eligible_for_employee",
        return_value=False,
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.build_employee_cp_seniority_context"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.get_leave_policy"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.get_employee_hire_date",
        return_value="2020-01-01",
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands._ensure_employee_in_company"
    )
    @patch("app.modules.absences.application.leave_settings_commands.supabase")
    def test_ineligible_employee_raises(
        self,
        mock_supabase,
        _mock_ensure,
        _mock_hire,
        _mock_policy,
        mock_build_ctx,
        _mock_eligible,
    ):
        mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
            data=[{"id": "emp-1", "statut": "Non-cadre"}]
        )
        mock_build_ctx.return_value = MagicMock(is_forfait=False)

        with pytest.raises(ValueError, match="non éligible"):
            apply_rtt_solde_manual("co-1", "emp-1", 2026, rtt_solde=1.0)

    @patch(
        "app.modules.absences.application.leave_settings_commands.upsert_employee_adjustment"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.compute_rtt_balance"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands._rtt_eligible_for_employee",
        return_value=True,
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.build_employee_cp_seniority_context"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.get_leave_policy"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.absence_repository"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.get_employee_hire_date",
        return_value="2020-01-01",
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands._ensure_employee_in_company"
    )
    @patch(
        "app.modules.absences.application.leave_settings_commands.get_employee_adjustment"
    )
    @patch("app.modules.absences.application.leave_settings_commands.supabase")
    def test_only_rtt_fields_sent_on_upsert(
        self,
        mock_supabase,
        mock_get_adj,
        _mock_ensure,
        _mock_hire,
        mock_absence_repo,
        _mock_policy,
        mock_build_ctx,
        _mock_eligible,
        mock_compute_rtt,
        mock_upsert,
    ):
        from app.modules.absences.domain.leave_policy import EmployeeLeaveAdjustment

        mock_get_adj.return_value = EmployeeLeaveAdjustment.empty()
        mock_supabase.table.return_value.select.return_value.eq.return_value.eq.return_value.limit.return_value.execute.return_value = MagicMock(
            data=[{"id": "emp-1"}]
        )
        mock_build_ctx.return_value = MagicMock()
        mock_absence_repo.list_validated_for_employees.return_value = []
        mock_compute_rtt.return_value = {"solde": 0.0}
        mock_upsert.return_value = {
            "cp_n1_opening_balance": 0,
            "cp_n_opening_balance": 0,
            "rtt_opening_balance": 4.5,
            "rtt_forfeited_days": 0,
            "note": "Reprise",
        }

        apply_rtt_solde_manual(
            "co-1",
            "emp-1",
            date.today().year,
            rtt_solde=4.5,
            note="Reprise",
        )

        payload = mock_upsert.call_args.args[3]
        assert set(payload.keys()) == {"rtt_opening_balance", "note"}
        assert payload["rtt_opening_balance"] == 4.5
        # La note utilisateur est enveloppée dans la note d'audit (qui, pour
        # un salarié repris, préserverait le marqueur « Import CP bulletin »
        # en tête — il pilote le mode de calcul CP/RTT).
        assert "Reprise" in payload["note"]
        assert "Ajustement manuel RH" in payload["note"]
