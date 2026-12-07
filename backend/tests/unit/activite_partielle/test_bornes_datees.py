"""Activité partielle : plancher, plafond et SMIC du mois du bulletin (07/12/2026).

Jusqu'au 06/12, le plancher (9,74 €) et le plafond (33,24 €) étaient fixes : justes de
juin à novembre 2026, faux avant (9,52 € et 32,45 €) et en décembre (9,90 € et 33,78 €).

Sources ouvertes le 06/12/2026 :
- service-public F13898 : 9,40 € et 32,08 € (copie du 28/11/2025), 9,52 € et 32,45 €
  (copie du 06/03/2026), 9,90 € et 33,78 € (vérifiée le 01/12/2026) ;
- service-public F2300, SMIC brut et net de l'heure : 11,88 € et 9,40 € (vérifiée le
  13/06/2025), 12,02 € et 9,52 € (01/01/2026), 12,31 € et 9,74 € (01/06/2026), 12,51 € et
  9,90 € (01/12/2026). Le plancher publié est le SMIC horaire net ;
- R5122-18, 2e alinéa : rémunération prise en compte au plus 4,5 SMIC, soit un plafond de
  60 % × 4,5 = 2,7 SMIC horaires ; 7e et 8e alinéas : temps partiel au SMIC horaire, ou à
  son taux horaire s'il est plus bas.
"""

from __future__ import annotations

import pytest

from app.modules.activite_partielle.domain.calcul import (
    bornes_du_mois,
    bornes_legales,
    calculer,
    indemnite_par_heure,
    plafond_au_smic,
    smic_de_la_table,
    smic_horaire_du_mois,
)

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("annee", "mois", "plancher", "plafond", "smic"),
    [
        (2025, 12, 9.40, 32.08, 11.88),
        (2026, 1, 9.52, 32.45, 12.02),
        (2026, 5, 9.52, 32.45, 12.02),
        (2026, 6, 9.74, 33.24, 12.31),
        (2026, 10, 9.74, 33.24, 12.31),
        (2026, 11, 9.74, 33.24, 12.31),
        (2026, 12, 9.90, 33.78, 12.51),
    ],
)
def test_plancher_plafond_et_smic_du_mois(annee, mois, plancher, plafond, smic):
    assert bornes_legales(annee, mois) == (plancher, plafond)
    assert smic_horaire_du_mois(annee, mois) == smic
    assert smic_de_la_table(annee, mois) == smic
    # R5122-18 : le plafond vaut 60 % de 4,5 SMIC horaires.
    assert plafond == plafond_au_smic(smic) == round(2.7 * smic + 1e-9, 2)


def test_hors_de_la_table_le_smic_n_est_pas_connu():
    # Le premier palier ne vaut que pour 2025 : avant, la table ne sait pas (le
    # bulletin le dit, `alerte_smic_de_l_activite_partielle`).
    assert smic_de_la_table(2024, 12) is None
    assert smic_de_la_table(2025, 1) == 11.88
    # Après le dernier palier, la table rend encore le sien : c'est le SMIC des
    # barèmes du mois qui fait foi au bulletin, et l'écart s'y signale.
    assert smic_de_la_table(2027, 3) == 12.51


def test_le_reglage_par_defaut_suit_le_mois():
    # Valeurs légales enregistrées (celles que l'écran pré-remplit) : le mois décide.
    reglage = {"plancher_horaire": 9.74, "plafond_horaire": 33.24}
    assert bornes_du_mois(reglage, 2026, 12) == (9.90, 33.78)
    assert bornes_du_mois(reglage, 2026, 5) == (9.52, 32.45)
    assert bornes_du_mois(reglage, 2026, 10) == (9.74, 33.24)
    assert bornes_du_mois({}, 2026, 12) == (9.90, 33.78)
    assert bornes_du_mois({"plancher_horaire": None, "plafond_horaire": None}, 2026, 12) == (9.90, 33.78)


def test_un_reglage_pose_a_la_main_garde_la_priorite():
    reglage = {"plancher_horaire": 10.50, "plafond_horaire": 40.0}
    assert bornes_du_mois(reglage, 2026, 12) == (10.50, 40.0)
    # Chaque borne pour elle-même.
    assert bornes_du_mois({"plancher_horaire": 9.74, "plafond_horaire": 40.0}, 2026, 12) == (9.90, 40.0)


def test_un_reglage_pose_a_la_main_ne_descend_jamais_sous_le_minimum_legal():
    # A4 : un plancher ou un plafond posé à la main sous la valeur légale du mois
    # ne la fait pas baisser.
    assert bornes_du_mois({"plancher_horaire": 9.60, "plafond_horaire": 30.0}, 2026, 12) == (9.90, 33.78)
    assert bornes_du_mois({"plancher_horaire": 9.60, "plafond_horaire": 30.0}, 2026, 10) == (9.74, 33.24)


def test_decembre_un_petit_salaire_touche_9_90():
    c = calculer(14, 12.51, plancher=9.90, plafond=33.78)
    assert c.indemnite_horaire == 9.90
    assert "9,90" in c.regle


# --- Temps partiel (R5122-18, 7e et 8e alinéas) ---


def test_temps_partiel_au_smic_horaire_du_mois():
    # 13,00 €/h (12 h par semaine) : 60 % = 7,80 € ; le temps partiel a droit au SMIC horaire.
    horaire, regle = indemnite_par_heure(
        13.0, taux_indemnite=60, plancher=9.74, plafond=33.24, smic_temps_partiel=12.31
    )
    assert horaire == 12.31
    assert "SMIC" in regle and "temps partiel" in regle


def test_temps_partiel_paye_sous_le_smic_touche_son_taux_horaire():
    horaire, _ = indemnite_par_heure(
        11.0, taux_indemnite=60, plancher=9.74, plafond=33.24, smic_temps_partiel=12.31
    )
    assert horaire == 11.0


def test_temps_partiel_bien_paye_reste_a_60_pour_cent():
    horaire, _ = indemnite_par_heure(
        25.0, taux_indemnite=60, plancher=9.74, plafond=33.24, smic_temps_partiel=12.31
    )
    assert horaire == 15.0


def test_temps_plein_inchange():
    assert indemnite_par_heure(13.0, taux_indemnite=60, plancher=9.74, plafond=33.24)[0] == 9.74
    assert calculer(10, 13.0, smic_temps_partiel=None).indemnite_horaire == 9.74
    assert calculer(10, 13.0, smic_temps_partiel=12.31).indemnite_horaire == 12.31
