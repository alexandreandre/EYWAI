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


def _regimes(passage):
    """Passé à temps partiel ce jour-là, ou à temps partiel depuis toujours."""
    return {passage: "partiel"} if passage else {}


def _detail(avant, heures, paye, *, passage=None, dixiemes=None, semaines=(), regimes=None, **plus):
    return {
        "solde_avant": avant,
        "heures_du_mois": heures,
        "paye_25": paye,
        "paye_50": 0.0,
        "semaines": list(semaines),
        "temps_partiel": {
            "regimes": _regimes(passage) if regimes is None else regimes,
            "dixiemes": dixiemes or {"2026-10": DIXIEME_28},
        },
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
    assert lu["regimes"] == {}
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
        "regimes": {"2026-10-01": "partiel"},
        "dixiemes": {"2026-11": DIXIEME_28, "2026-10": DIXIEME_28},
        "dernier_dixieme": DIXIEME_28,
        "en_cours": "partiel",
        "entree": "2015-01",
    }
    # Le mois d'avant, il était à temps plein.
    assert temps_partiel_au_fil_des_mois(_passe_a_28_h(), 2026, 9) is None


def test_un_changement_entre_deux_temps_partiels_n_est_pas_un_passage():
    fiche = _passe_a_28_h()
    fiche["classification_conventionnelle"]["durees_precedentes"][0]["duree_avant"] = 20
    lu = temps_partiel_au_fil_des_mois(fiche, 2026, 10)
    assert lu["regimes"] == {}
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
    # Un des bulletins lus au calcul n'est pas dans la liste : on ne sait pas.
    lu = {**novembre, "temps_partiel": {**novembre["temps_partiel"], "mois_lus": ["2026-09", "2026-10"]}}
    assert partage_change(lu, (2026, 11), [((2026, 10), refait)]) is False
    assert partage_change(lu, (2026, 11), [((2026, 9), octobre), ((2026, 10), refait)]) is True
    # Heures sup saisies à la main, temps plein, bulletin d'avant : rien à comparer.
    saisies = {**novembre, "temps_partiel": {**novembre["temps_partiel"], "saisies": "toutes"}}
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
    "temps_partiel": {"regimes": {}, "dixiemes": {"2025-12": 12.0, "2026-10": DIXIEME_28}},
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
    assert detail["temps_partiel"]["saisies"] == "complementaires"


def test_des_heures_sup_saisies_restent_des_heures_sup(cartol):
    resultat = _crochet(heures_declarees=(2.0, 0.0))
    assert resultat.declaration_restante == (2.0, 0.0)
    assert (resultat.complementaires["hc1"], resultat.complementaires["hc2"]) == (0.0, 0.0)
    assert resultat.compteur_reporte["solde_apres"] == 12.61
    assert resultat.compteur_reporte["temps_partiel"]["saisies"] == "toutes"


def test_zero_heure_saisie_ne_paie_rien(cartol):
    resultat = _crochet(complementaires_declarees=(0.0, 0.0))
    assert resultat.compteur_reporte["solde_apres"] == 14.61
    assert resultat.hs_paid == 0.0


def test_decembre_paie_tout_en_complementaires_et_l_alerte_le_dit(cartol):
    resultat = _crochet({**BILAN, "temps_partiel": {"regimes": {}, "dixiemes": {"2026-12": DIXIEME_28}}}, 12)
    detail = resultat.compteur_reporte
    assert (detail["complementaires_10"], detail["complementaires_25"]) == (12.13, 2.48)
    assert detail["solde_apres"] == 0.0
    message = alerte_fin_de_periode(detail)["message"]
    assert "14,61 h payées en heures complémentaires" in message
    assert "heures sup" not in message


def test_le_bilan_porte_le_temps_partiel():
    lu = {"regimes": {}, "dixiemes": {"2026-10": DIXIEME_28}}
    with patch(f"{HOOK}.reglages_du_salarie", return_value=CARTOL):
        avec = bilan_du_compteur_reporte("cartol", "x", [], [], FENETRE, 28.0, temps_partiel=lu)
        sans = bilan_du_compteur_reporte("cartol", "x", [], [], FENETRE, 35.0, temps_partiel=None)
    assert avec["temps_partiel"] == lu
    assert "temps_partiel" not in sans


# --- Plusieurs mois de suite (relecture du 27/12/2026) ------------------------------


def _jouer(fiche, solde, mois, regle_propre=None, mouvement=None, sortie=None, entree=None):
    """`mois` : {(année, mois): (écarts des semaines, saisies)} ; les détails du
    compteur, chaque mois lisant ceux d'avant comme en vraie paie. `mouvement` :
    ((année, mois), heures) posées par la RH ; `sortie` : dernier jour du contrat ;
    `entree` : {(année, mois): (entrée, sortie)} du contrat de chaque mois."""
    mouvements = [
        {"movement_type": "adjustment", "hours": solde, "year": 2026, "month": 9,
         "status": "validated", "source": "manual_rh"}
    ]
    if mouvement is not None:
        (annee_rh, mois_rh), heures = mouvement
        mouvements.append(
            {"movement_type": "adjustment", "hours": heures, "year": annee_rh, "month": mois_rh,
             "status": "validated", "source": "manual_rh"}
        )
    details = {}
    for (annee, numero), (ecarts, saisies) in mois.items():
        semaines = _semaines(**ecarts)
        total = round(sum(s["ecart"] for s in semaines), 2)
        bilan = {"semaines": semaines, "heures_25": total, "heures_50": 0.0}
        debut = None
        if entree is not None:
            debut, sortie = entree[(annee, numero)]
        partiel = temps_partiel_au_fil_des_mois(fiche, annee, numero, entree=debut, sortie=sortie)
        if partiel is not None:
            bilan["temps_partiel"] = partiel
        if sortie is not None and (sortie.year, sortie.month) == (annee, numero):
            bilan["sortie"] = sortie.isoformat()
        with (
            patch(f"{HOOK}.repo.get_modulation_settings", return_value=CARTOL),
            patch(f"{HOOK}.repo.get_hs_routing_override", return_value=regle_propre),
            patch(f"{HOOK}.repo.list_movements_for_employee", return_value=list(mouvements)),
            patch(f"{HOOK}.repo.list_compteurs_des_bulletins", return_value=list(details.items())),
            patch(f"{HOOK}.repo.insert_movement", return_value={"id": "m"}),
            patch(f"{HOOK}.sync_account_balance_cache"),
            patch(f"{HOOK}.sync_employee_modulation_counter"),
        ):
            resultat = apply_modulation_hour_account_to_calendar(
                "cartol", "e", annee, numero, [], bornes_variables=FENETRE,
                bilan_des_semaines=bilan, **saisies,
            )[2]
        details[(annee, numero)] = resultat.compteur_reporte
        if resultat.repos_credite:
            mouvements.append(
                {"movement_type": "adjustment", "hours": resultat.repos_credite, "year": annee,
                 "month": numero, "status": "validated", "source": "payroll_auto"}
            )
    for cle, detail in details.items():
        assert partage_change(detail, cle, list(details.items())) is False
    return details


def _payees(detail):
    return (
        detail["paye_25"], detail.get("complementaires_10", 0.0), detail.get("complementaires_25", 0.0)
    )


OCT, NOV, DEC = (2026, 10), (2026, 11), (2026, 12)


def _au_28_h_en_decembre(**saisies):
    """35 h -> 28 h au 01/10, 10 h faites à temps plein, puis 2 h et 6 h."""
    return _jouer(
        _passe_a_28_h(), 10.0,
        {OCT: ({"_2026_10_05": 2.0}, {}), NOV: ({}, {}), DEC: ({"_2026_11_23": 6.0}, saisies)},
    )


def test_corriger_les_complementaires_garde_les_heures_sup_du_compteur():
    d_office = _au_28_h_en_decembre()[DEC]
    assert (_payees(d_office), d_office["solde_apres"]) == ((10.0, 8.0, 0.0), 0.0)

    corrige = _au_28_h_en_decembre(complementaires_declarees=(7.0, 0.0))[DEC]
    assert (_payees(corrige), corrige["solde_apres"]) == ((10.0, 7.0, 0.0), 1.0)
    alerte = alerte_fin_de_periode(corrige)
    assert alerte["severity"] == "warning"
    assert alerte["message"].startswith(
        "Fin de la période de modulation : 1,00 h au compteur ne sont pas payées"
    )


def test_un_mois_d_avant_refait_change_les_heures_sup_d_un_mois_corrige():
    """Seules les complémentaires sont saisies : les heures sup restent d'office."""
    mois = _au_28_h_en_decembre(complementaires_declarees=(7.0, 0.0))
    refait = {**mois[OCT], "paye_25": 4.0}
    assert partage_change(mois[DEC], DEC, [(OCT, refait), (NOV, mois[NOV])]) is True


@pytest.mark.parametrize(
    "saisie,attendu",
    [((18.0, 0.0), None), ((12.0, 0.0), "6,00 h au compteur ne sont pas payées"),
     ((20.0, 0.0), "un manque de 2,00 h reste au compteur")],
)
def test_en_fin_de_periode_l_alerte_dit_ce_que_la_saisie_laisse(saisie, attendu):
    """À temps plein aussi : des heures sup saisies remplacent le paiement du solde."""
    fiche = {"duree_hebdomadaire": 35}
    detail = _jouer(fiche, 12.0, {DEC: ({"_2026_11_23": 6.0}, {"heures_declarees": saisie})})[DEC]
    alerte = alerte_fin_de_periode(detail)
    if attendu is None:
        assert alerte is None
    else:
        assert attendu in alerte["message"]


def test_hors_fin_de_periode_une_saisie_ne_donne_pas_d_alerte():
    detail = _jouer(
        {"duree_hebdomadaire": 35}, 12.0, {OCT: ({"_2026_10_05": 6.0}, {"heures_declarees": (1.0, 0.0)})}
    )[OCT]
    assert "reste_a_regler" not in detail and alerte_fin_de_periode(detail) is None


def test_des_heures_sup_saisies_entament_les_heures_de_temps_plein():
    mois = _jouer(
        _passe_a_28_h(), 10.0,
        {OCT: ({"_2026_10_05": 8.0}, {"heures_declarees": (5.0, 0.0)}), NOV: ({}, {}), DEC: ({}, {})},
    )
    # 10 h à temps plein et 8 h à temps partiel : pas une heure de plus en heures sup.
    assert _payees(mois[OCT]) == (5.0, 0.0, 0.0)
    assert _payees(mois[DEC]) == (5.0, 8.0, 0.0)


def _revenu_a_35_h():
    return {
        "duree_hebdomadaire": 35,
        "classification_conventionnelle": {
            "durees_precedentes": [
                {"a_partir_du": "2026-11-01", "duree_avant": 28, "temps_partiel_avant": True}
            ]
        },
    }


def test_revenu_a_temps_plein_ses_heures_d_avant_restent_complementaires():
    lu = temps_partiel_au_fil_des_mois(_revenu_a_35_h(), 2026, 12)
    assert lu["regimes"] == {"2026-11-01": "plein"}
    assert max(lu["dixiemes"]) == "2026-10"

    mois = _jouer(
        _revenu_a_35_h(), 0.0,
        {OCT: ({"_2026_10_05": 10.0}, {}), NOV: ({}, {}), DEC: ({"_2026_11_23": 3.0}, {})},
    )
    assert _payees(mois[DEC]) == (3.0, 10.0, 0.0)
    assert mois[DEC]["solde_apres"] == 0.0


def test_revenu_a_temps_plein_les_heures_sup_sortent_d_abord():
    mois = _jouer(
        _revenu_a_35_h(), 0.0,
        {OCT: ({"_2026_10_05": 10.0}, {}), NOV: ({"_2026_11_02": 9.0}, {}), DEC: ({}, {})},
    )
    assert _payees(mois[NOV]) == (5.0, 0.0, 0.0)
    assert _payees(mois[DEC]) == (4.0, 10.0, 0.0)


def test_a_temps_plein_depuis_plus_d_un_an_ses_heures_restent_des_heures_sup():
    fiche = _revenu_a_35_h()
    fiche["classification_conventionnelle"]["durees_precedentes"][0]["a_partir_du"] = "2025-10-01"
    assert temps_partiel_au_fil_des_mois(fiche, 2026, 10)["dixiemes"] == {}
    mois = _jouer(fiche, 4.0, {OCT: ({"_2026_10_05": 6.0}, {}), NOV: ({}, {}), DEC: ({"_2026_11_23": 3.0}, {})})
    assert _payees(mois[DEC]) == (13.0, 0.0, 0.0)


def test_50_d_une_semaine_a_temps_partiel_n_entame_pas_le_temps_plein():
    detail = _detail(
        5.0, 15.0, 17.0, passage="2026-10-01",
        semaines=[{"lundi": "2026-10-05", "ecart": 15.0, "h25": 12.0, "h50": 3.0}],
    )
    p = partager_les_heures_payees({**detail, "paye_50": 3.0}, (2026, 10), [])
    assert (p.heures_sup_50, p.heures_sup_25, p.complementaires_10) == (3.0, 5.0, 12.0)


def test_toujours_au_compteur_l_alerte_d_un_temps_partiel_parle_de_complementaires():
    detail = _jouer(
        {"duree_hebdomadaire": 28}, 0.0, {DEC: ({"_2026_11_23": 9.0}, {})}, regle_propre="account_all"
    )[DEC]
    message = alerte_fin_de_periode(detail)["message"]
    assert "heures complémentaires payées" in message and "heures sup" not in message


def test_un_mouvement_de_la_rh_est_du_regime_en_cours():
    """+8 h posées en décembre : heures sup pour un salarié revenu à 35 h,
    complémentaires pour un salarié passé à 28 h."""
    vide = {OCT: ({}, {}), NOV: ({}, {}), DEC: ({}, {})}
    assert _payees(_jouer(_revenu_a_35_h(), 0.0, vide, mouvement=(DEC, 8.0))[DEC]) == (8.0, 0.0, 0.0)
    assert _payees(_jouer(_passe_a_28_h(), 0.0, vide, mouvement=(DEC, 8.0))[DEC]) == (0.0, 8.0, 0.0)


def test_un_manque_de_temps_plein_suit_d_un_mois_a_l_autre():
    mois = _jouer(
        _passe_a_28_h("2026-11-01"), 0.0,
        {OCT: ({"_2026_10_05": -5.0}, {}), NOV: ({"_2026_10_26": 8.0, "_2026_11_09": 4.0}, {}), DEC: ({}, {})},
    )
    assert mois[OCT]["solde_apres"] == -5.0
    assert _payees(mois[DEC]) == (3.0, 4.0, 0.0)


def test_toujours_au_compteur_revenu_a_35_h_l_alerte_parle_d_heures_sup():
    detail = _jouer(_revenu_a_35_h(), 0.0, {DEC: ({"_2026_11_23": 9.0}, {})}, regle_propre="account_all")[DEC]
    message = alerte_fin_de_periode(detail)["message"]
    assert "heures sup payées" in message and "complémentaires" not in message


def test_des_heures_sup_saisies_a_50_entament_aussi_le_temps_plein():
    mois = _jouer(
        _passe_a_28_h(), 10.0,
        {OCT: ({"_2026_10_05": 8.0}, {"heures_declarees": (0.0, 5.0)}), NOV: ({}, {}), DEC: ({}, {})},
    )
    assert mois[OCT]["paye_50"] == 5.0
    assert _payees(mois[DEC]) == (5.0, 8.0, 0.0)


@pytest.mark.parametrize("fin", [date(2027, 9, 30), date(2027, 10, 31)])
def test_les_heures_de_temps_plein_gardent_leur_nom_apres_un_an(fin):
    """« Toujours au compteur » : rien n'est payé en décembre, tout l'est au départ."""
    ordre = [(2026, m) for m in (10, 11, 12)] + [(2027, m) for m in range(1, fin.month + 1)]
    mois = _jouer(
        _passe_a_28_h(), 10.0, {cle: ({}, {}) for cle in ordre}, regle_propre="account_all", sortie=fin
    )
    assert _payees(mois[(2027, fin.month)]) == (10.0, 0.0, 0.0)


def test_revenu_a_temps_plein_avant_le_premier_bulletin_garde_un_dixieme():
    fiche = _revenu_a_35_h()
    fiche["classification_conventionnelle"]["durees_precedentes"][0]["a_partir_du"] = "2026-10-01"
    mois = _jouer(fiche, 15.0, {OCT: ({}, {}), NOV: ({}, {}), DEC: ({}, {})})
    # 1 h payée en octobre au-delà de 14 h, le reste en décembre : 12,13 h à 10 % en tout.
    assert _payees(mois[OCT]) == (0.0, 1.0, 0.0)
    assert _payees(mois[DEC]) == (0.0, 11.13, 2.87)
    assert mois[DEC]["temps_partiel"]["dixieme"] == 12.13


def test_reembauche_dans_l_annee_le_nouveau_contrat_a_son_propre_dixieme():
    """50 h payées en juin sur le premier contrat, 10 h faites sur le second."""
    premier, second = (date(2027, 1, 1), date(2027, 6, 30)), (date(2027, 9, 1), date(2027, 10, 31))
    ordre = {(2027, m): premier for m in range(1, 7)} | {(2027, m): second for m in (9, 10)}
    mois = {cle: ({}, {}) for cle in ordre}
    mois[(2027, 6)] = ({"_2027_05_31": 50.0}, {})
    mois[(2027, 10)] = ({"_2027_10_04": 10.0}, {})
    detail = _jouer({"duree_hebdomadaire": 28}, 0.0, mois, entree=ordre)[(2027, 10)]
    assert _payees(detail) == (0.0, 10.0, 0.0)
    assert (detail["temps_partiel"]["deja_payees"], detail["temps_partiel"]["mois_lus"]) == (0.0, ["2027-09"])


@pytest.mark.parametrize("pose_en", [NOV, DEC])
def test_un_mouvement_pose_le_mois_du_passage_est_du_nouveau_regime(pose_en):
    vide = {OCT: ({}, {}), NOV: ({}, {}), DEC: ({}, {})}
    revenu = _jouer(_revenu_a_35_h(), 0.0, vide, mouvement=(pose_en, 8.0))
    passe = _jouer(_passe_a_28_h("2026-11-01"), 0.0, vide, mouvement=(pose_en, 8.0))
    assert _payees(revenu[DEC]) == (8.0, 0.0, 0.0)
    assert _payees(passe[DEC]) == (0.0, 8.0, 0.0)


@pytest.mark.parametrize("fin", [date(2027, 2, 28), date(2027, 11, 30)])
def test_revenu_a_temps_plein_ses_heures_reportees_l_annee_d_apres_ont_un_dixieme(fin):
    ordre = [(2026, m) for m in (10, 11, 12)] + [(2027, m) for m in range(1, fin.month + 1)]
    mois = {cle: ({}, {}) for cle in ordre}
    mois[OCT] = ({"_2026_10_05": 10.0}, {})
    joue = _jouer(_revenu_a_35_h(), 0.0, mois, regle_propre="account_all", sortie=fin)
    assert _payees(joue[(2027, fin.month)]) == (0.0, 10.0, 0.0)


def test_revenu_a_temps_plein_pendant_le_mois_du_premier_bulletin():
    """Du 1er au 4 octobre à 28 h : 1,57 h de dixième, mais les heures reprises en ont un entier."""
    fiche = _revenu_a_35_h()
    fiche["classification_conventionnelle"]["durees_precedentes"][0]["a_partir_du"] = "2026-10-05"
    mois = _jouer(fiche, 10.0, {OCT: ({}, {}), NOV: ({}, {}), DEC: ({}, {})})
    assert _payees(mois[DEC]) == (0.0, 10.0, 0.0)


def test_embauche_puis_temps_plein_sans_heures_reprises_seuls_ses_jours_comptent():
    """Entrée le 19/10 à 28 h, 35 h dès le 01/11 : 13 jours à temps partiel, pas un mois."""
    contrat = (date(2026, 10, 19), None)
    mois = _jouer(
        _revenu_a_35_h(), 0.0, {OCT: ({"_2026_10_19": 8.0}, {}), NOV: ({}, {}), DEC: ({}, {})},
        entree={OCT: contrat, NOV: contrat, DEC: contrat},
    )
    assert _payees(mois[DEC]) == (0.0, 5.09, 2.91)
