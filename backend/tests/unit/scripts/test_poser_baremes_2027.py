"""Pose des barèmes de 2027 : les valeurs officielles, sans toucher au reste du barème."""

from __future__ import annotations

import copy
from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.payroll.engine.calcul_net import grille_pas_du_mois
from app.modules.payroll.engine.calcul_reduction_generale import PRIME_IJ_PREVOYANCE
from scraping.primes.primes import CATALOGUE
from scripts.poser_baremes_2027 import POSES, baremes_2027, differences

pytestmark = pytest.mark.unit


def _grille(periode: str, premiere_borne: int) -> list[dict]:
    return [{"zone": "metropole", "periode": periode, "tranches": [{"taux": 0, "plafond": premiere_borne}]}]


def _actifs() -> dict:
    sejour = {"repas": 1, "logement_province": 1, "logement_paris_banlieue": 1}
    return {
        "baremes_figes_2026": {},
        "smic": {
            "annee": 2026, "cas_general": 12.51,
            "historique": [{"date_debut": "2026-01-01", "cas_general": 12.02},
                           {"date_debut": "2026-12-01", "cas_general": 12.51}],
        },
        "pss": {"annuel": 48060, "trimestriel": 12015, "mensuel": 4005, "quinzaine": 2003,
                "hebdomadaire": 924, "journalier": 220, "horaire": 30},
        "reduction_generale": {
            "annee": 2026, "tmin": 0.02, "p": 1.75, "smic_reference_horaire": 12.02,
            "tdelta": {"fnal_moins_50": 0.3781, "fnal_50_et_plus": 0.3821},
        },
        "cotisations": {"cotisations": [
            {"id": "securite_sociale_maladie", "patronal_plein": 0.13, "patronal_reduit": 0.07,
             "salarial_Alsace_Moselle": 0.013},
            {"id": "ags", "patronal": 0.0025},
        ]},
        "quotite_saisissable": {
            "par_annee": {"2026": {
                "tranches": [{"fraction": f, "jusqu_a_annuel": None}
                             for f in ("1/20", "1/10", "1/5", "1/4", "1/3", "2/3", "1")],
                "majoration_annuelle_par_personne_a_charge": 1740,
            }},
            "solde_insaisissable": [{"date_debut": "2026-04-01", "montant_mensuel": 651.69}],
        },
        "taux_interet_legal": {"taux_annuel": 0.0275, "semestre": "2026-S2"},
        "avantages_en_nature": {"repas": 5.5, "titre": 7.32, "logement": []},
        "frais_pro": {"FRAIS_PRO": [{"sections": {
            "repas": {}, "petit_deplacement": [{"km_min": 5, "montant": 3}],
            "teletravail": {"indemnite_avec_accord": {}, "indemnite_sans_accord": {},
                            "materiel_informatique_perso": {}},
            "grand_deplacement": {"metropole": [
                {**sejour, "periode_sejour": "au-delà du 24emois et jusqu’au 72emois"},
                {**sejour, "periode_sejour": "au-delà du 3emois et jusqu’au 24emois"},
                {**sejour, "periode_sejour": "pour les 3 premiers mois"},
            ]},
            "mutation_professionnelle": {"hebergement_definitif": {}, "hebergement_provisoire": {}},
        }}]},
        "pas": {"baremes": _grille("mensuel_2026", 1635),
                "historique": [{"date_debut": "2026-05-01", "baremes": _grille("mensuel_2026", 1635)}]},
        # L'état de la base après la synchronisation du 01/01/2027 : une prime manque.
        "primes": {"primes": [{**p, "libelle": f"{p['libelle']} (base)"} for p in CATALOGUE["primes"]
                              if p["id"] != PRIME_IJ_PREVOYANCE]},
    }


def test_les_valeurs_de_2027_sans_toucher_au_reste():
    actifs = _actifs()
    temoin = copy.deepcopy(actifs)
    n = baremes_2027(actifs)
    assert actifs == temoin  # l'entrée n'est pas modifiée
    assert set(n) == set(POSES)
    assert n["pss"]["mensuel"] == 4075
    assert n["reduction_generale"]["tdelta"] == {"fnal_moins_50": 0.3778, "fnal_50_et_plus": 0.3818}
    # Le SMIC de référence reste celui de janvier 2026, et aucun palier n'est ajouté.
    assert n["reduction_generale"]["smic_reference_horaire"] == 12.02
    assert n["smic"] == {**actifs["smic"], "annee": 2027}
    maladie, ags = n["cotisations"]["cotisations"]
    assert (maladie["patronal_plein"], maladie["patronal_reduit"]) == (0.1293, 0.0693)
    assert maladie["salarial_Alsace_Moselle"] == 0.013
    assert ags == {"id": "ags", "patronal": 0.0025}
    quotite = n["quotite_saisissable"]
    assert quotite["par_annee"]["2026"] == actifs["quotite_saisissable"]["par_annee"]["2026"]
    assert quotite["par_annee"]["2027"]["tranches"][0] == {"fraction": "1/20", "jusqu_a_annuel": 4600}
    assert quotite["par_annee"]["2027"]["tranches"][-1] == {"fraction": "1", "jusqu_a_annuel": None}
    sections = n["frais_pro"]["FRAIS_PRO"][0]["sections"]
    assert sections["petit_deplacement"] == [{"km_min": 5, "montant": 3}]
    assert [ligne["repas"] for ligne in sections["grand_deplacement"]["metropole"]] == [15.30, 18.50, 21.80]


def test_la_prime_effacee_par_la_synchronisation_revient_sans_toucher_aux_autres():
    actifs = _actifs()
    avant = actifs["primes"]["primes"]
    apres = baremes_2027(actifs)["primes"]["primes"]
    assert apres[: len(avant)] == avant
    (remise,) = apres[len(avant):]
    assert remise["id"] == PRIME_IJ_PREVOYANCE
    assert remise["soumise_a_cotisations"] is remise["soumise_a_impot"] is True


def test_rejoue_il_n_y_a_plus_rien_a_ecrire():
    actifs = _actifs()
    assert baremes_2027({**actifs, **baremes_2027(actifs)}) == {}


def test_refuse_sans_les_baremes_de_2026_figes():
    actifs = _actifs()
    del actifs["baremes_figes_2026"]
    with pytest.raises(SystemExit, match="figer_baremes"):
        baremes_2027(actifs)


@pytest.mark.parametrize(
    "fin, premiere_borne", [(date(2027, 1, 31), 1635), (date(2027, 2, 28), 1635), (date(2027, 3, 31), 1671)]
)
def test_la_grille_d_impot_de_2027_ne_joue_qu_a_partir_de_mars(fin, premiere_borne):
    pas = baremes_2027(_actifs())["pas"]
    ctx = SimpleNamespace(
        baremes={"pas": pas["baremes"], "pas_historique": pas["historique"]},
        date_fin_periode=fin,
        alertes_baremes=[],
    )
    grille = grille_pas_du_mois(ctx)
    metropole = next(g for g in grille if g["zone"] == "metropole")
    assert metropole["tranches"][0]["plafond"] == premiere_borne
    assert ctx.alertes_baremes == []  # la grille courante est bien datée


def test_les_differences_se_lisent_une_par_ligne():
    assert differences({"a": {"b": 1}, "c": 2}, {"a": {"b": 3}, "c": 2}) == ["a.b : 1 → 3"]
