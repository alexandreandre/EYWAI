"""« Total pris » du tableau des congés (retour d'Elsa du 08/12).

Le bulletin imprimait les jours pris chez l'ancien logiciel d'après l'ajustement
d'ouverture, qui mêle les jours pris et l'acquis : 4,50 jours pris au lieu de 15 (report
de l'année d'avant), 0,42 jour pris pour une embauche en cours de mois, 7,01 pour 7. Le
dernier bulletin de l'ancien logiciel est dans Martine : ses jours pris font foi. Et la
colonne RTT imprimait « 11 acquis, 0 pris, solde 4 ».

Le tableau est commun aux deux générateurs (`construire_vue_bulletin`).
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.absences.application import queries
from app.modules.absences.domain.rules import poser_les_ajustements_des_compteurs
from app.modules.payroll.documents.bulletin_view import construire_compteurs

pytestmark = pytest.mark.unit

N = "01/06/2026 – 31/05/2027"
N1 = "01/06/2025 – 31/05/2026"
REPRISE = date(2026, 9, 30)


def _tableau(
    monkeypatch, martine, ancien, *, avant=(0.0, 0.0), reprise=REPRISE, au=date(2026, 11, 30), absorbes=()
):
    """`martine` et `ancien` : {"N-1": (acquis, pris, solde), "N": …} ; `avant` : les jours
    que Martine compte déjà jusqu'à la reprise (N-1, N) ; `absorbes` : les congés posés
    dans Martine entre le dernier bulletin de l'ancien logiciel et un recalage à la main."""

    def compteur(valeurs, periode):
        return dict(zip(("acquis", "pris", "solde"), valeurs), periode=periode)

    def soldes(lignes):
        return {
            "conges_payes_periode_precedente": compteur(lignes["N-1"], N1),
            "conges_payes": compteur(lignes["N"], N),
        }

    monkeypatch.setattr(
        queries, "dernier_bulletin_repris", lambda _: (REPRISE, soldes(ancien)) if ancien else None
    )
    monkeypatch.setattr(
        queries.absence_repository, "list_validated_for_employees",
        lambda *_a, **_k: [{"type": "conge_paye", "selected_days": list(absorbes)}],
    )
    balances = soldes(martine)
    queries._poser_les_pris_de_l_ancien_logiciel(
        balances, "e", reprise, au,
        compteurs_jusqu_a=lambda _jour: {"periode_precedente": {"pris": avant[0]}, "periode_courante": {"pris": avant[1]}},
    )
    vue = construire_compteurs({"pied_de_page": {"solde_conges": poser_les_ajustements_des_compteurs(balances)}})
    return {c["titre"]: (c["acquis"], c["pris"], c["solde"]) for c in vue["colonnes"]}


def test_les_jours_pris_chez_l_ancien_logiciel_puis_dans_martine(monkeypatch):
    tableau = _tableau(
        monkeypatch,
        {"N-1": (25.0, 1.0, 19.5), "N": (12.49, 0.0, 12.48)},
        {"N-1": (35.5, 15.0, 20.5), "N": (8.32, 0.0, 8.32)},
    )
    assert tableau == {"CP N-1": (35.5, 16.0, 19.5), "CP N": (12.48, 0.0, 12.48)}


def test_embauche_en_cours_de_mois_aucun_jour_pris_invente(monkeypatch):
    tableau = _tableau(
        monkeypatch,
        {"N-1": (0.0, 0.0, 0.0), "N": (6.24, 0.0, 5.82)},
        {"N-1": (0.0, 0.0, 0.0), "N": (1.66, 0.0, 1.66)},
    )
    assert tableau == {"CP N": (5.82, 0.0, 5.82)}


def test_les_jours_que_martine_compte_deja_ne_comptent_pas_deux_fois(monkeypatch):
    tableau = _tableau(
        monkeypatch,
        {"N-1": (25.0, 12.0, 3.0), "N": (10.41, 0.0, 10.4)},
        {"N-1": (15.0, 12.0, 3.0), "N": (8.32, 0.0, 8.32)},
        avant=(12.0, 0.0),
    )
    assert tableau["CP N-1"] == (15.0, 12.0, 3.0)


def test_apres_un_recalage_a_la_main_le_total_reste_juste(monkeypatch):
    """3 jours posés en octobre, puis les soldes recalés au 31/10 : les jours d'octobre
    sont dans le solde recalé, Martine ne les décompte plus ; « Total pris » les garde."""
    tableau = _tableau(
        monkeypatch,
        {"N-1": (25.0, 1.0, 16.5), "N": (12.49, 0.0, 12.48)},
        {"N-1": (35.5, 15.0, 20.5), "N": (8.32, 0.0, 8.32)},
        reprise=date(2026, 10, 31),
        absorbes=("2026-09-10", "2026-10-05", "2026-10-06", "2026-10-07", "2026-11-23"),
    )
    assert tableau["CP N-1"] == (35.5, 19.0, 16.5)


@pytest.mark.parametrize("reprise", (None, REPRISE))
def test_sans_bulletin_repris_l_ajustement_comme_avant(monkeypatch, reprise):
    tableau = _tableau(
        monkeypatch,
        {"N-1": (25.0, 0.0, 0.0), "N": (4.16, 0.0, 4.16)},
        None,
        reprise=reprise,
    )
    assert tableau["CP N-1"] == (25.0, 25.0, 0.0)


def test_bulletin_repris_illisible_le_bulletin_sort_quand_meme(monkeypatch):
    def panne(*_):
        raise RuntimeError("base coupée")

    monkeypatch.setattr(queries, "dernier_bulletin_repris", panne)
    balances = {"conges_payes": {"acquis": 2.0, "pris": 0.0, "solde": 2.0, "periode": N}}
    queries._poser_les_pris_de_l_ancien_logiciel(
        balances, "e", REPRISE, date(2026, 10, 31), compteurs_jusqu_a=lambda _: {}
    )
    assert "pris_repris" not in balances["conges_payes"]


def test_sans_bulletin_repris_jamais_un_jour_pris_invente():
    """Un écart qui n'est ni une journée ni une demi-journée n'est pas un jour pris."""
    soldes = {"conges_payes": {"acquis": 6.24, "pris": 0.0, "solde": 5.82, "ajustement": -0.42}}
    vue = construire_compteurs({"pied_de_page": {"solde_conges": soldes}})
    assert [(c["acquis"], c["pris"], c["solde"]) for c in vue["colonnes"]] == [(5.82, 0.0, 5.82)]


def test_rtt_le_solde_repris_se_lit_dans_pris():
    vue = construire_compteurs(
        {"pied_de_page": {"solde_conges": {"rtt": {"acquis": 11.0, "pris": 0.5, "solde": 3.5}}}}
    )
    rtt = next(c for c in vue["colonnes"] if c["titre"] == "RTT")
    assert (rtt["acquis"], rtt["pris"], rtt["solde"]) == (11.0, 7.5, 3.5)
