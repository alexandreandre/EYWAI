"""Les fiches au salaire du mois : l'historique se lit en entier.

PostgREST rend au plus 1 000 lignes par requête, sans le dire : un historique
plus long était tronqué en silence, et le mois lisait un salaire d'avant.
La lecture va par pages, et les salariés par paquets.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.modules.employees.application import salaire_du_mois as module
from app.modules.employees.application.salaire_du_mois import fiches_au_salaire_du_mois

pytestmark = pytest.mark.unit

LIMITE_POSTGREST = 1000


class _Requete:
    def __init__(self, lignes, journal):
        self.lignes, self.journal, self.filtres, self.tri, self.bornes = lignes, journal, [], None, None

    def select(self, *_a, **_k):
        return self

    def eq(self, col, val):
        self.filtres.append(lambda r: str(r.get(col)) == str(val))
        return self

    def in_(self, col, vals):
        vals = {str(v) for v in vals}
        self.journal.append(len(vals))
        self.filtres.append(lambda r: str(r.get(col)) in vals)
        return self

    def order(self, col, **_k):
        self.tri = col
        return self

    def range(self, debut, fin):
        self.bornes = (debut, fin)
        return self

    def execute(self):
        ok = [r for r in self.lignes if all(f(r) for f in self.filtres)]
        if self.tri:
            ok.sort(key=lambda r: r[self.tri])
        if self.bornes:
            ok = ok[self.bornes[0] : self.bornes[1] + 1]
        return type("R", (), {"data": [dict(r) for r in ok[:LIMITE_POSTGREST]]})


class _Client:
    def __init__(self, lignes):
        self.lignes, self.paquets = lignes, []

    def table(self, nom):
        assert nom == "salary_history"
        return _Requete(self.lignes, self.paquets)


def _historique(eid: str, n: int, depart: date) -> list[dict]:
    """n changements de salaire, un par jour : le dernier fixe le salaire du mois."""
    return [
        {
            "id": f"{eid}-{k:05d}",
            "employee_id": eid,
            "company_id": "co",
            "effective_date": (depart + timedelta(days=k)).isoformat(),
            "ancien_salaire": 2000.0 + k - 1,
            "nouveau_salaire": 2000.0 + k,
        }
        for k in range(n)
    ]


def test_un_historique_de_plus_de_mille_lignes_se_lit_en_entier():
    # 1 200 changements du 01/01/2023 au 15/04/2026 : le dernier (3 199 €) paie octobre 2026.
    client = _Client(_historique("e1", 1200, date(2023, 1, 1)))
    fiches = [{"id": "e1", "salaire_de_base": {"valeur": 9999.0}}]
    (fiche,) = fiches_au_salaire_du_mois(client, "co", fiches, 2026, 10)
    assert fiche["salaire_de_base"]["valeur"] == 3199.0


def test_les_salaries_se_lisent_par_paquets():
    ids = [f"e{k:03d}" for k in range(450)]
    client = _Client([ligne for eid in ids for ligne in _historique(eid, 1, date(2026, 1, 1))])
    fiches = [{"id": eid, "salaire_de_base": {"valeur": 1.0}} for eid in ids]
    resultat = fiches_au_salaire_du_mois(client, "co", fiches, 2026, 10)
    assert {f["salaire_de_base"]["valeur"] for f in resultat} == {2000.0}
    assert max(client.paquets) <= module.TAILLE_PAQUET
    assert sum(client.paquets) == 450
