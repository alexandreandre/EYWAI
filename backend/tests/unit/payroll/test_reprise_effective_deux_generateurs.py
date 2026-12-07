"""Pas de crédit neuf sans reprise effective du travail : les deux générateurs.

Cartol, J.N.B. (06/12/2026), sans donnée de salarié : arrêt jusqu'au 31/05/2026,
crédit épuisé ; juin au planning « travail » mais bulletin repris à 0 € et 0 h ;
nouvel arrêt du 01/07 au 31/10/2026. Martine ouvrait un crédit neuf au 01/07 et
maintenait le salaire en octobre ; Quadra ne versait rien, à raison
(métallurgie, art. 91.1.3, avenant du 10/06/2024). Le bulletin le dit.

Heures et forfait jours passent par les mêmes arrêts connus
(`poser_les_arrets_connus`) : chaque test tourne sur les deux générateurs.
"""

from __future__ import annotations

import calendar
from datetime import date

import pytest

from tests.unit.payroll.profils_salaries import DEUX_GENERATEURS, SOCIETE, banc  # noqa: F401

pytestmark = pytest.mark.unit

ALERTE = (
    "Pas de reprise effective du travail depuis l'arrêt terminé le 31/05/2026 : "
    "pas de nouveau crédit (art. 91.1.3)"
)


#: Le maintien légal (L1226-1, sept jours de carence) du nouvel arrêt est épuisé
#: avant la période du bulletin : seul le crédit de la convention est en jeu.
#: - heures, non-cadre, entré le 03/09/2018 : 120 jours au barème, épuisés le
#:   29/04/2024 ; 80 jours au légal, jusqu'au 25/09/2026 ;
#: - forfait jours, cadre, entré le 03/01/2022 : 90 jours à 100 % puis 90 à 50 %
#:   au barème, épuisés le 28/06/2024 ; 60 jours au légal, jusqu'au 05/09/2026
#:   (la période du forfait commence le 21/09).
ENTREE = {"heures": "2018-09-03", "forfait_jours": "2022-01-03"}


def _arret(annee: int, mois: int, debut: str, fin: str) -> dict[int, dict]:
    """Tous les jours du mois dans l'arrêt du `debut` au `fin` (bornes réelles)."""
    jours = {}
    for j in range(1, calendar.monthrange(annee, mois)[1] + 1):
        ouvre = date(annee, mois, j).weekday() < 5
        jours[j] = {
            "type": "arret_maladie" if ouvre else "weekend",
            "arret_type": "maladie_simple",
            "date_debut_arret_reel": debut,
            "date_fin_arret_reel": fin,
        }
    return jours


def _juin(brut: float, heures: float) -> dict:
    """Le bulletin de juin repris de l'ancien logiciel."""
    return {
        "id": "bulletin-juin",
        "company_id": SOCIETE,
        "year": 2026,
        "month": 6,
        "origine": "importe",
        "status": "brouillon",
        "payslip_data": {
            "salaire_brut": brut,
            "calcul_du_brut": [
                {"libelle": "Salaire de base", "quantite": 151.67, "gain": 2500.0},
                *([{"libelle": "Absence entrée 010626-300626", "quantite": 151.67, "perte": 2500.0}] if not brut else []),
            ],
            "cumuls": {"cumuls": {"heures_remunerees": heures}},
        },
    }


def _octobre(
    banc, profil, juin: dict, *, reel_de_juin_recopie: bool = True, bareme: str | None = "metallurgie_3248"  # noqa: F811
) -> dict:
    banc.base.tables["company_maintenance_settings"] = [
        {"company_id": SOCIETE, **({"bareme_convention": bareme} if bareme else {})}
    ]
    banc.base.tables["payslips"] = [{**juin, "employee_id": f"salarie-{profil}"}]
    second = ("2026-07-01", "2026-10-31")
    return banc.generer(
        profil,
        jours=_arret(2026, 10, *second),
        jours_des_mois_voisins={(2026, 9): _arret(2026, 9, *second)},
        autres_mois={
            (2026, 5): _arret(2026, 5, "2024-01-01", "2026-05-31"),
            (2026, 6): {},
            (2026, 7): _arret(2026, 7, *second),
            (2026, 8): _arret(2026, 8, *second),
        },
        # Juin sans pointage : le réel n'est qu'une copie du planning (J.N.B.).
        reels_recopies=((2026, 6),) if reel_de_juin_recopie else (),
        fiche_en_plus={"hire_date": ENTREE[profil]},
    )


def _maintien(donnees: dict) -> float:
    return float(((donnees.get("bloc_maintien") or {}).get("maintien") or {}).get("maintien_verse") or 0.0)


def _alertes(donnees: dict) -> list[str]:
    return list((donnees.get("synthese_net") or {}).get("alertes_maintien") or [])


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_un_mois_sans_travail_entre_deux_arrets_pas_de_maintien(banc, profil):  # noqa: F811
    donnees = _octobre(banc, profil, _juin(brut=0.0, heures=0.0))
    assert _maintien(donnees) == pytest.approx(0.0)
    assert ALERTE in _alertes(donnees)


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_temoin_juin_travaille_et_paye_le_credit_repart(banc, profil):  # noqa: F811
    donnees = _octobre(banc, profil, _juin(brut=2500.0, heures=151.67))
    assert _maintien(donnees) > 0.0
    assert ALERTE not in _alertes(donnees)


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_un_reel_saisi_en_juin_l_emporte_sur_le_bulletin_a_zero(banc, profil):  # noqa: F811
    """Heures faites saisies en juin : la reprise est constatée, le crédit repart."""
    donnees = _octobre(banc, profil, _juin(brut=0.0, heures=0.0), reel_de_juin_recopie=False)
    assert _maintien(donnees) > 0.0
    assert ALERTE not in _alertes(donnees)


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_bulletins_illisibles_regle_d_avant_et_le_bulletin_le_dit(banc, profil, monkeypatch):  # noqa: F811
    from app.modules.payroll.infrastructure import arrets_connus

    def en_panne(*_a, **_k):
        raise ConnectionError("base injoignable")

    monkeypatch.setattr(arrets_connus, "_bulletins_des_mois", en_panne)
    donnees = _octobre(banc, profil, _juin(brut=0.0, heures=0.0))
    assert _maintien(donnees) > 0.0
    assert ALERTE not in _alertes(donnees)
    codes = [a.get("code") for a in donnees.get("alertes_baremes") or [] if isinstance(a, dict)]
    # Métallurgie : la règle de la reprise effective n'a pas pu s'appliquer. Les
    # arrêts, eux, sont lus : pas d'alerte de prolongation.
    assert "repli_reprise_effective" in codes
    assert "repli_arrets_illisibles" not in codes


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_un_bulletin_de_periode_illisible_le_bulletin_le_dit(banc, profil):  # noqa: F811
    """Relecture du 06/12 : la période du bulletin de juin est illisible. Il ne
    parle d'aucun jour (règle d'avant : crédit neuf), et le bulletin le dit."""
    juin = _juin(brut=0.0, heures=0.0)
    juin["payslip_data"]["en_tete"] = {"date_debut_periode": "juin", "date_fin_periode": None}
    donnees = _octobre(banc, profil, juin)
    assert _maintien(donnees) > 0.0
    assert ALERTE not in _alertes(donnees)
    alertes = [a for a in donnees.get("alertes_baremes") or [] if isinstance(a, dict)]
    (repli,) = [a for a in alertes if a.get("code") == "repli_reprise_effective"]
    assert "91.1.3" in repli["message"] and "crédit neuf" in repli["message"]
    assert "repli_arrets_illisibles" not in [a.get("code") for a in alertes]


def _messages(donnees: dict) -> list[str]:
    return [str(a.get("message")) for a in donnees.get("alertes_baremes") or [] if isinstance(a, dict)]


@pytest.mark.parametrize("bareme", ["plasturgie_0292", None])
@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_hors_metallurgie_un_bulletin_illisible_ne_parle_pas_de_l_art_91_1_3(banc, profil, bareme):  # noqa: F811
    """Relecture du 07/12 : `poser_les_reprises` tourne pour toutes les
    conventions. En plasturgie, ou sans barème, la reprise effective ne joue
    pas : un bulletin illisible n'y change rien, et le bulletin n'en dit rien."""
    juin = _juin(brut=0.0, heures=0.0)
    juin["payslip_data"]["en_tete"] = {"date_debut_periode": "juin", "date_fin_periode": None}
    donnees = _octobre(banc, profil, juin, bareme=bareme)
    codes = [a.get("code") for a in donnees.get("alertes_baremes") or [] if isinstance(a, dict)]
    assert "repli_reprise_effective" not in codes
    assert "repli_arrets_illisibles" not in codes
    assert not [m for m in _messages(donnees) if "91.1.3" in m]


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_hors_metallurgie_des_bulletins_non_lus_ne_disent_rien(banc, profil, monkeypatch):  # noqa: F811
    from app.modules.payroll.infrastructure import arrets_connus

    def en_panne(*_a, **_k):
        raise ConnectionError("base injoignable")

    monkeypatch.setattr(arrets_connus, "_bulletins_des_mois", en_panne)
    donnees = _octobre(banc, profil, _juin(brut=0.0, heures=0.0), bareme="plasturgie_0292")
    codes = [a.get("code") for a in donnees.get("alertes_baremes") or [] if isinstance(a, dict)]
    assert "repli_reprise_effective" not in codes
    assert not [m for m in _messages(donnees) if "91.1.3" in m]
