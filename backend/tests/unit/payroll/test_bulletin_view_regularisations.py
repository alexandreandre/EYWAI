"""Une régularisation saisie à la main s'imprime sans son motif.

Retour de l'expert-comptable du 16/12/2026 : le motif est une note de la
gestionnaire, pas une information du salarié. Il reste dans Martine.
"""

from __future__ import annotations

import pytest

from app.modules.payroll.documents import bulletin_view
from app.modules.payroll.engine.corrections_manuelles import RegularisationCotisation

pytestmark = pytest.mark.unit


def test_le_pdf_n_imprime_pas_le_motif_de_la_regularisation():
    ligne = RegularisationCotisation(
        coti_id="mutuelle",
        libelle="Mutuelle",
        motif="Tarif 2026",
        montant_patronal=8.3,
        saisie_id="s1",
    ).ligne_de_cotisation()
    bulletin = {"cotisations_officielles": [{"code": "sante", "libelle": "Santé", "lignes": [ligne]}]}
    lignes = bulletin_view.construire_lignes(bulletin)
    libelles = [l["libelle"] for l in lignes]
    assert not any("Tarif 2026" in l for l in libelles)
    assert not [l for l in lignes if l["type"] == "note"]
