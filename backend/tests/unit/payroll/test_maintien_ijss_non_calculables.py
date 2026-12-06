"""Maintien versé sans IJSS déduites, faute de pouvoir les estimer : alerte critique.

Cartol, octobre 2026 (J.N.B.) : arrêt maladie en subrogation, aucun salaire
sur les trois mois de référence (arrêts antérieurs). Le salaire journalier de
base est à 0, les IJSS ne sont pas calculables, et le maintien garanti est
versé en entier (2 149,79 € brut), sans rien déduire.

La loi et la convention ne font verser par l'employeur que le complément des
IJSS : CCN de la métallurgie (IDCC 3248), art. 91.1.3, « sous déduction du
montant des indemnités journalières de la sécurité sociale », réputées
« servies intégralement » quand elles sont réduites ; service-public F3053,
« il faut déduire les IJ versées par votre organisme de Sécurité sociale ».

Le montant à déduire est celui de la CPAM (droits, salaire de référence) :
Martine ne peut pas le deviner. L'argent ne change pas ; l'alerte devient
critique (« bloquant » à la revue, hors de la validation groupée), et dit quoi
faire : saisir le relevé de la CPAM au suivi des IJSS. Un montant validé au
suivi (même 0 €) est la réponse de la caisse : plus d'alerte.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.modules.payroll.engine.maintien_salaire_service import (
    CODE_IJSS_NON_CALCULABLES,
    calculer_maintien,
)
from app.modules.payslips.domain.anomalies_bulletin import alertes_critiques_du_moteur

from .test_maintien_sans_subrogation import JUIN, _arret, _legal

pytestmark = pytest.mark.unit

SANS_SALAIRE_DE_REFERENCE = {"salaires_bruts_reference": [0.0, 0.0, 0.0]}


def _ctx():
    return SimpleNamespace(
        salaire_base_mensuel=2500.0,
        baremes={"pss": {"annuel": 48000.0}},
        contrat={"contrat": {"date_entree": "2021-01-15"}},
        alertes_baremes=[],
    )


def _calcul(ctx, **arret):
    return calculer_maintien(_arret(**arret), ctx, _legal(), *JUIN)


def _critiques(ctx):
    return [a for a in ctx.alertes_baremes if a.get("code") == CODE_IJSS_NON_CALCULABLES]


def test_maintien_sans_ijss_calculables_garde_l_argent_et_leve_une_alerte_critique():
    ctx = _ctx()
    r = _calcul(ctx, subrogation_active=True, **SANS_SALAIRE_DE_REFERENCE)

    assert r["ijss"]["ijss_theorique"] == 0.0
    assert r["ijss"]["nb_jours_indemnises"] > 0
    # L'argent ne change pas : le garanti, sans déduction.
    assert r["maintien"]["maintien_verse"] == r["maintien"]["maintien_cible"] > 0
    [alerte] = _critiques(ctx)
    assert alerte["critique"] is True
    assert "suivi des IJSS" in alerte["message"]
    verse = f"{r['maintien']['maintien_verse']:,.2f}".replace(",", " ").replace(".", ",")
    assert f"{verse} €" in alerte["message"]


def test_l_alerte_critique_ecarte_le_bulletin_de_la_validation_groupee():
    ctx = _ctx()
    _calcul(ctx, subrogation_active=True, **SANS_SALAIRE_DE_REFERENCE)

    messages = alertes_critiques_du_moteur(
        {"alertes_baremes": ctx.alertes_baremes, "calcul_du_brut": [{"libelle": "Salaire de base"}]}
    )

    assert [m for m in messages if "IJSS" in m]


@pytest.mark.parametrize("releve", [0.0, 312.5])
def test_un_montant_valide_au_suivi_des_ijss_eteint_l_alerte(releve):
    ctx = _ctx()
    _calcul(ctx, subrogation_active=True, ijss_brut_override=releve, **SANS_SALAIRE_DE_REFERENCE)

    assert _critiques(ctx) == []


def test_des_ijss_estimees_ne_levent_rien():
    ctx = _ctx()
    r = _calcul(ctx, subrogation_active=True)

    assert r["ijss"]["ijss_theorique"] > 0
    assert _critiques(ctx) == []


def test_un_arret_dans_la_carence_ne_leve_rien():
    ctx = _ctx()
    _calcul(
        ctx, subrogation_active=True, date_debut="2025-06-10", date_fin="2025-06-12",
        **SANS_SALAIRE_DE_REFERENCE,
    )

    assert _critiques(ctx) == []


def test_sans_subrogation_ni_deduction_rien_n_est_a_deduire():
    ctx = _ctx()
    _calcul(ctx, subrogation_active=False, **SANS_SALAIRE_DE_REFERENCE)

    assert _critiques(ctx) == []


def test_sans_subrogation_avec_deduction_l_alerte_critique_se_leve_aussi():
    ctx = _ctx()
    r = calculer_maintien(
        _arret(subrogation_active=False, **SANS_SALAIRE_DE_REFERENCE),
        ctx,
        _legal(deduire_ijss_sans_subrogation=True),
        *JUIN,
    )

    assert r["maintien"]["maintien_verse"] == r["maintien"]["maintien_cible"] > 0
    assert len(_critiques(ctx)) == 1


def test_une_alerte_par_bulletin():
    ctx = _ctx()
    _calcul(ctx, subrogation_active=True, **SANS_SALAIRE_DE_REFERENCE)
    _calcul(ctx, subrogation_active=True, **SANS_SALAIRE_DE_REFERENCE)

    assert len(_critiques(ctx)) == 1


# --- Deux arrêts dans le mois (relecture du 05/12) ---------------------------
#
# Un arrêt puis sa prolongation, le même mois : chacun se calcule seul. Pour
# répartir un relevé validé, Martine recalcule d'abord chaque arrêt sans lui ;
# ce calcul d'estimation levait l'alerte, que le relevé n'éteignait plus. Sans
# relevé, l'alerte ne disait que le maintien du premier arrêt.

DEUX_ARRETS = {
    "date_debut": "2025-06-02",
    "date_fin": "2025-06-30",
    "arrets_du_mois": [
        {"date_debut": "2025-06-02", "date_fin": "2025-06-12"},
        {"date_debut": "2025-06-13", "date_fin": "2025-06-30"},
    ],
}


@pytest.mark.parametrize("releve", [0.0, 312.5])
def test_deux_arrets_un_releve_valide_eteint_l_alerte(releve):
    ctx = _ctx()
    _calcul(
        ctx, subrogation_active=True, ijss_brut_override=releve,
        **SANS_SALAIRE_DE_REFERENCE, **DEUX_ARRETS,
    )

    assert _critiques(ctx) == []


def test_deux_arrets_sans_releve_l_alerte_dit_le_maintien_des_deux():
    ctx = _ctx()
    r = _calcul(ctx, subrogation_active=True, **SANS_SALAIRE_DE_REFERENCE, **DEUX_ARRETS)

    [alerte] = _critiques(ctx)
    total = f"{r['maintien']['maintien_verse']:,.2f}".replace(",", " ").replace(".", ",")
    assert r["maintien"]["maintien_verse"] > 0
    assert f"({total} €)" in alerte["message"]


def test_l_alerte_dit_la_vraie_cause_plafond_de_la_securite_sociale_absent():
    ctx = _ctx()
    ctx.baremes = {}  # ni plafond de la Sécurité sociale, ni Smic
    r = _calcul(ctx, subrogation_active=True)

    assert r["ijss"]["salaire_journalier_base"] > 0
    assert r["ijss"]["ijss_theorique"] == 0.0
    [alerte] = _critiques(ctx)
    assert "plafond de la Sécurité sociale" in alerte["message"]
    assert "trois mois" not in alerte["message"]


def test_sans_salaire_de_reference_l_alerte_le_dit():
    ctx = _ctx()
    _calcul(ctx, subrogation_active=True, **SANS_SALAIRE_DE_REFERENCE)

    [alerte] = _critiques(ctx)
    assert "trois mois avant l'arrêt" in alerte["message"]
