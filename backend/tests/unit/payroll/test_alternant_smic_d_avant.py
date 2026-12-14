"""Alternant payé en pourcentage du SMIC : une hausse qui n'est pas arrivée sur la fiche.

Le salaire d'un apprenti vient de sa fiche. Il n'était comparé qu'au minimum légal :
un apprenti payé au-dessus (54 % quand la loi dit 53 %, convention ou contrat)
restait à l'ancien montant après une hausse du SMIC, sans que rien ne le dise.

SMIC horaire : 12,02 € au 01/01/2026, 12,31 € au 01/06/2026, 12,51 € au 01/12/2026
(décret n° 2026-1082 du 25/11/2026), soit 1 823,03 €, 1 867,02 € et 1 897,35 € par mois.
Salaires inventés.
"""

from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.payroll.engine.controles_convention import (
    CODE_ALTERNANT_SMIC_D_AVANT,
    controle_alternant_au_smic_d_avant,
)

pytestmark = pytest.mark.unit

SMIC = {
    "annee": 2026,
    "historique": [
        {"date_debut": "2026-01-01", "cas_general": 12.02},
        {"date_debut": "2026-06-01", "cas_general": 12.31},
        {"date_debut": "2026-12-01", "cas_general": 12.51},
    ],
    "cas_general": 12.51,
}
DECEMBRE = date(2026, 12, 31)


def _ctx(*, periode=DECEMBRE, duree=35.0, apprenti=True, pro=False, smic=SMIC):
    return SimpleNamespace(
        is_apprenti=apprenti,
        is_professionnalisation=pro,
        date_fin_periode=periode,
        duree_hebdo_contrat=duree,
        baremes={"smic": smic},
    )


@pytest.mark.parametrize(
    "salaire, pourcentage, au_smic_du_jour",
    [
        (653.46, 35, "664,07"),
        (1008.19, 54, "1 024,57"),
        (1008.17, 54, "1 024,57"),  # deux centimes d'écart d'arrondi
        (1026.86, 55, "1 043,54"),
        (1250.90, 67, "1 271,22"),
        (1493.62, 80, "1 517,88"),
        (1213.59, 65, "1 233,28"),  # calculé sur 151,67 h
        (1867.02, 100, "1 897,35"),
    ],
)
def test_un_pourcentage_du_smic_d_avant_se_dit(salaire, pourcentage, au_smic_du_jour):
    (alerte,) = controle_alternant_au_smic_d_avant(_ctx(), salaire)
    assert alerte["code"] == CODE_ALTERNANT_SMIC_D_AVANT
    assert alerte["critique"] is False
    message = alerte["message"]
    assert f"{pourcentage} % du SMIC d'avant le 01/12/2026" in message
    assert f"au SMIC de ce mois : {au_smic_du_jour} €" in message
    assert "« Changer le salaire »" in message and "date d'effet 01/12/2026" in message
    assert "apprenti" in message


def test_deux_hausses_manquees_disent_la_premiere():
    # 55 % de 1 823,03 € : resté au SMIC de janvier.
    (alerte,) = controle_alternant_au_smic_d_avant(_ctx(), 1002.67)
    assert "55 % du SMIC d'avant le 01/06/2026" in alerte["message"]
    assert "1 043,54 €" in alerte["message"]


def test_un_contrat_de_professionnalisation_aussi():
    (alerte,) = controle_alternant_au_smic_d_avant(_ctx(apprenti=False, pro=True), 1306.91)
    assert "70 % du SMIC d'avant le 01/12/2026" in alerte["message"]
    assert "contrat de professionnalisation" in alerte["message"]


def test_un_temps_partiel_se_compare_a_sa_duree():
    # 28 h sur 35 : 55 % de 1 867,02 € × 0,8 = 821,49 €.
    (alerte,) = controle_alternant_au_smic_d_avant(_ctx(duree=28.0), 821.49)
    assert "55 %" in alerte["message"] and "834,83 €" in alerte["message"]


@pytest.mark.parametrize(
    "salaire, pourquoi",
    [
        (1043.54, "déjà au SMIC du jour (55 %)"),
        (1150.00, "aucun pourcentage entier"),
        (1008.25, "quatre centimes au-dessus de 54 % sur 151,67 h"),
        (1008.15, "quatre centimes en dessous"),
        (448.08, "24 % : sous 25 %"),
        (2053.72, "110 % : pas un pourcentage d'alternant"),
        (0.0, "pas de salaire"),
        (None, "pas de salaire"),
    ],
)
def test_pas_de_fausse_alerte(salaire, pourquoi):
    assert controle_alternant_au_smic_d_avant(_ctx(), salaire) == [], pourquoi


@pytest.mark.parametrize("periode", [date(2026, 10, 31), date(2026, 11, 30)])
def test_un_bulletin_d_avant_la_hausse_ne_dit_rien(periode):
    assert controle_alternant_au_smic_d_avant(_ctx(periode=periode), 1008.19) == []


def test_janvier_2027_le_dit_encore():
    (alerte,) = controle_alternant_au_smic_d_avant(_ctx(periode=date(2027, 1, 31)), 1008.19)
    assert "54 % du SMIC d'avant le 01/12/2026" in alerte["message"]


@pytest.mark.parametrize(
    "champs",
    [
        {"apprenti": False},
        {"periode": None},
        {"smic": {}},
        {"smic": {"cas_general": 12.51}},
        {"smic": {**SMIC, "historique": SMIC["historique"][-1:]}},
    ],
    ids=["pas_alternant", "sans_periode", "sans_smic", "sans_palier", "un_seul_palier"],
)
def test_il_manque_une_donnee_rien(champs):
    assert controle_alternant_au_smic_d_avant(_ctx(**champs), 1008.19) == []


@pytest.mark.parametrize("forfait", [False, True], ids=["aux_heures", "au_forfait_jours"])
@pytest.mark.parametrize("mois, attendu", [(11, 0), (12, 1)])
def test_les_deux_generateurs_la_portent(tmp_path, monkeypatch, forfait, mois, attendu):
    import httpx

    from app.core.paths import payroll_engine_root
    from app.modules.payroll.documents import payslip_run_forfait, payslip_run_heures
    from app.modules.payroll.engine.controles_convention import (
        extraire_messages_alertes_rh,
    )

    from .test_annee_des_baremes import _baremes, _dossier_salarie

    def reseau_interdit(*_a, **_k):
        raise AssertionError("appel réseau pendant un test unitaire")

    monkeypatch.setattr(httpx.Client, "send", reseau_interdit)
    dossier = _dossier_salarie(tmp_path, mois)
    contrat = json.loads((dossier / "contrat.json").read_text(encoding="utf-8"))
    contrat["salarie"].update(adresse={"code_postal": "39100"}, date_naissance="2005-03-02")
    contrat["contrat"].update(type_contrat="Apprentissage", date_entree="2026-09-01")
    if forfait:
        contrat["contrat"].update(is_forfait_jour=True, statut="Cadre")
    contrat["remuneration"]["salaire_de_base"]["valeur"] = 1008.19
    (dossier / "contrat.json").write_text(json.dumps(contrat), encoding="utf-8")
    entreprise = json.loads((dossier / "entreprise.json").read_text(encoding="utf-8"))
    entreprise["entreprise"].setdefault("identification", {})["adresse"] = {"code_postal": "39100"}
    (dossier / "entreprise.json").write_text(json.dumps(entreprise), encoding="utf-8")
    calculer = (
        payslip_run_forfait.run_payslip_generation_forfait
        if forfait
        else payslip_run_heures.run_payslip_generation_heures
    )
    bulletin = calculer(
        dossier, 2026, mois, payroll_engine_root(),
        baremes_override={**_baremes(), "smic": SMIC}, persister=False,
    )
    codes = [a["code"] for a in bulletin["alertes_baremes"]]
    assert codes.count(CODE_ALTERNANT_SMIC_D_AVANT) == attendu
    # Lue telle quelle dans la liste du mois.
    assert sum("SMIC d'avant" in m for m in extraire_messages_alertes_rh(bulletin)) == attendu
