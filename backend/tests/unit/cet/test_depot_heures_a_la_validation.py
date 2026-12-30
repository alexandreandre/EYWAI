"""Un dépôt d'heures approuvé reste « validé » jusqu'au bulletin, qui le retire de la paie.

Le réglage « Débit HS épargnées : à la validation » le marquait appliqué tout de suite :
le bulletin, qui ne lit que les dépôts « validés », payait alors des heures déjà épargnées.
"""

from __future__ import annotations

import pytest

from app.modules.cet.application import commands


@pytest.mark.parametrize("moment", ["on_validation", "on_payroll"])
def test_depot_approuve_reste_a_retirer_par_le_bulletin(monkeypatch, moment):
    ligne = {
        "id": "m1",
        "company_id": "soc",
        "employee_id": "e1",
        "movement_type": "deposit_hs",
        "status": "pending",
        "workflow_step": "pending",
        "hours": 3.0,
        "days": 0,
        "year": 2026,
        "month": 10,
    }

    def modifier(_id, champs):
        ligne.update(champs)
        return dict(ligne)

    monkeypatch.setattr(commands.cet_repo, "get_movement_by_id", lambda _id: dict(ligne))
    monkeypatch.setattr(commands.cet_repo, "update_movement", modifier)
    monkeypatch.setattr(
        commands.cet_repo, "get_cet_settings_row", lambda _c: {"company_id": "soc", "cet_enabled": True, "hs_debit_timing": moment}
    )
    monkeypatch.setattr(commands, "_revalidate_movement_business_rules", lambda *_a: None)
    monkeypatch.setattr(commands.cet_notif, "notify_cet_rh_decision", lambda *_a, **_k: None)

    commands.validate_movement("m1", "soc", approved=True, validated_by="rh")

    assert ligne["status"] == "validated"
