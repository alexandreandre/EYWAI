"""Un bulletin suit le compteur de modulation des mois d'avant (27/12/2026).

Essai réel du 27/12 dans une société de test : octobre corrigé après coup (8 h de
plus au compteur, aucun net changé), puis novembre refait. Décembre, qui paie tout
le compteur, restait « à jour » avec 3 h de moins que dû : l'empreinte suit le
planning, la fiche et les cumuls, jamais le solde du compteur. Le bulletin garde le
solde d'avant de son calcul : il se compare à celui d'aujourd'hui.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

from app.modules.modulation.domain.compteur_reporte import solde_avant_la_paie_du_mois
from app.modules.payroll.application import empreinte_entrees_service as service
from app.modules.payroll.application.empreinte_entrees_service import (
    VerdictBacASable,
    annoter_a_recalculer,
)
from app.modules.payroll.domain.empreinte_entrees import solde_avant_du_bulletin
from tests.unit.payroll.test_valides_au_bac_a_sable import (  # noqa: F401 — fixtures
    _lectures,
    _mai,
    _verdicts_oublies,
    arriere_plan,
)

pytestmark = pytest.mark.unit

SERVICE = "app.modules.payroll.application.empreinte_entrees_service"


def _mvt(annee, mois, heures, *, type_="credit_hs", source="payroll_auto"):
    return {"year": annee, "month": mois, "movement_type": type_, "hours": heures, "status": "validated", "source": source}


#: Reprise de 14 h fin mars, + 2 h posées par la paie d'avril, + 3 h par celle de mai.
MOUVEMENTS = [
    _mvt(2026, 3, 14.0, type_="opening_balance", source="manual_rh"),
    _mvt(2026, 4, 2.0),
    _mvt(2026, 5, 3.0),
]


def _bulletin(solde_avant=16.0, status="brouillon"):
    return {**_mai(status=status), "compteur_solde_avant": solde_avant}


def _lire_avec(mouvements, ligne):
    """La ligne de la liste, le compteur du salarié lu tel que donné."""
    lecture = {"side_effect": mouvements} if isinstance(mouvements, Exception) else {"return_value": mouvements}
    with (
        patch(f"{SERVICE}.lire_lectures_salarie", return_value=_lectures()),
        patch(f"{SERVICE}.lire_mouvements_du_compteur", **lecture) as lire,
    ):
        return annoter_a_recalculer("e1", [dict(ligne)])[0], lire


def test_le_solde_d_avant_ne_compte_pas_la_paie_du_mois():
    assert solde_avant_la_paie_du_mois(MOUVEMENTS, 2026, 5) == 16.0
    assert solde_avant_la_paie_du_mois(MOUVEMENTS, 2026, 6) == 19.0


def test_le_solde_garde_par_le_bulletin():
    assert solde_avant_du_bulletin({"modulation_account": {"compteur_reporte": {"solde_avant": -3.0}}}) == -3.0
    assert solde_avant_du_bulletin({"modulation_account": {"compteur_reporte": {"solde_avant": 0}}}) == 0.0
    assert solde_avant_du_bulletin({"modulation_account": {"regle": "pay_all"}}) is None
    assert solde_avant_du_bulletin({}) is None
    assert solde_avant_du_bulletin(None) is None


def test_compteur_inchange_le_bulletin_reste_a_jour(arriere_plan):
    ligne, _ = _lire_avec(MOUVEMENTS, _bulletin())
    assert ligne["a_recalculer"] is False
    assert "compteur_solde_avant" not in ligne


def test_avril_refait_avec_un_autre_credit_perime_mai(arriere_plan):
    autres = [MOUVEMENTS[0], _mvt(2026, 4, 10.0), MOUVEMENTS[2]]
    ligne, _ = _lire_avec(autres, _bulletin())
    assert ligne["a_recalculer"] is True
    assert ligne["a_verifier"] is False
    assert ligne["raison_a_recalculer"] == (
        "Le compteur de modulation a changé depuis le calcul : recalculez avant de valider."
    )


def test_un_ajustement_a_la_main_perime_aussi(arriere_plan):
    autres = [*MOUVEMENTS, _mvt(2026, 4, -1.0, type_="adjustment", source="manual_rh")]
    ligne, _ = _lire_avec(autres, _bulletin())
    assert ligne["a_recalculer"] is True


def test_un_bulletin_sans_compteur_ne_lit_rien_de_plus(arriere_plan):
    ligne, lire = _lire_avec(MOUVEMENTS, _mai(status="brouillon"))
    assert ligne["a_recalculer"] is False
    lire.assert_not_called()


def test_compteur_illisible_rien_n_est_dit(arriere_plan):
    ligne, _ = _lire_avec(RuntimeError("coupure"), _bulletin())
    assert ligne["a_recalculer"] is False


def test_un_valide_est_d_abord_verifie_au_bac_a_sable(arriere_plan):
    """Un validé dont les montants ne bougent pas n'est pas remis en cause."""
    autres = [MOUVEMENTS[0], _mvt(2026, 4, 10.0), MOUVEMENTS[2]]
    ligne, _ = _lire_avec(autres, _bulletin(status="valide"))
    assert ligne["a_verifier"] is True
    with patch(f"{SERVICE}.verifier_valide_au_bac_a_sable", return_value=VerdictBacASable(identique=True)), patch(
        f"{SERVICE}.poser_empreintes_verifiees"
    ) as poser:
        arriere_plan.jouer()
    poser.assert_not_called()
    ligne, _ = _lire_avec(autres, _bulletin(status="valide"))
    assert ligne["a_recalculer"] is False
    # Le compteur bouge encore : l'ancien verdict ne vaut plus.
    encore = [MOUVEMENTS[0], _mvt(2026, 4, 12.0), MOUVEMENTS[2]]
    ligne, _ = _lire_avec(encore, _bulletin(status="valide"))
    assert ligne["a_verifier"] is True


def test_l_ecran_du_bulletin_le_dit_aussi(arriere_plan):
    autres = [MOUVEMENTS[0], _mvt(2026, 4, 10.0), MOUVEMENTS[2]]
    with (
        patch(f"{SERVICE}.lire_empreintes_des_bulletins", return_value=[_bulletin()]),
        patch(f"{SERVICE}.lire_lectures_salarie", return_value=_lectures()),
        patch(f"{SERVICE}.lire_mouvements_du_compteur", return_value=autres),
    ):
        etat = service.etat_dans_la_chaine("e1", 2026, 5)
    assert etat.a_recalculer is True
    assert etat.parties_changees == ("compteur_modulation",)
