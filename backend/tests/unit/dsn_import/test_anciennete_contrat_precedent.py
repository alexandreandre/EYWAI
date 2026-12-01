"""L'ancienneté d'un CDD ou d'un apprentissage suivi d'un autre contrat (02/12/2026).

C. trav. L1243-11 : « Le salarié conserve l'ancienneté qu'il avait acquise au terme
du contrat de travail à durée déterminée. » C. trav. L6222-16 : « La durée du
contrat d'apprentissage est prise en compte pour le calcul de la rémunération et
l'ancienneté du salarié. » (textes lus sur code.travail.gouv.fr le 02/12).

Avant, la fiche partait du début du contrat en cours : l'ancienneté du CDD était perdue.
"""

from unittest.mock import patch

from app.modules.dsn_import.application.commit import commit_batch
from tests.unit.dsn_import.test_depot_plusieurs_mois import _dsn, _fiche


def _clos(texte: str, fin: str, motif: str = "031") -> str:
    """Le contrat du mois se termine (bloc S21.G00.62)."""
    return texte + f"S21.G00.62.001,'{fin}'\nS21.G00.62.002,'{motif}'\n"


def _apprenti(texte: str) -> str:
    return texte.replace("S21.G00.40.009,", "S21.G00.40.008,'65'\nS21.G00.40.009,", 1)


CDD_MARS = _clos(
    _dsn(
        "032026", salaire_010="2000.00", pas="0", nature="02", debut_contrat="05012026"
    ),
    "31032026",
)


def _cdi(mois: str, debut: str) -> str:
    return _dsn(
        mois,
        salaire_010="2100.00",
        pas="0",
        nature="01",
        debut_contrat=debut,
        numero="00002",
    )


def test_cdd_suivi_du_cdi_le_lendemain_garde_son_anciennete():
    fiche = _fiche(CDD_MARS, _cdi("042026", "01042026"))
    assert fiche["hire_date"] == "2026-04-01"
    assert fiche["contract_type"] == "CDI"
    assert fiche["seniority_reference_date"] == "2026-01-05"


def test_un_week_end_entre_les_deux_contrats_n_interrompt_rien():
    # Fin du CDD le vendredi 27/03/2026, CDI le lundi 30/03.
    cdd = _clos(
        _dsn(
            "032026",
            salaire_010="2000.00",
            pas="0",
            nature="02",
            debut_contrat="05012026",
        ),
        "27032026",
    )
    fiche = _fiche(cdd, _cdi("042026", "30032026"))
    assert fiche["seniority_reference_date"] == "2026-01-05"


def test_une_interruption_d_une_semaine_ne_reprend_rien():
    fiche = _fiche(CDD_MARS, _cdi("042026", "08042026"))
    assert "seniority_reference_date" not in fiche


def test_deux_cdd_successifs_ne_se_cumulent_pas():
    cdd2 = _dsn(
        "042026",
        salaire_010="2100.00",
        pas="0",
        nature="02",
        debut_contrat="01042026",
        numero="00002",
    )
    assert "seniority_reference_date" not in _fiche(CDD_MARS, cdd2)


def test_apprentissage_suivi_d_un_cdi_compte_dans_l_anciennete():
    apprenti = _apprenti(CDD_MARS)
    fiche = _fiche(apprenti, _cdi("042026", "01042026"))
    assert fiche["seniority_reference_date"] == "2026-01-05"


def test_apprentissage_puis_cdd_puis_cdi_remonte_au_debut_de_l_apprentissage():
    apprenti = _apprenti(
        _clos(
            _dsn(
                "012026",
                salaire_010="1000.00",
                pas="0",
                nature="02",
                debut_contrat="01092024",
                numero="00007",
            ),
            "04012026",
        )
    )
    fiche = _fiche(apprenti, CDD_MARS, _cdi("042026", "01042026"))
    assert fiche["seniority_reference_date"] == "2024-09-01"


def test_sans_contrat_precedent_rien_ne_change():
    assert "seniority_reference_date" not in _fiche(_cdi("042026", "01042026"))


def test_une_date_d_anciennete_saisie_n_est_pas_ecrasee_par_le_depot():
    """Mise à jour d'une fiche existante : une reprise d'ancienneté saisie (autre
    employeur, accord) reste ; la DSN ne connaît que le CDD d'avant."""
    batch = {"id": "b", "status": "previewed", "summary": {}}
    items = [
        {
            "id": "i",
            "item_type": "employee",
            "source_ref": "emp:12345678900011:1800175304789",
            "action": "update",
            "mapped_payload": {
                "first_name": "Jeanne",
                "last_name": "ESSAI",
                "nir": "1800175304789",
                "hire_date": "2026-04-01",
                "seniority_reference_date": "2026-01-05",
            },
        }
    ]
    existing = {
        "id": "e",
        "company_id": "co",
        "nir": "1800175304789",
        "user_id": "u",
        "seniority_reference_date": "2019-03-01",
    }
    with (
        patch("app.modules.dsn_import.application.commit.repo") as repo,
        patch(
            "app.modules.dsn_import.application.commit.update_employee"
        ) as update_emp,
        patch("app.modules.dsn_import.application.commit.sync_employee_psc_catalog"),
    ):
        repo.get_batch.return_value = batch
        repo.list_items.return_value = items
        repo.find_company_by_siret.return_value = {"id": "co"}
        repo.find_employee_by_nir.return_value = existing
        repo.employee_has_column.return_value = True
        commit_batch("b")
    (appel,) = update_emp.call_args_list
    assert "seniority_reference_date" not in appel.args[1]
    assert appel.args[1]["hire_date"] == "2026-04-01"
