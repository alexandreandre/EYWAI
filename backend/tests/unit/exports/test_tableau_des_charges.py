"""Tableau des charges au format de Quadra : une ligne par cotisation et par taux, un
sous-total par caisse, l'impôt à la source par taux, le total général et l'effectif payé.

Demande d'Elsa du 03/11/2026 : l'export « Charges sociales par caisse » doit ressembler,
voire être identique, au « Tableau des charges » de Quadra (pièce : Comitech, août 2026).
"""

from __future__ import annotations

import pytest

from app.modules.exports.domain.tableau_des_charges import construire_tableau

pytestmark = pytest.mark.unit


def _ligne(coti_id, libelle, base, sal=0.0, pat=0.0, taux_sal=None, taux_pat=None):
    return {"coti_id": coti_id, "libelle": libelle, "base": base, "montant_salarial": sal,
            "montant_patronal": pat, "taux_salarial": taux_sal, "taux_patronal": taux_pat}


def _bulletin(lignes, pas=None, sexe="M", employee_id="e1"):
    return {"employee_id": employee_id, "cotisations_detail": lignes, "pas": pas, "sexe": sexe}


def test_deux_bulletins_au_meme_taux_font_une_ligne_qui_somme_base_et_montants():
    t = construire_tableau([
        _bulletin([_ligne("at_mp", "Accident du travail", 1000.0, pat=31.5)], employee_id="e1"),
        _bulletin([_ligne("at_mp", "Accident du travail", 2000.0, pat=63.0)], employee_id="e2"),
    ])
    urssaf = t.sections[0]
    assert urssaf.organisme == "URSSAF"
    [ligne] = urssaf.lignes
    assert (ligne.base, ligne.montant_patronal, ligne.montant_total) == (3000.0, 94.5, 94.5)
    assert ligne.taux_patronal == 3.15 and ligne.taux_total == 3.15


def test_meme_libelle_a_deux_taux_fait_deux_lignes():
    """Quadra sépare la maladie à 7 % et le complément à 6 % (libellés identiques au bulletin)."""
    t = construire_tableau([_bulletin([
        _ligne("securite_sociale_maladie", "Sécu.Soc-Mal.Mater.Inval.Déc.", 4822.55, pat=337.58),
        _ligne("securite_sociale_maladie", "Sécu.Soc-Mal.Mater.Inval.Déc.", 4822.55, pat=289.35),
    ])])
    taux = sorted(l.taux_patronal for l in t.sections[0].lignes)
    assert taux == [6.0, 7.0]


def test_part_salariale_et_patronale_sur_une_ligne():
    t = construire_tableau([_bulletin([
        # Le bulletin range les taux en fraction (0,069 pour 6,90 %).
        _ligne("vieillesse_plafonnee", "Vieillesse plafonnée", 1000.0, sal=69.0, pat=85.5, taux_sal=0.069, taux_pat=0.0855),
    ])])
    [l] = t.sections[0].lignes
    assert (l.taux_salarial, l.taux_patronal, l.taux_total) == (6.9, 8.55, 15.45)
    assert (l.montant_salarial, l.montant_patronal, l.montant_total) == (69.0, 85.5, 154.5)


def test_sous_totaux_par_caisse_dans_l_ordre_de_quadra_et_total_general():
    t = construire_tableau([_bulletin(
        [
            _ligne("mutuelle", "Mutuelle", 0.0, sal=35.24, pat=40.0),
            _ligne("retraite_comp_t1", "Retraite T1", 1000.0, sal=31.5, pat=47.2),
            _ligne("at_mp", "Accident du travail", 1000.0, pat=31.5),
        ],
        pas={"base": 900.0, "taux": 2.2, "montant": 19.8},
    )])
    assert [s.organisme for s in t.sections] == ["URSSAF", "RETRAITE", "DGFIP", "MUTUELLE"]
    assert [(s.salarial, s.patronal) for s in t.sections] == [(0.0, 31.5), (31.5, 47.2), (19.8, 0.0), (35.24, 40.0)]
    assert (t.salarial, t.patronal, t.total) == (86.54, 118.7, 205.24)


def test_l_impot_a_la_source_par_taux():
    t = construire_tableau([
        _bulletin([], pas={"base": 1428.54, "taux": 1.8, "montant": 25.71}, employee_id="e1"),
        _bulletin([], pas={"base": 3404.86, "taux": 4.5, "montant": 153.22}, employee_id="e2"),
        _bulletin([], pas={"base": 100.0, "taux": 1.8, "montant": 1.8}, employee_id="e3"),
        _bulletin([], pas={"base": 500.0, "taux": 0.0, "montant": 0.0}, employee_id="e4"),
    ])
    [dgfip] = t.sections
    assert dgfip.organisme == "DGFIP"
    assert [(l.taux_salarial, l.base, l.montant_salarial) for l in dgfip.lignes] == [(1.8, 1528.54, 27.51), (4.5, 3404.86, 153.22)]


def test_une_ligne_a_zero_n_apparait_pas_et_une_reduction_se_lit_comme_chez_quadra():
    """Quadra : « REDUCTION GENERALE  base 5725.81  taux 100.0000-  montant 5725.81- ». Le
    bulletin repris porte la base en négatif ; la part retraite est ventilée à part."""
    t = construire_tableau([_bulletin([
        _ligne("fnal", "FNAL", 1000.0, pat=0.0),
        _ligne("reduction_generale", "EXO., ECRET. ET ALLEG. COTIS", -6660.4, pat=-5654.9),
    ])])
    [l] = t.sections[0].lignes
    assert (l.base, l.taux_patronal, l.montant_patronal) == (5654.9, -100.0, -5654.9)


def test_pas_de_taux_retrouve_pour_un_forfait_de_mutuelle_ni_pour_la_deduction_d_heures_sup():
    """La mutuelle est un forfait ; la déduction patronale d'heures sup a pour base des
    heures (1,50 € l'heure) : un « taux » retrouvé n'y voudrait rien dire."""
    t = construire_tableau([_bulletin([
        _ligne("mutuelle", "GAN MUTUELLE ISOLE", 350.88, sal=350.88, pat=350.76),
        _ligne("deduction_hs_patronale", "REDUCT HEURES SUPPL.", 173.0, pat=-259.55),
    ])])
    lignes = [l for s in t.sections for l in s.lignes]
    assert all(l.taux_salarial is None and l.taux_patronal is None for l in lignes)


def test_effectif_paye_femmes_et_hommes():
    t = construire_tableau([
        _bulletin([], sexe="F", employee_id="e1"),
        _bulletin([], sexe="M", employee_id="e2"),
        _bulletin([], sexe="M", employee_id="e2"),  # deux bulletins (deux contrats) : un salarié
        _bulletin([], sexe=None, employee_id="e3"),
    ])
    assert (t.payes, t.femmes, t.hommes) == (3, 1, 1)


def test_la_feuille_porte_le_titre_les_sous_totaux_et_l_effectif():
    from datetime import datetime

    from openpyxl import Workbook

    from app.modules.exports.infrastructure.export_tableau_des_charges import ecrire_tableau_des_charges

    t = construire_tableau([_bulletin(
        [_ligne("at_mp", "Accident du travail", 1000.0, pat=31.5),
         _ligne("retraite_comp_t1", "Retraite T1", 1000.0, sal=31.5, pat=47.2)],
        pas={"base": 900.0, "taux": 2.2, "montant": 19.8}, sexe="F",
    )])
    wb = Workbook()
    ecrire_tableau_des_charges(wb.active, t, "2026-08", {"company_name": "SOCIÉTÉ"}, datetime(2026, 9, 9, 13, 52))
    valeurs = [tuple(r) for r in wb.active.iter_rows(values_only=True)]
    textes = [str(v) for r in valeurs for v in r if v is not None]
    assert "TABLEAU DES CHARGES DE 08/26 - En Euros" in textes
    assert "Le : 09/09/2026 à 13:52" in textes
    assert tuple(valeurs[7][:8]) == (None, None, "CHARGES TOTALES", None, "CHARGES SALARIALES", None, "CHARGES PATRONALES", None)
    assert tuple(valeurs[8][1:8]) == ("BASE", "Taux", "Montant", "Taux", "Montant", "Taux", "Montant")
    total_general = next(r for r in valeurs if r[0] == ">>>> TOTAUX GÉNÉRAUX")
    assert total_general[1:8] == (None, None, 130.0, None, 51.3, None, 78.7)
    assert any(str(r[0]).startswith(">>>> URSSAF") for r in valeurs)
    assert not any("Écart" in t for t in textes)
    assert "Employés payés sur la période : 1 (Femmes : 1 Hommes : 0)" in textes


def test_un_taux_imprime_suffit_a_regrouper_malgre_l_arrondi_de_l_autre_part():
    """Prévoyance non cadre : part salariale imprimée à 0,465 %, part patronale retrouvée
    (83,95 / 18 059,04 = 0,4649 ; 35,75 / 7 685,20 = 0,4652) : une seule ligne."""
    t = construire_tableau([
        _bulletin([_ligne("prevoyance_non_cadre", "PREVOYANCE NON CADRE TA", 18059.04, sal=83.95, pat=83.95, taux_sal=0.00465)], employee_id="e1"),
        _bulletin([_ligne("prevoyance_non_cadre", "PREVOYANCE NON CADRE TA", 7685.20, sal=35.75, pat=35.75, taux_sal=0.00465)], employee_id="e2"),
    ])
    [l] = t.sections[0].lignes
    assert (l.base, l.taux_salarial, l.montant_patronal) == (25744.24, 0.465, 119.7)


def test_la_mutuelle_n_a_jamais_de_taux_meme_imprime():
    t = construire_tableau([_bulletin([_ligne("mutuelle", "GAN MUTUELLE ISOLE", 350.88, sal=350.88, pat=350.76, taux_sal=0.01)])])
    [l] = t.sections[0].lignes
    assert (l.taux_salarial, l.taux_patronal, l.taux_total) == (None, None, None)


def test_la_reduction_generale_calculee_par_martine_fait_une_seule_ligne():
    """Martine imprime le coefficient de chaque salarié comme taux : une ligne par salarié.
    Quadra n'en fait qu'une : base = montant, taux −100 %."""
    t = construire_tableau([
        _bulletin([_ligne("reduction_generale", "Réduction générale de cotisations", 1793.0, pat=-43.74, taux_pat=0.0244)], employee_id="e1"),
        _bulletin([_ligne("reduction_generale", "Réduction générale de cotisations", 1871.6, pat=-423.72, taux_pat=0.2264)], employee_id="e2"),
    ])
    [l] = t.sections[0].lignes
    assert (l.base, l.taux_patronal, l.montant_patronal) == (467.46, -100.0, -467.46)


def test_jei_zone_404_une_ligne_dans_l_urssaf():
    """Zone 404, 17/11 : l'exonération JEI partait en « organisme non rattaché », sur
    deux lignes (taux retrouvés différents), et l'URSSAF gardait les cotisations pleines."""
    t = construire_tableau([
        _bulletin([
            _ligne("securite_sociale_maladie", "Maladie", 5000.0, pat=350.0, taux_pat=0.07),
            _ligne("exoneration_jei", "Exonération JEI (cotisations patronales)", 5000.0, pat=-1445.5),
        ], employee_id="e1"),
        _bulletin([
            _ligne("securite_sociale_maladie", "Maladie", 3000.0, pat=210.0, taux_pat=0.07),
            _ligne("exoneration_jei", "Exonération JEI (cotisations patronales)", 4000.0, pat=-1042.4),
        ], employee_id="e2"),
    ])
    assert [s.organisme for s in t.sections] == ["URSSAF"]
    jei = [l for l in t.sections[0].lignes if "JEI" in l.libelle]
    assert len(jei) == 1
    assert jei[0].montant_patronal == -2487.9
    assert jei[0].taux_patronal is None


def test_solde_de_taxe_d_apprentissage_a_part():
    t = construire_tableau([_bulletin([
        _ligne("taxe_apprentissage", "Taxe d'apprentissage", 5000.0, pat=34.0, taux_pat=0.0068),
        _ligne("taxe_apprentissage_solde", "Solde taxe d'apprentissage", 5000.0, pat=4.5, taux_pat=0.0009),
    ])])
    assert [s.organisme for s in t.sections] == ["URSSAF", "URSSAF_SOLDE_TA"]
    assert "avril N+1" in t.sections[1].libelle


def test_lignes_reprises_de_quadra_rattachees_par_leur_libelle():
    from app.modules.exports.domain.accounting_plan import resolve_organisme_from_coti_id

    assert resolve_organisme_from_coti_id("autre", "PREV GROUPAMA NC TA") == "PREVOYANCE"
    assert resolve_organisme_from_coti_id("autre", "E_V6 PREVOYANCE NON CADRE TU1 META") == "PREVOYANCE"
    assert resolve_organisme_from_coti_id("autre", "REDUCTION HS PP > 20") == "URSSAF"
    assert resolve_organisme_from_coti_id("autre", "Régul. JEI URSSAF VIEIL PLAF N") == "URSSAF"
    assert resolve_organisme_from_coti_id("autre", "Ligne inconnue") == "INCONNU"
    assert resolve_organisme_from_coti_id("autre", "CSG/CRDS SUR PREV PATRONALE") == "URSSAF"
    assert resolve_organisme_from_coti_id("autre", "FORFAIT SOCIAL 8% PREV CADRE") == "URSSAF"
    assert resolve_organisme_from_coti_id("autre", "Retraite Sécurité sociale plafonnée") == "URSSAF"
    assert resolve_organisme_from_coti_id("autre", "Retraite complémentaire T1 AGIRC-ARRCO") == "RETRAITE"
    # Un identifiant connu prime toujours sur le libellé.
    assert resolve_organisme_from_coti_id("mutuelle", "PREV GROUPAMA") == "MUTUELLE"


# --- Format de l'expert-comptable (modèle Silae de Murillon, T1) ---------------


def _tableau_murillon():
    return construire_tableau([
        _bulletin([
            _ligne("securite_sociale_maladie", "Maladie - maternité - invalidité - décès", 2000.0, pat=140.0, taux_pat=0.07),
            _ligne("vieillesse_plafonnee", "Vieillesse plafonnée", 2000.0, sal=138.0, pat=171.0, taux_sal=0.069, taux_pat=0.0855),
            _ligne("reduction_generale", "Réduction générale", 0.0, pat=-300.0),
            _ligne("retraite_comp_t1", "Retraite TU1", 2000.0, sal=63.0, pat=94.4),
        ], pas={"base": 1800.0, "taux": 2.0, "montant": 36.0}, employee_id="e1"),
        _bulletin([
            _ligne("securite_sociale_maladie", "Maladie - maternité - invalidité - décès", 1000.0, pat=70.0, taux_pat=0.07),
            _ligne("vieillesse_plafonnee", "Vieillesse plafonnée", 1000.0, sal=69.0, pat=85.5, taux_sal=0.069, taux_pat=0.0855),
        ], employee_id="e2"),
    ])


def test_nombre_de_salaries_par_ligne():
    t = _tableau_murillon()
    urssaf = next(s for s in t.sections if s.organisme == "URSSAF")
    maladie = next(l for l in urssaf.lignes if l.coti_id == "securite_sociale_maladie")
    reduction = next(l for l in urssaf.lignes if l.coti_id == "reduction_generale")
    assert (maladie.nb_salaries, maladie.base, maladie.montant_total) == (2, 3000.0, 210.0)
    assert reduction.nb_salaries == 1


def test_code_ducs_des_lignes_urssaf():
    from app.modules.exports.domain.tableau_expert_comptable import code_ducs

    t = _tableau_murillon()
    codes = {l.coti_id: code_ducs(l, s.organisme) for s in t.sections for l in s.lignes}
    assert codes["securite_sociale_maladie"] == "100D"
    assert codes["vieillesse_plafonnee"] == "100P"
    assert codes["reduction_generale"] == "668"
    assert codes["retraite_comp_t1"] == ""  # hors Urssaf : pas de CTP


def test_feuille_expert_comptable_et_son_pdf():
    from datetime import datetime

    from openpyxl import Workbook

    from app.modules.exports.infrastructure.export_tableau_des_charges import (
        COLONNES_EXPERT,
        ecrire_tableau_expert_comptable,
    )

    t = _tableau_murillon()
    wb = Workbook()
    ecrire_tableau_expert_comptable(wb.active, t, "2026-11", {"company_name": "SOCIÉTÉ"}, datetime(2026, 12, 16))
    valeurs = [tuple(r) for r in wb.active.iter_rows(values_only=True)]
    textes = [str(v) for r in valeurs for v in r if v is not None]
    assert "SOCIÉTÉ — Tableau des charges novembre 2026 — édité le 16/12/2026" in textes
    assert tuple(valeurs[0][:7]) == COLONNES_EXPERT
    maladie = next(r for r in valeurs if r[1] == "Maladie - maternité - invalidité - décès")
    assert maladie[2:7] == (2, 3000.0, 7.0, 210.0, "100D")
    pas = next(r for r in valeurs if r[1] == "Impôt sur le revenu prélevé à la source - PAS")
    assert pas[2:7] == (1, 1800.0, None, 36.0, None)
    total = next(r for r in valeurs if r[1] == "Total des charges")
    assert total[5] == t.total
    assert any(str(r[1]).endswith("- 11/2026") for r in valeurs if r[1])

    import io

    from app.shared.utils.export_pdf import xlsx_en_pdf

    tampon = io.BytesIO()
    wb.save(tampon)
    assert xlsx_en_pdf(tampon.getvalue(), "Charges sociales par caisse").startswith(b"%PDF")


# --- Détail par organisme, modèle de la gestionnaire de paie (reçu le 28/12/2026) ---


def _blocs(lignes, period="2026-10", pas=None):
    from app.modules.exports.domain.tableau_par_organisme import blocs_par_organisme

    t = construire_tableau([_bulletin(lignes, pas=pas)])
    blocs = blocs_par_organisme(t, period)
    return t, blocs


def test_un_taux_d_heures_sup_par_salarie_fait_une_seule_ligne():
    """Le bulletin imprime le taux retrouvé de son montant arrondi (11,3109 %, 11,3092 %) :
    43 lignes pour une même réduction en octobre 2026. Quadra : une ligne, 11,31 %."""
    t = construire_tableau([
        _bulletin([_ligne("reduction_hs_salariale", "Réduction HS", 470.96, sal=-53.27, taux_sal=-0.113109)], employee_id="e1"),
        _bulletin([_ligne("reduction_hs_salariale", "Réduction HS", 1581.72, sal=-178.88, taux_sal=-0.113092)], employee_id="e2"),
        _bulletin([_ligne("reduction_hs_salariale", "Réduction HS", 14.03, sal=-1.59, taux_sal=-0.113329)], employee_id="e3"),
    ])
    [l] = t.sections[0].lignes
    assert (l.base, l.montant_salarial, l.taux_salarial, l.nb_salaries) == (2066.71, -233.74, -11.31, 3)


def test_deux_vrais_taux_du_meme_libelle_restent_deux_lignes():
    t = construire_tableau([
        _bulletin([_ligne("assurance_chomage", "Assurance Chômage", 44901.61, pat=1324.60, taux_pat=0.0295)], employee_id="e1"),
        _bulletin([_ligne("assurance_chomage", "Assurance Chômage", 1045.81, pat=41.83, taux_pat=0.04)], employee_id="e2"),
    ])
    assert sorted(l.taux_patronal for l in t.sections[0].lignes) == [2.95, 4.0]


def test_l_urssaf_se_lit_hors_solde_de_taxe_puis_avec_et_l_ags_chomage_a_part():
    t, blocs = _blocs([
        _ligne("at_mp", "Accidents du travail", 1000.0, pat=31.5, taux_pat=0.0315),
        _ligne("ags", "Cotisation AGS", 1000.0, pat=2.5, taux_pat=0.0025),
        _ligne("assurance_chomage", "Assurance Chômage", 1000.0, pat=40.0, taux_pat=0.04),
        _ligne("taxe_apprentissage_solde", "Taxe d'apprentissage (solde)", 1000.0, pat=0.9, taux_pat=0.0009),
    ])
    assert [(b.titre, b.patronal) for b in blocs] == [
        ("Total URSSAF hors solde de la taxe d'apprentissage", 31.5),
        ("URSSAF (solde de la taxe d'apprentissage compris, payé en avril 2027)", 32.4),
        ("URSSAF - AGS et assurance chômage", 42.5),
    ]
    assert t.patronal == 74.9 == round(blocs[1].patronal + blocs[2].patronal, 2)


def test_le_bonus_malus_du_chomage_a_sa_ligne_a_l_urssaf():
    """Modèle : « ASSURANCE CHOMAGE » à 4 % et « BONUS MALUS » à −1,05 % dans l'URSSAF."""
    t, blocs = _blocs([_ligne("assurance_chomage", "Assurance Chômage", 1000.0, pat=29.5, taux_pat=0.0295)])
    [malus] = blocs[0].lignes
    [chomage] = blocs[1].lignes
    assert (malus.libelle, malus.taux_patronal, malus.montant_patronal) == ("Assurance chômage, bonus-malus", -1.05, -10.5)
    assert (chomage.taux_patronal, chomage.montant_patronal) == (4.0, 40.0)
    assert round(sum(b.total for b in blocs), 2) == t.total == 29.5


def test_le_taux_de_droit_commun_du_chomage_est_date():
    from app.modules.exports.domain.tableau_par_organisme import taux_chomage_de_droit_commun

    assert taux_chomage_de_droit_commun("2025-04") == 4.05
    assert taux_chomage_de_droit_commun("2025-05") == 4.0


def test_maladie_famille_et_csg_se_detaillent_au_centime_pres():
    t, blocs = _blocs([
        _ligne("securite_sociale_maladie", "Maladie", 1033.33, pat=134.33, taux_pat=0.13),
        _ligne("allocations_familiales", "Allocations familiales", 1033.33, pat=54.25, taux_pat=0.0525),
        _ligne("csg_non_deductible", "CSG/CRDS non déductible", 1015.25, sal=29.44, taux_sal=0.029),
        _ligne("csg_non_deductible", "CSG/CRDS sur HS non déductible", 100.0, sal=9.7, taux_sal=0.097),
    ])
    [urssaf] = blocs
    assert [l.taux_total for l in urssaf.lignes] == [7.0, 6.0, 3.45, 1.8, 2.4, 0.5, 9.2, 0.5]
    assert (urssaf.salarial, urssaf.patronal) == (39.14, 188.58) == (t.salarial, t.patronal)


def test_un_taux_inconnu_ou_une_regularisation_reste_sur_une_ligne():
    _, blocs = _blocs([
        _ligne("securite_sociale_maladie", "Maladie", 1000.0, pat=125.0, taux_pat=0.125),
        # Régularisation : le montant n'est pas base × taux.
        _ligne("allocations_familiales", "Allocations familiales", 1000.0, pat=12.0, taux_pat=0.0525),
    ])
    assert [(l.libelle, l.montant_patronal) for l in blocs[0].lignes] == [("Maladie", 125.0), ("Allocations familiales", 12.0)]


def test_une_ligne_inconnue_va_dans_autres_et_compte_dans_le_total():
    t, blocs = _blocs([
        _ligne("autre", "Ligne jamais vue", 100.0, sal=1.0, pat=2.0),
        _ligne("at_mp", "Accidents du travail", 1000.0, pat=31.5, taux_pat=0.0315),
    ])
    assert blocs[-1].titre == "Autres (organisme non rattaché)"
    assert (blocs[-1].salarial, blocs[-1].patronal) == (1.0, 2.0)
    assert round(sum(b.total for b in blocs), 2) == t.total == 34.5


def test_la_prevoyance_dit_sa_categorie_et_oublie_d_ou_vient_le_reglage():
    _, [bloc] = _blocs([
        _ligne("prevoyance_non_cadre", "Prévoyance X (bulletin)", 3000.0, sal=30.0, pat=30.0, taux_sal=0.01, taux_pat=0.01),
        _ligne("prevoyance_cadre", "Prévoyance X (import DSN)", 1000.0, pat=15.0, taux_pat=0.015),
        _ligne("prevoyance_cadre", "Prévoyance cadre TB", 100.0, pat=2.0, taux_pat=0.02),
    ])
    assert [l.libelle for l in bloc.lignes] == ["Prévoyance X, cadres", "Prévoyance cadre TB", "Prévoyance X, non-cadres"]


def test_les_lignes_gardent_le_meme_ordre_quel_que_soit_le_premier_bulletin():
    lignes = [
        _ligne("fnal", "FNAL", 1000.0, pat=1.0, taux_pat=0.001),
        _ligne("at_mp", "Accidents du travail", 1000.0, pat=31.5, taux_pat=0.0315),
        _ligne("vieillesse_plafonnee", "Vieillesse", 1000.0, sal=69.0, pat=85.5, taux_sal=0.069, taux_pat=0.0855),
    ]
    _, [a] = _blocs(lignes)
    _, [b] = _blocs(list(reversed(lignes)))
    assert [l.libelle for l in a.lignes] == [l.libelle for l in b.lignes] == ["Accidents du travail", "Vieillesse", "FNAL"]


def test_un_ecart_avec_les_bulletins_se_montre():
    from app.modules.exports.infrastructure.export_tableau_des_charges import _rangees

    bulletin = _bulletin([_ligne("at_mp", "Accidents du travail", 1000.0, pat=31.5, taux_pat=0.0315)])
    juste = construire_tableau([{**bulletin, "cotisations_salariales": 0.0, "cotisations_patronales": 31.5}])
    faux = construire_tableau([{**bulletin, "cotisations_salariales": 0.0, "cotisations_patronales": 40.0}])
    assert not any("Écart" in libelle for libelle, _, _ in _rangees(juste, "2026-10"))
    libelle, valeurs, _ = _rangees(faux, "2026-10")[-1]
    assert "Écart avec le total imprimé sur les bulletins" in libelle
    assert (valeurs[2], valeurs[6]) == (8.5, 8.5)


def test_effectif_dit_les_sexes_non_renseignes_et_les_presents():
    from app.modules.exports.domain.tableau_des_charges import Effectif
    from app.modules.exports.infrastructure.export_tableau_des_charges import _pied, _sexe

    t = construire_tableau([_bulletin([], sexe="F", employee_id="e1"), _bulletin([], sexe=None, employee_id="e2")])
    t.presents = Effectif(total=3, femmes=1, hommes=2)
    assert _pied(t) == [
        "Employés payés sur la période : 2 (Femmes : 1 Hommes : 0 Non renseigné : 1)",
        "Effectif présent sur la période : 3 (Femmes : 1 Hommes : 2)",
    ]
    # Le numéro de sécurité sociale fait foi ; sans lui, la fiche.
    assert _sexe({"nir": "2", "sexe": "M"}) == "F"
    assert _sexe({"nir": None, "sexe": "M"}) == "M"


def test_le_pdf_porte_les_colonnes_a_chaque_page_et_les_taux_a_quatre_decimales():
    import io
    from datetime import datetime

    from PyPDF2 import PdfReader

    from app.modules.exports.infrastructure.export_tableau_des_charges import tableau_des_charges_en_pdf

    t = construire_tableau(
        [_bulletin([_ligne("dialogue_social", "Dialogue social", 38802.01, pat=6.21, taux_pat=0.00016)])]
        + [_bulletin([], pas={"base": 1000.0, "taux": i / 10, "montant": float(i)}, employee_id=f"e{i}") for i in range(1, 80)]
    )
    contenu = tableau_des_charges_en_pdf(t, "2026-10", {"company_name": "SOCIÉTÉ <A>"}, datetime(2026, 11, 9, 13, 52))
    pages = [p.extract_text() for p in PdfReader(io.BytesIO(contenu)).pages]
    assert len(pages) == 2
    for page in pages:
        assert "TABLEAU DES CHARGES DE 10/26 - En Euros" in page
        assert "CHARGES SALARIALES" in page and "SOCIÉTÉ <A>" in page
    assert "0,0160" in pages[0]
    assert "TOTAUX GÉNÉRAUX" in pages[-1]
