"""La part employeur de la mutuelle et de la prévoyance, lue dans la DSN (02/12/2026).

La DSN ne donne que le total de chaque contrat (bloc S21.G00.81, code 059), mais elle
déclare aussi :
  - l'assiette du forfait social à 8 % (base S21.G00.78 « 05 », cotisation 81 « 071 ») :
    les contributions patronales de prévoyance complémentaire, santé comprise (CSS
    L137-16, Légifrance) ;
  - le composant S21.G00.79 « 04 » de la base brute (« contributions patronales destinées
    au financement des prestations de prévoyance complémentaire », dsnpower), que Quadra
    remplit selon la société : la mutuelle seule (Mont-Blanc, Comitech, Colorplast), la
    prévoyance seule (LEWIS) ou les deux (Cartol, MAJI).

Mesure sur les DSN de janvier à septembre des six sociétés : l'assiette à 8 % redonne la
part employeur des fiches (mutuelle + prévoyance) pour 226 salariés sur 237, les autres
étant des mois d'absence ou de régularisation. Avant : moitié de la formule de base à
l'employeur, faux pour Mont-Blanc (l'employeur paie toute la formule isolé, 46,86 €) et
prévoyance partagée par moitié, fausse pour les cadres de MAJI (tout à l'employeur).
"""

from app.modules.dsn_import.application.cumuls import plan_cumul_items
from app.modules.dsn_import.application.mapping import build_preview_items
from app.modules.dsn_import.domain.declarations import retenir_les_declarations
from app.modules.dsn_import.domain.parser import parse_dsn_files
from app.modules.dsn_import.domain.psc import PREVOYANCE_TOTAL_PARTAGE, RETRAITE_SUPPLEMENTAIRE_ECARTEE
from app.modules.dsn_import.domain.validation import validate_parsed_dsn

NIRS = ["1800175304789", "2800575000002", "1750275000003", "2850375000004", "1900475000005"]


def _salarie(i: int, mois: str, *, base: float, mutuelle: float, prevoyance: float, c04: float,
             employeur: float | None, retraite: float = 0.0, c05: float = 0.0, statut: str = "06",
             tranche_b: float | None = None) -> list[str]:
    """Un salarié : affiliation santé (1, forfait) et prévoyance (2, tranche A), montants 059,
    composant 04 de la base brute et assiette du forfait social à 8 % (`employeur`)."""
    dernier = {2: 28, 4: 30, 6: 30, 9: 30, 11: 30}.get(int(mois[:2]), 31)
    lignes = [
        f"S21.G00.30.001,'{NIRS[i]}'", f"S21.G00.30.002,'ESSAI{i}'", f"S21.G00.30.004,'P{i}'",
        "S21.G00.40.001,'01012024'", f"S21.G00.40.002,'{statut}'", "S21.G00.40.007,'01'",
        f"S21.G00.40.009,'0000{i}'", "S21.G00.40.011,'10'", "S21.G00.40.012,'151.67'",
        "S21.G00.40.013,'151.67'", "S21.G00.40.014,'10'", "S21.G00.40.017,'0292'",
        "S21.G00.70.004,'ISO'", "S21.G00.70.005,'01'", "S21.G00.70.012,'1'", "S21.G00.70.013,'1'",
        "S21.G00.70.004,'PREV'", "S21.G00.70.005,'00'", "S21.G00.70.012,'2'", "S21.G00.70.013,'2'",
    ]
    if retraite:
        lignes += ["S21.G00.70.004,'RETSUP'", "S21.G00.70.005,'00'", "S21.G00.70.012,'3'", "S21.G00.70.013,'3'"]
    lignes += [
        f"S21.G00.50.001,'{dernier}{mois}'", f"S21.G00.50.002,'{base:.2f}'", f"S21.G00.50.004,'{base * 0.78:.2f}'",
        "S21.G00.50.006,'2.0'", "S21.G00.50.007,'01'", "S21.G00.50.009,'20.00'",
        f"S21.G00.51.001,'01{mois}'", f"S21.G00.51.002,'{dernier}{mois}'", f"S21.G00.51.010,'0000{i}'",
        "S21.G00.51.011,'001'", f"S21.G00.51.013,'{base:.2f}'",
        f"S21.G00.51.001,'01{mois}'", f"S21.G00.51.002,'{dernier}{mois}'", f"S21.G00.51.010,'0000{i}'",
        "S21.G00.51.011,'010'", f"S21.G00.51.013,'{base:.2f}'",
        "S21.G00.78.001,'03'", f"S21.G00.78.002,'01{mois}'", f"S21.G00.78.003,'{dernier}{mois}'", f"S21.G00.78.004,'{base:.2f}'",
        "S21.G00.79.001,'04'", f"S21.G00.79.004,'{c04:.2f}'",
    ]
    if c05:
        lignes += ["S21.G00.79.001,'05'", f"S21.G00.79.004,'{c05:.2f}'"]
    if employeur is not None:
        lignes += [
            "S21.G00.78.001,'05'", f"S21.G00.78.002,'01{mois}'", f"S21.G00.78.003,'{dernier}{mois}'",
            f"S21.G00.78.004,'{employeur + c05:.2f}'",
            "S21.G00.81.001,'071'", f"S21.G00.81.003,'{employeur:.2f}'", f"S21.G00.81.004,'{employeur * 0.08:.2f}'",
        ]
        if c05:
            lignes += ["S21.G00.81.001,'071'", f"S21.G00.81.003,'{c05:.2f}'", f"S21.G00.81.004,'{c05 * 0.20:.2f}'"]
    lignes += [
        "S21.G00.78.001,'31'", f"S21.G00.78.002,'01{mois}'", f"S21.G00.78.003,'{dernier}{mois}'",
        "S21.G00.78.004,'0.00'", "S21.G00.78.005,'1'",
        "S21.G00.79.001,'20'", f"S21.G00.79.004,'{mutuelle:.2f}'",
        "S21.G00.81.001,'059'", f"S21.G00.81.004,'{mutuelle:.2f}'",
    ]
    if prevoyance:
        lignes += [
            "S21.G00.78.001,'31'", f"S21.G00.78.002,'01{mois}'", f"S21.G00.78.003,'{dernier}{mois}'",
            "S21.G00.78.004,'0.00'", "S21.G00.78.005,'2'",
            "S21.G00.79.001,'11'", f"S21.G00.79.004,'{min(base, 4005.0):.2f}'",
            "S21.G00.79.001,'13'", f"S21.G00.79.004,'{max(0.0, base - 4005.0) if tranche_b is None else tranche_b:.2f}'",
            "S21.G00.81.001,'059'", f"S21.G00.81.004,'{prevoyance:.2f}'",
        ]
    if retraite:
        lignes += [
            "S21.G00.78.001,'31'", f"S21.G00.78.002,'01{mois}'", f"S21.G00.78.003,'{dernier}{mois}'",
            "S21.G00.78.004,'0.00'", "S21.G00.78.005,'3'",
            "S21.G00.79.001,'11'", "S21.G00.79.004,'4005.00'",
            "S21.G00.81.001,'059'", f"S21.G00.81.004,'{retraite:.2f}'",
        ]
    return lignes


def _dsn(mois: str, salaries: list[list[str]]) -> str:
    entete = [
        "S10.G00.00.001,'CEGID'", "S10.G00.00.005,'02'",
        "S20.G00.05.001,'01'", "S20.G00.05.002,'01'", f"S20.G00.05.005,'01{mois}'",
        "S21.G00.06.001,'123456789'", "S21.G00.11.001,'00011'",
        "S21.G00.15.001,'CONTRAT-SANTE'", "S21.G00.15.002,'AGGEEV'", "S21.G00.15.004,'01'", "S21.G00.15.005,'1'",
        "S21.G00.15.001,'CONTRAT-PREV'", "S21.G00.15.002,'AGGEEV'", "S21.G00.15.004,'01'", "S21.G00.15.005,'2'",
        "S21.G00.15.001,'CONTRAT-RETSUP'", "S21.G00.15.002,'ALMRS1'", "S21.G00.15.004,'01'", "S21.G00.15.005,'3'",
    ]
    return "\n".join(entete + [l for s in salaries for l in s]) + "\n"


def _apercu(*fichiers: str):
    """Rejeu dans l'ordre du serveur (`_parse_and_stage`)."""
    parsed = parse_dsn_files([(f"{i}.dsn", t.encode("latin-1")) for i, t in enumerate(fichiers)])
    retenir_les_declarations(parsed)
    validate_parsed_dsn(parsed)
    items, _ = build_preview_items(parsed)
    plan_cumul_items(parsed)
    return [it["mapped_payload"] for it in items if it["item_type"] == "employee"]


def _mutuelle(fiche) -> tuple[float, float]:
    (ligne,) = fiche["specificites_paie"]["mutuelle"]["lignes_specifiques"]
    return ligne["montant_salarial"], ligne["montant_patronal"]


def _prevoyance(fiche, base: float) -> tuple[float, float]:
    (ligne,) = fiche["specificites_paie"]["prevoyance"]["lignes_specifiques"]
    return round(ligne["salarial"] * base, 2), round(ligne["patronal"] * base, 2)


def _avertissements(fiche) -> list[str]:
    return fiche.get("_psc_meta", {}).get("warnings") or []


BASES = (2000.0, 2200.0, 2400.0)


def test_mont_blanc_le_composant_04_est_la_mutuelle_l_employeur_paie_toute_la_formule():
    """Mont-Blanc : formule isolé 46,86 € payée par l'employeur, prévoyance 0,50 % / 0,50 %.
    Avant : 23,43 € de retenue au salarié (moitié de la formule)."""
    salaries = [
        _salarie(i, "092026", base=b, mutuelle=46.86, prevoyance=round(b * 0.01, 2), c04=46.86,
                 employeur=round(46.86 + b * 0.005, 2))
        for i, b in enumerate(BASES)
    ]
    fiches = _apercu(_dsn("092026", salaries))
    assert [_mutuelle(f) for f in fiches] == [(0.0, 46.86)] * 3
    assert [_prevoyance(f, b) for f, b in zip(fiches, BASES)] == [(10.0, 10.0), (11.0, 11.0), (12.0, 12.0)]
    assert all(PREVOYANCE_TOTAL_PARTAGE not in _avertissements(f) for f in fiches)
    assert all(not f["specificites_paie"]["mutuelle"]["lignes_specifiques"][0].get("repartition_estimee") for f in fiches)


def test_lewis_le_composant_04_est_la_prevoyance_la_mutuelle_est_le_reste_de_l_assiette():
    """LEWIS : le composant 04 porte la prévoyance (moitié de 1,46 %). Ici l'employeur paie
    70,00 € de la mutuelle de 116,06 € : la règle de la moitié en donnait 58,03."""
    salaries = [
        _salarie(i, "092026", base=b, mutuelle=116.06, prevoyance=round(b * 0.0146, 2), c04=round(b * 0.0073, 2),
                 employeur=round(70.00 + b * 0.0073, 2))
        for i, b in enumerate(BASES)
    ]
    fiches = _apercu(_dsn("092026", salaries))
    assert [_mutuelle(f) for f in fiches] == [(46.06, 70.0)] * 3
    assert [_prevoyance(f, b) for f, b in zip(fiches, BASES)] == [(14.6, 14.6), (16.06, 16.06), (17.52, 17.52)]


def test_maji_cadres_le_composant_04_porte_les_deux_la_prevoyance_est_toute_a_l_employeur():
    """MAJI : le composant 04 égale l'assiette (mutuelle + prévoyance). La mutuelle garde la
    règle de la formule de base ; la prévoyance cadre (1,69 % de la tranche A) est toute à
    l'employeur. Avant : partagée par moitié."""
    salaries = [
        _salarie(i, "092026", base=b, mutuelle=60.00, prevoyance=round(b * 0.0169, 2),
                 c04=round(30.00 + b * 0.0169, 2), employeur=round(30.00 + b * 0.0169, 2), statut="04")
        for i, b in enumerate(BASES)
    ]
    fiches = _apercu(_dsn("092026", salaries))
    assert [_mutuelle(f) for f in fiches] == [(30.0, 30.0)] * 3
    assert [_prevoyance(f, b) for f, b in zip(fiches, BASES)] == [(0.0, 33.8), (0.0, 37.18), (0.0, 40.56)]


def test_sans_forfait_social_la_regle_de_la_formule_de_base_reste():
    """Une société qui ne déclare pas l'assiette du forfait social : rien n'est déduit."""
    salaries = [
        _salarie(i, "092026", base=b, mutuelle=46.86, prevoyance=round(b * 0.01, 2), c04=46.86, employeur=None)
        for i, b in enumerate(BASES)
    ]
    fiches = _apercu(_dsn("092026", salaries))
    assert [_mutuelle(f) for f in fiches] == [(23.43, 23.43)] * 3
    assert all(PREVOYANCE_TOTAL_PARTAGE in _avertissements(f) for f in fiches)


def test_un_seul_salarie_sans_prevoyance_l_assiette_est_la_part_employeur_de_la_mutuelle():
    """Sans prévoyance, l'assiette à 8 % est la part employeur de la mutuelle, quelle que soit
    la société (Cartol, salariés absents tout le mois : 29,63 € sur 59,27 €)."""
    fiches = _apercu(_dsn("092026", [
        _salarie(0, "092026", base=2047.54, mutuelle=59.27, prevoyance=0.0, c04=29.63, employeur=29.63),
    ]))
    assert _mutuelle(fiches[0]) == (29.64, 29.63)


def test_comitech_la_retraite_supplementaire_n_est_ni_la_mutuelle_ni_la_prevoyance():
    """Comitech, cadres : un troisième contrat à 5 % de la tranche A (200,26 €), dont la part
    employeur est le composant 05 (100,13 €). Il était ajouté à la mutuelle : 356,85 € au
    lieu de 156,59 €."""
    salaries = [
        _salarie(i, "092026", base=b, mutuelle=156.59, prevoyance=round(b * 0.0219, 2), c04=29.23,
                 employeur=round(29.23 + b * 0.01825, 2), retraite=200.26, c05=100.13, statut="04")
        for i, b in enumerate((3500.0, 3750.0))
    ]
    fiches = _apercu(_dsn("092026", salaries))
    assert [_mutuelle(f) for f in fiches] == [(127.36, 29.23)] * 2
    assert all(any(RETRAITE_SUPPLEMENTAIRE_ECARTEE[:40] in a for a in _avertissements(f)) for f in fiches)


def test_un_mois_de_regularisation_ne_donne_pas_le_taux_de_prevoyance():
    """Cartol D.G., septembre : 2,144 % au lieu de 2,31 %, avec la marque d'une régularisation
    de plafond (0,60 € de tranche B sous le plafond). Le taux est celui du mois d'avant."""
    def mois(m: str, taux: float, tranche_b: float | None = None) -> str:
        b = 3244.48
        return _dsn(m, [_salarie(0, m, base=b, mutuelle=0.0, prevoyance=round(b * taux, 2), c04=round(b * taux / 2, 2),
                                 employeur=None, tranche_b=tranche_b)])
    fiche = _apercu(mois("072026", 0.0231), mois("082026", 0.0231), mois("092026", 0.02144, tranche_b=0.60))[0]
    (ligne,) = fiche["specificites_paie"]["prevoyance"]["lignes_specifiques"]
    assert round(ligne["salarial"] + ligne["patronal"], 4) == 0.0231


def test_cadre_au_dela_du_plafond_taux_par_tranche_tires_des_collegues():
    """MAJI : prévoyance cadre 0 % / 1,69 % en tranche A, 1,206 % / 0,804 % en tranche B.
    Deux cadres sous le plafond donnent la tranche A ; le cadre au-delà en déduit la B.
    Avant : un seul taux sur le brut, juste pour le salaire du mois seulement."""
    def cadre(i: int, b: float) -> list[str]:
        ta, tb = min(b, 4005.0), max(0.0, b - 4005.0)
        sal, pat = round(tb * 0.01206, 2), round(ta * 0.0169 + tb * 0.00804, 2)
        return _salarie(i, "092026", base=b, mutuelle=60.00, prevoyance=round(sal + pat, 2),
                        c04=round(30.00 + pat, 2), employeur=round(30.00 + pat, 2), statut="04")
    fiches = _apercu(_dsn("092026", [cadre(0, 3000.0), cadre(1, 3500.0), cadre(2, 6666.66)]))
    lignes = fiches[2]["specificites_paie"]["prevoyance"]["lignes_specifiques"]
    assert [(l["base"], round(l["salarial"], 5), round(l["patronal"], 5)) for l in lignes] == [
        ("brut_plafonne", 0.0, 0.0169), ("tranche_2", 0.01206, 0.00804)]
    assert not any("tranche" in a for a in _avertissements(fiches[2]))


def test_cadre_au_dela_du_plafond_sans_collegue_est_signale():
    """LEWIS : un seul cadre, au-delà du plafond : rien pour tirer la tranche A, signalé."""
    from app.modules.dsn_import.domain.psc import PREVOYANCE_TRANCHES_A_VERIFIER

    b = 6250.0
    fiches = _apercu(_dsn("092026", [_salarie(0, "092026", base=b, mutuelle=116.06, prevoyance=83.48,
                                              c04=41.74, employeur=round(58.03 + 41.74, 2), statut="04")]))
    assert PREVOYANCE_TRANCHES_A_VERIFIER in _avertissements(fiches[0])


def test_un_seul_collegue_sous_le_plafond_confirme_par_la_tranche_b_commune():
    """Cartol : un seul cadre sous le plafond ; trois au-delà tirent tous 1,53 % de tranche B,
    ce qui confirme la tranche A (1,155 %) ; le cadre à 0,60 € de tranche B prend la commune."""
    def cadre(i: int, b: float) -> list[str]:
        ta, tb = min(b, 4005.0), max(0.0, b - 4005.0)
        part = round(ta * 0.01155 + tb * 0.0153, 2)
        return _salarie(i, "092026", base=b, mutuelle=59.27, prevoyance=round(2 * part, 2),
                        c04=round(29.63 + part, 2), employeur=round(29.63 + part, 2), statut="04")
    fiches = _apercu(_dsn("092026", [cadre(0, 3244.48), cadre(1, 6746.67), cadre(2, 4411.80), cadre(3, 5030.0),
                                     cadre(4, 4005.60)]))
    for f in fiches[1:]:
        lignes = f["specificites_paie"]["prevoyance"]["lignes_specifiques"]
        assert [(l["base"], round(l["salarial"], 5), round(l["patronal"], 5)) for l in lignes] == [
            ("brut_plafonne", 0.01155, 0.01155), ("tranche_2", 0.0153, 0.0153)]


def test_absent_tout_le_dernier_mois_la_prevoyance_vient_du_mois_d_avant():
    """Cartol E.Q. : en arrêt tout septembre, mutuelle seule déclarée ; la prévoyance (2,36 %)
    vient d'août. Avant : « taux à compléter »."""
    def mois(m: str, prevoyance: float) -> str:
        return _dsn(m, [_salarie(0, m, base=2000.0, mutuelle=59.27, prevoyance=prevoyance, c04=29.63,
                                 employeur=None)])
    fiche = _apercu(mois("082026", 47.20), mois("092026", 0.0))[0]
    (ligne,) = fiche["specificites_paie"]["prevoyance"]["lignes_specifiques"]
    assert round(ligne["salarial"] + ligne["patronal"], 4) == 0.0236
