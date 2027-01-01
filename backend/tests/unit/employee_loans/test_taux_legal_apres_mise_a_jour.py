"""Le taux d'intérêt légal après sa mise à jour (relecture du 01/01/2027).

La lecture prenait toutes les versions du barème : la pose du taux de 2027, qui
garde celui de 2026 désactivé, aurait refusé le bulletin des salariés qui ont un
prêt, et mis une alerte sur ceux des autres.
"""

from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.modules.employee_loans.application import enrichment
from app.modules.employee_loans.infrastructure import payroll_queries

pytestmark = pytest.mark.unit

V1 = {"config_key": "taux_interet_legal", "is_active": False, "company_id": None,
      "config_data": {"semestre": "2026-S2", "taux_annuel": 0.0275}}
V2 = {"config_key": "taux_interet_legal", "is_active": True, "company_id": None,
      "config_data": {"semestre": "2027-S1", "taux_annuel": 0.0333}}
FIGE = {"config_key": "baremes_figes_2026", "is_active": True, "company_id": None,
        "config_data": {"taux_interet_legal": {"semestre": "2026-S2", "taux_annuel": 0.0275}}}


class _Base:
    """Comme PostgREST : `maybe_single` refuse plusieurs lignes."""

    def __init__(self, lignes):
        self.lignes = lignes

    def table(self, _nom):
        return _Base(self.lignes)

    def select(self, _colonnes):
        return self

    def eq(self, colonne, valeur):
        return _Base([x for x in self.lignes if x[colonne] == valeur])

    def is_(self, colonne, _nul):
        return _Base([x for x in self.lignes if x[colonne] is None])

    def maybe_single(self):
        return self

    def execute(self):
        if len(self.lignes) > 1:
            raise RuntimeError("406 : plusieurs lignes")
        return SimpleNamespace(data=self.lignes[0]) if self.lignes else None


def _taux(lignes, annee=None):
    with patch.object(payroll_queries, "supabase", _Base(lignes)):
        return payroll_queries.get_legal_interest_rate(annee)


def test_la_version_active_seule():
    assert _taux([V1, V2, FIGE]) == Decimal("0.0333")
    assert _taux([V1, V2, FIGE], 2027) == Decimal("0.0333")


def test_un_mois_de_2026_refait_garde_le_taux_de_2026():
    assert _taux([V1, V2, FIGE], 2026) == Decimal("0.0275")


def test_le_taux_fige_sert_meme_si_le_semestre_actif_n_a_pas_ete_mis_a_jour():
    """La mise à jour automatique ne change que le taux, pas le semestre."""
    v2 = {**V2, "config_data": {**V2["config_data"], "semestre": "2026-S2"}}
    assert _taux([V1, v2, FIGE], 2026) == Decimal("0.0275")
    assert _taux([V1, v2, FIGE], 2027) == Decimal("0.0333")


def test_sans_bareme_fige_le_taux_actif():
    assert _taux([V1, V2], 2026) == Decimal("0.0333")


def test_sans_echeance_le_taux_n_est_pas_lu():
    with (
        patch.object(enrichment, "process_suspended_loan_installments", return_value=0),
        patch.object(enrichment, "get_unsettled_installments_for_payroll", return_value=[]),
        patch.object(enrichment, "get_legal_interest_rate", side_effect=AssertionError("lu pour rien")),
    ):
        resultat = enrichment.enrich_payslip_loans({"net_a_payer": 1500.0}, "e1", 2027, 1)
    assert resultat["net_a_payer"] == 1500.0
