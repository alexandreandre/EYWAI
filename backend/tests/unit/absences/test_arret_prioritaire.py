"""Un arrêt remplace ce que le calendrier porte (retour du 02/12/2026).

« J'ai basculé d'activité partielle à arrêt et dans le calendrier en conflit » :
la pose d'un arrêt ne convertissait que les jours « travail ». Elle convertit
aussi l'activité partielle, l'absence non payée, l'école et le jour « absent, type
à donner » ; l'annulation rend le jour d'avant. Un jour qui appartient à une
autre demande validée, un week-end, un repos et un férié ne changent pas.
"""

from __future__ import annotations

import copy
from datetime import date
from unittest.mock import MagicMock

import pytest

from app.modules.absences.infrastructure import providers as mod
from app.modules.activite_partielle.domain.calendrier import jours_chomes
from app.modules.payroll.application.analyzer import analyser_horaires_du_mois
from app.modules.payroll.engine.analyser_jours_forfait import analyser_jours_forfait_du_mois
from app.modules.schedules.domain.conflits_arret import jours_en_conflit

LUNDI = date(2026, 11, 2)


@pytest.fixture
def base(monkeypatch):
    """Un faux Supabase : une fiche, le planning de novembre 2026, des demandes."""

    class Base:
        fiche = {"company_id": "c-1", "duree_hebdomadaire": 35}
        calendrier: list[dict] = []
        demandes: list[dict] = []

        def jour(self, numero: int) -> dict:
            return next(e for e in self.calendrier if e["jour"] == numero)

    etat = Base()

    def table(nom):
        t = MagicMock()
        lecture = MagicMock()
        if nom == "employees":
            lecture.data = etat.fiche
            t.select.return_value.eq.return_value.maybe_single.return_value.execute.return_value = lecture
        elif nom == "absence_requests":
            lecture.data = etat.demandes
            t.select.return_value.eq.return_value.eq.return_value.execute.return_value = lecture
        else:
            lecture.data = {
                "planned_calendar": {"calendrier_prevu": copy.deepcopy(etat.calendrier)}
            }
            t.select.return_value.match.return_value.maybe_single.return_value.execute.return_value = lecture

            def ecrire(valeurs):
                etat.calendrier = valeurs["planned_calendar"]["calendrier_prevu"]
                return MagicMock()

            t.update.side_effect = ecrire
        return t

    fake = MagicMock()
    fake.table.side_effect = table
    monkeypatch.setattr(mod, "supabase", fake)
    return etat


def _poser(jours=(LUNDI,), type_absence="arret_maladie", arret_type="maladie_simple"):
    return mod.CalendarUpdateProvider().update_calendar_from_days(
        "e-1", list(jours), type_absence, arret_type=arret_type
    )


def _annuler(jours=(LUNDI,), type_absence="arret_maladie"):
    return mod.CalendarUpdateProvider().restore_calendar_from_days(
        "e-1", list(jours), type_absence
    )


@pytest.mark.parametrize(
    "type_absence, arret_type",
    [
        ("arret_maladie", "maladie_simple"),
        ("arret_at", "accident_travail"),
        ("arret_maternite", "maternite"),
        ("arret_paternite", "paternite"),
        ("arret_maladie_pro", "maladie_professionnelle"),
    ],
)
def test_un_arret_remplace_l_activite_partielle(base, type_absence, arret_type):
    base.calendrier = [{"jour": 2, "type": "activite_partielle", "heures_prevues": 7.5}]

    _poser(type_absence=type_absence, arret_type=arret_type)

    jour = base.jour(2)
    assert jour["type"] == "arret_maladie"
    assert jour["heures_prevues"] == 0
    assert jour["origine"] == "absence"
    assert jour["arret_type"] == arret_type
    assert jour["date_debut_arret_reel"] == "2026-11-02"
    assert jour["entree_avant_absence"] == {"type": "activite_partielle", "heures_prevues": 7.5}


@pytest.mark.parametrize(
    "avant",
    [
        {"jour": 2, "type": "activite_partielle", "heures_prevues": 7.5},
        # Sans planning d'avant, la pose en masse laisse les heures vides.
        {"jour": 2, "type": "activite_partielle", "heures_prevues": None},
        # Forfait jours : 1 = la journée.
        {"jour": 2, "type": "activite_partielle", "heures_prevues": 1},
        {"jour": 2, "type": "absence_non_remuneree", "heures_prevues": 0},
        {"jour": 2, "type": "absence_non_remuneree", "heures_prevues": 3.5},
        {"jour": 2, "type": "absence_injustifiee", "heures_prevues": 7},
        {"jour": 2, "type": "ecole", "heures_prevues": 7},
        {"jour": 2, "type": "absent_a_typer", "heures_prevues": 7},
    ],
)
def test_l_annulation_rend_exactement_le_jour_d_avant(base, avant):
    base.calendrier = [dict(avant)]

    _poser()
    assert base.jour(2)["type"] == "arret_maladie"
    a_saisir = _annuler()

    assert base.jour(2) == avant
    # Un jour chômé sans heures n'est pas un jour à saisir : rien n'est annoncé.
    assert a_saisir == []


def test_annulation_au_forfait_jours(base):
    base.fiche = {"company_id": "c-1", "statut": "Cadre au forfait jours", "is_forfait_jour": True}
    base.calendrier = [
        {"jour": 2, "type": "activite_partielle", "heures_prevues": 1},
        {"jour": 3, "type": "travail", "heures_prevues": 1},
    ]
    avant = copy.deepcopy(base.calendrier)

    _poser([date(2026, 11, 2), date(2026, 11, 3)])
    assert [e["type"] for e in base.calendrier] == ["arret_maladie", "arret_maladie"]
    _annuler([date(2026, 11, 2), date(2026, 11, 3)])

    assert base.calendrier == avant


@pytest.mark.parametrize(
    "type_jour",
    ["weekend", "repos", "ferie", "conges_payes", "rtt", "conge", "evenement_familial", "absence_justifiee"],
)
def test_les_autres_jours_gardent_leur_type(base, type_jour):
    base.calendrier = [{"jour": 2, "type": type_jour, "heures_prevues": 0}]

    _poser()

    assert base.jour(2)["type"] == type_jour
    assert "origine" not in base.jour(2)


def test_un_jour_d_une_autre_absence_validee_reste(base):
    """Sans solde ou congé parental posé par une demande : son jour est marqué."""
    avant = {"jour": 2, "type": "absence_non_remuneree", "heures_prevues": 0, "origine": "absence"}
    base.calendrier = [dict(avant)]

    _poser()

    assert base.jour(2) == avant


def test_un_jour_couvert_par_une_autre_demande_validee_reste(base):
    """Le planning a perdu la marque, la demande validée dit à qui est le jour."""
    avant = {"jour": 2, "type": "absence_non_remuneree", "heures_prevues": 0}
    base.calendrier = [dict(avant), {"jour": 3, "type": "activite_partielle", "heures_prevues": 7}]
    base.demandes = [{"type": "sans_solde", "selected_days": ["2026-11-02"]}]

    _poser([date(2026, 11, 2), date(2026, 11, 3)])

    assert base.jour(2) == avant
    assert base.jour(3)["type"] == "arret_maladie"


@pytest.mark.parametrize(
    "demande",
    [
        # L'arrêt lui-même, déjà validé quand il se projette.
        {"type": "arret_maladie", "selected_days": ["2026-11-02"]},
        # Prise en heures : la journée reste celle du planning.
        {"type": "repos_compensateur", "selected_days": ["2026-11-02"], "heures_par_jour": {"2026-11-02": 2}},
        # Ces demandes n'écrivent jamais le calendrier.
        {"type": "jtc", "selected_days": ["2026-11-02"]},
    ],
)
def test_une_demande_qui_ne_possede_pas_le_jour_ne_le_protege_pas(base, demande):
    base.calendrier = [{"jour": 2, "type": "activite_partielle", "heures_prevues": 7}]
    base.demandes = [demande]

    _poser()

    assert base.jour(2)["type"] == "arret_maladie"


def test_un_conge_ne_remplace_pas_l_activite_partielle(base):
    """Seul un arrêt est prioritaire."""
    base.calendrier = [{"jour": 2, "type": "activite_partielle", "heures_prevues": 7}]

    _poser(type_absence="conge_paye", arret_type=None)

    assert base.jour(2)["type"] == "activite_partielle"


def test_le_mi_temps_therapeutique_ne_change_pas(base):
    """Le salarié y travaille une partie du jour : l'activité partielle reste."""
    avant = {"jour": 2, "type": "activite_partielle", "heures_prevues": 7}
    base.calendrier = [dict(avant), {"jour": 3, "type": "travail", "heures_prevues": 7}]

    _poser([date(2026, 11, 2), date(2026, 11, 3)], arret_type="mi_temps_therapeutique")

    assert base.jour(2) == avant
    assert base.jour(3)["type"] == "arret_maladie"


# --- La paie du jour devenu un arrêt, aux heures et au forfait jours ---


def _dates(entrees):
    return [{**e, "annee": 2026, "mois": 11} for e in entrees]


@pytest.mark.parametrize("forfait", [False, True])
def test_le_jour_devenu_arret_n_est_plus_paye_en_activite_partielle(base, forfait):
    heures = 1 if forfait else 7
    base.calendrier = [
        {"jour": 2, "type": "activite_partielle", "heures_prevues": heures},
        {"jour": 3, "type": "activite_partielle", "heures_prevues": heures},
        {"jour": 4, "type": "travail", "heures_prevues": heures},
    ]
    # Le réel d'un jour chômé : son type, 0 h faite. La pose de l'arrêt n'y touche pas.
    reel = _dates(
        [
            {"jour": 2, "type": "activite_partielle", "heures_faites": 0},
            {"jour": 3, "type": "activite_partielle", "heures_faites": 0},
            {"jour": 4, "type": "travail", "heures_faites": heures},
        ]
    )

    _poser()
    prevu = _dates(base.calendrier)

    chomes = jours_chomes(prevu, reel, forfait_jours=forfait, heures_par_jour=7.0)
    assert [(j.jour, j.heures) for j in chomes] == [(3, 7.0)]
    evenements = (
        analyser_jours_forfait_du_mois(prevu, reel, 2026, 11, "Test")
        if forfait
        else analyser_horaires_du_mois(prevu, reel, 35.0, 2026, 11, "Test")
    )
    assert [e["type"] for e in evenements if e["jour"] == 2] == ["arret_maladie"]
    assert [e for e in evenements if e["jour"] == 3] == []
    # La génération du bulletin n'est pas refusée.
    assert jours_en_conflit(prevu, reel) == []


def test_de_vraies_heures_faites_ce_jour_la_restent_en_conflit(base):
    base.calendrier = [{"jour": 2, "type": "activite_partielle", "heures_prevues": 7}]
    reel = _dates([{"jour": 2, "type": "activite_partielle", "heures_faites": 3.5}])

    _poser()

    conflits = jours_en_conflit(_dates(base.calendrier), reel)
    assert [(c.jour, c.heures_saisies) for c in conflits] == [(2, 3.5)]
