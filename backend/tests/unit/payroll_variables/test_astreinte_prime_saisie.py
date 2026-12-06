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

    def order(self, *_a, **_k):
        return self

    def range(self, debut, fin):
        return _Requete(self.lignes[debut : fin + 1])

    def execute(self):
        return MagicMock(data=list(self.lignes))


def _base(saisies: list[str], postes_astreinte: list[str] | None = None):
    tables = {
        "employees": [SALARIE],
        "salary_history": [],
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


# --- Libellés tapés à la main : lecture tolérante (relecture du 04/12) --------------------

DECEMBRE = date(2026, 12, 6)  # milieu de la période de décembre de Cartol (23/11 - 20/12)


@pytest.mark.parametrize(
    "libelle, periode",
    [
        ("Prime d'astreinte Du 23/11/2026 au 29/11/2026", (date(2026, 11, 23), date(2026, 11, 29))),
        ("Prime astreinte du 23/11 au 29/11", (date(2026, 11, 23), date(2026, 11, 29))),
        ("Primes d’astreinte du 29/11/2026 au 23/11/2026", (date(2026, 11, 23), date(2026, 11, 29))),
        ("Prime d'astreinte du 23/11/2025 au 29/11/2025", (date(2026, 11, 23), date(2026, 11, 29))),
        ("Prime d'astreinte du 28/12/2026 au 03/01/2026", (date(2026, 12, 28), date(2027, 1, 3))),
        ("PRIME ASTREINTE 23/11/2026 - 29/11/2026", (date(2026, 11, 23), date(2026, 11, 29))),
        ("Prime d'astreinte du 1/12/26 au 6/12/26", (date(2026, 12, 1), date(2026, 12, 6))),
        ("Prime d'astreinte — 2026-11-30", (date(2026, 11, 30), date(2026, 12, 6))),
    ],
)
def test_la_lecture_des_libelles_est_tolerante(libelle, periode):
    from app.modules.payroll_variables.domain.astreinte_weekend_majoration import (
        periode_d_une_prime,
    )

    assert est_une_prime_d_astreinte(libelle)
    assert periode_d_une_prime(libelle, DECEMBRE) == periode


def test_une_date_impossible_se_lit_comme_sans_dates():
    from app.modules.payroll_variables.domain.astreinte_weekend_majoration import (
        lire_les_primes_d_astreinte,
    )

    datees, sans_dates = lire_les_primes_d_astreinte(["Prime d'astreinte du 31/02/2026"], DECEMBRE)
    assert datees == [] and sans_dates == ["Prime d'astreinte du 31/02/2026"]


# --- Période des variables décalée (Cartol : novembre du 26/10 au 22/11) -----------------

#: Octobre : samedi 31/10 (5 h). Novembre : dimanche 01/11 (2 h), samedi 21/11 (6 h),
#: samedi 28/11 (3 h), dimanche 29/11 (2 h).
CAL_OCTOBRE = [{"jour": 31, "heures_faites": 5.0}]
CAL_NOVEMBRE = [
    {"jour": 1, "heures_faites": 2.0},
    {"jour": 21, "heures_faites": 6.0},
    {"jour": 28, "heures_faites": 3.0},
    {"jour": 29, "heures_faites": 2.0},
]
NOVEMBRE_CARTOL = (date(2026, 10, 26), date(2026, 11, 22))
DECEMBRE_CARTOL = (date(2026, 11, 23), date(2026, 12, 20))


def _base_fenetre(saisies: dict[tuple[int, int], list[str]], postes: list[str] | None = None):
    tables = {
        "employees": [SALARIE],
        "salary_history": [],
        "monthly_inputs": [
            {"employee_id": "emp-1", "year": a, "month": m, "name": nom, "amount": 176.18}
            for (a, m), noms in saisies.items()
            for nom in noms
        ],
        "employee_schedules": [
            {"employee_id": "emp-1", "year": 2026, "month": 10, "actual_hours": {"calendrier_reel": CAL_OCTOBRE}},
            {"employee_id": "emp-1", "year": 2026, "month": 11, "actual_hours": {"calendrier_reel": CAL_NOVEMBRE}},
        ],
        "shifts": [
            {"employee_id": "emp-1", "shift_date": d, "transverse_category": "astreinte"} for d in postes or []
        ],
    }
    base = MagicMock()
    base.table.side_effect = lambda nom: _Requete(tables[nom])
    return base


def _generer(mois: int, fenetre, saisies, postes=None, *, mode="suggest", dry_run=True):
    regles = [{**r, "generation_mode": mode} for r in REGLES]
    with (
        patch(f"{GM}.supabase", _base_fenetre(saisies, postes)),
        patch(f"{GM}.repo") as repo,
        patch(f"{GM}.list_validated_absences_for_employees_in_range", return_value=[]),
        patch(f"{GM}._bornes_variables", return_value=fenetre),
        patch(f"{GM}._bonus_type_meta", side_effect=lambda r: (r["label"], True, True, None, None, None)),
    ):
        repo.list_rules.return_value = regles
        repo.list_special_days.return_value = []
        resultat = generate_monthly_variables("comp-1", 2026, mois, dry_run=dry_run)
    return resultat, repo


def _jours(resultat) -> list[tuple[str, str | None]]:
    return [
        (p["details"].get("work_date") or "alerte", p["details"].get("a_verifier"))
        for p in resultat["preview"]
    ]


def test_fenetre_decalee_les_week_ends_hors_du_mois_civil_comptent():
    """Novembre de Cartol (26/10 - 22/11) : le samedi 31/10 est lu au calendrier
    d'octobre ; les 28 et 29/11 sont de la période de décembre."""
    resultat, _ = _generer(11, NOVEMBRE_CARTOL, {(2026, 11): ["Prime d'astreinte"]})
    assert [j for j, _ in _jours(resultat)] == ["2026-10-31", "2026-11-21", "2026-11-01"]
    assert {m for _, m in _jours(resultat)} == {MENTION_MOIS_ENTIER}


def test_fenetre_decalee_prime_datee_de_la_semaine_a_cheval_sur_octobre():
    resultat, _ = _generer(11, NOVEMBRE_CARTOL, {(2026, 11): ["Prime d'astreinte du 26/10/2026 au 01/11/2026"]})
    assert _jours(resultat) == [("2026-10-31", None), ("2026-11-01", None)]


def test_l_astreinte_du_planning_se_lit_sur_la_semaine_entiere():
    """Astreinte au planning le mardi 27/10, période du 01/11 au 30/11 : le
    dimanche 01/11 est de la même semaine (la lecture commençait au 01/11)."""
    resultat, _ = _generer(11, (date(2026, 11, 1), date(2026, 11, 30)), {}, postes=["2026-10-27"])
    assert _jours(resultat) == [("2026-11-01", None)]


def test_la_semaine_saisie_en_novembre_se_paie_avec_la_periode_qui_la_contient():
    """Prime « du 23/11 au 29/11 » saisie en novembre : rien en novembre (période
    jusqu'au 22/11), sans alerte ; en décembre (période depuis le 23/11), les
    28 et 29/11."""
    saisies = {(2026, 11): ["Prime d'astreinte du 23/11/2026 au 29/11/2026"]}
    novembre, _ = _generer(11, NOVEMBRE_CARTOL, saisies)
    assert novembre["preview"] == []
    decembre, _ = _generer(12, DECEMBRE_CARTOL, saisies)
    assert _jours(decembre) == [("2026-11-28", None), ("2026-11-29", None)]


def test_une_prime_payee_le_mois_suivant_le_dit():
    """Prime « du 16/11 au 22/11 » saisie en décembre : sa semaine est de la
    période de novembre ; la proposition de décembre le dit, une seule fois."""
    decembre, _ = _generer(12, DECEMBRE_CARTOL, {(2026, 12): ["Prime d'astreinte du 16/11/2026 au 22/11/2026"]})
    assert decembre["preview"] == [
        {
            "employee_id": "emp-1", "first_name": "Jean", "last_name": "Essai",
            "rule_code": "astreinte_sat", "rule_label": "Majoration astreinte samedi",
            "amount": 0.0, "quantity": 0.0,
            "details": {
                "a_verifier": "Prime d'astreinte du 16/11/2026 au 22/11/2026 : semaines hors de la "
                "période du 23/11/2026 au 20/12/2026, majorations à vérifier"
            },
        }
    ]
    # Novembre recalculé après la saisie de décembre : la semaine y est comptée.
    novembre, _ = _generer(11, NOVEMBRE_CARTOL, {(2026, 12): ["Prime d'astreinte du 16/11/2026 au 22/11/2026"]})
    assert _jours(novembre) == [("2026-11-21", None)]


def test_en_automatique_les_lignes_devenues_fausses_sont_retirees_et_le_bulletin_le_sait():
    resultat, repo = _generer(
        11, NOVEMBRE_CARTOL, {(2026, 11): ["Prime d'astreinte"]}, mode="auto", dry_run=False
    )
    appels = {c.kwargs["description"]: c.kwargs["noms_gardes"] for c in repo.retirer_saisies_generees_sauf.call_args_list}
    assert appels == {
        "Auto: astreinte_sat": {"Majoration astreinte samedi — 2026-10-31", "Majoration astreinte samedi — 2026-11-21"},
        "Auto: astreinte_sun": {"Majoration astreinte dimanche — 2026-11-01"},
    }
    assert {a["message"] for a in resultat["a_verifier"]} == {MENTION_MOIS_ENTIER}
    # Prime datée depuis : les week-ends hors de sa semaine sont retirés.
    _, repo = _generer(
        11, NOVEMBRE_CARTOL, {(2026, 11): ["Prime d'astreinte du 16/11/2026 au 22/11/2026"]},
        mode="auto", dry_run=False,
    )
    appels = {c.kwargs["description"]: c.kwargs["noms_gardes"] for c in repo.retirer_saisies_generees_sauf.call_args_list}
    assert appels == {
        "Auto: astreinte_sat": {"Majoration astreinte samedi — 2026-11-21"},
        "Auto: astreinte_sun": set(),
    }


def test_en_proposition_rien_n_est_retire():
    resultat, repo = _generer(11, NOVEMBRE_CARTOL, {(2026, 11): ["Prime d'astreinte"]}, mode="suggest", dry_run=False)
    repo.retirer_saisies_generees_sauf.assert_not_called()
    assert resultat["a_verifier"] == []


def test_le_retrait_garde_les_lignes_corrigees_a_la_main():
    from app.modules.payroll_variables.infrastructure import repository

    lignes = [
        {"id": "a", "name": "Majoration astreinte samedi — 2026-11-07", "manual_override": False},
        {"id": "b", "name": "Majoration astreinte samedi — 2026-11-14", "manual_override": True},
        {"id": "c", "name": "Majoration astreinte samedi — 2026-11-21", "manual_override": False},
    ]
    base = MagicMock()
    requete = base.table.return_value.select.return_value
    for methode in ("eq", "is_"):
        getattr(requete, methode).return_value = requete
    requete.execute.return_value = MagicMock(data=lignes)
    with patch.object(repository, "supabase", base):
        n = repository.retirer_saisies_generees_sauf(
            "emp-1", 2026, 11, description="Auto: astreinte_sat",
            noms_gardes={"Majoration astreinte samedi — 2026-11-21"},
        )
    assert n == 1
    base.table.return_value.delete.return_value.eq.assert_called_once_with("id", "a")


def test_le_bulletin_dit_les_variables_a_verifier():
    from app.modules.payroll.documents.variables_automatiques import (
        CODE_ALERTE_VARIABLES_A_VERIFIER,
        _dire_ce_qui_est_a_verifier,
    )
    from app.modules.payroll.engine.replis import (
        fermer_collecte,
        fusionner_replis,
        ouvrir_collecte,
    )

    alertes: list = []
    jeton = ouvrir_collecte(alertes)
    try:
        _dire_ce_qui_est_a_verifier(
            {"a_verifier": [{"message": MENTION_MOIS_ENTIER}, {"message": MENTION_MOIS_ENTIER}]}
        )
    finally:
        fermer_collecte(jeton)
    assert alertes == [
        {
            "code": CODE_ALERTE_VARIABLES_A_VERIFIER,
            "message": f"Variables générées à vérifier dans les primes du mois : {MENTION_MOIS_ENTIER}.",
            "critique": False,
            "severity": "warning",
        }
    ]
    assert fusionner_replis([{"code": "autre"}], alertes) == [{"code": "autre"}, alertes[0]]
