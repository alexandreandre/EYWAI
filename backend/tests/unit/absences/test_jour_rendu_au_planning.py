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
