"""Signalements gardés faute de DSN mensuelle du mois (relecture neuve du 02/12, scénarios de l'agent)."""
from app.modules.dsn_import.application.cumuls import plan_cumul_items
from app.modules.dsn_import.application.mapping import build_preview_items
from app.modules.dsn_import.domain.declarations import retenir_les_declarations
from app.modules.dsn_import.domain.parser import parse_dsn_files
from app.modules.dsn_import.domain.validation import validate_parsed_dsn
from tests.unit.dsn_import.test_depot_plusieurs_mois import _dsn

PSC = (
    "S21.G00.70.004,'ISO'\nS21.G00.70.005,'NC'\nS21.G00.70.012,'1'\nS21.G00.70.013,'1'\n"
    "S21.G00.78.001,'03'\nS21.G00.78.002,'01{m}'\nS21.G00.78.003,'30{m}'\nS21.G00.78.004,'2200.00'\n"
    "S21.G00.78.001,'31'\nS21.G00.78.002,'01{m}'\nS21.G00.78.003,'30{m}'\nS21.G00.78.004,'0.00'\nS21.G00.78.005,'1'\n"
    "S21.G00.79.001,'11'\nS21.G00.79.004,'2200.00'\n"
    "S21.G00.81.001,'059'\nS21.G00.81.004,'33.00'\n"
    "S21.G00.86.001,'07'\nS21.G00.86.002,'02'\nS21.G00.86.003,'120'\nS21.G00.86.005,'00001'\n"
)


def _mensuelle(m: str) -> str:
    # Contrat du 01/01/2024 ; affiliation prévoyance (70) ; base 03, base 31, cotisation 059 ; ancienneté 120 mois.
    t = _dsn(m, salaire_010="2200.00", pas="7.5")
    return t.replace("S21.G00.50.001,", PSC.format(m=m).split("S21.G00.78.001")[0] + "S21.G00.50.001,", 1) + \
        "S21.G00.78.001" + "S21.G00.78.001".join(PSC.format(m=m).split("S21.G00.78.001")[1:])


def _signalement_arret(m: str) -> str:
    """Signalement d'arrêt de travail (nature 04) : individu, contrat, arrêt ; pas de versement."""
    lignes = [
        "S10.G00.00.001,'CEGID'", "S10.G00.00.005,'02'",
        "S20.G00.05.001,'04'", "S20.G00.05.002,'01'", f"S20.G00.05.005,'01{m}'",
        "S21.G00.06.001,'123456789'", "S21.G00.11.001,'00011'",
        "S21.G00.30.001,'1800175304789'", "S21.G00.30.002,'ESSAI'", "S21.G00.30.004,'Jeanne'",
        "S21.G00.40.001,'01012024'", "S21.G00.40.002,'04'", "S21.G00.40.007,'01'", "S21.G00.40.009,'00001'",
        "S21.G00.40.011,'10'", "S21.G00.40.012,'151.67'", "S21.G00.40.013,'151.67'",
        "S21.G00.60.001,'01'", f"S21.G00.60.002,'05{m}'", f"S21.G00.60.003,'25{m}'",
    ]
    return "\n".join(lignes) + "\n"


def _serveur(*fichiers):
    parsed = parse_dsn_files([(n, t.encode("latin-1")) for n, t in fichiers])
    anomalies = retenir_les_declarations(parsed)
    validate_parsed_dsn(parsed)
    items, _ = build_preview_items(parsed)
    cumuls = plan_cumul_items(parsed)
    return parsed, anomalies, items, cumuls


def _fiche(items):
    (f,) = [it["mapped_payload"] for it in items if it["item_type"] == "employee"]
    return f


def test_sans_le_signalement_la_fiche_a_son_taux_pas_et_sa_prevoyance():
    _, _, items, _ = _serveur(("08.dsn", _mensuelle("082026")), ("09.dsn", _mensuelle("092026")))
    f = _fiche(items)
    assert f["specificites_paie"]["prelevement_a_la_source"]["taux"] == 7.5
    assert f["specificites_paie"]["prevoyance"]["adhesion"] is True
    assert f.get("seniority_reference_date") == "2016-10-01"


def test_un_arret_d_octobre_ne_vide_pas_la_fiche_de_septembre():
    """Le signalement d'arrêt d'octobre devenait le « dernier contrat » de la fiche : taux
    d'impôt, mutuelle et prévoyance perdus. Il ne donne plus que l'absence."""
    _, _anomalies, items, cumuls = _serveur(
        ("08.dsn", _mensuelle("082026")), ("09.dsn", _mensuelle("092026")), ("arret-10.dsn", _signalement_arret("102026"))
    )
    f = _fiche(items)
    assert f["specificites_paie"]["prelevement_a_la_source"]["taux"] == 7.5
    assert f["specificites_paie"]["prevoyance"]["adhesion"] is True
    assert f["salaire_de_base"]["a_verifier"] is False
    assert sorted(c["mapped_payload"]["period"][:7] for c in cumuls) == ["2026-08", "2026-09"]


def _fctu(m: str, nir: str, numero_ordre: str, type_decl: str = "01") -> str:
    """Signalement de fin de contrat (nature 07) d'un salarié, fin le 15 du mois."""
    lignes = [
        "S10.G00.00.001,'CEGID'", "S10.G00.00.005,'02'",
        "S20.G00.05.001,'07'", f"S20.G00.05.002,'{type_decl}'", f"S20.G00.05.004,'{numero_ordre}'", f"S20.G00.05.005,'01{m}'",
        "S21.G00.06.001,'123456789'", "S21.G00.11.001,'00011'",
        f"S21.G00.30.001,'{nir}'", "S21.G00.30.002,'ESSAI'", f"S21.G00.30.004,'P{nir[-3:]}'",
        "S21.G00.40.001,'01012024'", "S21.G00.40.002,'04'", "S21.G00.40.007,'01'", "S21.G00.40.009,'00001'",
        f"S21.G00.40.010,'15{m}'",
        "S21.G00.40.011,'10'", "S21.G00.40.012,'151.67'", "S21.G00.40.013,'151.67'",
        f"S21.G00.62.001,'15{m}'", "S21.G00.62.002,'059'",
    ]
    return "\n".join(lignes) + "\n"


def test_l_annulation_de_la_fin_de_contrat_de_a_garde_celle_de_b():
    """La FCTU d'octobre de A est annulée (type 04) : celle de B, juste, était écartée aussi."""
    a, b = "1800175304789", "2800575000002"
    parsed, _anomalies, items, _ = _serveur(
        ("09.dsn", _mensuelle("092026")),
        ("fctu-b.dsn", _fctu("102026", b, "2")),
        ("fctu-a.dsn", _fctu("102026", a, "1")),
        ("fctu-a-annule.dsn", _fctu("102026", a, "3", type_decl="04")),
    )
    sorties = [it["mapped_payload"] for it in items if it["item_type"] == "exit"]
    lus = [f.file_name for f in parsed.files]
    assert "fctu-b.dsn" in lus and "fctu-a.dsn" not in lus
    assert [s["last_working_day"] for s in sorties] == ["2026-10-15"]
