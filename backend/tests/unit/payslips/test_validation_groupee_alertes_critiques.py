"""VALID-PRETS (03/12) : un avertissement simple n'écarte plus un bulletin de
« Valider les bulletins prêts » ; une alerte critique l'écarte toujours.

Le niveau critique est celui que le moteur pose aujourd'hui :
``alertes_baremes[].critique = True`` (lu « bloquant » par la revue du mois).
La liste des bulletins le dit à l'écran (`alertes_critiques`), et le lot le
refuse même si l'écran, chargé avant, l'a cru prêt. Depuis l'écran du
bulletin, la validation reste possible (avertir, pas bloquer).
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.modules.payslips.domain.anomalies_bulletin import alertes_critiques_du_moteur
from app.modules.payslips.infrastructure.payslip_list_meta import payslip_list_meta
from app.modules.payslips.schemas.responses import PayslipInfo

CRITIQUE = {
    "code": "activite_partielle_sans_taux",
    "severity": "warning",
    "critique": True,
    "message": "Activité partielle au calendrier (14 h) non payée : le salaire de base manque sur la fiche.",
}
SIMPLE = {
    "code": "mutuelle_absente",
    "severity": "warning",
    "critique": False,
    "message": "Mutuelle absente : formule ou dispense à poser sur la fiche.",
}


# Relecture du 04/12 : une alerte de repli (``replis.alerte_de_repli``) n'a pas
# « critique », mais le bulletin peut être faux (retenue d'avance non enregistrée :
# validé en lot, l'avance serait retenue une seconde fois le mois suivant).
REPLI = {
    "code": "repli_retenues_a_recalculer",
    "message": "Retenues du bulletin mal enregistrées : à vérifier avant de le valider.",
    "repli": True,
}


def _bulletin(*alertes: dict) -> dict:
    return {"salaire_brut": 2000.0, "net_a_payer": 1500.0, "alertes_baremes": list(alertes)}


def test_seule_l_alerte_critique_est_dite_critique():
    assert alertes_critiques_du_moteur(_bulletin(SIMPLE)) == []
    messages = alertes_critiques_du_moteur(_bulletin(SIMPLE, CRITIQUE))
    assert len(messages) == 1
    assert "Activité partielle" in messages[0]


def test_un_bulletin_repris_ou_illisible_n_a_pas_d_alerte_critique():
    assert alertes_critiques_du_moteur({**_bulletin(CRITIQUE), "reprise": {"source": "dsn"}}) == []
    assert alertes_critiques_du_moteur(None) == []
    assert alertes_critiques_du_moteur({}) == []


def test_la_liste_garde_tous_les_avertissements_et_nomme_les_critiques():
    meta = payslip_list_meta(_bulletin(SIMPLE, CRITIQUE))
    assert len(meta["warnings"]) == 2
    assert meta["alertes_critiques"] == alertes_critiques_du_moteur(_bulletin(CRITIQUE))
    assert payslip_list_meta(_bulletin(SIMPLE))["alertes_critiques"] == []
    assert payslip_list_meta(None)["alertes_critiques"] == []


def test_les_alertes_critiques_survivent_au_schema_de_la_liste():
    ligne = {
        "id": "ps-1",
        "name": "bulletin.pdf",
        "month": 10,
        "year": 2026,
        "url": "https://exemple/bulletin.pdf",
        "alertes_critiques": ["Activité partielle non payée."],
        "manually_edited": False,
        "edit_count": 0,
    }
    assert PayslipInfo(**ligne).model_dump()["alertes_critiques"] == ["Activité partielle non payée."]
    sans = {k: v for k, v in ligne.items() if k != "alertes_critiques"}
    assert PayslipInfo(**sans).model_dump()["alertes_critiques"] == []


def _valider(payslip_data: dict, **options):
    from app.modules.payslips.application import comparison_service as cs
    from app.modules.payslips.application.dto import UserContext

    detail = {
        "id": "ps-1", "employee_id": "e1", "company_id": "c1", "year": 2026, "month": 10,
        "payslip_data": payslip_data,
    }
    ctx = UserContext(user_id="rh", is_platform_admin=False,
                      has_rh_access_in_company=lambda _c: True, active_company_id="c1")
    resultat = MagicMock()
    resultat.alerts = []
    with (
        patch.object(cs, "payslip_meta_reader", MagicMock()),
        patch.object(cs, "_ensure_edit_meta"),
        patch.object(cs, "get_payslip_details", return_value=detail),
        patch.object(cs, "signal_a_regenerer", return_value=None),
        patch.object(cs, "_etat_actuel_du_bulletin", return_value=None),
        patch.object(cs, "fetch_previous_validated_payslip", return_value=None),
        patch.object(cs, "fetch_employee_statut", return_value="non_cadre"),
        patch.object(cs, "fetch_recent_nets_asc_for_r10", return_value=[]),
        patch.object(cs, "_entre_en_cours_de_mois", return_value=False),
        patch.object(cs, "_contexte_mois_repris", return_value={}),
        patch.object(cs, "compute_comparison", return_value=resultat),
        patch.object(cs, "verrou_de_generation", MagicMock()),
        patch.object(cs, "mark_payslip_validated", return_value={"payslip_data": {"salarie_notifie_le": "x"}}) as marquer,
        patch.object(cs, "jour_de_la_societe", return_value=None),
        patch.object(cs, "remis_le", return_value=None),
    ):
        cs.validate_payslip_for_user("ps-1", ctx, **options)
    return marquer


def test_le_lot_refuse_un_bulletin_en_alerte_critique_avec_sa_raison():
    from app.modules.payslips.application.comparison_service import (
        REFUS_ALERTE_CRITIQUE,
    )
    from app.modules.payslips.application.dto import PayslipBadRequestError

    with pytest.raises(PayslipBadRequestError) as exc:
        _valider(_bulletin(SIMPLE, CRITIQUE), ecarter_alertes_critiques=True)
    assert REFUS_ALERTE_CRITIQUE in str(exc.value)
    assert "Activité partielle" in str(exc.value)
    assert "Mutuelle absente" not in str(exc.value)


def test_le_lot_valide_un_bulletin_qui_n_a_qu_un_avertissement():
    marquer = _valider(_bulletin(SIMPLE), ecarter_alertes_critiques=True)
    marquer.assert_called_once()


def test_depuis_l_ecran_du_bulletin_l_alerte_critique_avertit_sans_bloquer():
    marquer = _valider(_bulletin(CRITIQUE))
    marquer.assert_called_once()


def test_la_route_du_lot_demande_d_ecarter_les_alertes_critiques():
    from types import SimpleNamespace

    from app.modules.payslips.api import router as module
    from app.modules.payslips.schemas import ValidationGroupeeRequest

    utilisateur = SimpleNamespace(id="u-1", email="rh@exemple.fr", active_company_id="c-1")
    with patch.object(module, "_to_user_context", return_value=SimpleNamespace()), patch.object(
        module, "_require_payslip_scope", return_value={"company_id": "c-1", "employee_id": "e-a"}
    ), patch.object(module, "validate_payslip_for_user") as validation, patch.object(
        module, "log_audit_event"
    ), patch.object(module, "trigger_webhook_event"):
        module.validate_payslips_batch_route(
            ValidationGroupeeRequest(payslip_ids=["a"]), SimpleNamespace(client=None), utilisateur
        )
    assert validation.call_args.kwargs == {"ecarter_alertes_critiques": True}


def test_le_mi_temps_therapeutique_n_est_dit_qu_une_fois():
    """TPT-a interdit déjà la validation (un par un comme en lot) : le lot ne
    répète pas son message derrière « Alerte critique, à voir… »."""
    from app.modules.payslips.application.comparison_service import (
        REFUS_ALERTE_CRITIQUE,
    )
    from app.modules.payslips.application.dto import PayslipBadRequestError
    from app.modules.schedules.domain.conflits_arret import (
        CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE,
    )

    message = "Mi-temps thérapeutique du 1er au 30 octobre : heures travaillées pas encore payées par Martine. Bulletin à ne pas valider."
    tpt = {"code": CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE, "severity": "warning", "critique": True, "message": message}

    for options in ({"ecarter_alertes_critiques": True}, {}):
        with pytest.raises(PayslipBadRequestError) as exc:
            _valider(_bulletin(tpt), **options)
        assert str(exc.value) == message

    # Une autre alerte critique garde sa raison du lot.
    with pytest.raises(PayslipBadRequestError) as exc:
        _valider(_bulletin(tpt, CRITIQUE), ecarter_alertes_critiques=True)
    texte = str(exc.value)
    assert texte.count("Mi-temps thérapeutique") == 1
    assert f"{REFUS_ALERTE_CRITIQUE} {CRITIQUE['message']}" in texte


def test_une_alerte_de_repli_compte_comme_critique():
    from app.modules.payroll.engine.replis import CODE_REPLI_PRETS, alerte_de_repli

    assert alertes_critiques_du_moteur(_bulletin(SIMPLE, REPLI)) == [REPLI["message"]]
    prets = alerte_de_repli(CODE_REPLI_PRETS)
    assert alertes_critiques_du_moteur(_bulletin(prets)) == [prets["message"]]
    assert payslip_list_meta(_bulletin(REPLI))["alertes_critiques"] == [REPLI["message"]]


def test_le_lot_refuse_un_bulletin_en_repli_avec_sa_raison():
    from app.modules.payslips.application.comparison_service import (
        REFUS_ALERTE_CRITIQUE,
    )
    from app.modules.payslips.application.dto import PayslipBadRequestError

    with pytest.raises(PayslipBadRequestError) as exc:
        _valider(_bulletin(REPLI), ecarter_alertes_critiques=True)
    assert REFUS_ALERTE_CRITIQUE in str(exc.value)
    assert "Retenues du bulletin mal enregistrées" in str(exc.value)
