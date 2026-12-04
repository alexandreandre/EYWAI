"""Un congé ne se pose pas deux fois sur le même jour (relecture du 04/12)."""

from datetime import date

from app.modules.absences.domain.jours_deja_poses import (
    jours_non_poses,
    phrase_jours_non_poses,
    phrase_rien_a_poser,
)

_12, _13 = date(2026, 11, 12), date(2026, 11, 13)


def _absence(type_="conge_paye", jours=("2026-11-12",), statut="validated", **autres):
    return {"type": type_, "selected_days": list(jours), "status": statut, **autres}


def test_un_jour_couvert_par_un_conge_valide_ou_en_attente_n_est_pas_repose():
    assert jours_non_poses("conge_paye", [_12, _13], None, [_absence()]) == {
        _12: "déjà posé : congé payé, demande validée"
    }
    assert jours_non_poses("conge_paye", [_12], None, [_absence("rtt", statut="pending")]) == {
        _12: "déjà posé : RTT, demande en attente"
    }


def test_un_conge_annule_ou_refuse_ne_couvre_rien():
    for statut in ("cancelled", "rejected"):
        assert jours_non_poses("conge_paye", [_12], None, [_absence(statut=statut)]) == {}


def test_un_arret_ne_couvre_que_valide():
    arret = _absence("arret_maladie", jours=("2026-11-12", "2026-11-13"))
    assert set(jours_non_poses("conge_paye", [_12, _13], None, [arret])) == {_12, _13}
    assert jours_non_poses("conge_paye", [_12], None, [{**arret, "status": "pending"}]) == {}


def test_une_prise_en_heures_laisse_la_journee_travaillee():
    repos = _absence("repos_compensateur", heures_par_jour={"2026-11-12": 2.0})
    assert jours_non_poses("conge_paye", [_12], None, [repos]) == {}


def test_les_demi_journees_ne_couvrent_que_leur_moitie():
    matin = _absence(demi_journees={"2026-11-12": "matin"})
    assert jours_non_poses("conge_paye", [_12], {_12: "apres_midi"}, [matin]) == {}
    assert _12 in jours_non_poses("conge_paye", [_12], {_12: "matin"}, [matin])
    assert _12 in jours_non_poses("conge_paye", [_12], None, [matin])
    apres_midi = _absence(demi_journees={"2026-11-12": "apres_midi"})
    assert _12 in jours_non_poses("conge_paye", [_12], {"2026-11-12": "matin"}, [matin, apres_midi])


def test_un_jour_avant_l_entree_n_est_pas_pose():
    assert jours_non_poses("conge_paye", [_12, _13], None, [], date_entree=_13) == {
        _12: "avant l'entrée du 13/11/2026"
    }


def test_les_types_qui_ont_leur_propre_controle_ne_sont_pas_touches():
    for type_ in ("arret_maladie", "recuperation_modulation", "evenement_familial"):
        assert jours_non_poses(type_, [_12], None, [_absence()]) == {}
    assert jours_non_poses("sans_solde", [_12], None, [_absence()], event_subtype="conge_parental_education") == {}


def test_les_phrases():
    assert phrase_jours_non_poses({}) is None
    assert phrase_jours_non_poses({_12: "déjà posé : congé payé, demande validée"}) == (
        "Jour non posé : le 12/11/2026 (déjà posé : congé payé, demande validée)."
    )
    assert phrase_jours_non_poses(
        {_12: "avant l'entrée du 13/11/2026", date(2026, 11, 20): "déjà posé : RTT, demande validée", date(2026, 11, 19): "déjà posé : RTT, demande validée"}
    ) == (
        "Jours non posés : le 12/11/2026 (avant l'entrée du 13/11/2026) ; "
        "du 19/11/2026 au 20/11/2026 (déjà posé : RTT, demande validée)."
    )
    assert phrase_rien_a_poser({_12: "déjà posé : congé payé, demande validée"}) == (
        "Rien n'est posé : le 12/11/2026 (déjà posé : congé payé, demande validée)."
    )
