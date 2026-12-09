"""Un CDD passé en CDI, par le geste ou par « Corriger » : l'ancienne nature part vers le bloc 41."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import date
from unittest.mock import patch

from app.modules.dsn_export.domain.changement_nature import CLE
from app.modules.employees.application import commands
from app.modules.employees.domain.contrat_en_cours import CHAMP_DATE_NATURE


@contextmanager
def _fiche(**champs):
    with (
        patch.object(commands, "_employee_repository") as repo,
        patch.object(commands, "sync_auth_email_for_employee"),
        patch.object(commands, "_maybe_activate_after_onboarding"),
        patch.object(commands, "enrich_employee_profile_completeness", side_effect=lambda x: x),
        patch.object(commands, "periodes_deposees", return_value=frozenset()) as deposees,
        patch.object(commands, "_aujourd_hui", return_value=date(2026, 12, 9)),
    ):
        repo.get_by_id_only.return_value = {
            "id": "emp-1",
            "company_id": "soc-1",
            "hire_date": "2026-09-21",
            "contract_type": "CDD",
            "contract_end_date": "2026-12-23",
            "classification_conventionnelle": {"pcs": "676a", "motif_recours": "02"},
            **champs,
        }
        repo.update.return_value = {"id": "emp-1"}
        yield repo, deposees


def _ecrit(repo):
    return repo.update.call_args[0][1]


def test_le_geste_note_la_date_d_effet_et_ne_l_ecrit_pas_en_colonne():
    with _fiche() as (repo, _):
        commands.update_employee(
            "emp-1", {"contract_type": "CDI", "contract_end_date": None, CHAMP_DATE_NATURE: "2026-12-24"}
        )
    ecrit = _ecrit(repo)
    assert CHAMP_DATE_NATURE not in ecrit
    assert ecrit["classification_conventionnelle"] == {
        "pcs": "676a",
        "motif_recours": "02",
        CLE: {
            "date": "2026-12-24",
            "anciens": {"S21.G00.41.004": "02"},
            "fin_prevue": "2026-12-23",
            "motif_recours": "02",
        },
    }


def test_corriger_le_type_note_au_premier_du_mois():
    with _fiche() as (repo, _):
        commands.update_employee("emp-1", {"contract_type": "CDI"})
    assert _ecrit(repo)["classification_conventionnelle"][CLE]["date"] == "2026-12-01"


def test_meme_nature_ne_lit_rien_et_n_ecrit_pas_la_classification():
    with _fiche() as (repo, deposees):
        commands.update_employee("emp-1", {"contract_type": "CDD", "contract_end_date": "2027-03-31"})
    deposees.assert_not_called()
    assert "classification_conventionnelle" not in _ecrit(repo)


def test_un_import_dsn_ne_note_rien():
    with _fiche() as (repo, deposees):
        commands.update_employee("emp-1", {"contract_type": "CDI"}, depuis_import=True)
    deposees.assert_not_called()
    assert CLE not in _ecrit(repo)["classification_conventionnelle"]
