"""Reprise effective du travail entre deux arrêts, lue aux plannings et aux bulletins.

Métallurgie, art. 91.1.3 (avenant du 10/06/2024, Légifrance relu le 06/12/2026) :
un nouveau crédit suppose un arrêt « séparé du précédent par une reprise
effective du travail ». Cas de Cartol (J.N.B., 06/12/2026), sans donnée de
salarié : arrêt jusqu'au 31/05/2026, juin au planning « travail » mais bulletin
repris de Quadra à 0 € et 0 h, nouvel arrêt dès le 01/07/2026.

`arrets_connus_du_salarie` pose `reprise_avant` sur l'arrêt qui suit l'écart :
False si aucun jour n'y est travaillé, True si un jour l'est, rien si Martine ne
sait pas (activité partielle, prévoyance, planning absent).
"""

from __future__ import annotations

import calendar
from datetime import date

import pytest

from app.modules.payroll.infrastructure.arrets_connus import arrets_connus_du_salarie
from tests.unit.base_en_memoire import BaseEnMemoire

pytestmark = pytest.mark.unit

SALARIE = "salarie-reprise"


def _mois(annee: int, mois: int, jours: dict[int, dict] | None = None) -> dict:
    """Une ligne de planning : lundi-vendredi « travail », week-ends « weekend »."""
    jours = jours or {}
    prevu = []
    for j in range(1, calendar.monthrange(annee, mois)[1] + 1):
        ouvre = date(annee, mois, j).weekday() < 5
        defaut = {"type": "travail" if ouvre else "weekend", "heures_prevues": 7.0 if ouvre else 0.0}
        prevu.append({"jour": j, **defaut, **jours.get(j, {})})
    return {
        "employee_id": SALARIE,
        "year": annee,
        "month": mois,
        "planned_calendar": {"calendrier_prevu": prevu},
    }


def _arret(annee: int, mois: int, debut: str, fin: str) -> dict:
    """Un mois entier dans l'arrêt du `debut` au `fin`."""
    nb = calendar.monthrange(annee, mois)[1]
    return _mois(
        annee,
        mois,
        {
            j: {
                "type": "arret_maladie",
                "heures_prevues": 0.0,
                "arret_type": "maladie_simple",
                "date_debut_arret_reel": debut,
                "date_fin_arret_reel": fin,
            }
            for j in range(1, nb + 1)
        },
    )


def _bulletin(mois: int, *, brut: float, heures_cumulees: float, origine="importe", status="brouillon",
              lignes=(), hors_brut=()) -> dict:
    return {
        "id": f"bulletin-{mois}",
        "employee_id": SALARIE,
        "year": 2026,
        "month": mois,
        "origine": origine,
        "status": status,
        "payslip_data": {
            "salaire_brut": brut,
            "calcul_du_brut": list(lignes),
            "revenus_hors_brut_imposables": list(hors_brut),
            "cumuls": {"cumuls": {"heures_remunerees": heures_cumulees}},
        },
    }


#: Bulletin de juin repris de Quadra : salaire de base et absence se compensent.
JUIN_A_ZERO = _bulletin(
    6,
    brut=0.0,
    heures_cumulees=0.0,
    lignes=(
        {"libelle": "Salaire de base", "quantite": 151.67, "gain": 2149.79, "perte": None},
        {"libelle": "Absence entrée 010626-300626", "quantite": 151.67, "gain": None, "perte": 2149.79},
    ),
)


def _arrets(monkeypatch, juin: dict, bulletins: list[dict]) -> list[dict]:
    base = BaseEnMemoire(
        {
            "employee_schedules": [
                _arret(2026, 5, "2024-01-01", "2026-05-31"),
                juin,
                _arret(2026, 7, "2026-07-01", "2026-10-31"),
                _arret(2026, 10, "2026-07-01", "2026-10-31"),
            ],
            "payslips": bulletins,
        }
    )
    base.brancher(monkeypatch)
    return arrets_connus_du_salarie(SALARIE, 2026, 10)


def _reprise_avant_juillet(arrets: list[dict]):
    second = next(a for a in arrets if a["debut"] == "2026-07-01")
    return second.get("reprise_avant")


def test_un_mois_d_ecart_a_brut_nul_sans_heure_donne_pas_de_reprise(monkeypatch):
    arrets = _arrets(monkeypatch, _mois(2026, 6), [JUIN_A_ZERO])
    assert arrets[0] == {"debut": "2024-01-01", "fin": "2026-05-31", "type": "maladie_simple"}
    assert _reprise_avant_juillet(arrets) is False


def test_un_bulletin_valide_a_zero_compte_aussi(monkeypatch):
    valide = {**JUIN_A_ZERO, "origine": "calcule", "status": "valide"}
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [valide])) is False


def test_un_brouillon_calcule_par_martine_ne_fait_pas_foi(monkeypatch):
    brouillon = {**JUIN_A_ZERO, "origine": "calcule", "status": "brouillon"}
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [brouillon])) is True


def test_un_jour_travaille_donne_une_reprise(monkeypatch):
    """Juin en congés payés sauf le 15, travaillé ; aucun bulletin de juin."""
    juin = _mois(2026, 6, {j: {"type": "conges_payes"} for j in range(1, 31) if j != 15})
    assert _reprise_avant_juillet(_arrets(monkeypatch, juin, [])) is True


def test_des_jours_couverts_par_une_absence_ne_sont_pas_une_reprise(monkeypatch):
    """Juin en congés payés du 1er au 30 (week-ends au repos) : aucune reprise."""
    ouvres = [j for j in range(1, 31) if date(2026, 6, j).weekday() < 5]
    juin = _mois(2026, 6, {j: {"type": "conges_payes"} for j in ouvres})
    assert _reprise_avant_juillet(_arrets(monkeypatch, juin, [])) is False


def test_un_mois_de_travail_paye_donne_une_reprise(monkeypatch):
    travaille = _bulletin(6, brut=2149.79, heures_cumulees=151.67)
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [travaille])) is True


def test_un_mois_d_activite_partielle_totale_garde_la_regle_d_avant(monkeypatch):
    """Activité partielle totale : brut nul, mais une indemnité ; Martine ne tranche pas."""
    ap = _bulletin(
        6,
        brut=0.0,
        heures_cumulees=0.0,
        lignes=({"libelle": "Heures chômées (act. part.)", "quantite": 151.67, "gain": -2149.79},),
        hors_brut=({"libelle": "Indemnité activité partielle", "montant": 1500.0},),
    )
    ouvres = [j for j in range(1, 31) if date(2026, 6, j).weekday() < 5]
    juin_ap = _mois(2026, 6, {j: {"type": "activite_partielle"} for j in ouvres})
    assert _reprise_avant_juillet(_arrets(monkeypatch, juin_ap, [ap])) is None
    # Le planning dit « travail » : le bulletin d'activité partielle n'y change rien.
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [ap])) is True


def test_un_mois_paye_par_la_prevoyance_garde_la_regle_d_avant(monkeypatch):
    prevoyance = _bulletin(
        6,
        brut=0.0,
        heures_cumulees=0.0,
        lignes=JUIN_A_ZERO["payslip_data"]["calcul_du_brut"],
        hors_brut=({"libelle": "IJ prévoyance", "montant": 1200.0},),
    )
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [prevoyance])) is True


def test_des_heures_payees_dans_le_mois_donnent_une_reprise(monkeypatch):
    """Brut nul mais 20 h payées en juin (cumul d'heures de mai à juin) : pas « sans travail »."""
    mai = _bulletin(5, brut=0.0, heures_cumulees=300.0)
    juin = {**JUIN_A_ZERO, "payslip_data": {**JUIN_A_ZERO["payslip_data"], "cumuls": {"cumuls": {"heures_remunerees": 320.0}}}}
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [mai, juin])) is True
    juin_sans_heure = {**juin, "payslip_data": {**juin["payslip_data"], "cumuls": {"cumuls": {"heures_remunerees": 300.0}}}}
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [mai, juin_sans_heure])) is False


def test_sans_planning_ni_bulletin_martine_ne_sait_pas(monkeypatch):
    base = BaseEnMemoire(
        {
            "employee_schedules": [
                _arret(2026, 5, "2024-01-01", "2026-05-31"),
                _arret(2026, 7, "2026-07-01", "2026-10-31"),
            ],
            "payslips": [],
        }
    )
    base.brancher(monkeypatch)
    assert _reprise_avant_juillet(arrets_connus_du_salarie(SALARIE, 2026, 10)) is None


def test_une_prolongation_du_lendemain_ne_porte_rien(monkeypatch):
    """Pas d'écart : rien à dire, le plan juge seul (règle du lendemain)."""
    base = BaseEnMemoire(
        {
            "employee_schedules": [
                _arret(2026, 5, "2026-05-04", "2026-05-31"),
                _arret(2026, 6, "2026-06-01", "2026-06-30"),
            ],
            "payslips": [],
        }
    )
    base.brancher(monkeypatch)
    arrets = arrets_connus_du_salarie(SALARIE, 2026, 6)
    assert all("reprise_avant" not in a for a in arrets)
