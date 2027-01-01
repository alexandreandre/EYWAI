"""Le plafond de la Sécurité sociale est celui de l'année du bulletin, base à jour ou non.

Plafond 2027 : 4 075 € par mois, 224 € par jour (arrêté du 18/11/2026, JO du
28/11/2026, https://www.legifrance.gouv.fr/jorf/id/JORFTEXT000055159295), 48 900 €
par an et 30 € de l'heure (service-public.gouv.fr, A15386). 2024 à 2026 :
urssaf.fr, « Plafonds de la Sécurité sociale ». Pages ouvertes le 14/12/2026.

`payroll_config` ne garde qu'un plafond actif, sans date d'effet. Deux promesses
vérifiées ici, sur les bulletins entiers des deux générateurs :

- janvier 2027 est juste avant même que la base soit mise à jour ;
- un bulletin de 2026 refait en 2027 ne bouge pas d'un centime.
"""

from __future__ import annotations

import copy
import json
from datetime import date
from types import SimpleNamespace

import pytest

from app.core.paths import payroll_engine_root
from app.modules.payroll.documents import payslip_run_forfait, payslip_run_heures
from app.modules.payroll.engine import legal_constants as lc
from app.modules.payroll.engine.baremes_loader import (
    CODE_BAREME_ANNEE_PASSEE,
    CODE_PLAFOND_SS_BASE_DIFFERE,
    assembler_baremes,
    baremes_de_l_annee,
    controler_baremes_sans_annee,
    plafonds_ss_de_l_annee,
)

from .test_annee_des_baremes import _baremes, _dossier_salarie

pytestmark = pytest.mark.unit

#: Le bloc actif en base au 14/12/2026, et celui que la synchro écrira.
BASE_2026 = {
    "annuel": 48060, "trimestriel": 12015, "mensuel": 4005, "quinzaine": 2003,
    "hebdomadaire": 924, "journalier": 220, "horaire": 30,
}
BASE_2027 = {
    "annuel": 48900, "trimestriel": 12225, "mensuel": 4075, "quinzaine": 2038,
    "hebdomadaire": 940, "journalier": 224, "horaire": 30,
}


# --- La table et le bloc de l'année -------------------------------------------------------


@pytest.mark.parametrize(
    "annee, mensuel, annuel, journalier, horaire",
    [
        (2024, 3864, 46368, 213, 29),
        (2025, 3925, 47100, 216, 29),
        (2026, 4005, 48060, 220, 30),
        (2027, 4075, 48900, 224, 30),
    ],
)
def test_les_plafonds_officiels(annee, mensuel, annuel, journalier, horaire):
    assert lc.PLAFONDS_SS_PAR_ANNEE[annee] == {
        "mensuel": mensuel, "journalier": journalier, "horaire": horaire,
    }
    assert lc.PSS_MENSUEL_PAR_ANNEE[annee] == mensuel
    assert lc.plafond_ss_annuel(annee) == annuel


@pytest.mark.parametrize("base", [BASE_2026, BASE_2027], ids=["base_2026", "base_2027"])
@pytest.mark.parametrize("annee, officiel", [(2026, BASE_2026), (2027, BASE_2027)])
def test_le_bloc_de_l_annee_quelle_que_soit_la_base(base, annee, officiel):
    bloc = plafonds_ss_de_l_annee(base, annee)
    for cle in ("annuel", "trimestriel", "mensuel", "journalier", "horaire"):
        assert bloc[cle] == officiel[cle], cle
    assert controler_baremes_sans_annee({"pss": bloc}, annee) == []


def test_une_base_a_jour_est_rendue_telle_quelle():
    assert plafonds_ss_de_l_annee(BASE_2026, 2026) is BASE_2026
    baremes = {"pss": BASE_2026, "stage": {"plafond_horaire_ss": 30}}
    assert baremes_de_l_annee(baremes, 2026) is baremes


def test_une_annee_inconnue_du_code_lit_la_base_et_le_dit():
    bloc = plafonds_ss_de_l_annee(BASE_2027, 2028)
    assert bloc is BASE_2027
    assert [a["code"] for a in controler_baremes_sans_annee({"pss": bloc}, 2028)] == [
        CODE_BAREME_ANNEE_PASSEE
    ]


def test_un_montant_d_aucune_annee_en_base_est_ecarte_et_signale():
    baremes = baremes_de_l_annee({"pss": {**BASE_2027, "mensuel": 4057, "annuel": 48684}}, 2027)
    assert (baremes["pss"]["mensuel"], baremes["pss"]["annuel"]) == (4075.0, 48900.0)
    (alerte,) = controler_baremes_sans_annee(baremes, 2027)
    assert alerte["code"] == CODE_PLAFOND_SS_BASE_DIFFERE
    assert alerte["critique"] is False
    assert "4 075 €" in alerte["message"] and "4 057 €" in alerte["message"]


def test_sans_plafond_en_base_celui_de_l_annee_s_applique():
    assert baremes_de_l_annee({}, 2027)["pss"]["mensuel"] == 4075.0


def test_le_plafond_horaire_des_stages_suit_l_annee():
    # Copie de `pss.horaire` dans le barème des stages, prioritaire au calcul.
    stage = {"actif": True, "plafond_horaire_ss": 30, "pct_plafond_horaire_ss": 0.15}
    assert baremes_de_l_annee({"pss": BASE_2026, "stage": stage}, 2025)["stage"] == {
        **stage, "plafond_horaire_ss": 29.0,
    }
    assert baremes_de_l_annee({"pss": BASE_2026, "stage": stage}, 2027)["stage"] == stage


# --- Les bulletins entiers, aux deux générateurs ------------------------------------------


@pytest.fixture(autouse=True)
def _hors_ligne(monkeypatch):
    import httpx

    def reseau_interdit(*_a, **_k):
        raise AssertionError("appel réseau pendant un test unitaire")

    monkeypatch.setattr(httpx.Client, "send", reseau_interdit)


def _bulletin(tmp_path, *, annee, mois, pss=None, forfait=False, contrat=None, salaire=6000.0, baremes=None):
    dossier = _dossier_salarie(tmp_path / f"{annee}-{mois}-{len(list(tmp_path.iterdir()))}", mois)
    fiche = json.loads((dossier / "contrat.json").read_text(encoding="utf-8"))
    fiche["salarie"]["adresse"] = {"code_postal": "39100"}
    fiche["remuneration"]["salaire_de_base"]["valeur"] = salaire
    fiche["contrat"].update({"is_forfait_jour": True} if forfait else {})
    fiche["contrat"].update({"statut": "Cadre", **(contrat or {})})
    (dossier / "contrat.json").write_text(json.dumps(fiche), encoding="utf-8")
    societe = json.loads((dossier / "entreprise.json").read_text(encoding="utf-8"))
    societe["entreprise"].setdefault("identification", {})["adresse"] = {"code_postal": "39100"}
    (dossier / "entreprise.json").write_text(json.dumps(societe), encoding="utf-8")
    if baremes is None:
        baremes = _baremes()
        baremes["pss"] = copy.deepcopy(pss)
    calculer = (
        payslip_run_forfait.run_payslip_generation_forfait
        if forfait
        else payslip_run_heures.run_payslip_generation_heures
    )
    return calculer(
        dossier, annee, mois, payroll_engine_root(), baremes_override=copy.deepcopy(baremes),
        persister=False,
    )


PROFILS = {
    "heures_plein": {},
    "heures_temps_partiel": {
        "contrat": {"temps_travail": {"duree_hebdomadaire": 21, "is_temps_partiel": True}}
    },
    "heures_entree_le_18": {"entree": 18},
    "heures_sortie_le_15": {"sortie": 15},
    "forfait_plein": {"forfait": True},
    "forfait_entree_le_18": {"forfait": True, "entree": 18},
}


def _options(profil: str, annee: int, mois: int) -> dict:
    options = dict(PROFILS[profil])
    contrat = dict(options.pop("contrat", {}))
    if jour := options.pop("entree", None):
        contrat["date_entree"] = date(annee, mois, jour).isoformat()
    if jour := options.pop("sortie", None):
        contrat["date_fin_contrat"] = contrat["date_sortie"] = date(annee, mois, jour).isoformat()
    return {**options, "contrat": contrat}


@pytest.mark.parametrize("profil", PROFILS)
@pytest.mark.parametrize("annee, mois", [(2026, 12), (2027, 1)], ids=["decembre_2026", "janvier_2027"])
def test_le_bulletin_ne_depend_pas_de_la_mise_a_jour_de_la_base(tmp_path, profil, annee, mois):
    """Décembre 2026 refait après la mise à jour, janvier 2027 fait avant elle : le
    bulletin entier, alertes et cumuls compris, est le même avec les deux bases."""
    options = _options(profil, annee, mois)
    avant = _bulletin(tmp_path, annee=annee, mois=mois, pss=BASE_2026, **options)
    apres = _bulletin(tmp_path, annee=annee, mois=mois, pss=BASE_2027, **options)
    assert avant == apres
    plein = 4005.0 if annee == 2026 else 4075.0
    assert avant["parametres"]["pss_mensuel_plein"] == plein


def _base_plafonnee(bulletin: dict) -> float:
    (ligne,) = [
        l
        for l in bulletin["structure_cotisations"]["bloc_principales"]
        if l.get("coti_id") == "vieillesse_plafonnee"
    ]
    return ligne["base"]


@pytest.mark.parametrize("forfait", [False, True], ids=["aux_heures", "au_forfait_jours"])
def test_les_tranches_de_janvier_2027_sont_coupees_a_4_075(tmp_path, forfait):
    bulletin = _bulletin(tmp_path, annee=2027, mois=1, pss=BASE_2026, forfait=forfait)
    assert _base_plafonnee(bulletin) == 4075.0
    cumuls = bulletin["cumuls"]["cumuls"]
    assert cumuls["cumul_pss_agirc_arrco"] == cumuls["cumul_tranche_1_appliquee"] == 4075.0
    assert cumuls["cumul_tranche_2_appliquee"] == 6000.0 - 4075.0
    decembre = _bulletin(tmp_path, annee=2026, mois=12, pss=BASE_2027, forfait=forfait)
    assert _base_plafonnee(decembre) == 4005.0


def test_le_plafond_reduit_part_de_4_075(tmp_path):
    partiel = _bulletin(
        tmp_path, annee=2027, mois=1, pss=BASE_2026, **_options("heures_temps_partiel", 2027, 1)
    )
    assert _base_plafonnee(partiel) == round(4075 * 21 / 35, 2)
    entree = _bulletin(
        tmp_path, annee=2027, mois=1, pss=BASE_2026, **_options("heures_entree_le_18", 2027, 1)
    )
    # Du 18 au 31 janvier : 14 jours sur 31.
    assert entree["parametres"]["pss_mensuel"] == round(4075 * 14 / 31, 2)


def test_janvier_2027_n_alerte_plus_sur_le_plafond(tmp_path):
    bulletin = _bulletin(tmp_path, annee=2027, mois=1, pss=BASE_2026)
    cles = {a.get("config_key") for a in bulletin["alertes_baremes"]}
    assert not cles & {"pss", "ij_plafonds"}


# --- Décembre 2026 refait quand TOUS les barèmes ont changé : il faut le gel ---------------


def _en_base(baremes: dict) -> dict:
    """Les barèmes assemblés, remis sous la forme des lignes de `payroll_config`."""
    lignes = {k: v for k, v in baremes.items() if k not in ("pas", "pas_historique", "conventions_collectives")}
    return {**lignes, "pas": {"baremes": baremes["pas"], "historique": baremes.get("pas_historique") or []}}


def _baremes_2027(de_2026: dict) -> dict:
    nouveaux = copy.deepcopy(de_2026)
    nouveaux["pss"] = BASE_2027
    nouveaux["smic"]["annee"] = nouveaux["reduction_generale"]["annee"] = 2027
    nouveaux["reduction_generale"]["tmin"] = 0.03
    for cotisation in nouveaux["cotisations"]["cotisations"]:
        if cotisation["id"] == "vieillesse_plafonnee":
            cotisation["patronal"] = 0.09
    return nouveaux


@pytest.mark.parametrize("forfait", [False, True], ids=["aux_heures", "au_forfait_jours"])
def test_decembre_2026_refait_en_2027_avec_le_gel_ne_bouge_pas(tmp_path, forfait):
    de_2026 = _en_base({**_baremes(), "pss": BASE_2026})
    de_2027 = _baremes_2027(de_2026)
    options = {"annee": 2026, "mois": 12, "forfait": forfait}
    paye = _bulletin(tmp_path, baremes=assembler_baremes(de_2026), **options)
    avec_gel = _bulletin(
        tmp_path, baremes=assembler_baremes({**de_2027, "baremes_figes_2026": de_2026}), **options
    )
    assert avec_gel == paye
    # Sans le gel, les taux de 2027 s'appliquent à 2026 : le code ne suffit pas.
    sans_gel = _bulletin(tmp_path, baremes=assembler_baremes(de_2027), **options)
    assert sans_gel["pied_de_page"]["cout_total_employeur"] != paye["pied_de_page"]["cout_total_employeur"]


# --- Ce qui dérive du plafond hors du bulletin ---------------------------------------------


def test_les_plafonds_d_exoneration_prennent_le_pass_de_l_annee(monkeypatch):
    from app.modules.payroll.engine import calcul_indemnites_sortie as sortie
    from app.modules.payroll.engine.exoneration_jei import plafond_annuel_etablissement

    for annee, attendu in ((2026, 5 * 48060), (2027, 5 * 48900)):
        ctx = SimpleNamespace(baremes=baremes_de_l_annee({"pss": BASE_2026}, annee), entreprise={})
        assert plafond_annuel_etablissement(ctx, annee, {}) == attendu

    # Indemnité de rupture : le PASS de l'année de la sortie.
    monkeypatch.setattr(
        "app.modules.payroll.engine.baremes_loader.charger_db_baremes", lambda _c: {"pss": BASE_2026}
    )
    monkeypatch.setattr(
        "app.modules.payroll.engine.baremes_loader.charger_conventions_collectives", lambda _c: {}
    )
    for jour, attendu in ((date(2026, 12, 31), 48060.0), (date(2027, 1, 31), 48900.0)):
        pass_annuel, _n_1, _alertes = sortie._donnees_du_regime_social({}, jour, object(), jour)
        assert pass_annuel == attendu
    # Préavis non exécuté à cheval sur l'an : la rupture prend effet en 2027.
    assert sortie._donnees_du_regime_social(
        {}, date(2026, 12, 15), object(), date(2027, 2, 15)
    ) == (48900.0, None, [])


def test_la_dsn_lit_la_meme_table():
    from app.modules.dsn_export.application import builder

    assert builder.PSS_MENSUEL_PAR_ANNEE is lc.PSS_MENSUEL_PAR_ANNEE
    # Bulletin sans plafond plein : les 14 jours du 18 au 31 janvier 2027.
    bulletin = {"parametres": {"pss_mensuel": round(4075 * 14 / 31, 2)}}
    assert builder._jours_plafond(bulletin, "2027-01", "18012027", "31012027", []) == 14


def test_les_simulations_prennent_le_plafond_du_mois_simule(monkeypatch):
    from app.modules.payroll.application import simulation_queries as sq

    recus: list[dict] = []
    monkeypatch.setattr(sq, "load_baremes", lambda: {"pss": BASE_2026})
    monkeypatch.setattr(sq, "load_company", lambda _c: {})
    monkeypatch.setattr(sq, "resolve_employee_payload", lambda *_a: {})
    monkeypatch.setattr(sq, "manual_employee_payload", lambda *_a: {})
    monkeypatch.setattr(sq, "company_to_payroll_payload", lambda *_a: {})
    monkeypatch.setattr(sq, "_apply_cc_minimum_override", lambda options, **_k: options)
    monkeypatch.setattr(sq, "_inserer_simulation", lambda _l: "s1")

    def noter(**k):
        recus.append(k["baremes"])
        return {}

    monkeypatch.setattr(sq.simulation_commands, "run_reverse_calculation", noter)
    monkeypatch.setattr(sq.simulation_commands, "creer_simulation_bulletin", noter)
    sq.run_reverse_calculation_for_company(
        company_id="c", employee_id=None, net_target=2000.0, net_type="net_a_payer",
        options={}, month=1, year=2027,
    )
    sq.create_payslip_simulation_record(
        company_id="c", created_by="u", employee_id=None, month=1, year=2027,
        scenario_name="essai", scenario_data={}, prefill_from_real=False,
    )
    assert [b["pss"]["mensuel"] for b in recus] == [4075.0, 4075.0]


# --- Lecture d'une DSN : le plafond de son année --------------------------------------------


def test_une_dsn_ne_prend_pas_un_salaire_pour_le_plafond_de_l_annee_suivante():
    from app.modules.dsn_import.domain.psc import _plafonds_du_contrat

    assert _plafonds_du_contrat(SimpleNamespace(periode_dsn="2026-11")) == (4005.0, 3925.0)
    assert _plafonds_du_contrat(SimpleNamespace(periode_dsn="2027-01")) == (4075.0, 4005.0)
    assert 4075.0 in _plafonds_du_contrat(SimpleNamespace(periode_dsn=""))
