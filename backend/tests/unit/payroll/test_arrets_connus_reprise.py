"""Reprise effective du travail entre deux arrêts, lue aux plannings et aux bulletins.

Métallurgie, art. 91.1.3 (avenant du 10/06/2024, Légifrance relu le 06/12/2026) :
un nouveau crédit suppose un arrêt « séparé du précédent par une reprise
effective du travail ». Cas de Cartol (J.N.B., 06/12/2026), sans donnée de
salarié : arrêt jusqu'au 31/05/2026, juin au planning « travail » mais bulletin
repris de Quadra à 0 € et 0 h, nouvel arrêt dès le 01/07/2026.

`arrets_connus_du_salarie` pose `reprise_avant` sur l'arrêt qui suit l'écart :
False si aucun jour n'y est travaillé, True si un jour l'est, rien si Martine ne
sait pas (activité partielle, prévoyance, planning absent).

Une absence validée est écrite à 0 h (`heures_prevues`), la journée d'avant en
photo (`entree_avant_absence`) ; une demi-journée porte `quotite_absence` 0,5.
"""

from __future__ import annotations

import calendar
from datetime import date

import pytest

from app.modules.payroll.infrastructure.arrets_connus import arrets_connus_du_salarie
from tests.unit.base_en_memoire import BaseEnMemoire

pytestmark = pytest.mark.unit

SALARIE = "salarie-reprise"


CONGE = {"type": "conges_payes", "heures_prevues": 0.0, "origine": "absence"}


def _mois(annee: int, mois: int, jours: dict[int, dict] | None = None, reel: dict | None = None) -> dict:
    """Une ligne de planning : lundi-vendredi « travail », week-ends « weekend »."""
    jours = jours or {}
    prevu = []
    for j in range(1, calendar.monthrange(annee, mois)[1] + 1):
        ouvre = date(annee, mois, j).weekday() < 5
        defaut = {"type": "travail" if ouvre else "weekend", "heures_prevues": 7.0 if ouvre else 0.0}
        prevu.append({"jour": j, **defaut, **jours.get(j, {})})
    return {
        "employee_id": SALARIE,
        "year": annee,
        "month": mois,
        "planned_calendar": {"calendrier_prevu": prevu},
        "actual_hours": reel,
    }


def _arret(annee: int, mois: int, debut: str, fin: str) -> dict:
    """Un mois entier dans l'arrêt du `debut` au `fin`."""
    nb = calendar.monthrange(annee, mois)[1]
    return _mois(
        annee,
        mois,
        {
            j: {
                "type": "arret_maladie",
                "heures_prevues": 0.0,
                "arret_type": "maladie_simple",
                "date_debut_arret_reel": debut,
                "date_fin_arret_reel": fin,
            }
            for j in range(1, nb + 1)
        },
    )


def _bulletin(mois: int, *, brut: float, heures_cumulees: float, origine="importe", status="brouillon",
              lignes=(), hors_brut=()) -> dict:
    return {
        "id": f"bulletin-{mois}",
        "employee_id": SALARIE,
        "year": 2026,
        "month": mois,
        "origine": origine,
        "status": status,
        "payslip_data": {
            "salaire_brut": brut,
            "calcul_du_brut": list(lignes),
            "revenus_hors_brut_imposables": list(hors_brut),
            "cumuls": {"cumuls": {"heures_remunerees": heures_cumulees}},
        },
    }


#: Bulletin de juin repris de Quadra : salaire de base et absence se compensent.
JUIN_A_ZERO = _bulletin(
    6,
    brut=0.0,
    heures_cumulees=0.0,
    lignes=(
        {"libelle": "Salaire de base", "quantite": 151.67, "gain": 2149.79, "perte": None},
        {"libelle": "Absence entrée 010626-300626", "quantite": 151.67, "gain": None, "perte": 2149.79},
    ),
)


def _arrets(monkeypatch, juin: dict, bulletins: list[dict]) -> list[dict]:
    base = BaseEnMemoire(
        {
            "employee_schedules": [
                _arret(2026, 5, "2024-01-01", "2026-05-31"),
                juin,
                _arret(2026, 7, "2026-07-01", "2026-10-31"),
                _arret(2026, 10, "2026-07-01", "2026-10-31"),
            ],
            "payslips": bulletins,
        }
    )
    base.brancher(monkeypatch)
    return arrets_connus_du_salarie(SALARIE, 2026, 10)


def _juillet(arrets: list[dict]) -> dict:
    return next(a for a in arrets if a["debut"] == "2026-07-01")


def _reprise_avant_juillet(arrets: list[dict]):
    return _juillet(arrets).get("reprise_avant")


def test_un_mois_d_ecart_a_brut_nul_sans_heure_donne_pas_de_reprise(monkeypatch):
    arrets = _arrets(monkeypatch, _mois(2026, 6), [JUIN_A_ZERO])
    assert arrets[0] == {"debut": "2024-01-01", "fin": "2026-05-31", "type": "maladie_simple"}
    assert _reprise_avant_juillet(arrets) is False


def test_un_bulletin_valide_a_zero_compte_aussi(monkeypatch):
    valide = {**JUIN_A_ZERO, "origine": "calcule", "status": "valide"}
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [valide])) is False


def test_un_brouillon_calcule_par_martine_ne_fait_pas_foi(monkeypatch):
    brouillon = {**JUIN_A_ZERO, "origine": "calcule", "status": "brouillon"}
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [brouillon])) is True


def test_un_jour_travaille_donne_une_reprise(monkeypatch):
    """Juin en congés payés sauf le 15, travaillé ; aucun bulletin de juin."""
    juin = _mois(2026, 6, {j: CONGE for j in range(1, 31) if j != 15})
    assert _reprise_avant_juillet(_arrets(monkeypatch, juin, [])) is True


def test_des_jours_couverts_par_une_absence_ne_sont_pas_une_reprise(monkeypatch):
    """Juin en congés payés du 1er au 30 (week-ends au repos) : aucune reprise."""
    ouvres = [j for j in range(1, 31) if date(2026, 6, j).weekday() < 5]
    juin = _mois(2026, 6, {j: CONGE for j in ouvres})
    assert _reprise_avant_juillet(_arrets(monkeypatch, juin, [])) is False


def test_un_mois_de_travail_paye_donne_une_reprise(monkeypatch):
    travaille = _bulletin(6, brut=2149.79, heures_cumulees=151.67)
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [travaille])) is True


def test_un_mois_d_activite_partielle_totale_garde_la_regle_d_avant(monkeypatch):
    """Activité partielle totale : brut nul, mais une indemnité ; Martine ne tranche pas."""
    ap = _bulletin(
        6,
        brut=0.0,
        heures_cumulees=0.0,
        lignes=({"libelle": "Heures chômées (act. part.)", "quantite": 151.67, "gain": -2149.79},),
        hors_brut=({"libelle": "Indemnité activité partielle", "montant": 1500.0},),
    )
    ouvres = [j for j in range(1, 31) if date(2026, 6, j).weekday() < 5]
    juin_ap = _mois(2026, 6, {j: {"type": "activite_partielle"} for j in ouvres})
    assert _reprise_avant_juillet(_arrets(monkeypatch, juin_ap, [ap])) is None
    # Le planning dit « travail » : le bulletin d'activité partielle n'y change rien.
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [ap])) is True


def test_un_mois_paye_par_la_prevoyance_n_est_pas_sans_travail_le_planning_dit_reprise(monkeypatch):
    prevoyance = _bulletin(
        6,
        brut=0.0,
        heures_cumulees=0.0,
        lignes=JUIN_A_ZERO["payslip_data"]["calcul_du_brut"],
        hors_brut=({"libelle": "IJ prévoyance", "montant": 1200.0},),
    )
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [prevoyance])) is True


def test_des_heures_payees_dans_le_mois_donnent_une_reprise(monkeypatch):
    """Brut nul mais 20 h payées en juin (cumul d'heures de mai à juin) : pas « sans travail »."""
    mai = _bulletin(5, brut=0.0, heures_cumulees=300.0)
    juin = {**JUIN_A_ZERO, "payslip_data": {**JUIN_A_ZERO["payslip_data"], "cumuls": {"cumuls": {"heures_remunerees": 320.0}}}}
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [mai, juin])) is True
    juin_sans_heure = {**juin, "payslip_data": {**juin["payslip_data"], "cumuls": {"cumuls": {"heures_remunerees": 300.0}}}}
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6), [mai, juin_sans_heure])) is False


def test_sans_planning_ni_bulletin_martine_ne_sait_pas(monkeypatch):
    base = BaseEnMemoire(
        {
            "employee_schedules": [
                _arret(2026, 5, "2024-01-01", "2026-05-31"),
                _arret(2026, 7, "2026-07-01", "2026-10-31"),
            ],
            "payslips": [],
        }
    )
    base.brancher(monkeypatch)
    assert _reprise_avant_juillet(arrets_connus_du_salarie(SALARIE, 2026, 10)) is None


def test_une_prolongation_du_lendemain_ne_porte_rien(monkeypatch):
    """Pas d'écart : rien à dire, le plan juge seul (règle du lendemain)."""
    base = BaseEnMemoire(
        {
            "employee_schedules": [
                _arret(2026, 5, "2026-05-04", "2026-05-31"),
                _arret(2026, 6, "2026-06-01", "2026-06-30"),
            ],
            "payslips": [],
        }
    )
    base.brancher(monkeypatch)
    arrets = arrets_connus_du_salarie(SALARIE, 2026, 6)
    assert all("reprise_avant" not in a for a in arrets)


def _ouvres(annee: int, mois: int) -> list[int]:
    nb = calendar.monthrange(annee, mois)[1]
    return [j for j in range(1, nb + 1) if date(annee, mois, j).weekday() < 5]


def _retyper(ligne: dict, jours: dict[int, dict]) -> dict:
    """Remplace des jours d'une ligne de planning (le jour garde son numéro)."""
    prevu = ligne["planned_calendar"]["calendrier_prevu"]
    ligne["planned_calendar"]["calendrier_prevu"] = [
        {"jour": j["jour"], **jours[j["jour"]]} if j["jour"] in jours else j for j in prevu
    ]
    return ligne


def _avec(monkeypatch, plannings: list[dict], bulletins: list[dict], annee: int, mois: int) -> list[dict]:
    base = BaseEnMemoire({"employee_schedules": plannings, "payslips": bulletins})
    base.brancher(monkeypatch)
    return arrets_connus_du_salarie(SALARIE, annee, mois)


def _reprise(arrets: list[dict], debut: str):
    return next(a for a in arrets if a["debut"] == debut).get("reprise_avant")


# --- Demi-journées et absences en heures -------------------------------------


def _fin_d_annee(trente: dict) -> list[dict]:
    """Arrêt du 02/11 au 29/12/2026 ; le 30/12 `trente` ; congé le 31/12 ;
    férié le 01/01 ; week-end ; arrêt dès le 04/01/2027."""
    novembre = _arret(2026, 11, "2026-11-02", "2026-12-29")
    decembre = _retyper(_arret(2026, 12, "2026-11-02", "2026-12-29"), {30: trente, 31: CONGE})
    janvier = _retyper(
        _arret(2027, 1, "2027-01-04", "2027-01-31"),
        {
            1: {"type": "ferie", "heures_prevues": 0.0},
            2: {"type": "weekend", "heures_prevues": 0.0},
            3: {"type": "weekend", "heures_prevues": 0.0},
        },
    )
    return [novembre, decembre, janvier]


def test_conge_le_matin_et_travail_l_apres_midi_la_reprise_est_constatee(monkeypatch):
    demi = {**CONGE, "quotite_absence": 0.5, "demi_journee": "matin"}
    arrets = _avec(monkeypatch, _fin_d_annee(demi), [], 2027, 1)
    assert _reprise(arrets, "2027-01-04") is True


def test_temoin_conge_toute_la_journee_pas_de_reprise(monkeypatch):
    arrets = _avec(monkeypatch, _fin_d_annee(CONGE), [], 2027, 1)
    assert _reprise(arrets, "2027-01-04") is False


def test_une_absence_en_heures_sous_les_heures_prevues_est_une_reprise(monkeypatch):
    photo = {"entree_avant_absence": {"type": "travail", "heures_prevues": 7.0}}
    trois_heures = {"type": "absence_justifiee", "heures_prevues": 3.0, **photo}
    toute_la_journee = {"type": "absence_justifiee", "heures_prevues": 7.0, **photo}
    sans_photo = {"type": "absence_justifiee", "heures_prevues": 3.0}
    assert _reprise(_avec(monkeypatch, _fin_d_annee(trois_heures), [], 2027, 1), "2027-01-04") is True
    assert _reprise(_avec(monkeypatch, _fin_d_annee(toute_la_journee), [], 2027, 1), "2027-01-04") is False
    assert _reprise(_avec(monkeypatch, _fin_d_annee(sans_photo), [], 2027, 1), "2027-01-04") is None


def test_une_demi_journee_n_echappe_pas_au_bulletin_a_zero(monkeypatch):
    """Demi-journée de congé le 15/06, mais bulletin de juin repris à 0 € : le
    bulletin est lu et tranche."""
    jours = {j: CONGE for j in _ouvres(2026, 6)}
    jours[15] = {**CONGE, "quotite_absence": 0.5, "demi_journee": "matin"}
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6, jours), [])) is True
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6, jours), [JUIN_A_ZERO])) is False


# --- École, type inconnu -----------------------------------------------------


def test_un_jour_d_ecole_est_du_travail_effectif(monkeypatch):
    jours = {j: CONGE for j in _ouvres(2026, 6)}
    jours[10] = {"type": "ecole", "heures_prevues": 7.0}
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6, jours), [])) is True


def test_un_type_inconnu_reste_inconnu(monkeypatch):
    jours = {j: CONGE for j in _ouvres(2026, 6)}
    jours[10] = {"type": "rest", "heures_prevues": 0.0}
    assert _reprise_avant_juillet(_arrets(monkeypatch, _mois(2026, 6, jours), [])) is None


# --- Réel saisi, mois lus ----------------------------------------------------


def _reel_de_juin(recopie: bool) -> dict:
    marque = {"source_repli_planning": True} if recopie else {}
    jours = [{"jour": j, "type": "travail", "heures_faites": 7.0, **marque} for j in _ouvres(2026, 6)]
    return {"source": "calendrier_prevu", "calendrier_reel": jours} if recopie else {"calendrier_reel": jours}


def test_un_reel_saisi_l_emporte_sur_le_bulletin_a_zero(monkeypatch):
    juin = _mois(2026, 6, reel=_reel_de_juin(recopie=False))
    assert _reprise_avant_juillet(_arrets(monkeypatch, juin, [JUIN_A_ZERO])) is True


def test_un_reel_recopie_du_planning_laisse_trancher_le_bulletin(monkeypatch):
    """J.N.B. en juin : réel recopié du planning faute de pointage."""
    juin = _mois(2026, 6, reel=_reel_de_juin(recopie=True))
    assert _reprise_avant_juillet(_arrets(monkeypatch, juin, [JUIN_A_ZERO])) is False


def test_le_bulletin_du_mois_calcule_n_est_jamais_lu(monkeypatch):
    """Bulletin de juin calculé : le bulletin de juin en base ne dit rien de juin."""
    arret_de_juin = {
        "type": "arret_maladie", "heures_prevues": 0.0, "arret_type": "maladie_simple",
        "date_debut_arret_reel": "2026-06-22", "date_fin_arret_reel": "2026-06-30",
    }
    plannings = [
        _arret(2026, 5, "2024-01-01", "2026-05-31"),
        _mois(2026, 6, {j: arret_de_juin for j in range(22, 31)}),
    ]
    assert _reprise(_avec(monkeypatch, plannings, [JUIN_A_ZERO], 2026, 6), "2026-06-22") is True
    # Témoin : au bulletin de juillet, le bulletin de juin est lu.
    assert _reprise(_avec(monkeypatch, plannings, [JUIN_A_ZERO], 2026, 7), "2026-06-22") is False


# --- Forfait jours : période décalée -----------------------------------------


def _juin_de_periode(debut: str, fin) -> dict:
    return {
        **JUIN_A_ZERO,
        "payslip_data": {**JUIN_A_ZERO["payslip_data"], "en_tete": {"date_debut_periode": debut, "date_fin_periode": fin}},
    }


def test_un_bulletin_ne_parle_que_des_jours_de_sa_periode(monkeypatch):
    """Bulletin de juin à 0 € pour la période du 25/05 au 21/06 ; travail du 22 au
    30/06 ; arrêt le 01/07. Aucun bulletin lu ne couvre le 22 au 30 : jamais
    « pas de reprise »."""
    mai = _retyper(
        _arret(2026, 5, "2024-01-01", "2026-05-24"),
        {
            j: ({"type": "travail", "heures_prevues": 1.0} if date(2026, 5, j).weekday() < 5
                else {"type": "weekend", "heures_prevues": 0.0})
            for j in range(25, 32)
        },
    )
    plannings = [mai, _mois(2026, 6), _arret(2026, 7, "2026-07-01", "2026-07-31")]
    forfait = _juin_de_periode("2026-05-25", "2026-06-21")
    assert _reprise(_avec(monkeypatch, plannings, [forfait], 2026, 7), "2026-07-01") is True
    # Témoin : une période qui couvre tout l'écart, et l'écart est sans travail.
    tout = _juin_de_periode("2026-05-25", "2026-06-30")
    assert _reprise(_avec(monkeypatch, plannings, [tout], 2026, 7), "2026-07-01") is False


def _avec_collecte(appel):
    """L'appel, et les alertes de repli qu'il a notées (comme à la génération)."""
    from app.modules.payroll.engine import replis

    alertes: list = []
    jeton = replis.ouvrir_collecte(alertes)
    try:
        resultat = appel()
    finally:
        replis.fermer_collecte(jeton)
    return resultat, alertes


def test_une_periode_illisible_ne_parle_d_aucun_jour(monkeypatch):
    illisible = _juin_de_periode("juin", None)
    arrets, alertes = _avec_collecte(lambda: _arrets(monkeypatch, _mois(2026, 6), [illisible]))
    assert _reprise_avant_juillet(arrets) is True
    # Relecture du 06/12 : jamais sans rien dire. L'arrêt le porte ; le maintien,
    # qui connaît la convention, le dit s'il compte (relecture du 07/12 : jamais
    # d'alerte de métallurgie en plasturgie). Rien ici.
    assert _juillet(arrets)["reprise_non_lue"] is True
    assert alertes == []


def test_un_bulletin_illisible_empeche_un_bulletin_a_zero_de_trancher(monkeypatch):
    """Juin : un bulletin repris à 0 €, et un second dont la période est
    illisible (un complément peut-être payé). Martine ne conclut pas « pas de
    reprise » sur le seul bulletin lisible : le planning tranche, et le
    bulletin le dit."""
    illisible = {**_juin_de_periode("juin", None), "id": "bulletin-6-complement"}
    arrets, alertes = _avec_collecte(
        lambda: _arrets(monkeypatch, _mois(2026, 6), [JUIN_A_ZERO, illisible])
    )
    assert _reprise_avant_juillet(arrets) is True
    assert _juillet(arrets)["reprise_non_lue"] is True
    assert alertes == []


def test_sans_bulletin_illisible_aucune_alerte(monkeypatch):
    arrets, alertes = _avec_collecte(lambda: _arrets(monkeypatch, _mois(2026, 6), [JUIN_A_ZERO]))
    assert _reprise_avant_juillet(arrets) is False
    assert "reprise_non_lue" not in _juillet(arrets)
    assert alertes == []


def test_bulletins_non_lus_l_arret_qui_suit_l_ecart_le_porte(monkeypatch):
    """La lecture des bulletins échoue : règle d'avant, et l'arrêt qui suit
    l'écart le porte ; le premier arrêt (sans écart avant lui), non."""
    from app.modules.payroll.infrastructure import arrets_connus

    def en_panne(*_a, **_k):
        raise ConnectionError("base injoignable")

    monkeypatch.setattr(arrets_connus, "_bulletins_des_mois", en_panne)
    arrets, alertes = _avec_collecte(lambda: _arrets(monkeypatch, _mois(2026, 6), [JUIN_A_ZERO]))
    assert _reprise_avant_juillet(arrets) is None
    assert _juillet(arrets)["reprise_non_lue"] is True
    assert "reprise_non_lue" not in arrets[0]
    assert alertes == []


# --- Réel : plusieurs saisies le même jour -----------------------------------


def _reel(*saisies: tuple[int, float]) -> dict:
    return {"calendrier_reel": [{"jour": j, "type": "travail", "heures_faites": h} for j, h in saisies]}


def test_les_saisies_du_reel_d_un_jour_s_additionnent(monkeypatch):
    """Deux saisies le 15/06 : 4 h, puis 0 h. Le jour est travaillé (4 h en
    tout) ; la dernière saisie seule ne le dit pas. Le réel saisi l'emporte sur
    le bulletin de juin à 0 €."""
    juin = _mois(2026, 6, reel=_reel((15, 4.0), (15, 0.0)))
    assert _reprise_avant_juillet(_arrets(monkeypatch, juin, [JUIN_A_ZERO])) is True


def test_temoin_une_seule_saisie_a_zero_laisse_trancher_le_bulletin(monkeypatch):
    juin = _mois(2026, 6, reel=_reel((15, 0.0)))
    assert _reprise_avant_juillet(_arrets(monkeypatch, juin, [JUIN_A_ZERO])) is False
