"""Prolonger un CDD, le passer en CDI : règles pures (spec 2026-12-09-contrat-en-cours)."""

from datetime import date

import pytest

from app.modules.employees.domain.contrat_en_cours import (
    CHAMP_DATE_NATURE,
    CLE_HISTORIQUE,
    duree_du_contrat,
    ecritures_passage_cdi,
    ecritures_prolongation,
    nombre_de_renouvellements,
    plafond_en_mois,
    verifier_passage_cdi,
    verifier_prolongation,
)


def _cdd(**champs):
    fiche = {
        "contract_type": "CDD",
        "hire_date": "2026-09-21",
        "contract_end_date": "2026-12-23",
        "employment_status": "actif",
        "specificites_paie": {},
        "classification_conventionnelle": {},
    }
    fiche.update(champs)
    return fiche


def _renouvele(n: int):
    return [
        {"evenement": "renouvellement", "rang": i + 1, "nouvelle_fin": "2027-01-01"}
        for i in range(n)
    ]


# --- Durée et plafond -------------------------------------------------------


def test_duree_compte_le_dernier_jour():
    assert duree_du_contrat(date(2026, 9, 21), date(2027, 3, 31)) == (6, 11)
    assert duree_du_contrat(date(2026, 9, 21), date(2026, 12, 23)) == (3, 3)
    assert duree_du_contrat(date(2026, 1, 1), date(2026, 12, 31)) == (12, 0)


def test_plafond_selon_le_motif():
    assert plafond_en_mois(None) == 18
    assert plafond_en_mois("02") == 18
    assert plafond_en_mois("13") == 24
    assert plafond_en_mois("03") is None
    assert plafond_en_mois("06") is None


def test_renouvellements_comptes_dans_l_historique():
    assert nombre_de_renouvellements(_cdd()) == 0
    fiche = _cdd(specificites_paie={CLE_HISTORIQUE: _renouvele(1) + [{"evenement": "autre"}]})
    assert nombre_de_renouvellements(fiche) == 1


# --- Prolonger ---------------------------------------------------------------


def test_prolongation_simple_sans_avertissement():
    verdict = verifier_prolongation(_cdd(), date(2027, 3, 31), date(2026, 12, 15))
    assert verdict.refus is None
    assert verdict.avertissements == ()
    assert verdict.rang == 1
    assert (verdict.duree_mois, verdict.duree_jours) == (6, 11)
    assert verdict.plafond_mois == 18


@pytest.mark.parametrize(
    "fiche, morceau",
    [
        (_cdd(contract_type="CDI", contract_end_date=None), "Seul un CDD"),
        (_cdd(contract_end_date=None), "sans date de fin"),
        (_cdd(employment_status="en_sortie"), "départ est en cours"),
        (_cdd(employment_status="parti"), "Nouveau contrat"),
    ],
)
def test_prolongation_refusee(fiche, morceau):
    verdict = verifier_prolongation(fiche, date(2027, 3, 31), date(2026, 12, 15))
    assert verdict.refus and morceau in verdict.refus


@pytest.mark.parametrize("fin", [date(2026, 12, 23), date(2026, 12, 1)])
def test_une_fin_qui_n_est_pas_apres_l_actuelle_est_une_correction(fin):
    verdict = verifier_prolongation(_cdd(), fin, date(2026, 12, 15))
    assert verdict.refus and "Corriger" in verdict.refus


def test_troisieme_renouvellement_averti_jamais_bloque():
    fiche = _cdd(specificites_paie={CLE_HISTORIQUE: _renouvele(2)})
    verdict = verifier_prolongation(fiche, date(2027, 3, 31), date(2026, 12, 15))
    assert verdict.refus is None
    assert verdict.rang == 3
    assert any("3e renouvellement" in a for a in verdict.avertissements)


def test_au_dela_de_18_mois_averti():
    verdict = verifier_prolongation(_cdd(), date(2028, 3, 21), date(2026, 12, 15))
    assert verdict.refus is None
    assert any("18 mois" in a for a in verdict.avertissements)
    juste = verifier_prolongation(_cdd(), date(2028, 3, 20), date(2026, 12, 15))
    assert not any("18 mois" in a for a in juste.avertissements)


def test_plafond_du_motif_lu_sur_la_reprise():
    fiche = _cdd(specificites_paie={"dsn_reprise": {"motif_recours": "13"}})
    verdict = verifier_prolongation(fiche, date(2028, 3, 21), date(2026, 12, 15))
    assert verdict.plafond_mois == 24
    assert verdict.avertissements == ()
    saison = _cdd(classification_conventionnelle={"motif_recours": "03"})
    assert verifier_prolongation(saison, date(2029, 1, 1), date(2026, 12, 15)).avertissements == ()


def test_avenant_apres_la_fin_dit_que_le_contrat_est_devenu_un_cdi():
    verdict = verifier_prolongation(_cdd(), date(2027, 3, 31), date(2026, 12, 28))
    assert verdict.refus is None
    assert any("L1243-11" in a and "24/12/2026" in a for a in verdict.avertissements)


def test_ecritures_de_la_prolongation_gardent_l_historique():
    fiche = _cdd(specificites_paie={"autre": 1, CLE_HISTORIQUE: _renouvele(1)})
    ecrit = ecritures_prolongation(
        fiche, date(2027, 6, 30), date(2026, 12, 15), aujourd_hui=date(2026, 12, 9)
    )
    assert ecrit["contract_end_date"] == "2027-06-30"
    historique = ecrit["specificites_paie"][CLE_HISTORIQUE]
    assert len(historique) == 2
    assert historique[-1] == {
        "evenement": "renouvellement",
        "rang": 2,
        "date_avenant": "2026-12-15",
        "ancienne_fin": "2026-12-23",
        "nouvelle_fin": "2027-06-30",
        "enregistre_le": "2026-12-09",
    }
    # Seule la clé de l'historique part : la fusion du serveur garde le reste.
    assert set(ecrit["specificites_paie"]) == {CLE_HISTORIQUE}


# --- Passer en CDI ------------------------------------------------------------


def test_passage_en_cdi_le_lendemain_de_la_fin():
    verdict = verifier_passage_cdi(_cdd(), date(2026, 12, 24))
    assert verdict.refus is None
    assert verdict.avertissements == ()


def test_passage_en_cdi_anticipe_permis():
    assert verifier_passage_cdi(_cdd(), date(2026, 12, 1)).refus is None


@pytest.mark.parametrize(
    "fiche, jour, morceau",
    [
        (_cdd(contract_type="CDI", contract_end_date=None), date(2027, 1, 1), "déjà un CDI"),
        (_cdd(contract_type="Apprentissage"), date(2027, 1, 1), "Seul un CDD"),
        (_cdd(), date(2026, 9, 21), "après le début du CDD"),
        (_cdd(employment_status="en_sortie"), date(2026, 12, 24), "départ est en cours"),
    ],
)
def test_passage_en_cdi_refuse(fiche, jour, morceau):
    verdict = verifier_passage_cdi(fiche, jour)
    assert verdict.refus and morceau in verdict.refus


def test_passage_en_cdi_apres_une_coupure_averti():
    verdict = verifier_passage_cdi(_cdd(), date(2027, 1, 4))
    assert verdict.refus is None
    assert any("24/12/2026" in a and "Nouveau contrat" in a for a in verdict.avertissements)


def test_cdd_sans_fin_passe_en_cdi():
    assert verifier_passage_cdi(_cdd(contract_end_date=None), date(2027, 1, 4)).avertissements == ()


def test_ecritures_du_passage_en_cdi():
    fiche = _cdd(specificites_paie={"dsn_reprise": {"motif_recours": "02", "date_fin_contrat": "23122026", "x": 1}})
    ecrit = ecritures_passage_cdi(fiche, date(2026, 12, 24), aujourd_hui=date(2026, 12, 9))
    assert ecrit["contract_type"] == "CDI"
    assert ecrit["contract_end_date"] is None
    assert ecrit[CHAMP_DATE_NATURE] == "2026-12-24"
    assert ecrit["specificites_paie"][CLE_HISTORIQUE] == [
        {
            "evenement": "passage_cdi",
            "date_effet": "2026-12-24",
            "ancien_type": "CDD",
            "ancienne_fin": "2026-12-23",
            "enregistre_le": "2026-12-09",
        }
    ]
    # La fin et le motif repris du cabinet étaient ceux du CDD.
    assert ecrit["specificites_paie"]["dsn_reprise"] == {"motif_recours": None, "date_fin_contrat": None}


def test_ecritures_du_passage_en_cdi_sans_reprise_ne_touchent_pas_la_reprise():
    ecrit = ecritures_passage_cdi(_cdd(), date(2026, 12, 24), aujourd_hui=date(2026, 12, 9))
    assert "dsn_reprise" not in ecrit["specificites_paie"]


# --- Passages d'année et de période de congés ------------------------------


def test_prolongation_qui_passe_le_1er_janvier_et_le_1er_juin():
    fiche = _cdd(hire_date="2026-11-02", contract_end_date="2026-12-31")
    verdict = verifier_prolongation(fiche, date(2027, 6, 30), date(2026, 12, 20))
    assert verdict.refus is None and verdict.avertissements == ()
    assert (verdict.duree_mois, verdict.duree_jours) == (7, 29)
