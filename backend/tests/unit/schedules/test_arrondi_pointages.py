"""Arrondi des arrivées et des départs d'un relevé importé (IMP-ARR, 07/12/2026).

Demande de la cliente du 03/12 : « garder heure d'arrivée et heure de départ, et
mettre dessous heure d'arrivée arrondie et heure de départ arrondie (ces heures
serviront au calcul des heures travaillées) ».

La capture qu'elle a jointe (une semaine de Comitech, du 26 au 31/10/2026) sert
de cas de référence : ses « +1 », « +5 » et ses coches sont rejoués ici.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.schedules.domain.arrondi_pointages import (
    CLE_ARRONDI,
    ReglageArrondi,
    arrondir_le_jour,
    debut_retenu,
    depart_arrondi,
    reglage_arrondi,
    valider_arrondi_pointages,
)

pytestmark = pytest.mark.unit

LISTE = ["04:00", "05:00", "05:30", "06:00", "07:00"]
COMITECH = {
    "actif": True,
    "debuts": LISTE,
    "pauses": {"lundi": 30, "mardi": 30, "jeudi": 30},
}
MONT_BLANC = {
    "actif": True,
    "debuts": ["04:00", "06:00", "07:00"],
    "pauses": {j: 30 for j in ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")},
}
#: Postes réglés dans company_punch_shift_slots (en minutes).
POSTES = [4 * 60, 12 * 60, 6 * 60, 8 * 60]


def m(heure: str) -> int:
    h, mn = heure.split(":")
    return int(h) * 60 + int(mn)


def hhmm(minutes: int | None) -> str | None:
    return None if minutes is None else f"{minutes // 60:02d}:{minutes % 60:02d}"


def _reglage(valeur, postes=()):
    reglage = reglage_arrondi({CLE_ARRONDI: valeur}, postes)
    assert reglage is not None
    return reglage


# ----- Dormant -----


@pytest.mark.parametrize(
    "settings",
    [None, {}, {CLE_ARRONDI: None}, {CLE_ARRONDI: {"actif": False, "debuts": LISTE}}, {CLE_ARRONDI: "illisible"}],
)
def test_sans_reglage_rien(settings):
    assert reglage_arrondi(settings, POSTES) is None


def test_un_reglage_sans_aucun_debut_ne_fait_rien():
    assert reglage_arrondi({CLE_ARRONDI: {"actif": True, "debuts": []}}) is None


# ----- L'arrivée -----


@pytest.mark.parametrize(
    ("pointee", "retenue"),
    [
        # Les exemples écrits par la cliente.
        ("06:53", "07:00"),
        ("06:05", "06:00"),
        ("06:40", "06:00"),
        ("06:41", "07:00"),
        # Ceux de la décision du 07/12.
        ("05:20", "05:30"),
        ("05:05", "05:00"),
        ("07:00", "07:00"),
        ("06:00", "06:00"),
        # Avant le premier début : c'est lui, à moins d'une heure.
        ("03:25", "04:00"),
        ("03:00", None),
        # En retard de plus de 40 min sur le dernier début, aucun autre après.
        ("07:40", "07:00"),
        ("07:41", None),
        ("09:15", None),
    ],
)
def test_le_debut_retenu_avec_la_liste_de_la_cliente(pointee, retenue):
    reglage = _reglage(COMITECH)
    assert hhmm(debut_retenu(m(pointee), reglage.debuts_du(0))) == retenue


@pytest.mark.parametrize(
    ("pointee", "retenue"),
    [
        ("11:20", "12:00"),  # équipe de 12 h, arrivée en avance : jamais « en retard sur 8 h »
        ("11:59", "12:00"),
        ("12:06", "12:00"),
        ("08:30", "08:00"),
        ("10:24", None),  # ni 8 h ni 12 h : l'heure pointée reste
        ("04:19", "04:00"),
    ],
)
def test_les_postes_regles_s_ajoutent_aux_debuts(pointee, retenue):
    reglage = _reglage(MONT_BLANC, POSTES)
    assert hhmm(debut_retenu(m(pointee), reglage.debuts_du(1))) == retenue


@pytest.mark.parametrize(
    ("pointee", "prevu", "retenue"),
    [
        # Le planning dit 8 h : 7 h 12 est une avance, pas un retard sur 7 h.
        ("07:12", "08:00", "08:00"),
        ("08:05", "08:00", "08:00"),
        ("08:40", "08:00", "08:00"),
        # À Mont Blanc, le planning dit 8 h pour tout le monde : il ne l'emporte
        # pas sur une arrivée d'une autre équipe.
        ("03:51", "08:00", "04:00"),
        ("05:50", "08:00", "06:00"),
        ("06:54", "08:00", "07:00"),
        ("11:50", "08:00", "12:00"),
        ("06:06", "06:30", "06:30"),
    ],
)
def test_le_debut_prevu_l_emporte_s_il_est_a_portee(pointee, prevu, retenue):
    reglage = _reglage(MONT_BLANC, POSTES)
    assert hhmm(debut_retenu(m(pointee), reglage.debuts_du(1), m(prevu))) == retenue


def test_les_debuts_d_un_jour_de_semaine_remplacent_la_liste():
    """Comitech : 5 h le mercredi, 5 h 30 ou 6 h 30 le vendredi, 7 h le samedi."""
    reglage = _reglage({**COMITECH, "debuts_par_jour": {"vendredi": ["05:30", "06:30"]}})
    assert hhmm(debut_retenu(m("06:20"), reglage.debuts_du(4))) == "06:30"
    assert hhmm(debut_retenu(m("06:20"), reglage.debuts_du(3))) == "06:00"


# ----- Le départ -----


@pytest.mark.parametrize(
    ("fin", "attendue", "pas", "resultat"),
    [
        ("12:10", "12:00", 15, "12:00"),
        ("12:14", "12:00", 15, "12:00"),
        ("12:16", "12:00", 15, "12:15"),
        ("12:40", "12:00", 30, "12:30"),
        ("12:50", "12:00", 60, "12:00"),
        # Jamais sous la fin attendue du poste.
        ("14:12", "14:05", 15, "14:05"),
        # Départ anticipé : l'heure pointée, jamais moins.
        ("11:47", "12:00", 15, "11:47"),
        ("12:00", "12:00", 15, "12:00"),
        # À 2 minutes près, l'heure pile ou la fin attendue qui suit (retour du 08/12).
        ("15:59", "15:00", 15, "16:00"),
        ("15:58", "15:00", 30, "16:00"),
        ("11:59", "11:00", 60, "12:00"),
        ("12:59", "13:00", 15, "13:00"),
        ("12:58", "13:00", 15, "13:00"),
        # Au-delà, rien ne change.
        ("15:57", "15:00", 15, "15:45"),
        ("12:57", "13:00", 15, "12:57"),
        # Seulement l'heure pile : 12 h 14 n'est pas 12 h 15.
        ("12:29", "12:00", 30, "12:00"),
    ],
)
def test_le_depart(fin, attendue, pas, resultat):
    assert hhmm(depart_arrondi(m(fin), m(attendue), pas)) == resultat


# ----- La capture de la cliente -----

#: (jour, arrivée, départ, total du relevé, heures prévues, attendu, son annotation)
CAPTURE = [
    (date(2026, 10, 26), "06:53", "16:00", 8.52, 8.5, 8.5, 0.0),
    (date(2026, 10, 27), "05:54", "16:00", 9.5, 8.5, 9.5, 1.0),
    (date(2026, 10, 28), "04:49", "13:00", 7.92, 8.0, 8.0, 0.0),
    (date(2026, 10, 29), "05:49", "16:00", 9.6, 8.5, 9.5, 1.0),
    (date(2026, 10, 30), "05:22", "12:00", 6.38, 5.5, 6.5, 1.0),
    (date(2026, 10, 31), "06:49", "12:00", 5.18, 0.0, 5.0, 5.0),
]


@pytest.mark.parametrize(("jour", "arrivee", "depart", "releve", "prevues", "attendu", "note"), CAPTURE)
def test_la_capture_de_la_cliente(jour, arrivee, depart, releve, prevues, attendu, note):
    r = arrondir_le_jour(
        _reglage(COMITECH),
        jour=jour,
        debut=arrivee,
        fin=depart,
        heures_releve=releve,
        heures_prevues=prevues,
    )
    assert r["heures"] == attendu
    assert round(r["heures"] - prevues, 2) == note
    assert r["retard"] == 0
    assert "motif" not in r


def test_ce_que_garde_le_calendrier():
    r = arrondir_le_jour(
        _reglage(COMITECH),
        jour=date(2026, 10, 27),
        debut="05:54",
        fin="16:00",
        heures_releve=9.5,
        heures_prevues=8.5,
    )
    assert r == {"debut": "06:00", "fin": "16:00", "pause": 30, "releve": 9.5, "heures": 9.5, "retard": 0}


# ----- Le retard -----


@pytest.mark.parametrize(("arrivee", "retard"), [("04:00", 0), ("04:04", 0), ("04:05", 5), ("04:40", 40)])
def test_un_retard_de_plus_de_quatre_minutes(arrivee, retard):
    r = arrondir_le_jour(
        _reglage(MONT_BLANC, POSTES),
        jour=date(2026, 10, 6),
        debut=arrivee,
        fin="12:00",
        heures_releve=7.2,
        heures_prevues=7.5,
        debut_prevu="08:00",
    )
    # Le retard se compte depuis le début du poste : le quart d'heure reste à
    # la main de la gestionnaire.
    assert (r["heures"], r["retard"], r["debut"]) == (7.5, retard, "04:00")


def test_le_seuil_de_retard_se_regle():
    r = arrondir_le_jour(
        _reglage({**MONT_BLANC, "seuil_retard": 3}, POSTES),
        jour=date(2026, 10, 6),
        debut="04:04",
        fin="12:00",
        heures_releve=7.2,
        heures_prevues=7.5,
    )
    assert r["retard"] == 4


# ----- La pause -----


def test_la_pause_remplace_celle_du_releve():
    """Relevé 04:00-12:00 avec 50 min badgées (2 x 10 payées + 30) : 7,17 h lues ;
    la règle retire 30 min une seule fois."""
    r = arrondir_le_jour(
        _reglage(MONT_BLANC, POSTES),
        jour=date(2026, 10, 6),
        debut="03:52",
        fin="12:01",
        heures_releve=7.32,
        heures_prevues=7.5,
    )
    assert (r["heures"], r["pause"]) == (7.5, 30)


def test_pas_de_pause_sur_une_presence_de_six_heures_ou_moins():
    """Le temps partiel de 4 h de Mont Blanc (8 h - 12 h) ne perd pas 30 min par jour."""
    r = arrondir_le_jour(
        _reglage(MONT_BLANC, POSTES),
        jour=date(2026, 10, 6),
        debut="07:52",
        fin="12:01",
        heures_releve=3.98,
        heures_prevues=4.0,
        debut_prevu="08:00",
    )
    assert (r["heures"], r["pause"]) == (4.0, 0)


def test_un_jour_sans_pause_reglee():
    r = arrondir_le_jour(
        _reglage(COMITECH), jour=date(2026, 10, 28), debut="04:49", fin="13:00", heures_releve=7.9, heures_prevues=8.0
    )
    assert (r["heures"], r["pause"]) == (8.0, 0)


# ----- Ce qui ne change pas, et c'est dit -----


@pytest.mark.parametrize(
    ("debut", "fin", "motif"),
    [
        (None, None, "sans_horaire"),
        (None, "12:00", "arrivee_manquante"),
        ("illisible", "12:00", "arrivee_manquante"),
        ("10:24", "18:49", "hors_debuts"),
    ],
)
def test_le_releve_reste_et_le_motif_est_dit(debut, fin, motif):
    r = arrondir_le_jour(
        _reglage(MONT_BLANC, POSTES),
        jour=date(2026, 10, 6),
        debut=debut,
        fin=fin,
        heures_releve=7.43,
        heures_prevues=7.5,
        debut_prevu="08:00",
    )
    assert r == {"motif": motif, "releve": 7.43, "heures": 7.43, "retard": 0}


# ----- Un badge oublié (nombre impair) -----


def _badge_oublie(debut, dernier, **kw):
    valeurs = {"heures_releve": 2.6, "heures_prevues": 7.5, **kw}
    return arrondir_le_jour(
        _reglage(MONT_BLANC, POSTES),
        jour=date(2026, 10, 6),
        debut=debut,
        fin=None,
        dernier_badge=dernier,
        debut_prevu="08:00",
        **valeurs,
    )


@pytest.mark.parametrize(
    ("debut", "dernier", "heures", "retard"),
    [
        # 7:43 10:02 10:15 12:31 14:02 14:13 16:00 : un badge de pause manque.
        ("07:43", "16:00", 7.5, 0),
        ("07:43", "15:50", 7.33, 0),
        ("08:10", "16:20", 7.75, 10),
        ("03:52", "12:04", 7.5, 0),
    ],
)
def test_un_badge_oublie_la_sortie_est_le_dernier(debut, dernier, heures, retard):
    r = _badge_oublie(debut, dernier)
    assert (r["heures"], r["retard"], r["badge_oublie"], r["releve"]) == (heures, retard, True, 2.6)
    assert "motif" not in r


@pytest.mark.parametrize(
    ("debut", "dernier", "kw", "motif"),
    [
        pytest.param("07:43", "08:15", {}, "depart_manquant", id="sortie-oubliee"),
        pytest.param("07:43", "07:50", {}, "depart_manquant", id="deux-badges-d-arrivee"),
        pytest.param("07:43", "14:02", {}, "depart_manquant", id="parti-sans-badger"),
        pytest.param("07:43", "07:40", {}, "depart_manquant", id="jamais-vingt-quatre-heures"),
        pytest.param("10:23", "16:00", {}, "hors_debuts", id="rien-avant-10-h"),
        pytest.param("07:43", "16:00", {"heures_prevues": 0.0}, "depart_manquant", id="rien-de-prevu"),
    ],
)
def test_un_badge_oublie_qui_ne_dit_pas_la_sortie_garde_le_releve(debut, dernier, kw, motif):
    r = _badge_oublie(debut, dernier, **kw)
    attendu = {"motif": motif, "releve": 2.6, "heures": 2.6, "retard": 0}
    if motif == "depart_manquant":
        attendu["debut"] = "08:00"  # l'arrivée dit le poste, même sans sortie (S6)
    assert r == attendu


# ----- S6 : sans sortie lisible, le retard de l'arrivée reste -----


def _sans_sortie(debut, **kw):
    valeurs = {"heures_releve": 7.43, "heures_prevues": 7.5, "debut_prevu": None, **kw}
    return arrondir_le_jour(
        _reglage(MONT_BLANC, POSTES), jour=date(2026, 9, 23), debut=debut, fin=None, **valeurs
    )


@pytest.mark.parametrize(
    ("debut", "kw", "debut_poste", "retard"),
    [
        pytest.param("03:52", {}, "04:00", 0, id="en-avance"),
        pytest.param("04:05", {}, "04:00", 5, id="M.D.-23-09-arrivee-4h05"),
        pytest.param("04:03", {}, "04:00", 0, id="sous-le-seuil"),
        pytest.param("08:10", {"debut_prevu": "08:00"}, "08:00", 10, id="debut-prevu"),
    ],
)
def test_sans_sortie_le_releve_reste_et_le_retard_aussi(debut, kw, debut_poste, retard):
    r = _sans_sortie(debut, **kw)
    assert r == {
        "motif": "depart_manquant",
        "releve": 7.43,
        "heures": 7.43,
        "retard": retard,
        "debut": debut_poste,
    }


def test_sans_sortie_ni_debut_qui_l_explique_rien_n_est_ajoute():
    r = _sans_sortie("10:24")
    assert r == {"motif": "depart_manquant", "releve": 7.43, "heures": 7.43, "retard": 0}


def test_un_badge_oublie_douteux_garde_le_retard_de_l_arrivee():
    # 8 h 10 pour 8 h, dernier badge à 9 h : sortie douteuse, relevé gardé, retard gardé.
    r = _badge_oublie("08:10", "09:00")
    assert (r["motif"], r["heures"], r["retard"], r["debut"]) == ("depart_manquant", 2.6, 10, "08:00")


def test_un_jour_complet_ne_change_pas():
    r = arrondir_le_jour(
        _reglage(MONT_BLANC, POSTES), jour=date(2026, 10, 6), debut="07:43", fin="16:00",
        heures_releve=7.6, heures_prevues=7.5, dernier_badge="12:00",
    )
    assert (r["heures"], "badge_oublie" in r) == (7.5, False)


def test_une_longue_sortie_en_journee_garde_les_heures_du_releve():
    """05:58-14:00, 5,77 h lues : 2 h 15 hors de l'atelier. Les repayer en ne
    retirant que 30 min paierait une absence."""
    r = arrondir_le_jour(
        _reglage(MONT_BLANC, POSTES),
        jour=date(2026, 10, 20),
        debut="06:10",
        fin="14:00",
        heures_releve=5.77,
        heures_prevues=7.5,
    )
    assert (r["motif"], r["heures"], r["debut"], r["retard"]) == ("sortie_en_journee", 5.77, "06:00", 10)


def test_un_poste_qui_passe_minuit():
    r = arrondir_le_jour(
        _reglage({"actif": True, "debuts": ["20:00"], "pauses": {"mardi": 30}}),
        jour=date(2026, 10, 6),
        debut="19:52",
        fin="04:05",
        heures_releve=7.5,
        heures_prevues=7.5,
    )
    assert (r["heures"], r["debut"], r["fin"]) == (7.5, "20:00", "04:00")


def test_un_depart_avant_le_debut_arrondi_garde_le_releve():
    r = arrondir_le_jour(
        _reglage(MONT_BLANC, POSTES),
        jour=date(2026, 10, 6),
        debut="07:20",
        fin="07:55",
        heures_releve=0.58,
        heures_prevues=7.5,
        debut_prevu="08:00",
    )
    assert (r["motif"], r["heures"]) == ("hors_debuts", 0.58)


# ----- Le réglage saisi -----


def test_le_reglage_est_normalise():
    assert valider_arrondi_pointages(
        {
            "actif": True,
            "debuts": ["6h", "05:30", "4", "06:00"],
            "debuts_par_jour": {"vendredi": ["6h30"], "mardi": []},
            "pauses": {"lundi": 30, "mardi": 0},
            "seuil_retard": 4,
            "pas_depart": 15,
        }
    ) == {
        "actif": True,
        "debuts": ["04:00", "05:30", "06:00"],
        "debuts_par_jour": {"vendredi": ["06:30"]},
        "pauses": {"lundi": 30},
        "seuil_retard": 4,
        "pas_depart": 15,
    }


def test_retirer_le_reglage():
    assert valider_arrondi_pointages(None) is None


@pytest.mark.parametrize(
    ("valeur", "morceau"),
    [
        ("oui", "réglage"),
        ({"actif": True, "debuts": []}, "au moins une heure de début"),
        ({"actif": True, "debuts": ["25:00"]}, "25:00"),
        ({"actif": True, "debuts": LISTE, "pas_depart": 20}, "15, 30 ou 60"),
        ({"actif": True, "debuts": LISTE, "seuil_retard": -1}, "retard"),
        ({"actif": True, "debuts": LISTE, "pauses": {"lundi": 300}}, "pause"),
        ({"actif": True, "debuts": LISTE, "pauses": {"lundy": 30}}, "lundy"),
    ],
)
def test_un_reglage_refuse_dit_pourquoi(valeur, morceau):
    with pytest.raises(ValueError, match=morceau):
        valider_arrondi_pointages(valeur)


def test_une_semaine_badgee_a_la_minute_pres_tombe_sur_les_heures_validees():
    """Relevé de Comitech, semaine 44 (retour du 08/12) : sorties à 15 h 59, 12 h 59
    et 11 h 59, comptées 16 h, 13 h et 12 h comme la gestionnaire les valide."""
    reglage = ReglageArrondi(
        debuts=(m("05:00"), m("06:00"), m("07:00")),
        debuts_par_jour={1: (m("06:00"), m("07:00")), 2: (m("05:00"),), 4: (m("05:30"), m("06:00"), m("06:30"))},
        pauses={0: 30, 1: 30, 3: 30},
    )
    jours = [
        (date(2026, 10, 27), "05:38", "15:59", 9.75, 8.5, 9.5),
        (date(2026, 10, 28), "04:41", "12:59", 7.93, 8.0, 8.0),
        (date(2026, 10, 30), "05:06", "11:59", 6.35, 5.5, 6.5),
    ]
    for jour, debut, fin, releve, prevues, attendu in jours:
        res = arrondir_le_jour(
            reglage, jour=jour, debut=debut, fin=fin, heures_releve=releve, heures_prevues=prevues
        )
        assert res["heures"] == attendu, (jour, res)


# ----- Arrivée en avance comptée en heures sup (réponse d'Elsa du 26/12, Comitech) -----

COMITECH_26_12 = {
    "actif": True,
    "debuts": ["07:00"],
    "debuts_par_jour": {
        "lundi": ["07:00"],
        "mardi": ["07:00"],
        "mercredi": ["05:00"],
        "jeudi": ["07:00"],
        "vendredi": ["06:30"],
    },
    "pauses": {"lundi": 30, "mardi": 30, "jeudi": 30},
}


@pytest.mark.parametrize(
    ("jour", "arrivee", "depart", "prevues", "sans", "avec", "avance"),
    [
        # « 5 h 30 pour 6 h 30 : ce sera heure sup » (vendredi 30/10, poste 6 h 30-12 h).
        (date(2026, 10, 30), "05:30", "12:00", 5.5, ("hors_debuts", 6.5), 6.5, 60),
        (date(2026, 10, 30), "05:35", "12:00", 5.5, (None, 5.5), 6.25, 45),
        # Lundi, poste 7 h-16 h, 30 min de pause : 6 h 24 monte à 6 h 30.
        (date(2026, 10, 26), "06:24", "16:00", 8.5, (None, 8.5), 9.0, 30),
        # Mardi 27/10 de la semaine 44 : l'équipe arrive vers 5 h 50 pour 7 h.
        (date(2026, 10, 27), "05:52", "16:00", 8.5, ("hors_debuts", 9.63), 9.5, 60),
        # Plus de 2 h d'avance : aucun début ne l'explique, le relevé reste.
        (date(2026, 10, 26), "04:50", "16:00", 8.5, ("hors_debuts", 10.6), 10.6, None),
        # À moins de 20 min avant le début : le début, avec ou sans le réglage.
        (date(2026, 10, 26), "06:45", "16:00", 8.5, (None, 8.5), 8.5, None),
        # En retard : rien ne change.
        (date(2026, 10, 26), "07:10", "16:00", 8.5, (None, 8.5), 8.5, None),
    ],
)
def test_l_arrivee_en_avance_compte_en_heures_sup(jour, arrivee, depart, prevues, sans, avec, avance):
    commun = dict(jour=jour, debut=arrivee, fin=depart, heures_releve=sans[1] if sans[0] else 9.9, heures_prevues=prevues)
    avant = arrondir_le_jour(_reglage(COMITECH_26_12), **commun)
    assert (avant.get("motif"), avant["heures"]) == sans
    apres = arrondir_le_jour(_reglage({**COMITECH_26_12, "avance_en_heures_sup": True}), **commun)
    assert apres["heures"] == avec
    assert apres.get("avance") == avance
    if avance:
        assert apres["debut"] != apres["debut_compte"]  # le poste reste celui du jour


def test_le_reglage_d_avance_se_range_seulement_coche():
    assert valider_arrondi_pointages({**COMITECH_26_12, "avance_en_heures_sup": True})["avance_en_heures_sup"] is True
    assert "avance_en_heures_sup" not in valider_arrondi_pointages(COMITECH_26_12)
    assert "avance_en_heures_sup" not in valider_arrondi_pointages({**COMITECH_26_12, "avance_en_heures_sup": "oui"})


#: Poste court avec une pause réglée (relecture du 26/12) : vendredi 6 h 30, pause 30 min.
POSTE_COURT = {"actif": True, "debuts": ["06:30"], "pauses": {"vendredi": 30}, "avance_en_heures_sup": True}
VENDREDI = date(2026, 10, 30)


def test_un_badge_de_sortie_oublie_d_un_poste_court_garde_l_avance():
    # Sans la case : 5,5 h. Avec : depuis 5 h 45, la pause et la fin du poste inchangées.
    commun = dict(jour=VENDREDI, debut="05:44", fin=None, dernier_badge="12:00", heures_releve=0, heures_prevues=5.5)
    sans = arrondir_le_jour(_reglage({**POSTE_COURT, "avance_en_heures_sup": False}), **commun)
    avec = arrondir_le_jour(_reglage(POSTE_COURT), **commun)
    assert sans["heures"] == 5.5 and avec["heures"] == 6.25 and avec["avance"] == 45
    assert avec["pause"] == 0 and avec.get("motif") is None


def test_une_minute_de_plus_ne_coute_pas_la_pause():
    commun = dict(jour=VENDREDI, debut="06:00", heures_releve=6.2, heures_prevues=5.5)
    a_midi = arrondir_le_jour(_reglage(POSTE_COURT), fin="12:00", **commun)
    a_midi_dix = arrondir_le_jour(_reglage(POSTE_COURT), fin="12:10", **commun)
    assert a_midi["heures"] == a_midi_dix["heures"] == 6.0


def test_un_retard_sur_un_debut_n_est_pas_lu_comme_une_avance():
    # Débuts 5 h et 7 h, arrivée 5 h 50 : 50 min de retard sur 5 h, pas 70 min d'avance sur 7 h.
    r = arrondir_le_jour(
        _reglage({"actif": True, "debuts": ["05:00", "07:00"], "avance_en_heures_sup": True}),
        jour=VENDREDI, debut="05:50", fin="13:00", heures_releve=7.17, heures_prevues=7.0,
    )
    assert r["motif"] == "hors_debuts" and r["heures"] == 7.17


def test_le_debut_prevu_au_planning_compte_pour_une_longue_avance():
    r = arrondir_le_jour(
        _reglage({"actif": True, "debuts": ["07:00"], "avance_en_heures_sup": True}),
        jour=VENDREDI, debut="05:25", fin="12:00", heures_releve=6.5, heures_prevues=5.5, debut_prevu="06:30",
    )
    assert (r["debut"], r["debut_compte"], r["avance"]) == ("06:30", "05:30", 60)
