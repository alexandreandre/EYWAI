"""PAS-MANUEL (retour d'Elsa du 03/12, M19) : plus de taux d'impôt saisi à la main par la RH.

Restent l'import de la DGFiP (DSN, CRM) et la grille ; l'administrateur de la
plateforme garde une porte. Trois chemins fermés hors administrateur, en 403 :
la page « Taux PAS », la création d'un salarié, la fiche.
"""

from __future__ import annotations

import json
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.main import app
from app.modules.pas_rates.domain.saisie_manuelle import (
    REFUS_TAUX_SAISI_A_LA_MAIN,
    bloc_pas_change,
    taux_fourni_a_la_creation,
)
from app.modules.users.schemas.responses import CompanyAccess, User

SOCIETE = "22222222-2222-2222-2222-222222222222"
SALARIE = "44444444-4444-4444-4444-444444444444"


def _utilisateur(*, admin: bool) -> User:
    return User(
        id="33333333-3333-3333-3333-333333333333",
        email="rh@example.com",
        first_name="Rita",
        last_name="Aitch",
        is_platform_admin=admin,
        is_group_admin=False,
        accessible_companies=[
            CompanyAccess(company_id=SOCIETE, company_name="Société", role="rh", is_primary=True),
        ],
        active_company_id=SOCIETE,
    )


def _client(*, admin: bool) -> TestClient:
    app.dependency_overrides[get_current_user] = lambda: _utilisateur(admin=admin)
    return TestClient(app)


def teardown_function():
    app.dependency_overrides.pop(get_current_user, None)


# --- La règle ------------------------------------------------------------------


def test_la_creation_n_apporte_aucun_taux():
    assert taux_fourni_a_la_creation({"prelevement_a_la_source": {"is_personnalise": True, "taux": 4.2}})
    # Relecture du 04/12 : un taux sans la case, même à 0 % ou daté, se lirait comme un taux reçu.
    assert taux_fourni_a_la_creation({"prelevement_a_la_source": {"taux": 0, "periode": "2026-11"}})
    assert taux_fourni_a_la_creation({"prelevement_a_la_source": {"is_personnalise": False, "taux": 0}})
    assert taux_fourni_a_la_creation({"prelevement_a_la_source": {"periode": "2026-11"}})
    assert not taux_fourni_a_la_creation({"prelevement_a_la_source": {"is_personnalise": False}})
    assert not taux_fourni_a_la_creation({"prelevement_a_la_source": {}})
    assert not taux_fourni_a_la_creation({})
    assert not taux_fourni_a_la_creation(None)


def test_le_meme_bloc_renvoye_ne_change_rien():
    courant = {"prelevement_a_la_source": {"taux": 4.2, "periode": "2026-10", "is_personnalise": False}}
    assert not bloc_pas_change(courant, {"prelevement_a_la_source": {"taux": 4.2}})
    assert not bloc_pas_change(courant, {"prelevement_a_la_source": {"taux": "4.20"}})
    assert not bloc_pas_change(courant, {"prelevement_a_la_source": dict(courant["prelevement_a_la_source"])})
    assert not bloc_pas_change(courant, {"transport": {}})
    assert not bloc_pas_change({"prelevement_a_la_source": {"taux": 2}}, {"prelevement_a_la_source": {"is_personnalise": False}})


def test_tout_changement_du_bloc_est_vu():
    courant = {"prelevement_a_la_source": {"taux": 4.2, "periode": "2026-10"}}
    assert bloc_pas_change(courant, {"prelevement_a_la_source": {"taux": 7.5}})
    assert bloc_pas_change({}, {"prelevement_a_la_source": {"taux": 7.5}})
    assert bloc_pas_change(courant, {"prelevement_a_la_source": {"periode": "2026-12"}})
    # Relecture du 04/12 : cocher « personnalisé » sans changer le taux impose ce taux (0 % compris).
    zero = {"prelevement_a_la_source": {"is_personnalise": False, "taux": 0}}
    assert bloc_pas_change(zero, {"prelevement_a_la_source": {"is_personnalise": True, "taux": 0}})


# --- La page « Taux PAS » --------------------------------------------------------


def test_la_rh_ne_saisit_plus_de_taux_sur_la_page():
    with patch("app.modules.pas_rates.application.service.definir_taux_manuel") as definir:
        reponse = _client(admin=False).put(f"/api/pas-rates/{SALARIE}/taux", json={"taux": 4.2})
    assert reponse.status_code == 403
    assert reponse.json()["detail"] == REFUS_TAUX_SAISI_A_LA_MAIN
    definir.assert_not_called()


def test_l_administrateur_de_la_plateforme_garde_la_porte():
    with patch(
        "app.modules.pas_rates.infrastructure.repository.get_salarie",
        return_value={"id": SALARIE, "company_id": SOCIETE},
    ), patch(
        "app.modules.pas_rates.application.service.definir_taux_manuel",
        return_value={"taux": 4.2, "periode": "2026-12"},
    ) as definir:
        reponse = _client(admin=True).put(f"/api/pas-rates/{SALARIE}/taux", json={"taux": 4.2})
    assert reponse.status_code == 200, reponse.text
    definir.assert_called_once()


# --- La création d'un salarié ------------------------------------------------------


def _embauche(specificites: dict) -> dict:
    return {
        "first_name": "Jeanne", "last_name": "Essai", "email": "", "nir": "",
        "job_title": "Préparatrice", "hire_date": "2026-09-14", "contract_type": "CDI",
        "statut": "Non-Cadre", "is_temps_partiel": False, "duree_hebdomadaire": 35,
        "salaire_de_base": {"valeur": 1990.0}, "classification_conventionnelle": {},
        "specificites_paie": specificites, "has_periode_essai": False,
    }


def _creer(specificites: dict, *, admin: bool):
    with patch("app.modules.employees.api.router.commands.create_employee") as creer:
        creer.return_value = {
            "id": "e1", "employee_folder_name": "ESSAI_Jeanne", "username": "jeanne.essai",
            "first_name": "Jeanne", "last_name": "Essai", "generated_password": "x" * 12,
            "company_id": SOCIETE, "a_completer": [], "planning_mois": [], "planning_plans": [],
            "acces_application": False,
        }
        reponse = _client(admin=admin).post(
            "/api/employees", data={"data": json.dumps(_embauche(specificites))}
        )
    return reponse, creer


def test_la_creation_refuse_un_taux_personnalise_hors_administrateur():
    reponse, creer = _creer({"prelevement_a_la_source": {"is_personnalise": True, "taux": 4.2}}, admin=False)
    assert reponse.status_code == 403
    assert reponse.json()["detail"] == REFUS_TAUX_SAISI_A_LA_MAIN
    creer.assert_not_called()


def test_la_creation_refuse_un_taux_date_sans_la_case():
    reponse, creer = _creer({"prelevement_a_la_source": {"taux": 0, "periode": "2026-11"}}, admin=False)
    assert reponse.status_code == 403
    creer.assert_not_called()


def test_la_creation_sans_taux_passe():
    reponse, creer = _creer({}, admin=False)
    assert reponse.status_code == 201, reponse.text
    creer.assert_called_once()


def test_l_administrateur_cree_avec_un_taux():
    reponse, creer = _creer({"prelevement_a_la_source": {"is_personnalise": True, "taux": 4.2}}, admin=True)
    assert reponse.status_code == 201, reponse.text
    creer.assert_called_once()


# --- La fiche ------------------------------------------------------------------------


def _modifier(specificites: dict, fiche: dict, *, admin: bool):
    with patch("app.modules.employees.api.router.assert_can_update_employee"), patch(
        "app.modules.employees.application.commands._employee_repository.get_by_id_only",
        return_value=fiche,
    ), patch("app.modules.employees.api.router.commands.update_employee") as modifier, patch(
        "app.modules.employees.api.router.queries.get_employee_by_id", return_value=None
    ):
        reponse = _client(admin=admin).put(
            f"/api/employees/{SALARIE}", json={"specificites_paie": specificites}
        )
    return reponse, modifier


def test_la_fiche_refuse_un_taux_change_a_la_main():
    fiche = {"specificites_paie": {"prelevement_a_la_source": {"taux": 4.2}}}
    reponse, modifier = _modifier({"prelevement_a_la_source": {"taux": 9.9}}, fiche, admin=False)
    assert reponse.status_code == 403
    assert reponse.json()["detail"] == REFUS_TAUX_SAISI_A_LA_MAIN
    modifier.assert_not_called()


def test_la_fiche_refuse_de_passer_un_taux_a_personnalise():
    fiche = {"specificites_paie": {"prelevement_a_la_source": {"is_personnalise": False, "taux": 0}}}
    reponse, modifier = _modifier(
        {"prelevement_a_la_source": {"is_personnalise": True, "taux": 0}}, fiche, admin=False
    )
    assert reponse.status_code == 403
    modifier.assert_not_called()


def test_la_fiche_qui_renvoie_le_meme_taux_s_enregistre():
    fiche = {"specificites_paie": {"prelevement_a_la_source": {"taux": 4.2}}}
    reponse, modifier = _modifier({"prelevement_a_la_source": {"taux": 4.2}}, fiche, admin=False)
    # Le contrôle passe ; la suite (fiche relue) est moquée vide, d'où le 404.
    assert reponse.status_code == 404
    modifier.assert_called_once()


def test_l_administrateur_change_le_taux_sur_la_fiche():
    fiche = {"specificites_paie": {"prelevement_a_la_source": {"taux": 4.2}}}
    _, modifier = _modifier({"prelevement_a_la_source": {"taux": 9.9}}, fiche, admin=True)
    modifier.assert_called_once()
