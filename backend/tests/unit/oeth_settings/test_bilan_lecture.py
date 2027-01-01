"""Le bilan OETH : l'ouvrir n'enregistre rien, un bilan déclaré ne change plus."""

from __future__ import annotations

from unittest.mock import patch

import pytest

from app.modules.oeth_settings.application import commands, queries
from app.modules.oeth_settings.schemas.requests import AnnualReviewStatusUpdate
from app.modules.oeth_settings.schemas.responses import OethSettings

Q = "app.modules.oeth_settings.application.queries"


class _Bilans:
    """La table des bilans, en mémoire."""

    def __init__(self):
        self.lignes: dict[int, dict] = {}
        self.ecrits = 0

    def get_review(self, _company, year):
        ligne = self.lignes.get(year)
        return dict(ligne) if ligne else None

    def upsert_review(self, company, year, data):
        self.ecrits += 1
        self.lignes[year] = {
            **self.lignes.get(year, {}),
            **data,
            "id": f"b-{year}",
            "company_id": company,
            "employment_year": year,
        }
        return dict(self.lignes[year])

    def list_reviews(self, _company):
        return [dict(ligne) for ligne in self.lignes.values()]

    def list_externes(self, _company, _year):
        return []

    list_deductions = list_externes
    list_ecap = list_externes


@pytest.fixture
def base():
    """Une société de 50 salariés en moyenne, sans travailleur handicapé."""
    bilans = _Bilans()
    ema = {"ema_assujettissement": 50.0, "ema_boeth_interne": 0.0, "ema_ecap": 0.0}
    with (
        patch(f"{Q}.oeth_annual_repository", bilans),
        patch(
            "app.modules.oeth_settings.application.commands.oeth_annual_repository",
            bilans,
        ),
        patch(f"{Q}.load_oeth_config", return_value={}),
        patch(f"{Q}.load_smic_horaire", return_value=12.02),
        patch(f"{Q}.load_employees_for_oeth", return_value=[]),
        patch(f"{Q}.ecap_job_codes", return_value=set()),
        patch(
            f"{Q}.get_oeth_settings",
            return_value=OethSettings(
                company_id="co", oeth_assujetti=True, taux_obligation=0.06
            ),
        ),
        patch(
            f"{Q}.calculator.compute_ema_from_employees", side_effect=lambda *_: dict(ema)
        ),
    ):
        yield bilans, ema


def test_ouvrir_le_bilan_n_enregistre_rien(base):
    bilans, _ = base
    vu = queries.get_annual_review("co", 2026)
    assert vu.quota_boeth == 3
    assert vu.contribution_due > 0
    assert (bilans.ecrits, bilans.lignes) == (0, {})


def test_recalculer_enregistre_ce_que_l_ecran_montre(base):
    bilans, _ = base
    vu = queries.get_annual_review("co", 2026)
    enregistre = queries.compute_annual_review("co", 2026)
    assert bilans.ecrits == 1
    assert enregistre.contribution_due == vu.contribution_due


def test_bilan_declare_relu_tel_quel_quand_l_effectif_change(base):
    bilans, ema = base
    declare = commands.update_annual_review_status(
        "co", 2026, AnnualReviewStatusUpdate(status="declared")
    )
    ecrits = bilans.ecrits
    ema["ema_assujettissement"] = 120.0

    relu = queries.get_annual_review("co", 2026)
    queries.enregistrer_bilan_non_declare("co", 2026)
    dsn = queries.build_dsn_payload("co", 2026)

    assert bilans.ecrits == ecrits
    assert (relu.status, relu.quota_boeth) == ("declared", 3)
    assert relu.ema_assujettissement == 50.0
    assert relu.contribution_due == declare.contribution_due
    assert dsn.cotisations_etablissement[2]["S21.G00.82.001"] == (
        f"{declare.contribution_due:.2f}"
    )


def test_bilan_declare_recalcule_si_la_rh_le_demande(base):
    _, ema = base
    commands.update_annual_review_status(
        "co", 2026, AnnualReviewStatusUpdate(status="declared")
    )
    ema["ema_assujettissement"] = 120.0
    assert queries.compute_annual_review("co", 2026).quota_boeth == 7


def test_la_dsn_d_avril_garde_le_bilan_en_cours(base):
    """Sans ligne enregistrée, la surcontribution des trois ans ne se verrait jamais."""
    bilans, _ = base
    for year in (2023, 2024, 2025):
        queries.enregistrer_bilan_non_declare("co", year)
    assert sorted(bilans.lignes) == [2023, 2024, 2025]
    assert queries.get_annual_review("co", 2026).surcontribution_applicable
