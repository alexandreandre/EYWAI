"""Passage d'un CDD en CDI : le bloc « Changements Contrat » porte l'ancienne nature.

Cahier technique DSN 2026.1 : S21.G00.41.004 « Ancienne nature du contrat », date de la
modification (.001), profondeur de recalcul (.028) au premier du mois (p. 26).
"""

from __future__ import annotations

import copy
from datetime import date

from app.modules.dsn_export.application.builder import build_parsed_dsn_from_payroll
from app.modules.dsn_export.domain.changement_nature import (
    CLE,
    appliquer_changement_nature as ap,
    avis_changements_nature,
    bloc_changement_nature,
    contrat_du_mois,
)
from app.modules.dsn_export.domain.writer import serialize_dsn_file
from tests.unit.dsn_export.test_changement_pcs import _sample_company, _sample_employee_row

RIEN: frozenset[str] = frozenset()
CDD = {
    "contract_type": "CDD",
    "hire_date": "2026-09-21",
    "contract_end_date": "2026-12-23",
    "classification_conventionnelle": {"pcs": "676a"},
    "specificites_paie": {"dsn_reprise": {"motif_recours": "02"}},
}
NOTE = {
    "date": "2026-12-24",
    "anciens": {"S21.G00.41.004": "02"},
    "fin_prevue": "2026-12-23",
    "motif_recours": "02",
}


def _ap(avant=CDD, type_apres="CDI", classification=None, *, jour=date(2026, 12, 24), import_=False, deposees=RIEN):
    return ap(
        avant, type_apres, classification, date_effet=jour, depuis_import=import_, periodes_declarees=deposees
    )


def test_le_passage_en_cdi_note_l_ancienne_nature_sa_fin_et_son_motif():
    assert _ap() == {"pcs": "676a", CLE: NOTE}


def test_la_classification_envoyee_est_gardee_sans_la_note_du_client():
    envoyee = {"pcs": "676b", CLE: {"date": "2000-01-01", "anciens": {"S21.G00.41.004": "99"}}}
    assert _ap(classification=envoyee) == {"pcs": "676b", CLE: NOTE}


def test_sans_changement_de_nature_la_note_existante_reste():
    avant = {**CDD, "classification_conventionnelle": {"pcs": "676a", CLE: NOTE}}
    assert _ap(avant, "CDD") == {"pcs": "676a", CLE: NOTE}


def test_un_import_dsn_ne_note_rien():
    assert _ap(import_=True) == {"pcs": "676a"}


def test_retour_a_la_nature_declaree_avant_toute_dsn_retire_la_note():
    avant = {**CDD, "contract_type": "CDI", "classification_conventionnelle": {"pcs": "676a", CLE: NOTE}}
    assert _ap(avant, "CDD") == {"pcs": "676a"}


def test_un_contrat_commence_le_mois_du_changement_ne_note_rien():
    avant = {**CDD, "hire_date": "2026-12-01"}
    assert _ap(avant) == {"pcs": "676a"}


def test_un_mois_avant_le_changement_declare_l_ancienne_nature_sa_fin_et_son_motif():
    classification = {CLE: NOTE}
    assert contrat_du_mois(classification, "2026-11", "01", "", "") == ("02", "23122026", "02")
    assert contrat_du_mois(classification, "2026-12", "01", "", "02") == ("01", "", "")
    assert contrat_du_mois(classification, "2027-01", "01", "", "") == ("01", "", "")


def test_un_cdi_ne_declare_ni_fin_prevue_ni_motif():
    assert contrat_du_mois({}, "2026-12", "01", "31122026", "02") == ("01", "", "")
    assert contrat_du_mois({}, "2026-12", "02", "31122026", "02") == ("02", "31122026", "02")


def test_le_bloc_porte_la_date_l_ancienne_nature_et_la_profondeur():
    bloc = bloc_changement_nature({CLE: NOTE}, "2026-12", RIEN, "2026-09-21")
    assert bloc is not None
    assert bloc.rubriques == {
        "S21.G00.41.001": "24122026",
        "S21.G00.41.004": "02",
        "S21.G00.41.028": "01122026",
    }


def test_le_bloc_repart_tant_qu_aucune_dsn_d_un_mois_suivant_n_est_partie():
    assert bloc_changement_nature({CLE: NOTE}, "2026-11", RIEN, "2026-09-21") is None
    assert bloc_changement_nature({CLE: NOTE}, "2027-01", RIEN, "2026-09-21") is not None
    assert bloc_changement_nature({CLE: NOTE}, "2027-01", frozenset({"2026-12"}), "2026-09-21") is None


def _ligne():
    ligne = copy.deepcopy(_sample_employee_row())
    ligne["employee"].update(
        contract_type="CDI",
        contract_end_date=None,
        classification_conventionnelle={"pcs": "389a", "idcc": "1486", CLE: NOTE},
    )
    return ligne


def test_le_fichier_du_mois_porte_le_bloc_et_un_contrat_cdi_sans_fin():
    dsn, _ = build_parsed_dsn_from_payroll(_sample_company(), [_ligne()], "2026-12")
    lignes = serialize_dsn_file(dsn).splitlines()
    i = lignes.index("S21.G00.41.004,'02'")
    assert lignes[i - 1] == "S21.G00.41.001,'24122026'"
    assert lignes[i + 1] == "S21.G00.41.028,'01122026'"
    assert "S21.G00.40.007,'01'" in lignes
    assert not any(l.startswith("S21.G00.40.010") for l in lignes)
    assert not any(l.startswith("S21.G00.40.021") for l in lignes)


def test_le_fichier_d_un_mois_d_avant_declare_encore_le_cdd():
    dsn, _ = build_parsed_dsn_from_payroll(_sample_company(), [_ligne()], "2026-11")
    lignes = serialize_dsn_file(dsn).splitlines()
    assert "S21.G00.40.007,'02'" in lignes
    assert "S21.G00.40.010,'23122026'" in lignes
    assert "S21.G00.40.021,'02'" in lignes
    assert not any(l.startswith("S21.G00.41.004") for l in lignes)


def test_avis_de_l_apercu():
    assert avis_changements_nature([_ligne()], "2026-12", RIEN) == (
        "Nature du contrat changée pour 1 salarié (passage en CDI) : la DSN déclare "
        "l'ancienne nature (bloc Changements Contrat, S21.G00.41)."
    )
    assert avis_changements_nature([_sample_employee_row()], "2026-12", RIEN) is None
