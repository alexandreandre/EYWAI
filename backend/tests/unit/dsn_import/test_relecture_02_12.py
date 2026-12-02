"""Relecture neuve du 02/12/2026 (commits 512b14d60, 3f631571a, c1a419c5b) : les cas
qu'elle a prouvés faux, gardés comme tests. Rejeu dans l'ordre du serveur
(_parse_and_stage). Les cas du tri des déclarations sont dans
test_declarations_du_meme_mois.py.
"""

from app.modules.dsn_import.application.cumuls import plan_cumul_items
from app.modules.dsn_import.application.mapping import build_preview_items
from app.modules.dsn_import.domain.declarations import retenir_les_declarations
from app.modules.dsn_import.domain.parser import parse_dsn_files
from app.modules.dsn_import.domain.validation import validate_parsed_dsn
from tests.unit.dsn_import.test_depot_plusieurs_mois import _dsn, _fiche


def _serveur(*fichiers):
    """Ordre exact de service._parse_and_stage."""
    parsed = parse_dsn_files([(n, t.encode("latin-1")) for n, t in fichiers])
    ecartees = retenir_les_declarations(parsed)
    anomalies = validate_parsed_dsn(parsed) + ecartees
    items, _summary = build_preview_items(parsed)
    cumuls = plan_cumul_items(parsed)
    return parsed, anomalies, items, cumuls


def _clos(texte, fin, motif="031"):
    return texte + f"S21.G00.62.001,'{fin}'\nS21.G00.62.002,'{motif}'\n"


def _apprenti(texte):
    return texte.replace("S21.G00.40.009,", "S21.G00.40.008,'65'\nS21.G00.40.009,", 1)


def test_apprentissage_fini_en_juillet_puis_cdi_en_septembre():
    """L6222-16 : « Si le contrat d'apprentissage est suivi de la signature d'un CDI
    [...] dans la même entreprise [...] La durée du contrat d'apprentissage est prise
    en compte pour [...] l'ancienneté » : aucune condition de continuité."""
    appr = _apprenti(_clos(_dsn("072026", salaire_010="1000.00", pas="0", nature="02",
                                debut_contrat="01092024", numero="00007"), "17072026"))
    cdi = _dsn("092026", salaire_010="2100.00", pas="0", nature="01",
               debut_contrat="01092026", numero="00002")
    fiche = _fiche(appr, cdi)
    assert fiche.get("seniority_reference_date") == "2024-09-01"


def test_cdd_suivi_d_un_cdi_intermittent_le_lendemain():
    """L1243-11 vaut pour tout CDI ; nature 07 = CDI intermittent (norme S21.G00.40.007)."""
    cdd = _clos(_dsn("032026", salaire_010="2000.00", pas="0", nature="02",
                     debut_contrat="05012026"), "31032026")
    cdi_int = _dsn("042026", salaire_010="2100.00", pas="0", nature="07",
                   debut_contrat="01042026", numero="00002")
    fiche = _fiche(cdd, cdi_int)
    assert fiche.get("seniority_reference_date") == "2026-01-05"


# --- c1a419c5b : durée ni en heures ni en jours -------------------------------

def test_temps_partiel_a_la_journee_le_libelle_dit_35_h_mais_la_fiche_dit_autre_chose():
    """Unité 12 (journée), temps partiel (modalité 20), 10 jours par mois : le motif
    affiché dit « 35 h retenues » ; la fiche doit donc porter 35 h."""
    texte = (_dsn("092026", salaire_010="1000.00", pas="0", quotite="10.00")
             .replace("S21.G00.40.011,'10'", "S21.G00.40.011,'12'")
             .replace("S21.G00.40.012,'151.67'", "S21.G00.40.012,'21.67'")
             .replace("S21.G00.40.014,'10'", "S21.G00.40.014,'20'"))
    _parsed, _, items, _ = _serveur(("f.dsn", texte))
    (sal,) = [it for it in items if it["item_type"] == "employee"]
    assert "duree_a_verifier" in sal["review_reasons"]
    assert sal["mapped_payload"]["duree_hebdomadaire"] == 35.0


def test_un_salarie_parti_n_a_pas_de_duree_a_verifier():
    """Même règle que le salaire (« un salarié sorti ne sera plus payé : son salaire
    n'est pas à relire ») : un parti n'a pas de durée à relire."""
    texte = _clos(_dsn("092026", salaire_010="2000.00", pas="0").replace(
        "S21.G00.40.011,'10'", "S21.G00.40.011,'12'"), "15092026")
    _, _, items, _ = _serveur(("f.dsn", texte))
    (sal,) = [it for it in items if it["item_type"] == "employee"]
    assert "duree_a_verifier" not in sal["review_reasons"]


def test_mise_a_jour_d_une_fiche_au_forfait_par_une_dsn_en_unite_99():
    """Cas MAJI du commit : cadre déclaré 99, « au forfait dans Martine ». Le motif dit
    « 35 h retenues, à vérifier » ; à la validation d'une fiche existante, la durée non
    lue ne devrait pas écraser le forfait de la fiche."""
    from unittest.mock import patch

    from app.modules.dsn_import.application.commit import commit_batch

    texte = _dsn("092026", salaire_010="6000.00", pas="0", quotite="0.00").replace(
        "S21.G00.40.011,'10'", "S21.G00.40.011,'99'")
    payload = _fiche(texte)
    assert payload["_duree_non_lue"]
    items = [{"id": "i", "item_type": "employee", "source_ref": "emp:12345678900011:1800175304789",
              "action": "update", "mapped_payload": payload}]
    existing = {"id": "e", "company_id": "co", "nir": "1800175304789", "user_id": "u",
                "is_forfait_jour": True, "duree_hebdomadaire": 35.0}
    with (
        patch("app.modules.dsn_import.application.commit.repo") as repo,
        patch("app.modules.dsn_import.application.commit.update_employee") as update_emp,
        patch("app.modules.dsn_import.application.commit.sync_employee_psc_catalog"),
    ):
        repo.get_batch.return_value = {"id": "b", "status": "previewed", "summary": {}}
        repo.list_items.return_value = items
        repo.find_company_by_siret.return_value = {"id": "co"}
        repo.find_employee_by_nir.return_value = existing
        repo.employee_has_column.return_value = True
        commit_batch("b")
    (appel,) = update_emp.call_args_list
    envoye = appel.args[1]
    assert envoye.get("is_forfait_jour") is not False


def test_cdd_fini_un_jeudi_veille_du_1er_mai_puis_cdi_le_lundi():
    """CDD clos le jeudi 30/04/2026, 1er mai férié (vendredi), CDI le lundi 04/05 :
    pas un jour travaillable entre les deux contrats."""
    cdd = _clos(_dsn("042026", salaire_010="2000.00", pas="0", nature="02",
                     debut_contrat="05012026"), "30042026")
    cdi = _dsn("052026", salaire_010="2100.00", pas="0", nature="01",
               debut_contrat="04052026", numero="00002")
    assert _fiche(cdd, cdi).get("seniority_reference_date") == "2026-01-05"
