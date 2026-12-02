"""Relecture neuve du 02/12/2026 des commits dcfcf6174 et 9b63a3f1f (part employeur lue dans
la DSN, tranches de prévoyance) : chaque cas sort une valeur juste, ou laissée « à vérifier ».

D1 : le contenu du composant 04 choisi sans preuve (un salarié, salaires égaux) ;
D2 : un cadre prenait la tranche A des non-cadres de la même adhésion ;
D3 : le taux le plus fréquent effaçait un avenant, une augmentation, une promotion ;
D4 : un dernier mois de rappel (montants doublés) était retenu ;
D5 : la part commune d'une formule écrasait celle d'une autre population ;
D6 : la prévoyance tirée d'une mutuelle estimée perdait son « à vérifier » ;
D7 : une pente tirée d'une seule paire mêlant tranche A et tranche B.
Rejeu dans l'ordre du serveur (`service._parse_and_stage`).
"""

from app.modules.dsn_import.application.cumuls import plan_cumul_items
from app.modules.dsn_import.application.mapping import build_preview_items
from app.modules.dsn_import.domain.declarations import retenir_les_declarations
from app.modules.dsn_import.domain.parser import parse_dsn_files
from app.modules.dsn_import.domain.psc import (
    PREVOYANCE_DEDUITE_A_VERIFIER,
    PREVOYANCE_TOTAL_PARTAGE,
    PREVOYANCE_TRANCHES_A_VERIFIER,
)
from app.modules.dsn_import.domain.validation import validate_parsed_dsn

PSS = 4005.0


def _nir(i: int) -> str:
    return f"1{80 + i % 20:02d}0175{300000 + i:06d}"[:13]


def _salarie(i: int, mois: str, *, base: float, mutuelle: float, prevoyance: float, c04: float,
             employeur: float | None, statut: str = "06", pop_prev: str = "00", adh_prev: str = "2",
             ta: float | None = None, tb: float | None = None) -> list[str]:
    """Recopie de `_salarie` de tests/unit/dsn_import/test_part_employeur_declaree.py, avec le
    code population et l'adhésion de la prévoyance en paramètres."""
    dernier = {2: 28, 4: 30, 6: 30, 9: 30, 11: 30}.get(int(mois[:2]), 31)
    ta = min(base, PSS) if ta is None else ta
    tb = max(0.0, base - PSS) if tb is None else tb
    lignes = [
        f"S21.G00.30.001,'{_nir(i)}'", f"S21.G00.30.002,'ESSAI{i}'", f"S21.G00.30.004,'P{i}'",
        "S21.G00.40.001,'01012024'", f"S21.G00.40.002,'{statut}'", "S21.G00.40.007,'01'",
        f"S21.G00.40.009,'0000{i}'", "S21.G00.40.011,'10'", "S21.G00.40.012,'151.67'",
        "S21.G00.40.013,'151.67'", "S21.G00.40.014,'10'", "S21.G00.40.017,'0292'",
        "S21.G00.70.004,'ISO'", "S21.G00.70.005,'01'", "S21.G00.70.012,'1'", "S21.G00.70.013,'1'",
        "S21.G00.70.004,'PREV'", f"S21.G00.70.005,'{pop_prev}'", "S21.G00.70.012,'2'", f"S21.G00.70.013,'{adh_prev}'",
        f"S21.G00.50.001,'{dernier}{mois}'", f"S21.G00.50.002,'{base:.2f}'", f"S21.G00.50.004,'{base * 0.78:.2f}'",
        "S21.G00.50.006,'2.0'", "S21.G00.50.007,'01'", "S21.G00.50.009,'20.00'",
        f"S21.G00.51.001,'01{mois}'", f"S21.G00.51.002,'{dernier}{mois}'", f"S21.G00.51.010,'0000{i}'",
        "S21.G00.51.011,'001'", f"S21.G00.51.013,'{base:.2f}'",
        f"S21.G00.51.001,'01{mois}'", f"S21.G00.51.002,'{dernier}{mois}'", f"S21.G00.51.010,'0000{i}'",
        "S21.G00.51.011,'010'", f"S21.G00.51.013,'{base:.2f}'",
        "S21.G00.78.001,'03'", f"S21.G00.78.002,'01{mois}'", f"S21.G00.78.003,'{dernier}{mois}'", f"S21.G00.78.004,'{base:.2f}'",
        "S21.G00.79.001,'04'", f"S21.G00.79.004,'{c04:.2f}'",
    ]
    if employeur is not None:
        lignes += [
            "S21.G00.78.001,'05'", f"S21.G00.78.002,'01{mois}'", f"S21.G00.78.003,'{dernier}{mois}'",
            f"S21.G00.78.004,'{employeur:.2f}'",
            "S21.G00.81.001,'071'", f"S21.G00.81.003,'{employeur:.2f}'", f"S21.G00.81.004,'{employeur * 0.08:.2f}'",
        ]
    if mutuelle:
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
            "S21.G00.79.001,'11'", f"S21.G00.79.004,'{ta:.2f}'",
            "S21.G00.79.001,'13'", f"S21.G00.79.004,'{tb:.2f}'",
            "S21.G00.81.001,'059'", f"S21.G00.81.004,'{prevoyance:.2f}'",
        ]
    return lignes


def _dsn(mois: str, salaries: list[list[str]], *, nic: str = "00011", adhesion_cadres: bool = False) -> str:
    entete = [
        "S10.G00.00.001,'CEGID'", "S10.G00.00.005,'02'",
        "S20.G00.05.001,'01'", "S20.G00.05.002,'01'", f"S20.G00.05.005,'01{mois}'",
        "S21.G00.06.001,'123456789'", f"S21.G00.11.001,'{nic}'",
        "S21.G00.15.001,'CONTRAT-SANTE'", "S21.G00.15.002,'AGGEEV'", "S21.G00.15.004,'01'", "S21.G00.15.005,'1'",
        "S21.G00.15.001,'CONTRAT-PREV'", "S21.G00.15.002,'AGGEEV'", "S21.G00.15.004,'01'", "S21.G00.15.005,'2'",
    ]
    if adhesion_cadres:
        entete += ["S21.G00.15.001,'CONTRAT-PREV-CADRES'", "S21.G00.15.002,'AGGEEV'", "S21.G00.15.004,'01'",
                   "S21.G00.15.005,'3'"]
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


def _mutuelle_juste_ou_signalee(fiche, attendu) -> bool:
    """Juste, ou laissée « à vérifier » (répartition estimée, note au catalogue)."""
    (ligne,) = fiche["specificites_paie"]["mutuelle"]["lignes_specifiques"]
    return _mutuelle(fiche) == attendu or bool(ligne.get("repartition_estimee"))


def _prevoyance_juste_ou_signalee(fiche, base, attendu) -> bool:
    """Juste, ou avec un avertissement « à vérifier » de prévoyance."""
    w = _avertissements(fiche)
    return _prevoyance(fiche, base) == attendu or PREVOYANCE_TOTAL_PARTAGE in w or PREVOYANCE_TRANCHES_A_VERIFIER in w


def _montants(fiche, salaire: float) -> tuple[float, float]:
    """(salarial, patronal) que les lignes de prévoyance de la fiche donnent pour ce salaire."""
    ta, tb = min(salaire, PSS), max(0.0, salaire - PSS)
    assiette = {"brut": salaire, "brut_plafonne": ta, "tranche_2": tb}
    lignes = fiche["specificites_paie"]["prevoyance"]["lignes_specifiques"]
    return (round(sum(l["salarial"] * assiette[l["base"]] for l in lignes), 2),
            round(sum(l["patronal"] * assiette[l["base"]] for l in lignes), 2))


# ---------------------------------------------------------------------------
# D1. _ce_que_porte_le_composant_04 : la première hypothèse « tenable » gagne même
#     quand rien ne la distingue des autres (une personne, ou un même salaire).
# ---------------------------------------------------------------------------

def _les_deux(i: int, mois: str, base: float) -> list[str]:
    """Société « les deux » (Cartol, MAJI) : composant 04 = assiette à 8 % = mutuelle + prévoyance.
    Formule 60,00 € partagée par moitié ; prévoyance 1 % partagée par moitié."""
    prev = round(base * 0.01, 2)
    t8 = round(30.00 + prev / 2, 2)
    return _salarie(i, mois, base=base, mutuelle=60.00, prevoyance=prev, c04=t8, employeur=t8)


def test_d1a_etablissement_d_un_seul_salarie_dans_une_societe_les_deux():
    """Deux établissements d'une même société (forfait social dû : 11 salariés et plus). Le
    grand décide « les deux » ; le petit, un seul salarié, est décidé « mutuelle » : toute
    l'assiette à 8 % va à la mutuelle (20 € / 40 € au lieu de 30 / 30) et la prévoyance passe
    entière au salarié (20 € / 0 € au lieu de 10 / 10), sans plus aucun « à vérifier »."""
    grand = _dsn("092026", [_les_deux(i, "092026", 1800.0 + 150 * i) for i in range(10)], nic="00011")
    petit = _dsn("092026", [_les_deux(10, "092026", 2000.0)], nic="00022")
    fiches = _apercu(grand, petit)
    seul = fiches[-1]
    assert seul["first_name"] == "P10"
    assert _mutuelle_juste_ou_signalee(seul, (30.0, 30.0)), seul["specificites_paie"]["mutuelle"]
    assert _prevoyance_juste_ou_signalee(seul, 2000.0, (10.0, 10.0)), (_prevoyance(seul, 2000.0), _avertissements(seul))


def test_d1b_salaries_au_meme_salaire_dans_une_societe_les_deux():
    """Trois salariés au même salaire (même prévoyance) : `fixe_par_formule` n'a aucun groupe à
    éprouver, « mutuelle » passe en premier. Mêmes erreurs que D1a pour tous."""
    fiches = _apercu(_dsn("092026", [_les_deux(i, "092026", 1823.03) for i in range(3)]))
    assert all(_mutuelle_juste_ou_signalee(f, (30.0, 30.0)) for f in fiches), [
        f["specificites_paie"]["mutuelle"] for f in fiches]
    assert all(_prevoyance_juste_ou_signalee(f, 1823.03, (9.12, 9.11)) or _prevoyance_juste_ou_signalee(f, 1823.03, (9.11, 9.12))
               for f in fiches), [(_prevoyance(f, 1823.03), _avertissements(f)) for f in fiches]


def test_d1c_un_seul_salarie_dans_une_societe_ou_le_composant_04_est_la_prevoyance():
    """LEWIS (composant 04 = part employeur de la prévoyance), un seul salarié à 4 000 € :
    mutuelle 116,06 € dont 58,03 € employeur, prévoyance 1,46 % partagée par moitié.
    « mutuelle » est tenable et passe en premier : 29,20 € de part employeur au lieu de 58,03."""
    b = 4000.0
    prev = round(b * 0.0146, 2)
    fiches = _apercu(_dsn("092026", [_salarie(0, "092026", base=b, mutuelle=116.06, prevoyance=prev,
                                             c04=round(prev / 2, 2), employeur=round(58.03 + prev / 2, 2))]))
    assert _mutuelle_juste_ou_signalee(fiches[0], (58.03, 58.03)), fiches[0]["specificites_paie"]["mutuelle"]
    assert _prevoyance_juste_ou_signalee(fiches[0], b, (29.2, 29.2)), (_prevoyance(fiches[0], b), _avertissements(fiches[0]))


# ---------------------------------------------------------------------------
# D2. poser_les_tranches_de_prevoyance : la clé du contrat ignore la population ; un cadre
#     prend la tranche A des non-cadres du même contrat (même 15.001, 70.005 différent).
# ---------------------------------------------------------------------------

def test_d2_cadre_au_dela_du_plafond_ne_prend_pas_la_tranche_a_des_non_cadres():
    """Une adhésion de prévoyance, deux populations (70.005 « NC » et « CAD ») : non-cadres
    0,5 % / 0,5 % sur le brut ; cadres 0 / 1,69 % en tranche A et 1,206 / 0,804 % en tranche B.
    Le cadre à 6 000 € reçoit la tranche A des non-cadres (0,5 / 0,5) et une tranche B qui la
    compense pour ce seul salaire (0,202 % / 3,193 %), sans avertissement : à 5 000 €, la fiche
    retient 22,04 € / 51,80 € au lieu de 12,00 € / 75,68 €."""
    mois = "092026"
    salaries = []
    for i, b in enumerate((2000.0, 2200.0, 2400.0)):
        prev = round(b * 0.01, 2)
        salaries.append(_salarie(i, mois, base=b, mutuelle=46.86, prevoyance=prev, c04=46.86,
                                 employeur=round(46.86 + prev / 2, 2), pop_prev="NC"))
    b = 6000.0
    sal = round((b - PSS) * 0.01206, 2)
    pat = round(PSS * 0.0169 + (b - PSS) * 0.00804, 2)
    salaries.append(_salarie(3, mois, base=b, mutuelle=46.86, prevoyance=round(sal + pat, 2), c04=46.86,
                             employeur=round(46.86 + pat, 2), statut="04", pop_prev="CAD"))
    cadre = _apercu(_dsn(mois, salaries))[3]
    assert cadre["statut"] == "Cadre"
    if {PREVOYANCE_TRANCHES_A_VERIFIER, PREVOYANCE_TOTAL_PARTAGE} & set(_avertissements(cadre)):
        return  # signalé « à vérifier » : acceptable
    attendu = (round(995 * 0.01206, 2), round(PSS * 0.0169 + 995 * 0.00804, 2))
    assert _montants(cadre, 5000.0) == attendu, (
        _montants(cadre, 5000.0), cadre["specificites_paie"]["prevoyance"]["lignes_specifiques"])


# ---------------------------------------------------------------------------
# D3. mois_ordinaire_de_la_psc : le taux « le plus fréquent » l'emporte sur un nouveau taux
#     stable (changement de contrat, augmentation d'un salarié au-delà du plafond).
# ---------------------------------------------------------------------------

def _mois(m: int) -> str:
    return f"{m:02d}2026"


def test_d3a_nouveau_taux_de_prevoyance_en_cours_d_annee():
    """Prévoyance 1,0 % de janvier à juin, 1,2 % de juillet à septembre (avenant au contrat),
    mutuelle inchangée. La fiche prend 1,0 % (six mois contre trois) ; avant ces commits,
    elle prenait septembre (1,2 %)."""
    b = 2000.0
    fichiers = []
    for m in range(1, 10):
        taux = 0.010 if m <= 6 else 0.012
        prev = round(b * taux, 2)
        fichiers.append(_dsn(_mois(m), [_salarie(0, _mois(m), base=b, mutuelle=46.86, prevoyance=prev, c04=46.86,
                                                 employeur=round(46.86 + prev / 2, 2))]))
    fiche = _apercu(*fichiers)[0]
    assert sum(_prevoyance(fiche, b)) == 24.0, _prevoyance(fiche, b)


def test_d3b_cadre_seul_au_dela_du_plafond_augmente_en_juillet():
    """Un cadre seul au-delà du plafond (aucun collègue pour tirer les tranches : un taux
    unique, signalé « juste pour ce salaire ») : 6 000 € de janvier à juin, 7 000 € ensuite ;
    contrat 1 % / 1 % en tranche A, 1,5 % / 1,5 % en tranche B. La fiche porte le salaire de
    septembre (7 000 €) et le taux de juin : 163,28 € de prévoyance au lieu des 169,95 €
    déclarés en septembre (avant ces commits : 169,95 €)."""
    fichiers = []
    for m in range(1, 10):
        b = 6000.0 if m <= 6 else 7000.0
        part = round(PSS * 0.01 + (b - PSS) * 0.015, 2)
        fichiers.append(_dsn(_mois(m), [_salarie(0, _mois(m), base=b, mutuelle=46.86, prevoyance=round(2 * part, 2),
                                                 c04=46.86, employeur=round(46.86 + part, 2), statut="04")]))
    fiche = _apercu(*fichiers)[0]
    assert fiche["salaire_de_base"]["valeur"] == 7000.0
    assert abs(sum(_prevoyance(fiche, 7000.0)) - 169.95) <= 0.02, _prevoyance(fiche, 7000.0)


def test_d3c_promu_cadre_en_juillet_garde_la_prevoyance_de_non_cadre():
    """Non-cadre de janvier à juin (prévoyance 1 %, moitié employeur), promu cadre en juillet
    (prévoyance cadre 2 % dont 1,5 % employeur), même salaire de 3 000 €, mutuelle inchangée.
    La fiche dit « Cadre » (contrat de septembre) mais porte la prévoyance de juin : 15 € / 15 €
    au lieu de 15 € / 45 €, et `_psc_meta.statut_categoriel` « non_cadre » (libellé de la
    formule au catalogue). Avant ces commits : septembre."""
    b = 3000.0
    fichiers = []
    for m in range(1, 10):
        cadre = m >= 7
        sal, pat = (15.0, 45.0) if cadre else (15.0, 15.0)
        fichiers.append(_dsn(_mois(m), [_salarie(0, _mois(m), base=b, mutuelle=46.86, prevoyance=sal + pat, c04=46.86,
                                                 employeur=round(46.86 + pat, 2), statut="04" if cadre else "06")]))
    fiche = _apercu(*fichiers)[0]
    assert fiche["statut"] == "Cadre"
    assert sum(_prevoyance(fiche, b)) == 60.0, (_prevoyance(fiche, b), fiche["_psc_meta"]["statut_categoriel"])
    assert _prevoyance_juste_ou_signalee(fiche, b, (15.0, 45.0)), (_prevoyance(fiche, b), _avertissements(fiche))


# ---------------------------------------------------------------------------
# D4. mois_ordinaire_de_la_psc : un dernier mois de rappel qui double mutuelle ET prévoyance
#     est retenu (le filtre « formule de mutuelle inchangée » écarte tous les autres mois).
#     Vu sur MAJI, S.H., juillet 2026 : mutuelle 70,48 € (2 × 35,24), prévoyance 121,96 €.
# ---------------------------------------------------------------------------

def test_d4_dernier_mois_de_rappel_double_mutuelle_et_prevoyance():
    """Janvier à août : mutuelle 46,86 € (employeur), prévoyance 1 % de 2 000 €. Septembre :
    rappel d'un mois, tout doublé. La fiche prend septembre : 93,72 € de mutuelle par mois et
    2 % de prévoyance."""
    fichiers = []
    for m in range(1, 10):
        k = 2 if m == 9 else 1
        salaries = [_salarie(0, _mois(m), base=2000.0, mutuelle=46.86 * k, prevoyance=20.00 * k, c04=46.86 * k,
                             employeur=round(k * (46.86 + 10.00), 2))]
        salaries += [_salarie(i, _mois(m), base=b, mutuelle=46.86, prevoyance=round(b * 0.01, 2), c04=46.86,
                              employeur=round(46.86 + b * 0.005, 2)) for i, b in ((1, 2200.0), (2, 2400.0))]
        fichiers.append(_dsn(_mois(m), salaries))
    fiche = _apercu(*fichiers)[0]
    assert _mutuelle_juste_ou_signalee(fiche, (0.0, 46.86)), fiche["specificites_paie"]["mutuelle"]
    assert _prevoyance_juste_ou_signalee(fiche, 2000.0, (10.0, 10.0)), (_prevoyance(fiche, 2000.0), _avertissements(fiche))


# ---------------------------------------------------------------------------
# D5. repartir_selon_la_dsn : « une même formule, une même part employeur » regroupe par
#     total de formule sans la population ; la part des cadres est réécrite.
# ---------------------------------------------------------------------------

def test_d5_la_part_commune_ne_reecrit_pas_la_part_des_cadres():
    """Société « les deux » : formule 60,00 €, l'employeur en paie 30 € aux non-cadres et
    60 € aux cadres ; prévoyance 1 % (moitié employeur) pour les non-cadres, 2 % (tout à
    l'employeur) pour les cadres. Les pentes par population sont justes (0,5 et 1) et donnent
    60 € aux cadres, mais la « part commune » de la formule (30 €, 3 salariés sur 5) les
    réécrit : 30 / 30 au lieu de 0 / 60, et leur prévoyance reste partagée par moitié."""
    mois = "092026"
    salaries = []
    for i, b in enumerate((2000.0, 2200.0, 2400.0)):
        prev = round(b * 0.01, 2)
        t8 = round(30.0 + prev / 2, 2)
        salaries.append(_salarie(i, mois, base=b, mutuelle=60.0, prevoyance=prev, c04=t8, employeur=t8))
    for i, b in ((3, 3000.0), (4, 3500.0)):
        prev = round(b * 0.02, 2)
        t8 = round(60.0 + prev, 2)
        salaries.append(_salarie(i, mois, base=b, mutuelle=60.0, prevoyance=prev, c04=t8, employeur=t8, statut="04"))
    fiches = _apercu(_dsn(mois, salaries))
    assert [f["statut"] for f in fiches[3:]] == ["Cadre", "Cadre"]
    assert all(_mutuelle_juste_ou_signalee(f, (0.0, 60.0)) for f in fiches[3:]), [
        f["specificites_paie"]["mutuelle"] for f in fiches[3:]]


# ---------------------------------------------------------------------------
# D6. repartir_selon_la_dsn, « les deux » sans pente : la prévoyance prend le reste de
#     l'assiette après une part de mutuelle ESTIMÉE, et perd son « à vérifier ».
# ---------------------------------------------------------------------------

def test_d6_prevoyance_tiree_d_une_mutuelle_estimee_reste_a_verifier():
    """Société « les deux », deux cadres de formules différentes (40 € et 80 €), l'employeur
    paie 30 € de chacune ; prévoyance 2 % de 3 000 € dont 1,5 % employeur. Pas de pente :
    la mutuelle garde l'estimation (20 € employeur, « à vérifier ») et la prévoyance prend le
    reste de l'assiette : 5 € / 55 € au lieu de 15 € / 45 €, et l'avertissement
    « Prévoyance : la DSN ne donne que le total » est retiré."""
    mois = "092026"
    salaries = []
    for i, formule in ((0, 40.0), (1, 80.0)):
        t8 = round(30.0 + 45.0, 2)
        salaries.append(_salarie(i, mois, base=3000.0, mutuelle=formule, prevoyance=60.0, c04=t8, employeur=t8,
                                 statut="04"))
    fiches = _apercu(_dsn(mois, salaries))
    for f in fiches:
        assert f["specificites_paie"]["mutuelle"]["lignes_specifiques"][0].get("repartition_estimee")
        juste = _prevoyance(f, 3000.0) == (15.0, 45.0)
        signale = bool({PREVOYANCE_TOTAL_PARTAGE, PREVOYANCE_DEDUITE_A_VERIFIER} & set(_avertissements(f)))
        assert juste or signale, (_prevoyance(f, 3000.0), _avertissements(f))


# ---------------------------------------------------------------------------
# D7. _part_de_prevoyance_par_population : une pente tirée d'une seule paire qui mêle un
#     salarié sous le plafond et un au-delà (tranches A et B réparties autrement) est
#     acceptée ; la part employeur de mutuelle qui en sort est fausse, sans avertissement.
# ---------------------------------------------------------------------------

def test_d7_pente_des_cadres_tiree_d_une_paire_sous_et_au_dela_du_plafond():
    """Société « les deux » (MAJI) : cadres 0 / 1,69 % en tranche A, 1,206 / 0,804 % en
    tranche B, formule 35,24 € dont 17,62 € employeur ; un cadre à 3 000 €, un à 4 500 €.
    La seule paire donne une pente de 0,778 (au lieu de 1 sous le plafond) : 28,86 € de part
    employeur de mutuelle au lieu de 17,62, et la prévoyance du cadre à 3 000 € passe à
    11,24 € / 39,46 € au lieu de 0 / 50,70, sans « à vérifier »."""
    mois = "092026"
    salaries = []
    for i, b in enumerate((2000.0, 2200.0, 2400.0)):  # non-cadres, autre formule, autre contrat
        prev = round(b * 0.0075, 2)
        t8 = round(30.0 + prev / 2, 2)
        salaries.append(_salarie(i, mois, base=b, mutuelle=60.0, prevoyance=prev, c04=t8, employeur=t8))
    for i, b in ((3, 3000.0), (4, 4500.0)):
        ta, tb = min(b, PSS), max(0.0, b - PSS)
        sal, pat = round(tb * 0.01206, 2), round(ta * 0.0169 + tb * 0.00804, 2)
        t8 = round(17.62 + pat, 2)
        salaries.append(_salarie(i, mois, base=b, mutuelle=35.24, prevoyance=round(sal + pat, 2), c04=t8,
                                 employeur=t8, statut="04", adh_prev="3"))
    fiches = _apercu(_dsn(mois, salaries, adhesion_cadres=True))
    cadre = fiches[3]
    assert cadre["statut"] == "Cadre"
    assert _mutuelle_juste_ou_signalee(cadre, (17.62, 17.62)), cadre["specificites_paie"]["mutuelle"]
    assert _prevoyance_juste_ou_signalee(cadre, 3000.0, (0.0, 50.7)), (_prevoyance(cadre, 3000.0), _avertissements(cadre))
