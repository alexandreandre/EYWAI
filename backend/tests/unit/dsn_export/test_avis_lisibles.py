"""Les avertissements de la construction de la DSN arrivent dans l'aperçu, lisibles."""
from unittest.mock import patch

import pytest

from app.modules.dsn_export.application.builder import DsnBuildError
from app.modules.dsn_export.domain.avis_lisibles import avis_lisibles
from app.modules.dsn_export.domain.settings import DsnSettings
from app.modules.exports.infrastructure import export_dsn

NOMS = {"1850575123456": "Jean Test", "2900175123456": "Anne Essai"}


def test_une_ligne_par_sujet_avec_les_noms():
    avis = [
        "Code risque inconnu pour le NIR 1850575123456 : ni sur la fiche",
        "Affiliations (bloc 70) du NIR 2900175123456 déduites",
        "Code risque inconnu pour le NIR 2900175123456 : ni sur la fiche",
        "NIR 1850575123456 : Ce CDD s'arrête avant son terme",
        "Plusieurs employeurs",
    ]
    assert avis_lisibles(avis, NOMS) == [
        "Code risque inconnu pour Jean Test, Anne Essai : ni sur la fiche",
        "Affiliations (bloc 70) de Anne Essai déduites",
        "Jean Test : Ce CDD s'arrête avant son terme",
        "Plusieurs employeurs",
    ]


def test_ce_que_la_fiche_dit_deja_n_est_pas_repete():
    avis = ["Taux PAS de type 01 sans identifiant du compte rendu DGFiP (NIR 1850575123456, saisie)"]
    assert avis_lisibles(avis, NOMS) == []


def test_un_nir_inconnu_reste_ecrit():
    assert avis_lisibles(["Code pour le NIR 1700175123456 : vide"], NOMS) == [
        "Code pour le NIR 1700175123456 : vide"
    ]


def _controle(**construction):
    salarie = {"employee": {"nir": "185057512345678", "first_name": "Jean", "last_name": "Test"}}
    with patch.object(export_dsn, "build_parsed_dsn_from_payroll", **construction), patch.object(
        export_dsn.settings_repository, "charger", return_value=DsnSettings()
    ):
        return export_dsn._controle_du_fichier(
            "soc", {}, [salarie], [salarie], "2026-10", "dsn_mensuelle_normale", essai=True, deposees=set()
        )


def test_un_refus_de_la_construction_se_dit_avec_le_nom():
    refus = DsnBuildError("Date d'embauche manquante pour NIR 1850575123456")
    assert _controle(side_effect=refus) == ([], "Date d'embauche manquante pour Jean Test")


def test_une_panne_du_controle_ne_coupe_pas_l_apercu():
    avis, refus = _controle(side_effect=RuntimeError("base injoignable"))
    assert refus is None
    assert "relancez" in avis[0]


@pytest.mark.parametrize(
    "period, connu", [("2026-11", False), ("2026-12", True), ("2026-09", True)]
)
def test_le_trimestre_sans_ancien_logiciel(period, connu):
    with patch.object(export_dsn, "lire_bascule", return_value=None):
        assert export_dsn._trimestre_connu("soc", period) is connu
