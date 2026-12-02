"""Activité partielle au mois civil (lot A1, 02/12/2026) : les deux générateurs.

LEWIS, octobre 2026 : fenêtre des variables du 21/09 au 25/10 (heures), période
de paie du forfait du 21/09 au 25/10. Depuis le 17/11, le bulletin d'octobre ne
payait que l'activité partielle du 01 au 25/10 ; le 26 au 31/10 glissait en
novembre. L'allocation est liquidée mensuellement (R5122-14) et l'ancien
logiciel paie au mois civil (« Act. partiel. JJMMAA ») : les deux générateurs
prennent leurs bornes à `bornes_du_bulletin`, le mois civil, jusqu'à la sortie.
Les heures sup et les paniers gardent la fenêtre des variables.

Le vrai chemin du bulletin tourne au bac à sable sur une base en mémoire
(`profils_salaries`), un salarié en heures et un au forfait jours. Les heures
chômées sont vérifiées en absolu : le plafond R5122-19 du mois civil (voir
`PLAFOND_D_OCTOBRE`) se voit dans chaque cas.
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
SORTIE_LE_30 = {**SORTIE_LE_15, "contract_end_date": "2026-10-30"}
#: Les 22 jours ouvrés d'octobre 2026 (du jeudi 1er au vendredi 30).
OUVRES_D_OCTOBRE = [j for j in range(1, 32) if date(2026, 10, j).weekday() < 5]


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


#: Plafond R5122-19 sur un mois civil entier sous contrat (`_plafond_de_la_periode`),
#: règle tenue telle quelle le 02/12/2026 (fiche du ministère : 151,67 h sur le
#: mois) : heures chômées au plus = durée de référence du mois − heures non
#: chômées du mois ; mois entièrement chômé = la durée de référence.
#: - Aux heures, la référence est la durée mensuelle du contrat, 35 × 52 / 12 =
#:   151,67 h. Octobre 2026 compte 22 jours ouvrés de 7 h (154 h) : chaque mois
#:   partiellement chômé perd 2,33 h sur « 7 h par jour » (l'ancien logiciel paie
#:   7 h par jour, sans ce plafond).
#: - Au forfait jours, la référence est 22 jours × (jours du forfait / 218) × 7 h :
#:   151,17 h au forfait de 214 jours (défaut de la société), 154 h à 218 jours
#:   (LEWIS), où rien n'est retiré sur un mois de 22 jours ouvrés.
#: - Au mois de sortie (ou d'entrée), pas de plafond : 7 h par jour chômé.
#: Si la règle change, ces nombres doivent changer avec elle.
FORFAIT_218_JOURS = {
    "specificites_paie": {
        "prelevement_a_la_source": {"taux": 0.0, "is_personnalise": True},
        "forfait_annual_days": 218,
    }
}
PLAFOND_D_OCTOBRE = [
    # 151,67 − 21 jours travaillés × 7 h = 151,67 − 147.
    pytest.param("heures", 1, None, 4.67, id="heures-1-jour"),
    # 151,67 − 11 × 7 = 151,67 − 77.
    pytest.param("heures", 11, None, 74.67, id="heures-11-jours"),
    # Mois entièrement chômé : la durée mensuelle, pas 22 × 7 = 154 h.
    pytest.param("heures", 22, None, 151.67, id="heures-mois-entier"),
    # Forfait de 214 jours : 151,17 − 147.
    pytest.param("forfait_jours", 1, None, 4.17, id="forfait-214-1-jour"),
    pytest.param("forfait_jours", 11, None, 74.17, id="forfait-214-11-jours"),
    pytest.param("forfait_jours", 22, None, 151.17, id="forfait-214-mois-entier"),
    # Forfait de 218 jours (LEWIS) : 154 − 147 = 7 h, rien n'est retiré.
    pytest.param("forfait_jours", 1, FORFAIT_218_JOURS, 7.0, id="forfait-218-1-jour"),
    pytest.param(
        "forfait_jours", 22, FORFAIT_218_JOURS, 154.0, id="forfait-218-mois-entier"
    ),
]


@pytest.mark.parametrize(("profil", "nb_jours", "fiche", "heures"), PLAFOND_D_OCTOBRE)
def test_le_plafond_r5122_19_du_mois_civil(lewis, profil, nb_jours, fiche, heures):
    jours = {j: AP for j in OUVRES_D_OCTOBRE[:nb_jours]}
    donnees = lewis.generer(profil, jours=jours, fiche_en_plus=fiche)

    assert _heures_chomees(donnees) == pytest.approx(heures, abs=0.001)


@pytest.mark.parametrize(
    ("profil", "nb_jours", "heures"),
    [
        pytest.param("heures", 1, 7.0, id="heures-1-jour"),
        pytest.param("heures", 11, 77.0, id="heures-11-jours"),
        pytest.param("forfait_jours", 1, 7.0, id="forfait-1-jour"),
        pytest.param("forfait_jours", 11, 77.0, id="forfait-11-jours"),
    ],
)
def test_au_mois_de_sortie_pas_de_plafond(lewis, profil, nb_jours, heures):
    """Sortie le vendredi 30/10, dernier jour ouvré : le salaire du bulletin est
    proratisé, le plafond ne joue pas ; chaque jour chômé vaut 7 h (4,67 h et
    74,67 h pour le même calendrier sans sortie, aux heures)."""
    jours = {j: AP for j in OUVRES_D_OCTOBRE[:nb_jours]}
    donnees = lewis.generer(profil, jours=jours, fiche_en_plus=SORTIE_LE_30)

    assert lewis.bornes == [(date(2026, 10, 1), date(2026, 10, 30))]
    assert _heures_chomees(donnees) == pytest.approx(heures, abs=0.001)


@pytest.mark.parametrize(
    ("profil", "heures"),
    [
        # 151,67 − 20 × 7 = 11,67 h : le 30/10 compte, plafond compris.
        pytest.param("heures", 11.67, id="heures"),
        # Forfait de 214 jours : 151,17 − 140.
        pytest.param("forfait_jours", 11.17, id="forfait_jours"),
    ],
)
def test_le_30_10_est_paye_en_octobre(lewis, profil, heures):
    donnees = lewis.generer(profil, jours={1: AP, 30: AP})

    assert _heures_chomees(donnees) == pytest.approx(heures, abs=0.001)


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
    # Le 30/10 seul, plafond compris : 4,67 h aux heures, 4,17 h au forfait de 214 jours.
    attendu = 4.67 if profil == "heures" else 4.17
    assert _heures_chomees(avec_octobre) == pytest.approx(attendu, abs=0.001)
    assert lewis.bornes == [OCTOBRE, OCTOBRE]
