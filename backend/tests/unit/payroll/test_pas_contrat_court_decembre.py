"""PAS-ABATTEMENT : le montant du 1er décembre 2026, les deux générateurs, la DSN.

CGI 204 H, III-1-d ; fiche net-entreprises 1693 : CDD ou mission de deux mois au
plus, sans taux transmis, assiette réduite d'un demi-Smic net imposable sur les
paies des deux premiers mois, sans proratisation. Montant au 01/12/2026 : 778 €
(net-entreprises.fr, « revalorisation du SMIC au 1er décembre 2026 », 02/12/2026).
DSN : 50.002 = net fiscal avant abattement, 50.013 = après, 50.009 = 50.013 ×
taux, 50.008 = « -1 ».
"""

from __future__ import annotations

import copy
import json
from datetime import date

import pytest

from app.modules.payroll.engine import legal_constants as lc
from app.modules.payroll.engine.calcul_net import (
    CODE_ABATTEMENT_A_METTRE_A_JOUR,
    _base_pas_du_mois,
)

from .test_pas_contrat_court import _Contexte

pytestmark = pytest.mark.unit

SMIC_DECEMBRE = {
    "cas_general": 12.51,
    "historique": [
        {"date_debut": "2026-01-01", "cas_general": 12.02},
        {"date_debut": "2026-06-01", "cas_general": 12.31},
        {"date_debut": "2026-12-01", "cas_general": 12.51},
    ],
}


@pytest.mark.parametrize(
    "fin_periode, abattement",
    [
        (date(2026, 11, 30), 766.0),
        (date(2026, 12, 31), 778.0),
        (date(2027, 1, 31), 778.0),  # CDD du 20/11/2026 au 15/01/2027 : 3e mois civil
    ],
)
def test_le_montant_de_decembre_est_778(fin_periode, abattement):
    ctx = _Contexte("2026-11-20", "2027-01-15", date_fin_periode=fin_periode)
    assert _base_pas_du_mois(ctx, 2600.0) == round(2600.0 - abattement, 2)


def test_sans_proratisation_meme_pour_quelques_jours():
    ctx = _Contexte("2026-12-10", "2026-12-15", date_fin_periode=date(2026, 12, 31))
    assert _base_pas_du_mois(ctx, 900.0) == round(900.0 - 778.0, 2)


def test_un_smic_revalorise_apres_le_dernier_montant_est_signale(monkeypatch):
    """Sans le montant de décembre, le Smic du 01/12 dit que 766 € est périmé."""
    monkeypatch.setattr(lc, "ABATTEMENT_PAS_CONTRATS_COURTS", lc.ABATTEMENT_PAS_CONTRATS_COURTS[:-1])
    ctx = _Contexte("2026-12-01", "2026-12-31", date_fin_periode=date(2026, 12, 31))
    ctx.baremes = {**ctx.baremes, "smic": SMIC_DECEMBRE}
    ctx.alertes_baremes = []
    assert _base_pas_du_mois(ctx, 2600.0) == 1834.0
    (alerte,) = ctx.alertes_baremes
    assert alerte["code"] == CODE_ABATTEMENT_A_METTRE_A_JOUR
    assert alerte["critique"] is False and "01/12/2026" in alerte["message"]


def test_avec_le_montant_de_decembre_rien_n_est_signale():
    ctx = _Contexte("2026-12-01", "2026-12-31", date_fin_periode=date(2026, 12, 31))
    ctx.baremes = {**ctx.baremes, "smic": SMIC_DECEMBRE}
    ctx.alertes_baremes = []
    assert _base_pas_du_mois(ctx, 2600.0) == 1822.0
    assert ctx.alertes_baremes == []


# --- Les deux générateurs, puis la DSN ------------------------------------------------


@pytest.fixture
def _hors_ligne(monkeypatch):
    import httpx

    def reseau_interdit(*_a, **_k):
        raise AssertionError("appel réseau pendant un test unitaire")

    monkeypatch.setattr(httpx.Client, "send", reseau_interdit)


def _bulletin_cdd_court(tmp_path, forfait: bool) -> dict:
    from app.core.paths import payroll_engine_root
    from app.modules.payroll.documents import payslip_run_forfait, payslip_run_heures

    from .test_annee_des_baremes import _baremes, _dossier_salarie

    dossier = _dossier_salarie(tmp_path, 12)
    contrat = json.loads((dossier / "contrat.json").read_text(encoding="utf-8"))
    contrat["salarie"]["adresse"] = {"code_postal": "39100"}
    contrat["contrat"].update(
        {"type_contrat": "CDD", "date_entree": "2026-12-01", "date_fin_contrat": "2027-01-15"}
    )
    # Assez haut pour que la grille prélève quelque chose sur la base abattue.
    contrat["remuneration"]["salaire_de_base"]["valeur"] = 5000
    if forfait:
        contrat["contrat"].update({"is_forfait_jour": True, "statut": "Cadre"})
    (dossier / "contrat.json").write_text(json.dumps(contrat), encoding="utf-8")
    entreprise = json.loads((dossier / "entreprise.json").read_text(encoding="utf-8"))
    entreprise["entreprise"].setdefault("identification", {})["adresse"] = {"code_postal": "39100"}
    (dossier / "entreprise.json").write_text(json.dumps(entreprise), encoding="utf-8")
    baremes = _baremes()
    baremes["smic"] = copy.deepcopy({**baremes["smic"], **SMIC_DECEMBRE})
    calculer = (
        payslip_run_forfait.run_payslip_generation_forfait
        if forfait
        else payslip_run_heures.run_payslip_generation_heures
    )
    return calculer(dossier, 2026, 12, payroll_engine_root(), baremes_override=baremes, persister=False)


@pytest.mark.usefixtures("_hors_ligne")
@pytest.mark.parametrize("forfait", [False, True], ids=["aux_heures", "au_forfait_jours"])
def test_les_deux_generateurs_abattent_et_la_dsn_suit(tmp_path, forfait):
    from tests.unit.dsn_export.test_builder_complements import SALARIE, _lignes

    bulletin = _bulletin_cdd_court(tmp_path, forfait)
    synthese = bulletin["synthese_net"]
    net = synthese["net_imposable"]
    pas = synthese["impot_prelevement_a_la_source"]
    assert net > 778
    assert pas["base"] == round(net - 778.0, 2)
    assert pas["taux"] > 0
    assert pas["montant"] == round(pas["base"] * pas["taux"] / 100.0, 2)

    salarie = {
        **SALARIE,
        "hire_date": "2026-12-01",
        "contract_type": "CDD",
        "contract_end_date": "2027-01-15",
        "is_forfait_jour": forfait,
    }
    lignes = dict(_lignes(salarie, bulletin, periode="2026-12"))
    assert lignes["S21.G00.50.002"] == f"{net:.2f}"
    assert lignes["S21.G00.50.013"] == f"{pas['base']:.2f}"
    assert lignes["S21.G00.50.009"] == f"{pas['montant']:.2f}"
    assert lignes["S21.G00.50.006"] == f"{pas['taux']:.2f}"
    assert lignes["S21.G00.50.008"] == "-1"
