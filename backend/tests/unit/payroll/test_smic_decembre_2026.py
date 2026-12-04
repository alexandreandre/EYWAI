"""SMIC-DEC : un seul lecteur du SMIC, daté par la période du bulletin.

Le SMIC horaire brut passe à 12,51 € au 1ᵉʳ décembre 2026 (urssaf.fr, relu le
04/12/2026 ; décret n° 2026-1082 du 25/11/2026), soit 1 897,35 € par mois.
Poser ce palier dans le barème (nouvelle valeur de tête comprise) ne doit rien
changer aux bulletins d'octobre et de novembre : chaque lecteur (bulletin aux
heures et au forfait jours, réduction générale, contrôle du minimum,
apprentis, maintien, simulation) lit le palier en vigueur à la date du mois
calculé, par `engine.smic`.
"""

from __future__ import annotations

import copy
import json
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.modules.payroll.engine import smic as lecteur
from app.modules.payroll.engine.calcul_reduction_generale import (
    _smic_horaire_de_reference,
)
from app.modules.payroll.engine.controles_convention import controle_taux_sous_smic
from app.modules.payroll.engine.exoneration_alternance import (
    plafond_exoneration_apprenti,
)
from app.modules.payroll.engine.maintien_salaire_service import (
    _plafond_mensuel_sjb_maladie,
)

from .fixtures.baremes_snapshot import baremes_snapshot
from .helpers import build_test_contexte

pytestmark = pytest.mark.unit

#: Le barème tel qu'appliquer.sh (smic-decembre) l'écrira.
SMIC_APRES = {
    "annee": 2026,
    "historique": [
        {"date_debut": "2026-01-01", "cas_general": 12.02},
        {"date_debut": "2026-06-01", "cas_general": 12.31},
        {"date_debut": "2026-12-01", "cas_general": 12.51},
    ],
    "cas_general": 12.51,
    "smic_horaire_brut": 12.51,
    "smic_mensuel_brut": 1897.35,
    "jeune_17_ans": 11.26,
    "jeune_moins_17_ans": 10.01,
}
#: Le barème actif en base au 04/12/2026 (version 4).
SMIC_AVANT = {
    "annee": 2026,
    "historique": SMIC_APRES["historique"][:2],
    "cas_general": 12.31,
    "smic_horaire_brut": 12.31,
    "smic_mensuel_brut": 1867.02,
    "jeune_17_ans": 11.08,
    "jeune_moins_17_ans": 9.85,
}


def _baremes(smic: dict) -> dict:
    b = copy.deepcopy(baremes_snapshot())
    b["smic"] = copy.deepcopy(smic)
    return b


def _contexte(smic: dict, annee: int, mois: int, **kwargs):
    ctx = build_test_contexte(baremes=_baremes(smic), **kwargs)
    ctx.date_fin_periode = lecteur.fin_du_mois(annee, mois)
    ctx.year = annee
    return ctx


# --- Le lecteur -------------------------------------------------------------------------


@pytest.mark.parametrize(
    "mois, attendu",
    [(1, 12.02), (3, 12.02), (5, 12.02), (6, 12.31), (10, 12.31), (11, 12.31), (12, 12.51)],
)
def test_le_smic_horaire_suit_le_mois_du_bulletin(mois, attendu):
    assert lecteur.smic_horaire_du_mois({"smic": SMIC_APRES}, 2026, mois) == attendu
    assert _contexte(SMIC_APRES, 2026, mois).smic_horaire == attendu


@pytest.mark.parametrize("mois", range(1, 12))
def test_poser_le_palier_de_decembre_ne_change_aucun_mois_d_avant(mois):
    avant = _contexte(SMIC_AVANT, 2026, mois)
    apres = _contexte(SMIC_APRES, 2026, mois)
    assert apres.smic_horaire == avant.smic_horaire
    assert apres.smic_mensuel == pytest.approx(avant.smic_mensuel, abs=1e-9)


def test_le_smic_mensuel_de_decembre_est_celui_publie():
    assert round(lecteur.smic_mensuel_au(SMIC_APRES, date(2026, 12, 31)), 2) == 1897.35
    assert round(_contexte(SMIC_APRES, 2026, 12).smic_mensuel, 2) == 1897.35
    assert round(_contexte(SMIC_APRES, 2026, 11).smic_mensuel, 2) == 1867.02


def test_le_lecteur_accepte_le_bloc_seul_ou_tous_les_baremes():
    jour = date(2026, 12, 15)
    assert lecteur.smic_horaire_au(SMIC_APRES, jour) == 12.51
    assert lecteur.smic_horaire_au({"smic": SMIC_APRES}, jour) == 12.51
    assert lecteur.smic_horaire_au({"smic": None}, jour) == 0.0
    assert lecteur.smic_horaire_au({}, jour) == 0.0


def test_sans_jour_ou_avant_le_premier_palier_la_valeur_de_tete():
    assert lecteur.smic_horaire_au(SMIC_APRES, None) == 12.51
    assert lecteur.smic_horaire_au(SMIC_APRES, date(2025, 12, 31)) == 12.51


def test_un_palier_illisible_est_ignore():
    smic = {
        "cas_general": 12.51,
        "historique": [{"date_debut": "n'importe", "cas_general": 99}, {"date_debut": "2026-06-01"}],
    }
    assert lecteur.smic_horaire_au(smic, date(2026, 10, 31)) == 12.51


# --- Réduction générale : SMIC du 1er janvier, inchangé ---------------------------------


@pytest.mark.parametrize("mois", [10, 11, 12])
def test_la_reduction_generale_garde_le_smic_du_1er_janvier(mois):
    ctx = _contexte(SMIC_APRES, 2026, mois)
    ctx.alertes_baremes = []
    ctx.baremes["reduction_generale"] = {"smic_reference_horaire": 12.02}
    assert _smic_horaire_de_reference(ctx) == 12.02


def test_avant_2026_la_reduction_lit_le_smic_du_mois_et_plus_la_valeur_du_jour():
    smic = {
        **SMIC_APRES,
        "historique": [{"date_debut": "2024-11-01", "cas_general": 11.88}, *SMIC_APRES["historique"]],
    }
    ctx = SimpleNamespace(
        baremes={"smic": smic, "reduction_generale": {}},
        year=2025,
        date_fin_periode=date(2025, 10, 31),
        alertes_baremes=[],
    )
    assert _smic_horaire_de_reference(ctx) == 11.88


# --- Contrôle du minimum ----------------------------------------------------------------


def _brut_au_taux(taux: float) -> list[dict]:
    return [{"libelle": "Salaire de base", "taux": taux, "quantite": 151.67}]


def test_un_salaire_a_12_31_passe_en_novembre_et_alerte_en_decembre():
    assert controle_taux_sous_smic(_contexte(SMIC_APRES, 2026, 11), _brut_au_taux(12.31)) == []
    alertes = controle_taux_sous_smic(_contexte(SMIC_APRES, 2026, 12), _brut_au_taux(12.31))
    assert [a["code"] for a in alertes] == ["salaire_sous_smic"]
    assert "12.51" in alertes[0]["message"]


# --- Apprentis --------------------------------------------------------------------------


def test_le_plafond_d_exoneration_apprenti_suit_le_mois():
    regime = {"plafond_exoneration_pct_smic": 0.5}
    octobre = plafond_exoneration_apprenti(_contexte(SMIC_APRES, 2026, 10), regime)
    decembre = plafond_exoneration_apprenti(_contexte(SMIC_APRES, 2026, 12), regime)
    assert octobre == round(12.31 * 35 * 52 / 12 * 0.5, 2)
    assert decembre == round(12.51 * 35 * 52 / 12 * 0.5, 2)


# --- Maintien : plafond des IJ maladie (1,4 SMIC du mois qui précède l'arrêt) ------------


def test_le_plafond_des_ij_lit_le_smic_du_mois_qui_precede_l_arret():
    ctx = _contexte(SMIC_APRES, 2026, 12)
    decembre = _plafond_mensuel_sjb_maladie(ctx, date(2026, 12, 10))
    janvier = _plafond_mensuel_sjb_maladie(ctx, date(2027, 1, 5))
    assert decembre == pytest.approx(1.4 * 12.31 * 35 * 52 / 12)
    assert janvier == pytest.approx(1.4 * 12.51 * 35 * 52 / 12)


# --- Simulation -------------------------------------------------------------------------


def test_la_simulation_prend_le_smic_du_mois_simule():
    from app.modules.payroll.engine.simulation import _calculer_cotisations_reelles

    baremes = _baremes(SMIC_APRES)
    for coti in baremes["cotisations"]["cotisations"]:
        if coti["id"] == "securite_sociale_maladie":
            coti.update({"patronal_plein": 0.13, "patronal_reduit": 0.07})
    # Entre 2,5 SMIC de novembre (4 667,55 €) et 2,5 SMIC de décembre (4 743,38 €).
    brut = 4700.0

    def taux_maladie(month):
        lignes, _s, _p = _calculer_cotisations_reelles(
            brut, "Non-cadre", baremes, {"parametres_paie": {"effectif": 10}}, year=2026, month=month
        )
        (ligne,) = [l for l in lignes if "maladie" in str(l.get("libelle", "")).lower()]
        return ligne["taux_patronal"]

    assert taux_maladie(11) == 0.13  # au-delà de 2,5 SMIC de novembre : taux plein
    assert taux_maladie(12) == 0.07  # sous 2,5 SMIC de décembre : taux réduit


# --- Les deux générateurs ---------------------------------------------------------------


@pytest.fixture
def _hors_ligne(monkeypatch):
    import httpx

    def reseau_interdit(*_a, **_k):
        raise AssertionError("appel réseau pendant un test unitaire")

    monkeypatch.setattr(httpx.Client, "send", reseau_interdit)


@pytest.mark.usefixtures("_hors_ligne")
@pytest.mark.parametrize("forfait", [False, True], ids=["aux_heures", "au_forfait_jours"])
@pytest.mark.parametrize("mois, attendu", [(11, 12.31), (12, 12.51)])
def test_les_deux_generateurs_impriment_le_smic_du_mois(tmp_path, forfait, mois, attendu):
    from app.core.paths import payroll_engine_root
    from app.modules.payroll.documents import payslip_run_forfait, payslip_run_heures

    from .test_annee_des_baremes import _baremes as baremes_calculables
    from .test_annee_des_baremes import _dossier_salarie

    dossier = _dossier_salarie(tmp_path, mois)
    contrat = json.loads((dossier / "contrat.json").read_text(encoding="utf-8"))
    contrat["salarie"]["adresse"] = {"code_postal": "39100"}
    if forfait:
        contrat["contrat"].update({"is_forfait_jour": True, "statut": "Cadre"})
    (dossier / "contrat.json").write_text(json.dumps(contrat), encoding="utf-8")
    entreprise = json.loads((dossier / "entreprise.json").read_text(encoding="utf-8"))
    entreprise["entreprise"].setdefault("identification", {})["adresse"] = {"code_postal": "39100"}
    (dossier / "entreprise.json").write_text(json.dumps(entreprise), encoding="utf-8")
    baremes = baremes_calculables()
    baremes["smic"] = copy.deepcopy(SMIC_APRES)
    calculer = (
        payslip_run_forfait.run_payslip_generation_forfait
        if forfait
        else payslip_run_heures.run_payslip_generation_heures
    )
    bulletin = calculer(
        dossier, 2026, mois, payroll_engine_root(), baremes_override=baremes, persister=False
    )
    assert bulletin["parametres"]["smic_horaire"] == attendu


# --- Un seul lecteur --------------------------------------------------------------------

APP = Path(__file__).resolve().parents[3] / "app"
#: Les seuls fichiers qui touchent encore au bloc `smic` du barème, et pourquoi.
LECTEURS_PERMIS = {
    "modules/payroll/engine/smic.py",  # le lecteur
    "modules/payroll/engine/baremes_loader.py",  # assemblage et contrôle d'intégrité
    "modules/payroll/engine/calcul_reduction_generale.py",  # repli faute de palier au 1er janvier
    "modules/payroll/engine/maintien_salaire_service.py",  # passe le bloc au lecteur
    "modules/oeth_settings/domain/rules.py",  # repli de l'année du barème (guide OETH)
}


def test_aucun_calcul_ne_lit_la_valeur_du_jour_hors_du_lecteur():
    motif = re.compile(r"""\.get\(\s*["']cas_general["']|baremes_lookup\([^)]*["']smic["']""")
    fautifs = sorted(
        str(p.relative_to(APP))
        for p in APP.rglob("*.py")
        if str(p.relative_to(APP)) not in LECTEURS_PERMIS and motif.search(p.read_text(encoding="utf-8"))
    )
    assert fautifs == []
