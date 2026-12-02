"""Activité partielle au mois civil (lot A1, 02/12/2026) : les deux générateurs.

LEWIS, octobre 2026 : fenêtre des variables du 21/09 au 25/10 (heures), période
de paie du forfait du 21/09 au 25/10. Depuis le 17/11, le bulletin d'octobre ne
payait que l'activité partielle du 01 au 25/10 ; le 26 au 31/10 glissait en
novembre. L'allocation est liquidée mensuellement (R5122-14) et l'ancien
logiciel paie au mois civil (« Act. partiel. JJMMAA ») : les deux générateurs
prennent leurs bornes à `bornes_du_bulletin`, le mois civil, jusqu'à la sortie.
Les heures sup et les paniers gardent la fenêtre des variables.

Le vrai chemin du bulletin tourne au bac à sable sur une base en mémoire
(`profils_salaries`), un salarié en heures et un au forfait jours.
"""

from __future__ import annotations

import calendar
from datetime import date

import pytest

from app.modules.activite_partielle.domain.calcul import LIBELLE_RETENUE
from tests.unit.payroll.profils_salaries import DEUX_GENERATEURS, banc  # noqa: F401

pytestmark = pytest.mark.unit

AP = "activite_partielle"
OCTOBRE = (date(2026, 10, 1), date(2026, 10, 31))
SORTIE_LE_15 = {
    "contract_type": "CDD",
    "hire_date": "2025-01-06",
    "contract_end_date": "2026-10-15",
}


@pytest.fixture
def lewis(banc, monkeypatch):  # noqa: F811
    """Les fenêtres des variables de LEWIS (heures) : octobre du 21/09 au 25/10,
    novembre du 26/10 au 22/11. Au forfait, la période de paie par défaut de la
    société est déjà la même (avant-dernier vendredi, au dimanche). Les bornes
    que chaque générateur donne à `lignes_du_calendrier` sont relevées."""
    from app.modules.activite_partielle.application import service
    from app.modules.payroll.application import periode_variables_service
    from app.shared.domain.periode_variables import FenetreVariables

    fenetres = {
        (2026, 10): (date(2026, 9, 21), date(2026, 10, 25)),
        (2026, 11): (date(2026, 10, 26), date(2026, 11, 22)),
    }

    def fenetre(_societe, annee, mois, **_k):
        debut, fin = fenetres.get(
            (annee, mois),
            (
                date(annee, mois, 1),
                date(annee, mois, calendar.monthrange(annee, mois)[1]),
            ),
        )
        return FenetreVariables(debut=debut, fin=fin, origine="manuel")

    monkeypatch.setattr(
        periode_variables_service, "resoudre_fenetre_variables", fenetre
    )

    relevees: list[tuple[date, date] | None] = []
    vraie = service.lignes_du_calendrier

    def espion(*a, **k):
        relevees.append(k.get("bornes"))
        return vraie(*a, **k)

    monkeypatch.setattr(service, "lignes_du_calendrier", espion)
    banc.bornes = relevees
    return banc


def _heures_chomees(donnees: object) -> float:
    """Les heures de la ligne « Heures chômées (act. part.) », où qu'elle soit."""
    total = 0.0
    if isinstance(donnees, dict):
        if (
            donnees.get("libelle") == LIBELLE_RETENUE
            and donnees.get("gain") is not None
        ):
            total += abs(float(donnees.get("quantite") or 0.0))
        for valeur in donnees.values():
            total += _heures_chomees(valeur)
    elif isinstance(donnees, list):
        for valeur in donnees:
            total += _heures_chomees(valeur)
    return round(total, 2)


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_les_bornes_d_octobre_de_lewis_sont_le_mois_civil(lewis, profil):
    """Le test clé du lot : du 01/10 au 31/10, ni le 21/09 ni le 25/10."""
    lewis.generer(profil, jours={30: AP})

    assert lewis.bornes == [OCTOBRE]


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_le_30_10_est_paye_en_octobre(lewis, profil):
    sans = _heures_chomees(lewis.generer(profil, jours={1: AP}))
    avec = _heures_chomees(lewis.generer(profil, jours={1: AP, 30: AP}))

    assert sans > 0
    assert avec == pytest.approx(sans + 7.0, abs=0.01)


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_le_bulletin_de_novembre_ne_repaie_pas_le_30_10(lewis, profil):
    donnees = lewis.generer(
        profil, mois=11, jours_des_mois_voisins={(2026, 10): {30: AP}}
    )

    assert lewis.bornes == [(date(2026, 11, 1), date(2026, 11, 30))]
    assert _heures_chomees(donnees) == 0.0


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_un_jour_de_septembre_reste_au_bulletin_de_septembre(lewis, profil):
    """Le 24/09 est dans la fenêtre d'octobre ; c'est le bulletin de septembre
    qui le paie, au mois civil."""
    donnees = lewis.generer(profil, jours_des_mois_voisins={(2026, 9): {24: AP}})

    assert _heures_chomees(donnees) == 0.0


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_sortie_le_15_la_periode_s_arrete_a_la_sortie(lewis, profil):
    avec = lewis.generer(
        profil, jours={14: AP, 16: AP, 30: AP}, fiche_en_plus=SORTIE_LE_15
    )
    sans = lewis.generer(profil, jours={16: AP, 30: AP}, fiche_en_plus=SORTIE_LE_15)

    assert lewis.bornes[0] == (date(2026, 10, 1), date(2026, 10, 15))
    # Le 14 est payé ; le 16 et le 30, après la sortie, ne le sont pas.
    assert _heures_chomees(avec) == pytest.approx(7.0, abs=0.01)
    assert _heures_chomees(sans) == 0.0


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_premier_mois_apres_la_reprise(lewis, profil, monkeypatch):
    """Bascule au 30/09 (LEWIS, Quadra) : le 28/09, payé par l'ancien logiciel,
    ne revient pas en octobre ; le 30/10 y est."""
    import app.shared.reprise_paie as reprise

    monkeypatch.setattr(
        reprise, "fin_de_la_reprise_au_premier_mois", lambda *a, **k: date(2026, 9, 30)
    )
    voisins = {(2026, 9): {28: AP}}
    seul_septembre = lewis.generer(profil, jours_des_mois_voisins=voisins)
    avec_octobre = lewis.generer(profil, jours={30: AP}, jours_des_mois_voisins=voisins)

    assert _heures_chomees(seul_septembre) == 0.0
    assert _heures_chomees(avec_octobre) > 0.0
    assert lewis.bornes == [OCTOBRE, OCTOBRE]
