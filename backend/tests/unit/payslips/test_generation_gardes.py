"""
Tests des gardes de génération (lot 3 — génération sûre).

Task 1 : calendrier manquant/incomplet → refus 422, sauf force explicite tracé.
Tout passe par le point d'entrée réel `generate_payslip` (jamais un helper privé) ;
Supabase est toujours moqué (aucune connexion réseau).
"""

from __future__ import annotations

import calendar as _calendar
import logging
from contextlib import ExitStack, contextmanager
from datetime import date
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.modules.payslips.application.commands import generate_payslip
from app.modules.payslips.application.dto import (
    GeneratePayslipInput,
    PayslipBadRequestError,
    PayslipCalendarIncompleteError,
)
from app.modules.schedules.domain.periode_a_saisir import PeriodeASaisir
from app.shared.domain.periode_variables import FenetreVariables

_SERVICE = "app.modules.schedules.application.periode_a_saisir_service"


@pytest.fixture(autouse=True)
def _bulletin_de_mai_pas_encore_remis():
    """Ces tests jouent un bulletin de mai 2026 validé et régénérable : le jour
    est le 20/05, avant sa remise au salarié du 01/06 (D4, test_bulletin_remis.py)."""
    from app.modules.payslips.application import commands as cmds
    from app.modules.payslips.application import comparison_service as cs

    with (
        patch.object(cmds, "aujourd_hui_local", return_value=date(2026, 5, 20)),
        patch.object(cmds, "jour_de_la_societe", return_value=1),
        # La lecture de l'état n'a pas de base ici : elle refuserait la validation (R-327).
        patch.object(cs, "_etat_actuel_du_bulletin", return_value=None),
    ):
        yield


def _fenetre(debut: date, fin: date) -> FenetreVariables:
    return FenetreVariables(debut=debut, fin=fin, origine="regle")


@contextmanager
def _doublure_plannings(schedule_row, fenetre: FenetreVariables | None = None):
    """La période à saisir lit une fenêtre donnée (mois civil de mai 2026 par
    défaut : les tests historiques gardent leur sens) et le dépôt des plannings
    rend la même ligne pour tout mois demandé. Rend la doublure du dépôt."""
    with ExitStack() as pile:
        pile.enter_context(
            patch(
                f"{_SERVICE}.resoudre_fenetre_variables",
                return_value=fenetre or _fenetre(date(2026, 5, 1), date(2026, 5, 31)),
            )
        )
        mock_repo = pile.enter_context(patch(f"{_SERVICE}.schedule_repository"))
        mock_repo.list_schedules_for_employees.return_value = (
            {"emp-1": schedule_row} if schedule_row else {}
        )
        yield mock_repo


def _periode_vide(year: int = 2026, month: int = 5) -> PeriodeASaisir:
    """Une période sans rien à saisir, pour les gardes qui ne testent pas le calendrier."""
    dernier = _calendar.monthrange(year, month)[1]
    bornes = (date(year, month, 1), date(year, month, dernier))
    return PeriodeASaisir(bornes[0], bornes[1], bornes, bornes, ())

_COMPLETE_EMPLOYEE = {
    "id": "emp-1",
    "company_id": "co-1",
    "employment_status": "actif",
    "hire_date": "2020-01-15",
    "nir": "1850574001234",
    "date_naissance": "1985-05-01",
    "adresse": {"ville": "Paris"},
    "coordonnees_bancaires": {"iban": "FR7630001007941234567890185"},
    "salaire_de_base": {"montant": 2500},
    "contract_type": "CDI",
    "statut": "Non-Cadre",
    "is_forfait_jour": False,
}


def _schedule_complet(year: int, month: int) -> dict:
    """Ligne employee_schedules avec un mois entièrement saisi (7 h/jour prévu = réel)."""
    days = _calendar.monthrange(year, month)[1]
    return {
        "planned_calendar": {
            "calendrier_prevu": [
                {"jour": d, "type": "travail", "heures_prevues": 7.0}
                for d in range(1, days + 1)
            ]
        },
        "actual_hours": {
            "calendrier_reel": [
                {"jour": d, "heures_faites": 7.0} for d in range(1, days + 1)
            ]
        },
    }


def _schedule_semaine_ouvree(year: int, month: int, *, reel_jusqu_au: int | None) -> dict:
    """Prévu : travail en semaine, repos le week-end ; réel saisi jusqu'au jour donné."""
    days = _calendar.monthrange(year, month)[1]
    prevu, reel = [], []
    for d in range(1, days + 1):
        if date(year, month, d).weekday() >= 5:
            prevu.append({"jour": d, "type": "repos", "heures_prevues": 0.0})
            continue
        prevu.append({"jour": d, "type": "travail", "heures_prevues": 7.0})
        if reel_jusqu_au is not None and d <= reel_jusqu_au:
            reel.append({"jour": d, "heures_faites": 7.0})
    return {
        "planned_calendar": {"calendrier_prevu": prevu},
        "actual_hours": {"calendrier_reel": reel},
    }


def _schedule_avec_ecart(year: int, month: int) -> dict:
    """Mois complet mais avec un écart significatif planifié/réel (10 h faites vs 7 h)."""
    row = _schedule_complet(year, month)
    for d in row["actual_hours"]["calendrier_reel"]:
        d["heures_faites"] = 10.0
    return row


class TestGardeCalendrierIncomplet:
    """Task 1 : la génération refuse un calendrier manquant ou incomplet."""

    def _patches(self, schedule_row, fenetre: FenetreVariables | None = None):
        return (
            patch(
                "app.modules.payslips.application.commands._employee_repository"
            ),
            patch(
                "app.modules.payslips.application.commands.employee_statut_reader"
            ),
            patch(
                "app.modules.payslips.application.commands.payslip_generator_provider"
            ),
            _doublure_plannings(schedule_row, fenetre),
            patch(
                "app.modules.payslips.application.commands._fetch_existing_payslip",
                return_value=None,
            ),
        )

    def test_mois_sans_calendrier_refuse_et_generateur_non_appele(self):
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=5)
        p_repo, p_reader, p_provider, p_sched, p_valide = self._patches(None)
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            with pytest.raises(PayslipCalendarIncompleteError):
                generate_payslip(cmd)

        mock_provider.generate_heures.assert_not_called()
        mock_provider.generate_forfait.assert_not_called()

    def test_mois_partiellement_saisi_refuse(self):
        """Un seul jour de travail sans réel saisi suffit à bloquer."""
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=5)
        row = _schedule_complet(2026, 5)
        row["actual_hours"]["calendrier_reel"] = row["actual_hours"][
            "calendrier_reel"
        ][:-1]  # dernier jour non saisi
        p_repo, p_reader, p_provider, p_sched, p_valide = self._patches(row)
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            with pytest.raises(PayslipCalendarIncompleteError):
                generate_payslip(cmd)

        mock_provider.generate_heures.assert_not_called()

    def test_force_genere_avec_warning_et_trace(self, caplog):
        cmd = GeneratePayslipInput(
            employee_id="emp-1",
            year=2026,
            month=5,
            force_calendrier_incomplet=True,
            requested_by="user-rh-1",
        )
        mock_result = {"status": "success", "message": "OK", "download_url": "u"}
        p_repo, p_reader, p_provider, p_sched, p_valide = self._patches(None)
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_provider.generate_heures.return_value = mock_result
            # Le logger applicatif a propagate=False (app/core/logging.py:165) :
            # caplog ne le voit jamais via root, on attache son handler au
            # vrai logger du module.
            import app.modules.payslips.application.commands as commands_mod

            logger_module = commands_mod.logger
            logger_module.addHandler(caplog.handler)
            ancien_niveau = logger_module.level
            logger_module.setLevel(logging.WARNING)
            try:
                result = generate_payslip(cmd)
            finally:
                logger_module.removeHandler(caplog.handler)
                logger_module.setLevel(ancien_niveau)

        mock_provider.generate_heures.assert_called_once()
        codes = [
            w.get("code") for w in (result.warnings or []) if isinstance(w, dict)
        ]
        assert "calendrier_incomplet_force" in codes
        assert any(
            "calendrier" in m.lower() and "user-rh-1" in m
            for m in (r.getMessage() for r in caplog.records)
        )

    def test_le_forcage_est_conserve_sur_le_bulletin(self):
        """L'avertissement de forçage n'était que dans la réponse : la ligne le perdait au rechargement."""
        cmd = GeneratePayslipInput(
            employee_id="emp-1", year=2026, month=5, force_calendrier_incomplet=True
        )
        mock_result = {
            "status": "success",
            "message": "OK",
            "download_url": "u",
            "payslip_id": "p-1",
        }
        p_repo, p_reader, p_provider, p_sched, p_valide = self._patches(None)
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            with patch(
                "app.modules.payslips.application.commands.supabase"
            ) as mock_supabase:
                table = mock_supabase.table.return_value
                table.select.return_value.eq.return_value.maybe_single.return_value.execute.return_value.data = {
                    "payslip_data": {"salaire_brut": 2200.0}
                }
                mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
                mock_reader.get_employee_statut.return_value = "Non-Cadre"
                mock_provider.generate_heures.return_value = mock_result
                generate_payslip(cmd)

        ecrit = table.update.call_args.args[0]["payslip_data"]
        assert ecrit["salaire_brut"] == 2200.0
        assert [a["code"] for a in ecrit["avertissements_forces"]] == [
            "calendrier_incomplet_force"
        ]

    def test_mois_complet_genere_sans_warning(self):
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=5)
        mock_result = {"status": "success", "message": "OK", "download_url": "u"}
        p_repo, p_reader, p_provider, p_sched, p_valide = self._patches(
            _schedule_complet(2026, 5)
        )
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_provider.generate_heures.return_value = mock_result
            result = generate_payslip(cmd)

        mock_provider.generate_heures.assert_called_once()
        assert not [
            w
            for w in (result.warnings or [])
            if isinstance(w, dict) and w.get("code") == "calendrier_incomplet_force"
        ]

    def test_mois_avec_ecart_ne_bloque_pas(self):
        """Seul `a_saisir` bloque : un écart planifié/réel n'empêche pas la génération."""
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=5)
        mock_result = {"status": "success", "message": "OK", "download_url": "u"}
        p_repo, p_reader, p_provider, p_sched, p_valide = self._patches(
            _schedule_avec_ecart(2026, 5)
        )
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_provider.generate_heures.return_value = mock_result
            generate_payslip(cmd)

        mock_provider.generate_heures.assert_called_once()

    def test_juillet_colorplast_bloque_sur_juin_pas_sur_la_fin_de_juillet(self):
        """Fenêtre 22/06 → 26/07 : juin vide bloque, les 27–31/07 n'entrent pas en compte."""
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=7)
        row = _schedule_semaine_ouvree(2026, 7, reel_jusqu_au=24)
        p_repo, p_reader, p_provider, p_sched, p_valide = self._patches(
            row, fenetre=_fenetre(date(2026, 6, 22), date(2026, 7, 26))
        )
        with p_repo as mock_repo, p_reader as mock_reader, p_provider, p_sched as mock_sched, p_valide:
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            # Juillet saisi jusqu'au 24 ; aucune ligne pour juin.
            mock_sched.list_schedules_for_employees.side_effect = lambda ids, y, m: (
                {"emp-1": row} if (y, m) == (2026, 7) else {}
            )
            with pytest.raises(PayslipCalendarIncompleteError) as exc:
                generate_payslip(cmd)

        assert "22/06–26/06, 29/06–30/06" in str(exc.value)
        assert exc.value.details["jours_manquants"][0] == "2026-06-22"
        assert exc.value.details["jours_informatifs"] == [
            f"2026-07-{j}" for j in range(27, 32)
        ]
        assert exc.value.details["fenetre"]["semaines"] == [26, 27, 28, 29, 30]

    def test_des_jours_hors_fenetre_seuls_ne_bloquent_pas_et_ne_font_pas_d_alerte(self):
        """Le mois civil dépasse la fenêtre tous les mois : le dire à chaque
        génération serait une alerte permanente, donc aucune (retour Alexandre 21/09)."""
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=7)
        juillet = _schedule_semaine_ouvree(2026, 7, reel_jusqu_au=24)
        juin = _schedule_semaine_ouvree(2026, 6, reel_jusqu_au=30)
        mock_result = {"status": "success", "message": "OK", "download_url": "u"}
        p_repo, p_reader, p_provider, p_sched, p_valide = self._patches(
            juillet, fenetre=_fenetre(date(2026, 6, 22), date(2026, 7, 26))
        )
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched as mock_sched, p_valide:
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_provider.generate_heures.return_value = mock_result
            mock_sched.list_schedules_for_employees.side_effect = lambda ids, y, m: (
                {"emp-1": juillet if m == 7 else juin}
            )
            result = generate_payslip(cmd)

        mock_provider.generate_heures.assert_called_once()
        assert not [w for w in (result.warnings or []) if isinstance(w, dict)]

    def test_une_semaine_a_vide_et_une_semaine_non_importee_refusent_avec_les_jours(self):
        """Septembre 2026, fenêtre 24/08 → 20/09 : S35 créée à vide, S37 jamais
        importée. Le moteur compterait S35 à 0 h (−39 h) et effacerait les heures
        sup du mois : la génération refuse et nomme les jours."""
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=9)
        aout = _schedule_semaine_ouvree(2026, 8, reel_jusqu_au=31)
        for entree in aout["actual_hours"]["calendrier_reel"]:
            if 24 <= entree["jour"] <= 28:
                entree["heures_faites"] = None
        septembre = _schedule_semaine_ouvree(2026, 9, reel_jusqu_au=20)
        septembre["actual_hours"]["calendrier_reel"] = [
            e for e in septembre["actual_hours"]["calendrier_reel"] if not 7 <= e["jour"] <= 11
        ]
        p_repo, p_reader, p_provider, p_sched, p_valide = self._patches(
            None, fenetre=_fenetre(date(2026, 8, 24), date(2026, 9, 20))
        )
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched as mock_sched, p_valide:
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_sched.list_schedules_for_employees.side_effect = lambda ids, y, m: (
                {"emp-1": aout if m == 8 else septembre}
            )
            with pytest.raises(PayslipCalendarIncompleteError) as exc:
                generate_payslip(cmd)

        mock_provider.generate_heures.assert_not_called()
        assert "24/08–28/08, 07/09–11/09 (heures réelles non saisies)" in str(exc.value)
        assert exc.value.details["jours_manquants"][:5] == [
            f"2026-08-{jour}" for jour in range(24, 29)
        ]

    def test_un_salarie_qui_ne_pointe_pas_genere_sans_refus(self):
        """Aucune heure réelle sur la période : le prévu fait foi, comme au moteur."""
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=5)
        mock_result = {"status": "success", "message": "OK", "download_url": "u"}
        p_repo, p_reader, p_provider, p_sched, p_valide = self._patches(
            _schedule_semaine_ouvree(2026, 5, reel_jusqu_au=None)
        )
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_provider.generate_heures.return_value = mock_result
            result = generate_payslip(cmd)

        mock_provider.generate_heures.assert_called_once()
        assert not [w for w in (result.warnings or []) if isinstance(w, dict)]

    def test_le_forcage_nomme_les_jours_forces(self):
        cmd = GeneratePayslipInput(
            employee_id="emp-1",
            year=2026,
            month=5,
            force_calendrier_incomplet=True,
            requested_by="user-rh-1",
        )
        row = _schedule_complet(2026, 5)
        row["actual_hours"]["calendrier_reel"] = row["actual_hours"]["calendrier_reel"][:-1]
        mock_result = {"status": "success", "message": "OK", "download_url": "u"}
        p_repo, p_reader, p_provider, p_sched, p_valide = self._patches(row)
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_provider.generate_heures.return_value = mock_result
            result = generate_payslip(cmd)

        warning = next(w for w in result.warnings if w["code"] == "calendrier_incomplet_force")
        assert warning["jours_manquants"] == ["2026-05-31"]
        assert "31/05" in warning["message"]


class TestRouteGenerate422CalendrierIncomplet:
    """Mapping HTTP : PayslipCalendarIncompleteError → 422 {code, message}."""

    def _rh_user(self):
        from app.modules.users.schemas.responses import CompanyAccess, User

        access = CompanyAccess(
            company_id="co-1", company_name="Co", role="rh", is_primary=True
        )
        return User(
            id="user-rh-1",
            email="rh@test.co",
            first_name="R",
            last_name="H",
            is_platform_admin=False,
            is_group_admin=False,
            accessible_companies=[access],
            active_company_id="co-1",
        )

    def test_route_mappe_en_422_avec_code(self, client: TestClient):
        from app.core.security import get_current_user

        with patch(
            "app.modules.payslips.api.router.generate_payslip",
            side_effect=PayslipCalendarIncompleteError(
                "Calendrier du mois incomplet — saisissez les heures avant de générer.",
                {"jours_manquants": ["2026-05-31"], "fenetre": {"debut": "2026-05-01"}},
            ),
        ), patch(
            "app.modules.payslips.api.router.access_control_service."
            "require_employee_access"
        ):
            app.dependency_overrides[get_current_user] = self._rh_user
            try:
                response = client.post(
                    "/api/actions/generate-payslip",
                    json={"employee_id": "emp-1", "year": 2026, "month": 5},
                )
            finally:
                app.dependency_overrides.pop(get_current_user, None)

        assert response.status_code == 422
        detail = response.json()["detail"]
        assert detail["code"] == "calendrier_incomplet"
        assert "alendrier" in detail["message"]
        assert detail["jours_manquants"] == ["2026-05-31"]
        assert detail["fenetre"] == {"debut": "2026-05-01"}

    def test_route_transmet_force_et_auteur(self, client: TestClient):
        from app.core.security import get_current_user

        with patch(
            "app.modules.payslips.api.router.generate_payslip"
        ) as mock_gen, patch(
            "app.modules.payslips.api.router.access_control_service."
            "require_employee_access"
        ):
            mock_gen.return_value = MagicMock(
                status="success",
                message="OK",
                download_url="u",
                payslip_id="ps-1",
                warnings=[{"code": "calendrier_incomplet_force"}],
            )
            app.dependency_overrides[get_current_user] = self._rh_user
            try:
                response = client.post(
                    "/api/actions/generate-payslip",
                    json={
                        "employee_id": "emp-1",
                        "year": 2026,
                        "month": 5,
                        "force_calendrier_incomplet": True,
                    },
                )
            finally:
                app.dependency_overrides.pop(get_current_user, None)

        assert response.status_code == 200
        cmd = mock_gen.call_args[0][0]
        assert cmd.force_calendrier_incomplet is True
        assert cmd.requested_by == "user-rh-1"
        assert response.json()["warnings"] == [
            {"code": "calendrier_incomplet_force"}
        ]

    def test_route_transmet_le_contrat_du_bulletin(self, client: TestClient):
        """Mois partagé : le bulletin de l'ancien contrat se régénère par sa clé (D3)."""
        from app.core.security import get_current_user

        with patch("app.modules.payslips.api.router.generate_payslip") as mock_gen, patch(
            "app.modules.payslips.api.router.access_control_service.require_employee_access"
        ):
            mock_gen.return_value = MagicMock(
                status="success", message="OK", download_url="u", payslip_id="ps-1", warnings=[]
            )
            app.dependency_overrides[get_current_user] = self._rh_user
            try:
                response = client.post(
                    "/api/actions/generate-payslip",
                    json={"employee_id": "emp-1", "year": 2026, "month": 11, "contract_period_id": "periode-1"},
                )
            finally:
                app.dependency_overrides.pop(get_current_user, None)

        assert response.status_code == 200
        assert mock_gen.call_args[0][0].contract_period_id == "periode-1"


class TestGardeBulletinValide:
    """Task 2 : un bulletin validé n'est plus écrasable en silence."""

    def _patches(self, existing_payslip):
        return (
            patch("app.modules.payslips.application.commands._employee_repository"),
            patch("app.modules.payslips.application.commands.employee_statut_reader"),
            patch("app.modules.payslips.application.commands.payslip_generator_provider"),
            patch(
                "app.modules.payslips.application.commands._periode_a_saisir",
                return_value=_periode_vide(),
            ),
            patch(
                "app.modules.payslips.application.commands._fetch_existing_payslip",
                return_value=existing_payslip,
            ),
        )

    def test_regenerer_un_bulletin_valide_sans_force_est_refuse(self):
        from app.modules.payslips.application.commands import generate_payslip
        from app.modules.payslips.application.dto import (
            GeneratePayslipInput,
            PayslipValidatedError,
        )

        existing = {"id": "p-1", "status": "valide", "payslip_data": {}, "url": "u"}
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=5)
        p_repo, p_reader, p_provider, p_cal, p_fetch = self._patches(existing)
        with p_repo as mock_repo, p_reader, p_provider as mock_provider, p_cal, p_fetch:
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            with pytest.raises(PayslipValidatedError):
                generate_payslip(cmd)
        mock_provider.generate_heures.assert_not_called()
        mock_provider.generate_forfait.assert_not_called()

    def test_force_archive_avant_generation_puis_remet_en_brouillon(self):
        from app.modules.payslips.application import commands as mod
        from app.modules.payslips.application.dto import GeneratePayslipInput

        existing = {
            "id": "p-1",
            "status": "valide",
            "payslip_data": {"net_a_payer": 1000, "alerts_status": {"R01": "acquittee"}},
            "url": "ancien.pdf",
            "edit_history": [],
        }
        ordre = []
        cmd = GeneratePayslipInput(
            employee_id="emp-1", year=2026, month=5,
            regenerer_bulletin_valide=True,
            requested_by="user-rh-1", requested_by_name="RH Test",
        )
        p_repo, p_reader, p_provider, p_cal, p_fetch = self._patches(existing)
        with (
            p_repo as mock_repo,
            p_reader as mock_reader,
            p_provider as mock_provider,
            p_cal,
            p_fetch,
            patch.object(mod, "_archive_before_regeneration") as mock_archive,
            patch.object(mod, "_reset_payslip_flags_after_regeneration") as mock_reset,
        ):
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_archive.side_effect = lambda *a, **k: ordre.append("archive")
            mock_provider.generate_heures.side_effect = lambda **k: (
                ordre.append("generation") or {"status": "success", "message": "OK", "download_url": "u"}
            )
            mock_reset.side_effect = lambda *a, **k: ordre.append("reset")
            result = mod.generate_payslip(cmd)

        assert ordre == ["archive", "generation", "reset"]
        codes = [w.get("code") for w in (result.warnings or []) if isinstance(w, dict)]
        assert "bulletin_valide_regenere" in codes

    def test_un_brouillon_existant_ne_declenche_pas_la_garde(self):
        from app.modules.payslips.application import commands as mod
        from app.modules.payslips.application.commands import generate_payslip
        from app.modules.payslips.application.dto import GeneratePayslipInput

        existing = {"id": "p-1", "status": "brouillon", "payslip_data": {}, "url": "u"}
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=5)
        p_repo, p_reader, p_provider, p_cal, p_fetch = self._patches(existing)
        # Un brouillon est désormais archivé lui aussi avant d'être réécrit ;
        # ce test ne porte que sur la garde, l'archivage a le sien.
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_cal, p_fetch, patch.object(
            mod, "_archive_before_regeneration"
        ):
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_provider.generate_heures.return_value = {
                "status": "success", "message": "OK", "download_url": "u",
            }
            result = generate_payslip(cmd)
        assert result.status == "success"


class TestNotificationALaValidation:
    """Task 3 : le salarié est notifié à la VALIDATION, une seule fois."""

    def test_la_generation_ne_notifie_plus(self):
        from app.modules.payslips.application import commands as mod
        from app.modules.payslips.application.dto import GeneratePayslipInput

        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=5)
        with (
            patch.object(mod, "_employee_repository") as mock_repo,
            patch.object(mod, "employee_statut_reader") as mock_reader,
            patch.object(mod, "payslip_generator_provider") as mock_provider,
            patch.object(mod, "_periode_a_saisir", return_value=_periode_vide()),
            patch.object(mod, "_fetch_existing_payslip", return_value=None),
            patch.object(mod, "_notify_payslip_available") as mock_notify,
        ):
            mock_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_provider.generate_heures.return_value = {
                "status": "success", "message": "OK", "download_url": "u",
            }
            mod.generate_payslip(cmd)
        mock_notify.assert_not_called()

    def _valider(self, payslip_data, notifications):
        """Passe un bulletin dans le VRAI validate_payslip_for_user, I/O moquée."""
        from unittest.mock import MagicMock

        from app.modules.payslips.application import comparison_service as svc

        detail = {
            "id": "p-1",
            "employee_id": "emp-1",
            "company_id": "comp-1",
            "year": 2026,
            "month": 5,
            "status": "brouillon",
            "payslip_data": payslip_data,
        }
        resultat_comparaison = MagicMock()
        resultat_comparaison.alerts = []
        with (
            patch.object(svc, "payslip_meta_reader") as mock_meta,
            patch.object(svc, "_ensure_edit_meta"),
            patch.object(svc, "get_payslip_details", return_value=detail),
            patch.object(svc, "fetch_previous_validated_payslip", return_value=None),
            patch.object(svc, "fetch_employee_statut", return_value="Non-Cadre"),
            patch.object(svc, "fetch_recent_nets_asc_for_r10", return_value=[]),
            patch.object(svc, "compute_comparison", return_value=resultat_comparaison),
            patch.object(svc, "mark_payslip_validated") as mock_mark,
            patch.object(svc, "_notify_payslip_available") as mock_notify,
            patch.object(svc, "_persist_salarie_notifie_le") as mock_persist,
        ):
            mock_meta.get_payslip_meta.return_value = {"id": "p-1"}
            mock_notify.side_effect = lambda *a, **k: (notifications.append(a), True)[1]
            ctx = MagicMock()
            ctx.user_id = "rh-1"
            svc.validate_payslip_for_user("p-1", ctx)
        return mock_mark, mock_persist

    def test_la_validation_notifie_une_fois(self):
        notifications = []
        mock_mark, mock_persist = self._valider({"net_a_payer": 100}, notifications)
        assert len(notifications) == 1
        mock_mark.assert_called_once()
        mock_persist.assert_called_once()

    def test_pas_de_renotification_si_deja_notifie(self):
        notifications = []
        _, mock_persist = self._valider(
            {"net_a_payer": 100, "salarie_notifie_le": "2026-08-01T10:00:00"},
            notifications,
        )
        assert notifications == []
        mock_persist.assert_not_called()


def test_espace_salarie_ne_liste_que_les_bulletins_valides():
    """Task 4 : un salarié ne voit jamais un brouillon (contrat vague 3)."""
    from unittest.mock import MagicMock

    from app.modules.payslips.infrastructure import queries as q

    fake = MagicMock()
    table = MagicMock()
    fake.table.return_value = table
    table.select.return_value = table
    table.eq.return_value = table
    table.order.return_value = table
    table.execute.return_value = MagicMock(data=[])

    with patch.object(q, "supabase", fake):
        q.get_my_payslips("emp-1")

    filtres = {appel.args for appel in table.eq.call_args_list}
    assert ("status", "valide") in filtres


def test_un_echec_de_notification_ne_fait_pas_echouer_la_validation():
    """Le marquage « validé » prime : une panne de notification se logge."""
    from unittest.mock import MagicMock, patch as p_

    from app.modules.payslips.application import comparison_service as svc

    detail = {
        "id": "p-1", "employee_id": "emp-1", "company_id": "comp-1",
        "year": 2026, "month": 5, "payslip_data": {"net_a_payer": 100},
    }
    resultat = MagicMock()
    resultat.alerts = []
    with (
        p_.object(svc, "payslip_meta_reader"),
        p_.object(svc, "_ensure_edit_meta"),
        p_.object(svc, "get_payslip_details", return_value=detail),
        p_.object(svc, "fetch_previous_validated_payslip", return_value=None),
        p_.object(svc, "fetch_employee_statut", return_value="Non-Cadre"),
        p_.object(svc, "fetch_recent_nets_asc_for_r10", return_value=[]),
        p_.object(svc, "compute_comparison", return_value=resultat),
        p_.object(svc, "mark_payslip_validated") as mock_mark,
        p_.object(svc, "_notify_payslip_available", return_value=False),
        p_.object(svc, "_persist_salarie_notifie_le") as mock_persist,
    ):
        ctx = MagicMock()
        ctx.user_id = "rh-1"
        svc.validate_payslip_for_user("p-1", ctx)  # ne doit PAS lever
    mock_mark.assert_called_once()
    mock_persist.assert_not_called()


def test_ijss_sur_bulletin_valide_archive_et_remet_en_brouillon():
    """La porte latérale IJSS passe par la génération normale : sur un bulletin
    validé, archive avant, brouillon après — plus d'écrasement silencieux."""
    from unittest.mock import MagicMock

    from app.modules.ijss_tracking.application import apply_to_payslip as mod
    from app.modules.payslips.application import commands as cmd_mod

    ordre = []
    existing = {
        "id": "p-1",
        "status": "valide",
        "payslip_data": {"net_a_payer": 900},
        "url": "ancien.pdf",
        "edit_history": [],
    }

    def fake_generation(**_k):
        ordre.append("generation")
        return {"status": "success", "message": "OK", "download_url": "u", "payslip_id": "p-1"}

    with (
        patch.object(mod, "repo") as fake_repo,
        patch.object(mod, "supabase", MagicMock()),
        patch.object(cmd_mod, "_employee_repository") as mock_employees,
        patch.object(cmd_mod, "raison_de_blocage_avant_bascule", return_value=None),
        patch.object(cmd_mod, "employee_statut_reader") as mock_reader,
        patch.object(cmd_mod, "payslip_generator_provider") as mock_provider,
        patch.object(cmd_mod, "_periode_a_saisir", return_value=_periode_vide()),
        patch.object(cmd_mod, "_fetch_existing_payslip", return_value=existing),
        patch.object(mod, "_fetch_existing_payslip", return_value=existing),
        patch.object(cmd_mod, "_fetch_payslip_status", return_value={"id": "p-1", "origine": None}),
        patch.object(cmd_mod, "_archive_before_regeneration") as m_archive,
        patch.object(cmd_mod, "_reset_payslip_flags_after_regeneration") as m_reset,
        patch(
            "app.modules.ijss_tracking.application.service._recompute_period",
            return_value={},
        ),
    ):
        mock_employees.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
        mock_reader.get_employee_statut.return_value = "Non-Cadre"
        mock_provider.generate_heures.side_effect = fake_generation
        fake_repo.get_expected_line.return_value = {
            "id": "line-1",
            "period_id": "per-1",
            "employee_id": "emp-1",
            "ijss_brut_validated": 350.0,
            "ijss_theorique": 340.0,
            "validation_source": "manual",
        }
        fake_repo.get_period.return_value = {
            "id": "per-1",
            "company_id": "comp-1",
            "period_year": 2026,
            "period_month": 5,
            "status": "open",
        }
        fake_repo.list_expected_lines.return_value = []
        m_archive.side_effect = lambda *a, **k: ordre.append("archive")
        m_reset.side_effect = lambda *a, **k: ordre.append("reset")
        mod.apply_validated_ijss_to_payslip("comp-1", "line-1", "rh-1")

    assert ordre[:2] == ["archive", "generation"]
    assert "reset" in ordre


def test_scenario_de_vie_generation_validation_regeneration():
    """Task 6 — la chaîne complète, avec un vrai état partagé simulé :
    génération → validation (notifie 1 fois) → re-validation (refusée :
    déjà validé, ne renotifie pas) → régénération forcée (archive + brouillon) → re-validation
    (renotifie : le contenu a changé)."""
    from unittest.mock import MagicMock

    from app.modules.payslips.application import commands as cmd_mod
    from app.modules.payslips.application import comparison_service as svc
    from app.modules.payslips.application.dto import GeneratePayslipInput

    # ---- État partagé : la « base » du scénario -------------------------
    store = {
        "id": "p-1",
        "status": None,          # pas encore généré
        "payslip_data": None,
        "url": None,
        "edit_history": [],
        "employee_id": "emp-1",
        "company_id": "comp-1",
        "year": 2026,
        "month": 5,
    }
    notifications = []

    def fake_generation(**k):
        store["status"] = "brouillon"
        store["payslip_data"] = {"net_a_payer": 1000}
        store["url"] = "v1.pdf"
        return {"status": "success", "message": "OK", "download_url": "u"}

    def fake_mark_validated(payslip_id, user_id, **_k):
        store["status"] = "valide"
        return dict(store)

    def fake_persist_notifie(payslip_id, pd):
        store["payslip_data"] = {**pd, "salarie_notifie_le": "2026-08-21T10:00"}

    def fake_archive(existing, c):
        store["edit_history"] = list(store["edit_history"]) + [
            {"action": "regeneration", "previous_payslip_data": existing["payslip_data"]}
        ]

    def fake_reset(payslip_id):
        store["status"] = "brouillon"

    def generer(force_valide=False):
        with (
            patch.object(cmd_mod, "_employee_repository") as m_repo,
            patch.object(cmd_mod, "employee_statut_reader") as m_reader,
            patch.object(cmd_mod, "payslip_generator_provider") as m_prov,
            patch.object(cmd_mod, "_periode_a_saisir", return_value=_periode_vide()),
            patch.object(
                cmd_mod, "_fetch_existing_payslip",
                side_effect=lambda *a: dict(store) if store["status"] else None,
            ),
            patch.object(cmd_mod, "_archive_before_regeneration", side_effect=fake_archive),
            patch.object(
                cmd_mod, "_reset_payslip_flags_after_regeneration", side_effect=fake_reset
            ),
        ):
            m_repo.get_by_id_only.return_value = dict(_COMPLETE_EMPLOYEE)
            m_reader.get_employee_statut.return_value = "Non-Cadre"
            m_prov.generate_heures.side_effect = lambda **k: fake_generation(**k)
            return cmd_mod.generate_payslip(
                GeneratePayslipInput(
                    employee_id="emp-1", year=2026, month=5,
                    regenerer_bulletin_valide=force_valide,
                    requested_by="rh-1",
                )
            )

    def valider():
        resultat = MagicMock()
        resultat.alerts = []
        detail = dict(store)
        with (
            patch.object(svc, "payslip_meta_reader"),
            patch.object(svc, "_ensure_edit_meta"),
            patch.object(svc, "get_payslip_details", return_value=detail),
            patch.object(svc, "fetch_previous_validated_payslip", return_value=None),
            patch.object(svc, "fetch_employee_statut", return_value="Non-Cadre"),
            patch.object(svc, "fetch_recent_nets_asc_for_r10", return_value=[]),
            patch.object(svc, "compute_comparison", return_value=resultat),
            patch.object(svc, "mark_payslip_validated", side_effect=fake_mark_validated),
            patch.object(
                svc, "_notify_payslip_available",
                side_effect=lambda *a: (notifications.append(a), True)[1],
            ),
            patch.object(
                svc, "_persist_salarie_notifie_le", side_effect=fake_persist_notifie
            ),
        ):
            ctx = MagicMock()
            ctx.user_id = "rh-1"
            svc.validate_payslip_for_user("p-1", ctx)

    # 1. Génération initiale : brouillon, personne n'est notifié
    generer()
    assert store["status"] == "brouillon"
    assert notifications == []

    # 2. Validation : notifié UNE fois
    valider()
    assert store["status"] == "valide"
    assert len(notifications) == 1

    # 3. Re-validation (double clic) : refusée en clair, rien n'est refait
    from app.modules.payslips.application.dto import PayslipDejaValideError

    with pytest.raises(PayslipDejaValideError):
        valider()
    assert len(notifications) == 1

    # 4. Régénérer sans force : refusé
    from app.modules.payslips.application.dto import PayslipValidatedError

    with pytest.raises(PayslipValidatedError):
        generer()

    # 5. Régénération forcée : archivé, retour en brouillon
    generer(force_valide=True)
    assert store["status"] == "brouillon"
    assert len(store["edit_history"]) == 1

    # 6. Re-validation : renotifie (le contenu a changé)
    valider()
    assert store["status"] == "valide"
    assert len(notifications) == 2


def test_le_marqueur_de_notification_ne_ressuscite_pas_les_alertes():
    """F1 — mark_payslip_validated nettoie les alertes moteur ; le marqueur
    de notification doit s'appuyer sur cet état FRAIS, pas sur le pd lu en
    début de validation (sinon chaque première validation ré-injecte les
    alertes nettoyées). Ici, les deux vraies fonctions tournent : seul
    Supabase est simulé."""
    from unittest.mock import MagicMock

    from app.modules.payslips.application import comparison_service as svc

    pd_avant = {
        "net_a_payer": 1000,
        "alertes_baremes": [{"code": "vm_ecart_taux"}],
    }
    detail = {
        "id": "p-1", "employee_id": "emp-1", "company_id": "comp-1",
        "year": 2026, "month": 5, "payslip_data": dict(pd_avant),
    }
    etat = {"payslip_data": dict(pd_avant)}

    def fake_table(nom):
        t = MagicMock()
        sel = MagicMock()
        t.select.return_value = sel
        sel.eq.return_value = sel
        reponse = MagicMock()
        reponse.data = {"payslip_data": dict(etat["payslip_data"])}
        sel.maybe_single.return_value.execute.return_value = reponse

        def _update(payload):
            u = MagicMock()

            def _eq(*a, **k):
                if "payslip_data" in payload:
                    etat["payslip_data"] = payload["payslip_data"]
                res = MagicMock()
                res.data = [
                    {
                        "id": "p-1",
                        "payslip_data": dict(etat["payslip_data"]),
                        **{k2: v for k2, v in payload.items() if k2 != "payslip_data"},
                    }
                ]
                u.execute.return_value = res
                return u

            u.eq.side_effect = _eq
            return u

        t.update.side_effect = _update
        return t

    fake_supabase = MagicMock()
    fake_supabase.table.side_effect = fake_table

    resultat = MagicMock()
    resultat.alerts = []
    with (
        patch.object(svc, "payslip_meta_reader"),
        patch.object(svc, "_ensure_edit_meta"),
        patch.object(svc, "get_payslip_details", return_value=detail),
        patch.object(svc, "fetch_previous_validated_payslip", return_value=None),
        patch.object(svc, "fetch_employee_statut", return_value="Non-Cadre"),
        patch.object(svc, "fetch_recent_nets_asc_for_r10", return_value=[]),
        patch.object(svc, "compute_comparison", return_value=resultat),
        patch.object(svc, "supabase", fake_supabase),
        patch(
            "app.modules.payslips.infrastructure.comparison_queries.supabase",
            fake_supabase,
        ),
        patch.object(svc, "_notify_payslip_available", return_value=True),
    ):
        ctx = MagicMock()
        ctx.user_id = "rh-1"
        svc.validate_payslip_for_user("p-1", ctx)

    final = etat["payslip_data"]
    assert "salarie_notifie_le" in final
    assert "alertes_baremes" not in final, (
        "le marqueur a réécrit le payslip_data périmé et ressuscité les alertes"
    )


def test_archive_idempotente_sur_retentative():
    """F2 — générateur en échec après archive : la re-tentative ne doit pas
    empiler une seconde entrée d'archive identique."""
    from unittest.mock import MagicMock, patch as p_

    from app.modules.payslips.application import commands as mod
    from app.modules.payslips.application.dto import GeneratePayslipInput

    existing = {
        "id": "p-1",
        "status": "valide",
        "payslip_data": {"net_a_payer": 900},
        "url": "v1.pdf",
        "edit_history": [],
    }
    etat = {"history": []}

    def fake_update(payload):
        u = MagicMock()

        def _eq(*a, **k):
            etat["history"] = payload["edit_history"]
            u.execute.return_value = MagicMock()
            return u

        u.eq.side_effect = _eq
        return u

    fake_supabase = MagicMock()
    fake_supabase.table.return_value.update.side_effect = fake_update

    cmd = GeneratePayslipInput(
        employee_id="emp-1", year=2026, month=5, requested_by="rh-1"
    )
    with p_.object(mod, "supabase", fake_supabase):
        mod._archive_before_regeneration(dict(existing), cmd)
        # Re-tentative : le générateur a échoué, on rappelle avec le même état
        existing2 = dict(existing)
        existing2["edit_history"] = list(etat["history"])
        mod._archive_before_regeneration(existing2, cmd)

    assert len(etat["history"]) == 1, "archive dupliquée sur re-tentative"


def test_supprimer_un_bulletin_valide_est_refuse():
    """F4 — delete + regen contournait l'invariant : le delete d'un validé
    est refusé (409). Le protocole : régénération forcée (archive) d'abord."""
    from unittest.mock import patch as p_

    from app.modules.payslips.application import commands as mod
    from app.modules.payslips.application.dto import PayslipValidatedError

    with (
        p_.object(
            mod,
            "_fetch_payslip_status",
            return_value={"id": "p-1", "status": "valide"},
            create=True,
        ),
        p_.object(mod, "payslip_repository", create=True) as fake_repo,
    ):
        with pytest.raises(PayslipValidatedError):
            mod.delete_payslip("p-1")
    fake_repo.delete.assert_not_called()


def test_supprimer_un_brouillon_reste_permis():
    from unittest.mock import patch as p_

    from app.modules.payslips.application import commands as mod

    with (
        p_.object(
            mod,
            "_fetch_payslip_status",
            return_value={"id": "p-1", "status": "brouillon"},
            create=True,
        ),
        p_(
            "app.modules.payslips.infrastructure.repository.payslip_repository"
        ) as fake_repo,
    ):
        mod.delete_payslip("p-1")
    fake_repo.delete.assert_called_once_with("p-1")


class TestVisibiliteSalarieAuDetail:
    """F5 — le salarié ne lit que du VALIDÉ, même au détail (la liste était
    filtrée mais GET /payslips/{id} servait les brouillons)."""

    def _peut_voir(self, payslip, user_id="emp-1", rh=False):
        from app.modules.payslips.domain.rules import can_view_payslip

        return can_view_payslip(
            payslip,
            user_id,
            False,
            (lambda _c: rh),
            "comp-1" if rh else None,
            None,
        )

    def test_salarie_ne_voit_pas_son_brouillon(self):
        p = {"employee_id": "emp-1", "company_id": "comp-1", "status": "brouillon"}
        assert self._peut_voir(p) is False

    def test_salarie_voit_son_bulletin_valide(self):
        p = {"employee_id": "emp-1", "company_id": "comp-1", "status": "valide"}
        assert self._peut_voir(p) is True

    def test_salarie_refuse_si_statut_absent(self):
        """Défense en profondeur : sans statut connu, pas d'accès salarié."""
        p = {"employee_id": "emp-1", "company_id": "comp-1"}
        assert self._peut_voir(p) is False

    def test_la_rh_voit_toujours_les_brouillons(self):
        p = {"employee_id": "emp-2", "company_id": "comp-1", "status": "brouillon"}
        assert self._peut_voir(p, user_id="rh-1", rh=True) is True


class TestRegularisationParticipation:
    """T3 — la régularisation participation partage la clé d'unicité du
    bulletin mensuel : sur un salarié actif ou une période déjà servie par
    un bulletin mensuel, l'upsert auto-validé écraserait le bulletin du
    mois. Refus explicite."""

    def _appeler(self, employee, bulletin_existant):
        from unittest.mock import MagicMock, patch as p_

        from app.modules.participation.application import (
            regularisation_bulletin_service as mod,
        )

        fake_supabase = MagicMock()

        def table(nom):
            t = MagicMock()
            sel = MagicMock()
            t.select.return_value = sel
            sel.eq.return_value = sel
            sel.match.return_value = sel
            rep = MagicMock()
            if nom == "employees":
                rep.data = employee
            elif nom == "payslips":
                rep.data = bulletin_existant
            else:
                rep.data = {}
            sel.maybe_single.return_value.execute.return_value = rep
            return t

        fake_supabase.table.side_effect = table
        with (
            p_.object(mod, "supabase", fake_supabase),
            p_.object(mod, "campaign_repository") as fake_campaigns,
        ):
            fake_campaigns.get_bulletin.return_value = {
                "id": "b-1", "campaign_id": "c-1", "employee_id": "emp-1",
                "montant_net": 500,
            }
            fake_campaigns.get_campaign.return_value = {
                "payroll_year": 2026, "payroll_month": 7,
            }
            return mod.generate_regularisation_participation_payslip(
                "b-1", "comp-1"
            )

    def test_refuse_sur_salarie_actif(self):
        from app.modules.participation.application.regularisation_bulletin_service import (
            RegularisationBulletinError,
        )

        with pytest.raises(RegularisationBulletinError, match="actif"):
            self._appeler(
                {"id": "emp-1", "employment_status": "actif", "first_name": "A"},
                None,
            )

    def test_refuse_si_un_bulletin_mensuel_existe_sur_la_periode(self):
        from app.modules.participation.application.regularisation_bulletin_service import (
            RegularisationBulletinError,
        )

        with pytest.raises(RegularisationBulletinError, match="existe"):
            self._appeler(
                {"id": "emp-1", "employment_status": "parti", "first_name": "A"},
                {"id": "p-1", "bulletin_kind": None, "status": "brouillon"},
            )


def test_regularisation_participation_cle_du_pdf_sans_caractere_refuse():
    """04/12 : un dossier lu de travers dans une DSN (« Mata©o ») donnait une clé de
    stockage que Supabase refuse (400), donc une erreur 500. La clé passe par
    `nom_pour_le_stockage`, comme celle des bulletins mensuels. Nom fictif."""
    import re
    from unittest.mock import MagicMock, patch as p_

    from app.modules.participation.application import (
        regularisation_bulletin_service as mod,
    )

    employe = {
        "id": "emp-1", "employment_status": "parti", "first_name": "Mata©o",
        "employee_folder_name": "ESSAI_Mata©o",
    }
    fake_supabase = MagicMock()

    def table(nom):
        t = MagicMock()
        sel = MagicMock()
        t.select.return_value = sel
        sel.eq.return_value = sel
        sel.match.return_value = sel
        sel.is_.return_value = sel
        rep = MagicMock()
        rep.data = {"employees": employe, "payslips": None}.get(nom, {})
        sel.maybe_single.return_value.execute.return_value = rep
        t.upsert.return_value.execute.return_value.data = [{"id": "p-1"}]
        return t

    fake_supabase.table.side_effect = table
    fake_supabase.storage.from_.return_value.create_signed_url.return_value = {"signedURL": "u"}
    with (
        p_.object(mod, "supabase", fake_supabase),
        p_.object(mod, "campaign_repository") as fake_campaigns,
        p_.object(mod, "build_regularisation_participation_payslip_data", return_value={}),
        p_.object(mod, "_render_pdf_html", return_value="<p>bulletin</p>"),
    ):
        fake_campaigns.get_bulletin.return_value = {
            "id": "b-1", "campaign_id": "c-1", "employee_id": "emp-1", "montant_net": 500,
        }
        fake_campaigns.get_campaign.return_value = {"payroll_year": 2026, "payroll_month": 7}
        mod.generate_regularisation_participation_payslip("b-1", "comp-1", notify=False)

    depot = fake_supabase.storage.from_.return_value.upload.call_args.kwargs["path"]
    assert depot == "comp-1/emp-1/bulletins/Regularisation_participation_ESSAI_Mata_o_07-2026.pdf"
    assert re.fullmatch(r"[A-Za-z0-9 ._()/\-]+", depot)


def test_delete_d_un_valide_rend_409_pas_500():
    """Le refus de suppression doit sortir en 409 structuré, pas en 500 :
    la route delete était la seule sans mapping des erreurs applicatives."""
    from unittest.mock import patch as p_

    from fastapi.testclient import TestClient

    from app.main import app
    from app.modules.users.schemas.responses import User

    from app.modules.payslips.api import router as payslips_router

    fake_user = User(
        id="rh-1", email="rh@test.local", first_name="RH", last_name="Test",
        is_platform_admin=False, active_company_id="co-1",
    )
    app.dependency_overrides = {}
    from app.core.security import get_current_user

    app.dependency_overrides[get_current_user] = lambda: fake_user
    try:
        with (
            # Audit 23/08 : la suppression résout le périmètre depuis le
            # bulletin. On neutralise ce contrôle — le sujet ici est le
            # mapping de l'erreur applicative en 409, pas le périmètre
            # (couvert par tests/unit/security et test_suppression_idempotente).
            p_.object(payslips_router, "access_control_service"),
            p_.object(
                payslips_router,
                "get_payslip_meta_for_access",
                return_value={"company_id": "co-1", "employee_id": "emp-1"},
            ),
            p_.object(payslips_router, "_require_payslip_scope"),
            p_(
                "app.modules.payslips.application.commands._fetch_payslip_status",
                return_value={"id": "p-1", "status": "valide"},
            ),
        ):
            client = TestClient(app, raise_server_exceptions=False)
            r = client.delete("/api/payslips/p-1")
    finally:
        app.dependency_overrides = {}
    assert r.status_code == 409, r.status_code
    assert r.json()["detail"]["code"] == "bulletin_valide"


def _patches_generation(schedule_row):
    return (
        patch("app.modules.payslips.application.commands._employee_repository"),
        patch("app.modules.payslips.application.commands.employee_statut_reader"),
        patch("app.modules.payslips.application.commands.payslip_generator_provider"),
        _doublure_plannings(schedule_row),
        patch(
            "app.modules.payslips.application.commands._fetch_existing_payslip",
            return_value=None,
        ),
    )


class TestPartiDernierMois:
    """Un parti garde le droit à son dernier bulletin.

    Feroral (Colorplast), sorti le 24/07/2026 : « Ce collaborateur n'est pas
    actif » lui refusait le bulletin de juillet, donc le solde de tout compte
    (retour Gaëlle 12/09). La sortie datée dans le mois ou après lève le
    refus de statut ; la garde de période refuse toujours les mois suivants.
    """

    @pytest.fixture(autouse=True)
    def _documents_de_sortie(self):
        """Un parti peut avoir des documents de sortie : ici, rien à lire en base."""
        with patch(
            "app.modules.payslips.application.commands._signaler_documents_de_sortie"
        ) as signal:
            yield signal

    def _parti(self, **extra):
        return {**_COMPLETE_EMPLOYEE, "employment_status": "parti", **extra}

    def test_le_bulletin_d_un_parti_signale_ses_documents_de_sortie(self, _documents_de_sortie):
        """Le solde de tout compte et l'attestation reprennent ce bulletin : le
        recalculer après eux les met « à revoir » sur le départ."""
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=7)
        p_repo, p_reader, p_provider, p_sched, p_valide = _patches_generation(
            _schedule_complet(2026, 7)
        )
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = self._parti(contract_end_date="2026-07-24")
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_provider.generate_heures.return_value = {
                "status": "success", "message": "OK", "download_url": "u",
            }
            generate_payslip(cmd)
        _documents_de_sortie.assert_called_once()
        employe, annee, mois = _documents_de_sortie.call_args.args
        assert (employe["id"], annee, mois) == ("emp-1", 2026, 7)

    def test_sorti_dans_le_mois_est_genere(self):
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=7)
        p_repo, p_reader, p_provider, p_sched, p_valide = _patches_generation(
            _schedule_complet(2026, 7)
        )
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = self._parti(
                contract_end_date="2026-07-24"
            )
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_provider.generate_heures.return_value = {
                "status": "success", "message": "OK", "download_url": "u",
            }
            generate_payslip(cmd)

        mock_provider.generate_heures.assert_called_once()

    def test_en_sortie_dans_le_mois_est_genere(self):
        """« Créer le départ » passe le salarié « en_sortie » ; le bulletin de
        sortie proposé juste après doit se générer (02/10/2026 : refusé avec
        « Ce collaborateur n'est pas actif (statut : en_sortie) »)."""
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=7)
        p_repo, p_reader, p_provider, p_sched, p_valide = _patches_generation(
            _schedule_complet(2026, 7)
        )
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = self._parti(
                employment_status="en_sortie", contract_end_date="2026-07-24"
            )
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            mock_provider.generate_heures.return_value = {
                "status": "success", "message": "OK", "download_url": "u",
            }
            generate_payslip(cmd)

        mock_provider.generate_heures.assert_called_once()

    def test_sorti_avant_le_mois_est_refuse(self):
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=8)
        p_repo, p_reader, p_provider, p_sched, p_valide = _patches_generation(
            _schedule_complet(2026, 8)
        )
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = self._parti(
                contract_end_date="2026-07-24"
            )
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            with pytest.raises(PayslipBadRequestError):
                generate_payslip(cmd)

        mock_provider.generate_heures.assert_not_called()

    def test_parti_sans_date_de_sortie_reste_refuse(self):
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=7)
        p_repo, p_reader, p_provider, p_sched, p_valide = _patches_generation(
            _schedule_complet(2026, 7)
        )
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = self._parti()
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            with pytest.raises(PayslipBadRequestError, match="pas actif"):
                generate_payslip(cmd)

        mock_provider.generate_heures.assert_not_called()

    def test_parti_a_fiche_incomplete_reste_refuse(self):
        cmd = GeneratePayslipInput(employee_id="emp-1", year=2026, month=7)
        p_repo, p_reader, p_provider, p_sched, p_valide = _patches_generation(
            _schedule_complet(2026, 7)
        )
        with p_repo as mock_repo, p_reader as mock_reader, p_provider as mock_provider, p_sched, p_valide:
            mock_repo.get_by_id_only.return_value = self._parti(
                contract_end_date="2026-07-24", nir=None
            )
            mock_reader.get_employee_statut.return_value = "Non-Cadre"
            with pytest.raises(PayslipBadRequestError, match="incompl"):
                generate_payslip(cmd)

        mock_provider.generate_heures.assert_not_called()


def test_un_salarie_sans_depart_ne_lit_aucun_document_de_sortie():
    from app.modules.payslips.application import commands as mod

    with patch(
        "app.modules.employee_exits.application.bulletin_recalcule.signaler_bulletin_recalcule"
    ) as signal:
        mod._signaler_documents_de_sortie(dict(_COMPLETE_EMPLOYEE), 2026, 5)
    signal.assert_not_called()


def test_un_echec_du_signal_ne_fait_pas_echouer_la_generation():
    from app.modules.payslips.application import commands as mod

    with patch(
        "app.modules.employee_exits.application.bulletin_recalcule.signaler_bulletin_recalcule",
        side_effect=RuntimeError("base indisponible"),
    ) as signal:
        mod._signaler_documents_de_sortie(
            {**_COMPLETE_EMPLOYEE, "employment_status": "en_sortie", "current_exit_id": "x1"},
            2026, 9,
        )
    signal.assert_called_once_with("emp-1", "co-1", 2026, 9)
