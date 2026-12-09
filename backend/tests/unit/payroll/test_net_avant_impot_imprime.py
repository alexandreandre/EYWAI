"""Le « Net à payer avant impôt » imprimé retire les acomptes, saisies et prêts (Elsa, 08/12).

Serge B. (LEWIS, octobre 2026) : net social 1 591,50 €, acompte 200 €, saisie
sur salaire 250 €, impôt nul : net payé 1 141,50 €. La ligne « avant impôt »
imprimait 1 591,50 € ; Quadra imprime le montant après acomptes.
"""

from __future__ import annotations

import pytest

from app.modules.payroll.documents.bulletin_view import construire_pied
from app.modules.payroll.documents.detail_du_bulletin import _net
from app.modules.payroll.domain.net_avant_impot_imprime import net_avant_impot_imprime

pytestmark = pytest.mark.unit


def _bulletin(net_paye: float, avant_impot: float, impot: float, retenu: float = 0.0, **autres) -> dict:
    return {
        "net_a_payer": net_paye,
        "remboursements_avances": {"total_rembourse": retenu},
        "synthese_net": {
            "net_social_avant_impot": avant_impot,
            "montant_net_social": avant_impot,
            "impot_prelevement_a_la_source": {"base": 1691.86, "taux": 0.0, "montant": impot},
        },
        **autres,
    }


def test_acompte_et_saisie_retires_avant_impot():
    bulletin = _bulletin(1141.50, 1591.50, 0.0, retenu=450.0)
    assert net_avant_impot_imprime(bulletin) == 1141.50
    assert construire_pied(bulletin)["net_avant_impot"] == 1141.50
    assert construire_pied(bulletin)["montant_net_social"] == 1591.50
    detail = {l["libelle"]: l["montant"] for l in _net(bulletin)["lignes"]}
    assert detail["Net à payer avant impôt sur le revenu"] == 1141.50
    # La synthèse (DSN, attestations) ne bouge pas.
    assert bulletin["synthese_net"]["net_social_avant_impot"] == 1591.50


def test_avec_impot_le_bulletin_s_additionne():
    """Jean-René V. : 2 490,41 − 1 000 − 250 = 1 240,41 avant impôt, 109,36 d'impôt, 1 131,05 payés."""
    assert net_avant_impot_imprime(_bulletin(1131.05, 2490.41, 109.36, retenu=1250.0)) == 1240.41


def test_sans_retenue_rien_ne_change():
    assert net_avant_impot_imprime(_bulletin(2381.05, 2490.41, 109.36)) == 2490.41


def test_un_bulletin_repris_garde_le_montant_de_l_ancien_logiciel():
    assert net_avant_impot_imprime(_bulletin(1205.20, 1615.41, 0.0, retenu=410.21, reprise={"source": "quadra"})) == 1615.41
