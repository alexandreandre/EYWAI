"""Une récupération ne se pose pas deux fois sur le même jour (rejeu du 02/12/2026)."""

from datetime import date
from unittest.mock import patch

import pytest

from app.modules.absences.application import commands
from app.modules.absences.schemas.requests import AbsenceRequestCreate

RECUP_DU_5 = {
    "type": "recuperation_modulation",
    "status": "validated",
    "selected_days": ["2026-11-05"],
}


def test_un_jour_deja_recupere_est_refuse_et_nomme():
    refus = commands._refus_recuperation_deja_posee(
        ["2026-11-04", "2026-11-05"], [RECUP_DU_5]
    )
    assert refus is not None
    assert "05/11/2026" in refus
    assert "04/11/2026" not in refus


def test_plusieurs_jours_deja_recuperes_sont_tous_nommes():
    refus = commands._refus_recuperation_deja_posee(
        ["2026-11-05", "2026-11-06"],
        [RECUP_DU_5, {**RECUP_DU_5, "status": "pending", "selected_days": ["2026-11-06"]}],
    )
    assert refus is not None and "05/11/2026, 06/11/2026" in refus and "les " in refus


@pytest.mark.parametrize("statut", ["cancelled", "rejected"])
def test_une_recuperation_annulee_ou_refusee_ne_compte_pas(statut):
    assert (
        commands._refus_recuperation_deja_posee(["2026-11-05"], [{**RECUP_DU_5, "status": statut}])
        is None
    )


def test_un_autre_type_le_meme_jour_ne_compte_pas():
    conge = {**RECUP_DU_5, "type": "conge_paye"}
    assert commands._refus_recuperation_deja_posee(["2026-11-05"], [conge]) is None


def test_la_seconde_recuperation_est_refusee_avant_toute_ecriture():
    demande = AbsenceRequestCreate(
        employee_id="emp-1",
        type="recuperation_modulation",
        selected_days=[date(2026, 11, 5)],
    )
    with patch(
        "app.modules.absences.application.commands.get_employee_company_id",
        return_value="comp-1",
    ), patch("app.modules.absences.application.commands.absence_repository") as repo:
        repo.list_by_employee_id.return_value = [RECUP_DU_5]
        with pytest.raises(ValueError) as refus:
            commands.create_absence_request(demande)
    assert "déjà posée le 05/11/2026" in str(refus.value)
    repo.create.assert_not_called()


def test_une_recuperation_en_heures_laisse_la_journee():
    en_heures = {**RECUP_DU_5, "heures_par_jour": {"2026-11-05": 3}}
    assert commands._refus_recuperation_deja_posee(["2026-11-05"], [en_heures]) is None


def test_une_demande_en_attente_dit_de_la_valider_ou_la_refuser():
    attente = {**RECUP_DU_5, "status": "pending"}
    refus = commands._refus_recuperation_deja_posee(["2026-11-05"], [attente])
    assert refus is not None and "validez ou refusez" in refus


def test_une_recuperation_validee_dit_de_la_modifier():
    refus = commands._refus_recuperation_deja_posee(["2026-11-05"], [RECUP_DU_5])
    assert refus is not None and "modifiez la récupération existante" in refus
