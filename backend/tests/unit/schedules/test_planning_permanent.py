"""Plans permanents (Elsa, 03/12/2026) : un modèle assigné vaut tous les mois suivants."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app.modules.schedules.application import calendar_generation as cg

pytestmark = pytest.mark.unit

MODELE = {
    "id": "m7",
    "name": "7 h par jour",
    "day_configs": [{"day": j, "type": "travail", "hours": 7} for j in range(1, 6)],
}
SEMAINE_A = {"id": "a", "name": "A", "day_configs": [{"day": 1, "type": "travail", "hours": 8}]}
SEMAINE_B = {"id": "b", "name": "B", "day_configs": [{"day": 1, "type": "travail", "hours": 6}]}


class Base:
    """Plans et calendriers en mémoire."""

    def __init__(self) -> None:
        self.plans: dict[str, dict[str, Any]] = {}
        self.calendriers: dict[tuple[str, int, int], list[dict[str, Any]]] = {}
        self.salaries = {
            "e1": {"id": "e1", "statut": "Non-Cadre", "is_forfait_jour": False, "first_name": "A", "last_name": "B"},
            "e2": {"id": "e2", "statut": "Cadre", "is_forfait_jour": True, "first_name": "C", "last_name": "D"},
        }

    # plans_repo
    def list_plans(self, _company_id, *, active_only=True):
        return [p for p in self.plans.values() if p.get("is_active", True) or not active_only]

    def get_plan(self, _company_id, plan_id):
        return self.plans.get(plan_id)

    def create_plan(self, _company_id, payload):
        plan = {**payload, "id": f"p{len(self.plans) + 1}", "company_id": "c"}
        self.plans[plan["id"]] = plan
        return plan

    def update_plan(self, _company_id, plan_id, payload):
        self.plans[plan_id].update(payload)
        return self.plans[plan_id]

    def get_templates_by_ids(self, _company_id, ids):
        return {m["id"]: m for m in (MODELE, SEMAINE_A, SEMAINE_B) if m["id"] in ids}

    def resolve_scope_employees(self, _company_id, portee, ref):
        if portee == "employees":
            return [self.salaries[i] for i in (ref or {}).get("employee_ids") or [] if i in self.salaries]
        return list(self.salaries.values())

    # schedule_repository
    def get_schedules_for_months(self, employee_id, mois):
        return [
            {"year": a, "month": m, "planned_calendar": {"calendrier_prevu": self.calendriers[(employee_id, a, m)]}}
            for a, m in mois
            if (employee_id, a, m) in self.calendriers
        ]

    def bulk_upsert_schedules(self, lignes):
        for l in lignes:
            self.calendriers[(l["employee_id"], l["year"], l["month"])] = l["planned_calendar"]["calendrier_prevu"]

    def heures(self, employee_id, a, m, jour):
        return next(e for e in self.calendriers[(employee_id, a, m)] if e["jour"] == jour)["heures_prevues"]


@pytest.fixture
def base(monkeypatch) -> Base:
    b = Base()
    monkeypatch.setattr(cg, "plans_repo", b)
    monkeypatch.setattr(cg, "schedule_repository", b)
    monkeypatch.setattr(cg, "day_numbers_observed_holidays", lambda *_a: set())
    monkeypatch.setattr(cg, "horizon_permanent", lambda _j=None: date(2027, 12, 31))
    return b


def _plan(b: Base, **k) -> dict[str, Any]:
    return b.create_plan("c", {
        "name": "Plan", "scope_type": "company", "scope_ref": {}, "template_cycle": ["m7"], "cycle_anchor": None,
        "start_date": "2026-12-01", "end_date": None, "overwrite_mode": "preserve_manual", "is_active": True, **k,
    })


def test_un_plan_sans_fin_va_jusqu_a_la_fin_de_l_annee_suivante(base):
    plan = _plan(base)
    resultat = cg.generate_from_plan("c", plan["id"])
    assert resultat["end_date"] == "2027-12-31"
    assert base.heures("e1", 2027, 1, 4) == 7.0  # lundi
    assert base.heures("e2", 2027, 12, 1) == 1.0  # forfait : un jour, pas sept heures


def test_generer_a_partir_d_un_mois_ne_touche_pas_les_mois_d_avant(base):
    plan = _plan(base, start_date="2026-01-01", end_date="2026-12-31")
    cg.generate_from_plan("c", plan["id"], depuis=date(2026, 12, 1))
    assert {(a, m) for _, a, m in base.calendriers} == {(2026, 12)}


def test_un_plan_hors_de_la_periode_le_dit(base):
    """Avant : « Générer 2026 » sur un plan 2027 n'écrivait rien et disait « mis à jour »."""
    plan = _plan(base, start_date="2027-01-01", end_date="2027-12-31")
    resultat = cg.generate_from_plan("c", plan["id"], year=2026)
    assert resultat["status"] == "skipped" and "ne couvre pas" in resultat["reason"]
    assert base.calendriers == {}


def test_l_alternance_ne_s_inverse_pas_quand_on_reprend_en_cours_de_plan(base):
    plan = _plan(base, template_cycle=["a", "b"], start_date="2026-11-30")
    cg.generate_from_plan("c", plan["id"])
    entier = {c: v for c, v in base.calendriers.items()}
    base.calendriers.clear()
    cg.generate_from_plan("c", plan["id"], depuis=date(2027, 1, 1))
    assert base.calendriers[("e1", 2027, 2)] == entier[("e1", 2027, 2)]
    assert base.heures("e1", 2027, 1, 4) != base.heures("e1", 2027, 1, 11)


def test_la_paie_prolonge_les_mois_sans_planning_seulement(base):
    _plan(base)
    base.calendriers[("e1", 2027, 1)] = [{"jour": 4, "type": "travail", "heures_prevues": 5}]
    fait = cg.prolonger_le_planning_permanent("c", "e1", aujourd_hui=date(2026, 12, 13))
    assert fait["mois"][0] == "2027-02" and fait["mois"][-1] == "2027-12"
    assert base.heures("e1", 2027, 1, 4) == 5
    assert not any(e == "e2" for e, _, _ in base.calendriers)
    # Rien de plus au bulletin suivant.
    assert cg.prolonger_le_planning_permanent("c", "e1", aujourd_hui=date(2026, 12, 13))["mois"] == []


def test_un_plan_date_ou_un_contrat_fini_ne_se_prolonge_pas(base):
    plan = _plan(base, end_date="2026-12-31")
    assert cg.prolonger_le_planning_permanent("c", "e1", aujourd_hui=date(2026, 12, 13))["mois"] == []
    plan["end_date"] = None
    fait = cg.prolonger_le_planning_permanent(
        "c", "e1", fin_de_contrat="2026-12-23", aujourd_hui=date(2026, 12, 13)
    )
    assert fait["mois"] == [] and base.calendriers == {}


def test_assigner_un_modele_permanent_a_des_salaries(base):
    base.calendriers[("e1", 2027, 1)] = [
        {"jour": 4, "type": "travail", "heures_prevues": 9, "manuel": True},
        {"jour": 5, "type": "conges_payes", "heures_prevues": 0, "origine": "absence"},
    ]
    resultat = cg.poser_un_modele_permanent("c", ["e1"], "m7", date(2027, 1, 1))
    assert resultat["employee_count"] == 1 and resultat["end_date"] == "2027-12-31"
    assert base.heures("e1", 2027, 1, 4) == 7.0  # le modèle choisi remplace la saisie
    assert base.heures("e1", 2027, 1, 5) == 0  # l'absence posée reste
    plan = base.plans[resultat["plan_id"]]
    assert plan["end_date"] is None and plan["scope_ref"] == {"employee_ids": ["e1"]}
    # Un second salarié, même modèle, même date : le même plan se complète.
    encore = cg.poser_un_modele_permanent("c", ["e2"], "m7", date(2027, 1, 1))
    assert encore["plan_id"] == resultat["plan_id"]
    assert plan["scope_ref"] == {"employee_ids": ["e1", "e2"]}


def test_le_dernier_modele_assigne_remplace_le_precedent(base):
    premier = cg.poser_un_modele_permanent("c", ["e1", "e2"], "m7", date(2027, 1, 1))
    cg.poser_un_modele_permanent("c", ["e1"], "a", date(2027, 1, 1))
    assert base.plans[premier["plan_id"]]["scope_ref"] == {"employee_ids": ["e2"]}
    assert base.heures("e1", 2027, 1, 4) == 8.0 and base.heures("e2", 2027, 1, 4) == 1.0


def test_modele_ou_salarie_inconnu_rien_n_est_ecrit(base):
    with pytest.raises(ValueError, match="modèle"):
        cg.poser_un_modele_permanent("c", ["e1"], "inconnu", date(2027, 1, 1))
    with pytest.raises(ValueError, match="salarié"):
        cg.poser_un_modele_permanent("c", ["e1", "ailleurs"], "m7", date(2027, 1, 1))
    assert base.plans == {} and base.calendriers == {}
