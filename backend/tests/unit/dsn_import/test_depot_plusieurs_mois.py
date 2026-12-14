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
    mm = int(mois[:2])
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
    sortie = _dsn("092026", salaire_010="733.33", pas="4.0", debut_periode="01092026")
    # La ligne de septembre s'arrête au 30 mais le salaire est proratisé par l'absence
    # de fin de mois : seul un mois civil entier compte, août ici.
    sortie = sortie.replace("S21.G00.51.002,'30092026'", "S21.G00.51.002,'10092026'")
    fiche = _fiche(aout, sortie)
    assert fiche["salaire_de_base"]["valeur"] == 2200.0
    # Un mois plus ancien que le dernier : une augmentation a pu passer depuis.
    assert fiche["salaire_de_base"]["a_verifier"] is True
    assert "dernier mois complet (08/2026)" in fiche["_salaire_motif"]


def test_sans_type_010_l_ancienne_estimation_reste():
    sans_010 = SEPTEMBRE.replace("S21.G00.51.011,'010'", "S21.G00.51.011,'017'")
    fiche = _fiche(sans_010)
    assert fiche["salaire_de_base"]["valeur"] == 2900.0
    assert fiche["salaire_de_base"]["a_verifier"] is True
    assert "brut total" in fiche["_salaire_motif"]


@pytest.mark.parametrize(
    "quotite, attendu",
    [("51.96", 11.99), ("26.00", 6.0), ("75.83", round(75.83 * 12 / 52, 2)), ("151.67", 35.0)],
)
def test_une_quotite_mensuelle_devient_des_heures_par_semaine(quotite, attendu):
    # LEWIS : 51,96 h par mois ≈ 12 h par semaine (11,99 par ×12/52, que le bulletin
    # retraduit en 51,96 h) ; MAJI : 26 h = 6 h.
    _, heures = map_temps_partiel_dsn("20" if quotite != "151.67" else "10", "10", quotite, "151.67")
    assert heures == attendu


def test_une_quotite_hebdomadaire_reste_hebdomadaire():
    assert map_temps_partiel_dsn("20", "10", "20", "35")[1] == 20.0


# --- Relecture neuve du 01/12 : contrats mêlés, prime après départ, 39 h, 003, motif ---

ENTETE = [
    "S10.G00.00.001,'CEGID'", "S10.G00.00.005,'02'",
    "S20.G00.05.001,'01'", "S20.G00.05.002,'01'",
]


def _texte(mois: str, corps: list[str], *, nom: str = "ESSAI", rue: str = "") -> str:
    lignes = [*ENTETE, f"S20.G00.05.005,'01{mois}'", "S21.G00.06.001,'123456789'",
              "S21.G00.11.001,'00011'", "S21.G00.30.001,'1800175304789'",
              f"S21.G00.30.002,'{nom}'", "S21.G00.30.004,'Jeanne'"]
    if rue:
        lignes.append(f"S21.G00.30.008,'{rue}'")
    return "\n".join(lignes + corps) + "\n"


def _contrat(debut: str, numero: str, nature: str = "01", quotite: str = "151.67") -> list[str]:
    return [f"S21.G00.40.001,'{debut}'", "S21.G00.40.002,'04'", f"S21.G00.40.007,'{nature}'",
            f"S21.G00.40.009,'{numero}'", "S21.G00.40.011,'10'", "S21.G00.40.012,'151.67'",
            f"S21.G00.40.013,'{quotite}'", "S21.G00.40.014,'10'", "S21.G00.40.017,'3248'"]


def _ligne(debut: str, fin: str, numero: str, type_: str, montant: str) -> list[str]:
    return [f"S21.G00.51.001,'{debut}'", f"S21.G00.51.002,'{fin}'", f"S21.G00.51.010,'{numero}'",
            f"S21.G00.51.011,'{type_}'", f"S21.G00.51.013,'{montant}'"]


def _versement(jour: str) -> list[str]:
    return [f"S21.G00.50.001,'{jour}'", "S21.G00.50.002,'1000.00'", "S21.G00.50.004,'900.00'"]


def test_les_lignes_d_un_autre_contrat_ne_font_pas_le_salaire():
    """Comitech, août : CDD clos le 30, apprentissage le 31 ; le parseur range tout
    le versement sous le dernier contrat lu."""
    texte = _texte("082026", [
        *_contrat("01072026", "00004", nature="02"), "S21.G00.62.001,'30082026'", "S21.G00.62.002,'031'",
        *_contrat("31082026", "00005", nature="02"),
        *_versement("31082026"),
        *_ligne("01082026", "30082026", "00004", "010", "1867.06"),
        *_ligne("01082026", "30082026", "00004", "003", "1867.06"),
        *_ligne("31082026", "31082026", "00005", "010", "32.52"),
        *_ligne("31082026", "31082026", "00005", "003", "1008.00"),
    ])
    fiche = _fiche(texte)
    assert fiche["hire_date"] == "2026-08-31"
    assert fiche["salaire_de_base"]["valeur"] == 1008.0  # jamais 1 867,06 ni 2 875,06
    assert fiche["salaire_de_base"]["a_verifier"] is True


def test_une_prime_apres_depart_n_est_pas_le_contrat_de_la_fiche():
    """LEWIS et Cartol : Quadra déclare une prime versée après le départ dans un
    « contrat » d'un jour, clos le jour même, sans salaire de base."""
    avril = _texte("042026", [
        *_contrat("01012024", "00001"), "S21.G00.62.001,'15042026'", "S21.G00.62.002,'059'",
        *_versement("30042026"), *_ligne("01042026", "15042026", "00001", "010", "1100.00"),
    ])
    mars = _texte("032026", [*_contrat("01012024", "00001"), *_versement("31032026"),
                             *_ligne("01032026", "31032026", "00001", "010", "2200.00")])
    mai = _texte("052026", [
        *_contrat("01052026", "00002"), "S21.G00.62.001,'01052026'", "S21.G00.62.002,'099'",
        *_versement("31052026"), *_ligne("01052026", "01052026", "00002", "026", "586.30"),
    ])
    parsed = parse_dsn_files([(f"f{i}.dsn", t.encode("latin-1")) for i, t in enumerate((mars, avril, mai))])
    items, _ = build_preview_items(parsed)
    (fiche,) = [it["mapped_payload"] for it in items if it["item_type"] == "employee"]
    assert fiche["hire_date"] == "2024-01-01"
    assert fiche["salaire_de_base"]["valeur"] == 2200.0
    sorties = [it["mapped_payload"] for it in items if it["item_type"] == "exit"]
    assert [s["last_working_day"] for s in sorties] == ["2026-04-15"]


def test_a_39_heures_la_ligne_des_heures_structurelles_donne_la_base_au_centime():
    # Comitech VL : 010 = 2 305,33, 018 = 288,11 → 2 017,22 (la règle des 25 % donnait 2 017,21).
    texte = _texte("092026", [
        *_contrat("01012024", "00001", quotite="169.00"), *_versement("30092026"),
        *_ligne("01092026", "30092026", "00001", "010", "2305.33"),
        *_ligne("01092026", "30092026", "00001", "018", "288.11"),
    ])
    fiche = _fiche(texte)
    assert fiche["salaire_de_base"]["valeur"] == 2017.22
    # La fiche dit que ce montant est celui de 35 h : sans cela, le bulletin le
    # redécoupait sur 39 h et sous-payait le salarié (copie de Murillon, 08/12).
    assert fiche["specificites_paie"]["salaire_hors_hs_structurelles"] is True


def test_a_39_heures_le_bulletin_retrouve_le_salaire_declare():
    """Le salaire déclaré à 39 h, relu par le moteur, redonne le même total."""
    from app.modules.payroll.engine.salaire_contractuel import (
        salaire_contractuel_total_hors_hs_mode,
        salaire_hors_hs_structurelles,
    )

    texte = _texte("092026", [
        *_contrat("01012024", "00001", quotite="169.00"), *_versement("30092026"),
        *_ligne("01092026", "30092026", "00001", "010", "2133.73"),
    ])
    fiche = _fiche(texte)
    assert fiche["salaire_de_base"]["valeur"] == 1867.06
    assert salaire_hors_hs_structurelles(fiche)
    total = salaire_contractuel_total_hors_hs_mode(fiche["salaire_de_base"]["valeur"], 39.0, 0.25)
    assert abs(total - 2133.73) < 0.02


def test_a_35_heures_le_salaire_couvre_toute_la_duree():
    texte = _texte("092026", [
        *_contrat("01012024", "00001"), *_versement("30092026"),
        *_ligne("01092026", "30092026", "00001", "010", "2100.00"),
    ])
    assert "salaire_hors_hs_structurelles" not in _fiche(texte)["specificites_paie"]


def test_un_salaire_tape_a_l_apercu_couvre_toute_la_duree():
    """Le gestionnaire qui corrige l'aperçu tape le salaire du contrat, 39 h comprises."""
    from app.modules.dsn_import.application.mapping import avec_corrections_de_l_apercu

    fiche = {
        "salaire_de_base": {"valeur": 1867.06, "type": "mensuel"},
        "specificites_paie": {"salaire_hors_hs_structurelles": True, "mutuelle": {"adhesion": True}},
    }
    corrigee = avec_corrections_de_l_apercu(fiche, {"salaire_brut": "2 200"})
    assert corrigee["salaire_de_base"]["valeur"] == 2200.0
    assert corrigee["specificites_paie"] == {"mutuelle": {"adhesion": True}}
    # Une autre correction ne touche pas au salaire, et l'aperçu d'origine reste tel quel.
    assert avec_corrections_de_l_apercu(fiche, {"job_title": "Tourneur"})["specificites_paie"][
        "salaire_hors_hs_structurelles"
    ] is True
    assert fiche["specificites_paie"]["salaire_hors_hs_structurelles"] is True


def test_le_salaire_retabli_est_plafonne_au_mois_plein():
    # Sortie le 10 : 010 = 700 pour 10 jours ; un 003 de 19 061,68 (indemnités) est plafonné.
    texte = _texte("092026", [
        *_contrat("01012024", "00001"), "S21.G00.62.001,'10092026'", "S21.G00.62.002,'059'",
        *_versement("30092026"),
        *_ligne("01092026", "10092026", "00001", "010", "700.00"),
        *_ligne("01092026", "10092026", "00001", "003", "19061.68"),
    ])
    fiche = _fiche(texte)
    assert fiche["salaire_de_base"]["valeur"] == 2100.0  # 700 × 30 / 10
    # Sorti : il ne sera plus payé, son salaire n'est pas à relire.
    assert fiche["salaire_de_base"]["a_verifier"] is False


def test_un_salaire_a_verifier_est_un_motif_de_revue_a_l_apercu():
    texte = _texte("092026", [
        *_contrat("14092026", "00001", quotite="169.00"), *_versement("30092026"),
        *_ligne("14092026", "30092026", "00001", "010", "1405.22"),
        *_ligne("14092026", "30092026", "00001", "003", "2133.73"),
    ])
    parsed = parse_dsn_files([("f.dsn", texte.encode("latin-1"))])
    items, _ = build_preview_items(parsed)
    (salarie,) = [it for it in items if it["item_type"] == "employee"]
    assert salarie["needs_review"] is True
    assert "salaire_a_verifier" in salarie["review_reasons"]


@pytest.mark.parametrize("a_rebours", [False, True])
def test_l_adresse_et_le_nom_sont_ceux_du_dernier_mois(a_rebours):
    janvier = _texte("012026", [*_contrat("01012024", "00001"), *_versement("31012026"),
                                *_ligne("01012026", "31012026", "00001", "010", "2000.00")],
                     nom="AVANT", rue="1 rue de janvier")
    septembre = _texte("092026", [*_contrat("01012024", "00001"), *_versement("30092026"),
                                  *_ligne("01092026", "30092026", "00001", "010", "2000.00")],
                       nom="APRES", rue="9 rue de septembre")
    fiche = _fiche(*((septembre, janvier) if a_rebours else (janvier, septembre)))
    assert fiche["last_name"] == "APRES"
    assert "9 rue de septembre" in str(fiche["adresse"])


def test_un_ancien_salarie_present_par_une_seule_prime_est_signale():
    """Parti avant janvier : les DSN de l'année ne le déclarent que par une prime
    versée après son départ (Cartol, MBC, Comitech, Colorplast, LEWIS)."""
    mai = _texte("052026", [
        *_contrat("01052026", "00002"), "S21.G00.62.001,'01052026'", "S21.G00.62.002,'099'",
        *_versement("31052026"), *_ligne("01052026", "01052026", "00002", "026", "586.30"),
    ])
    parsed = parse_dsn_files([("f.dsn", mai.encode("latin-1"))])
    items, _ = build_preview_items(parsed)
    (salarie,) = [it for it in items if it["item_type"] == "employee"]
    assert salarie["review_reasons"] == ["versement_apres_depart"]


def test_l_apercu_ne_modifie_pas_les_fichiers_lus_et_les_cumuls_restent_justes():
    """Relecture du 01/12 : la fusion versait tous les mois dans le premier fichier ;
    le plan des cumuls, fait après l'aperçu, lisait janvier avec l'année entière."""
    from app.modules.dsn_import.application.cumuls import plan_cumul_items

    def bruts(parsed):
        return {
            it["mapped_payload"]["period"]: it["mapped_payload"]["month_totals"]["brut"]
            for it in plan_cumul_items(parsed)
        }

    textes = (JANVIER, SEPTEMBRE)
    seul = bruts(parse_dsn_files([(f"f{i}.dsn", t.encode("latin-1")) for i, t in enumerate(textes)]))
    parsed = parse_dsn_files([(f"f{i}.dsn", t.encode("latin-1")) for i, t in enumerate(textes)])
    build_preview_items(parsed)
    build_preview_items(parsed)
    assert bruts(parsed) == seul == {"2026-01": 2900.0, "2026-09": 2900.0}


@pytest.mark.parametrize("unite", ["99", "12", "33"])
def test_une_duree_ni_en_heures_ni_en_jours_est_a_verifier(unite):
    """MAJI, 02/12 : un cadre déclaré en unité 99 (« salarié non concerné »), au forfait
    dans Martine, devenait un 35 h sans rien dire (norme S21.G00.40.011)."""
    texte = SEPTEMBRE.replace("S21.G00.40.011,'10'", f"S21.G00.40.011,'{unite}'")
    parsed = parse_dsn_files([("f.dsn", texte.encode("latin-1"))])
    items, _ = build_preview_items(parsed)
    (salarie,) = [it for it in items if it["item_type"] == "employee"]
    assert salarie["mapped_payload"]["duree_hebdomadaire"] == 35.0
    assert salarie["review_reasons"] == ["duree_a_verifier"]


@pytest.mark.parametrize("unite", ["10", "20", "21"])
def test_les_heures_et_les_forfaits_ne_sont_pas_signales(unite):
    texte = SEPTEMBRE.replace("S21.G00.40.011,'10'", f"S21.G00.40.011,'{unite}'")
    parsed = parse_dsn_files([("f.dsn", texte.encode("latin-1"))])
    items, _ = build_preview_items(parsed)
    (salarie,) = [it for it in items if it["item_type"] == "employee"]
    assert "duree_a_verifier" not in salarie["review_reasons"]
    assert salarie["mapped_payload"]["is_forfait_jour"] is (unite == "20")


def test_l_ordre_des_fichiers_deposes_ne_change_pas_les_cumuls():
    """Relecture du 02/12 : les fichiers étaient triés sur S10.G00.00.005 (essai ou réel,
    « 02 » partout) ; déposé à rebours, LEWIS cumulait septembre à 2 867 € au lieu de 24 524 €."""
    from app.modules.dsn_import.application.cumuls import plan_cumul_items

    aout = _dsn("082026", salaire_010="2000.00", pas="3.0")
    septembre = _dsn("092026", salaire_010="2000.00", pas="3.0")

    def cumuls(*textes):
        parsed = parse_dsn_files([(f"f{i}.dsn", t.encode("latin-1")) for i, t in enumerate(textes)])
        build_preview_items(parsed)
        return {
            c["mapped_payload"]["period"][:7]: c["mapped_payload"]["cumuls_document"]["cumuls"]
            for c in plan_cumul_items(parsed)
        }

    dans_l_ordre, a_rebours = cumuls(aout, septembre), cumuls(septembre, aout)
    assert dans_l_ordre == a_rebours
    assert dans_l_ordre["2026-09"] != dans_l_ordre["2026-08"]
