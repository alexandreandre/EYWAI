"""Un mois d'une année terminée se recalcule à ses propres barèmes (R-229)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from app.modules.payroll.engine.baremes_loader import assembler_baremes, baremes_de_l_annee

from .helpers import build_test_contexte
from .test_annee_des_baremes import _baremes, _dossier_calculable

pytestmark = pytest.mark.unit

_ACTIFS = {
    "smic": {"annee": 2027, "horaire": 12.5},
    "pss": {"mensuel": 4075},
    "pas": {"baremes": [{"taux": 1}]},
    "primes": [],
}
_FIGE = {"smic": {"annee": 2026, "horaire": 12.02}, "pss": {"mensuel": 4005}, "pas": {"baremes": [{"taux": 2}]}}


def test_sans_ligne_figee_seul_le_plafond_est_celui_de_l_annee():
    baremes = assembler_baremes(_ACTIFS)
    assert "baremes_figes" not in baremes
    vus = baremes_de_l_annee(baremes, 2026)
    assert vus["pss"]["mensuel"] == 4005  # daté par le code, avec ou sans gel
    assert {cle: v for cle, v in vus.items() if cle != "pss"} == {
        cle: v for cle, v in baremes.items() if cle != "pss"
    }


def test_un_bulletin_de_l_annee_figee_prend_ses_taux():
    baremes = assembler_baremes({**_ACTIFS, "baremes_figes_2026": _FIGE})
    vus = baremes_de_l_annee(baremes, 2026)
    assert vus["smic"]["horaire"] == 12.02
    assert vus["pss"]["mensuel"] == 4005
    assert vus["pas"] == [{"taux": 2}]


def test_un_bulletin_de_l_annee_en_cours_garde_les_taux_actifs():
    baremes = assembler_baremes({**_ACTIFS, "baremes_figes_2026": _FIGE})
    assert baremes_de_l_annee(baremes, 2027)["smic"]["horaire"] == 12.5


def test_la_grille_d_impot_figee_garde_ses_dates():
    """La grille de mars 2027, une fois posée, n'alerte pas sur un bulletin de 2026 refait."""
    g26, g27 = [{"taux": 2}], [{"taux": 1}]
    palier26 = {"date_debut": "2026-05-01", "baremes": g26}
    actifs = {"pas": {"baremes": g27, "historique": [palier26, {"date_debut": "2027-03-01", "baremes": g27}]}}
    baremes = assembler_baremes(
        {**actifs, "baremes_figes_2026": {"pas": {"baremes": g26, "historique": [palier26]}}}
    )
    assert baremes_de_l_annee(baremes, 2026)["pas_historique"] == [palier26]
    assert len(baremes_de_l_annee(baremes, 2027)["pas_historique"]) == 2


def test_la_derniere_tranche_de_logement_n_a_pas_de_plafond():
    ctx = build_test_contexte()
    ligne = {"valeur_1_piece_eur": 1, "valeur_par_piece_suppl_eur": 1}
    ctx._poser_avantages_en_nature({"logement": [
        {"remuneration_max_eur": 6112.49, **ligne}, {"remuneration_max_eur": 6112.50, **ligne},
    ]})
    tranches = ctx.entreprise["parametres_paie"]["avantages_en_nature"]["logement_bareme_forfaitaire"]
    assert tranches[0]["remuneration_max"] == 6112.49
    assert "remuneration_max" not in tranches[1]


def test_le_gel_reprend_aussi_les_avantages_en_nature():
    """Posés au chargement, avant que l'année soit connue, ils échappaient au gel."""
    ctx = build_test_contexte()
    ctx._poser_avantages_en_nature({"repas": 5.60, "titre": 7.50, "logement": []})
    ctx.baremes = {
        **ctx.baremes,
        "baremes_figes": {
            "2026": {
                "avantages_en_nature": {
                    "repas": 5.50, "titre": 7.32,
                    "logement": [{"remuneration_max_eur": 2002.5, "valeur_1_piece_eur": 79.7,
                                  "valeur_par_piece_suppl_eur": 42.6}],
                }
            }
        },
    }
    valeurs = ctx.entreprise["parametres_paie"]["avantages_en_nature"]
    ctx.reprendre_avantages_en_nature_figes(2027)
    assert valeurs["repas_valeur_forfaitaire"] == 5.60
    ctx.reprendre_avantages_en_nature_figes(2026)
    assert valeurs["repas_valeur_forfaitaire"] == 5.50
    assert valeurs["titre_restaurant_exoneration_max_patronale"] == 7.32
    assert valeurs["logement_bareme_forfaitaire"][0]["valeur_1_piece"] == 79.7


@pytest.mark.parametrize("forfait", [False, True], ids=["aux_heures", "au_forfait_jours"])
def test_les_deux_generateurs_reprennent_les_avantages_figes(tmp_path, monkeypatch, forfait):
    from app.core.paths import payroll_engine_root
    from app.modules.payroll.documents import payslip_run_forfait, payslip_run_heures
    from app.modules.payroll.engine.contexte import ContextePaie

    vues: list[int] = []
    monkeypatch.setattr(
        ContextePaie, "reprendre_avantages_en_nature_figes", lambda _s, annee: vues.append(annee)
    )
    calculer = (
        payslip_run_forfait.run_payslip_generation_forfait
        if forfait
        else payslip_run_heures.run_payslip_generation_heures
    )
    calculer(
        _dossier_calculable(tmp_path, forfait=forfait), 2026, 1, payroll_engine_root(),
        baremes_override=_baremes(), persister=False,
    )
    assert vues == [2026]


def test_le_plafond_de_transport_lit_les_frais_figes(monkeypatch):
    from app.modules.payroll.documents import plafond_transport
    from app.modules.payroll.engine import baremes_loader, controles_convention

    recus: list = []
    monkeypatch.setattr(
        baremes_loader, "charger_db_baremes",
        lambda _c: {"frais_pro": {"annee": 2027}, "baremes_figes_2026": {"frais_pro": {"annee": 2026}}},
    )
    monkeypatch.setattr(
        controles_convention, "controle_plafond_transport", lambda _cumul, frais, **_k: recus.append(frais) or []
    )

    class _Lignes:
        data = ({"amount": 100, "name": "Transport", "month": 1},)

        def __getattr__(self, _nom):
            return lambda *_a, **_k: self

    for annee in (2026, 2027):
        plafond_transport.alertes_plafond_transport(_Lignes(), "e1", {}, annee, 1)
    assert recus == [{"annee": 2026}, {"annee": 2027}]


def _script():
    chemin = Path(__file__).resolve().parents[3] / "scripts" / "figer_baremes.py"
    spec = importlib.util.spec_from_file_location("figer_baremes", chemin)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_le_script_refuse_de_figer_une_autre_annee():
    lignes = [
        {"config_key": "smic", "config_data": {"annee": 2027}},
        {"config_key": "reduction_generale", "config_data": {"annee": 2027}},
    ]
    with pytest.raises(SystemExit):
        _script().contenu_a_figer(lignes, 2026)


def test_le_script_n_emporte_ni_le_versement_mobilite_ni_le_verrou():
    lignes = [
        {"config_key": "smic", "config_data": {"annee": 2026}},
        {"config_key": "reduction_generale", "config_data": {"annee": 2026}},
        {"config_key": "taux_vmrr", "config_data": {"gros": 1}},
        {"config_key": "payslip_edit_lock", "config_data": {"enabled": False}},
    ]
    assert set(_script().contenu_a_figer(lignes, 2026)) == {"smic", "reduction_generale"}
