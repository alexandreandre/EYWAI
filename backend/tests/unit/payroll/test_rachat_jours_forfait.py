"""Forfait jours : jours de repos rachetés et dépassement du forfait (Elsa, 09/12/2026).

La part des jours rachetés au-delà de 218 jours travaillés a le régime des heures
supplémentaires : réduction salariale, déduction patronale de sept heures par jour,
exonération d'impôt (CSS L241-17, I, 4° ; BOSS, exonérations HS, § 160 et 580).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.core.paths import payroll_engine_root
from app.modules.payroll.documents import payslip_run_forfait
from app.modules.payroll.documents.payslip_run_common import mettre_a_jour_cumuls
from app.modules.payroll.documents.saisies_du_bulletin import entree_de_prime, ranger_les_saisies
from app.modules.payroll.engine.controles_convention import controle_rachat_de_jours
from app.modules.payroll.engine.rachat_jours_forfait import (
    CLE_CUMUL_JOURS_RACHETES,
    LIBELLE_RACHAT,
    PRIME_ID_RACHAT,
    RachatDuMois,
    alertes_du_forfait,
    colonnes_du_rachat,
    rachat_du_mois,
)
from tests.unit.payroll.helpers import build_test_contexte
from tests.unit.payroll.test_annee_des_baremes import _baremes, _dossier_calculable

pytestmark = pytest.mark.unit


@pytest.fixture(autouse=True)
def _hors_ligne(monkeypatch):
    def reseau_interdit(*_a, **_k):
        raise AssertionError("appel réseau pendant un test unitaire")

    monkeypatch.setattr(httpx.Client, "send", reseau_interdit)


def _contexte(cumuls=None, entree="2020-01-01"):
    return SimpleNamespace(
        cumuls={"cumuls": cumuls or {}}, contrat={"contrat": {"date_entree": entree}}
    )


def _saisie(jours=5, montant=1100.0, **extra):
    """La ligne `monthly_inputs` telle que l'écran des primes l'enregistre."""
    return {
        "id": "s1",
        "name": LIBELLE_RACHAT,
        "amount": montant,
        "is_socially_taxed": True,
        "is_taxable": True,
        "catalog_prime_id": PRIME_ID_RACHAT,
        "payroll_quantity": jours,
        "quantity_kind": "count",
        **extra,
    }


def _prime(jours=5, montant=1100.0):
    entree = entree_de_prime(_saisie(jours, montant))
    return {"libelle": entree["libelle"], "montant": montant, **colonnes_du_rachat(entree)}


def _rachat(primes, *, forfait=218.0, cumuls=None, entree="2020-01-01", mois=12, annee=2026):
    return rachat_du_mois(
        primes, _contexte(cumuls, entree), jours_du_forfait=forfait, annee=annee, mois=mois
    )


# --- La part exonérée ------------------------------------------------------


@pytest.mark.parametrize(
    "forfait, jours, avant, exoneres",
    [
        (218.0, 5, 0.0, 5.0),  # forfait plein : tout passe les 218 jours
        (216.0, 5, 0.0, 3.0),  # les deux premiers mènent à 218
        (216.0, 1, 0.0, 0.0),
        (216.0, 5, 1.0, 4.0),  # un jour déjà racheté dans l'année
        (216.0, 5, 2.0, 5.0),
        (43.0, 5, 0.0, 0.0),  # forfait réduit : jamais au-delà de 218
        (218.0, 2.5, 0.0, 2.5),
    ],
)
def test_seuls_les_jours_au_dela_de_218_ont_l_allegement(forfait, jours, avant, exoneres):
    rachat = _rachat(
        [_prime(jours, jours * 220.0)], forfait=forfait, cumuls={CLE_CUMUL_JOURS_RACHETES: avant}
    )
    assert rachat.jours_exoneres == exoneres
    assert rachat.montant_exonere == pytest.approx(exoneres * 220.0)
    assert rachat.heures_de_deduction == pytest.approx(exoneres * 7)
    assert rachat.cumul == avant + jours


def test_l_annee_de_l_entree_le_seuil_se_prorate():
    """Entré le 1er juillet, forfait de 216 : un jour environ sans allègement, pas deux."""
    rachat = _rachat([_prime(5, 1100.0)], forfait=216.0, entree="2026-07-01")
    assert rachat.jours_exoneres == pytest.approx(5 - 2 * 184 / 365, abs=0.01)
    # Entré une autre année : seuil entier.
    assert _rachat([_prime(5, 1100.0)], forfait=216.0, entree="2025-07-01").jours_exoneres == 3.0


def test_janvier_repart_de_zero():
    rachat = _rachat([_prime(5)], forfait=216.0, cumuls={CLE_CUMUL_JOURS_RACHETES: 9.0}, mois=1)
    assert (rachat.jours_exoneres, rachat.cumul) == (3.0, 5.0)


def test_une_autre_prime_n_est_pas_un_rachat():
    assert _rachat([{"libelle": "Prime", "montant": 500.0, "quantite": 3}]) == RachatDuMois()
    assert colonnes_du_rachat({"prime_id": "prime", "quantity": 3, "montant": 500.0}) == {}


def test_un_rachat_sans_nombre_de_jours_est_paye_sans_allegement():
    rachat = _rachat([_prime(None, 500.0)])
    assert (rachat.jours, rachat.montant_exonere) == (0.0, 0.0)
    assert rachat.sans_nombre == [LIBELLE_RACHAT]


def test_la_saisie_arrive_au_moteur_comme_une_prime():
    """Aucune règle de libellé (panier, acompte, heures sup…) ne la détourne."""
    data: dict = {"primes": []}
    acomptes, reports = ranger_les_saisies([_saisie()], data, {"settings": {}})
    assert (acomptes, reports) == (0.0, [])
    assert [(p["prime_id"], p["montant"], p["quantity"]) for p in data["primes"]] == [
        (PRIME_ID_RACHAT, 1100.0, 5.0)
    ]


# --- Le cumul de l'année ---------------------------------------------------


def _cumuls_ecrits(tmp_path, mois, avant, jours):
    contexte = build_test_contexte(cumuls={**avant})
    contexte.month, contexte.year = mois, 2026
    mettre_a_jour_cumuls(
        contexte,
        salaire_brut_mois=4000.0,
        remuneration_hs_mois=0.0,
        resultats_nets_mois={"net_imposable": 3100.0, "montant_impot_pas": 0.0},
        reduction_generale_mois={},
        mois=mois,
        smic_mois=1800.0,
        pss_mois=4005.0,
        chemin_employe=tmp_path,
        jours_rachetes_forfait_mois=jours,
    )
    return json.loads((tmp_path / "cumuls" / f"{mois:02d}.json").read_text(encoding="utf-8"))["cumuls"]


def test_les_jours_rachetes_se_cumulent_et_repartent_en_janvier(tmp_path):
    avant = {CLE_CUMUL_JOURS_RACHETES: 3.0}
    assert _cumuls_ecrits(tmp_path / "a", 12, avant, 2.0)[CLE_CUMUL_JOURS_RACHETES] == 5.0
    assert _cumuls_ecrits(tmp_path / "b", 1, avant, 1.0)[CLE_CUMUL_JOURS_RACHETES] == 1.0
    assert CLE_CUMUL_JOURS_RACHETES not in _cumuls_ecrits(tmp_path / "c", 1, avant, 0.0)


def test_sans_rachat_les_cumuls_ne_changent_pas(tmp_path):
    assert CLE_CUMUL_JOURS_RACHETES not in _cumuls_ecrits(tmp_path, 10, {}, 0.0)


# --- Les alertes -----------------------------------------------------------


def _codes(travailles_avant, du_mois, rachat=RachatDuMois(), *, forfait=216.0, valeur=200.0, mois=12):
    return [
        a["code"]
        for a in alertes_du_forfait(
            _contexte({"jours_travailles_forfait": travailles_avant}),
            rachat,
            jours_du_forfait=forfait,
            jours_travailles_du_mois=du_mois,
            valeur_jour=valeur,
            mois=mois,
        )
    ]


def test_rien_tant_que_le_forfait_n_est_pas_depasse():
    assert _codes(195.0, 21.0) == []


def test_le_depassement_se_dit():
    assert _codes(196.0, 22.5) == ["forfait_jours_depasse"]


def test_des_jours_rachetes_ne_sont_plus_un_depassement():
    assert _codes(196.0, 22.0, RachatDuMois(jours=2, montant=440.0, cumul=2.0)) == []
    assert _codes(196.0, 23.0, RachatDuMois(jours=2, montant=440.0, cumul=2.0)) == ["forfait_jours_depasse"]


def test_en_janvier_le_decompte_de_l_annee_d_avant_ne_compte_pas():
    assert _codes(230.0, 21.0, mois=1) == []


def test_au_dela_de_235_jours():
    assert "forfait_jours_maximum" in _codes(214.0, 22.0)
    assert "forfait_jours_maximum" in _codes(0.0, 20.0, RachatDuMois(jours=20, montant=4400.0, cumul=20.0))


def test_un_rachat_sous_dix_pour_cent_se_signale():
    assert _codes(0.0, 20.0, RachatDuMois(jours=2, montant=400.0, cumul=2.0)) == [
        "rachat_de_jours_sous_le_minimum"
    ]
    assert _codes(0.0, 20.0, RachatDuMois(jours=2, montant=440.0, cumul=2.0)) == []


def test_un_message_sans_point_decimal():
    (alerte,) = alertes_du_forfait(
        _contexte({"jours_travailles_forfait": 196.0}),
        RachatDuMois(),
        jours_du_forfait=216.0,
        jours_travailles_du_mois=22.5,
        valeur_jour=200.0,
        mois=12,
    )
    assert "218,5 jours travaillés pour un forfait de 216 jours, soit 2,5 de trop" in alerte["message"]


# --- Le bulletin entier ----------------------------------------------------


def _bulletin(tmp_path: Path, primes: list[dict], forfait_de_la_fiche: float | None = None) -> dict:
    dossier = _dossier_calculable(tmp_path, forfait=True)
    (dossier / "saisies" / "01.json").write_text(
        json.dumps({"periode": {"mois": 1, "annee": 2026}, "primes": primes}), encoding="utf-8"
    )
    if forfait_de_la_fiche is not None:
        chemin = dossier / "contrat.json"
        contrat = json.loads(chemin.read_text(encoding="utf-8"))
        contrat.setdefault("specificites_paie", {})["forfait_annual_days"] = forfait_de_la_fiche
        chemin.write_text(json.dumps(contrat), encoding="utf-8")
    baremes = _baremes()
    # Barème des heures sup en vigueur (absent du barème figé).
    baremes["heures_supp"] = {
        "reduction_salariale": {"taux_reduction": {"plafond_legal": 0.1131}},
        "deduction_patronale": {
            "montants_forfaitaires": [
                {"effectif_min": 0, "effectif_max": 19, "montant_par_heure_sup_eur": 1.5},
                {"effectif_min": 20, "effectif_max": 249, "montant_par_heure_sup_eur": 0.5},
            ]
        },
    }
    return payslip_run_forfait.run_payslip_generation_forfait(
        dossier, 2026, 1, payroll_engine_root(), baremes_override=baremes, persister=False
    )


def _lignes_de_cotisation(bulletin: dict) -> list[dict]:
    trouvees: list[dict] = []

    def lire(noeud):
        if isinstance(noeud, dict):
            if noeud.get("coti_id"):
                trouvees.append(noeud)
            for v in noeud.values():
                lire(v)
        elif isinstance(noeud, list):
            for v in noeud:
                lire(v)

    lire(bulletin.get("structure_cotisations"))
    return trouvees


def test_le_bulletin_paie_le_rachat_et_l_allege(tmp_path):
    ordinaire = {"prime_id": "prime", "libelle": "Prime", "montant": 1100.0}
    temoin = _bulletin(tmp_path / "t", [ordinaire], 218)
    bulletin = _bulletin(tmp_path / "r", [entree_de_prime(_saisie(5, 1100.0))], 218)

    (ligne,) = [l for l in bulletin["calcul_du_brut"] if l["libelle"] == LIBELLE_RACHAT]
    assert (ligne["quantite"], ligne["taux"], ligne["gain"]) == (5.0, 220.0, 1100.0)
    assert bulletin["salaire_brut"] == temoin["salaire_brut"]
    # 11,31 % de 1 100 € en moins de cotisations, et l'impôt sur une base plus basse.
    reduction = [l for l in _lignes_de_cotisation(bulletin) if l["coti_id"] == "reduction_hs_salariale"]
    assert reduction and abs(reduction[0]["montant_salarial"]) == pytest.approx(124.41, abs=0.01)
    # 5 jours de sept heures, à 1,50 € ou 0,50 € selon l'effectif : 52,50 € ou 17,50 €.
    deduction = [l for l in _lignes_de_cotisation(bulletin) if l["coti_id"] == "deduction_hs_patronale"]
    assert deduction and abs(deduction[0]["montant_patronal"]) in (52.5, 17.5)
    assert not [l for l in _lignes_de_cotisation(temoin) if l["coti_id"] == "reduction_hs_salariale"]
    net, net_temoin = bulletin["synthese_net"], temoin["synthese_net"]
    assert net["net_imposable"] < net_temoin["net_imposable"] - 800
    assert bulletin["net_a_payer"] > temoin["net_a_payer"] + 100
    # Pas d'heures sup au compteur du salarié, et le compteur de l'année suit.
    assert bulletin["cumuls"]["cumuls"]["heures_supplementaires_remunerees"] == 0.0
    assert bulletin["cumuls"]["cumuls"][CLE_CUMUL_JOURS_RACHETES] == 5.0
    codes = {a.get("code") for a in bulletin.get("alertes_baremes") or []}
    assert "rachat_de_jours_sans_regime" not in codes


def test_un_rachat_qui_ne_passe_pas_218_jours_reste_une_prime(tmp_path):
    temoin = _bulletin(tmp_path / "t", [{"prime_id": "prime", "libelle": "Prime", "montant": 440.0}], 200)
    bulletin = _bulletin(tmp_path / "r", [entree_de_prime(_saisie(2, 440.0))], 200)
    assert bulletin["net_a_payer"] == temoin["net_a_payer"]
    assert bulletin["synthese_net"]["net_imposable"] == temoin["synthese_net"]["net_imposable"]


def test_un_rachat_tape_a_la_main_reste_signale():
    assert controle_rachat_de_jours([{"libelle": "Rachat de 2 jours", "gain": 500.0}])
    assert not controle_rachat_de_jours([{"libelle": LIBELLE_RACHAT, "gain": 500.0, "is_rachat_jours": True}])


# --- Forfait réduit au planning plein (retour d'Elsa du 09/12/2026) ----------
# J.S. (MAJI, 43 jours par an) et D.G. (Cartol, 171 jours)
# avaient un planning à temps plein : salaire juste (fixe), décompte des jours faux.

from app.modules.payroll.engine.rachat_jours_forfait import (  # noqa: E402
    alerte_forfait_reduit_planning_plein,
)


@pytest.mark.parametrize(
    ("forfait", "travailles", "ouvres", "alerte"),
    [
        (43.0, 20.0, 20.0, True),  # un jour par semaine, planning plein
        (171.0, 22.0, 22.0, True),
        (171.0, 19.0, 22.0, True),  # trois jours de congés, le reste plein
        (171.0, 18.0, 22.0, False),  # quatre jours par semaine : 17,3 attendus
        (216.0, 22.0, 22.0, False),  # forfait plein ou presque
        (200.0, 22.0, 22.0, False),  # moins de deux repos de plus par mois : repos pris en bloc
        (218.0, 23.0, 23.0, False),
        (None, 22.0, 22.0, False),  # forfait de la société : jamais signalé
        (43.0, 0.0, 0.0, False),  # mois sans jour ouvré dans le contrat
    ],
)
def test_forfait_reduit_au_planning_plein(forfait, travailles, ouvres, alerte):
    resultat = alerte_forfait_reduit_planning_plein(forfait, travailles, ouvres)
    assert (resultat is not None) is alerte


def test_le_message_du_planning_plein():
    alerte = alerte_forfait_reduit_planning_plein(43.0, 20.0, 20.0)
    assert alerte["code"] == "forfait_reduit_planning_plein"
    assert alerte["message"] == (
        "Forfait réduit à 43 jours par an : 20 jours travaillés ce mois sur 20 jours ouvrés, "
        "alors qu'à ce forfait un mois en compte environ 4 jours. Vérifiez son planning : les "
        "jours non travaillés doivent y être en repos, sinon le décompte des jours du forfait "
        "est faux (le salaire, fixe, ne change pas)."
    )


def _janvier_travaille_en_entier(dossier: Path) -> None:
    """Le calendrier de janvier 2026 au planning plein : chaque jour ouvré travaillé,
    le 1er janvier férié."""
    from datetime import date as _date

    jours = []
    for jour in range(1, 32):
        if _date(2026, 1, jour).weekday() >= 5:
            continue
        jours.append(
            {"jour": jour, "type": "ferie", "heures": 0.0}
            if jour == 1
            else {"jour": jour, "type": "travail_base", "heures": 1.0}
        )
    (dossier / "evenements_paie").mkdir(exist_ok=True)
    (dossier / "evenements_paie" / "01.json").write_text(
        json.dumps({"calendrier_analyse": jours}), encoding="utf-8"
    )


def test_le_bulletin_signale_le_planning_plein(tmp_path, monkeypatch):
    origine = _dossier_calculable

    def avec_le_planning_plein(chemin, *, forfait):
        dossier = origine(chemin, forfait=forfait)
        _janvier_travaille_en_entier(dossier)
        return dossier

    monkeypatch.setattr(f"{__name__}._dossier_calculable", avec_le_planning_plein)
    reduit = _bulletin(tmp_path / "r", [], 43)
    plein = _bulletin(tmp_path / "p", [], None)
    codes_reduit = {a.get("code") for a in reduit.get("alertes_baremes") or []}
    codes_plein = {a.get("code") for a in plein.get("alertes_baremes") or []}
    assert "forfait_reduit_planning_plein" in codes_reduit
    assert "forfait_reduit_planning_plein" not in codes_plein


def test_jours_ouvres_sur_les_bornes_des_jours_travailles():
    from datetime import date

    from app.modules.payroll.engine.calcul_brut_forfait import jours_ouvres_de_la_periode

    feries = {date(2026, 11, 11), date(2026, 12, 25)}
    # Période de société à cheval : 26/11 au 25/12, Noël férié.
    assert jours_ouvres_de_la_periode(date(2026, 11, 26), date(2026, 12, 25), feries, None, None) == 21
    # Sortie le 18/12 : rien après.
    assert jours_ouvres_de_la_periode(date(2026, 11, 26), date(2026, 12, 25), feries, None, date(2026, 12, 18)) == 17
    # Entrée le 16/11 dans un mois civil, le 11/11 férié avant l'entrée.
    assert jours_ouvres_de_la_periode(date(2026, 11, 1), date(2026, 11, 30), feries, date(2026, 11, 16), None) == 11
