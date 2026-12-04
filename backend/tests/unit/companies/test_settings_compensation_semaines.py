"""Le réglage société « compensation des heures entre semaines » (option Gaëlle)."""

import pytest
from pydantic import ValidationError

from app.modules.companies.application import commands
from app.modules.companies.schemas.requests import CompanySettingsUpdate
from app.modules.payroll.application.compensation_semaines import CLE_REGLAGE


def test_le_booleen_est_un_champ_declare_du_patch():
    assert "compensation_heures_entre_semaines" in CompanySettingsUpdate.model_fields


def test_le_booleen_passe_dans_le_delta_des_reglages():
    delta = CompanySettingsUpdate(compensation_heures_entre_semaines=True).to_settings_delta()
    assert delta == {"compensation_heures_entre_semaines": True}


def test_desactiver_l_option_est_conserve_dans_le_delta():
    """False n'est pas None : la société doit pouvoir revenir à la règle hebdomadaire."""
    delta = CompanySettingsUpdate(compensation_heures_entre_semaines=False).to_settings_delta()
    assert delta == {"compensation_heures_entre_semaines": False}


def test_absent_du_patch_il_ne_touche_pas_aux_reglages():
    assert CompanySettingsUpdate(medical_follow_up_enabled=True).to_settings_delta() == {
        "medical_follow_up_enabled": True
    }


def test_une_valeur_non_booleenne_est_refusee():
    with pytest.raises(ValidationError):
        CompanySettingsUpdate(compensation_heures_entre_semaines="oui")


# --- D1 : la case enregistre vraiment, sans rien changer d'autre ---------------


class _Depot:
    def __init__(self, settings):
        self.settings = settings
        self.ecrits: list[dict] = []

    def get_settings(self, _company_id):
        return None if self.settings is None else dict(self.settings)

    def update_settings(self, _company_id, settings):
        self.ecrits.append(dict(settings))
        self.settings = dict(settings)


@pytest.fixture
def depot(monkeypatch):
    traces: list[dict] = []

    def poser(settings):
        d = _Depot(settings)
        monkeypatch.setattr(commands, "company_repository", d)
        monkeypatch.setattr(
            commands.audit_repository, "log", lambda *a, **_k: traces.append({"args": a})
        )
        d.traces = traces
        return d

    return poser


def _patch(**champs):
    return CompanySettingsUpdate(**champs).to_settings_delta()


def test_la_cle_est_celle_que_lit_le_moteur():
    assert commands.CLE_COMPENSATION_SEMAINES == CLE_REGLAGE


@pytest.mark.parametrize("valeur", [True, False])
def test_cocher_ou_decocher_est_enregistre(depot, valeur):
    d = depot({"medical_follow_up_enabled": True, "autre": 1})

    resultat = commands.update_company_settings(
        "co-1", _patch(compensation_heures_entre_semaines=valeur), None
    )

    assert d.ecrits == [
        {"medical_follow_up_enabled": True, "autre": 1, CLE_REGLAGE: valeur}
    ]
    assert resultat.settings[CLE_REGLAGE] is valeur


def test_un_autre_reglage_ne_touche_pas_a_la_compensation(depot):
    """La base vaut `null` chez trois sociétés et `false` ailleurs : un PATCH
    sans la case n'écrit rien pour elle."""
    d = depot({"medical_follow_up_enabled": False})

    commands.update_company_settings("co-1", _patch(medical_follow_up_enabled=True), None)

    assert CLE_REGLAGE not in d.ecrits[0]
    assert d.traces == []


def test_le_changement_laisse_une_trace_mais_pas_la_meme_valeur(depot):
    d = depot({CLE_REGLAGE: False})

    commands.update_company_settings("co-1", _patch(compensation_heures_entre_semaines=False), None)
    assert d.traces == []

    commands.update_company_settings("co-1", _patch(compensation_heures_entre_semaines=True), None)
    assert len(d.traces) == 1
    assert d.traces[0]["args"][-1] == {
        "changements": {CLE_REGLAGE: {"avant": False, "apres": True}}
    }
