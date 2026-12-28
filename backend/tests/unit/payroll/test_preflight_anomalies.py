"""Tests unitaires — agrégation anomalies pré-paie."""

import calendar
from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from app.modules.modulation.domain.entities import ModulationSettings
from app.modules.payroll.application import preflight_anomalies
from app.shared.domain.periode_variables import FenetreVariables

_SERVICE = "app.modules.schedules.application.periode_a_saisir_service"


def _mois_civil(year: int, month: int) -> FenetreVariables:
    return FenetreVariables(
        debut=date(year, month, 1),
        fin=date(year, month, calendar.monthrange(year, month)[1]),
        origine="regle",
    )


@pytest.fixture(autouse=True)
def _periode_a_saisir_sur_le_mock_supabase():
    """La période à saisir (mois civil ∪ fenêtre) lit les plannings via son
    propre dépôt : on le fait lire les lignes que `_configure_supabase` a posées
    sur le mock du module, fenêtre = mois civil sauf si un test la remplace."""

    def _lignes(ids, year, month):
        rows = (
            preflight_anomalies.supabase.table("employee_schedules")
            .select("employee_id, planned_calendar, actual_hours")
            .eq("company_id", "")
            .eq("year", year)
            .eq("month", month)
            .in_("employee_id", ids)
            .execute()
            .data
            or []
        )
        return {str(r["employee_id"]): r for r in rows}

    with patch(f"{_SERVICE}.schedule_repository") as mock_repo, patch(
        f"{_SERVICE}.resoudre_fenetre_variables",
        side_effect=lambda cid, y, m, societe=None: _mois_civil(y, m),
    ), patch(
        "app.modules.payroll.application.preflight_anomalies.resoudre_fenetre_variables",
        side_effect=lambda cid, y, m, societe=None: _mois_civil(y, m),
    ), patch(
        "app.modules.payroll.application.preflight_anomalies.bulletins_sur_une_autre_fenetre",
        return_value=[],
    ):
        mock_repo.list_schedules_for_employees.side_effect = _lignes
        yield

COMPANY_ID = "550e8400-e29b-41d4-a716-446655440000"
EMP_ID = "660e8400-e29b-41d4-a716-446655440001"


def _full_june_2026_planned(base_hours: float = 8.0, *, day1_hours: float | None = None):
    rows = []
    for day in range(1, 31):
        from datetime import date

        dt = date(2026, 6, day)
        if dt.weekday() >= 5:
            rows.append({"jour": day, "type": "weekend", "heures_prevues": 0})
            continue
        hours = day1_hours if day == 1 and day1_hours is not None else base_hours
        rows.append({"jour": day, "type": "travail", "heures_prevues": hours})
    return rows


def _full_june_2026_actual(base_hours: float = 8.0, *, day1_hours: float | None = None):
    planned = _full_june_2026_planned(base_hours, day1_hours=day1_hours)
    actual = []
    for row in planned:
        if row["type"] == "weekend":
            actual.append({"jour": row["jour"], "type": "weekend", "heures_faites": 0})
            continue
        hours = (
            day1_hours
            if row["jour"] == 1 and day1_hours is not None
            else base_hours
        )
        actual.append({"jour": row["jour"], "type": "travail", "heures_faites": hours})
    return actual


def _employee():
    return {
        "id": EMP_ID,
        "first_name": "Jean",
        "last_name": "Dupont",
        "statut": "ouvrier",
        "team_id": None,
        "employment_status": "actif",
        "hire_date": "2020-01-06",
        "contract_type": "CDI",
        "date_naissance": "1980-08-14",
        "lieu_naissance": "ALBERTVILLE (73)",
        "adresse": {"rue": "1 rue du Test", "code_postal": "73200", "ville": "ALBERTVILLE"},
        "classification_conventionnelle": {"pcs": "674a"},
    }


def _configure_supabase(mock_supabase, *, schedules=None, resolutions=None, employees=None):
    employees_execute = MagicMock(data=employees if employees is not None else [_employee()])
    schedules_execute = MagicMock(data=schedules or [])
    resolutions_execute = MagicMock(data=resolutions or [])

    employees_chain = MagicMock()
    employees_chain.select.return_value.eq.return_value.in_.return_value.execute.return_value = (
        employees_execute
    )

    schedules_chain = MagicMock()
    schedules_chain.select.return_value.eq.return_value.eq.return_value.eq.return_value.in_.return_value.execute.return_value = (
        schedules_execute
    )

    resolutions_chain = MagicMock()
    resolutions_chain.select.return_value.eq.return_value.eq.return_value.eq.return_value.execute.return_value = (
        resolutions_execute
    )

    def table(name):
        if name == "employees":
            return employees_chain
        if name == "employee_schedules":
            return schedules_chain
        if name == "payroll_anomaly_resolutions":
            return resolutions_chain
        raise AssertionError(f"unexpected table {name}")

    mock_supabase.table.side_effect = table
    return employees_chain


def _default_mod_settings(**overrides) -> ModulationSettings:
    return ModulationSettings(**overrides)


class TestBuildPreflightAnomalies:
    @patch(f"{_SERVICE}.arrets_valides_reader")
    @patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    )
    @patch("app.modules.modulation.infrastructure.repository.get_modulation_settings")
    @patch("app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary")
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions")
    @patch("app.modules.payroll.application.preflight_anomalies.supabase")
    def test_des_arrets_illisibles_ne_font_pas_tomber_la_revue(
        self, mock_supabase, mock_resolutions, mock_badgeuse, mock_mod_settings, _mock_punch_reviews, mock_arrets
    ):
        mock_mod_settings.return_value = _default_mod_settings()
        _configure_supabase(
            mock_supabase,
            schedules=[
                {
                    "employee_id": EMP_ID,
                    "planned_calendar": {"calendrier_prevu": _full_june_2026_planned()},
                    "actual_hours": {
                        "calendrier_reel": _full_june_2026_actual(day1_hours=28)
                    },
                }
            ],
        )
        mock_resolutions.return_value = []
        mock_badgeuse.return_value = {}
        mock_arrets.par_salarie.side_effect = RuntimeError("réseau")

        with patch(
            "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
            return_value=[],
        ):
            result = preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, 6)

        assert "ecart_heures" in [a.type for a in result.anomalies]

    @patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    )
    @patch("app.modules.modulation.infrastructure.repository.get_modulation_settings")
    @patch("app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary")
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions")
    @patch("app.modules.payroll.application.preflight_anomalies.supabase")
    def test_un_salarie_en_sortie_est_controle(
        self, mock_supabase, mock_resolutions, mock_badgeuse, mock_mod_settings, _mock_punch_reviews
    ):
        """Départ créé, bulletin de sortie à faire : ses heures et ses conflits
        se contrôlent comme ceux d'un actif (02/10/2026 : « Aucun conflit » vert
        alors que la salariée en sortie n'était plus regardée)."""
        mock_mod_settings.return_value = _default_mod_settings()
        employees_chain = _configure_supabase(mock_supabase)
        mock_resolutions.return_value = []
        mock_badgeuse.return_value = {}

        with patch(
            "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
            return_value=[],
        ):
            preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, 6)

        employees_chain.select.return_value.eq.return_value.in_.assert_called_once_with(
            "employment_status", ["actif", "en_sortie", "en_onboarding"]
        )

    @patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    )
    @patch("app.modules.modulation.infrastructure.repository.get_modulation_settings")
    @patch("app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary")
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions")
    @patch("app.modules.payroll.application.preflight_anomalies.supabase")
    def test_ecart_heures_detected(
        self, mock_supabase, mock_resolutions, mock_badgeuse, mock_mod_settings, _mock_punch_reviews
    ):
        mock_mod_settings.return_value = _default_mod_settings()
        _configure_supabase(
            mock_supabase,
            schedules=[
                {
                    "employee_id": EMP_ID,
                    "planned_calendar": {"calendrier_prevu": _full_june_2026_planned()},
                    "actual_hours": {
                        "calendrier_reel": _full_june_2026_actual(day1_hours=28)
                    },
                }
            ],
        )
        mock_resolutions.return_value = []
        mock_badgeuse.return_value = {}

        with patch(
            "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
            return_value=[],
        ):
            result = preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, 6)

        types = [a.type for a in result.anomalies]
        assert "ecart_heures" in types
        ecart = next(a for a in result.anomalies if a.type == "ecart_heures")
        assert ecart.severity == "bloquant"
        assert ecart.status == "a_traiter"
        assert result.total_open >= 1

    @patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    )
    @patch("app.modules.modulation.infrastructure.repository.get_modulation_settings")
    @patch("app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary")
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions")
    @patch("app.modules.payroll.application.preflight_anomalies.supabase")
    def test_merge_justification(
        self, mock_supabase, mock_resolutions, mock_badgeuse, mock_mod_settings, _mock_punch_reviews
    ):
        mock_mod_settings.return_value = _default_mod_settings()
        _configure_supabase(
            mock_supabase,
            schedules=[
                {
                    "employee_id": EMP_ID,
                    "planned_calendar": {"calendrier_prevu": _full_june_2026_planned()},
                    "actual_hours": {
                        "calendrier_reel": _full_june_2026_actual(day1_hours=28)
                    },
                }
            ],
        )
        mock_resolutions.return_value = [
            {
                "employee_id": EMP_ID,
                "anomaly_type": "ecart_heures",
                "status": "justifie",
                "motif": "directeur_site",
                "commentaire": "OK directeur",
                "resolved_by": "user-1",
                "resolved_at": "2026-06-01T10:00:00+00:00",
            }
        ]
        mock_badgeuse.return_value = {}

        with patch(
            "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
            return_value=[],
        ):
            result = preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, 6)

        ecart = next(a for a in result.anomalies if a.type == "ecart_heures")
        assert ecart.status == "justifie"
        assert ecart.resolution is not None
        assert ecart.resolution.motif == "directeur_site"
        assert result.total_open == 0

    @patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    )
    @patch(
        "app.modules.modulation.application.overtime_routing_queries.list_overtime_routing"
    )
    @patch("app.modules.modulation.infrastructure.repository.get_modulation_settings")
    @patch("app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary")
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions")
    @patch("app.modules.payroll.application.preflight_anomalies.supabase")
    def test_hs_routing_pending_when_manual_policy(
        self,
        mock_supabase,
        mock_resolutions,
        mock_badgeuse,
        mock_mod_settings,
        mock_list_routing,
        _mock_punch_reviews,
    ):
        _configure_supabase(mock_supabase, schedules=[])
        mock_resolutions.return_value = []
        mock_badgeuse.return_value = {}
        mock_mod_settings.return_value = _default_mod_settings(hs_routing_policy="manual")
        mock_list_routing.return_value = [
            {
                "employee_id": EMP_ID,
                "employee_name": "Jean Dupont",
                "total_hs_hours": 4.5,
                "status": "pending",
            }
        ]

        with patch(
            "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
            return_value=[],
        ):
            result = preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, 6)

        routing = next(a for a in result.anomalies if a.type == "hs_routing_pending")
        assert routing.severity == "bloquant"
        assert routing.status == "a_traiter"
        assert "4.5" in routing.message

    @patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    )
    @patch(
        "app.modules.modulation.application.overtime_routing_queries.list_overtime_routing"
    )
    @patch("app.modules.modulation.infrastructure.repository.get_modulation_settings")
    @patch("app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary")
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions")
    @patch("app.modules.payroll.application.preflight_anomalies.supabase")
    def test_hs_routing_skipped_when_not_manual(
        self,
        mock_supabase,
        mock_resolutions,
        mock_badgeuse,
        mock_mod_settings,
        mock_list_routing,
        _mock_punch_reviews,
    ):
        _configure_supabase(mock_supabase, schedules=[])
        mock_resolutions.return_value = []
        mock_badgeuse.return_value = {}
        mock_mod_settings.return_value = _default_mod_settings(hs_routing_policy="account_all")

        with patch(
            "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
            return_value=[],
        ):
            result = preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, 6)

        mock_list_routing.assert_not_called()
        assert "hs_routing_pending" not in [a.type for a in result.anomalies]


class TestJustifyAnomaly:
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.upsert_resolution")
    def test_autre_requires_comment(self, mock_upsert):
        with pytest.raises(ValueError, match="commentaire"):
            preflight_anomalies.justify_anomaly(
                company_id=COMPANY_ID,
                employee_id=EMP_ID,
                year=2026,
                month=6,
                anomaly_type="ecart_heures",
                motif="autre",
                commentaire="",
                resolved_by="user-1",
            )
        mock_upsert.assert_not_called()

    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.upsert_resolution")
    def test_directeur_site_ok(self, mock_upsert):
        mock_upsert.return_value = {"status": "justifie"}
        row = preflight_anomalies.justify_anomaly(
            company_id=COMPANY_ID,
            employee_id=EMP_ID,
            year=2026,
            month=6,
            anomaly_type="ecart_heures",
            motif="directeur_site",
            commentaire=None,
            resolved_by="user-1",
        )
        assert row["status"] == "justifie"
        mock_upsert.assert_called_once()


class TestPeriodeASaisir:
    """L'anomalie « heures non saisies » juge la fenêtre des variables, pas le mois civil."""

    @patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    )
    @patch("app.modules.modulation.infrastructure.repository.get_modulation_settings")
    @patch("app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary")
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions")
    @patch("app.modules.payroll.application.preflight_anomalies.supabase")
    def test_des_jours_hors_fenetre_ne_font_pas_d_anomalie(
        self, mock_supabase, mock_resolutions, mock_badgeuse, mock_mod_settings, _mock_punch
    ):
        mock_mod_settings.return_value = _default_mod_settings()
        mock_resolutions.return_value = []
        mock_badgeuse.return_value = {}
        actual = [d for d in _full_june_2026_actual() if d["jour"] <= 19]  # S26 (22–26/06) non saisie
        _configure_supabase(
            mock_supabase,
            schedules=[
                {
                    "employee_id": EMP_ID,
                    "planned_calendar": {"calendrier_prevu": _full_june_2026_planned()},
                    "actual_hours": {"calendrier_reel": actual},
                }
            ],
        )

        # Fenêtre arrêtée au 21/06 (début au 1er pour ne pas dépendre d'une ligne de mai).
        with patch(
            f"{_SERVICE}.resoudre_fenetre_variables",
            return_value=FenetreVariables(debut=date(2026, 6, 1), fin=date(2026, 6, 21), origine="regle"),
        ), patch(
            "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
            return_value=[],
        ):
            result = preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, 6)

        # Les 22–26/06 et 29–30/06 sont hors fenêtre : informatifs, pas d'anomalie.
        assert [a for a in result.anomalies if a.type == "heures_non_saisies"] == []

    @patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    )
    @patch("app.modules.modulation.infrastructure.repository.get_modulation_settings")
    @patch("app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary")
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions")
    @patch("app.modules.payroll.application.preflight_anomalies.supabase")
    def test_un_jour_de_la_fenetre_manquant_fait_une_anomalie_datee(
        self, mock_supabase, mock_resolutions, mock_badgeuse, mock_mod_settings, _mock_punch
    ):
        mock_mod_settings.return_value = _default_mod_settings()
        mock_resolutions.return_value = []
        mock_badgeuse.return_value = {}
        actual = [d for d in _full_june_2026_actual() if d["jour"] != 15]
        _configure_supabase(
            mock_supabase,
            schedules=[
                {
                    "employee_id": EMP_ID,
                    "planned_calendar": {"calendrier_prevu": _full_june_2026_planned()},
                    "actual_hours": {"calendrier_reel": actual},
                }
            ],
        )

        with patch(
            "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
            return_value=[],
        ):
            result = preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, 6)

        anomalie = next(a for a in result.anomalies if a.type == "heures_non_saisies")
        assert anomalie.jours_manquants == ["2026-06-15"]
        assert anomalie.fenetre["debut"] == "2026-06-01"
        assert "15/06 (heures réelles non saisies)" in anomalie.message

    @patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    )
    @patch("app.modules.modulation.infrastructure.repository.get_modulation_settings")
    @patch("app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary")
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions")
    @patch("app.modules.payroll.application.preflight_anomalies.supabase")
    def test_un_salarie_qui_ne_pointe_pas_n_a_ni_jour_a_saisir_ni_ecart(
        self, mock_supabase, mock_resolutions, mock_badgeuse, mock_mod_settings, _mock_punch
    ):
        """Aucune heure réelle : le prévu fait foi au moteur, la revue ne reproche rien."""
        mock_mod_settings.return_value = _default_mod_settings()
        mock_resolutions.return_value = []
        mock_badgeuse.return_value = {}
        _configure_supabase(
            mock_supabase,
            schedules=[
                {
                    "employee_id": EMP_ID,
                    "planned_calendar": {"calendrier_prevu": _full_june_2026_planned()},
                    "actual_hours": {"calendrier_reel": []},
                }
            ],
        )

        with patch(
            "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
            return_value=[],
        ):
            result = preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, 6)

        assert {a.type for a in result.anomalies} & {"heures_non_saisies", "ecart_heures"} == set()

    @patch("app.modules.payroll.application.preflight_anomalies.bulletins_sur_une_autre_fenetre")
    @patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    )
    @patch("app.modules.modulation.infrastructure.repository.get_modulation_settings")
    @patch("app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary")
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions")
    @patch("app.modules.payroll.application.preflight_anomalies.supabase")
    def test_un_bulletin_calcule_sur_une_autre_fenetre_est_a_regenerer(
        self, mock_supabase, mock_resolutions, mock_badgeuse, mock_mod_settings, _mock_punch, mock_bulletins
    ):
        mock_mod_settings.return_value = _default_mod_settings()
        mock_resolutions.return_value = []
        mock_badgeuse.return_value = {}
        _configure_supabase(
            mock_supabase,
            schedules=[
                {
                    "employee_id": EMP_ID,
                    "planned_calendar": {"calendrier_prevu": _full_june_2026_planned()},
                    "actual_hours": {"calendrier_reel": _full_june_2026_actual()},
                }
            ],
        )
        mock_bulletins.return_value = [
            {"employee_id": EMP_ID, "status": "brouillon", "debut": "2026-06-01", "fin": "2026-06-21"}
        ]

        with patch(
            "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
            return_value=[],
        ):
            result = preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, 6)

        anomalie = next(a for a in result.anomalies if a.type == "fenetre_modifiee")
        assert anomalie.severity == "a_verifier"
        assert "01/06 → 21/06" in anomalie.message and "01/06 → 30/06" in anomalie.message
        assert anomalie.fenetre["fin"] == "2026-06-30"
        assert result.counts.fenetre_modifiee == 1

    @patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    )
    @patch("app.modules.modulation.infrastructure.repository.get_modulation_settings")
    @patch("app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary")
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions")
    @patch("app.modules.payroll.application.preflight_anomalies.supabase")
    def test_heures_saisies_un_jour_d_arret_sont_exposees(
        self, mock_supabase, mock_resolutions, mock_badgeuse, mock_mod_settings, _mock_punch
    ):
        """A2 : la liste de contrôle du mois lit `heures_sur_arret`, pas conflit_absence."""
        mock_mod_settings.return_value = _default_mod_settings()
        mock_resolutions.return_value = []
        mock_badgeuse.return_value = {}
        prevu = _full_june_2026_planned()
        for jour in prevu:
            if jour["jour"] == 15:
                jour.update(type="arret_maladie", heures_prevues=0.0)
        _configure_supabase(
            mock_supabase,
            schedules=[
                {
                    "employee_id": EMP_ID,
                    "planned_calendar": {"calendrier_prevu": prevu},
                    "actual_hours": {"calendrier_reel": _full_june_2026_actual()},
                }
            ],
        )

        with patch(
            "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
            return_value=[],
        ):
            result = preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, 6)

        assert [s.employee_id for s in result.heures_sur_arret] == [EMP_ID]
        jours = result.heures_sur_arret[0].jours
        assert any(j.get("jour") == 15 and j.get("heures", 0) > 0 for j in jours)


_PATCHES_REVUE = (
    patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    ),
    patch(
        "app.modules.modulation.infrastructure.repository.get_modulation_settings",
        return_value=ModulationSettings(),
    ),
    patch(
        "app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary",
        return_value={},
    ),
    patch(
        "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
        return_value=[],
    ),
)


def _revue(employees, *, resolutions=None, month=6):
    """La revue de juin 2026 sur ces fiches, sans planning."""
    with patch(
        "app.modules.payroll.application.preflight_anomalies.supabase"
    ) as mock_supabase, patch(
        "app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions",
        return_value=resolutions or [],
    ), _PATCHES_REVUE[0], _PATCHES_REVUE[1], _PATCHES_REVUE[2], _PATCHES_REVUE[3]:
        _configure_supabase(mock_supabase, employees=employees)
        return preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, month)


def _fiches_dsn(result):
    return [a for a in result.anomalies if a.type == "fiche_dsn"]


class TestFicheCompletePourLaDsn:
    """Une rubrique que DSN-VAL refuserait se complète sur la fiche avant la
    paie (septembre 2026 : 11 refus bloquants, presque tous des fiches)."""

    def test_une_fiche_complete_ne_dit_rien(self):
        assert _fiches_dsn(_revue([_employee()])) == []

    def test_un_cdd_sans_pcs_ni_motif_est_bloquant(self):
        cdd = {**_employee(), "contract_type": "CDD", "contract_end_date": "2026-12-18",
               "classification_conventionnelle": {}}
        result = _revue([cdd])
        (anomalie,) = _fiches_dsn(result)
        assert anomalie.severity == "bloquant"
        assert anomalie.status == "a_traiter"
        assert anomalie.message == (
            "Fiche à compléter pour la DSN : code PCS-ESE, motif de recours du CDD."
        )
        assert result.counts.fiche_dsn == 1
        # Sans planning, la fiche complète a déjà ses heures à saisir.
        assert result.counts.bloquant == _revue([_employee()]).counts.bloquant + 1

    def test_une_justification_ne_leve_pas_le_blocage(self):
        # Le seul remède est de compléter la fiche : une justification
        # enregistrée (même ancienne) ne range pas l'anomalie.
        cdd = {**_employee(), "contract_type": "CDD", "contract_end_date": "2026-12-18",
               "classification_conventionnelle": {"pcs": "674a"}}
        result = _revue([cdd], resolutions=[{
            "employee_id": EMP_ID, "anomaly_type": "fiche_dsn", "status": "justifie",
            "motif": "autre", "commentaire": "plus tard",
        }])
        (anomalie,) = _fiches_dsn(result)
        assert anomalie.status == "a_traiter"
        assert result.total_open == _revue([_employee()]).total_open + 1

    def test_un_embauche_du_mois_encore_en_onboarding_est_controle(self):
        nouveau = {**_employee(), "employment_status": "en_onboarding",
                   "hire_date": "2026-06-23", "date_naissance": None}
        (anomalie,) = _fiches_dsn(_revue([nouveau]))
        assert anomalie.message == (
            "Fiche à compléter pour la DSN : date de naissance. "
            "Encore en onboarding : passez-le en « Actif » pour générer son bulletin."
        )

    def test_un_onboarding_embauche_plus_tard_n_est_pas_du_mois(self):
        futur = {**_employee(), "employment_status": "en_onboarding",
                 "hire_date": "2026-07-01", "date_naissance": None}
        assert _revue([futur]).anomalies == []

    def test_un_contrat_fini_avant_le_mois_n_est_pas_dans_sa_dsn(self):
        # Octobre 2026 : un CDD fini le 11/09, resté « en sortie », était
        # signalé alors qu'il n'est plus déclaré.
        parti = {**_employee(), "employment_status": "en_sortie", "contract_type": "CDD",
                 "contract_end_date": "2026-05-29", "classification_conventionnelle": {}}
        assert _fiches_dsn(_revue([parti])) == []

    def test_une_fin_avant_l_entree_est_dite(self):
        # Une année mal tapée n'est pas un contrat fini avant le mois.
        faute = {**_employee(), "contract_type": "CDD", "hire_date": "2026-06-01",
                 "contract_end_date": "2025-12-18",
                 "classification_conventionnelle": {"pcs": "674a", "motif_recours": "02"}}
        (anomalie,) = _fiches_dsn(_revue([faute]))
        assert "fin de contrat (18/12/2025) avant son début (01/06/2026)" in anomalie.message
        # Le second contrat d'une même fiche part de son propre début.
        second = {**faute, "hire_date": "2020-01-06", "specificites_paie": {
            "dsn_reprise": {"date_debut_contrat": "2026-06-01"}}}
        (anomalie,) = _fiches_dsn(_revue([second]))
        assert "avant son début (01/06/2026)" in anomalie.message

    def test_un_contrat_qui_finit_dans_le_mois_reste_controle(self):
        sortant = {**_employee(), "employment_status": "en_sortie", "contract_type": "CDD",
                   "contract_end_date": "2026-06-01", "classification_conventionnelle": {}}
        (anomalie,) = _fiches_dsn(_revue([sortant]))
        assert anomalie.message == (
            "Fiche à compléter pour la DSN : code PCS-ESE, motif de recours du CDD."
        )

    def test_l_onboarding_n_entre_pas_dans_le_controle_des_heures(self):
        nouveau = {**_employee(), "employment_status": "en_onboarding",
                   "hire_date": "2026-06-01"}
        result = _revue([nouveau])
        assert result.anomalies == []


class TestJustifierUneFicheDsn:
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.upsert_resolution")
    def test_la_fiche_dsn_ne_se_justifie_pas(self, mock_upsert):
        with pytest.raises(ValueError, match="fiche"):
            preflight_anomalies.justify_anomaly(
                company_id=COMPANY_ID,
                employee_id=EMP_ID,
                year=2026,
                month=6,
                anomaly_type="fiche_dsn",
                motif="autre",
                commentaire="plus tard",
                resolved_by="user-1",
            )
        mock_upsert.assert_not_called()


class TestAbsentATyper:
    """Case « absent » de l'import : un jour marqué sans type est bloquant dans
    la revue pré-paie, comme à la génération (retour d'Elsa du 28/10/2026)."""

    @patch(
        "app.modules.schedules.infrastructure.punch_accounting_repository.list_overtime_reviews",
        return_value=[],
    )
    @patch("app.modules.modulation.infrastructure.repository.get_modulation_settings")
    @patch("app.modules.payroll.application.preflight_anomalies.badgeuse_service.get_company_period_summary")
    @patch("app.modules.payroll.application.preflight_anomalies.preflight_repository.list_resolutions")
    @patch("app.modules.payroll.application.preflight_anomalies.supabase")
    def test_un_jour_absent_sans_type_est_bloquant(
        self, mock_supabase, mock_resolutions, mock_badgeuse, mock_mod_settings, _mock_punch_reviews
    ):
        mock_mod_settings.return_value = _default_mod_settings()
        prevu = _full_june_2026_planned()
        reel = _full_june_2026_actual()
        prevu[9] = {"jour": 10, "type": "absent_a_typer", "heures_prevues": 8.0}
        reel[9] = {"jour": 10, "type": "absent_a_typer", "heures_faites": None}
        _configure_supabase(
            mock_supabase,
            schedules=[{
                "employee_id": EMP_ID,
                "planned_calendar": {"calendrier_prevu": prevu},
                "actual_hours": {"calendrier_reel": reel},
            }],
        )
        mock_resolutions.return_value = []
        mock_badgeuse.return_value = {}

        with patch(
            "app.modules.absences.infrastructure.repository.absence_repository.list_validated_for_employees",
            return_value=[],
        ):
            result = preflight_anomalies.build_preflight_anomalies(COMPANY_ID, 2026, 6)

        absents = [a for a in result.anomalies if a.type == "absent_a_typer"]
        assert len(absents) == 1
        assert absents[0].severity == "bloquant"
        assert absents[0].jours_manquants == ["2026-06-10"]
        assert absents[0].message.startswith("Jean a un jour marqué « absent » sans type")
        assert result.counts.absent_a_typer == 1
        assert result.counts.bloquant >= 1
        assert "heures_non_saisies" not in [a.type for a in result.anomalies]
        assert "ecart_heures" not in [a.type for a in result.anomalies]


class TestArretAConfirmer:
    """R-194 : erreur injectée, un arrêt à la fin du mois et un mois suivant au planning plein."""

    SEPTEMBRE = [
        {"jour": jour, "type": "arret_maladie", "date_fin_arret_reel": "2026-09-30"}
        for jour in range(1, 31)
    ]

    def _octobre(self):
        prevus = [{"jour": jour, "type": "travail", "heures_prevues": 7} for jour in range(1, 32)]
        return {EMP_ID: {"planned_calendar": {"calendrier_prevu": prevus}, "actual_hours": {}}}

    def _anomalies(self, calendriers, schedule, absences=None):
        with patch.object(preflight_anomalies, "_calendriers_du_mois_precedent", return_value=calendriers):
            return preflight_anomalies._anomalies_arrets_a_confirmer(
                COMPANY_ID, 2026, 10, [_employee()], schedule, absences or {}, {}
            )

    def test_un_arret_a_la_fin_du_mois_se_signale(self):
        anomalies = self._anomalies({EMP_ID: self.SEPTEMBRE}, self._octobre())
        assert len(anomalies) == 1
        anomalie = anomalies[0]
        assert anomalie.type == "arret_a_confirmer"
        assert anomalie.severity == "a_verifier"
        assert "payé plein" in anomalie.message

    def test_rien_si_le_mois_precedent_n_a_pas_d_arret(self):
        assert self._anomalies({}, self._octobre()) == []

    def test_une_reprise_justifiee_reste_visible_comme_traitee(self):
        resolution = {
            f"{EMP_ID}:arret_a_confirmer": {"status": "justifie", "motif": "autre", "commentaire": "Repris le 1er"}
        }
        with patch.object(
            preflight_anomalies, "_calendriers_du_mois_precedent", return_value={EMP_ID: self.SEPTEMBRE}
        ):
            anomalies = preflight_anomalies._anomalies_arrets_a_confirmer(
                COMPANY_ID, 2026, 10, [_employee()], self._octobre(), {}, resolution
            )
        assert anomalies[0].status == "justifie"

    def test_une_panne_de_lecture_n_arrete_pas_la_revue(self):
        with patch.object(
            preflight_anomalies, "_calendriers_du_mois_precedent", side_effect=RuntimeError("base injoignable")
        ):
            assert (
                preflight_anomalies._anomalies_arrets_a_confirmer(
                    COMPANY_ID, 2026, 10, [_employee()], self._octobre(), {}, {}
                )
                == []
            )

    def test_le_compteur_compte_l_arret_a_confirmer(self):
        anomalies = self._anomalies({EMP_ID: self.SEPTEMBRE}, self._octobre())
        assert preflight_anomalies._build_counts(anomalies).arret_a_confirmer == 1
