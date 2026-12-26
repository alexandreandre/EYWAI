"""D4 : retenue d'une absence lissée (défaut) ou réelle, réglage par société,
aux deux générateurs (heures et forfait jours)."""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.payroll.engine.calcul_brut import coefficient_horaire_reel
from app.modules.payroll.engine.calcul_brut_forfait import calculer_salaire_brut_forfait
from app.modules.payroll.engine.methode_retenue_absence import (
    CLE_METHODE_RETENUE,
    methode_des_parametres,
    parametres_de_retenue,
    valider_methode_retenue_absence,
)

from .helpers import build_test_contexte

pytestmark = pytest.mark.unit


def _ev(jour: str, type_ev: str, heures: float = 0.0) -> dict:
    return {"date_complete": jour, "type": type_ev, "heures": heures}


def test_reglage_lu_et_pose_seulement_en_reelle():
    assert parametres_de_retenue({"settings": {}}) == {}
    assert parametres_de_retenue({"settings": {CLE_METHODE_RETENUE: "taux_de_base"}}) == {}
    assert parametres_de_retenue({"settings": {CLE_METHODE_RETENUE: "horaire_reel"}}) == {
        CLE_METHODE_RETENUE: "horaire_reel"
    }
    assert methode_des_parametres({CLE_METHODE_RETENUE: "n'importe quoi"}) == "taux_de_base"


def test_validation_du_reglage():
    assert valider_methode_retenue_absence(None) is None
    assert valider_methode_retenue_absence("horaire_reel") == "horaire_reel"
    with pytest.raises(ValueError):
        valider_methode_retenue_absence("reel")


def test_heures_lissee_par_defaut_reelle_sur_reglage():
    ctx = build_test_contexte(salaire_base=2000.0)
    jour = date(2026, 10, 14)  # octobre 2026 : 22 jours ouvrés
    assert coefficient_horaire_reel(ctx, jour, [_ev("2026-10-14", "arret_maladie")]) == 1.0
    ctx.entreprise.setdefault("parametres_paie", {})[CLE_METHODE_RETENUE] = "horaire_reel"
    # 151,67 h ÷ 7 h ÷ 22 jours = 0,98487…
    assert coefficient_horaire_reel(ctx, jour, []) == pytest.approx(151.67 / 7 / 22, abs=1e-4)


def _forfait(**reglages):
    ctx = build_test_contexte(statut="Cadre", salaire_base=3608.0,
                              specificites_extra={"is_forfait_jour": True})
    ctx.entreprise.setdefault("parametres_paie", {}).update(reglages)
    ctx.year, ctx.month = 2026, 10
    return ctx


def _retenue_maladie(ctx) -> float:
    res = calculer_salaire_brut_forfait(
        ctx, [_ev("2026-10-14", "arret_maladie")], date(2026, 10, 1), date(2026, 10, 31), []
    )
    ligne = next(l for l in res["lignes_composants_brut"] if l["libelle"].startswith("Absence maladie"))
    return ligne["perte"]


def test_forfait_lissee_par_defaut_21_67():
    assert _retenue_maladie(_forfait()) == pytest.approx(round(3608.0 / 21.67, 2), abs=0.01)


def test_forfait_reelle_jours_ouvres_du_mois():
    # Octobre 2026 : 22 jours ouvrés ; novembre : 21 ; décembre : 23.
    assert _retenue_maladie(_forfait(**{CLE_METHODE_RETENUE: "horaire_reel"})) == pytest.approx(
        round(3608.0 / 22, 2), abs=0.01
    )


def test_forfait_reelle_passe_avant_le_diviseur_de_la_societe():
    ctx = _forfait(**{CLE_METHODE_RETENUE: "horaire_reel", "forfait_jours_ouvres_mois": 21})
    ctx.month = 12
    res = calculer_salaire_brut_forfait(
        ctx, [_ev("2026-12-14", "arret_maladie")], date(2026, 12, 1), date(2026, 12, 31), []
    )
    ligne = next(l for l in res["lignes_composants_brut"] if l["libelle"].startswith("Absence maladie"))
    assert ligne["perte"] == pytest.approx(round(3608.0 / 23, 2), abs=0.01)


def test_empreinte_sans_absence_retenue_ne_change_pas():
    from app.modules.payroll.application.empreinte_entrees_service import (
        _porte_une_absence_retenue,
    )

    avec = {"2026-10": {"e1": [{"type": "arret_maladie"}]}}
    sans = {"2026-10": {"e1": [{"type": "travail_base"}, {"type": "conges_payes"}]}}
    assert _porte_une_absence_retenue(avec, 2026, 10) is True
    assert _porte_une_absence_retenue(sans, 2026, 10) is False
