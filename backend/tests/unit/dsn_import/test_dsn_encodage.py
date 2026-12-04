"""Un fichier DSN écrit en UTF-8 se lit en UTF-8 (04/12).

Le dépôt de l'expert-comptable était en UTF-8 : lu en ISO-8859-15 (qui décode
n'importe quels octets sans erreur), « é » devenait « Ã© » dans 16 fiches sur
20, et la clé de stockage du PDF de 3 salariés faisait échouer leur bulletin.
Un fichier en ISO-8859-15 (la norme) se lit toujours comme avant. Données
fictives.
"""

from pathlib import Path

import pytest

from app.modules.dsn_import.domain.parser import decode_dsn_bytes, parse_dsn_content

pytestmark = pytest.mark.unit

FIXTURES = Path(__file__).parent / "fixtures"


def _dsn(prenom: str, encodage: str, bom: bool = False) -> bytes:
    contenu = (FIXTURES / "sample_dsn_mars.txt").read_text(encoding="iso-8859-15")
    contenu = contenu.replace("S21.G00.30.002,'Jean'", f"S21.G00.30.002,'{prenom}'")
    octets = contenu.encode(encodage)
    return (b"\xef\xbb\xbf" + octets) if bom else octets


@pytest.mark.parametrize("encodage,bom", [("utf-8", False), ("utf-8", True), ("iso-8859-15", False)])
def test_le_prenom_accentue_se_lit_juste(encodage, bom):
    assert "S21.G00.30.002,'Jean'" in (FIXTURES / "sample_dsn_mars.txt").read_text(encoding="iso-8859-15")
    dsn = parse_dsn_content(_dsn("Matéo", encodage, bom))
    assert dsn.etablissement.individus[0].prenom == "Matéo"


def test_decodage():
    assert decode_dsn_bytes("Héloïse".encode("utf-8")) == "Héloïse"
    assert decode_dsn_bytes("Héloïse".encode("iso-8859-15")) == "Héloïse"
    assert decode_dsn_bytes("Euro €".encode("iso-8859-15")) == "Euro €"
    assert decode_dsn_bytes(b"ASCII seul") == "ASCII seul"
