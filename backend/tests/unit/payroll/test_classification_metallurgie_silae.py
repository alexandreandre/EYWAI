"""Classification de la métallurgie : le format de Silae, les 18 classes, la grille 2026.

Mail de l'expert-comptable du 03/12/2026 (« dans la CC j'ai le groupe D classe 8 ») :
- Silae écrit le niveau DSN (S21.G00.40.041) « Groupe,D,Classe,8, », que Martine ne lisait
  pas (seul « 8 D » de Quadra l'était) : pas de classe, donc pas de prime d'ancienneté ;
- la liste proposée dans la fiche était inventée (25 lignes à coefficient) ; la convention
  du 07/02/2022 a 18 classes, deux par groupe de A à I, sans coefficient (art. 62.1) ;
- la grille de la convention, étiquetée « 2025 », portait le barème de 2024.

LEWIS et Cartol lisent déjà « 8 D » et leurs bulletins sont justes : ils ne bougent pas.
Données fictives.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import date
from itertools import pairwise

import pytest

from app.modules.collective_agreements.domain.classification import (
    groupe_de_la_classe,
    lire_niveau_metallurgie,
    normalize_classification_for_payroll,
)
from app.modules.collective_agreements.rules.schema import (
    CCRulesDocument,
    document_to_engine_rules,
)
from app.modules.collective_agreements.rules.seeds import get_seed
from app.modules.collective_agreements.rules.seeds.metallurgie_3248 import (
    CLASSES_EMPLOI,
    SMH_ANNUEL_PAR_ANNEE,
    classifications_de_la_convention,
)
from app.modules.payroll.engine.contexte import ChargerContexte
from app.modules.payroll.engine.indemnite_licenciement_metallurgie import (
    groupe_d_emplois,
)
from app.modules.payroll.engine.prime_anciennete import calculer_ligne_prime_anciennete
from tests.unit.payroll.fixtures.baremes_snapshot import baremes_snapshot
from tests.unit.payroll.profils_salaries import DEUX_GENERATEURS, banc  # noqa: F401

pytestmark = pytest.mark.unit


# --- Lecture du niveau DSN ---------------------------------------------------------------


@pytest.mark.parametrize(
    "niveau, attendu",
    [
        ("Groupe,D,Classe,8,", (8, "D")),
        ("Groupe,A,Classe,1,", (1, "A")),
        ("Groupe,F,Classe,11,", (11, "F")),
        ("Groupe,D,Classe,8", (8, "D")),
        (" groupe , d , classe , 8 , ", (8, "D")),
        ("D8", (8, "D")),
        ("D 8", (8, "D")),
    ],
)
def test_le_format_de_silae_et_la_designation_de_la_convention_se_lisent(niveau, attendu):
    assert lire_niveau_metallurgie(niveau) == attendu


@pytest.mark.parametrize(
    "niveau, attendu",
    [("8 D", (8, "D")), ("1 A", (1, "A")), ("11 F", (11, "F")), ("15 H", (15, "H")), ("7", (7, ""))],
)
def test_le_format_de_quadra_se_lit_comme_avant(niveau, attendu):
    """LEWIS et Cartol : les niveaux réellement présents dans leurs fiches."""
    assert lire_niveau_metallurgie(niveau) == attendu


@pytest.mark.parametrize(
    "niveau", ["Groupe,,Classe,,", "Apprenti", "710", "NC", "", None, "Groupe,D,Classe,19,", "0", "19 I"]
)
def test_un_niveau_illisible_ne_donne_aucune_classe(niveau):
    assert lire_niveau_metallurgie(niveau) is None
    assert "classe_emploi" not in normalize_classification_for_payroll({"idcc": "3248", "niveau_dsn": niveau})


def test_silae_et_quadra_donnent_la_meme_classification_au_moteur():
    silae = normalize_classification_for_payroll({"idcc": "3248", "niveau_dsn": "Groupe,D,Classe,8,"})
    quadra = normalize_classification_for_payroll({"idcc": "3248", "niveau_dsn": "8 D"})
    for cle in ("classe_emploi", "classe", "groupe"):
        assert silae[cle] == quadra[cle]
    assert silae["classe_emploi"] == 8 and silae["groupe"] == "D"


def test_une_classe_choisie_sur_la_fiche_reste_prioritaire():
    lu = normalize_classification_for_payroll(
        {"idcc": "3248", "niveau_dsn": "Groupe,D,Classe,8,", "classe_emploi": 7}
    )
    assert lu["classe_emploi"] == 7


@pytest.mark.parametrize(
    "classification, groupe",
    [
        ({"niveau_dsn": "Groupe,D,Classe,8,"}, "D"),
        ({"niveau_dsn": "8 D"}, "D"),
        ({"niveau_dsn": "7", "idcc": "3248"}, "D"),
        ({"niveau_dsn": "7"}, ""),
        ({"niveau_dsn": "Groupe,,Classe,,"}, ""),
    ],
)
def test_le_groupe_pour_l_indemnite_de_licenciement_et_les_conges(classification, groupe):
    assert groupe_d_emplois(classification) == groupe


# --- Les 18 classes et la grille ---------------------------------------------------------


def test_les_dix_huit_classes_de_l_article_62_1():
    assert [c for _, c, _, _ in CLASSES_EMPLOI] == list(range(1, 19))
    assert [g for g, _, _, _ in CLASSES_EMPLOI] == [g for g in "ABCDEFGHI" for _ in (1, 2)]
    # Cotations de 6 à 60 points, contiguës : 6-9 pour la classe 1, puis trois points par classe.
    assert CLASSES_EMPLOI[0][2:] == (6, 9)
    assert CLASSES_EMPLOI[7] == ("D", 8, 28, 30)
    assert CLASSES_EMPLOI[-1][2:] == (58, 60)
    for (_, _, _, fin), (_, _, debut, _) in pairwise(CLASSES_EMPLOI):
        assert debut == fin + 1
    for groupe, classe, _, _ in CLASSES_EMPLOI:
        assert groupe_de_la_classe(classe) == groupe


def test_la_liste_de_la_fiche_n_a_ni_coefficient_ni_groupe_invente():
    liste = classifications_de_la_convention()
    assert len(liste) == 18
    assert {"groupe_emploi": "D", "classe_emploi": 8} in liste
    assert all(set(ligne) == {"groupe_emploi", "classe_emploi"} for ligne in liste)
    assert {ligne["groupe_emploi"] for ligne in liste} == set("ABCDEFGHI")


def test_la_grille_de_la_convention_est_celle_de_2026_et_datee():
    grille = get_seed("3248").grille
    assert grille.date_effet == "2026-01-01"
    assert "2026" in (grille.source_titre or "")
    par_classe = {int(m.coefficient): m.valeur for m in grille.minima}
    assert par_classe[8] == round(28_700 / 12, 2) == 2391.67
    assert par_classe == {c: round(v / 12, 2) for c, v in SMH_ANNUEL_PAR_ANNEE[2026].items()}


# --- Prime d'ancienneté D8 ---------------------------------------------------------------


def _contexte(classification, *, date_entree="2016-01-04"):
    baremes = deepcopy(baremes_snapshot())
    seed = get_seed("3248")
    doc = CCRulesDocument(idcc="3248", grilles_salaires=[seed.grille])  # type: ignore[list-item]
    doc.prime_anciennete = seed.prime
    baremes.setdefault("conventions_collectives", {})["idcc_3248"] = document_to_engine_rules(doc)
    return ChargerContexte(
        {
            "date_entree": date_entree,
            "statut": "Non-cadre",
            "duree_hebdomadaire": 35.0,
            "salaire_base": 2400.0,
            "convention_collective": {"idcc": "3248", "libelle": "Métallurgie"},
            "classification_conventionnelle": normalize_classification_for_payroll(classification),
        },
        {"parametres_paie": {"effectif": 20}, "adresse": {"code_postal": "39100"}},
        baremes,
    )


def _prime(niveau):
    contexte = _contexte({"idcc": "3248", "niveau_dsn": niveau})
    return calculer_ligne_prime_anciennete(
        contexte, date_debut_periode=date(2026, 11, 1), date_fin_periode=date(2026, 11, 30)
    )


def test_prime_d_anciennete_d8_au_format_de_silae():
    """10 ans, classe 8, société du Jura : 5,22 € × 2,90 % × 100 × 10 = 151,38 € (point du Jura
    en 2026 ; il n'existe pas de point national, les 5,83 € d'avant étaient inventés)."""
    ligne = _prime("Groupe,D,Classe,8,")
    assert ligne is not None
    assert "classe 8" in ligne["libelle"]
    assert ligne["gain"] == pytest.approx(151.38, abs=0.01)
    assert ligne == _prime("8 D")


def test_sans_classe_lisible_pas_de_prime():
    assert _prime("Groupe,,Classe,,") is None


# --- Les deux générateurs, au bac à sable ------------------------------------------------


@pytest.fixture
def banc_metallurgie(monkeypatch, request):
    """Le banc des profils, sous la convention de la métallurgie (règles du seed)."""
    from tests.unit.payslips import test_theoreme_chemin_complet as theoreme

    vrai = theoreme._baremes_de_paie

    def baremes_metallurgie():
        baremes = vrai()
        seed = get_seed("3248")
        doc = CCRulesDocument(idcc="3248", grilles_salaires=[seed.grille])  # type: ignore[list-item]
        doc.prime_anciennete = seed.prime
        baremes.setdefault("conventions_collectives", {})["idcc_3248"] = document_to_engine_rules(doc)
        return baremes

    monkeypatch.setattr(theoreme, "_baremes_de_paie", baremes_metallurgie)
    le_banc = request.getfixturevalue("banc")
    from app.modules.payroll.documents import payslip_generator as pg
    from app.modules.payroll.documents import payslip_generator_forfait as pgf

    convention = {"idcc": "3248", "libelle": "Métallurgie"}
    monkeypatch.setattr(pg, "build_convention_collective_payload", lambda *_a, **_k: dict(convention))
    monkeypatch.setattr(pgf, "build_convention_collective_payload", lambda *_a, **_k: dict(convention))
    return le_banc


def _lignes_prime(donnees):
    trouvees = []

    def parcourir(noeud):
        if isinstance(noeud, dict):
            if str(noeud.get("libelle") or "").startswith("Prime d'ancienneté"):
                trouvees.append(noeud)
            for valeur in noeud.values():
                parcourir(valeur)
        elif isinstance(noeud, list):
            for valeur in noeud:
                parcourir(valeur)

    parcourir(donnees)
    return trouvees


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_prime_d_anciennete_d8_silae_aux_deux_generateurs(banc_metallurgie, profil):
    """Un non-cadre D8 entré en 2020 (6 ans en octobre 2026), aux heures et au forfait jours :
    « Groupe,D,Classe,8, » donne la même prime que « 8 D », et plus rien quand le niveau est vide."""

    def generer(niveau):
        return banc_metallurgie.generer(
            profil,
            fiche_en_plus={
                "statut": "Non-Cadre",
                "idcc": "3248",
                "classification_conventionnelle": {"idcc": "3248", "niveau_dsn": niveau},
            },
        )

    silae = _lignes_prime(generer("Groupe,D,Classe,8,"))
    assert silae, "aucune ligne de prime d'ancienneté"
    assert any("classe 8" in str(l.get("libelle")) for l in silae)
    assert silae == _lignes_prime(generer("8 D"))
    assert not _lignes_prime(generer("Groupe,,Classe,,"))
