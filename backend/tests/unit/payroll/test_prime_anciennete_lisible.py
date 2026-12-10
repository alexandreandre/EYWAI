"""E1 (retour d'Elsa du 03/12, LEWIS) : la prime d'ancienneté de la métallurgie se lit.

« 3.80 % » imprimé seul dans le libellé se lisait comme le montant de la prime (« toujours à
3,80 au lieu de 211 »). Désormais : le taux de la classe est dit en mots, à la virgule
(« classe 10 au taux de 3,8 % ») ; la base est le nombre d'années, le taux la valeur d'une année
ce mois-ci, et base × taux redonne le montant au centime, même lu à quatre décimales comme sur le
PDF. Aucun montant ne change : les montants attendus sont ceux d'avant E1.

Deux profils, chacun par le générateur qui l'imprime : un salarié aux heures (heures sup, prorata
au-dessus de 1) et un salarié au forfait jours (majoration de 30 %, prorata sous 1, comme
l'activité partielle d'octobre chez LEWIS).
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.collective_agreements.rules.prime_calcul import (
    calculer_prime_anciennete_plein_mois,
)
from app.modules.payroll.engine import calcul_brut, calcul_brut_forfait
from app.modules.payroll.engine.contexte import ChargerContexte
from app.modules.payroll.engine.prime_anciennete import calculer_ligne_prime_anciennete
from app.modules.payroll.engine.temps_travail_mois import TempsDuMois
from tests.unit.payroll.test_prime_anciennete_metallurgie import _metallurgie_baremes

pytestmark = pytest.mark.unit

DEBUT = date(2026, 10, 1)
FIN = date(2026, 10, 31)


def _contexte(*, forfait: bool, classe: int, date_entree: str, point: float = 5.29):
    employee = {
        "date_entree": date_entree,
        "statut": "Non-cadre",
        "duree_hebdomadaire": 35,
        "salaire_base": 3831.39,
        "is_forfait_jour": forfait,
        "convention_collective": {"idcc": "3248", "libelle": "Métallurgie"},
        "classification_conventionnelle": {"classe_emploi": classe, "coefficient": classe},
    }
    company = {
        "adresse_code_postal": "77140",
        "identification": {"adresse": {"code_postal": "77140"}},
        "parametres_paie": {"effectif": 40, "prime_anciennete": {"valeur_point_override": point}},
    }
    return ChargerContexte(employee, company, _metallurgie_baremes())


def _avec_prorata(ctx):
    regles = ctx.baremes["conventions_collectives"]["idcc_3248"]["prime_anciennete"]
    regles["prorata"] = {"enabled": True, "mode": "heures_contrat"}
    return ctx


def _imprime(ligne: dict) -> float:
    """Ce que le PDF imprime : base à deux décimales, taux à quatre, produit au centime."""
    return round(round(ligne["quantite"], 2) * round(ligne["taux"], 4), 2)


def test_forfait_jours_classe_10_comme_le_bulletin_d_octobre_de_lewis():
    """Classe 10 (3,8 %), point de Seine-et-Marne 5,29 €, 10 ans, forfait jours, 80 % du mois payé
    (activité partielle) : 5,29 × 3,8 × 10 = 201,02 € ; × 1,3 = 261,33 € ; × 0,8 = 209,06 €."""
    ctx = _avec_prorata(_contexte(forfait=True, classe=10, date_entree="2016-09-05"))
    temps = TempsDuMois(unite="jours", reference=20.0, activite_partielle=4.0)

    ligne = calcul_brut_forfait._calculer_prime_anciennete(
        ctx, date_debut_periode=DEBUT, date_fin_periode=FIN, temps_du_mois=temps
    )

    assert ligne is not None
    assert ligne["gain"] == 209.06
    assert ligne["libelle"] == (
        "Prime d'ancienneté (10 ans, classe 10 au taux de 3,8 %, "
        "majorée de 30 % au forfait jours, au prorata du temps payé)"
    )
    assert "3.80" not in ligne["libelle"] and "3,80" not in ligne["libelle"]
    assert ligne["quantite"] == 10.0
    assert ligne["taux"] == pytest.approx(20.906, abs=1e-6)
    assert _imprime(ligne) == ligne["gain"]


def test_heures_avec_heures_sup_le_taux_porte_le_prorata_et_le_produit_tombe_juste():
    """Aux heures, 5 ans, classe 4 (1,95 %) : 5,29 × 1,95 × 5 = 51,58 € pour un mois plein ;
    les heures sup majorées portent le prorata au-dessus de 1."""
    ctx = _avec_prorata(_contexte(forfait=False, classe=4, date_entree="2021-06-14"))
    temps = TempsDuMois(unite="heures", reference=151.67, heures_sup_majorees=10.0 * 1.25)

    ligne = calcul_brut._calculer_prime_anciennete(
        ctx, date_debut_periode=DEBUT, date_fin_periode=FIN, temps_du_mois=temps
    )

    assert ligne is not None
    assert ligne["gain"] == round(51.58 * (151.67 + 12.5) / 151.67, 2)
    # Des heures sup seules font monter la prime : le libellé le dit, sans « au prorata »
    # (retour d'Elsa du 09/12/2026).
    assert ligne["libelle"] == "Prime d'ancienneté (5 ans, classe 4 au taux de 1,95 %, heures sup majorées comprises)"
    assert ligne["quantite"] == 5.0
    assert _imprime(ligne) == ligne["gain"]


def test_mois_plein_le_taux_est_la_valeur_d_une_annee():
    """Sans prorata : le taux est exactement point × taux de la classe × 100 (5,29 × 3,8 = 20,102)."""
    ligne = calculer_ligne_prime_anciennete(
        _contexte(forfait=False, classe=10, date_entree="2016-09-05"),
        date_debut_periode=DEBUT,
        date_fin_periode=FIN,
    )
    assert ligne is not None
    assert ligne["gain"] == 201.02
    assert ligne["libelle"] == "Prime d'ancienneté (10 ans, classe 10 au taux de 3,8 %)"
    assert (ligne["quantite"], ligne["taux"]) == (10.0, 20.102)


@pytest.mark.parametrize("forfait", [False, True])
@pytest.mark.parametrize("classe", [1, 4, 7, 10, 14, 18])
@pytest.mark.parametrize("entree", ["2023-06-01", "2019-01-15", "2008-03-01", "1990-09-01"])
@pytest.mark.parametrize("payees", [20.0, 17.0, 13.5, 23.0])
def test_base_fois_taux_redonne_toujours_le_montant_au_centime(forfait, classe, entree, payees):
    ctx = _avec_prorata(_contexte(forfait=forfait, classe=classe, date_entree=entree, point=5.80))
    if payees <= 20.0:
        temps = TempsDuMois(unite="jours", reference=20.0, absences_non_payees=20.0 - payees)
    else:
        temps = TempsDuMois(unite="jours", reference=20.0, heures_sup_majorees=payees - 20.0)
    ligne = calculer_ligne_prime_anciennete(
        ctx, date_debut_periode=DEBUT, date_fin_periode=FIN, temps_du_mois=temps
    )
    if ligne is None:
        return
    assert _imprime(ligne) == ligne["gain"]
    assert ligne["quantite"] == float(int(ligne["quantite"]))


def test_hors_metallurgie_la_presentation_ne_bouge_pas():
    """Barème en pourcentage du salaire (plasturgie, Colorplast) : base = salaire, taux du barème."""
    resultat = calculer_prime_anciennete_plein_mois(
        regles_prime={
            "bareme": [{"annees_min": 3, "taux": 0.024}],
            "base_de_calcul": {"methode": "pourcentage_salaire_de_base", "valeur": 1.0},
        },
        contrat={},
        anciennete_annees=4.0,
        salaire_base_mensuel=2000.0,
        minima_applicables=[],
    )
    assert resultat is not None
    assert resultat.libelle == "Prime d'ancienneté (4 ans, 2,4 %)"
    assert resultat.base_plein_mois == 2000.0


def test_heures_sup_et_activite_partielle_le_libelle_dit_les_deux():
    """42 h d'activité partielle et 10 h sup à 25 % : la prime baisse avec le temps payé et monte
    avec les heures sup majorées (art. 142) ; le libellé dit les deux."""
    ctx = _avec_prorata(_contexte(forfait=False, classe=4, date_entree="2021-06-14"))
    temps = TempsDuMois(
        unite="heures", reference=151.67, activite_partielle=42.0, heures_sup_majorees=10.0 * 1.25
    )

    ligne = calcul_brut._calculer_prime_anciennete(
        ctx, date_debut_periode=DEBUT, date_fin_periode=FIN, temps_du_mois=temps
    )

    assert ligne is not None
    assert ligne["libelle"] == (
        "Prime d'ancienneté (5 ans, classe 4 au taux de 1,95 %, "
        "au prorata du temps payé, heures sup majorées comprises)"
    )
    assert _imprime(ligne) == ligne["gain"]


@pytest.mark.parametrize("heures", [0.1, 4.0, 7.3, 22.74, 39.9])
def test_un_mois_plein_avec_des_heures_sup_n_est_jamais_dit_au_prorata(heures):
    """L'arrondi du ratio à six décimales ne doit pas faire revenir « au prorata »
    sur un mois plein (relecture du 10/12 : 197 cas sur 399 de 0,1 à 39,9 h)."""
    ctx = _avec_prorata(_contexte(forfait=False, classe=4, date_entree="2021-06-14"))
    temps = TempsDuMois(unite="heures", reference=151.67, heures_sup_majorees=heures * 1.25)

    ligne = calcul_brut._calculer_prime_anciennete(
        ctx, date_debut_periode=DEBUT, date_fin_periode=FIN, temps_du_mois=temps
    )

    assert ligne["libelle"] == (
        "Prime d'ancienneté (5 ans, classe 4 au taux de 1,95 %, heures sup majorées comprises)"
    )
