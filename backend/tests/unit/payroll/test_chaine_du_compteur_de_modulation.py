"""Un bulletin suit le compteur de modulation des mois d'avant (27/12/2026).

Essai réel du 27/12 dans une société de test : octobre corrigé après coup (8 h de
plus au compteur, aucun net changé), puis novembre refait. Décembre, qui paie tout
le compteur, restait « à jour » avec 3 h de moins que dû : l'empreinte suit le
planning, la fiche et les cumuls, jamais le solde du compteur. Le bulletin garde le
solde d'avant de son calcul : il se compare à celui d'aujourd'hui.
"""

from __future__ import annotations

from dataclasses import replace
from unittest.mock import patch

import pytest

from app.modules.modulation.domain.compteur_reporte import (
    solde_avant_la_paie_du_mois,
    variation_posee_par_la_paie_du_mois,
)
from app.modules.payroll.application import empreinte_entrees_service as service
from app.modules.payroll.application.empreinte_entrees_service import (
    VerdictBacASable,
    annoter_a_recalculer,
    poser_empreinte_complementaire_depuis_lectures,
)
from app.modules.payroll.domain.empreinte_entrees import (
    ecart_au_centime,
    empreinte_complementaire_stockee,
    solde_avant_du_bulletin,
)
from tests.unit.payroll.test_valides_au_bac_a_sable import (  # noqa: F401 — fixtures
    COMPLEMENTS,
    _kwargs,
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


def _bulletin(solde_avant=16.0, status="brouillon", *, solde_apres=19.0, verifie=None):
    return {
        **_mai(status=status),
        "compteur_solde_avant": solde_avant,
        "compteur_solde_apres": solde_apres,
        "compteur_solde_verifie": verifie,
    }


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
    # Le solde vérifié est gardé à part : un redémarrage ne revérifie pas tout.
    assert poser.call_args.args[1]["compteur_solde_verifie"] == 24.0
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


# --- Relecture du 27/12 : les trous de la première correction -------------------


def _donnees(avant, apres, *, brut=2200.0, net=1700.0):
    return {
        "salaire_brut": brut,
        "net_a_payer": net,
        "modulation_account": {"compteur_reporte": {"solde_avant": avant, "solde_apres": apres}},
    }


def test_un_valide_au_mouvement_faux_n_est_pas_identique():
    """Décembre validé avait effacé un manque de 5 h (+5 au compteur) ; octobre
    refait, le manque n'est plus que de 3 h : aucun euro ne change, mais les 5 h
    posées feraient partir janvier de +2 h."""
    ecart = ecart_au_centime(_donnees(-5.0, 0.0), _donnees(-3.0, 0.0))
    assert ecart is not None
    assert "compteur de modulation" in ecart
    assert "+5,00 h" in ecart and "+3,00 h" in ecart


def test_meme_mouvement_meme_bulletin():
    """Parti d'un autre solde, le mois pose les mêmes heures : rien à refaire."""
    assert ecart_au_centime(_donnees(2.0, 5.0), _donnees(8.0, 11.0)) is None
    assert ecart_au_centime(_donnees(2.0, 5.0), {"salaire_brut": 2200.0, "net_a_payer": 1700.0}) is None


def test_un_solde_deja_verifie_ne_se_reverifie_pas(arriere_plan):
    autres = [MOUVEMENTS[0], _mvt(2026, 4, 10.0), MOUVEMENTS[2]]
    ligne, _ = _lire_avec(autres, _bulletin(status="valide", verifie=24.0))
    assert ligne["a_recalculer"] is False
    assert ligne["a_verifier"] is False
    assert "compteur_solde_verifie" not in ligne and "compteur_solde_apres" not in ligne
    # Le compteur revient au solde du calcul : les autres entrées ont pu être
    # vérifiées avec 24 h, une vérification le dit.
    ligne, _ = _lire_avec(MOUVEMENTS, _bulletin(status="valide", verifie=24.0))
    assert ligne["a_verifier"] is True


@pytest.mark.parametrize("status", ["brouillon", "valide"])
def test_un_bulletin_dont_le_mouvement_a_disparu_est_a_recalculer(arriere_plan, status):
    """Un recalcul tombé en route a défait les heures du mois sans les remettre :
    le bulletin dit + 3 h, le compteur ne les a plus. Les euros sont justes : le
    bac à sable dirait « identique », il n'est pas consulté."""
    ligne, _ = _lire_avec(MOUVEMENTS[:2], _bulletin(status=status))
    assert ligne["a_recalculer"] is True
    assert ligne["a_verifier"] is False
    assert "compteur de modulation" in ligne["raison_a_recalculer"]


def test_un_mois_sans_variation_n_attend_aucun_mouvement(arriere_plan):
    ligne, _ = _lire_avec(MOUVEMENTS[:2], _bulletin(solde_apres=16.0))
    assert ligne["a_recalculer"] is False


def test_un_ajustement_a_la_main_du_mois_n_est_pas_le_mouvement_de_la_paie():
    mouvements = [*MOUVEMENTS, _mvt(2026, 5, -1.0, type_="adjustment", source="manual_rh")]
    assert variation_posee_par_la_paie_du_mois(mouvements, 2026, 5) == 3.0
    assert variation_posee_par_la_paie_du_mois(mouvements, 2026, 6) == 0.0


# --- Les réglages du compteur ------------------------------------------------------


REGLAGES = {
    "id": "x",
    "updated_at": "2026-11-08",
    "hour_account_enabled": True,
    "hs_routing_policy": "account_all",
    "account_credit_source": "surplus_over_modulated",
    "max_account_balance_hours": 14.0,
    "reference_period_months": 12,
    "cycle_start_week_iso": None,
}


def _partie(regle=None, **reglages):
    return service.reglages_du_compteur({**REGLAGES, **reglages}, regle)


def test_un_reglage_du_compteur_change():
    base = _partie()
    assert _partie(updated_at="2026-12-27", weekly_low_hours=30) == base
    assert _partie(max_account_balance_hours=20.0) != base
    assert _partie(hs_routing_policy="pay_all") != base
    assert _partie(reference_period_months=6) != base
    assert _partie(regle="pay_all") != base


def test_sans_compteur_les_autres_reglages_ne_comptent_pas():
    eteint = _partie(hour_account_enabled=False)
    assert eteint == service.reglages_du_compteur(None, None)
    assert _partie(regle="pay_all", hour_account_enabled=False, max_account_balance_hours=2) == eteint


def test_un_reglage_change_perime_le_brouillon_pas_le_valide(arriere_plan):
    avant = replace(COMPLEMENTS, reglages_compteur=REGLAGES)
    apres = replace(COMPLEMENTS, reglages_compteur={**REGLAGES, "max_account_balance_hours": 20.0})
    with patch(f"{SERVICE}.lire_complements", return_value=avant):
        pose = poser_empreinte_complementaire_depuis_lectures({}, **_kwargs())
    for status, attendu in (("brouillon", True), ("valide", False)):
        bulletin = {**_mai(status=status), "empreinte_complementaire": empreinte_complementaire_stockee(pose)}
        for complements, a_recalculer in ((avant, False), (apres, attendu)):
            with patch(f"{SERVICE}.lire_lectures_salarie", return_value=_lectures(complements=complements)):
                ligne = annoter_a_recalculer("e1", [bulletin])[0]
            assert ligne["a_recalculer"] is a_recalculer, (status, complements)


def test_un_bulletin_d_avant_la_partie_ne_bascule_pas(arriere_plan):
    """Le déploiement ne remet aucun bulletin en cause."""
    sans = _mai(status="brouillon")
    sans["empreinte_complementaire"] = {
        k: v for k, v in sans["empreinte_complementaire"].items() if k != "reglages_compteur"
    }
    apres = _lectures(complements=replace(COMPLEMENTS, reglages_compteur=REGLAGES))
    with patch(f"{SERVICE}.lire_lectures_salarie", return_value=apres):
        assert annoter_a_recalculer("e1", [sans])[0]["a_recalculer"] is False
