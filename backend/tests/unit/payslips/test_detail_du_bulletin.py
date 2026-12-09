"""Onglet « Détail » du bulletin et son impression (retour du 04/12/2026).

« Sur Silae, j'ai tout à l'écran, tout détaillé avec toutes les lignes, toutes
les cotisations » ; « il n'y a pas les bases ». Le détail relit le bulletin
enregistré tel quel : une valeur absente reste None, jamais un zéro inventé.
"""

from __future__ import annotations

import io
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from PyPDF2 import PdfReader

from app.modules.payroll.documents.detail_du_bulletin import (
    construire_detail,
    heures_du_mois,
)
from app.modules.payroll.documents.detail_du_bulletin_pdf import (
    detail_en_html,
    detail_en_pdf,
    nombre_fr,
    taux_fr,
)
from app.modules.payslips.application import detail_du_bulletin as application
from app.modules.payslips.application.dto import PayslipNotFoundError

pytestmark = pytest.mark.unit


def _bulletin(**surcharges):
    bulletin = {
        "en_tete": {
            "mois": 10,
            "annee": 2026,
            "date_debut_periode": "2026-10-01",
            "date_fin_periode": "2026-10-31",
            "salarie": {"nom_complet": "Jeanne Essai", "matricule": "M01", "statut": "Non-Cadre"},
            "entreprise": {"raison_sociale": "Société Essai"},
        },
        "calcul_du_brut": [
            {"libelle": "Salaire de base", "quantite": 151.67, "taux": 12.5677, "gain": 1906.14, "perte": None},
            {
                "libelle": "Heures suppl. majorées à 25%",
                "quantite": 11.86,
                "taux": 15.7096,
                "gain": 186.32,
                "explication": "S39 5,07 h",
            },
            {"libelle": "Heures sup mises au compteur de récupération", "quantite": 14.0, "is_informative": True},
            {"libelle": "Prime exceptionnelle", "gain": 100.0, "correction": {"motif": "oubli"}},
        ],
        "details_conges": [
            {"libelle": "Absence congés payés (1 jour : 23/10)", "quantite": 7.0, "perte": 87.97},
            {"libelle": "Indemnité de congés payés (partie base)", "quantite": 7.0, "taux": 12.5677, "gain": 87.97},
        ],
        "details_absences": [
            {"libelle": "Absence arrêt maladie du 21/10 au 22/10", "quantite": 14.0, "taux": 12.3775, "perte": 173.29},
        ],
        "salaire_brut": 2019.17,
        "cotisations_officielles": [
            {
                "code": "retraite",
                "libelle": "Retraite",
                "total_salarial": 132.42,
                "total_patronal": 164.09,
                "lignes": [
                    {
                        "libelle": "Sécurité sociale Vieillesse plafonnée",
                        "coti_id": "retraite_secu_plafond",
                        "base": 2019.17,
                        "taux_salarial": 0.069,
                        "montant_salarial": 132.42,
                        "taux_patronal": 0.0855,
                        "montant_patronal": 164.09,
                    }
                ],
            },
            {
                "code": "autres_contributions_employeur",
                "libelle": "Autres contributions dues par l'employeur",
                "total_salarial": 0.0,
                "total_patronal": 0.31,
                "lignes": [
                    {
                        "libelle": "Contribution au dialogue social",
                        "coti_id": "dialogue_social",
                        "base": 2019.17,
                        "taux_salarial": None,
                        "montant_salarial": 0.0,
                        "taux_patronal": 0.00016,
                        "montant_patronal": 0.31,
                    }
                ],
            },
        ],
        "structure_cotisations": {"total_salarial": 132.42, "total_patronal": 164.40},
        "synthese_net": {
            "net_social_avant_impot": 1886.75,
            "montant_net_social": 1886.75,
            "net_imposable": 1800.0,
            "impot_prelevement_a_la_source": {"base": 1800.0, "taux": 4.1, "montant": 73.8},
            "remboursement_transport": 30.0,
        },
        "net_a_payer": 1842.95,
        "pied_de_page": {
            "cout_total_employeur": 2183.57,
            "total_allegements_patronaux": 0.0,
            "solde_conges": {
                "date_reference": "31/10/2026",
                "conges_payes": {"acquis": 10.38, "pris": 1.0, "solde": 9.38, "periode": "01/06/2026 – 31/05/2027"},
                "rtt": {"acquis": 0.0, "pris": 0.0, "solde": 0.0},
            },
        },
        "cumuls": {"cumuls": {"brut_annee_civile": 15322.5, "net_imposable": 12124.26, "heures_remunerees": 1224.16}},
    }
    bulletin.update(surcharges)
    return bulletin


class TestBrut:
    def test_chaque_ligne_avec_quantite_taux_gain_et_retenue(self):
        brut = construire_detail(_bulletin())["brut"]
        libelles = [l["libelle"] for l in brut["lignes"]]
        assert libelles[0] == "Salaire de base"
        # L'ordre du bulletin imprimé : brut, congés, absences.
        assert libelles[-1].startswith("Absence arrêt maladie")
        base = brut["lignes"][0]
        assert (base["quantite"], base["taux"], base["gain"], base["retenue"]) == (151.67, 12.5677, 1906.14, None)
        absence = brut["lignes"][-1]
        assert absence["retenue"] == 173.29 and absence["gain"] is None
        assert brut["total"] == 2019.17

    def test_ligne_d_information_et_ligne_corrigee_reperees(self):
        lignes = construire_detail(_bulletin())["brut"]["lignes"]
        info = next(l for l in lignes if l["libelle"].startswith("Heures sup mises"))
        assert info["information"] is True and info["gain"] is None
        prime = next(l for l in lignes if l["libelle"] == "Prime exceptionnelle")
        assert prime["corrigee"] is True
        assert next(l for l in lignes if l["libelle"].startswith("Heures suppl."))["explication"] == "S39 5,07 h"

    def test_brut_absent_reste_absent(self):
        detail = construire_detail(_bulletin(salaire_brut=None))
        assert detail["brut"]["total"] is None


class TestCotisations:
    def test_chaque_ligne_avec_base_et_les_deux_taux_en_pourcentage(self):
        rubriques = construire_detail(_bulletin())["cotisations"]["rubriques"]
        vieillesse = rubriques[0]["lignes"][0]
        assert vieillesse["base"] == 2019.17
        assert vieillesse["taux_salarial"] == 6.9
        assert vieillesse["taux_patronal"] == 8.55
        assert (vieillesse["montant_salarial"], vieillesse["montant_patronal"]) == (132.42, 164.09)

    def test_les_autres_contributions_gardent_leur_detail(self):
        """Le bulletin imprimé les agrège en une ligne ; le détail garde chacune."""
        rubriques = construire_detail(_bulletin())["cotisations"]["rubriques"]
        autres = rubriques[1]
        assert autres["libelle"] == "AUTRES CONTRIB. DUES PAR EMPL."
        assert autres["lignes"][0]["libelle"] == "Contribution au dialogue social"
        assert autres["lignes"][0]["taux_patronal"] == 0.016
        assert autres["lignes"][0]["taux_salarial"] is None

    def test_totaux_lus_tels_quels(self):
        cotisations = construire_detail(_bulletin())["cotisations"]
        assert (cotisations["total_salarial"], cotisations["total_patronal"]) == (132.42, 164.40)
        sans_structure = construire_detail(_bulletin(structure_cotisations=None))["cotisations"]
        assert sans_structure["total_salarial"] is None and sans_structure["total_patronal"] is None


class TestNet:
    def test_net_impot_et_elements_apres_cotisations(self):
        net = construire_detail(_bulletin())["net"]
        assert net["lignes"][0] == {"libelle": "Net à payer avant impôt sur le revenu", "montant": 1886.75}
        assert net["impot"] == {"base": 1800.0, "taux": 4.1, "montant": 73.8}
        assert net["net_a_payer"] == 1842.95
        assert {"libelle": "Indemnité de transport", "quantite": None, "taux": None, "montant": 30.0} in net[
            "apres_cotisations"
        ]

    def test_impot_absent_jamais_zero(self):
        synthese = {"net_imposable": 1800.0}
        net = construire_detail(_bulletin(synthese_net=synthese))["net"]
        assert net["impot"] == {"base": None, "taux": None, "montant": None}
        assert net["lignes"][0]["montant"] is None


class TestCompteurs:
    def test_cp_n_1_et_n_toujours_presents(self):
        compteurs = construire_detail(_bulletin())["compteurs"]
        titres = [c["titre"] for c in compteurs["colonnes"]]
        assert titres[:2] == ["CP N-1", "CP N"]
        n1 = compteurs["colonnes"][0]
        assert (n1["acquis"], n1["pris"], n1["solde"]) == (None, None, None)
        n = compteurs["colonnes"][1]
        assert (n["acquis"], n["pris"], n["solde"], n["periode"]) == (10.38, 1.0, 9.38, "01/06/2026 – 31/05/2027")
        assert compteurs["date_reference"] == "31/10/2026"
        # Un RTT à zéro n'est pas imprimé, comme sur le bulletin.
        assert "RTT" not in titres

    def test_sans_compteurs(self):
        assert construire_detail(_bulletin(pied_de_page={}))["compteurs"] is None


class TestHeures:
    def _valeurs(self, bulletin):
        return {h["libelle"]: h["valeur"] for h in heures_du_mois(bulletin)}

    def test_heures_lues_sur_les_lignes(self):
        heures = self._valeurs(_bulletin())
        assert heures["Heures du contrat (salaire de base)"] == 151.67
        assert heures["Heures d'absence retenues"] == 14.0
        assert heures["Heures de congés payés"] == 7.0
        assert heures["Heures travaillées"] == 130.67
        assert heures["Heures supplémentaires payées"] == 11.86
        assert heures["Heures complémentaires payées"] is None
        assert heures["Heures mises au compteur de récupération"] == 14.0

    @pytest.mark.parametrize("heures", [{}, {"heures": 7.0}], ids=["avant", "ligne_avec_ses_heures"])
    def test_un_conge_en_jours_se_compte_en_heures(self, heures):
        """Depuis le 04/12, la ligne dit 1 jour : l'onglet en retirait 1 h."""
        bulletin = _bulletin(
            details_conges=[
                {"libelle": "Absence congés payés (1 jour : 23/10)", "quantite": 1.0, "taux": 87.97, "perte": 87.97, **heures},
                {"libelle": "Indemnité de congés payés", "quantite": 1.0, "taux": 87.97, "gain": 87.97},
            ]
        )
        valeurs = self._valeurs(bulletin)
        assert (valeurs["Heures de congés payés"], valeurs["Heures travaillées"]) == (7.0, 130.67)

    def test_jamais_d_heures_travaillees_negatives(self):
        """Absence du mois entier : 154 h retenues pour 151,67 h de contrat."""
        bulletin = _bulletin(
            details_conges=[],
            details_absences=[{"libelle": "Absence arrêt maladie du 01/10 au 31/10", "quantite": 154.0, "perte": 2000.0}],
        )
        assert self._valeurs(bulletin)["Heures travaillées"] == 0.0

    def test_sans_salaire_de_base_les_heures_travaillees_restent_absentes(self):
        heures = self._valeurs(_bulletin(calcul_du_brut=[]))
        assert heures["Heures du contrat (salaire de base)"] is None
        assert heures["Heures travaillées"] is None

    def test_forfait_jours(self):
        bulletin = _bulletin(
            forfait_jours_annuel=218,
            calcul_du_brut=[{"libelle": "Salaire de base (forfait jour)", "gain": 4166.66}],
            details_absences=[{"libelle": "Absence non rémunérée du 11/11/26 (1 jour)", "quantite": 1.0, "perte": 189.39}],
            cumuls={"cumuls": {"jours_travailles_forfait": 25.0}},
        )
        heures = {h["libelle"]: (h["valeur"], h["unite"]) for h in heures_du_mois(bulletin)}
        assert heures["Forfait annuel"] == (218.0, "j")
        assert heures["Jours travaillés depuis janvier"] == (25.0, "j")
        assert heures["Jours d'absence retenus"] == (1.0, "j")
        assert "Heures supplémentaires payées" not in heures


class TestCumuls:
    def test_cumuls_du_bulletin(self):
        cumuls = construire_detail(_bulletin())["cumuls"]
        assert cumuls[0] == {"libelle": "Brut de l'année", "valeur": 15322.5, "unite": "€"}
        assert {"libelle": "Heures rémunérées de l'année", "valeur": 1224.16, "unite": "h"} in cumuls

    def test_mois_repris_sans_bloc_lit_les_cumuls_en_base(self):
        cumuls = construire_detail(_bulletin(cumuls=None), {"cumuls": {"brut_total": 900.0}})["cumuls"]
        assert cumuls == [{"libelle": "Brut de l'année", "valeur": 900.0, "unite": "€"}]

    def test_sans_cumuls(self):
        assert construire_detail(_bulletin(cumuls=None))["cumuls"] is None


class TestEntete:
    def test_periode_et_dates_en_clair(self):
        entete = construire_detail(_bulletin())["entete"]
        assert entete["periode"] == "octobre 2026"
        assert (entete["du"], entete["au"]) == ("01/10/2026", "31/10/2026")
        assert entete["salarie"] == "Jeanne Essai"

    def test_bulletin_vide_ne_plante_pas(self):
        detail = construire_detail({})
        assert detail["brut"] == {"lignes": [], "total": None}
        assert detail["compteurs"] is None


class TestImpression:
    def test_formats(self):
        assert nombre_fr(None) == "—"
        assert nombre_fr(1234.5) == "1 234,50"
        assert taux_fr(6.9) == "6,9"
        assert taux_fr(0.016) == "0,016"
        assert taux_fr(None) == "—"

    def test_le_pdf_porte_toutes_les_lignes(self):
        detail = construire_detail(_bulletin())
        pdf = detail_en_pdf(detail, "brouillon")
        assert pdf.startswith(b"%PDF")
        texte = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
        for attendu in (
            "Bulletin détaillé — octobre 2026",
            "Sécurité sociale Vieillesse plafonnée",
            "Contribution au dialogue social",
            "8,55",
            "NET À PAYER",
            "Heures travaillées",
            "brouillon, non validé",
        ):
            assert attendu in texte, attendu

    def test_un_libelle_balise_est_echappe(self):
        bulletin = _bulletin(calcul_du_brut=[{"libelle": "Prime <b>A&B</b>", "gain": 10.0}])
        html = detail_en_html(construire_detail(bulletin))
        assert "Prime &lt;b&gt;A&amp;B&lt;/b&gt;" in html


class TestLecture:
    def test_le_detail_porte_le_statut_du_bulletin(self):
        ligne = {"id": "p1", "year": 2026, "month": 10, "status": "valide", "payslip_data": _bulletin(), "cumuls": None}
        with patch.object(application, "get_payslip_for_detail", return_value=ligne):
            detail = application.lire_detail_du_bulletin("p1")
        assert detail["bulletin"] == {"id": "p1", "annee": 2026, "mois": 10, "statut": "valide"}

    def test_bulletin_introuvable(self):
        with (
            patch.object(application, "get_payslip_for_detail", return_value=None),
            pytest.raises(PayslipNotFoundError),
        ):
            application.lire_detail_du_bulletin("p1")

    def test_nom_du_pdf_sans_accent(self):
        detail = {"entete": {"salarie": "Léa Éssai"}, "bulletin": {"annee": 2026, "mois": 3}}
        assert application.nom_du_pdf_detaille(detail) == "bulletin-detaille-2026-03-Lea-Essai.pdf"

    def test_pdf_du_detail(self):
        ligne = {"id": "p1", "year": 2026, "month": 10, "status": None, "payslip_data": _bulletin(), "cumuls": None}
        recu = {}

        def rendu(detail, statut):
            recu["statut"] = statut
            return b"%PDF-essai"

        with patch.object(application, "get_payslip_for_detail", return_value=ligne):
            contenu, nom = application.pdf_du_detail("p1", rendu=rendu)
        assert contenu == b"%PDF-essai"
        assert recu["statut"] == "brouillon"
        assert nom == "bulletin-detaille-2026-10-Jeanne-Essai.pdf"


class TestRoutes:
    def test_le_detail_d_une_autre_societe_est_introuvable(self):
        from app.modules.payslips.api import router

        utilisateur = SimpleNamespace(active_company_id="co-1")
        with (
            patch.object(
                router, "get_payslip_meta_for_access", return_value={"company_id": "co-2", "employee_id": "e-2"}
            ),
            pytest.raises(HTTPException) as erreur,
        ):
            router.get_detail_du_bulletin_route("p1", utilisateur)
        assert erreur.value.status_code == 404

    def test_la_route_rend_le_detail(self):
        from app.modules.payslips.api import router

        with (
            patch.object(router, "_require_payslip_scope", return_value={}) as garde,
            patch.object(router, "lire_detail_du_bulletin", return_value={"entete": {}}),
        ):
            assert router.get_detail_du_bulletin_route("p1", SimpleNamespace()) == {"entete": {}}
        assert garde.call_args.args[2] == "payslips.view_all"

    def test_la_route_du_pdf(self):
        from app.modules.payslips.api import router

        with (
            patch.object(router, "_require_payslip_scope", return_value={}),
            patch.object(router, "pdf_du_detail", return_value=(b"%PDF", "bulletin-detaille.pdf")),
        ):
            reponse = router.get_detail_du_bulletin_pdf_route("p1", SimpleNamespace())
        assert reponse.media_type == "application/pdf"
        assert reponse.body == b"%PDF"
        assert 'filename="bulletin-detaille.pdf"' in reponse.headers["content-disposition"]

    def test_une_erreur_ne_montre_pas_le_texte_technique(self):
        from app.core.constants import MESSAGE_ERREUR_INTERNE
        from app.modules.payslips.api import router

        with (
            patch.object(router, "_require_payslip_scope", return_value={}),
            patch.object(router, "lire_detail_du_bulletin", side_effect=KeyError("cle")),
            pytest.raises(HTTPException) as erreur,
        ):
            router.get_detail_du_bulletin_route("p1", SimpleNamespace())
        assert erreur.value.status_code == 500
        assert erreur.value.detail == MESSAGE_ERREUR_INTERNE
