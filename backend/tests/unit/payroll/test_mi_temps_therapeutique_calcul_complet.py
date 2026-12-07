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

    # 20 jours ouvrés hors férié, 3,5 h faites sur 7 : 3,5 h retenues par jour, et
    # le férié du 11/11, compris dans l'arrêt, retenu avec lui (7 h) comme dans un
    # arrêt ordinaire. Pas de retenue du mois entier : les 70 h faites sont payées.
    assert _lignes(d, "absence intégrale") == []
    retenues = [l for l in d.get("details_absences") or [] if l.get("perte") and "arrêt" in str(l.get("libelle")).lower()]
    assert round(sum(float(l.get("quantite") or 0) for l in retenues), 2) == 20 * 3.5 + 7.0
    # La quotité du mois, 50 %, tient le maintien à la part non travaillée.
    maintien = (d.get("bloc_maintien") or {}).get("maintien") or {}
    assert 0 < float(maintien.get("maintien_cible") or 0) <= SALAIRE / 2 + 0.01
    if reglages:
        assert maintien.get("bareme") == "metallurgie_3248"
    # Le brut : les 70 h faites au taux horaire du mois, plus le maintien versé
    # (rien sans réglage : les IJSS estimées couvrent la cible, déduites).
    taux = float(retenues[0]["taux"])
    verse = float(maintien.get("maintien_verse") or 0)
    assert (verse > 0) == bool(reglages)
    assert float(d["salaire_brut"]) == pytest.approx(20 * 3.5 * taux + verse, abs=0.02)


def test_un_mois_entier_sans_rien_fait_reste_une_absence_integrale(calcul):
    """Témoin : chaque jour saisi à 0 h, rien n'est payé du temps de travail."""
    d = calcul(faites=0.0)

    assert _lignes(d, "absence intégrale") or _lignes(d, "limitée au salaire mensuel")


def test_au_forfait_un_mois_entier_de_mi_temps_retient_la_moitie(calcul):
    d = calcul(forfait=True, faites=1.0)

    assert _lignes(d, "absence intégrale") == []
    assert float(d["salaire_brut"]) > SALAIRE / 2 - 1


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


# ------------------------------- avec un jour d'absence payée par l'entreprise


#: Mercredi 18/11 : un jour d'« Absence payée accordée par l'entreprise »
#: (ABS-PAYEE) au milieu du mi-temps. La pose refuse un jour déjà couvert par un
#: arrêt validé (`absences.domain.jours_deja_poses`) : l'arrêt du mi-temps laisse
#: ce jour hors de ses jours, et la demande validée le projette à 0 h.
JOUR_PAYE = date(ANNEE, MOIS, 18)
ABSENCE_PAYEE = {
    "id": "absence-payee",
    "employee_id": EMP,
    "company_id": SOCIETE,
    "type": "absence_payee",
    "status": "validated",
    "selected_days": [JOUR_PAYE.isoformat()],
}
#: Le mi-temps sur une semaine (lundi 16 - vendredi 20) ou sur tout le mois.
ETENDUES = {
    "semaine": (date(ANNEE, MOIS, 16), date(ANNEE, MOIS, 20)),
    "mois": (date(ANNEE, MOIS, 1), date(ANNEE, MOIS, 30)),
}


def _mi_temps_autour_du_jour(monkeypatch, *, etendue: str, jour_paye: bool) -> None:
    """Le mi-temps sur `etendue`, sauf le 18/11 : absence payée par l'entreprise,
    ou (témoin) journée travaillée en entier. Hors du mi-temps : travail plein."""
    module = sys.modules[__name__]
    debut, fin = ETENDUES[etendue]
    jours_du_mi_temps = {
        d for d in _jours(MOIS) if debut <= d <= fin and d != JOUR_PAYE and d.weekday() < 5
    }
    calendriers_d_origine, base_d_origine = _calendriers_du_module, _base_du_module

    def calendriers(mois: int, *, forfait: bool, faites: float | None) -> tuple[dict, dict]:
        if mois != MOIS:
            return calendriers_d_origine(mois, forfait=forfait, faites=faites)
        unite = 1.0 if forfait else 7.0
        prevu, reel = [], []
        for d in _jours(mois):
            if d.weekday() >= 5:
                prevu.append({"jour": d.day, "type": "weekend", "heures_prevues": 0.0})
            elif d.day == FERIE:
                prevu.append({"jour": d.day, "type": "ferie", "heures_prevues": 0.0})
            elif d == JOUR_PAYE and jour_paye:
                prevu.append({"jour": d.day, "type": "absence_payee", "heures_prevues": 0.0})
            elif d in jours_du_mi_temps:
                prevu.append({
                    "jour": d.day, "type": "arret_maladie", "heures_prevues": 0.0, "arret_type": TPT,
                    "subrogation_active": False,
                    "date_debut_arret_reel": debut.isoformat(), "date_fin_arret_reel": fin.isoformat(),
                    "entree_avant_absence": {"type": "travail", "heures_prevues": unite},
                })
                if faites is not None:
                    reel.append({"jour": d.day, "type": "travail", "heures_faites": faites})
            else:
                prevu.append({"jour": d.day, "type": "travail", "heures_prevues": unite})
                reel.append({"jour": d.day, "type": "travail", "heures_faites": unite})
        return {"calendrier_prevu": prevu}, {"calendrier_reel": reel}

    def base(**k) -> BaseEnMemoire:
        b = base_d_origine(**k)
        if jour_paye:
            b.tables["absence_requests"].append(dict(ABSENCE_PAYEE))
        return b

    arret = {**ARRET, "selected_days": sorted(d.isoformat() for d in jours_du_mi_temps)}
    monkeypatch.setattr(module, "ARRET", arret)
    monkeypatch.setattr(module, "_calendriers", calendriers)
    monkeypatch.setattr(module, "_base", base)


#: Les fonctions du module avant tout remplacement (un test les remplace le temps
#: de son calcul ; le suivant repart d'elles).
_calendriers_du_module, _base_du_module = _calendriers, _base


def _lignes_du_brut(d: dict) -> list[dict]:
    """Toutes les lignes du brut, où que le générateur les range."""
    cles = ("calcul_du_brut", "details_absences", "lignes_composants_brut", "details_brut")
    lignes = [l for cle in cles for l in d.get(cle) or [] if isinstance(l, dict)]
    return lignes + [l for l in (d.get("salaire_de_base") or {}).get("lignes") or [] if isinstance(l, dict)]


def _empreinte(d: dict) -> dict:
    """Ce qu'un jour payé comme travaillé ne doit pas changer, au centime."""
    synthese = d.get("synthese_net") or {}
    return {
        "brut": round(float(d.get("salaire_brut") or 0), 2),
        "net": round(float(d.get("net_a_payer") or 0), 2),
        "net_imposable": round(float(synthese.get("net_imposable") or 0), 2),
        "cotisations": [
            (c.get("libelle"), c.get("base"), c.get("montant_salarial"), c.get("montant_patronal"))
            for c in (d.get("structure_cotisations") or {}).get("bloc_principales", []) or []
        ],
    }


@pytest.mark.parametrize(
    ("forfait", "etendue", "faites"),
    [
        pytest.param(False, "semaine", 3.5, id="heures-semaine"),
        pytest.param(False, "mois", 3.5, id="heures-mois"),
        pytest.param(False, "mois", 0.0, id="heures-mois-rien-fait"),
        pytest.param(True, "semaine", 1.0, id="forfait-semaine"),
        pytest.param(True, "mois", 1.0, id="forfait-mois"),
        pytest.param(True, "mois", 0.0, id="forfait-mois-rien-fait"),
    ],
)
def test_un_jour_d_absence_payee_dans_le_mi_temps_est_paye_comme_travaille(
    calcul, monkeypatch, forfait, etendue, faites
):
    """ABS-PAYEE et TPT-b ensemble, aux deux générateurs : le jour payé par
    l'entreprise donne le même bulletin qu'un jour travaillé en entier, et le
    mi-temps des autres jours est payé et retenu comme sans lui.

    « rien fait » : chaque jour du mi-temps saisi à 0 h (arrêt entier). Le seul
    jour payé du mois est alors l'absence payée : elle seule empêche la retenue
    du mois entier, comme le jour travaillé du témoin."""
    _mi_temps_autour_du_jour(monkeypatch, etendue=etendue, jour_paye=False)
    temoin = calcul(forfait=forfait, faites=faites)
    _mi_temps_autour_du_jour(monkeypatch, etendue=etendue, jour_paye=True)
    paye = calcul(forfait=forfait, faites=faites)

    # Le jour se lit au bulletin : une retenue, rendue par le maintien du même montant.
    libelle_du_jour = f"Absence payée par l'entreprise du {JOUR_PAYE:%d/%m/%y}"
    lignes = _lignes_du_brut(paye)
    du_jour = [l for l in lignes if l.get("libelle") == libelle_du_jour]
    maintien = [l for l in lignes if l.get("libelle") == "Maintien de salaire (absence payée)"]
    assert len(du_jour) == 1 and len(maintien) == 1, sorted(str(l.get("libelle")) for l in lignes)
    retenu = sum(
        float(l.get("perte") or 0) for l in lignes if l in du_jour or "(absence payée)" in str(l.get("libelle"))
    )
    assert round(retenu, 2) == float(maintien[0]["gain"]) > 0
    assert not [l for l in _lignes_du_brut(temoin) if "absence payée" in str(l.get("libelle")).lower()]

    # Ni le jour ni le mi-temps ne font une absence du mois entier.
    assert _lignes(paye, "absence intégrale") == [] and _lignes(paye, "limitée au salaire mensuel") == []
    # Le mi-temps est payé et dit comme sans le jour (même quotité : le jour n'en est pas).
    codes = [a.get("code") for a in paye.get("alertes_baremes") or []]
    assert "mi_temps_therapeutique_paye" in codes
    assert (paye.get("bloc_maintien") or {}) == (temoin.get("bloc_maintien") or {})
    # Brut, net, net imposable et cotisations : au centime ceux du témoin.
    assert _empreinte(paye) == _empreinte(temoin)
