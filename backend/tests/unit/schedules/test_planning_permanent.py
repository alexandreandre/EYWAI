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

    figes: set[tuple[str, int, int]] = set()

    def mois_des_bulletins_figes(self, _ids, _annee):
        return self.figes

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


DECEMBRE = {"mois_du_bulletin": (2026, 12), "aujourd_hui": date(2026, 12, 13)}


def _complet(b: Base, qui: str, a: int, m: int, heures: float) -> None:
    from calendar import monthrange

    b.calendriers[(qui, a, m)] = [
        {"jour": j, "type": "travail" if date(a, m, j).weekday() < 5 else "repos",
         "heures_prevues": heures if date(a, m, j).weekday() < 5 else 0}
        for j in range(1, monthrange(a, m)[1] + 1)
    ]


def test_la_paie_prolonge_sans_toucher_un_jour_deja_pose(base):
    """Relecture du 13/12 : janvier vide, février saisi à 5 h. Février passait à 7 h."""
    _plan(base)
    _complet(base, "e1", 2026, 12, 7)
    _complet(base, "e1", 2027, 2, 5)
    fait = cg.prolonger_le_planning_permanent("c", "e1", **DECEMBRE)
    assert fait["mois"][0] == "2027-01" and fait["mois"][-1] == "2027-12" and "2027-02" not in fait["mois"]
    assert base.heures("e1", 2027, 2, 1) == 5 and base.heures("e1", 2027, 1, 4) == 7.0
    assert not any(e == "e2" for e, _, _ in base.calendriers)
    # Rien de plus au bulletin suivant.
    assert cg.prolonger_le_planning_permanent("c", "e1", **DECEMBRE)["mois"] == []


def test_un_mois_cree_par_un_conge_est_complete(base):
    """Le congé de début janvier a créé le mois, le reste « à saisir »."""
    _plan(base)
    _complet(base, "e1", 2027, 1, 0)
    for e in base.calendriers[("e1", 2027, 1)]:
        if e["type"] == "travail":
            e["heures_prevues"] = None
    base.calendriers[("e1", 2027, 1)][3] = {"jour": 4, "type": "conges_payes", "heures_prevues": 0, "origine": "absence"}
    cg.prolonger_le_planning_permanent("c", "e1", **DECEMBRE)
    assert base.heures("e1", 2027, 1, 4) == 0 and base.heures("e1", 2027, 1, 5) == 7.0


def test_la_paie_de_decembre_faite_en_janvier_pose_janvier(base):
    _plan(base)
    fait = cg.prolonger_le_planning_permanent("c", "e1", mois_du_bulletin=(2026, 12), aujourd_hui=date(2027, 1, 4))
    assert fait["mois"][:2] == ["2026-12", "2027-01"]
    base.calendriers.clear()
    # Le bulletin de janvier, fait en février : janvier n'a aucun planning, il est posé.
    fait = cg.prolonger_le_planning_permanent("c", "e1", mois_du_bulletin=(2027, 1), aujourd_hui=date(2027, 2, 3))
    assert fait["mois"][0] == "2027-01"


def test_l_exception_du_salarie_prime_aussi_en_remplissant_les_vides(base):
    _plan(base)
    _plan(base, scope_type="employees", scope_ref={"employee_ids": ["e1"]}, template_cycle=["a"])
    cg.prolonger_le_planning_permanent("c", "e1", **DECEMBRE)
    assert base.heures("e1", 2027, 1, 4) == 8.0


def test_un_plan_date_ne_se_prolonge_pas(base):
    _plan(base, end_date="2026-12-31")
    assert cg.prolonger_le_planning_permanent("c", "e1", **DECEMBRE)["mois"] == []
    assert base.calendriers == {}


def test_le_planning_s_arrete_avec_le_contrat_et_reprend_s_il_est_prolonge(base):
    _plan(base)
    _complet(base, "e1", 2026, 12, 7)
    base.salaries["e1"]["contract_end_date"] = "2027-02-15"
    fait = cg.prolonger_le_planning_permanent("c", "e1", **DECEMBRE)
    assert fait["mois"] == ["2027-01", "2027-02"]
    assert max(e["jour"] for e in base.calendriers[("e1", 2027, 2)]) == 15
    base.salaries["e1"]["contract_end_date"] = "2027-04-30"
    fait = cg.prolonger_le_planning_permanent("c", "e1", **DECEMBRE)
    assert fait["mois"] == ["2027-02", "2027-03", "2027-04"]
    assert base.heures("e1", 2027, 2, 16) == 7.0


def test_assigner_un_modele_permanent_a_des_salaries(base):
    base.calendriers[("e1", 2027, 1)] = [
        {"jour": 4, "type": "travail", "heures_prevues": 9},
        {"jour": 5, "type": "conges_payes", "heures_prevues": 0, "origine": "absence"},
        {"jour": 6, "type": "activite_partielle", "heures_prevues": 0},
        {"jour": 7, "type": "ecole", "heures_prevues": 7},
        {"jour": 9, "type": "repos", "heures_prevues": 0, "arret_type": "maladie_simple"},
    ]
    resultat = cg.poser_un_modele_permanent("c", ["e1"], "m7", date(2026, 12, 1), aujourd_hui=date(2026, 12, 13))
    assert resultat["employee_count"] == 1 and resultat["end_date"] == "2027-12-31"
    # Décembre, le mois affiché, est enregistré par l'écran ; le serveur écrit la suite.
    assert ("e1", 2026, 12) not in base.calendriers
    assert base.heures("e1", 2027, 1, 4) == 7.0  # le modèle choisi remplace la saisie
    janvier = {e["jour"]: e for e in base.calendriers[("e1", 2027, 1)]}
    assert [janvier[j]["type"] for j in (5, 6, 7)] == ["conges_payes", "activite_partielle", "ecole"]
    assert janvier[9]["arret_type"] == "maladie_simple"
    plan = base.plans[resultat["plan_id"]]
    assert plan["end_date"] is None and plan["start_date"] == "2026-12-01"
    assert plan["scope_ref"] == {"employee_ids": ["e1"]}
    # Un second salarié, même modèle, même date : le même plan se complète.
    encore = cg.poser_un_modele_permanent("c", ["e2"], "m7", date(2026, 12, 1), aujourd_hui=date(2026, 12, 13))
    assert encore["plan_id"] == resultat["plan_id"]
    assert plan["scope_ref"] == {"employee_ids": ["e1", "e2"]}


def test_generer_la_societe_garde_le_modele_du_salarie_des_le_mois_affiche(base):
    _plan(base)
    cg.poser_un_modele_permanent("c", ["e1"], "a", date(2026, 12, 1), aujourd_hui=date(2026, 12, 13))
    cg.generate_all_active_plans("c", depuis=date(2026, 12, 1))
    assert base.heures("e1", 2026, 12, 7) == 8.0 and base.heures("e1", 2027, 1, 4) == 8.0


def test_ni_un_mois_passe_ni_un_bulletin_valide_ne_change(base):
    base.figes = {("e1", 2026, 12)}
    cg.poser_un_modele_permanent("c", ["e1"], "m7", date(2026, 9, 1), aujourd_hui=date(2026, 12, 13))
    assert min(base.calendriers) == ("e1", 2027, 1)


def test_un_horaire_d_ete_deja_prevu_garde_sa_periode(base):
    _plan(base, scope_type="employees", scope_ref={"employee_ids": ["e1"]}, template_cycle=["b"],
          start_date="2027-07-01", end_date="2027-08-31", name="Été")
    resultat = cg.poser_un_modele_permanent("c", ["e1"], "m7", date(2026, 12, 1), aujourd_hui=date(2026, 12, 13))
    assert resultat["plans_dates_gardes"] == ["Été"]
    assert [base.heures("e1", 2027, m, j) for m, j in ((6, 7), (7, 5), (9, 6))] == [7.0, 6.0, 7.0]


def test_le_dernier_modele_assigne_remplace_le_precedent(base):
    premier = cg.poser_un_modele_permanent("c", ["e1", "e2"], "m7", date(2027, 1, 1))
    cg.poser_un_modele_permanent("c", ["e1"], "a", date(2027, 1, 1))
    assert base.plans[premier["plan_id"]]["scope_ref"] == {"employee_ids": ["e2"]}
    assert base.heures("e1", 2027, 2, 1) == 8.0 and base.heures("e2", 2027, 2, 1) == 1.0


def test_modele_ou_salarie_inconnu_rien_n_est_ecrit(base):
    with pytest.raises(ValueError, match="modèle"):
        cg.poser_un_modele_permanent("c", ["e1"], "inconnu", date(2027, 1, 1))
    with pytest.raises(ValueError, match="salarié"):
        cg.poser_un_modele_permanent("c", ["e1", "ailleurs"], "m7", date(2027, 1, 1))
    assert base.plans == {} and base.calendriers == {}
