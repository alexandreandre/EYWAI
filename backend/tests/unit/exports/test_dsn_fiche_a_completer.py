"""La fiche qui ferait refuser la DSN par DSN-VAL est signalée avant la génération."""

import pytest

from app.modules.dsn_export.domain.fiche_a_completer import (
    fiche_a_completer,
    manques_fiche_dsn,
)
from app.modules.exports.infrastructure.export_dsn import check_dsn_data

pytestmark = pytest.mark.unit


def _cdi(**extra):
    base = {
        "contract_type": "CDI",
        "date_naissance": "1980-08-14",
        "lieu_naissance": "ALBERTVILLE (73)",
        "adresse": {"rue": "1 rue du Test", "code_postal": "73200", "ville": "ALBERTVILLE"},
        "classification_conventionnelle": {"pcs": "674a"},
    }
    base.update(extra)
    return base


def test_fiche_complete_rien_a_signaler():
    assert fiche_a_completer(_cdi()) == []


def test_pcs_absent_est_signale():
    manques = fiche_a_completer(_cdi(classification_conventionnelle={}))
    assert any("S21.G00.40.004" in m and "manquant" in m for m in manques)


def test_pcs_hors_format_est_signale_sans_etre_corrige():
    # « 54A1 » est un code PCS 2020 : la DSN ne connaît que la PCS-ESE 2017.
    manques = fiche_a_completer(_cdi(classification_conventionnelle={"pcs": "54A1"}))
    assert any("S21.G00.40.004" in m and "54A1" in m for m in manques)


def test_pcs_9999_profession_inconnue_est_accepte():
    # « 9999 - Profession et catégorie professionnelle non connue ou non communiquée »
    # est dans la table DSN PCSESE (net-entreprises, P26V01 et P27V01) : DSN-VAL l'accepte.
    assert fiche_a_completer(_cdi(classification_conventionnelle={"pcs": "9999"})) == []


@pytest.mark.parametrize("code", ["674A", "999a", "100a"])
def test_pcs_bien_forme_mais_absent_de_la_liste_officielle(code):
    # CRE-11 (cahier technique 2026.1.2, p. 183) : seules les valeurs de la table DSN PCSESE
    # passent, minuscules comprises (p. 88). « 999a » a la forme d'un code sans en être un.
    manques = manques_fiche_dsn(_cdi(classification_conventionnelle={"pcs": code}))
    assert [m.champ for m in manques] == [f"code PCS-ESE « {code} » hors liste"]
    assert manques[0].message == (
        f"Code PCS-ESE (S21.G00.40.004) « {code} » absent de la liste officielle "
        "(table DSN PCSESE, contrôle CRE-11) : à choisir dans la liste sur la fiche"
    )


def test_cdd_sans_date_de_fin_ni_motif():
    manques = fiche_a_completer(_cdi(contract_type="CDD"))
    assert any("S21.G00.40.010" in m for m in manques)
    assert any("S21.G00.40.021" in m for m in manques)


def test_cdd_complet_par_la_fiche_et_la_reprise():
    emp = _cdi(
        contract_type="CDD",
        contract_end_date="2026-12-18",
        specificites_paie={"dsn_reprise": {"motif_recours": "02"}},
    )
    assert fiche_a_completer(emp) == []


def test_apprenti_sans_diplome_ni_fin():
    manques = fiche_a_completer(_cdi(contract_type="Apprentissage"))
    assert any("S21.G00.30.025" in m for m in manques)
    assert any("S21.G00.40.010" in m for m in manques)
    assert not any("S21.G00.40.021" in m for m in manques)


def test_apprenti_complet():
    emp = _cdi(
        contract_type="Apprentissage",
        contract_end_date="2028-08-31",
        specificites_paie={"dsn_reprise": {"niveau_diplome_prepare": "05"}},
    )
    assert fiche_a_completer(emp) == []


def test_date_de_naissance_absente_est_signalee():
    manques = fiche_a_completer(_cdi(date_naissance=None))
    assert any("S21.G00.30.006" in m for m in manques)


def test_type_de_contrat_absent_est_signale():
    # Sans type, la DSN déclarerait un CDI (nature 01) sans rien dire.
    manques = fiche_a_completer(_cdi(contract_type=None))
    assert any("S21.G00.40.007" in m for m in manques)


def test_apprenti_avec_fin_prevue_saisie_pour_la_dsn():
    # La fiche d'un apprenti n'a pas de date de fin de contrat : la date de
    # fin prévue se saisit dans la reprise DSN, au format de l'écran.
    emp = _cdi(
        contract_type="Apprentissage",
        specificites_paie={
            "dsn_reprise": {"niveau_diplome_prepare": "05", "date_fin_contrat": "2028-08-31"}
        },
    )
    assert fiche_a_completer(emp) == []


def test_les_champs_manquants_se_disent_en_mots_simples():
    emp = {"contract_type": "CDD", "classification_conventionnelle": {}}
    assert [m.champ for m in manques_fiche_dsn(emp)] == [
        "code PCS-ESE",
        "date de naissance",
        "lieu de naissance",
        "code postal de l'adresse",
        "date de fin prévue du contrat",
        "motif de recours du CDD",
    ]
    apprenti = _cdi(contract_type="Apprentissage")
    assert [m.champ for m in manques_fiche_dsn(apprenti)] == [
        "date de fin prévue du contrat",
        "niveau de diplôme préparé",
    ]
    assert [m.champ for m in manques_fiche_dsn(_cdi(contract_type=None))] == ["type de contrat"]


def test_l_apercu_reprend_ces_manques_dans_ses_avertissements():
    emp = {
        "id": "e1", "first_name": "A", "last_name": "B", "nir": "1850575123456",
        "contract_type": "CDD",
        "adresse": {"rue": "1", "ville": "L", "code_postal": "69000"},
        "classification_conventionnelle": {},
    }
    _, warnings = check_dsn_data(
        "c", "2026-09", [{"employee": emp, "brut": 2000.0, "net_imposable": 1500.0}],
        {"siret": "73282932000074", "code_naf": "2229A"},
    )
    assert any("S21.G00.40.004" in w for w in warnings)


def _anomalies_nir(nir):
    emp = {
        "id": "e1", "first_name": "Jeanne", "last_name": "ESSAI", "nir": nir,
        "contract_type": "CDI", "date_naissance": "1980-08-14",
        "adresse": {"rue": "1", "ville": "L", "code_postal": "69000"},
        "classification_conventionnelle": {"pcs": "674a"},
    }
    anomalies, _ = check_dsn_data(
        "c", "2026-11", [{"employee": emp, "brut": 2000.0, "net_imposable": 1500.0}],
        {"siret": "73282932000074", "code_naf": "2229A"},
    )
    return [a for a in anomalies if "NIR" in a["message"]]


@pytest.mark.parametrize("nir", ["18505751234", "", "985057512345678", "1850575 1234"])
def test_nir_incomplet_ou_absent_bloque_la_dsn_et_dit_ou_corriger(nir):
    # 04/12 : la fiche s'enregistre désormais avec un NIR incomplet (avertissement seulement) ;
    # il partirait tel quel dans S21.G00.30.001. Numéros fictifs.
    anomalies = _anomalies_nir(nir)
    assert len(anomalies) == 1
    assert anomalies[0]["severity"] == "blocking"
    assert anomalies[0]["message"].startswith("Salarié Jeanne ESSAI : NIR ")
    assert "fiche du salarié, champ NIR" in anomalies[0]["message"]


@pytest.mark.parametrize(
    "nir",
    [
        "1850575123456",    # 13 caractères repris de la DSN, sans clé
        "185057512345612",  # clé fausse : la DSN ne déclare que les 13 premiers
        "184127645108946",  # clé juste
        "293092A12345643",  # Corse
        "2 93 09 2b 123 456",
    ],
)
def test_nir_qui_donne_13_caracteres_conformes_passe(nir):
    assert _anomalies_nir(nir) == []


@pytest.mark.parametrize("lieu", [None, "", "  ", "(73)"])
def test_lieu_de_naissance_vide(lieu):
    # CCH-11 de S21.G00.30.007 : la DSN serait refusée.
    assert [m.champ for m in manques_fiche_dsn(_cdi(lieu_naissance=lieu))] == ["lieu de naissance"]


@pytest.mark.parametrize("adresse", [None, {}, {"rue": "1 rue du Test", "ville": "ALBERTVILLE"}])
def test_adresse_sans_code_postal(adresse):
    assert [m.champ for m in manques_fiche_dsn(_cdi(adresse=adresse))] == ["code postal de l'adresse"]


def test_adresse_sans_ville():
    # CCH-11 de S21.G00.30.010 : obligatoire avec le code postal.
    manques = manques_fiche_dsn(_cdi(adresse={"code_postal": "73200"}))
    assert [m.champ for m in manques] == ["ville de l'adresse"]


@pytest.mark.parametrize("contrat", ["Contrat de professionnalisation", "Stage"])
def test_professionnalisation_et_stage_ont_une_date_de_fin(contrat):
    # Natures 02 et 29 : S21.G00.40.010 obligatoire (CCH-12).
    assert [m.champ for m in manques_fiche_dsn(_cdi(contract_type=contrat))] == [
        "date de fin prévue du contrat"
    ]
    assert fiche_a_completer(_cdi(contract_type=contrat, contract_end_date="2027-08-31")) == []


@pytest.mark.parametrize(("fin", "manque"), [("31082025", True), ("31082027", False)])
def test_une_fin_reprise_d_un_contrat_d_avant_ne_compte_pas(fin, manque):
    # Le constructeur l'écarte (CCH-11) : la rubrique partirait vide.
    apprenti = _cdi(
        contract_type="Apprentissage",
        hire_date="2026-09-01",
        specificites_paie={"dsn_reprise": {"date_fin_contrat": fin, "niveau_diplome_prepare": "05"}},
    )
    assert [m.champ for m in manques_fiche_dsn(apprenti)] == (
        ["date de fin prévue du contrat"] if manque else []
    )


def test_une_fin_d_avant_le_second_contrat_de_la_fiche_est_dite():
    # Un CDD suivi d'un apprentissage : la DSN déclare le début du second (CCH-11).
    apprenti = _cdi(
        contract_type="Apprentissage",
        hire_date="2024-09-01",
        contract_end_date="2026-11-30",
        specificites_paie={
            "dsn_reprise": {"date_debut_contrat": "2026-12-01", "niveau_diplome_prepare": "05"}
        },
    )
    assert [m.champ for m in manques_fiche_dsn(apprenti)] == [
        "fin de contrat (30/11/2026) avant son début (01/12/2026)"
    ]


def test_ces_controles_ne_lisent_que_les_colonnes_annoncees():
    """« Avant la paie » ne demande que COLONNES_DE_LA_FICHE : une colonne lue sans y
    être ferait passer tous les salariés pour incomplets."""
    from app.modules.dsn_export.domain.fiche_a_completer import COLONNES_DE_LA_FICHE

    class Fiche(dict):
        lues: set[str] = set()

        def get(self, cle, defaut=None):
            self.lues.add(cle)
            return super().get(cle, defaut)

    for contrat in ("CDI", "CDD", "Apprentissage", "Stage"):
        manques_fiche_dsn(Fiche(contract_type=contrat))
        manques_fiche_dsn(Fiche(contract_type=contrat, date_naissance="1980-08-14"))
    # Les autres noms : ceux des jeux de conformité, sans colonne en base.
    hors_base = {
        "address", "birth_date", "date_entree", "date_fin_contrat", "dsn_reprise",
        "motif_recours_cdd", "niveau_diplome_prepare", "pcs",
    }
    assert Fiche.lues - hors_base == set(COLONNES_DE_LA_FICHE)
