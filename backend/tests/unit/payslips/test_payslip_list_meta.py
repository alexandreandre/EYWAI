"""Tests métadonnées listes bulletins."""

from app.modules.payslips.infrastructure.payslip_list_meta import payslip_list_meta


class TestPayslipListMeta:
    def test_warnings_net_superieur_brut(self):
        meta = payslip_list_meta({"salaire_brut": 1200.0, "net_a_payer": 1300.0})
        assert meta["net_a_payer"] == 1300.0
        assert meta["warnings"] == ["Net > Brut"]

    def test_pas_warning_net_superieur_brut_avec_participation_numeraire(self):
        meta = payslip_list_meta(
            {
                "salaire_brut": 2232.77,
                "net_a_payer": 3516.33,
                "calcul_du_brut": [
                    {
                        "libelle": (
                            "Participation 2025 — numéraire "
                            "(brut, exonéré de cotisations)"
                        ),
                        "gain": 3022.27,
                        "is_informative": True,
                    }
                ],
                "alertes_baremes": [],
            }
        )

        assert meta["warnings"] == []

    def test_pas_warning_net_superieur_brut_avec_participation_forfait(self):
        meta = payslip_list_meta(
            {
                "salaire_brut": 3984.0,
                "net_a_payer": 6722.64,
                "calcul_du_brut": [],
                "participations": [
                    {
                        "libelle": "Participation 2025 — numéraire",
                        "brut": 5818.27,
                        "part_pee": 0.0,
                    }
                ],
                "alertes_baremes": [],
            }
        )

        assert meta["warnings"] == []

    def test_pas_warning_net_superieur_brut_avec_frais_pro_hors_brut(self):
        meta = payslip_list_meta(
            {
                "salaire_brut": 125.65,
                "net_a_payer": 244.23,
                "synthese_net": {"acompte_verse": -150.0},
                "alertes_baremes": [],
            }
        )

        assert meta["warnings"] == []

    def test_warnings_from_alertes_baremes(self):
        meta = payslip_list_meta(
            {
                "salaire_brut": 2000.0,
                "net_a_payer": 1800.0,
                "alertes_baremes": [
                    {"code": "cc_test", "message": "Alerte test", "critique": False}
                ],
            }
        )
        assert meta["warnings"] == ["Alerte test"]



def test_les_points_a_arbitrer_sont_a_part_des_alertes():
    """La liste ne doit pas compter un point à arbitrer comme une alerte orange."""
    meta = payslip_list_meta(
        {
            "net_a_payer": 100.0,
            "alertes_baremes": [
                {"code": "cc_classification_manquante", "critique": False, "message": "Classif."},
                {"code": "transport_plafond_annuel_depasse", "critique": False, "a_arbitrer": True,
                 "message": "Transport : 700,00 € versés."},
            ],
        }
    )
    assert meta["warnings"] == ["Classif."]
    assert meta["points_a_arbitrer"] == ["Transport : 700,00 € versés."]


def test_les_heures_sup_et_le_brut_sont_dans_la_meta():
    from app.modules.payslips.infrastructure.payslip_list_meta import payslip_list_meta

    meta = payslip_list_meta(
        {
            "salaire_brut": 1800.5,
            "net_a_payer": 1400.0,
            "calcul_du_brut": [
                {"libelle": "Heures suppl. majorées à 25%", "quantite": 2},
                {"libelle": "Heures suppl. majorées à 50%", "quantite": 1.5},
            ],
            "parametres": {"empreinte_entrees": "ab" * 32},
        }
    )
    assert meta["salaire_brut"] == 1800.5
    assert meta["heures_sup"] == 3.5
    assert meta["empreinte_entrees"] == "ab" * 32


def test_la_liste_porte_l_empreinte_des_cumuls_du_mois_d_avant():
    """Sans elle, la liste ne verrait pas un bulletin dont le mois d'avant a été recalculé."""
    from app.modules.payslips.infrastructure.payslip_list_meta import payslip_list_meta

    meta = payslip_list_meta({"parametres": {"empreinte_cumuls_precedents": "cd" * 32}})
    assert meta["empreinte_cumuls_precedents"] == "cd" * 32
    assert payslip_list_meta({"net_a_payer": 1.0})["empreinte_cumuls_precedents"] is None
    assert payslip_list_meta("rien")["empreinte_cumuls_precedents"] is None


def test_sans_lignes_de_brut_les_heures_sup_sont_inconnues():
    from app.modules.payslips.infrastructure.payslip_list_meta import heures_sup_du_bulletin

    assert heures_sup_du_bulletin({"net_a_payer": 1}) is None
    assert heures_sup_du_bulletin({"calcul_du_brut": []}) == 0.0


def test_sans_point_a_arbitrer_la_liste_est_vide():
    assert payslip_list_meta({"net_a_payer": 1.0})["points_a_arbitrer"] == []
    assert payslip_list_meta("rien")["points_a_arbitrer"] == []


class TestAvertissementsDeForcage:
    """Le forçage d'un calendrier incomplet reste visible sur la ligne après coup."""

    def test_l_avertissement_de_forcage_est_une_alerte_de_la_liste(self):
        message = "Généré malgré 5 jours non saisis (26/10–30/10) — forçage explicite."
        meta = payslip_list_meta(
            {
                "salaire_brut": 2200.0,
                "net_a_payer": 1718.0,
                "alertes_baremes": [],
                "avertissements_forces": [
                    {"code": "calendrier_incomplet_force", "message": message}
                ],
            }
        )
        assert message in meta["warnings"]

    def test_sans_forcage_rien_n_est_ajoute(self):
        meta = payslip_list_meta(
            {"salaire_brut": 2200.0, "net_a_payer": 1718.0, "alertes_baremes": []}
        )
        assert meta["warnings"] == []


class TestCodesDesAlertes:
    """Chaque alerte de la liste garde son code : l'écran y lit le lien vers la
    fiche, le calendrier ou les primes (retour du 28/12/2026)."""

    MUTUELLE = {"code": "mutuelle_absente_ou_dispense", "message": "Mutuelle absente."}
    TRANSPORT = {
        "code": "transport_plafond_annuel_depasse",
        "message": "Indemnité de transport au-delà du plafond.",
        "a_arbitrer": True,
    }

    def test_alerte_et_point_a_arbitrer_gardent_leur_code(self):
        meta = payslip_list_meta({"alertes_baremes": [self.MUTUELLE, self.TRANSPORT]})
        assert meta["warnings"] == ["Mutuelle absente."]
        assert meta["codes_des_alertes"] == {
            "Mutuelle absente.": "mutuelle_absente_ou_dispense",
            "Indemnité de transport au-delà du plafond.": "transport_plafond_annuel_depasse",
        }

    def test_le_net_negatif_a_son_code_meme_sur_un_ancien_bulletin(self):
        meta = payslip_list_meta({"salaire_brut": 100.0, "net_a_payer": -20.0})
        assert len(meta["warnings"]) == 1
        assert meta["codes_des_alertes"] == {meta["warnings"][0]: "net_a_payer_negatif"}

    def test_les_codes_ne_portent_que_les_messages_affiches(self):
        """Une alerte tue dans la liste (cadre sans prime d'ancienneté) n'y revient pas."""
        tue = {"code": "prime_anciennete_non_applicable_cadre", "message": "Statut cadre."}
        meta = payslip_list_meta({"alertes_baremes": [tue]})
        assert meta["warnings"] == [] and meta["codes_des_alertes"] == {}

    def test_sans_alerte_rien(self):
        assert payslip_list_meta({})["codes_des_alertes"] == {}
        assert payslip_list_meta(None)["codes_des_alertes"] == {}
