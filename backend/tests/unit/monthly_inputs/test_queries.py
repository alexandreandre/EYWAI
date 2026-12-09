"""
Tests unitaires des queries du module monthly_inputs (application/queries.py).

Repository et provider catalogue mockés. Pas de DB ni HTTP.
"""

from unittest.mock import patch


from app.modules.monthly_inputs.application import queries


class TestListMonthlyInputsByPeriod:
    """Query list_monthly_inputs_by_period."""

    def test_returns_dto_with_items_from_repository(self):
        """list_by_period appelé avec year/month, retourne ListMonthlyInputsResultDto avec items."""
        repo_items = [
            {
                "id": "id-1",
                "employee_id": "emp-1",
                "year": 2025,
                "month": 3,
                "name": "Prime",
                "amount": 100.0,
            },
        ]
        with patch(
            "app.modules.monthly_inputs.application.queries.monthly_inputs_repository"
        ) as repo:
            repo.list_by_period.return_value = repo_items
            result = queries.list_monthly_inputs_by_period(2025, 3, "11111111-1111-1111-1111-111111111111")

        assert result.items == repo_items
        repo.list_by_period.assert_called_once_with(2025, 3, "11111111-1111-1111-1111-111111111111")

    def test_empty_list_when_no_inputs(self):
        """Aucune saisie pour la période → items vide."""
        with patch(
            "app.modules.monthly_inputs.application.queries.monthly_inputs_repository"
        ) as repo:
            repo.list_by_period.return_value = []
            result = queries.list_monthly_inputs_by_period(2024, 12, "11111111-1111-1111-1111-111111111111")

        assert result.items == []
        repo.list_by_period.assert_called_once_with(2024, 12, "11111111-1111-1111-1111-111111111111")


class TestListMonthlyInputsByEmployeePeriod:
    """Query list_monthly_inputs_by_employee_period."""

    def test_returns_dto_with_items_for_employee(self):
        """list_by_employee_period appelé avec employee_id, year, month."""
        repo_items = [
            {
                "id": "id-2",
                "employee_id": "emp-abc",
                "year": 2025,
                "month": 6,
                "name": "Acompte",
                "amount": 250.0,
            },
        ]
        with patch(
            "app.modules.monthly_inputs.application.queries.monthly_inputs_repository"
        ) as repo:
            repo.list_by_employee_period.return_value = repo_items
            result = queries.list_monthly_inputs_by_employee_period("emp-abc", 2025, 6, "11111111-1111-1111-1111-111111111111")

        assert result.items == repo_items
        repo.list_by_employee_period.assert_called_once_with("emp-abc", 2025, 6, "11111111-1111-1111-1111-111111111111")

    def test_empty_list_when_no_inputs_for_employee(self):
        """Aucune saisie pour l'employé sur la période → items vide."""
        with patch(
            "app.modules.monthly_inputs.application.queries.monthly_inputs_repository"
        ) as repo:
            repo.list_by_employee_period.return_value = []
            result = queries.list_monthly_inputs_by_employee_period("emp-unknown", 2025, 1, "11111111-1111-1111-1111-111111111111")

        assert result.items == []


class TestGetPrimesCatalogue:
    """Query get_primes_catalogue."""

    def test_returns_catalogue_from_provider(self):
        """Le catalogue de la base, puis le rachat de jours de repos du forfait jours."""
        catalogue = [
            {"code": "prime_exceptionnelle", "libelle": "Prime exceptionnelle"},
            {"code": "acompte", "libelle": "Acompte"},
        ]
        with patch(
            "app.modules.monthly_inputs.application.queries.primes_catalogue_provider"
        ) as provider:
            provider.get_primes_catalogue.return_value = catalogue
            result = queries.get_primes_catalogue()

        assert result[:-1] == catalogue
        assert result[-1]["id"] == "rachat_jours_repos"
        assert len(catalogue) == 2  # la liste du provider n'est pas modifiée
        provider.get_primes_catalogue.assert_called_once()

    def test_catalogue_vide_garde_le_rachat(self):
        """Provider retourne [] → le rachat de jours de repos seul."""
        with patch(
            "app.modules.monthly_inputs.application.queries.primes_catalogue_provider"
        ) as provider:
            provider.get_primes_catalogue.return_value = []
            result = queries.get_primes_catalogue()

        assert [p["id"] for p in result] == ["rachat_jours_repos"]


class TestValeurDuJourRachete:
    """Prix d'un jour de repos racheté, proposé à l'écran (forfait jours)."""

    def _valeur(self, fiche):
        with patch(
            "app.modules.monthly_inputs.application.queries.fiche_pour_le_rachat",
            return_value=fiche,
        ):
            return queries.valeur_du_jour_rachete("e1", "c1")

    def test_salaire_divise_par_les_jours_ouvres_de_la_societe(self):
        fiche = {"is_forfait_jour": True, "statut": "Cadre", "salaire_de_base": {"valeur": 4400.0}}
        assert self._valeur({**fiche, "forfait_jours_ouvres_mois": 22}) == {
            "au_forfait_jours": True,
            "valeur_jour": 200.0,
            "majoration_minimale": 10.0,
        }
        # Sans réglage de la société : 21,67.
        assert self._valeur(fiche)["valeur_jour"] == 203.05

    def test_hors_forfait_jours_pas_de_prix(self):
        valeur = self._valeur(
            {"is_forfait_jour": False, "statut": "Cadre", "salaire_de_base": {"valeur": 4400.0}}
        )
        assert (valeur["au_forfait_jours"], valeur["valeur_jour"]) == (False, None)

    def test_fiche_sans_salaire_ou_absente(self):
        assert self._valeur({"is_forfait_jour": True, "salaire_de_base": None})["valeur_jour"] is None
        assert self._valeur(None) is None
