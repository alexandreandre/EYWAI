"""État récapitulatif du mois (retour du 04/12/2026) : « édition récapitulative
de tous les salariés (horaires, salaire, primes) ».

Le journal de paie ne donne ni les heures, ni le salaire de base, ni les primes ;
l'état les ajoute, lus sur les bulletins enregistrés (rien de recalculé).
"""

from __future__ import annotations

import io
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from openpyxl import load_workbook
from PyPDF2 import PdfReader

from app.modules.exports.infrastructure import export_etat_recapitulatif as generation
from app.modules.exports.infrastructure.etat_recapitulatif import (
    COLONNES_DEBUT,
    COLONNES_FIN,
    etat_en_pdf,
    etat_en_xlsx,
    etat_recapitulatif,
    ligne_du_bulletin,
    rubrique_de_prime,
)
from app.modules.exports.infrastructure.export_journal_paie import EN_TETES_PAR_SALARIE

pytestmark = pytest.mark.unit


def _bulletin(*, status="valide", prime=None, hs=0.0, absence=0.0, impot=True, forfait=False):
    calcul = (
        [{"libelle": "Salaire de base (forfait jour)", "gain": 4000.0}]
        if forfait
        else [{"libelle": "Salaire de base", "quantite": 151.67, "taux": 13.1866, "gain": 2000.0}]
    )
    if hs:
        calcul.append({"libelle": "Heures suppl. majorées à 25%", "quantite": 4.0, "taux": 16.48, "gain": hs})
    if prime:
        calcul.append({"libelle": prime[0], "gain": prime[1]})
    calcul.append({"libelle": "SOUS-TOTAL SALAIRE CONTRACTUEL", "gain": 2000.0 + hs, "is_sous_total": True})
    calcul.append({"libelle": "Heures sup mises au compteur de récupération", "quantite": 2.0, "is_informative": True})
    base = 4000.0 if forfait else 2000.0
    brut = base + hs + (prime[1] if prime else 0.0) - absence
    synthese = {"net_imposable": round(brut * 0.8, 2)}
    if impot:
        synthese["impot_prelevement_a_la_source"] = {"base": brut * 0.8, "taux": 2.0, "montant": round(brut * 0.016, 2)}
    return {
        "status": status,
        "origine": "calcule",
        "payslip_data": {
            "forfait_jours_annuel": 218 if forfait else None,
            "calcul_du_brut": calcul,
            "details_absences": (
                [{"libelle": "Absence non rémunérée du 12/10/26", "quantite": 7.0, "perte": absence}] if absence else []
            ),
            "details_conges": [],
            "salaire_brut": brut,
            "structure_cotisations": {"total_salarial": round(brut * 0.22, 2), "total_patronal": round(brut * 0.4, 2)},
            "synthese_net": synthese,
            "net_a_payer": round(brut * 0.76, 2),
        },
    }


def _employe(nom, prenom="Jean", matricule="M1"):
    return {"first_name": prenom, "last_name": nom, "matricule": matricule}


class TestLeJournalNeSuffitPas:
    def test_le_journal_par_salarie_n_a_ni_heures_ni_salaire_de_base_ni_primes(self):
        """Ce qui justifie l'état (B3) : le journal mensuel s'arrête au brut."""
        assert not any("Heures" in c or "base" in c.lower() or "Prime" in c for c in EN_TETES_PAR_SALARIE)


class TestLigne:
    def test_heures_salaire_primes_brut_et_net(self):
        ligne, primes = ligne_du_bulletin(
            _employe("Exemple"), _bulletin(prime=("Prime d'ancienneté (12 ans, 9,6 %)", 192.0), hs=65.92, absence=92.31)
        )
        assert primes == ["Prime d'ancienneté"]
        assert ligne["Heures du contrat"] == 151.67
        assert ligne["Heures sup."] == 4.0
        assert ligne["Heures d'absence"] == 7.0
        assert ligne["Heures travaillées"] == 144.67
        assert ligne["Salaire de base"] == 2000.0
        assert ligne["Prime d'ancienneté"] == 192.0
        assert ligne["Heures sup. et compl. (montant)"] == 65.92
        assert ligne["Absences et congés (montant)"] == -92.31
        assert ligne["Brut"] == pytest.approx(2165.61)
        # Le salaire de base, les primes, les heures sup. et les absences font le brut.
        assert ligne["Salaire de base"] + 192.0 + 65.92 - 92.31 == pytest.approx(ligne["Brut"])
        assert ligne["Cotisations salariales"] == round(2165.61 * 0.22, 2)
        assert ligne["Impôt prélevé à la source"] == round(2165.61 * 0.016, 2)
        assert ligne["Bulletin"] == "validé"
        assert ligne["Nom"] == "EXEMPLE"

    def test_une_valeur_absente_reste_vide(self):
        bulletin = _bulletin(impot=False)
        bulletin["payslip_data"]["structure_cotisations"] = None
        ligne, _ = ligne_du_bulletin(_employe("Exemple"), bulletin)
        assert ligne["Impôt prélevé à la source"] is None
        assert ligne["Cotisations salariales"] is None
        assert ligne.get("Heures sup. et compl. (montant)") is None
        assert ligne.get("Absences et congés (montant)") is None

    def test_forfait_jours(self):
        ligne, _ = ligne_du_bulletin(_employe("Exemple"), _bulletin(forfait=True, status="brouillon"))
        assert ligne["Temps de travail"] == "forfait jours"
        assert ligne["Salaire de base"] == 4000.0
        assert ligne.get("Heures du contrat") is None
        assert ligne["Bulletin"] == "brouillon"

    def test_une_colonne_par_prime_pas_une_par_salarie(self):
        assert rubrique_de_prime("Prime d'ancienneté (12 ans, 9,6 %)") == "Prime d'ancienneté"
        assert (
            rubrique_de_prime("Prime d'ancienneté métallurgie (5 ans, classe 8, 2.90 %), majorée de 30 %")
            == "Prime d'ancienneté métallurgie, majorée de 30 %"
        )
        assert rubrique_de_prime("Rappel de salaire (période du 01/09/2026 au 30/09/2026)") == "Rappel de salaire"
        assert rubrique_de_prime("Heures de nuit") == "Heures de nuit"


class TestEtat:
    def _etat(self):
        return etat_recapitulatif(
            [
                (_employe("Zola", matricule="M2"), _bulletin(prime=("Prime de nuit", 50.0))),
                (_employe("Arnaud", matricule="M1"), _bulletin(prime=("Prime d'ancienneté (3 ans, 2,4 %)", 48.0))),
            ]
        )

    def test_colonnes_lignes_triees_et_total(self):
        colonnes, lignes = self._etat()
        assert colonnes == [*COLONNES_DEBUT, "Prime de nuit", "Prime d'ancienneté", *COLONNES_FIN]
        assert [l["Nom"] for l in lignes[:2]] == ["ARNAUD", "ZOLA"]
        total = lignes[-1]
        assert total["Matricule"] == "TOTAL" and total["Nom"] == "2 bulletins"
        assert total["Brut"] == 4098.0
        assert total["Prime de nuit"] == 50.0 and total["Prime d'ancienneté"] == 48.0
        assert total["Heures du contrat"] == 303.34

    def test_aucun_bulletin(self):
        colonnes, lignes = etat_recapitulatif([])
        assert lignes == [] and colonnes == [*COLONNES_DEBUT, *COLONNES_FIN]

    def test_excel_des_nombres(self):
        colonnes, lignes = self._etat()
        classeur = load_workbook(io.BytesIO(etat_en_xlsx("État", colonnes, lignes, ["Note"])))
        feuille = classeur["État récapitulatif"]
        entete = [c.value for c in feuille[1]]
        assert entete == colonnes
        ligne = {entete[i]: c for i, c in enumerate(feuille[2])}
        assert isinstance(ligne["Brut"].value, (int, float)) and ligne["Brut"].number_format == "#,##0.00"
        assert ligne["Heures du contrat"].number_format == "0.00"
        assert ligne["Prime de nuit"].value is None  # pas de prime de nuit pour ce salarié : vide
        assert classeur.sheetnames == ["État récapitulatif", "Notes"]

    def test_pdf_tient_en_largeur_et_detaille_les_primes(self):
        colonnes, lignes = self._etat()
        pdf = etat_en_pdf("État récapitulatif — Essai", colonnes, lignes, ["Note d'essai"])
        texte = " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())
        assert "Par salarié" in texte and "Primes par salarié" in texte
        assert "ARNAUD Jean" in texte and "TOTAL — 2 bulletins" in texte
        assert "Prime d'ancienneté" in texte

    def test_pdf_avec_beaucoup_de_primes(self):
        """Une société a une vingtaine de primes : le PDF ne plante pas."""
        paires = [
            (_employe(f"Nom{i}", matricule=str(i)), _bulletin(prime=(f"Prime numéro {i}", 10.0 + i)))
            for i in range(30)
        ]
        colonnes, lignes = etat_recapitulatif(paires)
        assert len(colonnes) > 40
        assert etat_en_pdf("État", colonnes, lignes, []).startswith(b"%PDF")


class _Requete:
    def __init__(self, donnees):
        self.donnees = donnees

    def __getattr__(self, _nom):
        return lambda *a, **k: self

    def execute(self):
        return SimpleNamespace(data=self.donnees)


class TestGeneration:
    def _lus(self):
        return [
            {**_bulletin(), "employees": _employe("Arnaud")},
            {**_bulletin(status="brouillon"), "employees": _employe("Zola")},
        ]

    def test_excel_avec_les_brouillons(self):
        faux = SimpleNamespace(table=lambda _nom: _Requete(self._lus()))
        with patch.object(generation, "supabase", faux), patch.object(generation, "nom_de_la_societe", return_value="Société"):
            contenu, nom = generation.generer_etat_recapitulatif("c1", "2026-10")
        assert nom == "etat-recapitulatif-2026-10.xlsx"
        feuille = load_workbook(io.BytesIO(contenu))["État récapitulatif"]
        assert feuille.cell(row=4, column=1).value == "TOTAL"

    def test_valides_seulement(self):
        faux = SimpleNamespace(table=lambda _nom: _Requete(self._lus()))
        with patch.object(generation, "supabase", faux), patch.object(generation, "nom_de_la_societe", return_value=""):
            contenu, nom = generation.generer_etat_recapitulatif("c1", "2026-10", format="pdf", brouillons=False)
        assert nom.endswith(".pdf")
        texte = " ".join("\n".join(p.extract_text() for p in PdfReader(io.BytesIO(contenu)).pages).split())
        assert "TOTAL — 1 bulletin " in texte
        assert "1 bulletin en brouillon non compté." in texte

    def test_mois_sans_bulletin_le_dit(self):
        faux = SimpleNamespace(table=lambda _nom: _Requete([]))
        with patch.object(generation, "supabase", faux), pytest.raises(ValueError, match="Aucun bulletin pour Octobre 2026"):
            generation.generer_etat_recapitulatif("c1", "2026-10")

    def test_que_des_brouillons_en_valides_seulement(self):
        faux = SimpleNamespace(table=lambda _nom: _Requete([{**_bulletin(status="brouillon"), "employees": {}}]))
        with patch.object(generation, "supabase", faux), pytest.raises(ValueError, match="1 en brouillon"):
            generation.generer_etat_recapitulatif("c1", "2026-10", brouillons=False)

    def test_mois_et_format_illisibles(self):
        with pytest.raises(ValueError, match="Mois illisible"):
            generation.generer_etat_recapitulatif("c1", "2026-13")
        with pytest.raises(ValueError, match="Format illisible"):
            generation.generer_etat_recapitulatif("c1", "2026-10", format="csv")


class TestRoute:
    def _utilisateur(self, rh=True):
        return SimpleNamespace(
            id="u1",
            is_platform_admin=False,
            active_company_id="c1",
            consultation=False,
            has_rh_access_in_company=lambda cid: rh and cid == "c1",
        )

    def test_la_route_exige_le_profil_rh(self):
        from app.modules.exports.api.router import etat_recapitulatif as route

        with pytest.raises(HTTPException) as erreur:
            route("2026-10", current_user=self._utilisateur(False), company_id="c1")
        assert erreur.value.status_code == 403

    def test_la_route_rend_le_fichier(self):
        from app.modules.exports.api.router import etat_recapitulatif as route

        with patch(
            "app.modules.exports.application.service.generate_etat_recapitulatif",
            return_value=(b"%PDF", "etat-recapitulatif-2026-10.pdf"),
        ) as generer:
            reponse = route("2026-10", "pdf", False, current_user=self._utilisateur(), company_id="c1")
        assert generer.call_args.kwargs == {"format": "pdf", "brouillons": False}
        assert reponse.media_type == "application/pdf"
        assert 'filename="etat-recapitulatif-2026-10.pdf"' in reponse.headers["content-disposition"]

    def test_un_mois_sans_bulletin_est_un_400_lisible(self):
        from app.modules.exports.api.router import etat_recapitulatif as route

        with (
            patch(
                "app.modules.exports.application.service.generate_etat_recapitulatif",
                side_effect=ValueError("Aucun bulletin pour Octobre 2026 : générez d'abord les bulletins du mois."),
            ),
            pytest.raises(HTTPException) as erreur,
        ):
            route("2026-10", current_user=self._utilisateur(), company_id="c1")
        assert erreur.value.status_code == 400
        assert "générez d'abord" in erreur.value.detail
