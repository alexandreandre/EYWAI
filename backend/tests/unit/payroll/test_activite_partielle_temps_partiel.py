"""Activité partielle : temps partiel et bornes du mois, aux deux générateurs (07/12/2026).

R5122-18 (Légifrance, version en vigueur depuis le 01/01/2023, lue le 06/12/2026) :
- 6e alinéa : « L'indemnité nette versée par l'employeur ne peut excéder la rémunération
  nette horaire habituelle du salarié » ;
- 7e alinéa : pour un salarié à temps partiel (L3123-1), le taux horaire de l'indemnité
  ne peut être inférieur au taux horaire du SMIC ;
- 8e alinéa : payé sous le SMIC, il touche son taux horaire.

Cas réel (LEWIS, octobre 2026, M.Ma., 12 h par semaine à 13,00 €/h) : Martine payait le
plancher du temps plein, 9,74 €/h. Le SMIC horaire (12,31 €) dépasse son net horaire
habituel : l'indemnité s'arrête à ce net, environ 10,2 €/h.

Le plancher et le plafond suivent le mois du bulletin (9,90 € et 33,78 € en décembre).
"""

from __future__ import annotations

import pytest

from app.modules.activite_partielle.domain.calcul import CLE_CALCUL_INDEMNITE
from app.modules.payroll.engine.activite_partielle import indemnite_au_net_horaire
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
    # Bulletin de M.Ma. d'octobre (brouillon du 05/12) : 519,60 € brut, 112,44 € retenus.
    indemnite_au_net_horaire(ligne, TEMPS_PARTIEL, None, salaire_brut=519.6, total_salarial=112.44)
    net_horaire = round(13.0 * (1 - 112.44 / 519.6), 4)
    assert net_horaire == 10.1868
    montant = round(14 * net_horaire, 2)
    assert ligne == {"montant": montant, "quantite": 14.0, "taux": round(montant / 14, 4)}


def test_sous_le_net_horaire_rien_ne_change():
    ligne = {"montant": round(14 * 9.0, 2)}
    indemnite_au_net_horaire(ligne, TEMPS_PARTIEL, None, salaire_brut=519.6, total_salarial=112.44)
    assert ligne == {"montant": 126.0}


def test_temps_plein_et_saisie_a_la_main_ne_bougent_pas():
    plein = {k: v for k, v in TEMPS_PARTIEL.items() if k != "smic_temps_partiel"}
    ligne = {"montant": AU_SMIC}
    indemnite_au_net_horaire(ligne, plein, None, salaire_brut=519.6, total_salarial=112.44)
    assert ligne == {"montant": AU_SMIC}
    indemnite_au_net_horaire(ligne, None, None, salaire_brut=519.6, total_salarial=112.44)
    assert ligne == {"montant": AU_SMIC}
    indemnite_au_net_horaire(ligne, TEMPS_PARTIEL, None, salaire_brut=0.0, total_salarial=0.0)
    assert ligne == {"montant": AU_SMIC}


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


#: Deux jours chômés en octobre et en décembre 2026 (lundi 5 et mardi 6 octobre ; lundi
#: 7 et mardi 8 décembre).
AP_OCTOBRE = {5: "activite_partielle", 6: "activite_partielle"}
AP_DECEMBRE = {7: "activite_partielle", 8: "activite_partielle"}
#: Petit salaire : 60 % du taux horaire tombe sous le plancher (heures : 2 000 € à 35 h,
#: 13,19 €/h ; forfait : 2 000 € pour 218 jours, 12,99 €/h).
PETIT_SALAIRE = {"salaire_de_base": {"valeur": 2000.0}}


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_le_plancher_suit_le_mois_du_bulletin(banc, profil):  # noqa: F811
    octobre = banc.generer(profil, jours=AP_OCTOBRE, fiche_en_plus=PETIT_SALAIRE)
    assert _indemnite_horaire(octobre) == 9.74
    decembre = banc.generer(profil, jours=AP_DECEMBRE, fiche_en_plus=PETIT_SALAIRE, mois=12)
    assert _indemnite_horaire(decembre) == 9.90


def test_le_temps_partiel_touche_au_moins_son_net_horaire(banc):  # noqa: F811
    # 24 h par semaine à 13,00 €/h (1 352 € par mois) : 60 % = 7,80 € ; plancher du temps
    # plein 9,74 € ; SMIC horaire 12,31 €, borné par le net horaire habituel.
    donnees = banc.generer(
        "temps_partiel", jours=AP_OCTOBRE, fiche_en_plus={"salaire_de_base": {"valeur": 1352.0}}
    )
    horaire = _indemnite_horaire(donnees)
    assert 9.74 < horaire < 12.31
    # Le net horaire habituel : 13,00 € diminués du taux des retenues du salaire du mois.
    retenues = sum(
        float(l.get("montant_salarial") or 0.0)
        for rubrique in donnees["cotisations_officielles"]
        for l in rubrique.get("lignes") or []
        if not l.get("is_csg_activite_partielle")
    )
    assert horaire == pytest.approx(13.0 * (1 - retenues / float(donnees["salaire_brut"])), abs=0.005)
