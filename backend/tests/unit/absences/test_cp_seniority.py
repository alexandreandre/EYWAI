"""Tests CP ancienneté — barème plasturgie et intégration soldes."""

from __future__ import annotations

from datetime import date

import pytest


from app.modules.absences.domain.cp_seniority import (
    CpSenioritySettings,
    EmployeeCpSeniorityContext,
    compute_cp_seniority_grant,
    resolve_employee_category,
)
from app.modules.absences.domain.leave_policy import LeavePolicySettings, EmployeeLeaveAdjustment
from app.modules.absences.domain.rules import (
    compute_absence_balances,
    compute_cp_period_balances,
    get_available_conge_paye_days,
)


def _settings_enabled() -> CpSenioritySettings:
    return CpSenioritySettings(
        enabled=True,
        preset="plasturgie_idcc_0292",
    )


def _hire_years_ago(years: int, ref: date) -> date:
    return date(ref.year - years, ref.month, min(ref.day, 28))


class TestCpSeniorityEngine:
    def test_disabled_returns_zero(self):
        ref = date(2026, 5, 31)
        ctx = EmployeeCpSeniorityContext(
            hire_date=_hire_years_ago(6, ref),
            statut="Non-Cadre",
        )
        grant = compute_cp_seniority_grant(
            CpSenioritySettings.disabled(), ctx, ref
        )
        assert grant.days_granted == 0

    def test_ouvrier_four_years_zero(self):
        ref = date(2026, 5, 31)
        ctx = EmployeeCpSeniorityContext(
            hire_date=_hire_years_ago(4, ref),
            statut="Non-Cadre",
        )
        grant = compute_cp_seniority_grant(_settings_enabled(), ctx, ref)
        assert grant.days_granted == 0

    def test_ouvrier_five_years_no_day(self):
        """R-385 : la convention ne donne de congés d'ancienneté qu'aux cadres."""
        ref = date(2026, 5, 31)
        ctx = EmployeeCpSeniorityContext(
            hire_date=_hire_years_ago(5, ref),
            statut="Non-Cadre",
        )
        grant = compute_cp_seniority_grant(_settings_enabled(), ctx, ref)
        assert grant.days_granted == 0
        assert grant.category == "ouvrier_etam"

    def test_ouvrier_twelve_years_no_day(self):
        ref = date(2026, 5, 31)
        ctx = EmployeeCpSeniorityContext(
            hire_date=_hire_years_ago(12, ref),
            statut="Non-Cadre",
        )
        grant = compute_cp_seniority_grant(_settings_enabled(), ctx, ref)
        assert grant.days_granted == 0

    def test_cadre_three_years_one_day(self):
        ref = date(2026, 5, 31)
        ctx = EmployeeCpSeniorityContext(
            hire_date=_hire_years_ago(3, ref),
            statut="Cadre",
        )
        grant = compute_cp_seniority_grant(_settings_enabled(), ctx, ref)
        assert grant.days_granted == 1
        assert grant.category == "cadre"

    def test_cadre_ten_years_three_days_total_not_cumulative(self):
        ref = date(2026, 5, 31)
        ctx = EmployeeCpSeniorityContext(
            hire_date=_hire_years_ago(10, ref),
            statut="Cadre",
        )
        grant = compute_cp_seniority_grant(_settings_enabled(), ctx, ref)
        assert grant.days_granted == 3

    def test_forfait_reduction(self):
        ref = date(2026, 5, 31)
        ctx = EmployeeCpSeniorityContext(
            hire_date=_hire_years_ago(10, ref),
            statut="Cadre au forfait jour",
        )
        grant = compute_cp_seniority_grant(_settings_enabled(), ctx, ref)
        assert grant.days_granted == 3
        assert grant.forfait_days_reduction == 3

    def test_prior_service_reaches_tier_earlier(self):
        ref = date(2026, 5, 31)
        ctx = EmployeeCpSeniorityContext(
            hire_date=_hire_years_ago(1, ref),
            statut="Cadre",
            prior_service_months=24,
        )
        settings = CpSenioritySettings(
            enabled=True,
            preset="plasturgie_idcc_0292",
            seniority_basis="include_prior_service",
        )
        grant = compute_cp_seniority_grant(settings, ctx, ref)
        assert grant.days_granted == 1

    def test_resolve_category_cadre(self):
        assert (
            resolve_employee_category(
                EmployeeCpSeniorityContext(hire_date=date.today(), statut="Cadre")
            )
            == "cadre"
        )
        assert (
            resolve_employee_category(
                EmployeeCpSeniorityContext(
                    hire_date=date.today(), statut="Non-Cadre"
                )
            )
            == "ouvrier_etam"
        )


class TestLewisAgreementPreset:
    def _lewis_settings(self) -> CpSenioritySettings:
        return CpSenioritySettings(
            enabled=True,
            preset="lewis_agreement",
        )

    def test_two_years_one_day(self):
        ref = date(2026, 5, 31)
        ctx = EmployeeCpSeniorityContext(
            hire_date=_hire_years_ago(2, ref),
            statut="Non-Cadre",
        )
        grant = compute_cp_seniority_grant(self._lewis_settings(), ctx, ref)
        assert grant.days_granted == 1

    def test_age_45_adds_day(self):
        ref = date(2026, 5, 31)
        birth = date(1980, 1, 1)
        ctx = EmployeeCpSeniorityContext(
            hire_date=_hire_years_ago(2, ref),
            statut="Non-Cadre",
            birth_date=birth,
        )
        grant = compute_cp_seniority_grant(self._lewis_settings(), ctx, ref)
        assert grant.days_granted == 2

    def test_forfait_one_year(self):
        ref = date(2026, 5, 31)
        ctx = EmployeeCpSeniorityContext(
            hire_date=_hire_years_ago(1, ref),
            statut="Cadre au forfait jour",
        )
        grant = compute_cp_seniority_grant(self._lewis_settings(), ctx, ref)
        assert grant.days_granted == 1
        assert grant.category == "forfait"

    def test_seniority_reference_date_basis(self):
        ref = date(2026, 5, 31)
        ctx = EmployeeCpSeniorityContext(
            hire_date=date(2024, 1, 1),
            statut="Non-Cadre",
            seniority_reference_date=date(2022, 1, 1),
        )
        settings = CpSenioritySettings(
            enabled=True,
            preset="lewis_agreement",
            seniority_basis="seniority_reference_date",
        )
        grant = compute_cp_seniority_grant(settings, ctx, ref)
        assert grant.days_granted == 1


class TestCpSeniorityBalanceIntegration:
    def test_les_jours_naissent_a_la_fin_de_la_periode_dans_le_n_1(self):
        """Convention de la métallurgie, art. 89 : le droit s'apprécie à l'expiration
        de la période de référence. Rien dans le N en cours."""
        ref = date(2026, 6, 15)
        hire = date(2016, 1, 1)
        ctx = EmployeeCpSeniorityContext(hire_date=hire, statut="Cadre")
        settings = _settings_enabled()
        periods = compute_cp_period_balances(
            hire,
            [],
            ref,
            policy=LeavePolicySettings(),
            cp_seniority=settings,
            employee_ctx=ctx,
        )
        sans = compute_cp_period_balances(hire, [], ref, policy=LeavePolicySettings())
        assert periods["cp_seniority_n1"] == 3
        assert periods["n1_remaining"] == sans["n1_remaining"] + 3
        assert periods["cp_seniority_n"] == 0
        assert periods["n_remaining"] == sans["n_remaining"]

    @pytest.mark.parametrize("mois", (9, 10, 12))
    def test_un_solde_repris_les_comprend_deja(self, mois):
        """Allumer (ou éteindre) les congés d'ancienneté ne change jamais un solde repris
        de l'ancien logiciel (10/11/2026 : 1 à 3 jours de trop chez LEWIS et Cartol)."""
        hire = date(2016, 1, 1)
        ctx = EmployeeCpSeniorityContext(hire_date=hire, statut="Cadre")
        reprise = EmployeeLeaveAdjustment(
            cp_n1_opening_balance=-8.0, cp_n_opening_balance=-0.01, cp_opening_reference_date=date(2026, 9, 30)
        )
        ref = date(2026, mois, 28) if mois != 9 else date(2026, 9, 30)
        communs = dict(policy=LeavePolicySettings(), adjustment=reprise)
        eteint = compute_cp_period_balances(hire, [], ref, **communs)
        allume = compute_cp_period_balances(
            hire, [], ref, cp_seniority=_settings_enabled(), employee_ctx=ctx, **communs
        )
        assert (allume["n1_remaining"], allume["n_remaining"]) == (eteint["n1_remaining"], eteint["n_remaining"])

    def test_au_1er_juin_suivant_ils_s_ajoutent_au_solde_repris(self):
        hire = date(2016, 1, 1)
        ctx = EmployeeCpSeniorityContext(hire_date=hire, statut="Cadre")
        reprise = EmployeeLeaveAdjustment(cp_n_opening_balance=-2.0, cp_opening_reference_date=date(2026, 9, 30))
        communs = dict(policy=LeavePolicySettings(), adjustment=reprise)
        mai = compute_cp_period_balances(hire, [], date(2027, 5, 31), **communs)
        juin = compute_cp_period_balances(
            hire, [], date(2027, 6, 30), cp_seniority=_settings_enabled(), employee_ctx=ctx, **communs
        )
        assert juin["n1_remaining"] == mai["n_remaining"] + 3

    def test_available_cp_includes_seniority(self):
        ref = date(2026, 6, 15)
        hire = date(2016, 1, 1)
        ctx = EmployeeCpSeniorityContext(hire_date=hire, statut="Cadre")
        settings = _settings_enabled()
        available = get_available_conge_paye_days(
            hire,
            [],
            ref,
            cp_seniority=settings,
            employee_ctx=ctx,
        )
        legal_only = get_available_conge_paye_days(hire, [], ref)
        assert available > legal_only
        assert available - legal_only >= 2.9

    def test_compute_absence_balances_breakdown(self):
        ref = date(2026, 6, 15)
        hire = date(2016, 1, 1)
        ctx = EmployeeCpSeniorityContext(hire_date=hire, statut="Cadre")
        settings = _settings_enabled()
        soldes = compute_absence_balances(
            hire,
            [],
            ref,
            cp_seniority=settings,
            employee_ctx=ctx,
        )
        assert soldes["cp_seniority_days"] == 3
        assert soldes["conges_payes"]["acquis"] >= 3


class TestForfaitJoursRecognition:
    """Le forfait-jours se lit dans `is_forfait_jour`, pas dans le libellé du statut.

    En base, `statut` ne vaut que « Cadre » ou « Non-Cadre » : chercher le mot
    « forfait » dedans ne reconnaissait jamais personne, et privait de RTT les
    salariés au forfait alors qu'eux seuls y ont droit.
    """

    def test_forfait_jour_reconnu_depuis_le_drapeau(self):
        ctx = EmployeeCpSeniorityContext(
            hire_date=date(2020, 1, 1), statut="Cadre", is_forfait_jour=True
        )
        assert ctx.is_forfait is True

    def test_cadre_sans_forfait_jour_nest_pas_au_forfait(self):
        ctx = EmployeeCpSeniorityContext(hire_date=date(2020, 1, 1), statut="Cadre")
        assert ctx.is_forfait is False

    def test_contexte_construit_depuis_la_fiche_salarie(self):
        from app.modules.absences.application.cp_seniority_queries import (
            build_employee_cp_seniority_context,
        )

        ctx = build_employee_cp_seniority_context(
            {"hire_date": "2020-01-01", "statut": "Cadre", "is_forfait_jour": True}
        )
        assert ctx.is_forfait is True
