"""AP-PERIODE (Elsa, 03/12/2026) : la période d'activité partielle payée par le
bulletin, réglée par société (mois civil par défaut), imprimée sous
« Variables du … », et le libellé du complément employeur.

Aux heures comme au forfait jours : les deux générateurs appellent
`bornes_de_la_societe` et `libelle_de_la_periode` (test de parité).
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.activite_partielle.application import service as ap
from app.modules.activite_partielle.domain.periode import (
    CLE_PERIODE,
    PERIODE_MOIS_CIVIL,
    PERIODE_VARIABLES,
    periode_reglee,
)
from app.modules.payroll.application.empreinte_entrees_service import (
    parametres_societe_pour_empreinte,
)
from app.modules.payroll.documents.bulletin_view import construire_bandeau
from app.modules.payroll.engine import maintien_net_activite_partielle as mnap

pytestmark = pytest.mark.unit

LEWIS_OCTOBRE = (date(2026, 9, 21), date(2026, 10, 25))


@pytest.mark.parametrize(
    ("settings", "attendu"),
    [
        (None, PERIODE_MOIS_CIVIL),
        ({}, PERIODE_MOIS_CIVIL),
        ({CLE_PERIODE: "n'importe quoi"}, PERIODE_MOIS_CIVIL),
        ({CLE_PERIODE: PERIODE_VARIABLES}, PERIODE_VARIABLES),
    ],
)
def test_le_mois_civil_par_defaut(settings, attendu):
    assert periode_reglee(settings) == attendu


def test_bornes_au_mois_civil_par_defaut():
    assert ap.bornes_de_la_societe("c", 2026, 10, societe={"settings": {}}, fenetre=LEWIS_OCTOBRE) == (
        date(2026, 10, 1),
        date(2026, 10, 31),
        PERIODE_MOIS_CIVIL,
    )


def test_bornes_sur_la_periode_des_variables_si_reglee():
    societe = {"settings": {CLE_PERIODE: PERIODE_VARIABLES}}
    assert ap.bornes_de_la_societe("c", 2026, 10, societe=societe, fenetre=LEWIS_OCTOBRE) == (
        *LEWIS_OCTOBRE,
        PERIODE_VARIABLES,
    )


def test_bornes_arretees_a_la_sortie():
    societe = {"settings": {CLE_PERIODE: PERIODE_VARIABLES}}
    debut, fin, _ = ap.bornes_de_la_societe(
        "c", 2026, 10, sortie="2026-10-15", societe=societe, fenetre=LEWIS_OCTOBRE
    )
    assert (debut, fin) == (date(2026, 9, 21), date(2026, 10, 15))
    debut, fin, _ = ap.bornes_de_la_societe("c", 2026, 10, sortie="2026-10-15", societe={"settings": {}})
    assert (debut, fin) == (date(2026, 10, 1), date(2026, 10, 15))


def test_bornes_lues_en_base_sans_fiche_societe(monkeypatch):
    monkeypatch.setattr(ap, "_settings_de_la_societe", lambda c: {CLE_PERIODE: PERIODE_VARIABLES})
    debut, fin, periode = ap.bornes_de_la_societe("c", 2026, 10, fenetre=LEWIS_OCTOBRE)
    assert (debut, fin, periode) == (*LEWIS_OCTOBRE, PERIODE_VARIABLES)


def _bandeau(periode_ap=None):
    en_tete = {
        "annee": 2026,
        "mois": 10,
        "date_debut_variables": "2026-09-21",
        "date_fin_variables": "2026-10-25",
    }
    if periode_ap:
        en_tete["periode_activite_partielle"] = periode_ap
    return construire_bandeau({"en_tete": en_tete})


def test_le_bulletin_imprime_la_periode_sous_les_variables():
    bandeau = _bandeau(ap.libelle_de_la_periode(date(2026, 10, 1), date(2026, 10, 31), PERIODE_MOIS_CIVIL))
    assert bandeau["variables"] == "du 21/09/2026 au 25/10/2026"
    assert bandeau["activite_partielle"] == "du 01/10/2026 au 31/10/2026 (mois civil)"


def test_la_periode_des_variables_est_dite():
    bandeau = _bandeau(ap.libelle_de_la_periode(*LEWIS_OCTOBRE, PERIODE_VARIABLES))
    assert bandeau["activite_partielle"] == "du 21/09/2026 au 25/10/2026 (période des variables)"


def test_sans_activite_partielle_rien_n_est_imprime():
    assert _bandeau()["activite_partielle"] == ""


def test_l_empreinte_ne_change_qu_hors_du_mois_civil():
    defaut = parametres_societe_pour_empreinte({"settings": {}}, 2026)
    assert CLE_PERIODE not in defaut
    assert parametres_societe_pour_empreinte({"settings": {CLE_PERIODE: PERIODE_MOIS_CIVIL}}, 2026) == defaut
    regle = parametres_societe_pour_empreinte({"settings": {CLE_PERIODE: PERIODE_VARIABLES}}, 2026)
    assert regle[CLE_PERIODE] == PERIODE_VARIABLES


def test_le_complement_dit_maintien_de_salaire():
    assert mnap.LIBELLE_COMPLEMENT == "Complément employeur activité partielle (maintien de salaire)"
    ancien = {"prime_id": "complement_activite_partielle", "libelle": "Complément employeur activité partielle", "montant": 10.0}
    primes = mnap.avec_complement([ancien, {"libelle": "Prime", "montant": 5.0}], 12.5)
    assert [p["libelle"] for p in primes] == ["Prime", mnap.LIBELLE_COMPLEMENT]
    assert mnap.sans_activite_partielle(primes) == [{"libelle": "Prime", "montant": 5.0}]


def test_la_periode_s_enregistre_sans_toucher_aux_autres_reglages(monkeypatch):
    ecrit = {}

    class _Req:
        def update(self, valeur):
            ecrit.update(valeur)
            return self

        def eq(self, *a):
            return self

        def execute(self):
            return self

    class _Db:
        def table(self, nom):
            assert nom == "companies"
            return _Req()

    monkeypatch.setattr(ap, "_settings_de_la_societe", lambda c: {"paniers_non_soumis_dans_mns": True})
    monkeypatch.setattr(ap, "_db", lambda: _Db())
    assert ap.enregistrer_periode("c", PERIODE_VARIABLES) == PERIODE_VARIABLES
    assert ecrit == {"settings": {"paniers_non_soumis_dans_mns": True, CLE_PERIODE: PERIODE_VARIABLES}}
    with pytest.raises(ValueError):
        ap.enregistrer_periode("c", "trimestre")
