"""Contrats complémentaires saisis à la main ou lus sur une fiche de paramétrage (lot OC, 26/12/2026).

Fiche de référence : AG2R La Mondiale, organisme P0942, trois contrats (santé 0NF7224M au
forfait, prévoyance cadres 3000845P en tranches A/B/C, prévoyance non-cadres 6445230P).
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

from app.modules.dsn_export.application import lecture_fiche_oc, parametrage
from app.modules.dsn_export.domain.contrats_complementaires import (
    contrats_saisis,
    fusionner_contrats,
    proposition_de_la_fiche,
)
from app.modules.dsn_export.domain.settings import DsnSettings


def _ligne(reference, population, base, taux="", montant="", libelle="Prévoyance"):
    return {
        "organisme": "P0942", "delegataire": "", "reference": reference, "libelle_contrat": libelle,
        "debut_validite": "01012026", "periodicite": "Trimestre", "code_option": "",
        "code_population": population, "libelle_population": "", "type_base": base,
        "libelle_base": "", "taux": taux, "montant": montant,
    }


LIGNES_FICHE = [
    _ligne("0NF7224M", "010", "20", montant="62,32 €", libelle="Santé"),
    _ligne("0NF7224M", "010", "20", montant="107.93", libelle="Santé"),
    _ligne("3000845P", "021", "11", taux="4,715 %"),
    _ligne("3000845P", "021", "14", taux="2.367"),
    _ligne("6445230P", "S10", "11", taux="0.43"),
]


def test_la_fiche_donne_un_contrat_par_reference_et_ses_lignes_propres():
    p = proposition_de_la_fiche(LIGNES_FICHE)
    assert [c["reference"] for c in p["contrats"]] == ["0NF7224M", "3000845P", "6445230P"]
    assert p["contrats"][0]["libelle"] == "Santé"
    assert p["lignes"][0]["montant"] == "62.32" and p["lignes"][0]["libelle_base"] == "Forfait"
    assert p["lignes"][2]["taux"] == "4.715" and p["lignes"][3]["libelle_base"] == "Tranche C"


def test_un_contrat_connu_garde_son_ordre_un_nouveau_prend_le_premier_libre():
    existants = [
        {"reference": "3000845P", "organisme": "P0942", "nature": "01", "ordre": "2", "type_population": "x"},
        {"reference": "AUTRE", "organisme": "P0001", "nature": "01", "ordre": "1"},
    ]
    fusion = fusionner_contrats(existants, proposition_de_la_fiche(LIGNES_FICHE)["contrats"])
    par_ref = {c["reference"]: c for c in fusion}
    assert par_ref["3000845P"]["ordre"] == "2" and par_ref["3000845P"]["type_population"] == "x"
    assert par_ref["3000845P"]["libelle"] == "Prévoyance"  # libellé vide complété
    assert par_ref["0NF7224M"]["ordre"] == "3" and par_ref["6445230P"]["ordre"] == "4"


def test_la_saisie_a_la_main_ecarte_les_lignes_sans_reference_et_numerote():
    saisis = contrats_saisis(
        [{"reference": " 3000845p ", "organisme": "p0942"}, {"reference": "", "organisme": "X"},
         {"reference": "B", "organisme": "P1", "ordre": "1"}]
    )
    assert saisis == [
        {"reference": "3000845P", "organisme": "P0942", "delegataire": "", "nature": "01", "ordre": "2"},
        {"reference": "B", "organisme": "P1", "delegataire": "", "nature": "01", "ordre": "1"},
    ]


def test_l_ecran_remplace_la_liste_et_refuse_deux_fois_le_meme_ordre():
    modifs = {"organismes_complementaires": [
        {"reference": "A", "organisme": "P1", "ordre": "1"}, {"reference": "B", "organisme": "P1", "ordre": "1"}]}
    modifie = parametrage.appliquer_modifications(DsnSettings(), modifs)
    assert len(modifie.organismes_complementaires) == 2
    assert any("même ordre" in e for e in parametrage.erreurs_de_saisie(modifie, modifs))
    ok = {"organismes_complementaires": [{"reference": "A", "organisme": "P1"}]}
    assert parametrage.erreurs_de_saisie(parametrage.appliquer_modifications(DsnSettings(), ok), ok) == []


def test_une_correction_d_un_contact_ne_touche_pas_aux_contrats():
    existant = DsnSettings(organismes_complementaires=[{"reference": "A", "organisme": "P1", "nature": "01", "ordre": "1"}])
    modifie = parametrage.appliquer_modifications(existant, {"contact_emetteur_nom": "X"})
    assert modifie.organismes_complementaires == existant.organismes_complementaires


def test_la_lecture_par_l_ia_assemble_les_pages():
    pages = [SimpleNamespace(page_index=0, png_bytes=b"1", vision_mime_type="image/png"),
             SimpleNamespace(page_index=1, png_bytes=b"2", vision_mime_type="image/png")]
    reponses = iter([SimpleNamespace(data={"lignes": LIGNES_FICHE[:2]}), SimpleNamespace(data={"lignes": LIGNES_FICHE[2:]})])
    with (
        patch("app.shared.infrastructure.documents.text_extraction.render_document_pages",
              return_value=SimpleNamespace(pages=pages, warnings=[])),
        patch("app.shared.infrastructure.ai.structured_vision.extract_structured_json_from_image",
              side_effect=lambda **_: next(reponses)),
    ):
        lu = lecture_fiche_oc.lire_fiche_oc(b"%PDF", "fiche.pdf")
    assert lu["pages"] == 2 and len(lu["lignes"]) == 5 and len(lu["contrats"]) == 3


def test_une_fiche_sans_contrat_est_refusee():
    with (
        patch("app.shared.infrastructure.documents.text_extraction.render_document_pages",
              return_value=SimpleNamespace(pages=[SimpleNamespace(page_index=0, png_bytes=b"1", vision_mime_type="image/png")], warnings=[])),
        patch("app.shared.infrastructure.ai.structured_vision.extract_structured_json_from_image",
              return_value=SimpleNamespace(data={"lignes": []})),
    ):
        try:
            lecture_fiche_oc.lire_fiche_oc(b"%PDF", "fiche.pdf")
        except lecture_fiche_oc.LectureFicheImpossible:
            return
    raise AssertionError("une fiche vide aurait dû être refusée")
