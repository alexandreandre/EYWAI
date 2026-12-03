"""La marque « société de test » se lit avec chaque accès de la session.

Tant que la migration 20261203000000 n'est pas appliquée, la colonne manque : la
session se charge sans elle plutôt que de fermer la connexion à tous.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from app.core import security

pytestmark = pytest.mark.unit


class _Requete:
    def __init__(self, lignes, selections, refuser_la_marque):
        self.lignes = lignes
        self.selections = selections
        self.refuser_la_marque = refuser_la_marque
        self.colonnes = ""

    def select(self, colonnes, *_a, **_k):
        self.colonnes = colonnes
        self.selections.append(colonnes)
        return self

    def eq(self, *_a, **_k):
        return self

    def execute(self):
        if self.refuser_la_marque and "societe_de_test" in self.colonnes:
            raise RuntimeError("column companies_1.societe_de_test does not exist")
        return SimpleNamespace(data=self.lignes, count=len(self.lignes))


def _acces(company_id, nom, **societe):
    return {
        "company_id": company_id,
        "role": "rh",
        "is_primary": company_id == "co-reelle",
        "lecture_seule": False,
        "companies": {"id": company_id, "company_name": nom, "company_groups": None, **societe},
    }


def _session(lignes, *, refuser_la_marque=False):
    selections: list[str] = []
    client = MagicMock()

    def table(nom):
        if nom == "profiles":
            return _Requete([{"first_name": "A", "last_name": "B"}], [], False)
        if nom == "super_admins":
            return _Requete([], [], False)
        if nom == "user_company_accesses":
            return _Requete(lignes, selections, refuser_la_marque)
        raise AssertionError(nom)

    client.table.side_effect = table
    with patch.object(security, "get_supabase_admin_client", return_value=client), \
         patch.object(security, "supabase") as auth, \
         patch.object(security, "execute_with_retry", side_effect=lambda fn: fn()):
        auth.auth.get_user.return_value = SimpleNamespace(
            user=SimpleNamespace(id="compte-1", email="compte@exemple.test")
        )
        return security.get_current_user(token="jwt", x_active_company=None), selections


@pytest.fixture(autouse=True)
def _marque_presente(monkeypatch):
    monkeypatch.setattr(security, "_marque_absente_depuis", None)


def test_chaque_acces_porte_la_marque_et_son_createur():
    utilisateur, selections = _session(
        [
            _acces("co-reelle", "Société réelle", societe_de_test=False),
            _acces("co-test", "Test — Essai", societe_de_test=True,
                   societe_de_test_creee_par="compte-1"),
        ]
    )
    par_nom = {a.company_name: a for a in utilisateur.accessible_companies}
    assert par_nom["Test — Essai"].societe_de_test is True
    assert par_nom["Test — Essai"].societe_de_test_creee_par == "compte-1"
    assert par_nom["Société réelle"].societe_de_test is False
    assert "societe_de_test, societe_de_test_creee_par" in selections[0]


def test_sans_la_migration_la_session_se_charge_sans_la_marque():
    utilisateur, selections = _session(
        [_acces("co-reelle", "Société réelle")], refuser_la_marque=True
    )
    assert [a.company_name for a in utilisateur.accessible_companies] == ["Société réelle"]
    assert utilisateur.accessible_companies[0].societe_de_test is False
    assert "societe_de_test" not in selections[-1]
    # Le constat est gardé une minute : la requête suivante ne retente pas la colonne.
    _, suivantes = _session([_acces("co-reelle", "Société réelle")], refuser_la_marque=True)
    assert len(suivantes) == 1 and "societe_de_test" not in suivantes[0]
    # Passé la minute, la colonne est relue : la migration appliquée entre-temps est vue.
    security._marque_absente_depuis -= security._DUREE_DU_CONSTAT + 1
    utilisateur, apres = _session([_acces("co-reelle", "Société réelle", societe_de_test=True)])
    assert "societe_de_test" in apres[0]
    assert utilisateur.accessible_companies[0].societe_de_test is True
