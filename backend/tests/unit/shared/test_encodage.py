"""Décodage des fichiers importés (hors DSN, voir test_dsn_encodage) et réparation.

Retour de l'expert-comptable du 04/12/2026 sur la copie de test de Murillon :
« MatÃ©o », « OpÃ©rateur ». Les CSV d'Excel (Windows-1252) perdaient leurs accents
à la lecture en UTF-8 avec remplacement. Noms fictifs ici.
"""

from __future__ import annotations

import pytest

from app.modules.admin_import.application.payroll_export_parser import (
    _read_csv_raw as lire_export_paie,
)
from app.modules.admin_import.application.rib_excel import _read_csv_raw
from app.shared.utils.encodage import decoder_texte, reparer_double_encodage


def test_decoder_texte_utf8_puis_repli():
    assert decoder_texte("Élodie".encode()) == "Élodie"
    assert decoder_texte(b"\xef\xbb\xbf" + "Élodie".encode()) == "Élodie"
    assert decoder_texte("Élodie – 12 €".encode("cp1252")) == "Élodie – 12 €"
    assert decoder_texte("Élodie".encode("iso-8859-15"), repli="iso-8859-15") == "Élodie"


def test_csv_bureautique_cp1252_lu_juste():
    contenu = "Nom;Prénom;IBAN\nESSAI;Hélène;FR76\n".encode("cp1252")
    lignes = _read_csv_raw(contenu)
    assert lignes[0] == ["Nom", "Prénom", "IBAN"]
    assert lignes[1][1] == "Hélène"


def test_export_de_paie_cp1252_lu_juste():
    contenu = "Matricule;Libellé;Montant\n001;Prime de périodicité;10\n".encode("cp1252")
    assert lire_export_paie(contenu)[1][1] == "Prime de périodicité"


def test_csv_utf8_lu_juste():
    contenu = "Nom;Prénom\nESSAI;Hélène\n".encode()
    assert _read_csv_raw(contenu)[1][1] == "Hélène"


@pytest.mark.parametrize(
    ("abime", "attendu"),
    [
        ("MatÃ©o", "Matéo"),
        ("OpÃ©rateur Polyvalent", "Opérateur Polyvalent"),
        ("RÃ©gleur CN", "Régleur CN"),
        ("FranÃ§ois", "François"),
        ("CÃ´te", "Côte"),
        ("HÃ©lÃšne", "Hélène"),  # « è » lu en ISO-8859-15 (0xA8 = « š »)
        ("RiviÃšre ÃŽle", "Rivière ôle"),
    ],
)
def test_reparer_double_encodage(abime, attendu):
    assert reparer_double_encodage(abime) == attendu


@pytest.mark.parametrize(
    "intact",
    ["", "Matéo", "Opérateur polyvalent", "ESSAI", "Ãlvaro", "100 €"],
)
def test_reparer_double_encodage_ne_touche_pas_au_texte_juste(intact):
    """Rien à réparer, ou réparation impossible : `None`, la valeur reste."""
    assert reparer_double_encodage(intact) is None
