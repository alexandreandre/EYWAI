"""Temps partiel au compteur de modulation reporté : le compteur paie des heures
complémentaires (10 % puis 25 %), pas des heures sup (Cartol, 27/12/2026).

CCN métallurgie, art. 101.5.2 et 117.2 (version consolidée au 20/02/2026).
"""

from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from app.modules.employees.domain.duree_datee import temps_partiel_au_fil_des_mois
from app.modules.modulation.application.payroll_hook import (
    apply_modulation_hour_account_to_calendar,
    bilan_du_compteur_reporte,
)
from app.modules.modulation.domain.compteur_reporte import alerte_fin_de_periode
from app.modules.modulation.domain.entities import ModulationSettings
from app.modules.modulation.domain.heures_complementaires import (
    mois_de_la_periode,
    partage_change,
    partager_les_heures_payees,
)

pytestmark = pytest.mark.unit

HOOK = "app.modules.modulation.application.payroll_hook"
CARTOL = ModulationSettings(
    hour_account_enabled=True,
    hs_routing_policy="account_all",
    account_credit_source="surplus_over_modulated",
    max_account_balance_hours=14.0,
    hs_franchise_hours_per_period=None,
)
FENETRE = (date(2026, 9, 21), date(2026, 10, 20))
#: 28 h × 52 / 12 ÷ 10.
DIXIEME_28 = 12.1333


def _semaines(**ecarts):
    return [{"lundi": k.replace("_", "-")[1:], "ecart": v, "h25": v, "h50": 0.0} for k, v in ecarts.items()]


def _detail(avant, heures, paye, *, passage=None, dixiemes=None, semaines=(), **plus):
    return {
        "solde_avant": avant,
        "heures_du_mois": heures,
        "paye_25": paye,
        "paye_50": 0.0,
        "semaines": list(semaines),
        "temps_partiel": {"passage": passage, "dixiemes": dixiemes or {"2026-10": DIXIEME_28}},
        **plus,
    }


# --- Le dixième, mois par mois -------------------------------------------------


def test_un_temps_plein_n_a_pas_d_heures_complementaires():
    assert temps_partiel_au_fil_des_mois({"duree_hebdomadaire": 35}, 2026, 10) is None
    assert temps_partiel_au_fil_des_mois({"duree_hebdomadaire": 39}, 2026, 10) is None
    assert temps_partiel_au_fil_des_mois({}, 2026, 10) is None


def test_le_dixieme_d_un_28_h_sur_douze_mois():
    lu = temps_partiel_au_fil_des_mois(
        {"duree_hebdomadaire": 28}, 2026, 10, entree=date(2023, 4, 14)
    )
    assert lu["passage"] is None
    assert len(lu["dixiemes"]) == 12 and set(lu["dixiemes"].values()) == {DIXIEME_28}
    assert min(lu["dixiemes"]) == "2025-11"


def test_une_entree_en_cours_de_mois_compte_ses_jours():
    lu = temps_partiel_au_fil_des_mois(
        {"duree_hebdomadaire": 28}, 2026, 11, entree=date(2026, 10, 17)
    )
    assert lu["dixiemes"] == {"2026-11": DIXIEME_28, "2026-10": round(DIXIEME_28 * 15 / 31, 4)}


def test_une_sortie_en_cours_de_mois_compte_ses_jours():
    lu = temps_partiel_au_fil_des_mois(
        {"duree_hebdomadaire": 28}, 2026, 11, entree=date(2026, 11, 1), sortie=date(2026, 11, 15)
    )
    assert lu["dixiemes"] == {"2026-11": round(DIXIEME_28 / 2, 4)}


def _passe_a_28_h(jour="2026-10-01"):
    return {
        "duree_hebdomadaire": 28,
        "is_temps_partiel": True,
        "classification_conventionnelle": {
            "durees_precedentes": [
                {"a_partir_du": jour, "duree_avant": 35, "temps_partiel_avant": False}
            ]
        },
    }


def test_le_passage_a_temps_partiel_ouvre_le_compte():
    lu = temps_partiel_au_fil_des_mois(_passe_a_28_h(), 2026, 11, entree=date(2015, 1, 1))
    assert lu == {
        "passage": "2026-10-01",
        "dixiemes": {"2026-11": DIXIEME_28, "2026-10": DIXIEME_28},
    }
    # Le mois d'avant, il était à temps plein.
    assert temps_partiel_au_fil_des_mois(_passe_a_28_h(), 2026, 9) is None


def test_un_changement_entre_deux_temps_partiels_n_est_pas_un_passage():
    fiche = _passe_a_28_h()
    fiche["classification_conventionnelle"]["durees_precedentes"][0]["duree_avant"] = 20
    lu = temps_partiel_au_fil_des_mois(fiche, 2026, 10)
    assert lu["passage"] is None
    assert (lu["dixiemes"]["2026-10"], lu["dixiemes"]["2026-09"]) == (DIXIEME_28, 8.6667)


def test_la_periode_de_modulation_s_arrete_a_son_debut():
    assert mois_de_la_periode(2026, 3, CARTOL) == {"2026-01", "2026-02", "2026-03"}
    assert len(mois_de_la_periode(2026, 12, CARTOL)) == 12


# --- Le partage des heures payées ------------------------------------------------


def test_dans_le_dixieme_tout_est_a_10():
    p = partager_les_heures_payees(_detail(12.11, 2.5, 0.61), (2026, 10), [])
    assert (p.heures_sup_25, p.complementaires_10, p.complementaires_25) == (0.0, 0.61, 0.0)
    assert (p.dixieme, p.deja_a_10, p.payees_sur_la_periode) == (12.13, 0.0, 0.61)


def test_au_dela_du_dixieme_25():
    p = partager_les_heures_payees(_detail(14.0, 15.0, 15.0), (2026, 10), [])
    assert (p.complementaires_10, p.complementaires_25) == (12.13, 2.87)


def test_le_dixieme_se_compte_sur_les_mois_deja_payes():
    dixiemes = {"2026-10": DIXIEME_28, "2026-11": DIXIEME_28}
    octobre = _detail(14.0, 15.0, 0.0, complementaires_10=12.13, complementaires_25=2.87)
    novembre = _detail(14.0, 20.0, 20.0, dixiemes=dixiemes)
    p = partager_les_heures_payees(novembre, (2026, 11), [((2026, 10), octobre)])
    assert (p.dixieme, p.deja_a_10, p.deja_payees) == (24.27, 12.13, 15.0)
    assert (p.complementaires_10, p.complementaires_25) == (12.14, 7.86)


def test_les_mois_sans_bulletin_ici_n_ouvrent_rien():
    """Payé ailleurs (Quadra jusqu'en septembre) : on ne sait pas quoi, le compte
    commence au premier bulletin tenu ici."""
    annee = {f"2026-{m:02d}": DIXIEME_28 for m in range(1, 11)}
    p = partager_les_heures_payees(_detail(14.0, 15.0, 15.0, dixiemes=annee), (2026, 10), [])
    assert (p.dixieme, p.complementaires_10) == (12.13, 12.13)


def test_une_nouvelle_periode_repart_de_zero():
    decembre = _detail(14.0, 0.0, 0.0, complementaires_10=30.0)
    janvier = _detail(0.0, 16.0, 2.0, dixiemes={"2027-01": DIXIEME_28})
    p = partager_les_heures_payees(janvier, (2027, 1), [((2026, 12), decembre)])
    assert (p.dixieme, p.deja_a_10, p.complementaires_10) == (12.13, 0.0, 2.0)


def test_les_semaines_a_temps_plein_restent_en_heures_sup():
    """Passé de 35 h à 28 h au 01/10 : 13,99 h au compteur et deux semaines
    commencées à temps plein. Rien n'est complémentaire en octobre."""
    octobre = _detail(
        13.99, 12.0, 11.99, passage="2026-10-01",
        semaines=_semaines(_2026_09_21=2.5, _2026_09_28=9.5, _2026_10_05=0.0),
    )
    p = partager_les_heures_payees(octobre, (2026, 10), [])
    assert (p.heures_sup_25, p.complementaires_10, p.complementaires_25) == (11.99, 0.0, 0.0)
    assert p.temps_plein_restant == 14.0

    # Novembre : 6 h à temps partiel. Elles sortent d'abord, en complémentaires.
    dixiemes = {"2026-10": DIXIEME_28, "2026-11": DIXIEME_28}
    novembre = _detail(
        14.0, 6.0, 6.0, passage="2026-10-01", dixiemes=dixiemes,
        semaines=_semaines(_2026_10_26=6.0),
    )
    p = partager_les_heures_payees(novembre, (2026, 11), [((2026, 10), octobre)])
    assert (p.heures_sup_25, p.complementaires_10) == (0.0, 6.0)
    assert p.temps_plein_restant == 14.0

    # Décembre, fin de période : 3 h de plus, tout sort, chaque heure à son nom.
    novembre = {**novembre, "paye_25": 0.0, "complementaires_10": 6.0, "complementaires_25": 0.0}
    decembre = _detail(
        14.0, 3.0, 17.0, passage="2026-10-01",
        dixiemes={**dixiemes, "2026-12": DIXIEME_28}, semaines=_semaines(_2026_11_23=3.0),
    )
    avant = [((2026, 11), novembre), ((2026, 10), octobre)]
    p = partager_les_heures_payees(decembre, (2026, 12), avant)
    assert (p.heures_sup_25, p.complementaires_10, p.temps_plein_restant) == (14.0, 3.0, 0.0)


def test_un_repos_pris_entame_les_heures_de_temps_plein_une_fois_les_autres_parties():
    octobre = _detail(10.0, 2.0, 0.0, passage="2026-10-01", semaines=_semaines(_2026_10_05=2.0))
    novembre = _detail(12.0, -5.0, 0.0, passage="2026-10-01", semaines=_semaines(_2026_10_26=-5.0))
    p = partager_les_heures_payees(novembre, (2026, 11), [((2026, 10), octobre)])
    assert p.temps_plein_restant == 7.0


def test_passage_sans_le_bulletin_de_son_mois_tout_est_complementaire():
    p = partager_les_heures_payees(
        _detail(14.0, 2.0, 2.0, passage="2026-05-01"), (2026, 10), []
    )
    assert (p.heures_sup_25, p.complementaires_10) == (0.0, 2.0)


def test_les_heures_a_50_gardent_leur_taux():
    p = partager_les_heures_payees(_detail(14.0, 5.0, 4.0, paye_50=1.0), (2026, 10), [])
    assert (p.heures_sup_50, p.heures_sup_25, p.complementaires_10) == (1.0, 0.0, 4.0)


@pytest.mark.parametrize("paye", [0.0, 0.01, 3.33, 11.99, 12.13, 12.14, 40.07])
def test_aucune_heure_ne_se_perd_dans_le_partage(paye):
    for passage in (None, "2026-10-01"):
        detail = _detail(
            9.37, paye + 4.63, paye, passage=passage,
            semaines=_semaines(_2026_09_21=1.11, _2026_10_05=paye + 3.52),
        )
        p = partager_les_heures_payees(detail, (2026, 10), [])
        total = p.heures_sup_25 + p.heures_sup_50 + p.complementaires_10 + p.complementaires_25
        assert round(total, 2) == paye
        assert min(p.heures_sup_25, p.complementaires_10, p.complementaires_25) >= 0


def test_un_mois_d_avant_refait_change_le_partage():
    dixiemes = {"2026-10": DIXIEME_28, "2026-11": DIXIEME_28}
    octobre = _detail(14.0, 0.0, 0.0, complementaires_10=0.0, complementaires_25=0.0)
    novembre = _detail(
        14.0, 24.0, 0.0, dixiemes=dixiemes, complementaires_10=24.0, complementaires_25=0.0
    )
    assert partage_change(novembre, (2026, 11), [((2026, 10), octobre)]) is False
    refait = {**octobre, "complementaires_10": 10.0}
    assert partage_change(novembre, (2026, 11), [((2026, 10), refait)]) is True
    # Saisies à la main, temps plein, bulletin d'avant : rien à comparer.
    saisies = {**novembre, "temps_partiel": {**novembre["temps_partiel"], "saisies": True}}
    assert partage_change(saisies, (2026, 11), [((2026, 10), refait)]) is False
    assert partage_change({"paye_25": 3.0}, (2026, 11), []) is False
    assert partage_change(None, (2026, 11), []) is False


# --- Le crochet de la paie -------------------------------------------------------


@pytest.fixture
def cartol():
    with (
        patch(f"{HOOK}.repo.get_modulation_settings", return_value=CARTOL),
        patch(f"{HOOK}.repo.get_hs_routing_override", return_value=None),
        patch(
            f"{HOOK}.repo.list_movements_for_employee",
            return_value=[
                {"movement_type": "adjustment", "hours": 12.11, "year": 2026, "month": 9,
                 "status": "validated", "source": "manual_rh"},
            ],
        ),
        patch(f"{HOOK}.repo.list_compteurs_des_bulletins", return_value=[]) as bulletins,
        patch(f"{HOOK}.repo.insert_movement", return_value={"id": "mvt-1"}),
        patch(f"{HOOK}.sync_account_balance_cache"),
        patch(f"{HOOK}.sync_employee_modulation_counter"),
    ):
        yield bulletins


BILAN = {
    "semaines": [],
    "heures_25": 2.5,
    "heures_50": 0.0,
    "temps_partiel": {"passage": None, "dixiemes": {"2025-12": 12.0, "2026-10": DIXIEME_28}},
}


def _crochet(bilan=BILAN, mois=10, **plus):
    return apply_modulation_hour_account_to_calendar(
        "cartol", "m-en", 2026, mois, [], bornes_variables=FENETRE, bilan_des_semaines=bilan, **plus
    )[2]


def test_le_crochet_paie_des_heures_complementaires(cartol):
    resultat = _crochet()
    assert resultat.declaration_restante == (0.0, 0.0)
    assert resultat.complementaires == {"hc1": 0.61, "hc2": 0.0, "dixieme": 12.13, "payees": 0.61}
    detail = resultat.compteur_reporte
    assert (detail["paye_25"], detail["complementaires_10"], detail["solde_apres"]) == (0.0, 0.61, 14.0)
    # Décembre 2025 est d'une autre période.
    assert detail["temps_partiel"]["dixiemes"] == {"2026-10": DIXIEME_28}
    assert resultat.hs_paid == 0.61


def test_le_crochet_d_un_temps_plein_ne_lit_ni_ne_garde_rien_de_plus(cartol):
    bilan = {k: v for k, v in BILAN.items() if k != "temps_partiel"}
    resultat = _crochet(bilan)
    assert resultat.declaration_restante == (0.61, 0.0)
    assert resultat.complementaires is None
    assert "temps_partiel" not in resultat.compteur_reporte
    assert "complementaires_10" not in resultat.compteur_reporte
    assert not cartol.called


def test_des_complementaires_saisies_a_la_main_debitent_le_compteur(cartol):
    resultat = _crochet(complementaires_declarees=(3.0, 1.0))
    detail = resultat.compteur_reporte
    assert (detail["complementaires_10"], detail["complementaires_25"]) == (3.0, 1.0)
    # 12,11 + 2,5 − 4 : le compteur garde le reste.
    assert detail["solde_apres"] == 10.61
    assert resultat.declaration_restante == (0.0, 0.0)
    assert detail["temps_partiel"]["saisies"] is True


def test_des_heures_sup_saisies_restent_des_heures_sup(cartol):
    resultat = _crochet(heures_declarees=(2.0, 0.0))
    assert resultat.declaration_restante == (2.0, 0.0)
    assert (resultat.complementaires["hc1"], resultat.complementaires["hc2"]) == (0.0, 0.0)
    assert resultat.compteur_reporte["solde_apres"] == 12.61


def test_zero_heure_saisie_ne_paie_rien(cartol):
    resultat = _crochet(complementaires_declarees=(0.0, 0.0))
    assert resultat.compteur_reporte["solde_apres"] == 14.61
    assert resultat.hs_paid == 0.0


def test_decembre_paie_tout_en_complementaires_et_l_alerte_le_dit(cartol):
    resultat = _crochet({**BILAN, "temps_partiel": {"passage": None, "dixiemes": {"2026-12": DIXIEME_28}}}, 12)
    detail = resultat.compteur_reporte
    assert (detail["complementaires_10"], detail["complementaires_25"]) == (12.13, 2.48)
    assert detail["solde_apres"] == 0.0
    message = alerte_fin_de_periode(detail)["message"]
    assert "14,61 h payées en heures complémentaires" in message
    assert "heures sup" not in message


def test_le_bilan_porte_le_temps_partiel():
    lu = {"passage": None, "dixiemes": {"2026-10": DIXIEME_28}}
    with patch(f"{HOOK}.reglages_du_salarie", return_value=CARTOL):
        avec = bilan_du_compteur_reporte("cartol", "x", [], [], FENETRE, 28.0, temps_partiel=lu)
        sans = bilan_du_compteur_reporte("cartol", "x", [], [], FENETRE, 35.0, temps_partiel=None)
    assert avec["temps_partiel"] == lu
    assert "temps_partiel" not in sans
