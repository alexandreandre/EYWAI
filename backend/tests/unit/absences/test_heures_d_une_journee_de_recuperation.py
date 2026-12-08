"""Une journée de récupération retire les heures prévues ce jour-là (08/12/2026).

Avant, un cinquième de la semaine : 6,2 h pour un contrat de 31 h, que la journée
fasse 7 h ou 3 h. Fixtures inventées : aucun salarié réel.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from app.modules.absences.application import commands

pytestmark = pytest.mark.unit

_DECEMBRE = [
    {"jour": 15, "type": "travail", "heures_prevues": 7.0},
    {"jour": 16, "type": "travail", "heures_prevues": 3.0},
    {"jour": 17, "type": "conges_payes", "heures_prevues": 0.0},
    {"jour": 18, "type": "travail", "heures_prevues": None},
]


class _Table:
    def __init__(self, lignes):
        self._lignes, self._filtres = lignes, {}

    def select(self, *_):
        return self

    def eq(self, cle, valeur):
        self._filtres[cle] = valeur
        return self

    def limit(self, _):
        return self

    def execute(self):
        data = [x for x in self._lignes if all(x.get(k) == v for k, v in self._filtres.items())]
        return type("R", (), {"data": data})()


class _Base:
    def __init__(self, fiche):
        self._tables = {
            "employees": [{"id": "e1", **fiche}],
            "employee_schedules": [
                {
                    "employee_id": "e1",
                    "year": 2026,
                    "month": 12,
                    "planned_calendar": {"calendrier_prevu": _DECEMBRE},
                }
            ],
        }

    def table(self, nom):
        return _Table(self._tables[nom])


def _heures(jours, *, fiche=None, saisies=None):
    fiche = {"duree_hebdomadaire": 31, "statut": "Non-Cadre", "is_forfait_jour": False, **(fiche or {})}
    with patch.object(commands, "supabase", _Base(fiche)):
        return commands._heures_par_jour_de_recuperation("e1", jours, saisies)


def test_une_journee_vaut_les_heures_prevues():
    assert _heures(["2026-12-15", "2026-12-16"]) == {"2026-12-15": 7.0, "2026-12-16": 3.0}


def test_sans_heures_au_planning_un_cinquieme_de_la_semaine():
    jours = ["2026-12-17", "2026-12-18", "2027-01-04"]
    assert _heures(jours) == dict.fromkeys(jours, 6.2)


def test_au_forfait_jours_le_planning_ne_dit_pas_les_heures():
    fiche = {"is_forfait_jour": True, "duree_hebdomadaire": 35}
    assert _heures(["2026-12-15"], fiche=fiche) == {"2026-12-15": 7.0}
    assert _heures(["2026-12-16"], fiche=fiche) == {"2026-12-16": 7.0}


def test_les_heures_saisies_l_emportent():
    assert _heures(["2026-12-15"], saisies={"2026-12-15": 1}) == {"2026-12-15": 1.0}
