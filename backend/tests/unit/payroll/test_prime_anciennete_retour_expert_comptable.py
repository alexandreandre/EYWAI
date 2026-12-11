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


# --- Relecture du 11/12/2026 ----------------------------------------------------------------------


def _ligne_plasturgie_39_h(prorata_aux_heures: bool):
    """Plasturgie, 39 h, 7 ans : 4,8 % du salaire de base (qui porte déjà ses heures sup structurelles)."""
    from copy import deepcopy

    from tests.unit.payroll.test_prime_anciennete_metallurgie import baremes_snapshot

    baremes = deepcopy(baremes_snapshot())
    baremes.setdefault("conventions_collectives", {})["idcc_0292"] = _enrich_cc_rules_with_seed(
        {"prime_anciennete": {"base_de_calcul": {"valeur": 1, "methode": "pourcentage_salaire_de_base"},
                              "bareme": [{"taux": 0.024, "annees_min": 3}, {"taux": 0.048, "annees_min": 6}]}},
        "0292",
    )
    parametres = {"effectif": 30}
    if prorata_aux_heures:
        parametres["prime_anciennete"] = {"prorata_mode_override": "heures_contrat"}
    ctx = ChargerContexte(
        {"date_entree": "2019-09-02", "statut": "Non-cadre", "duree_hebdomadaire": 39, "salaire_base": 2400.0,
         "type_contrat": "CDI", "convention_collective": {"idcc": "0292", "libelle": "Plasturgie"},
         "classification_conventionnelle": {"coefficient": 700}},
        {"adresse_code_postal": "01300", "parametres_paie": parametres},
        baremes,
    )
    ctx.year = 2026
    cal = [
        {"date_complete": j.isoformat(), "type": "travail_base", "heures": 7.8}
        for j in (NOVEMBRE[0] + timedelta(days=k) for k in range(30))
        if j.weekday() < 5
    ]
    return _ligne_prime(calculer_salaire_brut(ctx, cal, *NOVEMBRE, [], jours_maintien=set()))


def test_la_majoration_du_contrat_reste_a_la_metallurgie():
    """D1 : en plasturgie, la base porte déjà les heures sup structurelles ; un prorata aux heures
    choisi dans les réglages ne doit pas les compter une seconde fois."""
    assert _ligne_plasturgie_39_h(True)["gain"] == _ligne_plasturgie_39_h(False)["gain"]


def test_le_calcul_detaille_avec_du_temps_non_paye_s_additionne():
    """D3 : 39 h, une journée d'absence injustifiée (7,8 h) : chaque morceau est en heures rapportées à
    151,67 h, et leur somme donne le total imprimé."""
    import re

    cal = _calendrier_39_h({26: 3.0})
    cal = [c for c in cal if c["date_complete"] != "2026-11-17"]
    cal.append({"date_complete": "2026-11-17", "type": "absence_injustifiee_base", "heures": 7.8})
    ligne = _ligne_prime(calculer_salaire_brut(_contexte_39_h(), cal, *NOVEMBRE, [], jours_maintien=set()))
    explication = ligne["explication"]
    assert "temps non payé : 7,80 h du contrat" in explication
    morceau = re.search(r"Ce mois : (.*?) = ([\d ,]+) h", explication)
    assert morceau is not None
    signes = re.findall(r"([+−]) ([\d ]+,\d\d) h", morceau.group(1))
    base = float(re.match(r"([\d ]+,\d\d) h de base", morceau.group(1)).group(1).replace(" ", "").replace(",", "."))
    somme = base + sum((1 if s == "+" else -1) * float(v.replace(" ", "").replace(",", ".")) for s, v in signes)
    assert abs(somme - float(morceau.group(2).replace(" ", "").replace(",", "."))) <= 0.02


def test_la_seine_et_marne_en_2024_et_2025():
    assert _point("77140", date(2024, 6, 30))["valeur_point"] == 5.20
    assert _point("77140", date(2025, 6, 30))["valeur_point"] == 5.24
    assert _point("77140", date(2026, 3, 31))["valeur_point"] == 5.24
    assert _point("77140", date(2026, 6, 30))["valeur_point"] == 5.29


def test_la_simulation_lit_la_valeur_du_point_saisie():
    """D5 : la simulation de bulletin passe les réglages de la prime, comme le bulletin."""
    from app.modules.payroll.application.simulation_queries import (
        company_to_payroll_payload,
    )

    company = {"adresse_code_postal": "59000", "effectif": 20,
               "settings": {"parametres_paie": {"prime_anciennete": {"valeur_point_override": 4.8}}}}
    payload = company_to_payroll_payload(company, 2026)
    assert payload["parametres_paie"]["prime_anciennete"] == {"valeur_point_override": 4.8}
