"""Le jour rendu au planning quand un congé est annulé (séance du 04/12)."""

from app.modules.absences.domain.jour_rendu_au_planning import jour_rendu_au_planning


def _rendu(photo=None, jour_semaine=0, heures_meme_jour=None, forfait=False):
    return jour_rendu_au_planning(
        photo=photo,
        jour_semaine=jour_semaine,
        heures_meme_jour=heures_meme_jour,
        heures_jour_contrat=7.0,
        forfait_jours=forfait,
    )


def test_la_photo_avec_des_heures_prime():
    assert _rendu({"type": "travail", "heures_prevues": 8.5}, heures_meme_jour=6) == ("travail", 8.5)


def test_une_photo_non_travaillee_est_rendue_telle_quelle():
    assert _rendu({"type": "weekend", "heures_prevues": 0}) == ("weekend", 0)


def test_une_photo_sans_heures_ne_rend_plus_un_jour_vide():
    # Le congé posé sur un mois au prévu pas encore rempli.
    assert _rendu({"type": "travail", "heures_prevues": None}, heures_meme_jour=6.0) == ("travail", 6.0)
    assert _rendu({"type": "travail", "heures_prevues": None}) == ("travail", 7.0)
    assert _rendu({"type": "travail", "heures_prevues": 0}) == ("travail", 7.0)


def test_sans_photo_le_meme_jour_de_la_semaine_puis_le_contrat():
    assert _rendu(None, heures_meme_jour=4.0) == ("travail", 4.0)
    assert _rendu(None) == ("travail", 7.0)
    assert _rendu(None, jour_semaine=5) == ("weekend", 0)


def test_forfait_jours_un_jour_et_pas_la_duree_sur_cinq():
    assert _rendu({"type": "travail", "heures_prevues": None}, forfait=True) == ("travail", 1)
    assert _rendu({"type": "travail", "heures_prevues": 1}, forfait=True) == ("travail", 1)


# Relecture du 04/12 : ne pas inventer d'heures quand on ne sait pas.

from datetime import date

from app.modules.absences.domain.jour_rendu_au_planning import (
    heures_jour_temps_plein,
    phrase_jours_a_saisir,
)


def test_sans_photo_ni_rythme_un_contrat_incertain_laisse_le_jour_a_saisir():
    # Temps partiel dont le mois a été vidé : plus de 4,8 h inventées.
    assert jour_rendu_au_planning(
        photo={"type": "travail", "heures_prevues": None},
        jour_semaine=2,
        heures_meme_jour=None,
        heures_jour_contrat=None,
    ) == ("travail", None)
    # Le rythme du mois, lui, reste la référence.
    assert jour_rendu_au_planning(
        photo=None, jour_semaine=2, heures_meme_jour=4.0, heures_jour_contrat=None
    ) == ("travail", 4.0)


def test_forfait_jours_tenu_en_heures_ne_rend_pas_un():
    assert _rendu(None, forfait=True) == ("travail", 1)
    assert jour_rendu_au_planning(
        photo=None,
        jour_semaine=0,
        heures_meme_jour=None,
        heures_jour_contrat=None,
        forfait_jours=True,
        mois_en_heures=True,
    ) == ("travail", None)


def test_la_journee_sure_du_contrat_est_celle_d_un_temps_plein_de_35_h():
    assert heures_jour_temps_plein(35, False) == 7.0
    assert heures_jour_temps_plein(35.0, None) == 7.0
    assert heures_jour_temps_plein(35, True) is None
    assert heures_jour_temps_plein(24, False) is None
    assert heures_jour_temps_plein(39, False) is None
    assert heures_jour_temps_plein(None, False) is None


def test_les_jours_a_saisir_sont_dits():
    assert phrase_jours_a_saisir([]) is None
    assert phrase_jours_a_saisir([date(2026, 8, 17)]).startswith(
        "Le 17/08/2026 revient au planning sans heures prévues"
    )
    assert "14/08/2026, 17/08/2026" in phrase_jours_a_saisir([date(2026, 8, 17), date(2026, 8, 14)])
