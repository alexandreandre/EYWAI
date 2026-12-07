"""Mi-temps thérapeutique : le bulletin entier, générateur et moteur, sur des barèmes figés.

Relecture du 06/12/2026 : un mois entier de mi-temps thérapeutique n'avait aucun jour
« couvert » au planning (les jours du mi-temps sont des jours d'arrêt) ; le moteur
prenait le mois pour une absence intégrale et retenait tout le salaire (« Complément
retenue absence intégrale du mois »), heures faites comprises.

Ici rien n'est doublé du calcul : la base est en mémoire, le moteur des heures
(`run_payslip_generation_heures`) et celui du forfait jours tournent pour de vrai,
sur les barèmes figés. Salarié fictif, société fictive.
"""

from __future__ import annotations

import calendar
import copy
import sys
from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.payroll.documents import payslip_generator as pg
from app.modules.payroll.documents import payslip_generator_forfait as pgf
from app.modules.payroll.documents import payslip_run_forfait, payslip_run_heures
from app.modules.payroll.documents.bac_a_sable import BacASable
from app.modules.schedules.infrastructure.arrets_valides import arrets_valides_reader
from tests.unit.base_en_memoire import BaseEnMemoire
from tests.unit.payroll.test_annee_des_baremes import _baremes

pytestmark = pytest.mark.unit

ANNEE, MOIS = 2026, 11
SOCIETE, EMP = "societe-tpt", "salarie-tpt"
#: 35 h, 15 € de l'heure sur 151,67 h.
SALAIRE = 2275.05
TPT = "mi_temps_therapeutique"
FERIE = 11  # mercredi 11 novembre, compris dans l'arrêt
_RUN_HEURES = payslip_run_heures.run_payslip_generation_heures
_RUN_FORFAIT = payslip_run_forfait.run_payslip_generation_forfait


def _jours(mois: int):
    for j in range(1, calendar.monthrange(ANNEE, mois)[1] + 1):
        yield date(ANNEE, mois, j)


def _calendriers(mois: int, *, forfait: bool, faites: float | None) -> tuple[dict, dict]:
    """Novembre : chaque jour ouvré en mi-temps thérapeutique (le férié reste férié,
    la validation d'un arrêt ne le retype pas), `faites` heures (ou 1 au forfait) au
    réel. Octobre et décembre : travail plein."""
    prevu, reel = [], []
    unite = 1.0 if forfait else 7.0
    for d in _jours(mois):
        ouvre = d.weekday() < 5
        if not ouvre:
            prevu.append({"jour": d.day, "type": "weekend", "heures_prevues": 0.0})
            continue
        if mois == MOIS and d.day == FERIE:
            prevu.append({"jour": d.day, "type": "ferie", "heures_prevues": 0.0})
            continue
        if mois == MOIS:
            prevu.append({
                "jour": d.day, "type": "arret_maladie", "heures_prevues": 0.0, "arret_type": TPT,
                "subrogation_active": False,
                "date_debut_arret_reel": "2026-11-01", "date_fin_arret_reel": "2026-11-30",
                "entree_avant_absence": {"type": "travail", "heures_prevues": unite},
            })
            if faites is not None:
                reel.append({"jour": d.day, "type": "travail", "heures_faites": faites})
        else:
            prevu.append({"jour": d.day, "type": "travail", "heures_prevues": unite})
            reel.append({"jour": d.day, "type": "travail", "heures_faites": unite})
    return {"calendrier_prevu": prevu}, {"calendrier_reel": reel}


ARRET = {
    "id": "arret-tpt",
    "employee_id": EMP,
    "company_id": SOCIETE,
    "type": "arret_maladie",
    "arret_type": TPT,
    "status": "validated",
    "subrogation_active": False,
    "selected_days": [d.isoformat() for d in _jours(MOIS)],
}


def _base(*, forfait: bool, faites: float | None, reglages: dict | None = None) -> BaseEnMemoire:
    fiche = {
        "id": EMP, "company_id": SOCIETE, "first_name": "Prenom", "last_name": "Fictif",
        "employee_folder_name": "fictif_tpt", "hire_date": "2020-01-06", "statut": "Non-Cadre",
        "contract_type": "CDI", "duree_hebdomadaire": 35, "salaire_de_base": {"valeur": SALAIRE},
        "is_forfait_jour": False, "adresse": {"code_postal": "39100"},
    }
    if forfait:
        fiche.update(is_forfait_jour=True, statut="Cadre", duree_hebdomadaire=None)
    return BaseEnMemoire({
        "employees": [fiche],
        "companies": [{
            "id": SOCIETE, "company_name": "Societe Fictive", "siret": "12345678900015",
            "settings": {"effectif_seuils": {str(ANNEE): 12}},
        }],
        "company_maintenance_settings": [{"company_id": SOCIETE, **reglages}] if reglages else [],
        "employee_schedules": [
            {
                "employee_id": EMP, "company_id": SOCIETE, "year": ANNEE, "month": m,
                "planned_calendar": _calendriers(m, forfait=forfait, faites=faites)[0],
                "actual_hours": _calendriers(m, forfait=forfait, faites=faites)[1],
            }
            for m in (10, 11, 12)
        ],
        "absence_requests": [dict(ARRET)],
        "payslips": [],
        "monthly_inputs": [],
    })


@pytest.fixture
def calcul(monkeypatch):
    from app.modules.modulation.application import reference_resolution
    from app.modules.payroll.application import arrets_reportes, periode_variables_service
    from app.modules.planning.application import shift_payroll_aggregation
    from app.modules.planning.infrastructure.repository import planning_repository

    baremes = _baremes()
    monkeypatch.setattr(
        payslip_run_heures, "run_payslip_generation_heures",
        lambda *a, **k: _RUN_HEURES(*a, **{**k, "baremes_override": copy.deepcopy(baremes)}),
    )
    monkeypatch.setattr(
        payslip_run_forfait, "run_payslip_generation_forfait",
        lambda *a, **k: _RUN_FORFAIT(*a, **{**k, "baremes_override": copy.deepcopy(baremes)}),
    )
    monkeypatch.setattr(arrets_valides_reader, "par_salarie", lambda *_a, **_k: {EMP: [dict(ARRET)]})
    monkeypatch.setattr(arrets_reportes, "preparer_le_report", lambda *_a, **_k: arrets_reportes.Report())
    monkeypatch.setattr(planning_repository, "get_company_planning_settings", lambda *_a: {})
    monkeypatch.setattr(reference_resolution, "resolve_effective_weekly_hours_map", lambda *_a, **_k: None)
    monkeypatch.setattr(
        periode_variables_service, "resoudre_fenetre_variables",
        lambda *_a, **_k: SimpleNamespace(debut=date(2026, 11, 1), fin=date(2026, 11, 30), origine="test"),
    )
    monkeypatch.setattr(shift_payroll_aggregation, "aggregate_shift_payroll_metrics", lambda *_a, **_k: None)
    from app.modules.employee_loans.application import payroll_integration
    from app.modules.payroll.application import salary_evolution_payroll
    from app.modules.prime_anciennete_settings.application import queries as prime_queries
    from app.modules.saisies_avances.infrastructure import queries as avances

    monkeypatch.setattr(avances, "get_advances_to_repay", lambda *_a, **_k: [])
    monkeypatch.setattr(payroll_integration, "inject_loan_benefit_in_kind", lambda contrat, *_a: contrat)
    monkeypatch.setattr(prime_queries, "get_prime_anciennete_overrides_for_payslip", lambda *_a: {})
    monkeypatch.setattr(
        salary_evolution_payroll, "prepare_salary_evolution_for_payslip", lambda *_a, **_k: None
    )
    for module in (pg, pgf):
        monkeypatch.setattr(module, "alertes_des_paniers_du_mois", lambda *_a, **_k: [], raising=False)
        monkeypatch.setattr(module, "build_convention_collective_payload", lambda *_a, **_k: {})
        monkeypatch.setattr(module, "prepare_salary_evolution_for_payslip", lambda *_a, **_k: None, raising=False)
        monkeypatch.setattr(
            module, "get_jei_settings_raw",
            lambda *_a: SimpleNamespace(jei_enabled=False, date_creation_etablissement=None, taux_exoneration=None),
        )

    def generer(*, forfait: bool = False, faites: float | None = 3.5, reglages: dict | None = None) -> dict:
        base = _base(forfait=forfait, faites=faites, reglages=reglages)
        base.brancher(monkeypatch)
        if forfait:
            return pgf.process_payslip_generation_forfait(EMP, ANNEE, MOIS, bac_a_sable=BacASable())["payslip_data"]
        return pg.process_payslip_generation(EMP, ANNEE, MOIS, bac_a_sable=BacASable())["payslip_data"]

    return generer


def _toutes_les_lignes(d: dict) -> list[dict]:
    return [l for cle in ("calcul_du_brut", "details_absences") for l in d.get(cle) or [] if isinstance(l, dict)]


def _lignes(d: dict, mot: str) -> list[dict]:
    return [l for l in _toutes_les_lignes(d) if mot.lower() in str(l.get("libelle") or "").lower()]


#: Réglages du maintien (company_maintenance_settings) : le barème de la
#: métallurgie, IJSS non déduites pour que le maintien versé paraisse au brut.
METALLURGIE = {"bareme_convention": "metallurgie_3248", "deduire_ijss_sans_subrogation": False}


@pytest.mark.parametrize("reglages", [None, METALLURGIE], ids=["legal", "bareme_metallurgie"])
def test_un_mois_entier_de_mi_temps_paie_les_heures_faites(calcul, reglages):
    d = calcul(reglages=reglages)

    # 20 jours ouvrés hors férié, 3,5 h faites sur 7 : 3,5 h retenues par jour.
    # Le férié du 11/11, compris dans le mi-temps, est un jour du mi-temps : sa
    # part travaillée (50 % × 7 h) est payée comme férié chômé, seules 3,5 h sont
    # retenues (décision du 07/12 ; 7 h avant). Pas de retenue du mois entier.
    assert _lignes(d, "absence intégrale") == []
    retenues = [l for l in d.get("details_absences") or [] if l.get("perte") and "arrêt" in str(l.get("libelle")).lower()]
    assert round(sum(float(l.get("quantite") or 0) for l in retenues), 2) == 20 * 3.5 + 3.5
    # La quotité du mois, 50 %, tient le maintien à la part non travaillée.
    maintien = (d.get("bloc_maintien") or {}).get("maintien") or {}
    assert 0 < float(maintien.get("maintien_cible") or 0) <= SALAIRE / 2 + 0.01
    if reglages:
        assert maintien.get("bareme") == "metallurgie_3248"
    # Le brut : les 70 h faites et la moitié payée du férié (3,5 h) au taux
    # horaire du mois, plus le maintien versé (rien sans réglage : les IJSS
    # estimées couvrent la cible, déduites).
    taux = float(retenues[0]["taux"])
    verse = float(maintien.get("maintien_verse") or 0)
    assert (verse > 0) == bool(reglages)
    assert float(d["salaire_brut"]) == pytest.approx((20 * 3.5 + 3.5) * taux + verse, abs=0.02)


def test_un_mois_entier_sans_rien_fait_reste_une_absence_integrale(calcul):
    """Témoin : chaque jour saisi à 0 h, rien n'est payé du temps de travail."""
    d = calcul(faites=0.0)

    assert _lignes(d, "absence intégrale") or _lignes(d, "limitée au salaire mensuel")


def test_au_forfait_un_mois_entier_de_mi_temps_retient_la_moitie(calcul):
    d = calcul(forfait=True, faites=1.0)

    assert _lignes(d, "absence intégrale") == []
    assert float(d["salaire_brut"]) > SALAIRE / 2 - 1
    # Chaque jour ouvré de la période (jusqu'au 20/11 au forfait) retient une
    # demi-journée ; le férié du 11/11, jour du mi-temps, aussi (une journée
    # avant la décision du 07/12).
    retenues = {l["libelle"]: float(l["quantite"]) for l in _lignes(d, "Absence maladie du")}
    assert retenues["Absence maladie du 11/11/26"] == 0.5
    assert len(retenues) == 15 and set(retenues.values()) == {0.5}


def test_au_forfait_planning_sans_type_d_arret_la_demande_validee_suffit(calcul, monkeypatch):
    """Le calcul du forfait lit les demandes validées comme l'alerte (même source)."""
    base_planning = _calendriers

    def sans_type(mois, *, forfait, faites):
        prevu, reel = base_planning(mois, forfait=forfait, faites=faites)
        for e in prevu["calendrier_prevu"]:
            e.pop("arret_type", None)
        return prevu, reel

    monkeypatch.setattr(__import__(__name__, fromlist=["_calendriers"]), "_calendriers", sans_type)
    d = calcul(forfait=True, faites=1.0)

    assert _lignes(d, "absence intégrale") == []
    codes = [a.get("code") for a in d.get("alertes_baremes") or []]
    assert "mi_temps_therapeutique_paye" in codes
    assert float(d["salaire_brut"]) > SALAIRE / 2 - 1


# --- Mois précédent tout en mi-temps : il est payé (point 5 du 07/12) ---------------

_CALENDRIERS = _calendriers


def _octobre_aussi_en_mi_temps(mois: int, *, forfait: bool, faites: float | None) -> tuple[dict, dict]:
    """Octobre (le mois précédent) tout en mi-temps thérapeutique aussi, au même temps fait."""
    if mois != 10:
        return _CALENDRIERS(mois, forfait=forfait, faites=faites)
    prevu, reel = [], []
    unite = 1.0 if forfait else 7.0
    for d in _jours(10):
        if d.weekday() >= 5:
            prevu.append({"jour": d.day, "type": "weekend", "heures_prevues": 0.0})
            continue
        prevu.append({
            "jour": d.day, "type": "arret_maladie", "heures_prevues": 0.0, "arret_type": TPT,
            "subrogation_active": False,
            "date_debut_arret_reel": "2026-10-01", "date_fin_arret_reel": "2026-10-31",
            "entree_avant_absence": {"type": "travail", "heures_prevues": unite},
        })
        if faites is not None:
            reel.append({"jour": d.day, "type": "travail", "heures_faites": faites})
    return {"calendrier_prevu": prevu}, {"calendrier_reel": reel}


@pytest.mark.parametrize("faites, paye", [(3.5, True), (0.0, False)], ids=["mi_temps_50", "temoin_rien_fait"])
def test_un_mois_precedent_tout_en_mi_temps_compte_comme_paye(calcul, monkeypatch, faites, paye):
    """Aux heures, les jours repoussés du mois précédent (`_jours_repousses_non_retenus`)
    se jugent sur son planning : un mois tout en mi-temps qui a payé du temps est payé,
    ses jours repoussés restent à retenir. Témoin : rien fait, le mois était absent."""
    from app.modules.payroll.engine.calcul_brut import _jours_repousses_non_retenus

    monkeypatch.setattr(sys.modules[__name__], "_calendriers", _octobre_aussi_en_mi_temps)
    lus: list[list[dict]] = []
    lire = payslip_run_heures.jours_prevus_autour_du_mois
    monkeypatch.setattr(
        payslip_run_heures, "jours_prevus_autour_du_mois", lambda *a, **k: lus.append(lire(*a, **k)) or lus[-1]
    )

    calcul(faites=faites)

    assert lus
    repousses = [date(ANNEE, 10, 29), date(ANNEE, 10, 30)]
    assert _jours_repousses_non_retenus({}, repousses, lus[-1], date(ANNEE, MOIS, 1)) is paye


@pytest.mark.parametrize("faites, sans_travail", [(1.0, False), (0.0, True)], ids=["mi_temps_50", "temoin_rien_fait"])
def test_au_forfait_une_periode_toute_en_mi_temps_payee_n_est_pas_sans_travail(calcul, monkeypatch, faites, sans_travail):
    """Au forfait, la période du 21/10 au 20/11, toute en mi-temps à 50 % : des jours
    payés, donc pas « sans travail » pour la règle des fériés (comme aux heures). Le
    férié du 11/11 ne retient que sa demi-journée. Témoin : rien fait, sans travail."""
    from app.modules.payroll.engine import calcul_brut_forfait

    monkeypatch.setattr(sys.modules[__name__], "_calendriers", _octobre_aussi_en_mi_temps)
    vus: list[bool] = []
    regle = calcul_brut_forfait.feries_retenus_avec_leur_absence
    monkeypatch.setattr(
        calcul_brut_forfait,
        "feries_retenus_avec_leur_absence",
        lambda *a, **k: vus.append(k["mois_sans_travail"]) or regle(*a, **k),
    )

    d = calcul(forfait=True, faites=faites)

    assert vus == [sans_travail]
    if not sans_travail:
        retenues = {l["libelle"]: float(l["quantite"]) for l in _lignes(d, "Absence maladie du")}
        assert retenues["Absence maladie du 11/11/26"] == 0.5
