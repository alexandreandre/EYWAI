"""Sortie déclarée en cours d'année, import de plusieurs mois ensemble (essai réel du 01/12).

Le contrat de janvier ne porte pas la fin déclarée en février : la sortie se lit
sur le dernier contrat déclaré. Un salarié réembauché ensuite n'est pas sorti.
DSN synthétiques, aucun nom réel.
"""

from app.modules.dsn_import.application.mapping import build_preview_items
from app.modules.dsn_import.domain.parser import parse_dsn_files
from tests.unit.dsn_import.dsn_synthetique import SIREN_C, Paie, Salarie, dsn, nir_fictif

SALARIE = Salarie(nir_fictif("2900175000001"), "FICTIF", "Anne")


def _mois(mois: int, *, fin: str | None = None) -> tuple[str, bytes]:
    texte = dsn(SIREN_C, "00011", 2026, mois, [(SALARIE, Paie(brut=2000.0, net_fiscal=1560.0))]).decode()
    if fin:
        texte += f"\nS21.G00.62.001,'{fin}'\nS21.G00.62.002,'059'"
    return (f"2026-{mois:02d}.dsn", texte.encode())


def _sorties(fichiers):
    items, _ = build_preview_items(parse_dsn_files(fichiers))
    return [it for it in items if it["item_type"] == "exit"]


def test_fin_declaree_en_fevrier_importee_avec_janvier():
    sorties = _sorties([_mois(1), _mois(2, fin="15022026")])
    assert len(sorties) == 1
    assert sorties[0]["mapped_payload"]["last_working_day"] == "2026-02-15"


def test_ordre_des_fichiers_sans_effet():
    assert len(_sorties([_mois(2, fin="15022026"), _mois(1)])) == 1


def test_fin_puis_nouveau_contrat_pas_de_sortie():
    assert _sorties([_mois(1, fin="31012026"), _mois(2)]) == []


def test_un_seul_mois_avec_fin_comme_avant():
    assert len(_sorties([_mois(3, fin="20032026")])) == 1
