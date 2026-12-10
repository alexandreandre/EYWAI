"""IJ d'accident du travail estimées comme la caisse (retour d'Elsa du 09/12/2026).

Règle (fiche service-public F175, vérifiée au 01/11/2026, copie dans
data/_sources/maintien/sp-F175.txt ; CSS L433-1 et R433-4) :
- salaire journalier de référence = brut perçu le mois précédant le début de
  l'arrêt ÷ 30,42 ;
- « le jour où se produit l'accident est intégralement payé par votre
  employeur » ; les IJ sont versées « à partir du 1er jour qui suit l'arrêt du
  travail », rechute comprise ;
- l'IJ ne dépasse pas le gain journalier net, salaire journalier moins 21 %.

Martine estimait sur le salaire de base du contrat et dès le jour de
l'accident : L.C. (Cartol, AT du 14 au 23/10/2026), maintien 237,64 € au lieu
de 224,07 €.
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.payroll.engine.maintien_salaire_service import calculer_maintien

pytestmark = pytest.mark.unit

OCTOBRE = (date(2026, 10, 1), date(2026, 10, 31))


def _ctx(salaire_base: float) -> SimpleNamespace:
    return SimpleNamespace(
        salaire_base_mensuel=salaire_base,
        statut_salarie="Non-Cadre",
        baremes={
            "pss": {"annuel": 48060.0},
            "ij_plafonds": {"maladie": 42.97, "maternite_paternite": 104.02,
                            "at_mp": 240.49, "at_mp_majoree": 320.66},
        },
        contrat={"contrat": {"date_entree": "2020-01-06", "statut": "Non-Cadre"}},
        duree_hebdo_contrat=35.0,
    )


def _arret(debut: str, fin: str, **extra) -> dict:
    return {
        "arret_type": "accident_travail",
        "date_debut": debut,
        "date_fin": fin,
        "subrogation_active": False,
        "nombre_enfants": 0,
        "salaire_periode_reelle": 0.0,
        **extra,
    }


#: Métallurgie : maintien à 100 % dès le premier jour d'un accident du travail
#: (art. 91.1) ; le jour de l'accident est donc payé en entier par le maintien.
METALLURGIE = {"apply_legal_maintenance": True, "bareme_convention": "metallurgie_3248"}
#: Sans convention : maintien légal à 90 %, après un an d'ancienneté.
LEGAL = {"apply_legal_maintenance": True, "min_seniority_months": 12}


def _maintien(arret: dict, salaire_base: float = 1867.06, periode=OCTOBRE, reglages=None) -> dict:
    return calculer_maintien(arret, _ctx(salaire_base), reglages or METALLURGIE, *periode)


def _ij(arret: dict, salaire_base: float = 1867.06, periode=OCTOBRE, reglages=None) -> dict:
    return _maintien(arret, salaire_base, periode, reglages)["ijss"]


def test_le_salaire_de_reference_est_le_brut_du_mois_d_avant():
    # Bruts de juillet, août, septembre : septembre (2 138,34) fait la base.
    ij = _ij(_arret("2026-10-14", "2026-10-23", salaires_bruts_reference=[1900.0, 2010.5, 2138.34]))
    assert ij["salaire_journalier_base"] == pytest.approx(2138.34 / 30.42, abs=0.0001)
    # IJ du 15 au 23/10 : 9 jours à 60 %, 42,18 € par jour.
    assert ij["nb_jours_indemnises"] == 9
    assert ij["ijss_journaliere"] == pytest.approx(42.18, abs=0.005)
    assert ij["ijss_theorique"] == pytest.approx(379.59, abs=0.01)


def test_sans_bulletin_le_mois_d_avant_le_salaire_de_base_reste_l_estimation():
    for bruts in (None, [1900.0, 2010.5, None], []):
        extra = {} if bruts is None else {"salaires_bruts_reference": bruts}
        ij = _ij(_arret("2026-10-14", "2026-10-23", **extra))
        assert ij["salaire_journalier_base"] == pytest.approx(1867.06 / 30.42, abs=0.0001)


def test_le_jour_de_l_accident_n_a_pas_d_ij():
    # Date de l'accident saisie, ou non saisie : l'arrêt part du jour de l'accident.
    for extra in ({"date_accident": "2026-10-14"}, {}):
        assert _ij(_arret("2026-10-14", "2026-10-23", **extra))["nb_jours_indemnises"] == 9


def test_un_arret_qui_commence_le_lendemain_de_l_accident_est_indemnise_des_son_debut():
    ij = _ij(_arret("2026-10-15", "2026-10-23", date_accident="2026-10-14"))
    assert ij["nb_jours_indemnises"] == 9


def test_une_prolongation_est_indemnisee_des_son_premier_jour():
    ij = _ij(_arret("2026-10-24", "2026-10-31", jours_deja_en_arret=10,
                    date_debut_chaine="2026-10-14"))
    assert ij["nb_jours_indemnises"] == 8


def test_sans_maintien_a_100_pct_ce_jour_le_calcul_d_avant_et_une_alerte():
    """Maintien légal à 90 % (ou aucun maintien) : retirer l'IJ du jour de l'accident
    le laisserait payé à 90 % (ou pas du tout), alors que l'employeur le doit en entier
    (L433-1). Martine garde l'IJ estimée ce jour-là, comme avant, et le bulletin dit
    d'ajouter le complément à la main."""
    res = _maintien(_arret("2026-10-14", "2026-10-23"), reglages=LEGAL)
    assert res["ijss"]["nb_jours_indemnises"] == 10
    assert any(
        a.startswith("Accident du travail : le 14/10, jour de l'accident, est dû en entier")
        for a in res["alertes"]
    )


def test_au_maintien_a_100_pct_pas_d_alerte():
    res = _maintien(_arret("2026-10-14", "2026-10-23"))
    assert res["ijss"]["nb_jours_indemnises"] == 9
    assert not any("jour de l'accident" in a for a in res["alertes"])


def test_au_29e_jour_l_ij_ne_depasse_pas_le_gain_journalier_net():
    # Accident le 01/09 : au 29e jour, 80 % du salaire journalier dépasse le gain
    # journalier net (79 %) ; octobre entier au-delà.
    ij = _ij(_arret("2026-09-01", "2026-10-31", salaires_bruts_reference=[2000.0, 2000.0, 2000.0]))
    assert ij["ijss_journaliere"] == pytest.approx(0.79 * 2000.0 / 30.42, abs=0.0001)


def test_la_maladie_n_est_pas_touchee():
    arret = {**_arret("2026-10-14", "2026-10-23"), "arret_type": "maladie_simple"}
    ij = _ij(arret)
    # Carence de 3 jours de la caisse : IJ du 17 au 23/10.
    assert ij["nb_jours_indemnises"] == 7


def test_la_tranche_affichee_dit_l_anciennete_quand_l_accident_ouvre_la_premiere():
    from app.modules.payroll.domain.baremes_maintien import (
        FAMILLE_ACCIDENT_TRAVAIL,
        FAMILLE_MALADIE,
        METALLURGIE,
    )
    from app.modules.payroll.domain.paliers_affiches import detail_du_bareme

    premiere = METALLURGIE.non_cadres.tranches[0]
    sept_mois = SimpleNamespace(tranche=premiere, mois_anciennete=7, famille=FAMILLE_ACCIDENT_TRAVAIL)
    assert detail_du_bareme(METALLURGIE, False, sept_mois) == (
        "Métallurgie (IDCC 3248), non-cadres, 7 mois d'ancienneté : "
        "droits de la tranche 1 an à moins de 5 ans"
    )
    deux_ans = SimpleNamespace(tranche=premiere, mois_anciennete=24, famille=FAMILLE_ACCIDENT_TRAVAIL)
    assert detail_du_bareme(METALLURGIE, False, deux_ans) == (
        "Métallurgie (IDCC 3248), non-cadres, 1 an à moins de 5 ans"
    )
    # Maladie commencée à 11 mois, tranche atteinte en cours d'arrêt : pas de droit
    # avant l'anniversaire, le libellé ne dit que la tranche.
    maladie = SimpleNamespace(tranche=premiere, mois_anciennete=11, famille=FAMILLE_MALADIE)
    assert detail_du_bareme(METALLURGIE, False, maladie) == (
        "Métallurgie (IDCC 3248), non-cadres, 1 an à moins de 5 ans"
    )


def test_un_salarie_entre_pendant_le_mois_d_avant_garde_le_salaire_de_base():
    """Embauche le 15/09, accident le 05/10 : le brut de septembre ne couvre qu'un
    demi-mois ; la caisse compte le mois comme entier (R433-6). Martine estime alors
    sur le salaire de base, et le dit."""
    ctx = _ctx(1867.06)
    ctx.contrat = {"contrat": {"date_entree": "2026-09-15", "statut": "Non-Cadre"}}
    res = calculer_maintien(
        _arret("2026-10-05", "2026-10-09", salaires_bruts_reference=[None, None, 950.0]),
        ctx, LEGAL, *OCTOBRE,
    )
    assert res["ijss"]["salaire_journalier_base"] == pytest.approx(1867.06 / 30.42, abs=0.0001)
    assert any(a.startswith("IJ d'accident du travail estimées sur le salaire de la fiche") for a in res["alertes"])


def test_en_accident_du_travail_seul_le_mois_d_avant_compte_pour_l_alerte():
    res = _maintien(_arret("2026-11-05", "2026-11-09", salaires_bruts_reference=[None, None, 2000.0]),
                    periode=(date(2026, 11, 1), date(2026, 11, 30)))
    assert not any("mois de référence sans bulletin" in a for a in res["alertes"])
    assert not any("estimées sur le salaire de la fiche" in a for a in res["alertes"])


def test_la_date_de_l_accident_survit_au_regroupement_des_jours():
    """Relecture du 10/12 : la date posée sur les jours d'arrêt se perdait au
    regroupement des heures (clés gardées), le bulletin prenait alors le premier
    jour pour le jour de l'accident."""
    from app.modules.payroll.application.analyzer import _metadata_for_aggregated_event

    meta = _metadata_for_aggregated_event(
        [{"mois": 10, "jour": 14, "type": "arret_at", "arret_type": "accident_travail",
          "date_accident": "2026-10-13"}],
        10, 14, "arret_at",
    )
    assert meta["date_accident"] == "2026-10-13"


def test_un_mois_d_avant_reduit_compte_comme_un_mois_entier():
    """R433-6 2° : un mois réduit par une maladie, un accident ou un congé non payé
    se compte « comme si la victime avait travaillé ». Brut de septembre à 1 000 €
    (demi-mois d'arrêt) pour un salaire de 2 000 € : Martine estime sur la fiche,
    et le dit."""
    res = _maintien(_arret("2026-10-14", "2026-10-23", salaires_bruts_reference=[2000.0, 2000.0, 1000.0]),
                    salaire_base=2000.0, reglages=LEGAL)
    assert res["ijss"]["salaire_journalier_base"] == pytest.approx(2000.0 / 30.42, abs=0.0001)
    assert any(a.startswith("IJ d'accident du travail estimées sur le salaire de la fiche") for a in res["alertes"])
    # Un brut au-dessus de la fiche (heures sup, primes) reste la base.
    ij = _ij(_arret("2026-10-14", "2026-10-23", salaires_bruts_reference=[2000.0, 2000.0, 2300.0]), salaire_base=2000.0)
    assert ij["salaire_journalier_base"] == pytest.approx(2300.0 / 30.42, abs=0.0001)


SEPTEMBRE = (date(2026, 9, 1), date(2026, 9, 30))


@pytest.mark.parametrize(
    ("debut", "accident", "jours_a_60", "jours_a_80"),
    [
        # Arrêt dès le jour de l'accident (01/09) : IJ du 02 au 30/09, 80 % à partir
        # du 30/09, vingt-neuvième jour après celui de l'arrêt (R433-3).
        ("2026-09-01", None, 28, 1),
        ("2026-09-01", "2026-09-01", 28, 1),
        # Accident le 31/08, arrêt le lendemain : IJ dès le 01/09, 80 % dès le 29/09.
        ("2026-09-01", "2026-08-31", 28, 2),
    ],
)
def test_le_80_pct_part_du_29e_jour_apres_celui_de_l_arret(debut, accident, jours_a_60, jours_a_80):
    extra = {"date_accident": accident} if accident else {}
    ij = _ij(_arret(debut, "2026-09-30", salaires_bruts_reference=[2000.0, 2000.0, 2000.0], **extra),
             salaire_base=2000.0, periode=SEPTEMBRE)
    sjb = 2000.0 / 30.42
    attendu = (jours_a_60 * 0.60 + jours_a_80 * 0.79) * sjb
    assert ij["nb_jours_indemnises"] == jours_a_60 + jours_a_80
    assert ij["ijss_theorique"] == pytest.approx(attendu, abs=0.02)
