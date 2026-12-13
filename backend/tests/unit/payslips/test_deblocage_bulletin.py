"""« Débloquer le bulletin » (11/12/2026) : un bulletin validé, remis ou non, repasse en brouillon."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date
from unittest.mock import MagicMock, patch

import pytest

from app.modules.payslips.application import commands as cmds
from app.modules.payslips.application import deblocage as d
from app.modules.payslips.application.dto import (
    PayslipBadRequestError,
    PayslipForbiddenError,
    UserContext,
)
from app.modules.payslips.application.period_edit_lock import (
    assert_payslip_manual_edit_allowed,
    enrich_payslip_detail_with_edit_lock,
)

pytestmark = pytest.mark.unit

VALIDE = {
    "id": "p-11",
    "company_id": "co-1",
    "employee_id": "emp-1",
    "year": 2026,
    "month": 11,
    "status": "valide",
    "validated_at": "2026-12-09T16:09:00+00:00",
    "payslip_data": {"net_a_payer": 1500, "salarie_notifie_le": "2026-12-09T17:09:00"},
    "url": "https://signe",
    "edit_history": [],
    "pdf_storage_path": "co-1/emp-1/11.pdf",
}


def _rh(acces: bool = True) -> UserContext:
    return UserContext(
        user_id="rh-1",
        is_platform_admin=False,
        has_rh_access_in_company=lambda _c: acces,
        active_company_id="co-1",
        resolved_employee_id=None,
        first_name="Camille",
        last_name="RH",
    )


def _debloquer(bulletin, *, ctx=None, motif=None, origine="calcule", aujourd_hui=date(2026, 12, 13)):
    """Joue le déblocage sur une fausse base ; rend les écritures faites, dans l'ordre."""
    ecritures: list[tuple[str, dict]] = []
    base = MagicMock()
    table = base.table.return_value
    for lecture in ("select", "eq", "maybe_single"):
        getattr(table, lecture).return_value = table
    table.execute.return_value = MagicMock(data=dict(bulletin))
    table.update.side_effect = lambda valeurs: ecritures.append(("update", valeurs)) or table
    verrous: list[tuple] = []

    def verrou(*cle, **_):
        verrous.append(cle)
        return nullcontext()

    with (
        patch.object(d, "supabase", base),
        patch.object(d.payslip_meta_reader, "get_payslip_meta", return_value=dict(bulletin)),
        patch.object(
            cmds, "_fetch_payslip_status", return_value={"id": "p-11", "origine": origine}
        ),
        patch.object(d, "verrou_de_generation", side_effect=verrou),
        patch.object(d, "jour_de_la_societe", return_value=9),
        patch.object(d, "aujourd_hui_local", return_value=aujourd_hui),
        patch.object(
            d,
            "archiver_version",
            side_effect=lambda existant, **k: ecritures.append(("archive", {"de": existant, **k})),
        ),
    ):
        d.debloquer_bulletin_for_user("p-11", ctx or _rh(), motif=motif)
    return ecritures, verrous


def test_la_version_validee_est_archivee_puis_le_bulletin_repasse_en_brouillon():
    ecritures, verrous = _debloquer(VALIDE, motif="  prime   d'ancienneté ")

    assert [nom for nom, _ in ecritures] == ["archive", "update"]
    archive = ecritures[0][1]
    assert archive["de"]["payslip_data"] == VALIDE["payslip_data"]
    assert archive["de"]["pdf_storage_path"] == "co-1/emp-1/11.pdf"
    assert archive["action"] == "deblocage"
    assert archive["edited_by"] == "rh-1"
    assert archive["edited_by_name"] == "Camille RH"
    assert archive["changes_summary"] == "Bulletin validé débloqué : prime d'ancienneté"
    # Le statut seul change : montants, date de validation et notification restent.
    assert ecritures[1][1] == {"status": "brouillon"}
    assert verrous == [("emp-1", 2026, 11)]


def test_sans_motif_l_historique_dit_quand_meme_le_deblocage():
    ecritures, _ = _debloquer(VALIDE)
    assert ecritures[0][1]["changes_summary"] == "Bulletin validé débloqué pour correction"


def test_un_brouillon_n_a_rien_a_debloquer():
    with pytest.raises(PayslipBadRequestError, match="rien à débloquer"):
        _debloquer({**VALIDE, "status": "brouillon"})


def test_un_bulletin_de_l_ancien_logiciel_ne_se_debloque_pas():
    with pytest.raises(PayslipBadRequestError, match="logiciel précédent"):
        _debloquer(VALIDE, origine="importe")


def test_sans_acces_rh_le_deblocage_est_refuse():
    with pytest.raises(PayslipForbiddenError):
        _debloquer(VALIDE, ctx=_rh(acces=False))


def test_l_ecran_sait_si_le_bulletin_se_debloque_et_le_brouillon_se_corrige_ensuite():
    """Le cas de l'expert-comptable : novembre validé le 09/12, remis le jour même."""
    reglages = {"today": date(2026, 12, 12), "cutoff_day": 15, "lock_enabled": True, "jour_remise": 1}
    valide = enrich_payslip_detail_with_edit_lock(VALIDE, **reglages)
    assert valide["bulletin_remis"] is True
    assert valide["manual_edit_locked"] is True
    assert valide["peut_etre_debloque"] is True
    assert "débloquez-le sur sa page" in valide["manual_edit_lock_reason"]

    # Débloqué, il reste corrigeable même après le 15 du mois suivant.
    brouillon = {**VALIDE, "status": "brouillon"}
    apres_le_15 = {**reglages, "today": date(2026, 12, 20)}
    ouvert = enrich_payslip_detail_with_edit_lock(brouillon, **apres_le_15)
    assert ouvert["manual_edit_locked"] is False
    assert ouvert["peut_etre_debloque"] is False
    assert_payslip_manual_edit_allowed(brouillon, **apres_le_15)

    importe = enrich_payslip_detail_with_edit_lock({**VALIDE, "origine": "importe"}, **reglages)
    assert importe["peut_etre_debloque"] is False


def test_regenerer_juste_apres_le_deblocage_n_archive_pas_deux_fois_la_meme_version():
    """Débloquer puis « Régénérer » : la version validée est déjà à l'historique."""
    existant = {
        **VALIDE,
        "status": "brouillon",
        "edit_history": [
            {
                "version": 1,
                "action": "deblocage",
                "previous_payslip_data": VALIDE["payslip_data"],
                "previous_pdf_url": VALIDE["url"],
            }
        ],
    }
    commande = cmds.GeneratePayslipInput(employee_id="emp-1", year=2026, month=11)
    with patch.object(cmds, "archiver_version") as archive:
        cmds._archive_before_regeneration(existant, commande)
    archive.assert_not_called()


def test_la_version_recue_par_le_salarie_est_marquee_et_gardee_pour_toujours():
    from app.modules.payslips.domain.historique import plafonner

    remise = _debloquer(VALIDE)[0][0][1]
    assert remise["remis_le"] == date(2026, 12, 9)
    # Validé hier, remis demain : le salarié ne l'a pas encore.
    assert _debloquer(VALIDE, aujourd_hui=date(2026, 12, 8))[0][0][1]["remis_le"] is None
    historique = [{"version": 1, "remis_le": "2026-12-09"}, *({"version": v} for v in range(2, 20))]
    assert [e["version"] for e in plafonner(historique)] == [1, *range(10, 20)]


@pytest.mark.parametrize("historique, refus", [([{"version": 1, "remis_le": "2026-12-09"}], True), ([{"version": 1}], False)])
def test_un_bulletin_deja_recu_ne_se_supprime_plus(historique, refus):
    with (
        patch.object(
            cmds,
            "_fetch_payslip_status",
            return_value={"id": "p-11", "status": "brouillon", "edit_history": historique},
        ),
        patch.object(cmds.effets, "defaire_avant_suppression"),
        patch("app.modules.payslips.infrastructure.repository.payslip_repository.delete", return_value=True),
    ):
        if refus:
            with pytest.raises(PayslipBadRequestError, match="déjà reçu"):
                cmds.delete_payslip("p-11")
        else:
            assert cmds.delete_payslip("p-11") is True
