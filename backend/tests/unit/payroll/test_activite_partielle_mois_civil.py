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
chômées sont vérifiées en absolu : les bornes R5122-19 du mois civil (voir
`JOURS_CHOMES_D_OCTOBRE`) se voient dans chaque cas.
"""

from __future__ import annotations

import calendar
from datetime import date

import pytest

from app.modules.activite_partielle.domain.calcul import LIBELLE_RETENUE
from tests.unit.payroll.profils_salaries import (  # noqa: F401
    DEUX_GENERATEURS,
    alertes,
    banc,
)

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


#: Bornes R5122-19 d'un mois civil entier sous contrat (`_plafond_de_la_periode`),
#: décision du 02/12/2026 (l'ancien logiciel, et la fiche du ministère : « dans
#: la limite de 35 h par semaine ») :
#: - Mois en partie chômé : jour par jour, les heures que le planning prévoit,
#:   au plus la durée prévue du mois (jours chômés compris) moins les heures non
#:   chômées. Octobre 2026 compte 22 jours ouvrés de 7 h (154 h) : un jour
#:   chômé vaut 7 h (154 − 147), aux heures comme au forfait jours. Du 17/11 au
#:   02/12, la borne était la durée mensuelle du contrat, 151,67 h : un jour
#:   chômé ne valait que 4,67 h (151,67 − 147), 4,17 h au forfait de 214 jours.
#: - Mois entièrement chômé : la durée mensuelle du contrat, 35 × 52 / 12 =
#:   151,67 h aux heures (pas 22 × 7 = 154 h) ; au forfait jours, 22 jours ×
#:   (jours du forfait / 218) × 7 h : 151,17 h au forfait de 214 jours (défaut
#:   de la société), 154 h à 218 jours (LEWIS).
#: - Au mois de sortie (ou d'entrée), pas de borne : 7 h par jour chômé.
#: Si la règle change, ces nombres doivent changer avec elle.
FORFAIT_218_JOURS = {
    "specificites_paie": {
        "prelevement_a_la_source": {"taux": 0.0, "is_personnalise": True},
        "forfait_annual_days": 218,
    }
}
JOURS_CHOMES_D_OCTOBRE = [
    pytest.param("heures", 1, None, 7.0, id="heures-1-jour"),
    pytest.param("heures", 11, None, 77.0, id="heures-11-jours"),
    # Un seul jour travaillé : le mois est en partie chômé, 21 × 7 h.
    pytest.param("heures", 21, None, 147.0, id="heures-21-jours"),
    # Mois entièrement chômé : la durée mensuelle, pas 22 × 7 = 154 h.
    pytest.param("heures", 22, None, 151.67, id="heures-mois-entier"),
    pytest.param("forfait_jours", 1, None, 7.0, id="forfait-214-1-jour"),
    pytest.param("forfait_jours", 11, None, 77.0, id="forfait-214-11-jours"),
    pytest.param("forfait_jours", 22, None, 151.17, id="forfait-214-mois-entier"),
    pytest.param("forfait_jours", 1, FORFAIT_218_JOURS, 7.0, id="forfait-218-1-jour"),
    pytest.param(
        "forfait_jours", 22, FORFAIT_218_JOURS, 154.0, id="forfait-218-mois-entier"
    ),
]


@pytest.mark.parametrize(("profil", "nb_jours", "fiche", "heures"), JOURS_CHOMES_D_OCTOBRE)
def test_les_jours_chomes_d_octobre(lewis, profil, nb_jours, fiche, heures):
    jours = {j: AP for j in OUVRES_D_OCTOBRE[:nb_jours]}
    donnees = lewis.generer(profil, jours=jours, fiche_en_plus=fiche)

    assert _heures_chomees(donnees) == pytest.approx(heures, abs=0.001)


#: Le férié du vendredi 25/12/2026 : avec ses heures au planning, ou sans
#: (0 h, comme le planning de LEWIS) ; il vaut alors une journée du contrat.
FERIE_DE_NOEL = [
    pytest.param("ferie", id="ferie-7-h"),
    pytest.param({"type": "ferie", "heures_prevues": 0.0}, id="ferie-sans-heures"),
]


@pytest.mark.parametrize("ferie", FERIE_DE_NOEL)
@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_un_jour_chome_de_decembre_vaut_7_h(lewis, profil, ferie):
    """Décembre 2026 : 23 jours ouvrés (161 h), le 25 férié. Un jour chômé :
    161 h prévues − 154 h non chômées (21 jours travaillés et le férié) = 7 h.
    Avec la durée mensuelle, 151,67 − 154 : rien n'était payé
    (`activite_partielle_sans_heure`)."""
    donnees = lewis.generer(profil, mois=12, jours={1: AP, 25: ferie})

    assert _heures_chomees(donnees) == pytest.approx(7.0, abs=0.001)
    assert "activite_partielle_sans_heure" not in alertes(donnees)


@pytest.mark.parametrize(
    ("profil", "heures"),
    [
        # 20 jours ouvrés (140 h), tous chômés : la durée mensuelle (mensualisation).
        pytest.param("heures", 151.67, id="heures"),
        pytest.param("forfait_jours", 151.17, id="forfait-214"),
    ],
)
def test_fevrier_entierement_chome_vaut_le_mois(lewis, profil, heures):
    ouvres = [j for j in range(1, 29) if date(2026, 2, j).weekday() < 5]
    donnees = lewis.generer(profil, mois=2, jours={j: AP for j in ouvres})

    assert len(ouvres) == 20
    assert _heures_chomees(donnees) == pytest.approx(heures, abs=0.001)


@pytest.mark.parametrize(
    ("profil", "heures"),
    [
        # Au forfait, l'activité partielle se compte en jours chômés de 7 h : le
        # samedi travaillé, sans jour prévu, n'en rattrape pas un (LEWIS, octobre
        # 2026 : 21 h au lieu de 28 h jusqu'au 02/12).
        pytest.param("forfait_jours", 28.0, id="forfait_jours"),
        # Aux heures, ses 7 h restent des heures travaillées du mois (R5122-19) :
        # 154 h prévues − (18 × 7 h + 7 h) = 21 h.
        pytest.param("heures", 21.0, id="heures"),
    ],
)
def test_un_samedi_travaille_et_quatre_jours_chomes(lewis, profil, heures):
    jours = {2: AP, 9: AP, 23: AP, 30: AP, 31: "travail"}
    donnees = lewis.generer(profil, jours=jours, fiche_en_plus=FORFAIT_218_JOURS)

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
    proratisé, aucune borne ne joue ; chaque jour chômé vaut 7 h."""
    jours = {j: AP for j in OUVRES_D_OCTOBRE[:nb_jours]}
    donnees = lewis.generer(profil, jours=jours, fiche_en_plus=SORTIE_LE_30)

    assert lewis.bornes == [(date(2026, 10, 1), date(2026, 10, 30))]
    assert _heures_chomees(donnees) == pytest.approx(heures, abs=0.001)


@pytest.mark.parametrize(
    ("profil", "heures"),
    [
        # Le 1er et le 30/10 : 2 × 7 h (154 h prévues − 140 h travaillées).
        pytest.param("heures", 14.0, id="heures"),
        pytest.param("forfait_jours", 14.0, id="forfait_jours"),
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
    # Le 30/10 seul : 7 h (4,67 h aux heures et 4,17 h au forfait de 214 jours
    # jusqu'au 02/12, sous la durée mensuelle).
    assert _heures_chomees(avec_octobre) == pytest.approx(7.0, abs=0.001)
    assert lewis.bornes == [OCTOBRE, OCTOBRE]


# ------------------------------------------------- jours chômés au bulletin
# Retour d'Elsa du 08/12 : une seule ligne « Heures chômées (act. part.) 56,00 » ;
# Quadra imprimait une ligne par suite de jours. Sous la ligne du total, une
# note par suite de jours qui se suivent, ses dates et ses heures ; aucun
# montant ne change.


def _notes_sous_la_ligne(donnees: dict) -> list[str]:
    from app.modules.payroll.documents.bulletin_view import construire_lignes

    lignes = construire_lignes(donnees)
    rang = next(i for i, l in enumerate(lignes) if l.get("libelle") == LIBELLE_RETENUE)
    notes = []
    for ligne in lignes[rang + 1 :]:
        if ligne.get("type") != "note":
            break
        notes.append(ligne["libelle"])
    return notes


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_le_bulletin_imprime_les_jours_chomes_par_suite(lewis, profil):
    # Jeudi 1er et vendredi 2, lundi 5 (le week-end coupe), vendredi 30.
    donnees = lewis.generer(profil, jours={1: AP, 2: AP, 5: AP, 30: AP})

    assert _heures_chomees(donnees) == 28.0
    assert _notes_sous_la_ligne(donnees) == [
        "Activité partielle du 01/10/26 au 02/10/26 : 14 h",
        "Activité partielle le 05/10/26 : 7 h",
        "Activité partielle le 30/10/26 : 7 h",
    ]


@pytest.mark.parametrize("profil", ["heures"])
def test_au_plafond_les_heures_des_suites_font_le_total(lewis, profil):
    """Mois entier chômé : 151,67 h, pas 22 × 7 ; les heures imprimées aussi."""
    donnees = lewis.generer(profil, jours={j: AP for j in OUVRES_D_OCTOBRE})

    notes = _notes_sous_la_ligne(donnees)
    assert notes[0] == "Activité partielle du 01/10/26 au 02/10/26 : 14 h"
    total = sum(
        float(n.rsplit(": ", 1)[1].removesuffix(" h").replace(",", ".")) for n in notes
    )
    assert round(total, 2) == _heures_chomees(donnees) == 151.67


def test_les_suites_de_jours_chomes():
    from app.modules.activite_partielle.domain.calendrier import plages_des_jours_chomes

    assert plages_des_jours_chomes(
        [["2026-10-05", 3.5], ["2026-10-01", 7], ["2026-10-02", 7], ["2026-10-06", 0], ["illisible", 1]]
    ) == [
        "Activité partielle du 01/10/26 au 02/10/26 : 14 h",
        "Activité partielle le 05/10/26 : 3,5 h",
    ]
    assert plages_des_jours_chomes(None) == []
