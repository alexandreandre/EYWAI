"""Tests calcul CSG IJSS bulletin."""

from __future__ import annotations

import pytest

from app.modules.payroll.engine.ijss_bulletin import (
    build_rappel_ijss_net_prime,
    compute_ijss_csg_lines,
)


class TestComputeIjssCsgLines:
    def test_brut_448(self):
        lignes, total_csg, net = compute_ijss_csg_lines(
            448.0,
            {"csg_ijss": {"taux_deductible": 0.038, "taux_non_deductible": 0.029}},
            annee=2026,
        )
        assert len(lignes) == 2
        assert total_csg == pytest.approx(30.01, abs=0.02)
        assert net == pytest.approx(448 - total_csg, 2)

    def test_zero_brut(self):
        lignes, total, net = compute_ijss_csg_lines(0, {}, annee=2026)
        assert lignes == []
        assert total == 0
        assert net == 0


class TestTauxDe2027:
    """Loi n° 2026-1331 du 30/12/2026, art. 20 : maladie et accident du travail à
    9,20 %, dont 6,80 % déductibles ; la maternité garde 6,20 %."""

    BAREME_DE_2026 = {"csg_ijss": {"taux_deductible": 0.038, "taux_non_deductible": 0.029}}

    def test_le_taux_plein_vaut_des_janvier_2027_meme_si_la_base_garde_2026(self):
        lignes, total, net = compute_ijss_csg_lines(1000.0, self.BAREME_DE_2026, annee=2027)
        assert [(l["taux_salarial"], l["montant_salarial"]) for l in lignes] == [
            (0.068, 68.0),
            (0.029, 29.0),
        ]
        assert (total, net) == (97.0, 903.0)

    def test_un_bulletin_de_2026_garde_le_taux_de_sa_base(self):
        assert compute_ijss_csg_lines(1000.0, self.BAREME_DE_2026, annee=2026)[1] == 67.0

    def test_la_maternite_garde_l_ancien_taux(self):
        _, total, _ = compute_ijss_csg_lines(1000.0, None, annee=2027, maternite=True)
        assert total == 67.0

    @pytest.mark.parametrize(
        ("libelle", "net"),
        [("Rappel IJSS maladie", 903.0), ("Rappel IJSS maternité", 933.0), ("Rappel IJSS paternité", 933.0)],
    )
    def test_le_rappel_suit_la_nature_de_l_arret(self, libelle, net):
        prime = build_rappel_ijss_net_prime(
            prime_id="rappel_ijss", libelle=libelle, montant=-1000.0, baremes_maladie=None, annee=2027
        )
        assert prime["montant"] == net


class TestBuildRappelIjssNetPrime:
    def test_negative_rappel_creates_net_counterpart(self):
        prime = build_rappel_ijss_net_prime(
            prime_id="rappel_ijss",
            libelle="Rappel IJSS (régularisation janvier)",
            montant=-40.89,
            baremes_maladie={
                "csg_ijss": {
                    "taux_deductible": 0.038,
                    "taux_non_deductible": 0.029,
                }
            },
            annee=2026,
        )

        assert prime == {
            "prime_id": "rappel_ijss_net",
            "libelle": "IJSS nettes (rappel)",
            "montant": 38.15,
            "is_rappel_ijss": True,
        }

    @pytest.mark.parametrize(
        ("libelle", "montant"),
        [
            ("Prime exceptionnelle", -40.89),
            ("Rappel IJSS", 40.89),
        ],
    )
    def test_unrelated_or_positive_input_is_ignored(self, libelle, montant):
        assert (
            build_rappel_ijss_net_prime(
                prime_id=libelle.lower().replace(" ", "_"),
                libelle=libelle,
                montant=montant,
                baremes_maladie={},
                annee=2026,
            )
            is None
        )
