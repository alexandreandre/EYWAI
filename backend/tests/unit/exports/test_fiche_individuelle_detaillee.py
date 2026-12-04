"""Fiche individuelle : mode détaillé, PDF et choix des brouillons (04/12/2026).

Fiche de Silae : « les 12 derniers mois », mode basique et mode détaillé (« les
bases et les détails des cotisations »), « en PDF, sous Excel si je veux
modifier les calculs ». Tout est lu sur les bulletins enregistrés ; une valeur
absente reste vide, jamais 0.
"""

from __future__ import annotations

import io
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from openpyxl import load_workbook
from PyPDF2 import PdfReader

from app.modules.exports.infrastructure.export_fiche_individuelle import (
    fiche_en_pdf,
    fiche_en_xlsx,
    generer_fiche_individuelle,
    nom_du_fichier,
)
from app.modules.exports.infrastructure.fiche_individuelle import (
    MOIS_BROUILLON_EXCLU,
    construire_fiche,
)
from app.modules.exports.infrastructure.fiche_individuelle_detail import (
    detail_de_la_fiche,
)

pytestmark = pytest.mark.unit

EMPLOYE = {
    "id": "e1",
    "first_name": "Jean",
    "last_name": "Exemple",
    "matricule": "M042",
    "hire_date": "2024-03-01",
    "job_title": "Régleur",
    "statut": "Non-Cadre",
    "contract_type": "CDI",
    "salaire_de_base": {"valeur": 2000},
    "duree_hebdomadaire": 35,
}


def _bulletin(annee: int, mois: int, *, status: str = "valide", base: float = 2000.0, absence: float = 0.0):
    brut = base - absence
    return {
        "year": annee,
        "month": mois,
        "status": status,
        "origine": "calcule",
        "payslip_data": {
            "salaire_brut": brut,
            "net_a_payer": round(brut * 0.78, 2),
            "calcul_du_brut": [
                {"libelle": "Salaire de base", "gain": base, "quantite": 151.67, "taux": 13.1866},
                {"libelle": "SOUS-TOTAL SALAIRE CONTRACTUEL", "gain": base, "is_sous_total": True},
            ],
            "details_absences": (
                [{"libelle": f"Absence non rémunérée du 12/{mois:02d}/26", "perte": absence, "quantite": 7.0, "taux": 13.1866}]
                if absence
                else []
            ),
            "cotisations_officielles": [
                {
                    "code": "retraite",
                    "libelle": "Retraite",
                    "total_salarial": round(brut * 0.069, 2),
                    "total_patronal": round(brut * 0.0855, 2),
                    "lignes": [
                        {
                            "libelle": "Sécurité sociale Vieillesse plafonnée",
                            "coti_id": "retraite_secu_plafond",
                            "base": brut,
                            "taux_salarial": 0.069,
                            "montant_salarial": round(brut * 0.069, 2),
                            "taux_patronal": 0.0855,
                            "montant_patronal": round(brut * 0.0855, 2),
                        }
                    ],
                },
                {
                    "code": "sante",
                    "libelle": "Santé",
                    "total_salarial": 17.62,
                    "total_patronal": 17.62,
                    "lignes": [
                        {
                            "libelle": "Mutuelle",
                            "coti_id": "mutuelle",
                            "base": None,
                            "taux_salarial": None,
                            "montant_salarial": 17.62,
                            "taux_patronal": None,
                            "montant_patronal": 17.62,
                        }
                    ],
                },
            ],
            "structure_cotisations": {"total_salarial": round(brut * 0.069 + 17.62, 2), "total_patronal": 0.0},
            "synthese_net": {
                "net_imposable": round(brut * 0.8, 2),
                "impot_prelevement_a_la_source": {"base": brut * 0.8, "taux": 1.9, "montant": 30.0},
            },
        },
    }


def _fiche(bulletins, **options):
    return construire_fiche(
        EMPLOYE, bulletins, (2026, 9), (2026, 11), aujourd_hui=date(2026, 12, 4), **options
    )


def _ligne(fiche, libelle):
    return next(l for l in fiche["lignes"] if l["libelle"] == libelle)


class TestBrouillons:
    def test_par_defaut_les_brouillons_sont_comptes(self):
        fiche = _fiche([_bulletin(2026, 9), _bulletin(2026, 10, status="brouillon")])
        assert fiche["bulletins_comptes"] == "validés et brouillons"
        assert _ligne(fiche, "SALAIRE BRUT")["valeurs"][(2026, 10)] == 2000.0

    def test_valides_seulement_le_brouillon_n_est_pas_compte_et_le_dit(self):
        fiche = _fiche([_bulletin(2026, 9), _bulletin(2026, 10, status="brouillon")], brouillons=False)
        assert fiche["bulletins_comptes"] == "validés seulement"
        assert _ligne(fiche, "Bulletin Martine")["valeurs"][(2026, 10)] == MOIS_BROUILLON_EXCLU
        assert _ligne(fiche, "SALAIRE BRUT")["valeurs"][(2026, 10)] is None
        assert _ligne(fiche, "SALAIRE BRUT")["total"] == 2000.0
        note = next(n for n in fiche["notes"] if n.startswith("Brouillon non compté"))
        assert "octobre 2026" in note
        # Le salaire de référence ne lit plus le brouillon non plus.
        assert not any("brouillon" in n for n in fiche["notes_reference"][1:])

    def test_le_classeur_dit_quels_bulletins_sont_comptes(self):
        fiche = _fiche([_bulletin(2026, 9)], brouillons=False)
        feuille = load_workbook(io.BytesIO(fiche_en_xlsx(fiche))).active
        lignes = {r[0]: r[1] for r in feuille.iter_rows(values_only=True) if r[0]}
        assert lignes["Bulletins comptés"] == "validés seulement"


class TestDetail:
    def test_chaque_ligne_mois_par_mois_avec_base_et_taux(self):
        fiche = _fiche([_bulletin(2026, 9), _bulletin(2026, 10, absence=92.31)])
        detail = detail_de_la_fiche(fiche)
        # Le sous-total ne revient pas.
        assert [l["Libellé"] for l in detail["brut"] if l["Mois"] == "09/2026"] == ["Salaire de base"]
        absence = next(l for l in detail["brut"] if l["Libellé"].startswith("Absence"))
        assert (absence["Mois"], absence["Quantité / base"], absence["Retenue"], absence["Gain"]) == (
            "10/2026",
            7.0,
            92.31,
            None,
        )
        vieillesse = [l for l in detail["cotisations"] if l["Libellé"] == "Sécurité sociale Vieillesse plafonnée"]
        assert len(vieillesse) == 2
        assert vieillesse[0]["Taux salarial %"] == 6.9 and vieillesse[0]["Taux patronal %"] == 8.55
        assert vieillesse[0]["Rubrique"] == "RETRAITE"
        assert vieillesse[1]["Base"] == pytest.approx(1907.69)

    def test_les_totaux_de_la_periode(self):
        fiche = _fiche([_bulletin(2026, 9), _bulletin(2026, 10, absence=92.31), _bulletin(2026, 11)])
        totaux = {(t["Partie"], t["Libellé"]): t for t in detail_de_la_fiche(fiche)["totaux"]}
        base = totaux[("Brut", "Salaire de base")]
        assert base["Montant salarial"] == 6000.0 and base["Base cumulée"] == pytest.approx(455.01) and base["Mois"] == 3
        absence = totaux[("Brut", "Absence non rémunérée")]
        assert absence["Montant salarial"] == -92.31 and absence["Mois"] == 1
        vieillesse = totaux[("Cotisations", "Sécurité sociale Vieillesse plafonnée")]
        assert vieillesse["Base cumulée"] == pytest.approx(5907.69)
        assert vieillesse["Montant salarial"] == pytest.approx(round(2000 * 0.069, 2) * 2 + round(1907.69 * 0.069, 2))
        # Une base absente du bulletin reste absente : jamais un 0 inventé.
        assert totaux[("Cotisations", "Mutuelle")]["Base cumulée"] is None
        assert totaux[("Cotisations", "Mutuelle")]["Montant salarial"] == pytest.approx(52.86)

    def test_un_mois_sans_bulletin_n_a_pas_de_ligne(self):
        detail = detail_de_la_fiche(_fiche([_bulletin(2026, 9)]))
        assert {l["Mois"] for l in detail["brut"]} == {"09/2026"}

    def test_le_classeur_detaille_a_des_nombres(self):
        fiche = _fiche([_bulletin(2026, 9), _bulletin(2026, 10)])
        classeur = load_workbook(io.BytesIO(fiche_en_xlsx(fiche, detail_de_la_fiche(fiche))))
        assert classeur.sheetnames == [
            "Fiche individuelle",
            "Brut mois par mois",
            "Cotisations mois par mois",
            "Totaux de la période",
        ]
        cotisations = classeur["Cotisations mois par mois"]
        entete = [c.value for c in cotisations[1]]
        assert entete[:4] == ["Mois", "Bulletin", "Rubrique", "Libellé"]
        ligne = [c for c in cotisations[2]]
        # Des nombres, pas du texte : Excel peut refaire les calculs.
        assert isinstance(ligne[4].value, (int, float)) and isinstance(ligne[6].value, (int, float))
        assert ligne[6].number_format == "#,##0.00"
        assert ligne[5].value == 6.9
        assert cotisations.auto_filter.ref.startswith("A1:")


class TestPdf:
    def _texte(self, pdf: bytes) -> str:
        return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)

    def test_pdf_simple(self):
        fiche = _fiche([_bulletin(2026, 9), _bulletin(2026, 10)])
        texte = self._texte(fiche_en_pdf(fiche))
        assert "Fiche individuelle — Jean EXEMPLE" in texte
        assert "SALAIRE BRUT" in texte and "4 000,00" in texte
        assert "Salaire de référence retenu" in texte
        assert "Cotisations mois par mois" not in texte

    def test_pdf_detaille(self):
        fiche = _fiche([_bulletin(2026, 9), _bulletin(2026, 10)])
        texte = self._texte(fiche_en_pdf(fiche, detail_de_la_fiche(fiche)))
        assert "Fiche individuelle détaillée" in texte
        assert "Cotisations mois par mois" in texte
        assert "Sécurité sociale Vieillesse plafonnée" in texte


class TestGeneration:
    def test_mode_et_format_illisibles(self):
        with pytest.raises(ValueError, match="Mode illisible"):
            generer_fiche_individuelle("c1", "e1", mode="complet")
        with pytest.raises(ValueError, match="Format illisible"):
            generer_fiche_individuelle("c1", "e1", format="csv")

    def test_nom_du_fichier(self):
        assert nom_du_fichier(EMPLOYE, (2026, 1), (2026, 12)).endswith("-2026-01-2026-12.xlsx")
        detaille = nom_du_fichier(EMPLOYE, (2026, 1), (2026, 12), mode="detaille", extension="pdf")
        assert detaille == "fiche-individuelle-detaillee-Jean-EXEMPLE-2026-01-2026-12.pdf"

    def test_la_generation_lit_et_rend_le_pdf_detaille(self):
        from app.modules.exports.infrastructure import (
            export_fiche_individuelle as module,
        )

        class Requete:
            def __init__(self, donnees):
                self.donnees = donnees

            def __getattr__(self, _nom):
                return lambda *a, **k: self

            def execute(self):
                return SimpleNamespace(data=self.donnees)

        tables = {"employees": [EMPLOYE], "payslips": [_bulletin(2026, 9), _bulletin(2026, 10, status="brouillon")]}
        faux = SimpleNamespace(table=lambda nom: Requete(tables[nom]))
        with patch.object(module, "supabase", faux):
            contenu, nom = generer_fiche_individuelle(
                "c1", "e1", "2026-09", "2026-10", mode="detaille", format="pdf", brouillons=False,
                aujourd_hui=date(2026, 12, 4),
            )
        assert contenu.startswith(b"%PDF")
        assert nom.startswith("fiche-individuelle-detaillee-") and nom.endswith(".pdf")
        texte = "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(contenu)).pages)
        assert "validés seulement" in texte
        assert "brouillon, non compté" in texte.replace("\n", " ")


class TestRoute:
    def _utilisateur(self):
        return SimpleNamespace(
            id="u1",
            is_platform_admin=False,
            active_company_id="c1",
            consultation=False,
            has_rh_access_in_company=lambda cid: cid == "c1",
        )

    def test_la_route_transmet_mode_format_et_brouillons_et_rend_le_pdf(self):
        from app.modules.exports.api.router import fiche_individuelle as route

        with (
            patch("app.modules.exports.api.router.access_control_service.require_employee_access", return_value=None),
            patch(
                "app.modules.exports.application.service.generate_fiche_individuelle",
                return_value=(b"%PDF", "fiche-individuelle-detaillee-Jean-EXEMPLE-2026-01-2026-12.pdf"),
            ) as generer,
        ):
            reponse = route(
                "e1", "2026-01", "2026-12", "detaille", "pdf", False,
                current_user=self._utilisateur(), company_id="c1",
            )
        assert generer.call_args.kwargs == {"mode": "detaille", "format": "pdf", "brouillons": False}
        assert reponse.media_type == "application/pdf"
        assert reponse.body == b"%PDF"

    def test_un_mode_illisible_est_refuse_en_400(self):
        from fastapi import HTTPException

        from app.modules.exports.api.router import fiche_individuelle as route

        with (
            patch("app.modules.exports.api.router.access_control_service.require_employee_access", return_value=None),
            pytest.raises(HTTPException) as erreur,
        ):
            route("e1", None, None, "complet", current_user=self._utilisateur(), company_id="c1")
        assert erreur.value.status_code == 400
