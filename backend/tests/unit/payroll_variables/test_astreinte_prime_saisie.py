"""ASTREINTE-CARTOL : les majorations du week-end suivent la prime d'astreinte saisie.

Grille de la RH de Cartol (04/12/2026) : prime d'astreinte saisie à la main
(176,18 € la semaine) ; travail le samedi pendant l'astreinte (1 h minimum) =
1 h majorée à 25 %, le dimanche = 1 h à 100 %. Cartol n'a aucune astreinte au
planning : la majoration ne se déclenchait jamais. Elle se déclenche aussi
quand une « Prime d'astreinte » est saisie dans les primes du mois — pour ses
semaines si elle est datée, pour tout le mois sinon (avec une mention).
"""

from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from app.modules.payroll_variables.application.generate_monthly import (
    generate_monthly_variables,
)
from app.modules.payroll_variables.application.preset_astreinte_equipes import (
    PRESET_RULES,
)
from app.modules.payroll_variables.domain.astreinte_weekend_majoration import (
    MENTION_MOIS_ENTIER,
    est_une_prime_d_astreinte,
    lundis_du_mois,
    semaines_des_primes_d_astreinte,
)
from app.modules.payroll_variables.domain.hourly_rate import resolve_hourly_rate

pytestmark = pytest.mark.unit

GM = "app.modules.payroll_variables.application.generate_monthly"


# --- Lecture des semaines dans les libellés ---------------------------------------------


def test_une_prime_datee_vaut_pour_ses_semaines():
    lundis, sans_dates = semaines_des_primes_d_astreinte(
        [
            "Prime d'astreinte du 23/11/2026 au 29/11/2026",
            "Prime d’astreinte du 05/11/2026",  # apostrophe typographique, un seul jour
            "Prime d'astreinte — 2026-11-30",  # prime générée : son lundi
            "Panier repas",
        ],
        2026,
        11,
    )
    assert lundis == {date(2026, 11, 2), date(2026, 11, 23), date(2026, 11, 30)}
    assert sans_dates is False


def test_une_periode_a_cheval_sur_deux_semaines():
    lundis, _ = semaines_des_primes_d_astreinte(["Prime d'astreinte du 27/11/2026 au 03/12/2026"], 2026, 11)
    assert lundis == {date(2026, 11, 23), date(2026, 11, 30)}


def test_une_prime_sans_dates_vaut_pour_le_mois():
    lundis, sans_dates = semaines_des_primes_d_astreinte(["PRIME D'ASTREINTE"], 2026, 11)
    assert lundis == set() and sans_dates is True
    assert lundis_du_mois(2026, 11) == {
        date(2026, 10, 26), date(2026, 11, 2), date(2026, 11, 9),
        date(2026, 11, 16), date(2026, 11, 23), date(2026, 11, 30),
    }


def test_les_autres_saisies_ne_comptent_pas():
    assert not est_une_prime_d_astreinte("Majoration astreinte samedi — 2026-11-28")
    assert not est_une_prime_d_astreinte("Indemnité km astreinte")
    assert est_une_prime_d_astreinte("Prime d'Astreinte de Noël")
    assert semaines_des_primes_d_astreinte(["Majoration astreinte dimanche"], 2026, 11) == (set(), False)


# --- Génération du mois -----------------------------------------------------------------

SALARIE = {
    "id": "emp-1", "first_name": "Jean", "last_name": "Essai", "statut": "Non-Cadre",
    "company_id": "comp-1", "employment_status": "actif", "salaire_de_base": 2000.0,
    "duree_hebdomadaire": 35, "hire_date": "2020-01-01", "contract_type": "CDI",
}
#: Samedi 07/11 (4 h), samedi 28/11 (3 h), dimanche 29/11 (2 h), samedi 21/11 (0,5 h).
CALENDRIER = [
    {"jour": 7, "heures_faites": 4.0},
    {"jour": 21, "heures_faites": 0.5},
    {"jour": 28, "heures_faites": 3.0},
    {"jour": 29, "heures_faites": 2.0},
    {"jour": 30, "heures_faites": 7.0},  # lundi : taux normal, rien
]
REGLES = [
    {**r, "enabled": True, "id": r["code"], "bonus_type_id": None}
    for r in PRESET_RULES
    if r["rule_type"] == "per_astreinte_weekend_majoration"
]


class _Requete:
    def __init__(self, lignes: list[dict[str, Any]]) -> None:
        self.lignes = lignes

    def select(self, *_a, **_k):
        return self

    def eq(self, cle, valeur):
        return _Requete([l for l in self.lignes if l.get(cle) == valeur])

    def in_(self, cle, valeurs):
        return _Requete([l for l in self.lignes if l.get(cle) in valeurs])

    def gte(self, cle, valeur):
        return _Requete([l for l in self.lignes if str(l.get(cle)) >= str(valeur)])

    def lte(self, cle, valeur):
        return _Requete([l for l in self.lignes if str(l.get(cle)) <= str(valeur)])

    def limit(self, *_a):
        return self

    def execute(self):
        return MagicMock(data=list(self.lignes))


def _base(saisies: list[str], postes_astreinte: list[str] | None = None):
    tables = {
        "employees": [SALARIE],
        "monthly_inputs": [
            {"employee_id": "emp-1", "year": 2026, "month": 11, "name": nom, "amount": 176.18}
            for nom in saisies
        ],
        "employee_schedules": [
            {"employee_id": "emp-1", "year": 2026, "month": 11,
             "actual_hours": {"calendrier_reel": CALENDRIER}},
        ],
        "shifts": [
            {"employee_id": "emp-1", "shift_date": d, "transverse_category": "astreinte"}
            for d in postes_astreinte or []
        ],
    }
    base = MagicMock()
    base.table.side_effect = lambda nom: _Requete(tables[nom])
    return base


def _majorations(saisies: list[str], postes_astreinte: list[str] | None = None) -> list[dict]:
    with (
        patch(f"{GM}.supabase", _base(saisies, postes_astreinte)),
        patch(f"{GM}.repo") as repo,
        patch(f"{GM}.list_validated_absences_for_employees_in_range", return_value=[]),
        patch(f"{GM}._bornes_variables", return_value=(date(2026, 11, 1), date(2026, 11, 30))),
    ):
        repo.list_rules.return_value = REGLES
        repo.list_special_days.return_value = []
        resultat = generate_monthly_variables("comp-1", 2026, 11, dry_run=True)
    return [
        {"code": p["rule_code"], "jour": p["details"]["work_date"], "montant": p["amount"],
         "mention": p["details"].get("astreinte")}
        for p in resultat["preview"]
    ]


TAUX = resolve_hourly_rate(SALARIE)


def test_sans_astreinte_ni_prime_aucune_majoration():
    assert _majorations([]) == []


def test_la_prime_datee_declenche_samedi_et_dimanche_de_sa_semaine():
    assert _majorations(["Prime d'astreinte du 23/11/2026 au 29/11/2026"]) == [
        {"code": "astreinte_sat", "jour": "2026-11-28", "montant": round(TAUX * 0.25, 2), "mention": None},
        {"code": "astreinte_sun", "jour": "2026-11-29", "montant": round(TAUX * 1.0, 2), "mention": None},
    ]


def test_la_prime_sans_dates_declenche_tout_le_mois_avec_la_mention():
    majorations = _majorations(["Prime d'astreinte"])
    assert [(m["code"], m["jour"]) for m in majorations] == [
        ("astreinte_sat", "2026-11-07"),
        ("astreinte_sat", "2026-11-28"),  # samedi 21/11 : 0,5 h, sous le minimum d'une heure
        ("astreinte_sun", "2026-11-29"),
    ]
    assert {m["mention"] for m in majorations} == {MENTION_MOIS_ENTIER}


def test_la_mention_ne_marque_que_les_jours_hors_semaine_connue():
    majorations = _majorations(["Prime d'astreinte", "Prime d'astreinte du 23/11/2026 au 29/11/2026"])
    assert {m["jour"]: m["mention"] for m in majorations} == {
        "2026-11-07": MENTION_MOIS_ENTIER,
        "2026-11-28": None,
        "2026-11-29": None,
    }


def test_l_astreinte_du_planning_marche_toujours():
    assert [m["jour"] for m in _majorations([], postes_astreinte=["2026-11-02"])] == ["2026-11-07"]
