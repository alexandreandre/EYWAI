"""Une absence posée ou annulée sur des jours qu'un bulletin validé a lus :
le planning est écrit, l'écran dit que le bulletin ne change pas (relecture
du 04/12)."""

from datetime import date
from unittest.mock import patch

from app.modules.absences.application import bulletins_valides as module
from app.shared.domain.periode_variables import FenetreVariables


def _fenetre(societe, annee, mois):
    # Société payée du 21 au 20 : le bulletin de novembre lit du 21/10 au 20/11.
    debut = date(annee - 1, 12, 21) if mois == 1 else date(annee, mois - 1, 21)
    return FenetreVariables(debut=debut, fin=date(annee, mois, 20), origine="regle")


def _mois(bulletins, jours):
    with patch(
        "app.modules.schedules.infrastructure.vider_mois_queries.bulletins_du_salarie",
        return_value=bulletins,
    ), patch(
        "app.modules.payroll.application.periode_variables_service.resoudre_fenetre_variables",
        side_effect=_fenetre,
    ):
        return module.mois_des_bulletins_valides("emp-1", "soc-1", jours)


def test_le_bulletin_valide_du_mois_ou_de_la_fenetre_est_trouve():
    octobre_valide = [{"year": 2026, "month": 10, "status": "valide"}]
    assert _mois(octobre_valide, [date(2026, 10, 5)]) == [(2026, 10)]
    # Le 25/10 est lu par octobre (mois civil) ET par novembre (fenêtre).
    novembre_valide = [{"year": 2026, "month": 11, "status": "valide"}]
    assert _mois(novembre_valide, [date(2026, 10, 25)]) == [(2026, 11)]
    # Brouillon : rien à dire ; bulletin repris de l'ancien logiciel : figé.
    assert _mois([{"year": 2026, "month": 10, "status": "brouillon"}], [date(2026, 10, 5)]) == []
    assert _mois([{"year": 2026, "month": 10, "status": "brouillon", "origine": "importe"}], [date(2026, 10, 5)]) == [(2026, 10)]
    # Un bulletin validé qui ne lit pas ces jours.
    assert _mois([{"year": 2026, "month": 9, "status": "valide"}], [date(2026, 10, 25)]) == []


def test_la_phrase_dit_que_le_bulletin_ne_change_pas():
    assert module.phrase_bulletins_valides([], annulation=False) is None
    assert module.phrase_bulletins_valides([(2026, 10)], annulation=False) == (
        "Le bulletin de 10/2026 est déjà validé : il ne change pas, cette absence n'y "
        "figure pas. Le planning, lui, est à jour : à régulariser au besoin sur un "
        "prochain bulletin."
    )
    assert module.phrase_bulletins_valides([(2026, 9), (2026, 10)], annulation=True).startswith(
        "Les bulletins de 09/2026 et 10/2026 sont déjà validés : ils ne changent pas, "
        "cette absence y figure toujours."
    )


def test_une_lecture_impossible_ne_bloque_rien():
    with patch.object(module, "mois_des_bulletins_valides", side_effect=RuntimeError("base")):
        assert module.note_bulletins_valides("emp-1", "soc-1", [date(2026, 10, 5)]) is None
    assert module.note_bulletins_valides("emp-1", None, [date(2026, 10, 5)]) is None
