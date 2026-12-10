"""Prime d'ancienneté de la métallurgie : retour de l'expert-comptable du 10/12/2026 (Silae).

Salarié à 39 h, classe 8 (2,90 %), 7 ans, société de Villette-d'Anthon (Isère), novembre 2026,
5 h sup du mois à 25 % : Silae verse 5,61 × 2,9 % × 100 × 7 × 179,58 ÷ 151,67 = 134,84 €, avec
179,58 = 151,67 + (17,33 h sup du contrat + 5 h sup du mois) × 1,25.

Trois écarts corrigés :
- A. le point : 5,61 € (territoire Isère et Hautes-Alpes en 2026), pas un point « national » de
  5,83 € qui n'existe pas (art. 142 : le point se fixe par territoire, annexe 8.1) ;
- B. les heures sup du contrat portent la prime avec leur majoration (art. 142 : elle « supporte »
  les majorations pour heures supplémentaires) ;
- D. la ligne dit son calcul, comme le détail de Silae.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.modules.collective_agreements.rules.prime_calcul import (
    message_point_introuvable,
    resolve_prime_anciennete_config,
)
from app.modules.payroll.engine.baremes_loader import _enrich_cc_rules_with_seed
from app.modules.payroll.engine.calcul_brut import calculer_salaire_brut
from app.modules.payroll.engine.contexte import ChargerContexte
from tests.unit.payroll.test_prime_anciennete_metallurgie import _metallurgie_baremes

pytestmark = pytest.mark.unit

NOVEMBRE = (date(2026, 11, 1), date(2026, 11, 30))

#: Les règles telles que la base les porte (point « national » de 5,83 €, base à 5,57 €).
EN_BASE = {
    "prime_anciennete": {
        "base_de_calcul": {"valeur": 5.57, "methode": "valeur_du_point"},
        "valeurs_point": [
            {"valeur": 5.83, "zone_type": "national", "departements": [], "zone_libelle": "National"},
            {"valeur": 5.7, "zone_type": "departemental", "departements": ["79"], "zone_libelle": "Deux-Sèvres"},
        ],
    }
}


def _prime_comme_le_bulletin():
    return _enrich_cc_rules_with_seed(EN_BASE, "3248")["prime_anciennete"]


def _point(code_postal: str, jour: date):
    entreprise = {"adresse": {"code_postal": code_postal}}
    return resolve_prime_anciennete_config(_prime_comme_le_bulletin(), entreprise, a_la_date=jour)


# --- A. Le point du territoire ----------------------------------------------------------------


@pytest.mark.parametrize(
    "code_postal, jour, attendu",
    [
        ("38280", date(2026, 11, 30), 5.61),  # Isère et Hautes-Alpes 2026
        ("38280", date(2025, 11, 30), 5.50),  # … 2025
        ("05000", date(2026, 11, 30), 5.61),  # Hautes-Alpes, même territoire
        ("42400", date(2026, 11, 30), 5.48),  # Loire et arrondissement d'Yssingeaux
        ("69003", date(2026, 11, 30), 5.10),  # Rhône
        ("75011", date(2026, 11, 30), 5.29),  # Région parisienne
        ("31000", date(2025, 11, 30), 5.38),  # Midi-Pyrénées 2025
        ("31000", date(2026, 11, 30), 5.47),  # Occitanie 2026
        ("34000", date(2026, 11, 30), 5.47),  # Occitanie 2026 (Hérault)
        ("17000", date(2026, 11, 30), 5.91),  # Charente-Maritime : pas encore de 2026, 2025 reste
        ("20000", date(2026, 11, 30), 4.15),  # Corse
        ("23000", date(2026, 11, 30), 5.78),  # Creuse : Limousin (annexe 8.1)
        ("79140", date(2026, 11, 30), 5.80),  # Deux-Sèvres, entrée datée à l'extension
        ("77140", date(2026, 11, 30), 5.29),  # Seine-et-Marne, idem
    ],
)
def test_le_point_est_celui_du_territoire(code_postal, jour, attendu):
    resolu = _point(code_postal, jour)
    assert resolu["valeur_point"] == attendu
    assert resolu["valeur_point_source"] == "zone"


@pytest.mark.parametrize("code_postal", ["59000", "76600", "97100"])
def test_sans_territoire_connu_ni_point_national_ni_valeur_de_base(code_postal):
    """Le Nord et la Seine-Maritime se partagent entre plusieurs territoires ; l'outre-mer n'en a
    pas au tableau. Ni les 5,83 € « nationaux » ni les 5,57 € de la base ne les remplacent."""
    resolu = _point(code_postal, date(2026, 11, 30))
    assert resolu["valeur_point"] is None
    assert resolu["valeur_point_source"] is None


def test_la_saisie_de_la_societe_remplace_le_point():
    entreprise = {
        "adresse": {"code_postal": "59000"},
        "parametres_paie": {"prime_anciennete": {"valeur_point_override": 4.8}},
    }
    resolu = resolve_prime_anciennete_config(
        _prime_comme_le_bulletin(), entreprise, a_la_date=date(2026, 11, 30)
    )
    assert resolu["valeur_point"] == 4.8
    assert resolu["valeur_point_source"] == "societe"


def test_l_exception_du_territoire_se_lit():
    """Isère : le canton de Pont-de-Chéruy et La Verpillière relèvent du Rhône (annexe 8.1)."""
    resolu = _point("38280", date(2026, 11, 30))
    assert resolu["zone_libelle"].startswith("Isère et Hautes-Alpes")
    assert "Pont-de-Chéruy" in resolu["zone_precision"]


def test_l_alerte_dit_quoi_faire():
    nord = message_point_introuvable("59000")
    assert "Flandre" in nord and "Paramètres paie" in nord
    inconnu = message_point_introuvable("97100")
    assert "97100" in inconnu and "Paramètres paie" in inconnu


# --- B et D. Le cas de l'expert-comptable, par le vrai calcul du brut ----------------------------


def _contexte_39_h():
    employee = {
        "date_entree": "2019-09-02",
        "statut": "Non-cadre",
        "duree_hebdomadaire": 39,
        "salaire_base": 3100.0,
        "type_contrat": "CDI",
        "convention_collective": {"idcc": "3248", "libelle": "Métallurgie"},
        "classification_conventionnelle": {"classe_emploi": 8, "coefficient": 8},
    }
    company = {
        "adresse_code_postal": "38280",
        "identification": {"adresse": {"code_postal": "38280"}},
        "parametres_paie": {"effectif": 30},
    }
    ctx = ChargerContexte(employee, company, _metallurgie_baremes())
    ctx.year = 2026
    return ctx


def _calendrier_39_h(heures_sup: dict[int, float]):
    cal = []
    jour = NOVEMBRE[0]
    while jour <= NOVEMBRE[1]:
        if jour.weekday() < 5:
            cal.append({"date_complete": jour.isoformat(), "type": "travail_base", "heures": 7.8})
            if jour.day in heures_sup:
                cal.append(
                    {"date_complete": jour.isoformat(), "type": "travail_hs25", "heures": heures_sup[jour.day]}
                )
        jour += timedelta(days=1)
    return cal


def _ligne_prime(resultat):
    for ligne in resultat["lignes_composants_brut"]:
        if "anciennet" in str(ligne.get("libelle") or "").lower():
            return ligne
    return None


def test_le_bulletin_de_l_expert_comptable_au_centime():
    resultat = calculer_salaire_brut(
        _contexte_39_h(), _calendrier_39_h({19: 2.0, 26: 3.0}), *NOVEMBRE, [], jours_maintien=set()
    )
    ligne = _ligne_prime(resultat)
    assert ligne is not None
    assert ligne["gain"] == 134.84
    assert "heures sup majorées comprises" in ligne["libelle"]


def test_la_ligne_dit_son_calcul():
    resultat = calculer_salaire_brut(
        _contexte_39_h(), _calendrier_39_h({19: 2.0, 26: 3.0}), *NOVEMBRE, [], jours_maintien=set()
    )
    explication = _ligne_prime(resultat)["explication"]
    assert "Isère et Hautes-Alpes" in explication
    assert "5,61 €" in explication and "2,90 %" in explication and "7 ans" in explication
    assert "113,88 €" in explication  # mois plein à 35 h
    assert "21,66 h (heures sup du contrat majorées)" in explication
    assert "6,25 h (heures sup du mois majorées)" in explication
    assert "179,58 h" in explication and "134,84 €" in explication


def test_sans_heures_sup_du_mois_le_contrat_de_39_h_seul():
    """(151,67 + 17,33 × 1,25) ÷ 151,67 : 113,883 × 1,142826 = 130,15 €."""
    resultat = calculer_salaire_brut(
        _contexte_39_h(), _calendrier_39_h({}), *NOVEMBRE, [], jours_maintien=set()
    )
    assert _ligne_prime(resultat)["gain"] == round(113.88 * round((151.67 + 17.33 * 1.25) / 151.67, 6), 2)
