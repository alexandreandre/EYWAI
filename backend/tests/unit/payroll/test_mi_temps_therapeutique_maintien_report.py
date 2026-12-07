"""Mi-temps thérapeutique : maintien au barème et arrêt repris par le bulletin suivant.

Relecture du 06/12/2026 :
- le maintien au barème (métallurgie, plasturgie) garantissait le salaire entier des
  jours du mi-temps, alors que le temps travaillé est payé au bulletin : il ne doit
  garantir que la part non travaillée (× (1 − quotité)), comme le maintien légal ;
- un mi-temps repris par le bulletin suivant l'était en arrêt entier : aux heures, un
  jour travaillé en entier était retenu ; au forfait jours, chaque jour comptait 1.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.payroll.application.arrets_reportes import (
    CLE_REEL_DU_JOUR,
    JourReporte,
    evenements_du_planning,
    evenements_du_report,
)
from app.modules.payroll.engine.maintien_salaire_service import calculer_maintien

from .helpers import build_test_contexte

pytestmark = pytest.mark.unit

TPT = "mi_temps_therapeutique"
MAI = (date(2026, 5, 1), date(2026, 5, 31))


def _ctx():
    return build_test_contexte(
        statut="Non-Cadre", salaire_base=2260.0, duree_hebdo=35.0, date_entree="2018-01-01",
        specificites_extra={"salaire_hors_hs_structurelles": True},
    )


def _arret(quotite: float | None) -> dict:
    arret = {
        "arret_type": TPT,
        "date_debut": "2026-05-04",
        "date_fin": "2026-05-31",
        "subrogation_active": False,
        "nombre_enfants": 0,
        "salaire_periode_reelle": 0.0,
        "arrets_connus": [{"debut": "2026-05-04", "fin": "2026-05-31", "type": TPT}],
        "ijss_brut_override": 0.0,
    }
    if quotite is not None:
        arret["quotite_mi_temps"] = quotite
    return arret


@pytest.mark.parametrize("bareme", ["metallurgie_3248", "plasturgie_0292"])
def test_le_maintien_au_bareme_ne_garantit_que_la_part_non_travaillee(bareme):
    reglages = {"bareme_convention": bareme, "subrogation_mode": "never", "deduire_ijss_sans_subrogation": False}

    plein = calculer_maintien(_arret(None), _ctx(), dict(reglages), *MAI)["maintien"]
    mi_temps = calculer_maintien(_arret(0.4), _ctx(), dict(reglages), *MAI)["maintien"]

    assert plein["regle_retenue"] == mi_temps["regle_retenue"] == "convention"
    assert plein["maintien_cible"] > 0
    assert mi_temps["maintien_cible"] == pytest.approx(plein["maintien_cible"] * 0.6, abs=0.02)
    assert mi_temps["maintien_verse"] == pytest.approx(plein["maintien_verse"] * 0.6, abs=0.02)
    assert mi_temps["nb_jours_maintien"] == plein["nb_jours_maintien"]


# --- Repris par le bulletin suivant -----------------------------------------------

ID = "arret-tpt"


def _arret_du_jour(jour: int, heures: float) -> dict:
    return {
        "annee": 2026, "mois": 9, "jour": jour, "type": "arret_maladie", "heures": heures,
        "arret_type": TPT, "date_debut_arret_reel": "2026-09-21", "date_fin_arret_reel": "2026-10-31",
        "subrogation_active": True,
    }


def test_aux_heures_un_jour_du_mi_temps_travaille_en_entier_n_est_pas_retenu():
    """L'analyse (planning corrigé par le mi-temps) donne lundi 28 : 3,5 h d'arrêt
    (prévu − fait) ; mardi 29, travaillé en entier, aucun événement d'arrêt."""
    analyse = [_arret_du_jour(28, 3.5)]
    jours = [JourReporte(date(2026, 9, 28), ID), JourReporte(date(2026, 9, 29), ID)]

    evs = {e["jour"]: e for e in evenements_du_report(analyse, jours, 2026, 9)}

    assert evs[28]["type"] == "arret_maladie" and evs[28]["heures"] == 3.5
    assert evs[29]["type"] == "repos" and evs[29]["heures"] == 0.0 and evs[29]["repos_dans_l_arret"]


def test_aux_heures_un_jour_ouvre_d_un_arret_ordinaire_reste_retenu():
    analyse = [{**_arret_du_jour(28, 0.0), "arret_type": "maladie_simple"}]
    jours = [JourReporte(date(2026, 9, 28), ID), JourReporte(date(2026, 9, 29), ID)]

    evs = {e["jour"]: e for e in evenements_du_report(analyse, jours, 2026, 9)}

    assert evs[29]["type"] == "arret_maladie"


def _planning_du_jour(reel: float | None, *, avec_reel: bool = True) -> dict:
    entree = {"jour": 0, "type": "arret_maladie", "heures_prevues": 0, "arret_type": TPT,
              "date_debut_arret_reel": "2026-09-21", "date_fin_arret_reel": "2026-10-31"}
    if avec_reel:
        entree[CLE_REEL_DU_JOUR] = reel
    return entree


def test_au_forfait_le_mi_temps_repris_ne_retient_que_la_part_non_travaillee():
    from app.modules.payroll.engine.calcul_brut_forfait import _jours_evenement_absence

    planning = {
        "2026-09-28": _planning_du_jour(1),  # travaillé : la moitié
        "2026-09-29": _planning_du_jour(0),  # marqué 0 : la journée
        # Sans saisie : la moitié par défaut, même dans une semaine saisie (07/12).
        "2026-09-30": _planning_du_jour(None, avec_reel=False),
    }
    jours = [JourReporte(date(2026, 9, d), ID) for d in (28, 29, 30)]

    evs = {e["jour"]: _jours_evenement_absence(e) for e in evenements_du_planning(planning, jours)}

    assert evs == {28: 0.5, 29: 1.0, 30: 0.5}


def test_au_forfait_le_report_lit_les_demandes_validees_comme_le_bulletin_du_mois():
    """Le planning repris a perdu le type d'arrêt : la demande validée dit le mi-temps."""
    from app.modules.payroll.engine.calcul_brut_forfait import _jours_evenement_absence

    sans_type = {k: v for k, v in _planning_du_jour(1).items() if k != "arret_type"}
    planning = {"2026-09-28": sans_type, "2026-09-29": dict(sans_type)}
    jours = [JourReporte(date(2026, 9, d), ID) for d in (28, 29)]
    demande = {"type": "arret_maladie", "arret_type": TPT, "status": "validated",
               "selected_days": ["2026-09-28", "2026-09-29"]}

    sans_demande = [_jours_evenement_absence(e) for e in evenements_du_planning(planning, jours)]
    avec_demande = [_jours_evenement_absence(e) for e in evenements_du_planning(planning, jours, [demande])]

    assert sans_demande == [1.0, 1.0]
    assert avec_demande == [0.5, 0.5]


def test_au_forfait_un_ferie_repris_dans_le_mi_temps_retient_une_demi_journee():
    from app.modules.payroll.engine.calcul_brut_forfait import _jours_evenement_absence

    planning = {
        "2026-09-28": _planning_du_jour(1),
        "2026-09-29": {**_planning_du_jour(None, avec_reel=False), "type": "ferie"},
        "2026-09-30": _planning_du_jour(1),
    }
    jours = [JourReporte(date(2026, 9, d), ID) for d in (28, 29, 30)]

    evs = {e["jour"]: e for e in evenements_du_planning(planning, jours)}

    assert evs[29]["type"] == "arret_maladie" and _jours_evenement_absence(evs[29]) == 0.5
    assert evs[29].get("ferie_dans_l_arret")


def test_au_forfait_le_report_lit_le_planning_par_semaines_entieres(monkeypatch):
    """Mardi 29 et mercredi 30/09 repris : le planning (et son réel) se lit du lundi 28/09
    au dimanche 04/10, comme le bulletin du mois juge une semaine entière."""
    from types import SimpleNamespace

    from app.modules.payroll.application import arrets_reportes

    lu = []
    jours = (JourReporte(date(2026, 9, 29), ID), JourReporte(date(2026, 9, 30), ID))
    monkeypatch.setattr(arrets_reportes, "_touche", lambda *a, **k: True)
    monkeypatch.setattr(arrets_reportes, "lire_les_bulletins", lambda *a, **k: [])
    monkeypatch.setattr(
        arrets_reportes, "analyser_le_report", lambda *a, **k: SimpleNamespace(jours=jours, alertes=())
    )
    monkeypatch.setattr(
        arrets_reportes, "lire_le_planning", lambda client, employee_id, debut, fin: lu.append((debut, fin)) or {}
    )

    arrets_reportes._preparer_le_report(
        None, "salarie", [], 2026, 9, (date(2026, 9, 1), date(2026, 9, 30)),
        forfait_jours=True, planned_calendar_du_mois=None, regularisations_heures=[], heures_par_jour=7.0,
    )

    assert lu == [(date(2026, 9, 28), date(2026, 10, 4))]


def test_au_forfait_un_arret_ordinaire_repris_compte_toujours_un_jour():
    from app.modules.payroll.engine.calcul_brut_forfait import _jours_evenement_absence

    planning = {"2026-09-28": {**_planning_du_jour(1), "arret_type": "maladie_simple"}}

    evs = evenements_du_planning(planning, [JourReporte(date(2026, 9, 28), ID)])

    assert [_jours_evenement_absence(e) for e in evs] == [1.0]


def test_un_arret_a_cheval_prend_la_quotite_du_mois_du_bulletin():
    from app.modules.payroll.documents.payslip_run_heures import _arret_de_jours_candidats

    candidats = [
        (date(2026, 9, 29), {**_arret_du_jour(29, 3.5), "quotite_mi_temps": 0.3}),
        (date(2026, 10, 1), {**_arret_du_jour(1, 3.5), "mois": 10, "quotite_mi_temps": 0.59}),
    ]

    assert _arret_de_jours_candidats(candidats, _ctx())["quotite_mi_temps"] == 0.59


def test_au_forfait_sans_mi_temps_le_report_rend_ce_qu_il_rendait_avant():
    """Point 7 du 07/12 : le planning lu par semaines entières ne sert qu'à juger le
    mi-temps. Salarié au forfait sans mi-temps : seuls le samedi 03 et le dimanche
    04/10 d'une prolongation sont reportés. Lu du samedi au dimanche (avant
    e603a9b1d), aucun événement ; lu du lundi 28/09 au dimanche, les jours d'arrêt
    de la semaine ne doivent pas en faire deux jours de repos de l'arrêt."""
    arret = {"type": "arret_maladie", "heures_prevues": 0, "arret_type": "maladie_simple",
             "date_debut_arret_reel": "2026-09-14", "date_fin_arret_reel": "2026-10-04"}
    semaine = {f"2026-09-{j:02d}": dict(arret) for j in (28, 29, 30)}
    semaine.update({f"2026-10-{j:02d}": dict(arret) for j in (1, 2)})
    semaine.update({"2026-10-03": {"type": "weekend", "heures_prevues": 0},
                    "2026-10-04": {"type": "weekend", "heures_prevues": 0}})
    jours = [JourReporte(date(2026, 10, 3), ID), JourReporte(date(2026, 10, 4), ID)]
    du_samedi_au_dimanche = {k: v for k, v in semaine.items() if k >= "2026-10-03"}

    avant = evenements_du_planning(du_samedi_au_dimanche, jours)

    assert avant == []
    assert evenements_du_planning(semaine, jours) == avant
