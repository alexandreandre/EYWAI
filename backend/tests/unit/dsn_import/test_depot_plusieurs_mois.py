"""Dépôt de plusieurs mois de DSN : la fiche se remplit avec le dernier contrat (02/12/2026).

Relecture du 01/12, sur les DSN réelles de janvier à septembre du cabinet : la
fiche prenait le contrat de janvier (salaire de LEWIS faux 36 fois sur 41, taux
d'impôt, type et fin de contrat de Cartol), et le salaire de base était le brut
total du mois. Un temps partiel de 51,96 h par mois devenait 51,96 h par semaine.
"""

import pytest

from app.modules.dsn_import.application.mapping import build_preview_items
from app.modules.dsn_import.domain.normalize import map_temps_partiel_dsn
from app.modules.dsn_import.domain.parser import parse_dsn_files

SIRET = "12345678900011"


def _dsn(mois: str, *, salaire_010: str, pas: str, type_pas: str = "01", nature: str = "01",
         fin: str = "", quotite: str = "151.67", debut_contrat: str = "01012024",
         debut_periode: str = "", retabli: str = "", numero: str = "00001") -> str:
    """Une DSN mensuelle d'un salarié ; `mois` au format MMAAAA."""
    mm, aaaa = int(mois[:2]), int(mois[2:])
    dernier_jour = {2: 28, 4: 30, 6: 30, 9: 30, 11: 30}.get(mm, 31)
    debut = debut_periode or f"01{mois}"
    lignes = [
        "S10.G00.00.001,'CEGID'", "S10.G00.00.005,'02'",
        "S20.G00.05.001,'01'", "S20.G00.05.002,'01'", f"S20.G00.05.005,'01{mois}'",
        "S21.G00.06.001,'123456789'", "S21.G00.11.001,'00011'",
        "S21.G00.30.001,'1800175304789'", "S21.G00.30.002,'ESSAI'", "S21.G00.30.004,'Jeanne'",
        f"S21.G00.40.001,'{debut_contrat}'", "S21.G00.40.002,'04'", f"S21.G00.40.007,'{nature}'",
        f"S21.G00.40.009,'{numero}'",
    ]
    if fin:
        lignes.append(f"S21.G00.40.010,'{fin}'")
    lignes += [
        "S21.G00.40.011,'10'", "S21.G00.40.012,'151.67'", f"S21.G00.40.013,'{quotite}'",
        "S21.G00.40.014,'10'", "S21.G00.40.017,'3248'",
        f"S21.G00.50.001,'{dernier_jour}{mois}'", "S21.G00.50.002,'1900.00'", "S21.G00.50.004,'1800.00'",
        f"S21.G00.50.006,'{pas}'", f"S21.G00.50.007,'{type_pas}'", "S21.G00.50.009,'50.00'",
        # Le brut total du mois porte une prime : ce n'est pas le salaire de base.
        f"S21.G00.51.001,'{debut}'", f"S21.G00.51.002,'{dernier_jour}{mois}'",
        f"S21.G00.51.010,'{numero}'", "S21.G00.51.011,'001'", "S21.G00.51.013,'2900.00'",
        f"S21.G00.51.001,'{debut}'", f"S21.G00.51.002,'{dernier_jour}{mois}'",
        f"S21.G00.51.010,'{numero}'", "S21.G00.51.011,'010'", f"S21.G00.51.013,'{salaire_010}'",
    ]
    if retabli:
        lignes += [
            f"S21.G00.51.001,'{debut}'", f"S21.G00.51.002,'{dernier_jour}{mois}'",
            f"S21.G00.51.010,'{numero}'", "S21.G00.51.011,'003'", f"S21.G00.51.013,'{retabli}'",
        ]
    return "\n".join(lignes) + "\n"


def _fiche(*dsn_textes: str) -> dict:
    parsed = parse_dsn_files(
        [(f"f{i}.dsn", t.encode("latin-1")) for i, t in enumerate(dsn_textes)]
    )
    items, _ = build_preview_items(parsed)
    (fiche,) = [it["mapped_payload"] for it in items if it["item_type"] == "employee"]
    return fiche


JANVIER = _dsn("012026", salaire_010="2000.00", pas="3.0", nature="02", fin="31032026")
SEPTEMBRE = _dsn("092026", salaire_010="2200.00", pas="4.0", nature="01", numero="00002")


@pytest.mark.parametrize("ordre", [(JANVIER, SEPTEMBRE), (SEPTEMBRE, JANVIER)], ids=["dans l'ordre", "à rebours"])
def test_la_fiche_prend_le_dernier_contrat_quel_que_soit_l_ordre_du_depot(ordre):
    fiche = _fiche(*ordre)
    assert fiche["salaire_de_base"]["valeur"] == 2200.0
    assert fiche["salaire_de_base"]["a_verifier"] is False
    assert fiche["specificites_paie"]["prelevement_a_la_source"]["taux"] == 4.0
    assert fiche["contract_type"] == "CDI"
    assert fiche["contract_end_date"] is None


def test_le_salaire_de_base_est_le_type_010_pas_le_brut_du_mois():
    fiche = _fiche(SEPTEMBRE)
    assert fiche["salaire_de_base"]["valeur"] == 2200.0  # et non 2 900 (prime comprise)


def test_a_39_heures_la_base_reste_celle_de_35_heures():
    # Colorplast, septembre : 010 = 2 713,70 pour 169 h ; la fiche porte 2 374,55.
    fiche = _fiche(_dsn("092026", salaire_010="2713.70", pas="0", quotite="169.00"))
    assert fiche["salaire_de_base"]["valeur"] == 2374.55
    assert fiche["duree_hebdomadaire"] == 39.0


def test_entree_en_cours_du_dernier_mois_salaire_retabli_a_verifier():
    # Colorplast, entrée le 14/09 : 010 proratisé 1 405,22 ; rétabli 2 133,73 ; fiche 1 867,06.
    fiche = _fiche(
        _dsn("092026", salaire_010="1405.22", pas="0", quotite="169.00",
             debut_contrat="14092026", debut_periode="14092026", retabli="2133.73")
    )
    assert fiche["salaire_de_base"]["valeur"] == 1867.06
    assert fiche["salaire_de_base"]["a_verifier"] is True


def test_le_dernier_mois_incomplet_cede_au_dernier_mois_complet_du_meme_contrat():
    aout = _dsn("082026", salaire_010="2200.00", pas="4.0")
    sortie = _dsn("092026", salaire_010="733.33", pas="4.0", fin="10092026",
                  debut_periode="01092026")
    # La ligne de septembre s'arrête au 30 mais le salaire est proratisé par l'absence
    # de fin de mois : seul un mois civil entier compte, août ici.
    sortie = sortie.replace("S21.G00.51.002,'30092026'", "S21.G00.51.002,'10092026'")
    fiche = _fiche(aout, sortie)
    assert fiche["salaire_de_base"]["valeur"] == 2200.0
    assert fiche["salaire_de_base"]["a_verifier"] is False


def test_sans_type_010_l_ancienne_estimation_reste():
    sans_010 = SEPTEMBRE.replace("S21.G00.51.011,'010'", "S21.G00.51.011,'017'")
    fiche = _fiche(sans_010)
    assert fiche["salaire_de_base"]["valeur"] == 2900.0


@pytest.mark.parametrize(
    "quotite, attendu",
    [("51.96", 11.99), ("26.00", 6.0), ("75.83", round(75.83 * 12 / 52, 2)), ("151.67", 35.0)],
)
def test_une_quotite_mensuelle_devient_des_heures_par_semaine(quotite, attendu):
    # LEWIS : 51,96 h par mois = 12 h par semaine (la fiche le dit) ; MAJI : 26 h = 6 h.
    _, heures = map_temps_partiel_dsn("20" if quotite != "151.67" else "10", "10", quotite, "151.67")
    assert heures == attendu


def test_une_quotite_hebdomadaire_reste_hebdomadaire():
    assert map_temps_partiel_dsn("20", "10", "20", "35")[1] == 20.0
