"""L'import DSN donne à Martine les cumuls du cabinet (E2, 30/11/2026).

Une DSN synthétique de janvier à mars 2026 (trois salariés fictifs), dont les
cumuls sont calculés à la main ci-dessous, au centime ; le solde d'ouverture
posé en base avec la bascule ; le premier bulletin d'avril qui enchaîne dessus,
dans les deux générateurs ; les garde-fous (société déjà basculée, bulletins
existants, réimport, mois manquant).
"""

from __future__ import annotations

import copy
from datetime import date

import pytest

from app.modules.dsn_import.application import reprise_des_cumuls as reprise
from app.modules.dsn_import.application.cumuls import plan_cumul_items
from app.modules.dsn_import.application.ouverture_dsn import (
    Reglages,
    construire_l_ouverture,
    mois_manquants,
)
from app.modules.dsn_import.domain.parser import parse_dsn_files
from tests.unit.base_en_memoire import BaseEnMemoire
from tests.unit.dsn_import.dsn_synthetique import (
    SIREN_A,
    Paie,
    Salarie,
    dsn,
    nir_fictif,
)
from tests.unit.payroll.profils_salaries import banc  # noqa: F401

SOCIETE = "societe-reprise"
E1 = Salarie(nir_fictif("1850375000001"), "UN", "Paul")  # heures, HS, réduction
E2 = Salarie(nir_fictif("2800575000002"), "DEUX", "Lea", statut="04")  # au-dessus du plafond
E3 = Salarie(nir_fictif("1950675000003"), "TROIS", "Hugo", date_debut="16022026")  # entré le 16/02

JANVIER = [
    (E1, Paie(2500.00, 1980.50, 49.51, heures=160.33, smic=1823.03, rg_018=-300.12, rg_106=-50.01,
              hs=[("017", 8.66, 155.88)], net_hs_exo=145.40)),
    (E2, Paie(5000.00, 3890.00, 291.75, base_02=4005.00)),
]
FEVRIER = [
    (E1, Paie(2412.40, 1911.27, 47.78, smic=1823.03, rg_018=-310.55, rg_106=-51.73)),
    (E2, Paie(7000.00, 5446.00, 408.45, base_02=4005.00)),
    (E3, Paie(1300.00, 1030.00, 0.0, heures=91.00, jours_plafond=13, smic=1093.82,
              rg_018=-350.00, rg_106=-58.40)),
]
MARS = [
    (E1, Paie(2650.10, 2099.91, 52.00, heures=168.00, smic=1823.03, rg_018=-280.40, rg_106=-46.70,
              hs=[("018", 16.33, 293.94)], net_hs_exo=274.18)),
    (E2, Paie(5000.00, 3890.00, 291.75, base_02=4005.00)),
    (E3, Paie(2050.00, 1625.00, 0.0, smic=1823.03, rg_018=-560.00, rg_106=-93.45)),
]
REGLAGES = Reglages(smic_horaire=12.02, pss_mensuel=4005.0, debut_periode_conges=6)


def _cumul_items(*mois: tuple[int, list]) -> list[dict]:
    fichiers = [(f"dsn-{m:02d}.dsn", dsn(SIREN_A, "00010", 2026, m, salaries)) for m, salaries in mois]
    return plan_cumul_items(parse_dsn_files(fichiers))


def _groupe(*mois: tuple[int, list]) -> dict:
    return reprise.regrouper(_cumul_items(*mois), lambda _siret: SOCIETE)[SOCIETE]


def _ouverture(salarie: Salarie, reglages: Reglages = REGLAGES) -> dict:
    groupe = _groupe((1, JANVIER), (2, FEVRIER), (3, MARS))
    return construire_l_ouverture(
        groupe["salaries"][salarie.nir],
        bascule="2026-03",
        mois_du_lot=reprise._mois_du_salarie(groupe, salarie.nir),
        reglages=reglages,
        lot_id="lot-1",
    ).document


# --- Les cumuls, à la main -------------------------------------------------------


def test_ouverture_au_centime_salarie_en_heures_avec_heures_sup_et_reduction():
    # brut 2 500,00 + 2 412,40 + 2 650,10 = 7 562,50 ; net imposable 1 980,50 + 1 911,27
    # + 2 099,91 = 5 991,68 ; PAS 49,51 + 47,78 + 52,00 = 149,29 ; heures 160,33 + 151,67
    # + 168,00 = 480,00 ; HS 8,66 + 16,33 = 24,99 h pour 155,88 + 293,94 = 449,82 € ; net
    # des HS exonérées 145,40 + 274,18 = 419,58 ; réduction −(300,12 + 50,01 + 310,55
    # + 51,73 + 280,40 + 46,70) = −1 039,51 ; SMIC retenu 3 × 1 823,03 = 5 469,09, soit
    # 5 469,09 / 12,02 = 454,9992 h : 480,00 − 454,9992 = 25,0008 h hors de la base ;
    # plafond 3 × 4 005,00 = 12 015,00 ; tranche 1 déclarée (base 02) 7 562,50, tranche 2 0.
    document = _ouverture(E1)
    assert document["periode"] == {"annee_en_cours": 2026, "dernier_mois_calcule": 3}
    assert document["cumuls"] == {
        "brut_total": 7562.50,
        "brut_annee_civile": 7562.50,
        "net_imposable": 5991.68,
        "impot_preleve_a_la_source": 149.29,
        "heures_remunerees": 480.00,
        "heures_supplementaires_remunerees": 24.99,
        "montant_hs_remunerees": 449.82,
        "montant_net_hs_exonerees_cumul": 419.58,
        "hs_exonerees_ir_cumul": 419.58,
        "reduction_generale_patronale": -1039.51,
        "heures_hors_reduction_generale": 25.0008,
        "cumul_brut_agirc_arrco": 7562.50,
        "cumul_pss_agirc_arrco": 12015.00,
        "cumul_tranche_1_appliquee": 7562.50,
        "cumul_tranche_2_appliquee": 0.0,
    }
    assert document["reprise"]["source"] == "DSN importées"
    assert document["reprise"]["mois_repris"] == [1, 2, 3]
    # La période des congés a commencé en juin 2025 : sans ces DSN, pas de base inventée.
    assert "brut_reference_n_1" not in document["cumuls"]
    assert "juin 2025" in document["reprise"]["a_verifier"][0]


def test_ouverture_au_centime_salarie_au_dessus_du_plafond():
    # brut 5 000 + 7 000 + 5 000 = 17 000,00 ; net 3 890 + 5 446 + 3 890 = 13 226,00 ;
    # PAS 291,75 + 408,45 + 291,75 = 991,95 ; heures 3 × 151,67 = 455,01 ; plafond : l'assiette
    # plafonnée (4 005,00 < brut) chaque mois, 12 015,00 = tranche 1 ; tranche 2 :
    # min(17 000, 8 × 12 015) − 12 015 = 4 985,00 ; aucune réduction, aucune clé d'heures.
    cumuls = _ouverture(E2)["cumuls"]
    assert cumuls["brut_total"] == 17000.00
    assert cumuls["net_imposable"] == 13226.00
    assert cumuls["impot_preleve_a_la_source"] == 991.95
    assert cumuls["heures_remunerees"] == 455.01
    assert cumuls["reduction_generale_patronale"] == 0.0
    assert "heures_hors_reduction_generale" not in cumuls
    assert cumuls["cumul_pss_agirc_arrco"] == 12015.00
    assert cumuls["cumul_tranche_1_appliquee"] == 12015.00
    assert cumuls["cumul_tranche_2_appliquee"] == 4985.00


def test_ouverture_au_centime_salarie_entre_en_cours_d_annee():
    # Entré le 16/02 : février et mars seulement. brut 1 300 + 2 050 = 3 350,00 ; net
    # 1 030 + 1 625 = 2 655,00 ; heures 91,00 + 151,67 = 242,67 ; réduction −(350,00 + 58,40
    # + 560,00 + 93,45) = −1 061,85 ; SMIC 1 093,82 + 1 823,03 = 2 916,85, soit 242,6664 h :
    # 0,0036 h hors de la base (sans elle, 12,02 × 242,67 = 2 916,89, 4 centimes de trop) ;
    # plafond de février au prorata de 13 jours sur 28 : 4 005 × 13 / 28 = 1 859,46, plus
    # 4 005,00 en mars = 5 864,46 ; congés : la période commence à son entrée, février et
    # mars sont là, 3 350,00 sur la période du 01/06/2025 au 31/05/2026.
    document = _ouverture(E3)
    cumuls = document["cumuls"]
    assert cumuls["brut_total"] == 3350.00
    assert cumuls["net_imposable"] == 2655.00
    assert cumuls["impot_preleve_a_la_source"] == 0.0
    assert cumuls["heures_remunerees"] == 242.67
    assert cumuls["reduction_generale_patronale"] == -1061.85
    assert cumuls["heures_hors_reduction_generale"] == 0.0036
    assert round(12.02 * (242.67 - 0.0036), 2) == 2916.85
    assert cumuls["cumul_pss_agirc_arrco"] == 5864.46
    assert cumuls["cumul_tranche_1_appliquee"] == 3350.00
    assert cumuls["brut_reference_n_1"] == 3350.00
    assert cumuls["brut_reference_period_start"] == "2025-06-01"
    assert cumuls["brut_reference_period_end"] == "2026-05-31"
    assert document["reprise"]["mois_repris"] == [2, 3]
    assert document["reprise"]["contrat_en_cours_depuis"] == "2026-02-16"


def test_un_mois_manquant_dans_l_annee_se_dit_et_rien_n_est_invente():
    groupe = _groupe((1, JANVIER), (3, MARS))
    assert mois_manquants("2026-03", [None], reprise._mois_du_groupe(groupe)) == ["2026-02"]
    # Entré le 16/02 : janvier ne lui manque pas, février si.
    assert mois_manquants("2026-03", ["2026-02-16"], {"2026-01", "2026-03"}) == ["2026-02"]
    assert mois_manquants("2026-03", ["2026-03-01"], {"2026-03"}) == []


# --- En base : garde-fous, idempotence -----------------------------------------


@pytest.fixture
def base() -> BaseEnMemoire:
    return BaseEnMemoire(
        {
            "companies": [{"id": SOCIETE, "company_name": "Société fictive"}],
            "employees": [
                {"id": f"fiche-{i}", "company_id": SOCIETE, "nir": s.nir}
                for i, s in enumerate((E1, E2, E3), start=1)
            ],
            "employee_schedules": [
                # Une ligne de planning du mois de bascule : la reprise n'y touche qu'aux cumuls.
                {"employee_id": "fiche-1", "company_id": SOCIETE, "year": 2026, "month": 3,
                 "planned_calendar": {"calendrier_prevu": []}, "cumuls": None},
            ],
            "payslips": [],
            "company_payroll_takeover": [],
        }
    )


def _trouver(base: BaseEnMemoire):
    def trouver(company_id: str, nir: str):
        lignes = base.lignes("employees", company_id=company_id, nir=nir)
        return lignes[0] if lignes else None

    return trouver


def _poser(base: BaseEnMemoire, groupe: dict) -> dict:
    return reprise.poser_la_reprise(
        SOCIETE, groupe, trouver_salarie=_trouver(base), lot_id="lot-1", user_id="rh-1",
        client=base, reglages=REGLAGES,
    )


def test_la_reprise_pose_les_ouvertures_puis_la_bascule(base):
    rapport = _poser(base, _groupe((1, JANVIER), (2, FEVRIER), (3, MARS)))
    assert rapport["etat"] == reprise.POSEE
    assert rapport["salaries"] == 3
    assert "avril 2026" in rapport["message"]
    ligne = base.ligne("employee_schedules", employee_id="fiche-1", year=2026, month=3)
    assert ligne["planned_calendar"] == {"calendrier_prevu": []}
    # Exactement ce que le générateur relira au mois suivant (`.select("cumuls")`).
    assert ligne["cumuls"] == _ouverture(E1)
    for fiche, salarie in (("fiche-2", E2), ("fiche-3", E3)):
        assert base.ligne("employee_schedules", employee_id=fiche, year=2026, month=3)["cumuls"] == _ouverture(salarie)
    bascule = base.ligne("company_payroll_takeover", company_id=SOCIETE)
    assert (bascule["cutoff_year"], bascule["cutoff_month"], bascule["source"]) == (2026, 3, "dsn")
    assert bascule["created_by"] == "rh-1"


def test_reimporter_le_meme_fichier_ne_double_rien(base):
    groupe = _groupe((1, JANVIER), (2, FEVRIER), (3, MARS))
    _poser(base, groupe)
    avant = copy.deepcopy(base.tables)
    rapport = _poser(base, copy.deepcopy(groupe))
    assert rapport["etat"] == reprise.BASCULE_EXISTANTE
    assert "03/2026" in rapport["message"]
    assert base.tables == avant


def test_societe_deja_basculee_intouchee(base):
    base.tables["company_payroll_takeover"].append(
        {"company_id": SOCIETE, "cutoff_year": 2026, "cutoff_month": 8, "source": "bulletins"}
    )
    base.tables["employee_schedules"].append(
        {"employee_id": "fiche-2", "company_id": SOCIETE, "year": 2026, "month": 8,
         "cumuls": {"cumuls": {"brut_total": 1.0}, "reprise": {"logiciel_precedent": "Quadra"}}}
    )
    avant = copy.deepcopy(base.tables)
    rapport = _poser(base, _groupe((1, JANVIER), (2, FEVRIER), (3, MARS)))
    assert rapport["etat"] == reprise.BASCULE_EXISTANTE
    assert "08/2026" in rapport["message"]
    assert base.tables == avant


def test_societe_avec_des_bulletins_intouchee(base):
    base.tables["payslips"].append({"id": "b1", "company_id": SOCIETE, "year": 2026, "month": 2})
    avant = copy.deepcopy(base.tables)
    rapport = _poser(base, _groupe((1, JANVIER), (2, FEVRIER), (3, MARS)))
    assert rapport["etat"] == reprise.BULLETINS_EXISTANTS
    assert base.tables == avant


def test_des_cumuls_d_une_autre_reprise_ne_sont_pas_remplaces(base):
    base.tables["employee_schedules"][0]["cumuls"] = {"cumuls": {"brut_total": 9.0}}
    avant = copy.deepcopy(base.tables)
    rapport = _poser(base, _groupe((1, JANVIER), (2, FEVRIER), (3, MARS)))
    assert rapport["etat"] == reprise.CUMULS_EXISTANTS
    assert base.tables == avant


def test_import_partiel_rien_n_est_pose_et_l_ecran_le_dit(base):
    avant = copy.deepcopy(base.tables)
    rapport = _poser(base, _groupe((1, JANVIER), (3, MARS)))
    assert rapport["etat"] == reprise.PARTIELLE
    assert rapport["mois_manquants"] == ["2026-02"]
    assert "Il manque les DSN de février 2026" in rapport["message"]
    assert "de janvier 2026 à mars 2026" in rapport["message"]
    assert base.tables == avant


def test_une_bascule_qui_ne_s_ecrit_pas_retire_les_ouvertures(base, monkeypatch):
    vraie_table = base.table

    def table(nom):
        requete = vraie_table(nom)
        if nom == "company_payroll_takeover":
            requete.insert = lambda _v: (_ for _ in ()).throw(RuntimeError("unicité"))
        return requete

    monkeypatch.setattr(base, "table", table)
    rapport = _poser(base, _groupe((1, JANVIER), (2, FEVRIER), (3, MARS)))
    assert rapport["etat"] == reprise.ECHEC
    assert all(not l.get("cumuls") for l in base.tables["employee_schedules"])
    assert base.tables["company_payroll_takeover"] == []


def test_l_apercu_annonce_la_reprise_en_une_phrase(base):
    items = _cumul_items((1, JANVIER), (2, FEVRIER), (3, MARS))
    projection = reprise.projeter(
        items, {"12345678200010": SOCIETE}, client=base, aujourd_hui=date(2026, 4, 10)
    )
    assert [p["etat"] for p in projection] == [reprise.A_POSER]
    assert "fin mars 2026 pour 3 salarié(s)" in projection[0]["message"]
    assert "dès avril 2026" in projection[0]["message"]
    assert "déposez-les" not in projection[0]["message"]
    # En novembre, mars est loin : l'aperçu demande les mois suivants avant de poser.
    tard = reprise.projeter(items, {"12345678200010": SOCIETE}, client=base, aujourd_hui=date(2026, 11, 30))
    assert "Si l'ancien logiciel a payé les mois après mars 2026, déposez-les" in tard[0]["message"]
    partiel = reprise.projeter(
        _cumul_items((1, JANVIER), (3, MARS)), {"12345678200010": None}, client=base,
        aujourd_hui=date(2026, 4, 10),
    )
    assert partiel[0]["etat"] == reprise.PARTIELLE and partiel[0]["company_id"] is None


def test_un_apercu_d_avant_la_reprise_demande_de_redeposer(base):
    items = _cumul_items((1, JANVIER), (2, FEVRIER), (3, MARS))
    for it in items:
        it["mapped_payload"].pop("totaux_reprise")
    groupe = reprise.regrouper(items, lambda _s: SOCIETE)[SOCIETE]
    rapport = _poser(base, groupe)
    assert rapport["etat"] == reprise.APERCU_A_REFAIRE
    assert base.tables["company_payroll_takeover"] == []


# --- Le premier bulletin après la bascule, dans les deux générateurs -------------


def _smic_du_banc() -> float:
    from types import SimpleNamespace

    from app.modules.payroll.engine.calcul_reduction_generale import (
        _smic_horaire_de_reference,
    )
    from tests.unit.payslips.test_theoreme_chemin_complet import _baremes_de_paie

    return _smic_horaire_de_reference(
        SimpleNamespace(baremes=_baremes_de_paie(), year=2026, alertes_baremes=[])
    )


def _avec_la_bascule(banc) -> None:  # noqa: F811
    banc.base.tables["company_payroll_takeover"] = [
        {"company_id": "societe-profils", "cutoff_year": 2026, "cutoff_month": 3, "source": "dsn"}
    ]


def _ligne_reduction(donnees: dict) -> dict:
    bloc = donnees["structure_cotisations"]["bloc_allegements"]
    lignes = bloc if isinstance(bloc, list) else bloc.get("lignes", [])
    return next(l for l in lignes if "générale" in str(l.get("libelle")))


def test_le_premier_bulletin_en_heures_enchaine_sur_l_ouverture(banc):  # noqa: F811
    from app.modules.payroll.engine.calcul_reduction_generale import (
        calculer_coefficient_rgdu,
    )

    smic = _smic_du_banc()
    ouverture = _ouverture(E1, Reglages(smic_horaire=smic, pss_mensuel=4005.0))
    _avec_la_bascule(banc)
    avril = banc.generer("heures", annee=2026, mois=4, cumuls_precedents=copy.deepcopy(ouverture))
    depart = ouverture["cumuls"]
    cumuls = avril["cumuls"]["cumuls"]
    brut = float(avril["salaire_brut"])
    assert cumuls["brut_total"] == round(depart["brut_total"] + brut, 2)
    assert cumuls["net_imposable"] == round(
        depart["net_imposable"] + avril["synthese_net"]["net_imposable"], 2
    )
    assert cumuls["impot_preleve_a_la_source"] == depart["impot_preleve_a_la_source"]  # taux 0
    assert cumuls["heures_remunerees"] == round(depart["heures_remunerees"] + 151.67, 2)
    assert cumuls["montant_net_hs_exonerees_cumul"] == 419.58
    assert cumuls["cumul_pss_agirc_arrco"] == 16020.00
    assert cumuls["cumul_tranche_1_appliquee"] == round(depart["cumul_tranche_1_appliquee"] + brut, 2)
    # Réduction : la régularisation repart du SMIC retenu par le cabinet (5 469,09 €)
    # plus celui d'avril, et de la réduction qu'il a déjà appliquée (1 039,51 €).
    smic_cumule = round(smic * (cumuls["heures_remunerees"] - depart["heures_hors_reduction_generale"]), 2)
    assert smic_cumule == round(5469.09 + round(smic * 151.67, 2), 2)
    coefficient, _ = calculer_coefficient_rgdu(
        cumuls["brut_total"], smic_cumule, tmin=0.02, tdelta=0.3781, p=1.75
    )
    due = round(cumuls["brut_total"] * coefficient, 2)
    ligne = _ligne_reduction(avril)
    assert ligne["montant_patronal"] == -round(due - 1039.51, 2)
    assert cumuls["reduction_generale_patronale"] == -due
    # Sans l'ouverture, le même mois part de zéro : ce n'est pas le même bulletin.
    a_zero = banc.generer("heures", annee=2026, mois=4)
    assert a_zero["cumuls"]["cumuls"]["brut_total"] == brut
    assert _ligne_reduction(a_zero)["montant_patronal"] != ligne["montant_patronal"]


def test_le_premier_bulletin_au_forfait_jours_enchaine_sur_l_ouverture(banc):  # noqa: F811
    # Un cadre payé 3 000 € de janvier à mars, sous le plafond : 9 000 € de brut,
    # 12 015 € de plafond, tranche 2 nulle. En avril (4 200 €, au-dessus du plafond du
    # mois), la tranche 2 se calcule sur l'année : min(13 200, 8 × 16 020) − 16 020 < 0,
    # donc rien ; partie de zéro, elle aurait pris 4 200 − 4 005 = 195 €.
    cadre = Salarie(nir_fictif("1820275000004"), "QUATRE", "Rose", statut="04")
    mois = [(m, [(cadre, Paie(3000.00, 2340.00, 0.0, smic=1823.03, rg_018=-60.00, rg_106=-10.00))])
            for m in (1, 2, 3)]
    groupe = _groupe(*mois)
    ouverture = construire_l_ouverture(
        groupe["salaries"][cadre.nir], bascule="2026-03", mois_du_lot=reprise._mois_du_salarie(groupe, cadre.nir),
        reglages=Reglages(smic_horaire=_smic_du_banc(), pss_mensuel=4005.0),
    ).document
    assert ouverture["cumuls"]["cumul_tranche_2_appliquee"] == 0.0
    assert ouverture["cumuls"]["cumul_pss_agirc_arrco"] == 12015.00
    _avec_la_bascule(banc)
    avril = banc.generer("forfait_jours", annee=2026, mois=4, cumuls_precedents=copy.deepcopy(ouverture))
    cumuls = avril["cumuls"]["cumuls"]
    brut = float(avril["salaire_brut"])
    assert brut > 4005.0
    assert cumuls["brut_total"] == round(9000.00 + brut, 2)
    assert cumuls["net_imposable"] == round(7020.00 + avril["synthese_net"]["net_imposable"], 2)
    assert cumuls["cumul_pss_agirc_arrco"] == 16020.00
    assert cumuls["cumul_tranche_2_appliquee"] == round(max(0.0, 9000.00 + brut - 16020.00), 2)
    assert cumuls["cumul_tranche_1_appliquee"] == round(min(9000.00 + brut, 16020.00), 2)
    assert cumuls["reduction_generale_patronale"] <= 0
    a_zero = banc.generer("forfait_jours", annee=2026, mois=4)
    assert a_zero["cumuls"]["cumuls"]["cumul_tranche_2_appliquee"] == round(brut - 4005.00, 2)


# --- À la validation d'un import -------------------------------------------------


@pytest.fixture
def validation(base, monkeypatch):
    """La validation d'un lot rattaché à la société, sur la base en mémoire."""
    import sys

    from app.modules.dsn_import.application import commit

    for module in list(sys.modules.values()):
        if module is not None and getattr(module, "__name__", "").startswith("app.") and getattr(
            module, "get_supabase_admin_client", None
        ) is not None:
            monkeypatch.setattr(module, "get_supabase_admin_client", lambda: base, raising=False)
    monkeypatch.setattr(commit, "_commit_cumul", lambda *_a, **_k: None)  # disque
    monkeypatch.setattr(commit, "_apres_validation", lambda *_a, **_k: None)
    monkeypatch.setattr(reprise, "reglages_de_l_annee", lambda *_a, **_k: REGLAGES)
    items = _cumul_items((1, JANVIER), (2, FEVRIER), (3, MARS))
    base.tables["dsn_import_batches"] = [
        {"id": "lot-1", "uploaded_by": "u", "status": "committing", "summary": {"import_mode": "onboarding"}}
    ]
    base.tables["dsn_import_items"] = [
        {"id": f"i{n}", "batch_id": "lot-1", "status": "pending", **it} for n, it in enumerate(items)
    ]
    return commit


def test_la_validation_reprend_les_cumuls_et_le_rapport_le_dit(base, validation):
    rapport = validation.commit_batch("lot-1", target_company_id=SOCIETE, reprendre_les_cumuls=True)
    assert [r["etat"] for r in rapport["reprise_des_cumuls"]] == [reprise.POSEE]
    assert base.ligne("company_payroll_takeover", company_id=SOCIETE)["cutoff_month"] == 3
    lot = base.ligne("dsn_import_batches", id="lot-1")
    assert lot["status"] == "committed"
    assert lot["summary"]["commit_report"]["reprise_des_cumuls"][0]["etat"] == reprise.POSEE


def test_sans_le_demander_la_validation_ne_pose_aucune_reprise(base, validation):
    # Un import de suivi (la paie reste au cabinet) ne fige ni les mois ni la couverture.
    rapport = validation.commit_batch("lot-1", target_company_id=SOCIETE)
    assert rapport["reprise_des_cumuls"][0]["etat"] == reprise.NON_DEMANDEE
    assert base.tables["company_payroll_takeover"] == []
    assert all(not l.get("cumuls") for l in base.tables["employee_schedules"])


def test_le_rh_reprend_les_cumuls_de_sa_societe_quand_il_le_demande(base, validation):
    from app.modules.dsn_import.application.perimetre import PerimetreImport

    perimetre = PerimetreImport(user_id="rh", societes=frozenset({SOCIETE}), societe_active=SOCIETE)
    rapport = validation.commit_batch(
        "lot-1", target_company_id=SOCIETE, perimetre=perimetre, reprendre_les_cumuls=True
    )
    assert rapport["reprise_des_cumuls"][0]["etat"] == reprise.POSEE


def _groupe_avec_types(*fichiers: tuple[int, list, str]) -> dict:
    lot = [(f"dsn-{n}.dsn", dsn(SIREN_A, "00010", 2026, m, salaries, type_declaration=t))
           for n, (m, salaries, t) in enumerate(fichiers)]
    items = plan_cumul_items(parse_dsn_files(lot))
    return reprise.regrouper(items, lambda _siret: SOCIETE)[SOCIETE]


JANVIER_CORRIGE = [(E1, Paie(2600.00, 2060.50, 51.51, heures=160.33, smic=1823.03,
                             rg_018=-290.12, rg_106=-48.01))]


def test_une_dsn_annule_et_remplace_l_emporte_sur_l_originale(base):
    # Déposée avec l'originale (type 01), la DSN « annule et remplace » (type 03)
    # compte seule : 2 600,00 + 2 412,40 + 2 650,10 = 7 662,50 (et non 10 162,50).
    groupe = _groupe_avec_types(
        (1, JANVIER, "01"), (1, JANVIER_CORRIGE, "03"), (2, FEVRIER, "01"), (3, MARS, "01")
    )
    cumuls = construire_l_ouverture(
        groupe["salaries"][E1.nir], bascule="2026-03",
        mois_du_lot=reprise._mois_du_salarie(groupe, E1.nir), reglages=REGLAGES,
    ).document["cumuls"]
    assert cumuls["brut_total"] == 7662.50
    assert cumuls["net_imposable"] == round(2060.50 + 1911.27 + 2099.91, 2)
    # Le même fichier déposé deux fois ne compte qu'une fois.
    deux_fois = _groupe_avec_types(
        (1, JANVIER, "01"), (1, JANVIER, "01"), (2, FEVRIER, "01"), (3, MARS, "01")
    )
    assert deux_fois["doublons"] == set()
    assert deux_fois["salaries"][E1.nir]["2026-01"]["brut"] == 2500.00


def test_deux_dsn_differentes_pour_un_mois_rien_n_est_devine(base):
    groupe = _groupe_avec_types(
        (1, JANVIER, "01"), (1, JANVIER_CORRIGE, "01"), (2, FEVRIER, "01"), (3, MARS, "01")
    )
    avant = copy.deepcopy(base.tables)
    rapport = _poser(base, groupe)
    assert rapport["etat"] == reprise.DOUBLONS
    assert "Deux DSN différentes pour janvier 2026" in rapport["message"]
    assert base.tables == avant


def test_un_salarie_sans_fiche_empeche_de_poser_la_bascule(base):
    base.tables["employees"] = [e for e in base.tables["employees"] if e["id"] != "fiche-3"]
    avant = copy.deepcopy(base.tables)
    rapport = _poser(base, _groupe((1, JANVIER), (2, FEVRIER), (3, MARS)))
    assert rapport["etat"] == reprise.SANS_FICHE
    assert "1 salarié(s) payé(s) en mars 2026 n'ont pas de fiche" in rapport["message"]
    assert base.tables == avant


def test_un_etablissement_sans_ses_mois_manque_meme_si_l_autre_les_a(base):
    # Deux établissements rattachés à la même société : le premier de janvier à
    # mars, le second seulement en mars. Ses salariés n'ont pas janvier ni février.
    second = Salarie(nir_fictif("1770575000005"), "CINQ", "Ines")
    lot = [(f"a-{m}.dsn", dsn(SIREN_A, "00010", 2026, m, sal)) for m, sal in ((1, JANVIER), (2, FEVRIER), (3, MARS))]
    lot.append(("b-3.dsn", dsn(SIREN_A, "00028", 2026, 3, [(second, Paie(2000.00, 1560.00))])))
    groupe = reprise.regrouper(plan_cumul_items(parse_dsn_files(lot)), lambda _s: SOCIETE)[SOCIETE]
    assert reprise._manquants(groupe, "2026-03") == ["2026-01", "2026-02"]
    rapport = _poser(base, groupe)
    assert rapport["etat"] == reprise.PARTIELLE


@pytest.mark.parametrize("code", ["904", "905", "906"])
def test_la_prime_de_partage_de_la_valeur_entre_dans_l_ouverture(code):
    from app.modules.dsn_export.domain.agregats import CODES_PRIME_PARTAGE_VALEUR
    from app.modules.dsn_import.application.ouverture_dsn import totaux_du_mois

    # Mêmes types du bloc 52 que l'export de Martine.
    assert code in CODES_PRIME_PARTAGE_VALEUR
    fichier = dsn(SIREN_A, "00010", 2026, 1, [(E1, Paie(2500.00, 1980.50))])
    # Une PPV de 1 000 € (bloc 52), ajoutée au versement.
    texte = fichier.decode().replace(
        "S21.G00.51.001", f"S21.G00.52.001,'{code}'\nS21.G00.52.002,'1000.00'\nS21.G00.51.001", 1
    )
    ind = parse_dsn_files([("a.dsn", texte.encode())]).files[0].etablissement.individus[0]
    assert totaux_du_mois(ind)["ppv"] == 1000.00
    ouverture = construire_l_ouverture(
        {"2026-01": totaux_du_mois(ind)}, bascule="2026-01", mois_du_lot={"2026-01"}, reglages=REGLAGES
    ).document["cumuls"]
    assert ouverture["ppv_annee_civile"] == 1000.00



# --- Rapport d'une validation sans reprise, établissement écarté ------------------


def test_sans_reprise_le_rapport_dit_la_vraie_raison(base, validation):
    # La case n'a jamais été proposée (février manque) : le rapport le dit, il ne
    # parle pas d'une case non cochée.
    items = _cumul_items((1, JANVIER), (3, MARS))
    base.tables["dsn_import_items"] = [
        {"id": f"j{n}", "batch_id": "lot-1", "status": "pending", **it} for n, it in enumerate(items)
    ]
    rapport = validation.commit_batch("lot-1", target_company_id=SOCIETE)
    ligne = rapport["reprise_des_cumuls"][0]
    assert ligne["etat"] == reprise.PARTIELLE
    assert "Il manque les DSN de février 2026" in ligne["message"]
    assert base.tables["company_payroll_takeover"] == []


def test_un_etablissement_ecarte_dont_la_societe_existe_est_repris_par_son_siret(base, validation):
    # Aucun élément « établissement » validé (écarté à l'aperçu), pas de rattachement :
    # la société existe par son SIRET, ses salariés y sont, ses cumuls aussi.
    base.ligne("companies", id=SOCIETE)["siret"] = "12345678200010"
    rapport = validation.commit_batch("lot-1", reprendre_les_cumuls=True)
    assert [(r["company_id"], r["etat"]) for r in rapport["reprise_des_cumuls"]] == [(SOCIETE, reprise.POSEE)]


def test_un_etablissement_sans_societe_a_sa_ligne_au_rapport(base, validation):
    rapport = validation.commit_batch("lot-1", reprendre_les_cumuls=True)
    ligne = rapport["reprise_des_cumuls"][0]
    assert ligne["etat"] == reprise.SANS_SOCIETE
    assert "123 456 782 00010" in ligne["message"]
    assert base.tables["company_payroll_takeover"] == []
