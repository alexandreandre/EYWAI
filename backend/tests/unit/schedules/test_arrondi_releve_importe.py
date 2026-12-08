"""L'arrondi des pointages à l'enregistrement d'un relevé (IMP-ARR, 07/12/2026).

Dormant : sans réglage, l'enregistrement écrit exactement ce qu'il écrivait.
Fixtures inventées : aucun salarié réel.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from app.modules.schedules.application.timesheet_import import commit_service
from app.modules.schedules.application.timesheet_import.arrondi_du_lot import ArrondiDuLot
from app.modules.schedules.application.timesheet_import.commit_service import (
    _avec_notes_du_serveur,
    _upsert_employees_for_month,
    _upsert_employees_for_month_fast,
)
from app.modules.schedules.domain.arrondi_pointages import reglage_arrondi
from app.modules.schedules.domain.corrections_a_la_main import (
    ValeurJour,
    corrections_a_la_main,
    jours_du_calendrier_reel,
)
from app.modules.schedules.domain.punch_accounting_entities import PunchAccountingSettings
from app.modules.schedules.schemas.ai import (
    AiCalendarProposalResponse,
    AiDayEntry,
    AiEmployeeProposal,
)
from app.modules.schedules.schemas.persist import PersistTimesheetEmployee
from app.modules.schedules.schemas.timesheet_import import (
    TimesheetImportBatchSummary,
    TimesheetImportCommitRequest,
)

pytestmark = pytest.mark.unit

_COMMIT = "app.modules.schedules.application.timesheet_import.commit_service"
_STATUT = f"{_COMMIT}.get_employee_company_and_statut"
TOLERANCE_30 = PunchAccountingSettings(
    enabled=True, tolerance_minutes=30, within_tolerance_pay_theoretical=True
)
_JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")


def _reglage():
    """Pause de 30 min tous les jours ; postes de 4 h, 6 h et 7 h."""
    return reglage_arrondi(
        {
            "arrondi_pointages": {
                "actif": True,
                "debuts": ["04:00", "06:00", "07:00"],
                "pauses": dict.fromkeys(_JOURS, 30),
            }
        }
    )


def _jour(jour, heures, debut=None, fin=None, **kw):
    return {
        "jour": jour,
        "heures": heures,
        "type": "travail",
        "nature": "reel",
        "heure_debut": debut,
        "heure_fin": fin,
        **kw,
    }


def _salarie(*jours):
    return PersistTimesheetEmployee.model_validate({"employee_id": "e1", "days": list(jours)})


def _existant(prevus=None, reel=()):
    """Octobre 2026 : le 01 est un jeudi."""
    return {
        "e1": {
            "planned_calendar": {
                "calendrier_prevu": prevus
                or [{"jour": j, "type": "travail", "heures_prevues": 8.0} for j in (1, 2, 5, 6, 7, 8, 9)]
            },
            "actual_hours": {"calendrier_reel": list(reel)},
        }
    }


def _ecrire(chemin, *jours, arrondi=None, tolerance=None, prevus=None, forfait=False):
    """Joue l'un des deux chemins d'enregistrement ; rend le réel écrit, par jour."""
    commun = {
        "company_id": "c1",
        "year": 2026,
        "month": 10,
        "employees": [_salarie(*jours)],
        "existing_rows": _existant(prevus),
        "reglage_pointage": tolerance,
        "arrondi": arrondi,
    }
    if chemin == "normal":
        with patch(_STATUT, return_value=("c1", "Cadre au forfait jour" if forfait else "Non-Cadre")):
            payloads, *_ = _upsert_employees_for_month(**commun)
    else:
        payloads, *_ = _upsert_employees_for_month_fast(
            **commun, employee_company_ids={"e1": "c1"}, au_forfait={"e1"} if forfait else set()
        )
    return {e["jour"]: e for e in payloads[0]["actual_hours"]["calendrier_reel"]}


@pytest.fixture(params=["normal", "rapide"])
def chemin(request):
    return request.param


def test_sans_reglage_rien_ne_change(chemin):
    reel = _ecrire(chemin, _jour(1, 8.18, "05:53", "14:34"))

    assert reel[1] == {
        "jour": 1,
        "type": "travail",
        "heures_faites": 8.18,
        "debut": "05:53",
        "fin": "14:34",
    }


def test_les_heures_se_comptent_entre_l_arrivee_et_le_depart_arrondis(chemin):
    lot = ArrondiDuLot(_reglage())

    reel = _ecrire(chemin, _jour(1, 8.18, "05:53", "14:40"), arrondi=lot)

    # 6 h → 14 h 30, 30 min de pause : 8 h. Les heures pointées restent.
    assert reel[1]["heures_faites"] == 8.0
    assert (reel[1]["debut"], reel[1]["fin"]) == ("05:53", "14:40")
    assert reel[1]["arrondi"] == {
        "debut": "06:00",
        "fin": "14:30",
        "pause": 30,
        "releve": 8.18,
        "heures": 8.0,
        "retard": 0,
    }


def test_un_retard_se_garde_sur_le_jour_et_dans_le_bilan(chemin):
    lot = ArrondiDuLot(_reglage())

    reel = _ecrire(chemin, _jour(1, 8.0, "06:05", "14:35"), arrondi=lot)

    assert reel[1]["arrondi"]["retard"] == 5
    assert reel[1]["heures_faites"] == 8.0
    assert lot.resume() == {
        "commit_arrondis": {
            "jours": 1,
            "badges_oublies": 0,
            "retards": [{"employee_id": "e1", "annee": 2026, "mois": 10, "jour": 1, "retard": 5}],
            "gardes": [],
        }
    }


def test_l_arrondi_passe_avant_la_tolerance(chemin):
    lot = ArrondiDuLot(_reglage())

    # Parti à 14 h 10 : 6 h → 14 h 10 moins 30 min, 7,67 h. La tolérance de
    # 30 min ramène aux 8 h prévues, et le jour le dit.
    reel = _ecrire(chemin, _jour(1, 7.4, "05:53", "14:10"), arrondi=lot, tolerance=TOLERANCE_30)

    assert reel[1]["heures_faites"] == 8.0
    assert reel[1]["arrondi"]["fin"] == "14:10"
    assert reel[1]["arrondi"]["heures"] == 8.0
    assert reel[1]["arrondi"]["tolerance"] is True


def test_la_tolerance_n_efface_pas_le_retard(chemin):
    reel = _ecrire(
        chemin,
        _jour(1, 7.9, "06:12", "14:30"),
        arrondi=ArrondiDuLot(_reglage()),
        tolerance=TOLERANCE_30,
    )

    assert reel[1]["heures_faites"] == 8.0
    assert reel[1]["arrondi"]["retard"] == 12


@pytest.mark.parametrize(
    ("debut", "fin", "motif"),
    [
        (None, None, "sans_horaire"),
        (None, "14:30", "arrivee_manquante"),
        ("06:00", None, "depart_manquant"),
        ("15:20", "23:50", "hors_debuts"),
    ],
)
def test_un_jour_sans_arrivee_ou_sans_depart_garde_ses_heures_et_le_dit(chemin, debut, fin, motif):
    lot = ArrondiDuLot(_reglage())

    reel = _ecrire(chemin, _jour(1, 7.9, debut, fin), arrondi=lot)

    assert reel[1]["heures_faites"] == 7.9
    assert reel[1]["arrondi"]["motif"] == motif
    assert lot.resume()["commit_arrondis"] == {
        "jours": 0,
        "badges_oublies": 0,
        "retards": [],
        "gardes": [{"employee_id": "e1", "annee": 2026, "mois": 10, "jour": 1, "motif": motif}],
    }


def test_un_badge_oublie_compte_la_journee_et_garde_la_sortie(chemin):
    lot = ArrondiDuLot(_reglage())

    reel = _ecrire(chemin, _jour(1, 2.6, "05:52", heure_dernier_badge="14:35"), arrondi=lot)

    assert (reel[1]["heures_faites"], reel[1]["debut"], reel[1]["fin"]) == (8.0, "05:52", "14:35")
    assert reel[1]["arrondi"]["badge_oublie"] is True
    assert lot.resume()["commit_arrondis"]["badges_oublies"] == 1


def test_sans_reglage_un_badge_oublie_garde_les_heures_du_releve(chemin):
    reel = _ecrire(chemin, _jour(1, 2.6, "05:52", heure_dernier_badge="14:35"))

    assert (reel[1]["heures_faites"], reel[1].get("fin")) == (2.6, None)


@pytest.mark.parametrize(
    "jour",
    [
        pytest.param(_jour(1, 7.9, "06:12", "14:30", heures_corrigees=True), id="corrige-a-la-relecture"),
        pytest.param(_jour(1, 7.9, "06:12", "14:30", heures_fixees_par_fichier=True), id="tranche-par-le-fichier"),
        pytest.param(_jour(1, 7.9, punch_entry_raw="612", punch_exit_raw="1430"), id="badge-de-tableur"),
    ],
)
def test_ces_jours_restent_tels_quels(chemin, jour):
    lot = ArrondiDuLot(_reglage())

    reel = _ecrire(chemin, jour, arrondi=lot)

    assert reel[1]["heures_faites"] == 7.9
    assert "arrondi" not in reel[1]
    assert lot.jours == []


def test_un_jour_d_absence_prevue_ne_s_arrondit_pas(chemin):
    lot = ArrondiDuLot(_reglage())

    reel = _ecrire(
        chemin,
        _jour(1, 7.9, "06:12", "14:30"),
        arrondi=lot,
        prevus=[{"jour": 1, "type": "arret_maladie", "heures_prevues": 0}],
    )

    assert reel[1]["heures_faites"] == 7.9
    assert "arrondi" not in reel[1]


def test_le_forfait_jours_reste_en_jours(chemin):
    reel = _ecrire(
        chemin, _jour(1, 7.9, "06:12", "14:30"), arrondi=ArrondiDuLot(_reglage()), forfait=True
    )

    assert reel[1]["heures_faites"] == 1.0
    assert "arrondi" not in reel[1]


def test_le_prevu_a_portee_l_emporte(chemin):
    # Planning 6 h 30 ce jour-là : 6 h 25 → 6 h 30, pas « en retard sur 6 h ».
    reel = _ecrire(
        chemin,
        _jour(1, 8.0, "06:25", "15:05"),
        arrondi=ArrondiDuLot(_reglage()),
        prevus=[{"jour": 1, "type": "travail", "heures_prevues": 8.0, "start": "06:30"}],
    )

    assert reel[1]["arrondi"]["debut"] == "06:30"
    assert reel[1]["arrondi"]["retard"] == 0


# ----- La relecture à l'écran -----


class TestHeuresCorrigeesALaRelecture:
    def _lu(self, **kw):
        return AiDayEntry.model_validate(_jour(1, 8.18, "05:53", "14:34", **kw)).model_dump(mode="json")

    def _relu(self, heures, **kw):
        return AiDayEntry(jour=1, heures=heures, type="travail", nature="reel", **kw).model_dump(mode="json")

    def test_heures_inchangees(self):
        out = _avec_notes_du_serveur(self._relu(8.18), [self._lu()])

        assert out["heures_corrigees"] is False
        assert (out["heure_debut"], out["heure_fin"]) == ("05:53", "14:34")

    def test_heures_changees(self):
        assert _avec_notes_du_serveur(self._relu(9.0), [self._lu()])["heures_corrigees"] is True

    def test_jour_ajoute(self):
        assert _avec_notes_du_serveur(self._relu(8.0), [])["heures_corrigees"] is True

    def test_une_correction_deja_relue_reste_une_correction(self):
        assert (
            _avec_notes_du_serveur(self._relu(8.18), [self._lu(heures_corrigees=True)])["heures_corrigees"]
            is True
        )

    def test_l_ecran_ne_peut_pas_le_decider(self):
        out = _avec_notes_du_serveur(self._relu(8.18, heures_corrigees=True), [self._lu()])

        assert out["heures_corrigees"] is False


# ----- Le lot entier -----


def _lot(*jours, **summary):
    return {
        "id": "b1",
        "company_id": "c1",
        "status": "previewed",
        "file_hash": "h",
        "preview_json": AiCalendarProposalResponse(
            year=2026,
            month=10,
            source="test",
            employees=[
                AiEmployeeProposal(
                    raw_name="FICTIF",
                    employee_id="e1",
                    days=[AiDayEntry.model_validate(j) for j in jours],
                    review_status="ok",
                    match_confidence="high",
                )
            ],
        ).model_dump(mode="json"),
        "summary_json": summary,
    }


def _enregistrer(monkeypatch, lot, existant=None):
    lus: list[str] = []
    monkeypatch.setattr(
        commit_service, "_reglage_d_arrondi", lambda cid: lus.append(cid) or _reglage()
    )
    repo = MagicMock()
    repo.get_batch.return_value = lot
    repo.is_cancel_requested.return_value = False
    with (
        patch(f"{_COMMIT}.timesheet_import_repository", repo),
        patch(f"{_COMMIT}.schedule_repository") as calendriers,
        patch(f"{_COMMIT}.admin_repo") as societes,
        patch(_STATUT, return_value=("c1", "Non-Cadre")),
        patch(f"{_COMMIT}.record_schedule_import_run"),
    ):
        societes.list_company_employees.return_value = [{"id": "e1", "company_id": "c1"}]
        calendriers.list_schedules_for_employees.return_value = existant or _existant()
        resultat = commit_service.commit_batch_bulk(
            "b1", company_id="c1", request=TimesheetImportCommitRequest()
        )
    (payloads,), _ = calendriers.bulk_upsert_schedules.call_args
    reel = {e["jour"]: e for e in payloads[0]["actual_hours"]["calendrier_reel"]}
    resume = repo.update_batch.call_args_list[-1].args[1]["summary_json"]
    return lus, reel, resultat, resume


def _groupe(*jours):
    return {
        "multi_month": True,
        "month_groups": [
            {
                "year": 2026,
                "month": 10,
                "employees": [{"employee_id": "e1", "raw_name": "FICTIF", "days": list(jours), "review_status": "ok"}],
            }
        ],
    }


@pytest.mark.parametrize("plusieurs_mois", [False, True])
def test_le_lot_lit_le_reglage_de_la_societe_et_rend_le_bilan(monkeypatch, plusieurs_mois):
    jours = [_jour(1, 8.0, "06:05", "14:35"), _jour(2, 7.9, "06:00", None)]
    lot = _lot(*jours, **(_groupe(*jours) if plusieurs_mois else {}))

    lus, reel, resultat, resume = _enregistrer(monkeypatch, lot)

    assert lus == ["c1"]
    assert reel[1]["arrondi"]["retard"] == 5
    assert reel[2]["heures_faites"] == 7.9
    bilan = {
        "jours": 1,
        "badges_oublies": 0,
        "retards": [{"employee_id": "e1", "annee": 2026, "mois": 10, "jour": 1, "retard": 5}],
        "gardes": [{"employee_id": "e1", "annee": 2026, "mois": 10, "jour": 2, "motif": "depart_manquant"}],
    }
    assert resultat["commit_arrondis"] == bilan
    assert resume["commit_arrondis"] == bilan
    assert TimesheetImportBatchSummary.model_validate(resume).commit_arrondis == bilan


def test_un_lot_sans_horaire_ne_lit_pas_le_reglage(monkeypatch):
    lus, reel, resultat, _ = _enregistrer(monkeypatch, _lot(_jour(1, 8.0)))

    assert lus == []
    assert "arrondi" not in reel[1]
    assert "commit_arrondis" not in resultat


def test_l_apercu_enregistre_ne_bouge_pas(monkeypatch):
    """L'aperçu du lot garde le relevé : c'est lui que relit un réimport."""
    lot = _lot(_jour(1, 8.18, "05:53", "14:40"))

    _enregistrer(monkeypatch, lot)

    assert lot["preview_json"]["employees"][0]["days"][0]["heures"] == 8.18


# ----- Refaire l'import : la correction à la main l'emporte, l'arrondi n'en est pas une -----


class TestRefaireLImport:
    CLE = ("e1", 2026, 10, 1)

    def _gardees(self, jour_en_base, lu_avant=8.18, relu=8.18):
        en_base = jours_du_calendrier_reel("e1", 2026, 10, [jour_en_base])
        return [
            c.cle
            for c in corrections_a_la_main(
                {self.CLE: ValeurJour(relu, "travail")}, {self.CLE: ValeurJour(lu_avant, "travail")}, en_base
            )
        ]

    def _arrondi(self, heures_faites=8.0, **note):
        return {
            "jour": 1,
            "type": "travail",
            "heures_faites": heures_faites,
            "debut": "05:53",
            "fin": "14:40",
            "arrondi": {"debut": "06:00", "fin": "14:30", "pause": 30, "releve": 8.18, "heures": 8.0, "retard": 0, **note},
        }

    def test_un_jour_arrondi_n_est_pas_une_correction(self):
        assert self._gardees(self._arrondi()) == []

    def test_un_jour_arrondi_mal_lu_avant_est_relu(self):
        assert self._gardees(self._arrondi(), relu=8.43) == []

    def test_des_heures_changees_a_la_main_restent(self):
        assert self._gardees(self._arrondi(heures_faites=7.75)) == [self.CLE]

    def test_un_retard_retire_a_la_main_reste(self):
        assert self._gardees(self._arrondi(a_la_main=True)) == [self.CLE]

    def test_un_retard_marque_a_la_main_sur_un_jour_non_arrondi_reste(self):
        jour = {
            "jour": 1,
            "type": "travail",
            "heures_faites": 8.18,
            "arrondi": {"retard": True, "a_la_main": True},
        }
        assert self._gardees(jour) == [self.CLE]

    def test_enregistrer_une_relecture_laisse_les_heures_corrigees(self, monkeypatch):
        """Le lot refait : le 1er a été corrigé à la main (7,75 h), le 2 est resté arrondi."""
        avant = _lot(_jour(1, 8.18, "05:53", "14:40"), _jour(2, 8.18, "05:53", "14:40"))
        avant.update({"id": "b0", "status": "committed", "completed_at": "2026-11-27T10:00:00+00:00"})
        lot = _lot(
            _jour(1, 8.18, "05:53", "14:40"),
            _jour(2, 8.18, "05:53", "14:40"),
            reimport=True,
            previous_committed_batch_id="b0",
        )
        monkeypatch.setattr(commit_service, "_reglage_d_arrondi", lambda _cid: _reglage())
        repo = MagicMock()
        repo.get_batch.side_effect = lambda bid, company_id=None: {"b0": avant, "b1": lot}[bid]
        jours = [self._arrondi(heures_faites=7.75, retard=6), {**self._arrondi(), "jour": 2}]
        with (
            patch(f"{_COMMIT}.timesheet_import_repository", repo),
            patch(
                "app.modules.schedules.application.timesheet_import.reimport_service.timesheet_import_repository",
                repo,
            ),
            patch(f"{_COMMIT}.schedule_repository") as calendriers,
            patch(_STATUT, return_value=("c1", "Non-Cadre")),
            patch(f"{_COMMIT}.record_schedule_import_run"),
        ):
            calendriers.list_schedules_for_employees.return_value = _existant(reel=jours)
            resultat = commit_service.commit_batch_bulk(
                "b1", company_id="c1", request=TimesheetImportCommitRequest()
            )
        (payloads,), _ = calendriers.bulk_upsert_schedules.call_args
        reel = {e["jour"]: e for e in payloads[0]["actual_hours"]["calendrier_reel"]}
        assert reel[1] == jours[0]
        assert reel[2]["heures_faites"] == 8.0
        assert [c["jour"] for c in resultat["corrections_gardees"]] == [1]
