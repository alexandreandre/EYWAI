"""Lecture du salaire de base mensuel appliqué par un bulletin déjà généré."""

import pytest

from app.modules.payroll.engine.salaire_paye import (
    base_mensuelle_du_bulletin,
    heures_base_mensuelles,
    heures_contrat_mensuelles,
)

pytestmark = pytest.mark.unit


class TestHeuresBaseMensuelles:
    def test_temps_plein_et_39h_donnent_151_67(self):
        assert heures_base_mensuelles(35) == 151.67
        assert heures_base_mensuelles(39) == 151.67
        assert heures_base_mensuelles(None) == 151.67

    def test_temps_partiel_au_prorata(self):
        assert heures_base_mensuelles(24) == 104.0


class TestBaseMensuelleDuBulletin:
    def test_valeur_memorisee_prioritaire(self):
        data = {
            "parametres": {"salaire_base_mensuel": 1867.06},
            "calcul_du_brut": [{"libelle": "Salaire de base", "taux": 12.2, "gain": 1850.37}],
        }
        assert base_mensuelle_du_bulletin(data, 151.67) == 1867.06

    def test_bulletin_ancien_reconstruit_depuis_le_taux(self):
        # Feroral, juin 2026 : 151,67 h × 12,31 = 1 867,06, le SMIC revalorisé.
        data = {
            "parametres": {"smic_horaire": 12.31},
            "calcul_du_brut": [
                {"libelle": "Salaire de base", "quantite": 151.67, "taux": 12.31, "gain": 1867.06},
                {"libelle": "Heures suppl. structurelles majorées à 25%", "quantite": 17.33},
            ],
        }
        assert base_mensuelle_du_bulletin(data, 151.67) == 1867.06

    def test_mois_de_sortie_ne_lit_pas_le_montant_proratise(self):
        # Feroral, juillet 2026 : 126 h payées, mais le mensuel reste 1 867,06.
        data = {"calcul_du_brut": [{"libelle": "Salaire de base", "quantite": 126.0, "taux": 12.31, "gain": 1551.06}]}
        assert base_mensuelle_du_bulletin(data, 151.67) == 1867.06

    def test_forfait_sans_taux_lit_le_montant(self):
        data = {"calcul_du_brut": [{"libelle": "Salaire de base (forfait jours)", "taux": None, "gain": 3200.0}]}
        assert base_mensuelle_du_bulletin(data, 151.67) == 3200.0

    def test_illisible_rend_none(self):
        assert base_mensuelle_du_bulletin(None, 151.67) is None
        assert base_mensuelle_du_bulletin({}, 151.67) is None
        assert base_mensuelle_du_bulletin({"calcul_du_brut": [{"libelle": "Prime"}]}, 151.67) is None
        assert (
            base_mensuelle_du_bulletin(
                {"calcul_du_brut": [{"libelle": "Salaire de base", "taux": "12,31"}]}, 151.67
            )
            is None
        )


class TestMoisPayeAuSalaireDuContrat:
    """Cartol, octobre 2026 : un rappel de septembre versé à tort.

    Septembre est un bulletin repris du cabinet, établi au nouveau salaire.
    Martine le relisait en taux × heures plafonnées à 35 h :
    - contrat de 37,5 h payé 162,5 h × 16,5846 = 2 695 € : relu 2 515,39 €,
      d'où un faux rappel de 50 € (L.H.) ;
    - taux à quatre décimales : 151,67 h × 14,9296 = 2 264,37 € au lieu des
      2 264,38 € payés, d'où un rappel de 0,01 € (onze salariés).
    Un mois complet se lit au montant payé.
    """

    def test_heures_du_contrat_sans_plafond_a_35_h(self):
        assert heures_contrat_mensuelles(37.5) == 162.5
        assert heures_contrat_mensuelles(24) == 104.0
        assert heures_contrat_mensuelles(None) == 151.67

    def test_contrat_de_37_h_30_paye_en_entier_au_taux_de_base(self):
        data = {"calcul_du_brut": [{"libelle": "Salaire de base", "quantite": 162.5, "taux": 16.5846, "gain": 2695.0}]}
        assert base_mensuelle_du_bulletin(data, 151.67, 162.5) == 2695.0

    def test_mois_complet_lit_le_montant_paye_pas_le_taux_arrondi(self):
        data = {"calcul_du_brut": [{"libelle": "Salaire de base", "quantite": 151.67, "taux": 14.9296, "gain": 2264.38}]}
        assert base_mensuelle_du_bulletin(data, 151.67, 151.67) == 2264.38

    def test_contrat_de_37_h_30_avec_heures_structurelles_a_part(self):
        # Le salaire du contrat paie 151,67 h ; les heures structurelles sont en plus.
        data = {
            "calcul_du_brut": [
                {"libelle": "Salaire de base", "quantite": 151.67, "taux": 13.8832, "gain": 2105.67},
                {"libelle": "Heures suppl. structurelles majorées à 25%", "quantite": 10.83, "taux": 17.354, "gain": 187.94},
            ]
        }
        assert base_mensuelle_du_bulletin(data, 151.67, 162.5) == 2105.67

    def test_mois_d_entree_a_37_h_30_reconstruit_sur_les_heures_du_contrat(self):
        # La ligne de base porte toutes les heures du contrat (pas de ligne
        # structurelle) : le mensuel est taux × 162,5 h.
        data = {"calcul_du_brut": [{"libelle": "Salaire de base", "quantite": 120.0, "taux": 16.5846, "gain": 1990.15}]}
        assert base_mensuelle_du_bulletin(data, 151.67, 162.5) == 2695.0

    def test_des_heures_au_dela_du_contrat_ne_se_lisent_pas_au_montant(self):
        data = {"calcul_du_brut": [{"libelle": "Salaire de base", "quantite": 160.0, "taux": 12.31, "gain": 1969.6}]}
        assert base_mensuelle_du_bulletin(data, 151.67, 151.67) == 1867.06
