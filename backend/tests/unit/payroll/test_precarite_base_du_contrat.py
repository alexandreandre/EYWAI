"""Indemnité de fin de CDD : sa base est toute la rémunération du contrat.

Code du travail, L1243-8 : l'indemnité de fin de contrat « est égale à 10 % de
la rémunération totale brute versée au salarié » (au titre du contrat,
renouvellements compris, puisqu'un renouvellement ne crée pas de contrat).
Audit du 03/11/2026 (lot F, verdicts 2 et 3) : l'ancien logiciel prenait une
base tronquée, ou y mettait un contrat précédent (un CDI de janvier-février dans
la base d'un CDD de juin-septembre).

Martine prend le cumul `brut_total` du mois d'avant. Pour un mois repris de
l'ancien logiciel, c'est le cumul de l'année civile : un contrat précédent de
l'année y reste. Ce qu'il y a laissé (le cumul du dernier mois avant le début
du contrat) sort maintenant de la base ; un cumul reparti de zéro au premier
mois du contrat n'a rien à retirer. Les cumuls, pas les bulletins : les mois
repris suivent le cumul du cabinet, et un ancien brouillon peut ne plus y
correspondre (filet du 04/11 : un brouillon d'avril à 216,58 € pour un cumul de
280,23 €). Un contrat commencé une année d'avant : le bulletin le signale.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.payroll.engine.calcul_brut import _calculer_prime_precarite_cdd
from app.modules.payroll.engine.reference_remuneration import (
    base_precarite_du_bulletin,
    cumul_avant_le_contrat,
    lire_brut_total_contrat,
)
from tests.unit.base_en_memoire import BaseEnMemoire
from tests.unit.payroll.helpers import build_test_contexte

pytestmark = pytest.mark.unit


def _cumul(annee, mois, brut_total, ouverture=False):
    """`ouverture` : la reprise, telle qu'elle est posée (True : au mois même, sans dire ses mois)."""
    reprise = {"mois_de_bascule": f"{annee}-{mois:02d}"} if ouverture is True else ouverture
    cumuls = {"cumuls": {"brut_total": brut_total}, **({"reprise": reprise} if reprise else {})}
    return {"employee_id": "emp-1", "year": annee, "month": mois, "cumuls": cumuls}


def _bulletin(annee, mois, brut):
    return {"employee_id": "emp-1", "year": annee, "month": mois, "contract_period_id": None,
            "payslip_data": {"salaire_brut": brut}}


def test_le_cumul_laisse_par_le_contrat_d_avant():
    base = BaseEnMemoire({
        "employee_schedules": [
            _cumul(2026, 1, 818.18), _cumul(2026, 2, 3818.18),  # un CDI de janvier-février
            _cumul(2026, 6, 4090.91),  # premier mois du CDD, cumul de l'année civile
            _cumul(2026, 8, 10090.91),
        ]
    })
    assert cumul_avant_le_contrat("emp-1", date(2026, 6, 29), base) == {
        "debut": "2026-06-29", "brut_total_avant": 3818.18, "brut_total_au_debut": 4090.91,
    }


def test_sans_contrat_d_avant_rien_n_est_laisse():
    base = BaseEnMemoire({"employee_schedules": [_cumul(2026, 4, 280.23)]})
    assert cumul_avant_le_contrat("emp-1", date(2026, 4, 21), base) == {
        "debut": "2026-04-21", "brut_total_avant": 0.0, "brut_total_au_debut": 280.23,
    }


def _cdd_de_septembre(avant_le_contrat, brut_total=10090.91, debut="2026-06-29"):
    ctx = build_test_contexte(
        type_contrat="CDD",
        date_entree=debut,
        date_fin_contrat="2026-09-30",
        cumuls={"brut_total": brut_total},
    )
    if avant_le_contrat is not None:
        ctx.contrat["contrat"]["cumul_avant_le_contrat"] = avant_le_contrat
    return ctx


def test_le_contrat_d_avant_sort_de_la_base():
    """Le cas de l'audit : 9 272,73 € de CDD (6 272,73 + 3 000), 3 818,18 € de CDI
    d'avant dans le cumul de l'année."""
    ctx = _cdd_de_septembre({"debut": "2026-06-29", "brut_total_avant": 3818.18, "brut_total_au_debut": 4090.91})
    ligne = _calculer_prime_precarite_cdd(ctx, 3000.0, date(2026, 9, 1), date(2026, 9, 30))
    assert ligne["gain"] == 927.27


def test_un_cumul_reparti_de_zero_au_debut_du_contrat_n_a_rien_a_retirer():
    ctx = _cdd_de_septembre(
        {"debut": "2026-06-29", "brut_total_avant": 3818.18, "brut_total_au_debut": 272.73},
        brut_total=6272.73,
    )
    ligne = _calculer_prime_precarite_cdd(ctx, 3000.0, date(2026, 9, 1), date(2026, 9, 30))
    assert ligne["gain"] == 927.27


def test_sans_contrat_d_avant_la_base_ne_change_pas():
    ctx = _cdd_de_septembre({"debut": "2026-06-29", "brut_total_avant": 0.0, "brut_total_au_debut": 272.73},
                            brut_total=6272.73)
    ligne = _calculer_prime_precarite_cdd(ctx, 3000.0, date(2026, 9, 1), date(2026, 9, 30))
    assert ligne["gain"] == 927.27
    assert not [a for a in ctx.alertes_baremes if str(a.get("code", "")).startswith("precarite")]


def test_sans_lecture_des_cumuls_le_cumul_d_avant():
    ctx = _cdd_de_septembre(None)
    ligne = _calculer_prime_precarite_cdd(ctx, 3000.0, date(2026, 9, 1), date(2026, 9, 30))
    assert ligne["gain"] == 1309.09


def test_un_contrat_commence_l_annee_d_avant_est_signale():
    ctx = _cdd_de_septembre({"debut": "2025-11-03", "brut_total_avant": 0.0, "brut_total_au_debut": 1800.0},
                            debut="2025-11-03")
    _calculer_prime_precarite_cdd(ctx, 3000.0, date(2026, 9, 1), date(2026, 9, 30))
    alertes = [a for a in ctx.alertes_baremes if a.get("code") == "precarite_base_annee_precedente"]
    assert alertes and "2025" in alertes[0]["message"]


def test_le_bulletin_lit_le_cumul_seulement_au_dernier_mois_d_un_cdd():
    base = BaseEnMemoire({"employee_schedules": [_cumul(2026, 2, 3818.18), _cumul(2026, 7, 3000.0)]})
    cdd = {"id": "emp-1", "contract_type": "CDD", "hire_date": "2026-07-01", "contract_end_date": "2026-09-30"}
    assert base_precarite_du_bulletin(cdd, 2026, 9, base)["brut_total_avant"] == 3818.18
    assert base_precarite_du_bulletin(cdd, 2026, 8, base) is None
    assert base_precarite_du_bulletin({**cdd, "contract_type": "CDI"}, 2026, 9, base) is None


# --- Contrat commencé avant la reprise : le brut des années d'avant (27/12/2026) ---


def _cdd_de_decembre(*, saisi=None, avant_le_contrat=None, brut_total=21600.0, debut="2025-09-01"):
    """01/09/2025 → 11/12/2026, cumul repris de 2026 seulement ; 3 400 € de brut en décembre."""
    ctx = _cdd_de_septembre(
        {"debut": debut, "brut_total_avant": 0.0, "brut_total_au_debut": None}
        if avant_le_contrat is None
        else avant_le_contrat,
        brut_total=brut_total, debut=debut,
    )
    ctx.contrat["contrat"]["date_fin_contrat"] = "2026-12-11"
    if saisi is not None:
        ctx.contrat["specificites_paie"] = {
            **(ctx.contrat.get("specificites_paie") or {}), "brut_contrat_avant_reprise": saisi
        }
    ligne = _calculer_prime_precarite_cdd(ctx, 3400.0, date(2026, 12, 1), date(2026, 12, 31))
    codes = [a["code"] for a in ctx.alertes_baremes if str(a.get("code", "")).startswith("precarite")]
    return ligne, codes


def test_le_brut_saisi_sur_la_fiche_complete_la_base():
    ligne, codes = _cdd_de_decembre()
    assert (ligne["gain"], codes) == (2500.0, ["precarite_base_annee_precedente"])
    assert "explication" not in ligne

    ligne, codes = _cdd_de_decembre(saisi=8000.0)
    assert (ligne["gain"], codes) == (3300.0, [])
    assert "33 000,00 €" in ligne["explication"] and "8 000,00 €" in ligne["explication"]


def test_zero_saisi_dit_qu_il_n_y_a_rien_a_ajouter():
    ligne, codes = _cdd_de_decembre(saisi=0)
    assert (ligne["gain"], codes) == (2500.0, [])


@pytest.mark.parametrize("illisible", ["", "abc", -5, float("nan"), None])
def test_une_saisie_illisible_laisse_l_alerte(illisible):
    ligne, codes = _cdd_de_decembre(saisi=illisible)
    assert (ligne["gain"], codes) == (2500.0, ["precarite_base_annee_precedente"])


def test_un_contrat_suivi_depuis_son_debut_n_ajoute_rien_et_le_dit():
    suivi = {"debut": "2025-09-01", "brut_total_avant": 0.0, "brut_total_au_debut": 480.0, "compte_depuis": "2025-09-01"}
    assert _cdd_de_decembre(avant_le_contrat=suivi)[1] == []
    ligne, codes = _cdd_de_decembre(avant_le_contrat=suivi, saisi=8000.0)
    assert (ligne["gain"], codes) == (2500.0, ["precarite_brut_saisi_non_compte"])


def test_un_contrat_de_l_annee_n_ajoute_pas_la_saisie():
    ligne, codes = _cdd_de_decembre(debut="2026-03-02", saisi=1000)
    assert (ligne["gain"], codes) == (2500.0, ["precarite_brut_saisi_non_compte"])


_CDD = {"id": "emp-1", "contract_type": "CDD", "hire_date": "2026-09-07", "contract_end_date": "2027-02-28"}


@pytest.mark.parametrize(
    ("cumuls", "depuis"),
    [
        # Martine suit tout le contrat, le cumul passe le 1er janvier.
        ([(2026, 9, 2480.0), (2026, 12, 11780.0), (2027, 1, 14880.0)], "2026-09-07"),
        # Le cumul repart de zéro en janvier (repris de l'ancien logiciel).
        ([(2026, 9, 2480.0), (2026, 12, 11780.0), (2027, 1, 3100.0)], "2027-01-01"),
        # Reprise en cours d'année : l'ouverture, seule ligne, compte l'année civile.
        ([(2026, 11, 8680.0, True), (2026, 12, 11780.0), (2027, 1, 14880.0)], "2026-09-07"),
        # Martine partie de zéro en cours de contrat, sans ouverture.
        ([(2026, 11, 3100.0), (2026, 12, 6200.0), (2027, 1, 9300.0)], "2026-11-01"),
        ([(2027, 1, 3100.0)], "2027-01-01"),
        ([], "2027-01-01"),
    ],
)
def test_le_jour_ou_commence_le_compte(cumuls, depuis):
    base = BaseEnMemoire({"employee_schedules": [_cumul(*c) for c in cumuls]})
    assert base_precarite_du_bulletin(_CDD, 2027, 2, base)["compte_depuis"] == depuis


@pytest.mark.parametrize(
    ("cumuls", "depuis"),
    [
        ([(2026, 9, 2480.0), (2026, 12, 11780.0)], "2026-09-07"),
        # Décembre pas encore calculé : aperçu de janvier.
        ([(2026, 9, 2480.0), (2026, 11, 8680.0)], "2026-09-07"),
        ([], "2027-01-01"),
    ],
)
def test_fin_en_janvier_le_bulletin_part_du_cumul_de_l_annee_d_avant(cumuls, depuis):
    base = BaseEnMemoire({"employee_schedules": [_cumul(*c) for c in cumuls]})
    lu = base_precarite_du_bulletin({**_CDD, "contract_end_date": "2027-01-31"}, 2027, 1, base)
    assert lu["compte_depuis"] == depuis


def _fini_en_janvier(cumuls, debut, *, saisi=None, contrat_range=False):
    """CDD fini le 31/01/2027, 2 000 € en janvier, cumuls lus en base."""
    base = BaseEnMemoire({"employee_schedules": [_cumul(*c) for c in cumuls]})
    fiche = {**_CDD, "hire_date": debut, "contract_end_date": "2027-01-31"}
    ctx = _cdd_de_septembre(
        base_precarite_du_bulletin(fiche, 2027, 1, base, contrat_range=contrat_range),
        brut_total=cumuls[-1][2], debut=debut,
    )
    ctx.contrat["contrat"]["date_fin_contrat"] = "2027-01-31"
    if saisi is not None:
        ctx.contrat["specificites_paie"] = {"brut_contrat_avant_reprise": saisi}
    ligne = _calculer_prime_precarite_cdd(ctx, 2000.0, date(2027, 1, 1), date(2027, 1, 31))
    alertes = [a for a in ctx.alertes_baremes if str(a.get("code", "")).startswith("precarite")]
    return ligne["gain"], alertes


def test_un_cdd_commence_l_annee_de_la_reprise_ne_demande_rien():
    # 02/03/2026, repris au 30/09/2026 (14 000 € depuis mars), puis 2 000 € par mois.
    cumuls = [(2026, 9, 14000.0, True), (2026, 10, 16000.0), (2026, 11, 18000.0), (2026, 12, 20000.0)]
    assert _fini_en_janvier(cumuls, "2026-03-02") == (2200.0, [])
    gain, alertes = _fini_en_janvier(cumuls, "2026-03-02", saisi=14000.0)
    assert (gain, [a["code"] for a in alertes]) == (2200.0, ["precarite_brut_saisi_non_compte"])


def test_l_alerte_dit_jusqu_a_quand_remonter():
    cumuls = [(2026, 9, 18000.0, True), (2026, 12, 24000.0)]
    gain, alertes = _fini_en_janvier(cumuls, "2025-11-03")
    assert gain == 2600.0 and "depuis le 01/01/2026" in alertes[0]["message"]
    assert _fini_en_janvier(cumuls, "2025-11-03", saisi=4000.0) == (3000.0, [])


def test_martine_partie_de_zero_en_cours_de_contrat_demande_le_debut():
    # Contrat du 01/06/2026, premier bulletin de Martine en octobre, sans ouverture : 2 000 € par mois.
    cumuls = [(2026, 10, 2000.0), (2026, 11, 4000.0), (2026, 12, 6000.0)]
    gain, alertes = _fini_en_janvier(cumuls, "2026-06-01")
    assert gain == 800.0 and "depuis le 01/10/2026" in alertes[0]["message"]
    assert _fini_en_janvier(cumuls, "2026-06-01", saisi=8000.0) == (1600.0, [])


@pytest.mark.parametrize(
    ("cumul_d_avril", "brut_d_avril", "laisse"),
    [
        (2000.0, 2000.0, 0.0),  # Martine repart de zéro : rien à retirer
        (2000.0, 1950.0, 0.0),  # brouillon un peu différent du cumul
        (2800.0, 2000.0, 800.0),  # cumul de l'année civile, repris du cabinet
        (2000.0, None, 800.0),  # pas de bulletin à lire : comme avant
    ],
)
def test_un_petit_contrat_d_avant_n_est_retire_que_s_il_est_dans_le_cumul(cumul_d_avril, brut_d_avril, laisse):
    base = BaseEnMemoire({
        "employee_schedules": [_cumul(2026, 1, 800.0), _cumul(2026, 4, cumul_d_avril)],
        "payslips": [_bulletin(2026, 4, brut_d_avril)] if brut_d_avril else [],
    })
    assert cumul_avant_le_contrat("emp-1", date(2026, 4, 1), base)["brut_total_avant"] == laisse


def _reprise(bascule, *mois):
    return {"mois_de_bascule": bascule, "mois_repris": list(mois), "source": "essai"}


@pytest.mark.parametrize(
    ("reprise", "laisse"),
    [
        (_reprise("2026-09", 6, 7, 8, 9), 0.0),  # la reprise n'a pris que ce contrat
        (_reprise("2026-09", 1, 2, 6, 7, 8, 9), 700.0),  # elle a pris toute l'année
        (True, 700.0),  # elle ne dit pas quels mois : le cumul du cabinet, sur l'année
        (_reprise("2026-05", 1, 2, 3, 4, 5), 700.0),  # c'était celle du contrat d'avant
    ],
)
def test_une_reprise_qui_n_a_pris_que_le_contrat_n_a_rien_a_retirer(reprise, laisse):
    # Contrat de janvier à mai (700 €), puis CDD du 1er juin repris au 30/09. Le cumul de juin
    # vient d'un ancien calcul : ni 1 800 €, ni 2 500 €.
    base = BaseEnMemoire({
        "employee_schedules": [_cumul(2026, 5, 700.0), _cumul(2026, 6, 3100.0), _cumul(2026, 9, 7200.0, reprise)],
        "payslips": [_bulletin(2026, 6, 1800.0)],
    })
    assert cumul_avant_le_contrat("emp-1", date(2026, 6, 1), base)["brut_total_avant"] == laisse


def test_un_contrat_range_se_calcule_comme_la_premiere_fois():
    cumuls = [(2025, 9, 2000.0), (2025, 12, 8000.0), (2026, 1, 10000.0), (2026, 12, 32000.0)]
    for contrat_range in (False, True):
        gain, alertes = _fini_en_janvier(cumuls, "2025-09-01", saisi=8000.0, contrat_range=contrat_range)
        assert (gain, [a["code"] for a in alertes]) == (3400.0, ["precarite_brut_saisi_non_compte"])


# --- Le dossier de sortie prend la même base que le bulletin (27/12/2026) ---


def _dossier(*, debut="2025-09-01", saisi=None, cumuls=((2026, 9, 22000.0, True), (2026, 11, 27000.0)), bulletins=(10, 11)):
    base = BaseEnMemoire({
        "employee_schedules": [_cumul(*c) for c in cumuls],
        "payslips": [_bulletin(2026, m, 2500.0) for m in bulletins],
    })
    return lire_brut_total_contrat(
        "emp-1", date.fromisoformat(debut), date(2026, 12, 31), base,
        salaire_contractuel_fallback=2000.0, estimer_le_mois_de_sortie=True, brut_avant_reprise=saisi,
    )


def test_le_dossier_lit_les_cumuls_quand_des_bulletins_manquent():
    # 10 000 € en 2025 (fiche), 27 000 € au cumul de novembre, décembre estimé à 2 000 €.
    assert _dossier(saisi=10000.0) == (39000.0, [])
    # Contrat commencé l'année de la reprise : le cumul suffit.
    assert _dossier(debut="2026-01-05") == (29000.0, [])


def test_le_dossier_reste_estime_sans_les_annees_d_avant_ou_sans_le_cumul():
    total, alertes = _dossier()
    assert total == 33000.0 and len(alertes) == 13
    total, alertes = _dossier(saisi=10000.0, cumuls=((2026, 9, 22000.0, True),))
    assert total == 33000.0 and len(alertes) == 13


def test_le_dossier_garde_les_bulletins_quand_ils_sont_tous_la():
    assert _dossier(debut="2026-10-01", cumuls=((2026, 11, 99999.0),)) == (7000.0, [])


def test_le_dossier_reste_estime_si_martine_est_partie_de_zero():
    # Contrat du 01/06/2026, sans ouverture : juin à septembre ne sont nulle part.
    total, alertes = _dossier(debut="2026-06-01", cumuls=((2026, 10, 2500.0), (2026, 11, 5000.0)))
    assert total == 15000.0 and len(alertes) == 4


def test_le_dossier_ne_prend_pas_le_cumul_du_contrat_d_avant():
    # Réembauche le 16/11 : le cumul de novembre est encore celui du contrat fini le 10.
    # La reprise de l'ancien contrat reste écrite dans ses cumuls d'après.
    reprise = _reprise("2026-09", *range(1, 10))
    total, alertes = _dossier(
        debut="2026-11-16", cumuls=((2026, 10, 20000.0, reprise), (2026, 11, 24500.0, reprise)), bulletins=()
    )
    assert total == 3000.0 and alertes
