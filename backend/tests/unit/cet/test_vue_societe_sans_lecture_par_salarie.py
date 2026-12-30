"""Suivi CET d'une société : les mêmes chiffres, sans relire chaque salarié (30/12/2026)."""

from __future__ import annotations

from app.modules.cet.application import queries

SOC = "soc"


def _mouvement(salarie: str, type_: str, statut: str, *, heures=0, jours=0, annee=2026, cree="2026-11-02"):
    return {
        "id": f"{salarie}-{type_}-{cree}", "employee_id": salarie, "movement_type": type_, "status": statut,
        "hours": heures, "days": jours, "year": annee, "month": 11, "created_at": cree,
    }


class _Employes:
    def __init__(self, lignes):
        self.data = lignes
        self.lectures = 0

    def table(self, nom):
        assert nom == "employees", f"lecture inattendue : {nom}"
        self.lectures += 1
        return self

    def select(self, *_a):
        return self

    eq = in_ = select

    def execute(self):
        return self


def test_vue_societe(monkeypatch):
    base = _Employes([
        {"id": "e1", "first_name": "Camille", "last_name": "B", "statut": "Non-Cadre", "is_forfait_jour": False, "team_id": "t1"},
        {"id": "e2", "first_name": "Sacha", "last_name": "A", "statut": "Non-Cadre", "is_forfait_jour": False, "team_id": None},
        {"id": "e3", "first_name": "Claude", "last_name": "C", "statut": "Cadre", "is_forfait_jour": True, "team_id": "t1"},
    ])
    monkeypatch.setattr(queries, "supabase", base)
    monkeypatch.setattr(queries.cet_repo, "get_cet_settings_row",
                        lambda _c: {"company_id": SOC, "cet_enabled": True, "hours_per_rest_day": 7, "max_cp_days_per_year": 5})
    monkeypatch.setattr(queries.cet_repo, "list_managers_by_team", lambda _c: {"t1": "chef"})
    monkeypatch.setattr(queries.cet_repo, "list_movements_for_company", lambda _c: [
        _mouvement("e1", "deposit_hs", "pending", heures=3, cree="2026-12-01"),
        _mouvement("e1", "deposit_cp", "validated", jours=2),
        _mouvement("e1", "deposit_cp", "validated", jours=1, annee=2025, cree="2025-11-02"),
        _mouvement("e1", "deposit_hs", "validated", heures=14, cree="2025-10-01"),
        _mouvement("e3", "adjustment", "validated", heures=63, cree="2026-11-08"),
    ])

    vue = queries.get_cet_overview(SOC, year=2026)

    assert [v["employee_id"] for v in vue] == ["e2", "e1", "e3"], "par nom, forfait jours compris"
    vide, e1, forfait = vue
    assert (forfait["balance_hours"], forfait["balance_days"]) == (63, 9), "solde repris d'un forfait jours visible"
    assert (vide["balance_hours"], vide["pending_count"], vide["has_manager"], vide["last_movement_at"]) == (0, 0, False, None)
    assert (e1["cp_transfer_used_days"], e1["cp_transfer_remaining_days"]) == (2, 3)
    assert (e1["pending_count"], e1["has_manager"], e1["last_movement_at"]) == (1, True, "2026-12-01")
    assert e1["balance_hours"] == 14 + 3 * 7
    assert base.lectures == 1
