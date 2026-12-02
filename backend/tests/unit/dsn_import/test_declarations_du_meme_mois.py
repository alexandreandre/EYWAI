"""Plusieurs DSN pour le même mois : une seule est lue (02/12/2026).

Norme DSN, bloc S20.G00.05 (cahier technique 2027.1 ; fiche net-entreprises 749) :
type 01 normale, 03 annule et remplace intégral, 04 annule, 05 annule et
remplace sans individu ; nature 01 DSN mensuelle, 07 fin de contrat ; fraction
« 11 » d'un seul morceau, « 21 » et « 22 » qui se complètent.
"""

from app.modules.dsn_import.application.cumuls import plan_cumul_items
from app.modules.dsn_import.application.mapping import build_preview_items
from app.modules.dsn_import.domain.declarations import retenir_les_declarations
from app.modules.dsn_import.domain.parser import parse_dsn_files
from tests.unit.dsn_import.test_depot_plusieurs_mois import _dsn


def _avec(
    texte: str, *, type_decl: str = "01", nature: str = "01", fraction: str = "11"
) -> str:
    texte = texte.replace("S20.G00.05.001,'01'", f"S20.G00.05.001,'{nature}'")
    texte = texte.replace("S20.G00.05.002,'01'", f"S20.G00.05.002,'{type_decl}'")
    return texte.replace(
        "S20.G00.05.005,", f"S20.G00.05.003,'{fraction}'\nS20.G00.05.005,", 1
    )


def _sans_individu(texte: str) -> str:
    """La même déclaration, sans aucun salarié (type 05)."""
    garde = [
        l
        for l in texte.splitlines()
        if l.startswith(("S10.", "S20.", "S21.G00.06", "S21.G00.11"))
    ]
    return _avec("\n".join(garde) + "\n", type_decl="05")


def _depot(*fichiers: tuple[str, str]):
    """Le chemin du serveur : tri des déclarations, aperçu, puis cumuls."""
    parsed = parse_dsn_files(
        [(nom, texte.encode("latin-1")) for nom, texte in fichiers]
    )
    anomalies = retenir_les_declarations(parsed)
    items, _ = build_preview_items(parsed)
    cumuls = plan_cumul_items(parsed)
    return parsed, anomalies, items, cumuls


def _fiches(items):
    return [it["mapped_payload"] for it in items if it["item_type"] == "employee"]


AOUT = _dsn("082026", salaire_010="2000.00", pas="3.0")
SEPTEMBRE = _avec(_dsn("092026", salaire_010="2100.00", pas="3.0"))
SEPTEMBRE_CORRIGEE = _avec(
    _dsn("092026", salaire_010="2150.00", pas="3.5"), type_decl="03"
)


def test_l_annule_et_remplace_l_emporte_quel_que_soit_l_ordre_des_fichiers():
    for ordre in ((SEPTEMBRE, SEPTEMBRE_CORRIGEE), (SEPTEMBRE_CORRIGEE, SEPTEMBRE)):
        fichiers = [("aout.dsn", AOUT)] + [
            (f"sept-{i}.dsn", t) for i, t in enumerate(ordre)
        ]
        parsed, anomalies, items, cumuls = _depot(*fichiers)
        assert len(parsed.files) == 2
        (fiche,) = _fiches(items)
        assert fiche["salaire_de_base"]["valeur"] == 2150.0
        assert fiche["specificites_paie"]["prelevement_a_la_source"]["taux"] == 3.5
        # Un cumul par mois, pas deux pour septembre.
        assert sorted(c["mapped_payload"]["period"][:7] for c in cumuls) == [
            "2026-08",
            "2026-09",
        ]
        assert [a["code"] for a in anomalies] == ["declaration_ecartee"]
        assert "annule et remplace" in anomalies[0]["message"]
        assert all(a["severity"] != "blocking" for a in anomalies)


def test_annule_et_remplace_sans_individu_retire_les_salaries_du_mois():
    # Septembre déclaré à tort avec un salarié, puis remplacé par une DSN sans individu.
    parsed, _anomalies, items, cumuls = _depot(
        ("sept.dsn", SEPTEMBRE), ("sept-ar.dsn", _sans_individu(SEPTEMBRE))
    )
    assert [f.file_name for f in parsed.files] == ["sept-ar.dsn"]
    assert _fiches(items) == []
    assert cumuls == []


def test_la_meme_dsn_deposee_deux_fois_est_lue_une_fois_sans_arreter_le_depot():
    parsed, anomalies, items, cumuls = _depot(
        ("a.dsn", SEPTEMBRE), ("b.dsn", SEPTEMBRE)
    )
    assert len(parsed.files) == 1
    assert len(_fiches(items)) == 1
    assert len(cumuls) == 1
    assert [a["severity"] for a in anomalies] == ["warning"]
    assert "déposée plusieurs fois" in anomalies[0]["message"]


def test_deux_dsn_normales_differentes_du_meme_mois_arretent_le_depot():
    autre = _avec(_dsn("092026", salaire_010="2300.00", pas="3.0"))
    _, anomalies, _, _ = _depot(("a.dsn", SEPTEMBRE), ("b.dsn", autre))
    assert [a["severity"] for a in anomalies] == ["blocking"]
    assert "ne devine pas" in anomalies[0]["message"]


def test_deux_annule_et_remplace_du_meme_mois_arretent_le_depot():
    autre = _avec(_dsn("092026", salaire_010="2300.00", pas="3.0"), type_decl="03")
    _, anomalies, _, _ = _depot(("a.dsn", SEPTEMBRE_CORRIGEE), ("b.dsn", autre))
    assert [a["severity"] for a in anomalies] == ["blocking"]


def test_un_signalement_de_fin_de_contrat_n_est_pas_lu_comme_un_mois():
    fctu = _avec(
        _dsn("092026", salaire_010="2100.00", pas="3.0", fin="30092026"), nature="07"
    )
    parsed, anomalies, _items, cumuls = _depot(
        ("sept.dsn", SEPTEMBRE), ("fctu.dsn", fctu)
    )
    assert [f.file_name for f in parsed.files] == ["sept.dsn"]
    assert len(cumuls) == 1
    assert "signalement de fin de contrat" in anomalies[0]["message"]


def test_une_annulation_de_dsn_mensuelle_n_est_pas_lue():
    annule = _avec(_dsn("092026", salaire_010="2100.00", pas="3.0"), type_decl="04")
    parsed, anomalies, _, _ = _depot(("sept.dsn", SEPTEMBRE), ("annule.dsn", annule))
    assert [f.file_name for f in parsed.files] == ["sept.dsn"]
    assert "se remplace" in anomalies[0]["message"]


def test_deux_fractions_du_meme_mois_se_completent():
    f1 = _avec(_dsn("092026", salaire_010="2100.00", pas="3.0"), fraction="21")
    f2 = _avec(_dsn("092026", salaire_010="2100.00", pas="3.0"), fraction="22")
    parsed, anomalies, _, _ = _depot(("f1.dsn", f1), ("f2.dsn", f2))
    assert len(parsed.files) == 2
    assert anomalies == []


def test_un_mois_par_fichier_rien_ne_change():
    parsed, anomalies, _items, _cumuls = _depot(
        ("aout.dsn", AOUT), ("sept.dsn", SEPTEMBRE)
    )
    assert len(parsed.files) == 2 and anomalies == []


def test_deux_etablissements_sur_deux_mois_restent_separes():
    """Plusieurs établissements : une DSN par établissement et par mois ; rien n'est
    écarté, chaque salarié reste sous son SIRET, un cumul par salarié et par mois."""

    def etab_b(texte: str) -> str:
        return texte.replace("S21.G00.11.001,'00011'", "S21.G00.11.001,'00029'").replace(
            "S21.G00.30.001,'1800175304789'", "S21.G00.30.001,'2800575000002'"
        )

    fichiers = [
        ("a-08.dsn", AOUT),
        ("a-09.dsn", SEPTEMBRE),
        ("b-08.dsn", etab_b(AOUT)),
        ("b-09.dsn", etab_b(SEPTEMBRE)),
    ]
    parsed, anomalies, items, cumuls = _depot(*fichiers)
    assert len(parsed.files) == 4 and anomalies == []
    etabs = sorted(it["mapped_payload"]["siret"] for it in items if it["item_type"] == "establishment")
    assert etabs == ["12345678900011", "12345678900029"]
    salaries = sorted(it["source_ref"].split(":")[1] for it in items if it["item_type"] == "employee")
    assert salaries == ["12345678900011", "12345678900029"]
    assert sorted((c["mapped_payload"]["siret"], c["mapped_payload"]["period"][:7]) for c in cumuls) == [
        ("12345678900011", "2026-08"),
        ("12345678900011", "2026-09"),
        ("12345678900029", "2026-08"),
        ("12345678900029", "2026-09"),
    ]


def test_une_fin_de_contrat_d_un_mois_sans_dsn_mensuelle_donne_la_sortie_sans_cumuls():
    """Relecture du 02/12 : une fin de contrat d'octobre déposée avec les DSN d'août et
    de septembre était écartée ; le salarié restait actif et serait payé en octobre."""
    fctu = _avec(
        _dsn("102026", salaire_010="2100.00", pas="3.0")
        + "S21.G00.62.001,'15102026'\nS21.G00.62.002,'059'\n",
        nature="07",
    )
    parsed, anomalies, items, cumuls = _depot(("aout.dsn", AOUT), ("sept.dsn", SEPTEMBRE), ("fctu.dsn", fctu))
    assert len(parsed.files) == 3
    sorties = [it["mapped_payload"] for it in items if it["item_type"] == "exit"]
    assert [s["last_working_day"] for s in sorties] == ["2026-10-15"]
    assert sorted(c["mapped_payload"]["period"][:7] for c in cumuls) == ["2026-08", "2026-09"]
    assert "n'est pas déposée" in anomalies[0]["message"]
    assert all(a["severity"] != "blocking" for a in anomalies)


def test_la_meme_annule_et_remplace_deposee_deux_fois_n_arrete_pas_le_depot():
    parsed, anomalies, items, _ = _depot(("s.dsn", SEPTEMBRE), ("ar1.dsn", SEPTEMBRE_CORRIGEE), ("ar2.dsn", SEPTEMBRE_CORRIGEE))
    assert [f.file_name for f in parsed.files] == ["ar1.dsn"]
    assert all(a["severity"] != "blocking" for a in anomalies)
    (fiche,) = _fiches(items)
    assert fiche["salaire_de_base"]["valeur"] == 2150.0


def test_la_meme_dsn_reexportee_un_autre_jour_est_lue_une_fois():
    """Seule la date de constitution du fichier (S20.G00.05.007) diffère."""
    a = SEPTEMBRE.replace("S20.G00.05.005,", "S20.G00.05.007,'01102026'\nS20.G00.05.005,", 1)
    b = SEPTEMBRE.replace("S20.G00.05.005,", "S20.G00.05.007,'05102026'\nS20.G00.05.005,", 1)
    parsed, anomalies, _, cumuls = _depot(("a.dsn", a), ("b.dsn", b))
    assert len(parsed.files) == 1 and len(cumuls) == 1
    assert all(x["severity"] != "blocking" for x in anomalies)
