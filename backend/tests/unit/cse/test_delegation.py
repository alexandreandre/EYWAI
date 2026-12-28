"""
Tests unitaires — calcul heures de délégation CSE (domain).
"""

from datetime import date

import pytest

from app.modules.cse.domain.delegation import (
    DelegationHourRecord,
    MonthlyBalanceInput,
    aggregate_exceptional_by_month,
    aggregate_hours_by_month,
    annual_register_row,
    compute_monthly_balance,
    compute_rolling_balances,
    credit_base,
    monthly_cap,
    validate_transfer,
)
from app.modules.cse.domain.delegation_bareme import (
    heures_mensuelles_legales,
    lookup_bareme_row,
)


def _mois(**champs):
    base = {"year": 2026, "month": 6, "role": "titulaire", "reference_headcount": 100}
    return compute_monthly_balance(MonthlyBalanceInput(**{**base, **champs}))


def _suite(months, pris=None, recu=None, cede=None, role="titulaire", effectif=30):
    return compute_rolling_balances(
        role=role,
        reference_headcount=effectif,
        monthly_hours_override=None,
        monthly_consumed=pris or {},
        monthly_transfers_in=recu or {},
        monthly_transfers_out=cede or {},
        months=months,
    )


class TestBaremeR2314:
    @pytest.mark.parametrize(
        ("effectif", "titulaires", "heures"),
        [(11, 1, 10), (24, 1, 10), (25, 2, 10), (49, 2, 10), (50, 4, 18), (75, 5, 19)]
        + [(100, 6, 21), (199, 9, 21), (200, 10, 22), (499, 12, 22), (10000, 35, 34)],
    )
    def test_tableau(self, effectif, titulaires, heures):
        ligne = lookup_bareme_row(effectif)
        assert (ligne.nb_titulaires, heures_mensuelles_legales(effectif)) == (
            titulaires,
            heures,
        )

    def test_effectif_sous_11(self):
        assert heures_mensuelles_legales(5) == 0.0
        assert lookup_bareme_row(5) is None


class TestCreditBase:
    def test_titulaire_bareme(self):
        assert credit_base("titulaire", 100, None) == 21.0

    def test_secretaire_comme_titulaire(self):
        assert credit_base("secretaire", 100, None) == 21.0

    def test_suppleant_zero(self):
        assert credit_base("suppleant", 100, None) == 0.0

    def test_override_prioritaire(self):
        assert credit_base("titulaire", 100, 30.0) == 30.0


class TestMonthlyBalance:
    def test_restant_simple(self):
        detail = _mois(consumed_hours=5.0)
        assert detail.credit_base == 21.0
        assert detail.monthly_cap == 31.5
        assert detail.remaining_hours == 16.0
        assert detail.overrun_hours == 0.0

    def test_plafond_une_fois_et_demie(self):
        assert _mois(prior_monthly_unused={(2026, 5): 50.0}).available_hours == 31.5

    def test_depassement(self):
        detail = _mois(consumed_hours=25.0)
        assert detail.overrun_hours == 4.0
        assert detail.is_over_limit is True
        assert detail.warnings[0].startswith("4 h de plus que le crédit du mois")

    def test_report_12_mois(self):
        """Juillet 2025 à mai 2026 comptent ; mai 2025 est trop ancien."""
        prior = {(2025, m): 2.0 for m in range(5, 13)}
        prior.update({(2026, m): 1.0 for m in range(1, 6)})
        # juin à décembre 2025 (7 × 2) + janvier à mai 2026 (5 × 1)
        assert _mois(prior_monthly_unused=prior).reported_available == 19.0

    def test_heures_cedees_restent_sous_le_plafond(self):
        """Cession retirée du crédit du mois, pas du plafond."""
        detail = _mois(
            reference_headcount=30,
            prior_monthly_unused={(2026, 5): 10.0},
            transfers_out=4.0,
        )
        assert detail.available_hours == 15.0  # 6 du mois + 10 de report, maximum 15

    def test_circonstances_exceptionnelles_a_part(self):
        detail = _mois(consumed_hours=21.0, exceptional_hours=6.0)
        assert detail.remaining_hours == 0.0
        assert detail.overrun_hours == 0.0
        assert detail.exceptional_hours == 6.0


class TestSuppleant:
    def test_plafond_sur_le_credit_d_un_titulaire(self):
        assert monthly_cap(0.0, 10.0) == 15.0
        detail = _mois(role="suppleant", reference_headcount=30, transfers_in=5.0)
        assert (detail.credit_base, detail.monthly_cap) == (0.0, 15.0)
        assert detail.available_hours == 5.0

    def test_heures_recues_non_reportees(self):
        mois = [(2026, 1), (2026, 2)]
        soldes = _suite(mois, recu={(2026, 1): 5.0}, role="suppleant")
        assert soldes[(2026, 2)].reported_available == 0.0


class TestRollingBalances:
    def test_enchaine_les_reports(self):
        soldes = _suite(
            [(2026, 1), (2026, 2)], pris={(2026, 1): 10.0, (2026, 2): 5.0}, effectif=100
        )
        assert soldes[(2026, 1)].remaining_hours == 11.0
        assert soldes[(2026, 2)].reported_available == 11.0

    def test_report_recu_non_reporte_deux_fois(self):
        """Trois mois sans rien prendre : 10 puis 20 h de report, pas 10 puis 25."""
        soldes = _suite([(2026, 1), (2026, 2), (2026, 3)])
        assert soldes[(2026, 2)].reported_available == 10.0
        assert soldes[(2026, 3)].reported_available == 20.0
        assert soldes[(2026, 3)].available_hours == 15.0

    def test_report_utilise_disparait(self):
        """12 h prises en février : 10 du mois et 2 du report de janvier."""
        soldes = _suite([(2026, 1), (2026, 2), (2026, 3)], pris={(2026, 2): 12.0})
        assert soldes[(2026, 2)].reported_used == 2.0
        assert soldes[(2026, 3)].reported_available == 8.0

    def test_reliquat_perdu_apres_12_mois(self):
        mois = [(2025, m) for m in range(1, 13)] + [(2026, 1), (2026, 2)]
        pris = {m: 10.0 for m in mois if m != (2025, 1)}
        soldes = _suite(mois, pris=pris)
        assert soldes[(2026, 1)].reported_available == 10.0
        assert soldes[(2026, 2)].reported_available == 0.0

    def test_heures_recues_utilisees_en_premier(self):
        soldes = _suite(
            [(2026, 1), (2026, 2)], pris={(2026, 1): 6.0}, recu={(2026, 1): 4.0}
        )
        assert soldes[(2026, 2)].reported_available == 8.0


class TestOrigineDesHeures:
    def test_exceptionnelles_comptees_a_part(self):
        heures = [
            DelegationHourRecord(date(2026, 6, 2), 3.0),
            DelegationHourRecord(date(2026, 6, 9), 2.0, "exceptionnelle"),
        ]
        assert aggregate_hours_by_month(heures) == {(2026, 6): 3.0}
        assert aggregate_exceptional_by_month(heures) == {(2026, 6): 2.0}


class TestRegistreAnnuel:
    def test_report_utilise_et_non_disponible(self):
        soldes = _suite([(2025, 12), (2026, 1), (2026, 2)], pris={(2026, 1): 13.0})
        ligne = annual_register_row(2026, soldes)
        assert ligne["theoretical_credit"] == 20.0
        assert ligne["consumed"] == 13.0
        assert ligne["reported_used"] == 3.0
        assert ligne["remaining_end_year"] == 15.0

    def test_annee_sans_mois(self):
        assert annual_register_row(2030, _suite([(2026, 1)]))["consumed"] == 0.0


def _cession(**champs):
    base = {
        "from_role": "titulaire",
        "from_credit_base": 10.0,
        "from_month_transfers_out": 0.0,
        "from_month_consumed": 0.0,
        "to_credit_base": 10.0,
        "titulaire_credit": 10.0,
        "hours": 5.0,
        "to_month_transfers_in": 0.0,
        "employer_notified_at": date(2026, 5, 20),
        "usage_date": date(2026, 6, 1),
    }
    return validate_transfer(**{**base, **champs})


class TestValidateTransfer:
    def test_sans_remarque(self):
        assert _cession() == (True, [])

    def test_cedant_doit_etre_titulaire(self):
        ok, msgs = _cession(from_role="suppleant", from_credit_base=0.0)
        assert ok is False
        assert "titulaire" in msgs[0].lower()

    def test_pas_plus_que_le_credit_du_mois(self):
        ok, msgs = _cession(hours=4.0, from_month_transfers_out=7.0)
        assert ok is False
        assert "encore céder 3 h" in msgs[0]

    def test_suppleant_sans_faux_avertissement(self):
        """Le plafond d'un suppléant suit le crédit d'un titulaire, pas zéro."""
        assert _cession(to_credit_base=0.0) == (True, [])

    def test_beneficiaire_au_dela_du_maximum(self):
        ok, msgs = _cession(hours=6.0)
        assert ok is True
        assert "plus de 15 h dans le mois" in msgs[0]

    def test_information_de_l_employeur(self):
        ok, msgs = _cession(employer_notified_at=None)
        assert ok is True
        assert "8 jours" in msgs[0]
        _, msgs = _cession(employer_notified_at=date(2026, 5, 30))
        assert "à partir du 07/06/2026" in msgs[0]
