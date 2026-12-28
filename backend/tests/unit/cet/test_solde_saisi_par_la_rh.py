"""« Modifier le solde » du CET (retour d'Elsa du 28/12) : la RH dit le solde, Martine écrit l'écart."""

import pytest

from app.modules.cet.application import commands
from app.modules.cet.domain.rules import (
    CetMovementRow,
    compute_cet_balance_hours,
    ecart_pour_atteindre_le_solde,
    etat_du_compte_au_mois,
)

pytestmark = pytest.mark.unit


def _m(type_mouvement, *, hours=0.0, days=0.0, year=2026, month=9, status="validated"):
    return {
        "movement_type": type_mouvement,
        "hours": hours,
        "days": days,
        "status": status,
        "year": year,
        "month": month,
    }


def test_un_ajustement_en_jours_change_le_solde():
    ligne = CetMovementRow(movement_type="adjustment", hours=0, status="validated", days=2, year=2026)
    assert compute_cet_balance_hours([ligne]) == 14.0
    assert etat_du_compte_au_mois([_m("adjustment", days=2)], 2026, 9)["solde"] == 14.0


def test_l_ecart_part_du_solde_a_la_fin_du_mois_choisi():
    mouvements = [_m("adjustment", hours=70), _m("withdraw_rest", hours=7, month=11)]
    assert ecart_pour_atteindre_le_solde(mouvements, 2026, 9, 35) == -35
    # La sortie de novembre compte quand on saisit le solde à fin décembre.
    assert ecart_pour_atteindre_le_solde(mouvements, 2026, 12, 63) == 0
    assert ecart_pour_atteindre_le_solde([], 2026, 9, 35) == 35


@pytest.fixture
def base(monkeypatch):
    ecrits: list[dict] = []
    monkeypatch.setattr(commands, "_get_settings", lambda _c: {"cet_enabled": True, "hours_per_rest_day": 7.0})
    monkeypatch.setattr(commands, "_get_employee_row", lambda _e: {"company_id": "soc"})
    monkeypatch.setattr(commands, "get_team_manager_employee_id", lambda _e: None)
    monkeypatch.setattr(commands.cet_repo, "list_movements_for_employee", lambda _e: list(ecrits))
    monkeypatch.setattr(commands.cet_repo, "insert_movement", lambda p: ecrits.append(p) or p)
    return ecrits


def test_saisir_deux_fois_le_meme_solde_ne_le_double_pas(base):
    geste = {"jours": 9, "annee": 2026, "mois": 9, "created_by": "rh"}
    assert commands.definir_solde("sal", "soc", **geste) == {"modifie": True, "ecart_heures": 63.0}
    assert commands.definir_solde("sal", "soc", **geste) == {"modifie": False, "ecart_heures": 0.0}
    assert len(base) == 1
    assert (base[0]["year"], base[0]["month"], base[0]["status"]) == (2026, 9, "validated")
    assert base[0]["note"] == "Solde saisi par la RH : 9 j à fin 09/2026"


def test_remettre_a_zero(base):
    commands.definir_solde("sal", "soc", jours=2.5, annee=2026, mois=9, created_by="rh")
    commands.definir_solde("sal", "soc", jours=0, annee=2026, mois=9, created_by="rh")
    assert etat_du_compte_au_mois(base, 2026, 9)["solde"] == 0


def test_autre_societe_et_mois_a_venir_refuses(base):
    with pytest.raises(LookupError):
        commands.definir_solde("sal", "autre", jours=1, annee=2026, mois=9, created_by="rh")
    with pytest.raises(ValueError, match="mois passé"):
        commands.definir_solde("sal", "soc", jours=1, annee=2099, mois=1, created_by="rh")
