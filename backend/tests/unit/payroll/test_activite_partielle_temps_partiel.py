"""Activité partielle : temps partiel et bornes du mois, aux deux générateurs (07/12/2026).

R5122-18 (Légifrance, version en vigueur depuis le 01/01/2023, lue le 06/12/2026) :
- 2e alinéa : rémunération prise en compte au plus 4,5 SMIC horaires (plafond de
  l'indemnité : 60 % de 4,5 SMIC) ;
- 6e alinéa : « L'indemnité nette versée par l'employeur ne peut excéder la rémunération
  nette horaire habituelle du salarié » ;
- 7e alinéa : pour un salarié à temps partiel (L3123-1), le taux horaire de l'indemnité
  ne peut être inférieur au taux horaire du SMIC ;
- 8e alinéa : payé sous le SMIC, il touche son taux horaire.

Cas réel (LEWIS, octobre 2026, M.Ma., 12 h par semaine à 13,00 €/h) : Martine payait le
plancher du temps plein, 9,74 €/h. Le SMIC horaire (12,31 €) dépasse son net horaire
habituel : l'indemnité s'arrête à ce net, environ 10,2 €/h.

Relecture du 07/12 (A1, A2) : le net horaire habituel est celui d'un mois NORMAL, sans
chômage (salaire du contrat, retenues de ce salarié, mutuelle fixe comprise), divisé par
les heures du contrat. Le prendre sur le mois chômé laissait un mois tout chômé sans
borne (brut nul) et faisait monter le taux de retenue avec la mutuelle fixe.

Relecture du 07/12 (A3) : le SMIC du temps partiel et le plafond se lisent dans le SMIC
des barèmes du mois ; le plancher (SMIC net publié) reste dans la table, et le bulletin
dit quand le SMIC des barèmes n'est pas celui de la table.
"""

from __future__ import annotations

import pytest

from app.modules.activite_partielle.domain.calcul import CLE_CALCUL_INDEMNITE
from app.modules.payroll.engine.activite_partielle import (
    alerte_smic_de_l_activite_partielle,
    indemnite_au_net_horaire,
    indemnite_avec_la_prime,
)
from tests.unit.payroll.profils_salaries import DEUX_GENERATEURS, banc  # noqa: F401
from tests.unit.payroll.test_activite_partielle_deux_moteurs import (
    MOTEURS,
    RETENUE,
    _bulletin,
    _hors_ligne,  # noqa: F401  (fixture : aucun appel réseau)
)

pytestmark = pytest.mark.unit

TEMPS_PARTIEL = {
    "heures": 14.0,
    "taux_horaire": 13.0,
    "salaire_mensuel": 675.48,
    "taux_indemnite": 60.0,
    "plancher": 9.74,
    "plafond": 33.24,
    "smic_temps_partiel": 12.31,
}
#: 14 h au SMIC horaire d'octobre, calcul de l'écran (avant le bulletin).
AU_SMIC = round(14 * 12.31, 2)


# --- Domaine ---------------------------------------------------------------


def test_le_temps_partiel_s_arrete_au_net_horaire_habituel():
    ligne = {"montant": AU_SMIC}
    indemnite_au_net_horaire(ligne, TEMPS_PARTIEL, net_horaire=10.1868)
    montant = round(14 * 10.1868, 2)
    assert ligne == {"montant": montant, "quantite": 14.0, "taux": round(montant / 14, 4)}


def test_sous_le_net_horaire_rien_ne_change():
    ligne = {"montant": round(14 * 9.0, 2)}
    indemnite_au_net_horaire(ligne, TEMPS_PARTIEL, net_horaire=10.1868)
    assert ligne == {"montant": 126.0}


def test_sans_net_horaire_rien_ne_change():
    ligne = {"montant": AU_SMIC}
    indemnite_au_net_horaire(ligne, TEMPS_PARTIEL, net_horaire=None)
    assert ligne == {"montant": AU_SMIC}
    indemnite_au_net_horaire(ligne, None, net_horaire=10.0)
    assert ligne == {"montant": AU_SMIC}


def test_le_smic_des_baremes_fait_le_smic_du_temps_partiel_et_le_plafond():
    # SMIC des barèmes à 12,80 € (une hausse que la table ne connaît pas) : le temps
    # partiel a droit à 12,80 €, le plafond vaut 2,7 × 12,80 = 34,56 €.
    ligne = {"montant": AU_SMIC}
    indemnite_avec_la_prime(ligne, dict(TEMPS_PARTIEL), None, smic_horaire=12.80)
    assert ligne["montant"] == round(14 * 12.80, 2)
    gros = {**TEMPS_PARTIEL, "taux_horaire": 80.0, "salaire_mensuel": 80.0 * 52, "smic_temps_partiel": None}
    ligne = {"montant": round(14 * 33.24, 2)}
    indemnite_avec_la_prime(ligne, gros, None, smic_horaire=12.80)
    assert ligne["montant"] == round(14 * 34.56, 2)
    # Un plafond posé à la main au-dessus du légal le garde.
    ligne = {"montant": round(14 * 40.0, 2)}
    indemnite_avec_la_prime(ligne, {**gros, "plafond": 40.0, "plafond_a_la_main": 40.0}, None, smic_horaire=12.80)
    assert ligne["montant"] == round(14 * 40.0, 2)


def test_alerte_quand_le_smic_des_baremes_n_est_pas_celui_de_la_table():
    calculs = [({"montant": 1.0}, dict(TEMPS_PARTIEL))]
    assert alerte_smic_de_l_activite_partielle(calculs, 12.31, 2026, 10) is None
    # Relecture du 07/12 : la synchro a manqué le SMIC du 01/12. C'est le SMIC des
    # barèmes qui paraît périmé ; le bulletin dit ce qui a été calculé avec lui,
    # et quoi faire.
    alerte = alerte_smic_de_l_activite_partielle(calculs, 12.31, 2026, 12)
    assert alerte["code"] == "activite_partielle_plancher_a_mettre_a_jour"
    assert alerte["message"] == (
        "Le SMIC des barèmes du mois (12,31 €) paraît périmé (12,51 € attendu) : le plafond "
        "de l'activité partielle (2,7 SMIC) et le plancher du temps partiel (le SMIC horaire) "
        "ont été calculés avec lui. Mettez à jour le SMIC dans les barèmes, puis régénérez "
        "le bulletin."
    )
    # Une hausse que la table ne connaît pas : les barèmes ne sont pas en cause.
    plus_haut = alerte_smic_de_l_activite_partielle(calculs, 12.80, 2027, 1)
    assert plus_haut["code"] == "activite_partielle_plancher_a_mettre_a_jour"
    assert "paraît périmé (" not in plus_haut["message"]
    assert "12,80 €" in plus_haut["message"] and "12,51 €" in plus_haut["message"]
    assert "table" in plus_haut["message"] and "régénérez le bulletin" in plus_haut["message"]
    # Avant 2025, la table ne sait pas.
    avant = alerte_smic_de_l_activite_partielle(calculs, 11.65, 2024, 6)
    assert avant["code"] == "activite_partielle_plancher_a_mettre_a_jour"
    assert "aucun SMIC" in avant["message"]
    # SMIC absent des barèmes : rien n'a été calculé avec lui.
    absent = alerte_smic_de_l_activite_partielle(calculs, None, 2026, 12)
    assert absent["message"].startswith("SMIC absent des barèmes du mois")
    assert "Plancher d'activité partielle à mettre à jour" not in absent["message"]
    # Indemnité saisie à la main (sans calcul) : rien à dire.
    assert alerte_smic_de_l_activite_partielle([({"montant": 1.0}, None)], 12.80, 2027, 1) is None


# --- Les deux moteurs, hors ligne ------------------------------------------


@pytest.mark.parametrize("moteur", sorted(MOTEURS))
def test_les_deux_moteurs_bornent_le_temps_partiel_au_net(tmp_path, moteur):
    indemnite = {
        "prime_id": "Indemnité_activité_partielle",
        "libelle": "Indemnité activité partielle",
        "montant": AU_SMIC,
        "quantity": 14.0,
        "soumise_a_cotisations": False,
        "soumise_a_impot": True,
        CLE_CALCUL_INDEMNITE: dict(TEMPS_PARTIEL),
    }
    b = _bulletin(tmp_path, moteur, [RETENUE, indemnite])
    (ligne,) = b["revenus_hors_brut_imposables"]
    horaire = ligne["montant"] / 14
    assert 9.74 < horaire < 12.31
    assert ligne["taux"] == pytest.approx(horaire, abs=0.001)


# --- Vrai chemin du bulletin (aiguillage, calendrier, générateur) -------------


def _indemnite_horaire(donnees: dict) -> float:
    (ligne,) = [
        l for l in donnees.get("revenus_hors_brut_imposables") or [] if "partielle" in str(l.get("libelle"))
    ]
    return round(ligne["montant"] / ligne["quantite"], 4)


def _codes(donnees: dict) -> list[str]:
    return [str(a.get("code")) for a in donnees.get("alertes_baremes") or [] if isinstance(a, dict)]


#: Deux jours chômés en octobre et en décembre 2026 (lundi 5 et mardi 6 octobre ; lundi
#: 7 et mardi 8 décembre).
AP_OCTOBRE = {5: "activite_partielle", 6: "activite_partielle"}
AP_DECEMBRE = {7: "activite_partielle", 8: "activite_partielle"}
#: Petit salaire : 60 % du taux horaire tombe sous le plancher (heures : 2 000 € à 35 h,
#: 13,19 €/h ; forfait : 2 000 € pour 218 jours, 12,99 €/h).
PETIT_SALAIRE = {"salaire_de_base": {"valeur": 2000.0}}
PLAFOND_ALERTE = "activite_partielle_plancher_a_mettre_a_jour"


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_le_plancher_suit_le_mois_du_bulletin(banc, profil):  # noqa: F811
    octobre = banc.generer(profil, jours=AP_OCTOBRE, fiche_en_plus=PETIT_SALAIRE)
    assert _indemnite_horaire(octobre) == 9.74
    assert PLAFOND_ALERTE not in _codes(octobre)
    decembre = banc.generer(profil, jours=AP_DECEMBRE, fiche_en_plus=PETIT_SALAIRE, mois=12)
    assert _indemnite_horaire(decembre) == 9.90
    # Les barèmes figés des tests portent 12,31 € en décembre, la table 12,51 € : le
    # bulletin le dit.
    assert PLAFOND_ALERTE in _codes(decembre)


#: 24 h par semaine à 13,00 €/h (1 352 € par mois, 104 h), avec une mutuelle fixe.
TEMPS_PARTIEL_13 = {
    "salaire_de_base": {"valeur": 1352.0},
    "specificites_paie": {
        "prelevement_a_la_source": {"taux": 0.0, "is_personnalise": True},
        "mutuelle": {"adhesion": True, "libelle": "Mutuelle fictive", "montant_salarial": 30.0,
                     "montant_patronal": 40.0},
    },
}
HEURES_DU_CONTRAT = 104.0
#: Les jours ouvrés d'octobre 2026, et ceux de la première quinzaine.
OUVRES = [j for j in range(1, 32) if __import__("datetime").date(2026, 10, j).weekday() < 5]
QUINZAINE = [j for j in OUVRES if j <= 15]


def _net_normal(banc) -> float:  # noqa: F811
    normal = banc.generer("temps_partiel", fiche_en_plus=TEMPS_PARTIEL_13)
    return float(normal["net_a_payer"])


def test_le_temps_partiel_s_arrete_au_net_horaire_d_un_mois_normal(banc):  # noqa: F811
    # 60 % = 7,80 € ; plancher du temps plein 9,74 € ; SMIC horaire 12,31 €, borné par le
    # net horaire d'un mois sans chômage : net du mois normal ÷ 104 h.
    net_normal = _net_normal(banc)
    donnees = banc.generer(
        "temps_partiel", jours={j: "activite_partielle" for j in QUINZAINE}, fiche_en_plus=TEMPS_PARTIEL_13
    )
    horaire = _indemnite_horaire(donnees)
    assert 9.74 < horaire < 12.31
    assert horaire == pytest.approx(net_normal / HEURES_DU_CONTRAT, abs=0.0005)


def test_mutuelle_fixe_meme_borne_chome_a_moitie_ou_en_entier(banc):  # noqa: F811
    moitie = banc.generer(
        "temps_partiel", jours={j: "activite_partielle" for j in QUINZAINE}, fiche_en_plus=TEMPS_PARTIEL_13
    )
    entier = banc.generer(
        "temps_partiel", jours={j: "activite_partielle" for j in OUVRES}, fiche_en_plus=TEMPS_PARTIEL_13
    )
    assert _indemnite_horaire(moitie) == _indemnite_horaire(entier)


def test_temps_partiel_tout_le_mois_chome_ne_touche_pas_plus_qu_en_travaillant(banc):  # noqa: F811
    net_normal = _net_normal(banc)
    entier = banc.generer(
        "temps_partiel", jours={j: "activite_partielle" for j in OUVRES}, fiche_en_plus=TEMPS_PARTIEL_13
    )
    assert float(entier["net_a_payer"]) <= net_normal
