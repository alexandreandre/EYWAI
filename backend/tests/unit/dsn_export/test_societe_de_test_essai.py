"""Une société de test ne produit que des fichiers d'essai (S10.G00.00.005 = 01).

DSN mensuelle comme signalement (arrêt, fin de contrat) : quel que soit le choix
de l'appelant, le fichier d'une société de test est un fichier d'essai. La règle
se pose là où la société est lue (aperçu, génération, signalements) et encore dans
les deux générateurs, qui reçoivent la ligne `companies`.
"""

from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from app.modules.dsn_export.application.builder import build_parsed_dsn_from_payroll
from app.modules.dsn_export.application.signalement_builder import construire_signalement
from app.modules.dsn_export.domain.etat_conformite import message_non_deposable
from app.modules.dsn_export.domain.societe_de_test import (
    AVERTISSEMENT_SOCIETE_DE_TEST,
    essai_impose,
)
from app.modules.dsn_export.domain.writer import encode_dsn_bytes
from app.modules.exports.application import service
from app.modules.exports.application import signalements
from app.modules.exports.infrastructure.export_dsn import check_dsn_data
from app.modules.exports.schemas.requests import ExportGenerateRequest
from tests.unit.dsn_export.test_builder_versement import BULLETIN, SALARIE, SOCIETE
from tests.unit.dsn_export.test_signalement_builder import (
    REGLAGES,
    SALARIE as SALARIE_ARRET,
    SOCIETE as SOCIETE_ARRET,
    _signalement,
)

pytestmark = pytest.mark.unit

DE_TEST = {"societe_de_test": True}


def _code_envoi(contenu: str) -> str:
    ligne = next(l for l in contenu.splitlines() if l.startswith("S10.G00.00.005"))
    return ligne.split(",", 1)[1].strip("'")


@pytest.mark.parametrize(
    ("societe", "essai", "attendu"),
    [({}, False, False), ({}, True, True), (DE_TEST, False, True), (DE_TEST, True, True),
     (None, False, False), ({"societe_de_test": False}, False, False)],
)
def test_essai_impose(societe, essai, attendu):
    assert essai_impose(societe, essai) is attendu


# ----- Les deux générateurs -----


def _mensuelle(societe: dict, essai: bool) -> str:
    fichier, _ = build_parsed_dsn_from_payroll(
        societe, [{"employee": SALARIE, "payslip_data": BULLETIN}], "2026-10", essai=essai
    )
    return encode_dsn_bytes(fichier).decode("iso-8859-15")


def test_la_dsn_mensuelle_d_une_societe_de_test_est_un_essai_meme_demandee_reelle():
    assert _code_envoi(_mensuelle({**SOCIETE, **DE_TEST}, essai=False)) == "01"
    assert _code_envoi(_mensuelle(SOCIETE, essai=False)) == "02"


def test_le_signalement_d_une_societe_de_test_est_un_essai_meme_demande_reel():
    def code(societe):
        return _code_envoi(construire_signalement(
            societe, SALARIE_ARRET, _signalement(), settings=REGLAGES, essai=False,
            constitue_le=date(2026, 10, 7),
        ))

    assert code({**SOCIETE_ARRET, **DE_TEST}) == "01"
    assert code(SOCIETE_ARRET) == "02"


# ----- Aperçu de la DSN : le verrou du réel ne s'applique pas, l'écran le dit -----


SOCIETE_CONTROLES = {"siret": "73282932000074", "code_naf": "2229A",
                     "address": {"rue": "1 rue", "ville": "Lyon", "code_postal": "69000"}}


def test_l_apercu_d_une_societe_de_test_dit_fichier_d_essai_et_passe_le_verrou():
    anomalies, avertissements = check_dsn_data(
        "c", "2026-10", [], {**SOCIETE_CONTROLES, **DE_TEST}, essai=False
    )
    assert [a for a in anomalies if a["message"] == message_non_deposable()] == []
    assert AVERTISSEMENT_SOCIETE_DE_TEST in avertissements


# ----- Génération de la DSN mensuelle : nom, historique, aucun suivi de dépôt -----


APERCU = {"period": "2026-10", "dsn_type": "dsn_mensuelle_normale", "nombre_salaries": 0,
          "masse_salariale_brute": 0, "total_net_imposable": 0,
          "anomalies": [], "warnings": [], "can_generate": True}
TOTAUX = {"nombre_salaries": 0, "masse_salariale_brute": 0, "total_charges": 0,
          "total_net_imposable": 0, "total_pas": 0}


def test_la_generation_d_une_societe_de_test_sort_un_essai_sans_suivi_de_depot():
    requete = ExportGenerateRequest(export_type="dsn_mensuelle", period="2026-10", filters={})
    with patch.object(service.providers, "preview_dsn", return_value=APERCU) as apercu, \
         patch.object(service.providers, "generate_dsn_xml", return_value=b"S10") as fichier, \
         patch.object(service, "upload_export_file", side_effect=lambda b, chemin, *a: chemin), \
         patch.object(service, "create_signed_url", return_value="https://lien"), \
         patch.object(service.providers, "get_company_data", return_value={"siret": "1", **DE_TEST}), \
         patch.object(service.providers, "get_dsn_employees_data", return_value=([], TOTAUX)), \
         patch.object(service.commands, "record_export_history", return_value="exp-1") as historique, \
         patch.object(service, "_record_dsn_transmission") as suivi:
        reponse = service._generate_dsn("co-1", "user-1", "RH", requete)

    assert apercu.call_args.kwargs["essai"] is True
    assert fichier.call_args.kwargs["essai"] is True
    assert reponse.files[0].filename.startswith("dsn_essai_mensuelle_2026_10")
    (ligne,), _ = historique.call_args
    assert ligne["parameters"]["essai"] is True
    suivi.assert_not_called()
    assert reponse.message_teletransmission.startswith("Société de test : fichier d'essai.")


# ----- Signalements : générés et montrés en essai, inscrits comme tels -----


def test_le_signalement_reel_d_une_societe_de_test_est_genere_en_essai(monkeypatch):
    monkeypatch.setattr(signalements.marque, "est_societe_de_test", lambda _c: True)
    parametres = {"nature": "04", "debut": "2026-10-05", "essai": True}
    with patch.object(signalements, "_construire", return_value=("S10", date(2026, 10, 11), parametres)) as construit, \
         patch.object(signalements, "_ranger", return_value={"message": "m"}) as range_:
        signalements.generer("c1", "u1", employee_id="e1", nature="04", debut="2026-10-05", essai=False)
    assert construit.call_args.kwargs["essai"] is True
    assert range_.call_args.kwargs["essai"] is True


def test_l_apercu_d_un_signalement_d_une_societe_de_test_est_un_essai(monkeypatch):
    monkeypatch.setattr(signalements.marque, "est_societe_de_test", lambda _c: True)
    with patch.object(signalements, "_construire",
                      return_value=("S10.G00.00.005,'01'\r\n", date(2026, 10, 11), {})) as construit:
        resultat = signalements.apercu("c1", employee_id="e1", nature="04", debut="2026-10-05")
    assert construit.call_args.kwargs["essai"] is True
    assert resultat["essai"] is True


def test_une_vraie_societe_garde_le_choix_de_l_appelant(monkeypatch):
    monkeypatch.setattr(signalements.marque, "est_societe_de_test", lambda _c: False)
    with patch.object(signalements, "_construire",
                      return_value=("S10.G00.00.005,'02'\r\n", date(2026, 10, 11), {})) as construit:
        signalements.apercu("c1", employee_id="e1", nature="04", debut="2026-10-05")
    assert construit.call_args.kwargs["essai"] is False
