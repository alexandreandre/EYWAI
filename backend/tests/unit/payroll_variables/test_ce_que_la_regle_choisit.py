"""Ce qui limite ce qu'une règle automatique paie : la pré-paie ne se tait que sans choix."""

from __future__ import annotations

import pytest

from app.modules.payroll_variables.domain.rules import ce_que_la_regle_choisit


def _regle(rule_type, **conditions):
    return {"rule_type": rule_type, "conditions": {"exclure_cadres": True, **conditions}}


class TestSansChoix:
    def test_montant_fixe(self):
        assert ce_que_la_regle_choisit(_regle("fixed_monthly", employee_ids=["x"])) is None

    def test_chaque_jour_travaille(self):
        assert ce_que_la_regle_choisit(_regle("per_worked_day", heures_par_jour=0.5)) is None

    def test_assiduite_lue_au_calendrier(self):
        # La « Prime d'assiduité » de LEWIS : chaque semaine sans absence.
        assert (
            ce_que_la_regle_choisit(
                _regle("per_week_without_absence", absence_types=[], periode_assiduite="semaine")
            )
            is None
        )
        assert (
            ce_que_la_regle_choisit(
                _regle("per_week_without_absence", periode_assiduite="mois", proratiser_temps_partiel=True)
            )
            is None
        )

    def test_cles_d_un_autre_type_ignorees(self):
        # Comme à la génération : un montant fixe garde des conditions d'astreinte oubliées.
        assert ce_que_la_regle_choisit(_regle("fixed_monthly", requires_astreinte=True)) is None


class TestAvecChoix:
    def test_plages_d_heure_de_debut(self):
        regle = _regle(
            "per_worked_day",
            plages_debut=[{"de": "03:00", "a": "05:00"}, {"de": "11:00", "a": "13:00"}],
        )
        assert ce_que_la_regle_choisit(regle) == "ne paie que certains postes (début 03-05 h ou 11-13 h)"

    def test_plage_et_seuil_d_heures(self):
        regle = _regle("per_worked_day", plages_debut=[{"de": "19:00", "a": "23:00"}], min_heures=6)
        assert ce_que_la_regle_choisit(regle) == "ne paie que certains postes (début 19-23 h, d'au moins 6 h)"

    def test_seuil_de_postes_verrouilles(self):
        regle = _regle("per_week_without_absence", periode_assiduite="semaine", min_locked_shifts_per_week=3)
        assert ce_que_la_regle_choisit(regle) == "ne paie que les semaines d'au moins 3 postes"

    def test_assiduite_sans_periode(self):
        assert ce_que_la_regle_choisit(_regle("per_week_without_absence", absence_types=["maladie"]))

    @pytest.mark.parametrize(
        "rule_type",
        [
            "per_shift_type",
            "per_night_hour",
            "per_astreinte_week",
            "per_astreinte_week_tiered",
            "per_astreinte_weekend_km",
            "per_astreinte_weekend_majoration",
            "transport_domicile_travail",
            "per_modulation_payout",
            "type_inconnu",
        ],
    )
    def test_types_qui_choisissent(self, rule_type):
        assert ce_que_la_regle_choisit(_regle(rule_type))

    def test_types_de_poste_nommes(self):
        regle = _regle("per_shift_type", shift_type_codes=["NUIT"])
        assert ce_que_la_regle_choisit(regle) == "ne paie que certains types de poste (NUIT)"
