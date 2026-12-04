"""PAS-DATE : la grille de taux par défaut suit la date de la paie.

BOI-BAREME-000037 (versions du 10/04/2025 et du 07/04/2026, ouvertes le
04/12/2026) : grille « à compter du 1er mai 2025 » (0 % sous 1 620 €), puis
« à compter du 1er mai 2026 » (0 % sous 1 635 €). Le barème « pas » ne portait
qu'une grille sans date : janvier-avril 2026 recalculés prenaient celle de mai.

Aussi : la borne d'une tranche appartient à la tranche du dessus (« supérieure
ou égale à 1 635 euros »), et la limite d'exonération des apprentis et
stagiaires est la somme des SMIC mensuels de l'année, arrondie à l'euro
(BOI-RSA-CHAMP-20-50-50 § 400 : 22 215 € pour 2026).
"""

from __future__ import annotations

import copy
import json
from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.payroll.engine.baremes_loader import assembler_baremes
from app.modules.payroll.engine.calcul_net import (
    CODE_GRILLE_PAS_SANS_DATE,
    _smic_annuel_de_l_exoneration,
    grille_pas_du_mois,
    taux_pas_neutre,
)
from app.modules.payroll.engine.smic import smic_annuel_brut

pytestmark = pytest.mark.unit


def _grille(*tranches) -> list[dict]:
    return [
        {
            "zone": "metropole",
            "tranches": [{"plafond": p, "taux": t} for p, t in tranches],
        }
    ]


#: Les quatre premières tranches métropole du BOFiP, assez pour les bornes.
G2025 = _grille((1620.0, 0.0), (1683.0, 0.005), (1791.0, 0.013), (None, 0.021))
G2026 = _grille((1635.0, 0.0), (1698.0, 0.005), (1807.0, 0.013), (None, 0.021))
HISTORIQUE = [
    {"date_debut": "2025-05-01", "baremes": G2025},
    {"date_debut": "2026-05-01", "baremes": G2026},
]


def _ctx(fin: date | None, *, courante=G2026, historique=HISTORIQUE):
    return SimpleNamespace(
        baremes={"pas": courante, "pas_historique": historique},
        date_fin_periode=fin,
        alertes_baremes=[],
    )


@pytest.mark.parametrize(
    "fin, attendue",
    [
        (date(2026, 1, 31), G2025),
        (date(2026, 4, 30), G2025),
        (date(2026, 5, 31), G2026),
        (date(2026, 10, 31), G2026),
        (date(2026, 12, 31), G2026),
    ],
)
def test_la_grille_suit_la_paie(fin, attendue):
    assert grille_pas_du_mois(_ctx(fin)) == attendue


def test_sans_historique_ou_sans_date_la_grille_courante():
    assert grille_pas_du_mois(_ctx(date(2026, 1, 31), historique=[])) == G2026
    assert grille_pas_du_mois(_ctx(None)) == G2026
    # Avant le premier palier connu : la grille courante, comme avant.
    assert grille_pas_du_mois(_ctx(date(2025, 3, 31))) == G2026


def test_mai_a_decembre_2026_ne_bougent_pas():
    """La grille datée de mai 2026 est la grille courante : rien ne change."""
    for mois in range(5, 13):
        fin = date(2026, mois, 28)
        assert grille_pas_du_mois(_ctx(fin)) == grille_pas_du_mois(_ctx(fin, historique=[]))


def test_une_grille_courante_sans_palier_remplace_le_dernier_et_le_dit():
    nouvelle = _grille((1700.0, 0.0), (None, 0.05))
    ctx = _ctx(date(2026, 6, 30), courante=nouvelle)
    assert grille_pas_du_mois(ctx) == nouvelle
    assert [a["code"] for a in ctx.alertes_baremes] == [CODE_GRILLE_PAS_SANS_DATE]
    # Un mois d'avant le dernier palier garde sa grille datée.
    assert grille_pas_du_mois(_ctx(date(2026, 3, 31), courante=nouvelle)) == G2025


def test_un_palier_illisible_est_ignore():
    historique = [{"date_debut": "n'importe", "baremes": G2025}, {"date_debut": "2026-05-01", "baremes": []}]
    assert grille_pas_du_mois(_ctx(date(2026, 3, 31), historique=historique)) == G2026


@pytest.mark.parametrize(
    "base, mars, mai",
    [
        (1619.99, 0.0, 0.0),
        (1620.0, 0.5, 0.0),  # « supérieure ou égale à 1 620 euros » (2025)
        (1634.99, 0.5, 0.0),
        (1635.0, 0.5, 0.5),  # « supérieure ou égale à 1 635 euros » (2026)
        (1698.0, 1.3, 1.3),
    ],
)
def test_taux_de_mars_et_de_mai_2026(base, mars, mai):
    assert taux_pas_neutre(grille_pas_du_mois(_ctx(date(2026, 3, 31))), base) == mars
    assert taux_pas_neutre(grille_pas_du_mois(_ctx(date(2026, 5, 31))), base) == mai


def test_le_chargeur_garde_l_historique_lisible():
    assembles = assembler_baremes(
        {"pas": {"baremes": G2026, "historique": [*HISTORIQUE, {"date_debut": "2027-05-01"}, "x"]}}
    )
    assert assembles["pas"] == G2026
    assert assembles["pas_historique"] == HISTORIQUE
    assert assembler_baremes({"pas": {"baremes": G2026}})["pas_historique"] == []


# --- Limite d'exonération des apprentis et stagiaires -----------------------------------

SMIC_2026 = {
    "cas_general": 12.51,
    "historique": [
        {"date_debut": "2026-01-01", "cas_general": 12.02},
        {"date_debut": "2026-06-01", "cas_general": 12.31},
        {"date_debut": "2026-12-01", "cas_general": 12.51},
    ],
}


def test_le_smic_annuel_2026_est_22_215():
    assert smic_annuel_brut({"smic": SMIC_2026}, 2026) == 22215.0
    # Sans le palier de décembre : 5 × 1 823,03 + 7 × 1 867,02 = 22 184,29.
    assert smic_annuel_brut({"smic": SMIC_2026_SANS_DECEMBRE}, 2026) == 22184.0


SMIC_2026_SANS_DECEMBRE = {
    **SMIC_2026,
    "cas_general": 12.31,
    "historique": SMIC_2026["historique"][:2],
}


def _ctx_limite(mois: int, smic: dict) -> SimpleNamespace:
    return SimpleNamespace(
        baremes={"smic": smic}, date_fin_periode=date(2026, mois, 28), smic_mensuel=0.0
    )


@pytest.mark.parametrize(
    "mois, limite",
    [
        # 12 × 1 823,03 = 21 876,36.
        (1, 21876.0),
        # 5 × 1 823,03 + 7 × 1 867,02 = 22 184,29 (de juin à novembre).
        (6, 22184.0),
        (10, 22184.0),
        (11, 22184.0),
        # 5 × 1 823,03 + 6 × 1 867,02 + 1 897,35 = 22 214,62.
        (12, 22215.0),
    ],
)
def test_la_limite_du_mois_ne_lit_que_le_smic_connu_a_ce_mois(mois, limite):
    assert _smic_annuel_de_l_exoneration(_ctx_limite(mois, SMIC_2026)) == limite


@pytest.mark.parametrize("mois", [10, 11])
def test_octobre_et_novembre_ne_bougent_pas_quand_le_palier_de_decembre_est_pose(mois):
    avant = _smic_annuel_de_l_exoneration(_ctx_limite(mois, SMIC_2026_SANS_DECEMBRE))
    apres = _smic_annuel_de_l_exoneration(_ctx_limite(mois, SMIC_2026))
    assert avant == apres == 22184.0


def test_sans_date_de_periode_le_mois_du_bulletin():
    ctx = SimpleNamespace(
        baremes={"smic": SMIC_2026}, date_fin_periode=None, year=2026, month=11, smic_mensuel=0.0
    )
    assert _smic_annuel_de_l_exoneration(ctx) == 22184.0


def test_l_apprenti_est_impose_au_dela_de_22_215(monkeypatch):
    from app.modules.payroll.engine import calcul_net
    from app.modules.payroll.engine.calcul_net import _base_pas_du_mois

    from .helpers import build_test_contexte

    ctx = build_test_contexte(type_contrat="Apprentissage", salaire_base=1500.0)
    ctx.baremes = {**ctx.baremes, "smic": SMIC_2026}
    ctx.date_fin_periode = date(2026, 12, 31)
    ctx.year, ctx.month = 2026, 12
    ctx.cumuls = {"cumuls": {"net_imposable": 21000.0}}
    monkeypatch.setattr(
        calcul_net,
        "contexte_exoneration_apprenti",
        lambda _c: {"exoneration_ir": {"actif": True, "plafond_annuel_pct_smic": 1.0}},
    )
    # 21 000 + 1 500 = 22 500 : 285 € au-delà de 22 215.
    assert _base_pas_du_mois(ctx, 1500.0) == 285.0


def test_l_apprenti_de_novembre_ne_change_pas_apres_le_palier_de_decembre(monkeypatch):
    """Novembre recalculé après la pose du palier de décembre : même base PAS
    (31 € d'écart auparavant, la limite lisait déjà le SMIC de décembre)."""
    from app.modules.payroll.engine import calcul_net
    from app.modules.payroll.engine.calcul_net import _base_pas_du_mois

    from .helpers import build_test_contexte

    monkeypatch.setattr(
        calcul_net,
        "contexte_exoneration_apprenti",
        lambda _c: {"exoneration_ir": {"actif": True, "plafond_annuel_pct_smic": 1.0}},
    )
    bases = []
    for smic in (SMIC_2026_SANS_DECEMBRE, SMIC_2026):
        ctx = build_test_contexte(type_contrat="Apprentissage", salaire_base=2000.0)
        ctx.baremes = {**ctx.baremes, "smic": smic}
        ctx.date_fin_periode = date(2026, 11, 30)
        ctx.year, ctx.month = 2026, 11
        ctx.cumuls = {"cumuls": {"net_imposable": 20500.0}}
        bases.append(_base_pas_du_mois(ctx, 2000.0))
    # 20 500 + 2 000 = 22 500 : 316 € au-delà de 22 184.
    assert bases == [316.0, 316.0]


# --- Les deux générateurs ---------------------------------------------------------------


@pytest.fixture
def _hors_ligne(monkeypatch):
    import httpx

    def reseau_interdit(*_a, **_k):
        raise AssertionError("appel réseau pendant un test unitaire")

    monkeypatch.setattr(httpx.Client, "send", reseau_interdit)


@pytest.mark.usefixtures("_hors_ligne")
@pytest.mark.parametrize("forfait", [False, True], ids=["aux_heures", "au_forfait_jours"])
def test_les_deux_generateurs_lisent_la_grille_du_mois(tmp_path, forfait):
    from app.core.paths import payroll_engine_root
    from app.modules.payroll.documents import payslip_run_forfait, payslip_run_heures

    from .test_annee_des_baremes import _baremes, _dossier_salarie

    ancienne = _grille((1000.0, 0.0), (None, 0.10))
    courante = _grille((99999.0, 0.0), (None, 0.43))
    taux = {}
    for mois in (3, 5):
        dossier = _dossier_salarie(tmp_path / f"m{mois}", mois)
        contrat = json.loads((dossier / "contrat.json").read_text(encoding="utf-8"))
        contrat["salarie"]["adresse"] = {"code_postal": "39100"}
        if forfait:
            contrat["contrat"].update({"is_forfait_jour": True, "statut": "Cadre"})
        (dossier / "contrat.json").write_text(json.dumps(contrat), encoding="utf-8")
        entreprise = json.loads((dossier / "entreprise.json").read_text(encoding="utf-8"))
        entreprise["entreprise"].setdefault("identification", {})["adresse"] = {"code_postal": "39100"}
        (dossier / "entreprise.json").write_text(json.dumps(entreprise), encoding="utf-8")
        baremes = _baremes()
        baremes["pas"] = copy.deepcopy(courante)
        baremes["pas_historique"] = [
            {"date_debut": "2025-05-01", "baremes": ancienne},
            {"date_debut": "2026-05-01", "baremes": courante},
        ]
        calculer = (
            payslip_run_forfait.run_payslip_generation_forfait
            if forfait
            else payslip_run_heures.run_payslip_generation_heures
        )
        bulletin = calculer(
            dossier, 2026, mois, payroll_engine_root(), baremes_override=baremes, persister=False
        )
        taux[mois] = bulletin["synthese_net"]["impot_prelevement_a_la_source"]["taux"]
    assert taux == {3: 10.0, 5: 0.0}
