"""CET Agirc-Arrco : régularisation progressive sur le cumul de l'année (F20, 05/12/2026).

Agirc-Arrco, fiche « Taux de cotisations » (ouverte le 05/12/2026) : la CET
(0,35 %, dont 0,14 % salarial) est « calculée sur les rémunérations dès le
premier euro pour les salariés dont les revenus excèdent le plafond de la
sécurité sociale […] ou le plafond proratisé », et « sera calculée sur
l'ensemble de la rémunération annuelle du salarié dans le cadre de la
régularisation progressive ».

Chaque mois, la CET due sur l'année à ce jour (tout le cumul brut, dans la
limite de 8 plafonds, si le cumul brut dépasse le cumul des plafonds ; rien
sinon) moins celle déjà appelée (cumul `cumul_assiette_cet_appliquee`).
LEWIS, octobre 2026, premier mois après la reprise : le cumul repasse sous le
plafond, l'ancien logiciel rend la CET de l'année (base −32 909,91 € en
tranche 1 et −149,06 € en tranche 2, soit −46,28 € salarial) ; Martine ne
rendait rien.

La CET déjà appelée n'est connue qu'en janvier, au premier mois après une
reprise (l'ancien logiciel régularise) ou une fois le cumul posé : sinon, le
mois seul, comme avant, pour ne jamais rendre une CET que Martine n'a pas
appelée sur le mois seul.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.payroll.engine.calcul_cotisations import (
    CLE_CUMUL_CET,
    _calculer_assiettes,
    calculer_cotisations,
)

from .helpers import build_test_contexte

pytestmark = pytest.mark.unit

#: Fin septembre de LEWIS (ancien logiciel) : 33 058,97 € de brut pour
#: 32 909,91 € de plafonds cumulés, tranche 2 de 149,06 €.
SEPTEMBRE = (33058.97, 32909.91, 32909.91, 149.06)


def _cumuls(brut: float, pss: float, t1: float, t2: float = 0.0, cet: float | None = None) -> dict:
    cumuls = {
        "cumul_brut_agirc_arrco": brut,
        "cumul_pss_agirc_arrco": pss,
        "cumul_tranche_1_appliquee": t1,
        "cumul_tranche_2_appliquee": t2,
    }
    if cet is not None:
        cumuls[CLE_CUMUL_CET] = cet
    return cumuls


def _pss() -> float:
    return build_test_contexte().baremes["pss"]["mensuel"]


def _apres_la_reprise(ctx):
    ctx.fin_de_la_reprise = date(2026, 9, 30)
    return ctx


def test_premier_mois_apres_la_reprise_la_cet_de_l_annee_est_rendue():
    # Octobre à 2 000 € : le cumul brut repasse sous le cumul des plafonds.
    ctx = _apres_la_reprise(build_test_contexte(cumuls=_cumuls(*SEPTEMBRE)))
    ctx.month = 10
    assiettes = _calculer_assiettes(ctx, 2000.0, 0.0)
    assert assiettes["tranche_2"] == pytest.approx(-149.06, abs=0.01)
    assert assiettes["assiette_cet"] == pytest.approx(-33058.97, abs=0.01)
    # 0,14 % salarial : −46,28 €, comme l'ancien logiciel (−46,07 − 0,21).
    assert round(assiettes["assiette_cet"] * 0.0014, 2) == -46.28
    assert ctx.agirc_arrco_cumuls_mois_courant[CLE_CUMUL_CET] == pytest.approx(0.0, abs=0.01)


def test_le_cumul_pose_regularise_le_mois_suivant():
    ctx = build_test_contexte(cumuls=_cumuls(*SEPTEMBRE, cet=33058.97))
    ctx.month = 10
    assert _calculer_assiettes(ctx, 2000.0, 0.0)["assiette_cet"] == pytest.approx(-33058.97, abs=0.01)


def test_sans_cumul_pose_hors_reprise_le_mois_seul_comme_avant():
    """Mois calculés par Martine avant la régularisation : la CET appelée sur
    l'année n'est pas connue, rien n'est rendu."""
    ctx = build_test_contexte(cumuls=_cumuls(*SEPTEMBRE))
    ctx.month = 10
    assiettes = _calculer_assiettes(ctx, 2000.0, 0.0)
    assert assiettes["assiette_cet"] == pytest.approx(0.0, abs=0.01)
    assert CLE_CUMUL_CET not in ctx.agirc_arrco_cumuls_mois_courant


def test_le_cumul_passe_au_dessus_du_plafond_la_cet_porte_sur_toute_l_annee():
    # Fin avril sous le plafond (15 000 € pour 16 020 €, rien d'appelé) ; mai à
    # 8 000 € : le cumul (23 000 €) dépasse le plafond, CET sur tout le cumul.
    ctx = build_test_contexte(cumuls=_cumuls(15000.0, 4 * 4005.0, 15000.0, cet=0.0))
    ctx.baremes["pss"]["mensuel"] = 4005.0
    ctx.month = 5
    assiettes = _calculer_assiettes(ctx, 8000.0, 0.0)
    assert assiettes["assiette_cet"] == pytest.approx(23000.0, abs=0.01)
    assert ctx.agirc_arrco_cumuls_mois_courant[CLE_CUMUL_CET] == pytest.approx(23000.0, abs=0.01)


def test_au_dessus_du_plafond_tous_les_mois_la_cet_reste_le_brut_du_mois():
    pss = _pss()
    ctx = build_test_contexte(
        cumuls=_cumuls(4 * 6000.0, 4 * pss, 4 * pss, 4 * (6000.0 - pss), cet=4 * 6000.0)
    )
    ctx.month = 5
    assert _calculer_assiettes(ctx, 6000.0, 0.0)["assiette_cet"] == pytest.approx(6000.0, abs=0.01)


def test_sous_le_plafond_tous_les_mois_pas_de_cet():
    ctx = build_test_contexte(cumuls=_cumuls(13897.82, 16020.0, 13897.82, cet=0.0))
    ctx.month = 5
    assert _calculer_assiettes(ctx, 4608.0, 0.0)["assiette_cet"] == pytest.approx(0.0, abs=0.01)


def test_en_janvier_rien_d_appele_avant():
    pss = _pss()
    ctx = build_test_contexte()
    ctx.month = 1
    assert _calculer_assiettes(ctx, 6000.0, 0.0)["assiette_cet"] == pytest.approx(6000.0, abs=0.01)
    assert ctx.agirc_arrco_cumuls_mois_courant[CLE_CUMUL_CET] == pytest.approx(6000.0, abs=0.01)
    assert _calculer_assiettes(ctx, pss - 1, 0.0)["assiette_cet"] == pytest.approx(0.0, abs=0.01)


def test_au_dela_de_8_plafonds_la_cet_s_arrete():
    pss = _pss()
    ctx = build_test_contexte()
    ctx.month = 1
    assert _calculer_assiettes(ctx, 10 * pss, 0.0)["assiette_cet"] == pytest.approx(8 * pss, abs=0.01)


def test_cumuls_incomplets_la_cet_reste_celle_du_mois():
    """Plafond des mois d'avant inconnu (cumul brut sans cumul de plafond) :
    rien à régulariser, la CET du mois seulement, comme la limite des 4 plafonds."""
    ctx = _apres_la_reprise(build_test_contexte(cumuls=_cumuls(20000.0, 0.0, 0.0)))
    ctx.month = 6
    assert _calculer_assiettes(ctx, 6000.0, 0.0)["assiette_cet"] == pytest.approx(6000.0, abs=0.01)


def test_la_ligne_de_cet_rend_la_cotisation_de_l_annee():
    """La ligne du bulletin porte la base négative, comme la tranche 2."""
    ctx = _apres_la_reprise(build_test_contexte(cumuls=_cumuls(*SEPTEMBRE)))
    ctx.month = 10
    racine = next(k for k, v in ctx.baremes["cotisations"].items() if isinstance(v, list))
    ctx.baremes["cotisations"][racine].append(
        {"id": "cet", "libelle": "Contribution d'Équilibre Technique (CET)",
         "base": "assiette_cet", "salarial": 0.0014, "patronal": 0.0021}
    )
    lignes, _ = calculer_cotisations(ctx, 2000.0)
    cet = [l for l in lignes if l.get("coti_id") == "cet"]
    assert cet, [l.get("libelle") for l in lignes]
    assert cet[0]["base"] == pytest.approx(-33058.97, abs=0.01)
    assert cet[0]["montant_salarial"] == pytest.approx(-46.28, abs=0.01)


def _cumuls_ecrits(mois: int, avant: dict, agirc: dict) -> dict:
    import json
    import tempfile
    from pathlib import Path

    from app.modules.payroll.documents.payslip_run_common import mettre_a_jour_cumuls

    ctx = build_test_contexte(cumuls=avant)
    ctx.month = mois
    ctx.agirc_arrco_cumuls_mois_courant = agirc
    dossier = Path(tempfile.mkdtemp(prefix="cumuls_cet_"))
    mettre_a_jour_cumuls(
        ctx,
        salaire_brut_mois=2000.0,
        remuneration_hs_mois=0.0,
        resultats_nets_mois={"net_imposable": 1500.0, "montant_impot_pas": 0.0},
        reduction_generale_mois={},
        mois=mois,
        smic_mois=1800.0,
        pss_mois=4005.0,
        chemin_employe=dossier,
    )
    return json.loads((dossier / "cumuls" / f"{mois:02d}.json").read_text(encoding="utf-8"))["cumuls"]


AGIRC_OCTOBRE = {
    "cumul_brut_agirc_arrco": 35058.97,
    "cumul_pss_agirc_arrco": 36914.91,
    "cumul_tranche_2_appliquee": 0.0,
    "cumul_tranche_1_appliquee": 34909.91,
}


def test_le_cumul_de_cet_est_garde_pour_le_mois_suivant():
    ecrits = _cumuls_ecrits(10, _cumuls(*SEPTEMBRE), {**AGIRC_OCTOBRE, CLE_CUMUL_CET: 0.0})
    assert ecrits[CLE_CUMUL_CET] == 0.0


def test_sans_cumul_de_cet_connu_rien_n_est_pose():
    ecrits = _cumuls_ecrits(10, _cumuls(*SEPTEMBRE), dict(AGIRC_OCTOBRE))
    assert CLE_CUMUL_CET not in ecrits
