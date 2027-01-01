"""Clôture des RTT : perdus, ou reportés sur l'année suivante."""
from datetime import date
from unittest.mock import patch

import pytest

from app.modules.absences.application import leave_settings_commands as commandes
from app.modules.absences.domain.leave_policy import EmployeeLeaveAdjustment, LeavePolicySettings
from app.modules.absences.domain.report_rtt import ReportRtt, note_avec_report, report_ecrit
from app.modules.absences.schemas.leave_settings import RttYearEndCloseRequest

ICI = "app.modules.absences.application.leave_settings_commands"


class _Base:
    """Les lignes d'ajustement par année, comme en base."""

    def __init__(self, lignes, panne_sur=None):
        self.lignes, self.panne_sur = lignes, panne_sur

    def lire(self, _salarie, annee):
        return EmployeeLeaveAdjustment(**self.lignes.get(annee, {}))

    def ecrire(self, _societe, _salarie, annee, donnees):
        if annee == self.panne_sur:
            raise RuntimeError("base injoignable")
        donnees = {k: v for k, v in donnees.items() if k != "rtt_forfeited_by_user_id"}
        self.lignes[annee] = {**self.lignes.get(annee, {}), **donnees}


def _cloturer(base, *, reporter, le=date(2027, 1, 8), rtt_poses=(), droit=13.0):
    with patch(f"{ICI}.get_leave_policy", return_value=LeavePolicySettings(rtt_annual_days=droit)), patch(
        f"{ICI}.aujourd_hui_local", return_value=le
    ), patch(f"{ICI}._ensure_employee_in_company"), patch(
        f"{ICI}.get_employee_hire_date", return_value="2020-01-01"
    ), patch(f"{ICI}.absence_repository") as absences, patch(f"{ICI}.supabase"), patch(
        f"{ICI}.build_employee_cp_seniority_context", return_value=None
    ), patch(f"{ICI}._resolve_employee_rtt_base", return_value=droit), patch(
        f"{ICI}.get_employee_adjustment", side_effect=base.lire
    ), patch(f"{ICI}.upsert_employee_adjustment", side_effect=base.ecrire):
        absences.list_validated_for_employees.return_value = [
            {"type": "rtt", "status": "validated", "selected_days": [j]} for j in rtt_poses
        ]
        return commandes.close_rtt_year_end(
            "c", RttYearEndCloseRequest(year=2026, employee_ids=["e"], reporter=reporter), "u"
        )


def test_le_report_s_ajoute_a_l_annee_suivante_sans_toucher_decembre():
    base = _Base({2026: {"rtt_opening_balance": -3.5}, 2027: {"rtt_opening_balance": 1.0}})
    resultat = _cloturer(base, reporter=True)
    assert (resultat.total_days_carried, resultat.total_days_forfeited) == (9.5, 0.0)
    assert base.lignes[2027]["rtt_opening_balance"] == 10.5
    # Décembre garde son solde : rien n'est compté comme pris ou perdu.
    assert base.lignes[2026]["rtt_forfeited_days"] == 0
    assert base.lignes[2026]["rtt_opening_balance"] == -3.5


def test_un_report_ne_se_fait_pas_deux_fois():
    base = _Base({})
    _cloturer(base, reporter=True)
    assert _cloturer(base, reporter=True).closed_count == 0
    assert base.lignes[2027]["rtt_opening_balance"] == 13


def test_la_perte_reste_ce_qu_elle_etait():
    base = _Base({})
    resultat = _cloturer(base, reporter=False)
    assert (resultat.total_days_forfeited, resultat.total_days_carried) == (13.0, 0.0)
    assert base.lignes[2026]["rtt_forfeited_days"] == 13
    assert 2027 not in base.lignes


def test_pas_de_report_avant_la_fin_de_l_annee():
    base = _Base({})
    with pytest.raises(ValueError, match="1er janvier 2027"):
        _cloturer(base, reporter=True, le=date(2026, 12, 31))
    assert base.lignes == {}


def test_une_panne_sur_le_report_laisse_l_annee_ouverte():
    base = _Base({}, panne_sur=2027)
    with pytest.raises(RuntimeError):
        _cloturer(base, reporter=True)
    assert 2026 not in base.lignes


def test_un_report_coupe_avant_la_cloture_se_refait_sans_compter_deux_fois():
    base = _Base({2027: {"rtt_opening_balance": 1.0}}, panne_sur=2026)
    with pytest.raises(RuntimeError):
        _cloturer(base, reporter=True)
    assert base.lignes[2027]["rtt_opening_balance"] == 14
    base.panne_sur = None
    assert _cloturer(base, reporter=True).closed_count == 1
    assert base.lignes[2027]["rtt_opening_balance"] == 14


def test_un_rtt_de_decembre_saisi_apres_le_report_le_refait():
    base = _Base({2027: {"rtt_opening_balance": 1.0, "note": "Import CP bulletin 09/2026"}})
    _cloturer(base, reporter=True)
    assert base.lignes[2027]["note"] == "Import CP bulletin 09/2026 | Report des RTT 2026 : 13 j (0 pris)"
    _cloturer(base, reporter=True, rtt_poses=["2026-12-28"])
    assert base.lignes[2027]["rtt_opening_balance"] == 13
    assert base.lignes[2027]["note"] == "Import CP bulletin 09/2026 | Report des RTT 2026 : 12 j (1 pris)"
    # RTT annulé : le jour revient.
    _cloturer(base, reporter=True)
    assert base.lignes[2027]["rtt_opening_balance"] == 14


def test_un_report_a_refaire_peut_finir_en_perte():
    base = _Base({2027: {"rtt_opening_balance": 1.0}})
    _cloturer(base, reporter=True)
    resultat = _cloturer(base, reporter=False, rtt_poses=["2026-12-28"])
    assert resultat.total_days_forfeited == 12
    assert base.lignes[2026]["rtt_forfeited_days"] == 12
    assert (base.lignes[2027]["rtt_opening_balance"], base.lignes[2027]["note"]) == (1.0, None)


def test_la_trace_du_report_ne_se_perd_pas_dans_une_note_longue():
    note = note_avec_report("x" * 2000, 2026, ReportRtt(3.5, 9.5))
    assert len(note) == 2000 and report_ecrit(note, 2026) == (3.5, 9.5)
    assert report_ecrit(note, 2025) is None


def test_changer_le_droit_de_la_nouvelle_annee_ne_rouvre_pas_l_annee_close():
    """13 RTT en 2026, puis 11 réglés pour 2027 : les jours reportés restent."""
    base = _Base({})
    _cloturer(base, reporter=True)
    assert _cloturer(base, reporter=True, droit=11.0).closed_count == 0
    # Un RTT de décembre saisi après coup ne retire que lui-même.
    _cloturer(base, reporter=True, droit=11.0, rtt_poses=["2026-12-28"])
    assert base.lignes[2027]["rtt_opening_balance"] == 12


@pytest.mark.parametrize("reporter, perdus, ouverture", [(False, 12, 0.0), (True, 0, 12.0)])
def test_une_perte_coupee_avant_le_retrait_du_report_garde_ses_jours(reporter, perdus, ouverture):
    base = _Base({})
    _cloturer(base, reporter=True)
    base.panne_sur = 2027
    with pytest.raises(RuntimeError):
        _cloturer(base, reporter=False, rtt_poses=["2026-12-28"])
    base.panne_sur = None
    _cloturer(base, reporter=reporter, rtt_poses=["2026-12-28"])
    assert base.lignes[2026]["rtt_forfeited_days"] == perdus
    assert base.lignes[2027]["rtt_opening_balance"] == ouverture
