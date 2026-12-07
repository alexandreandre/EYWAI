"""CP-MAINT (appel Alexandre–Elsa du 03/12, M21) : congés payés au maintien chaque mois.

Décision du groupe : les congés se paient au maintien chaque mois, sans dixième ; le
groupe régularise une fois par an (Cartol, en mai). Martine versait chaque mois le
plus favorable des deux.

Sources ouvertes le 06/12/2026 : C. trav. L3141-24 (Légifrance, version du 24/04/2024),
I le dixième, II « ne peut être inférieure » au maintien, sans dire quand comparer ;
service-public F33359 : « C'est le montant le plus avantageux qui est versé ».

D'où un réglage par société, dormant par défaut :
- sans réglage, chaque bulletin reste identique au centime (empreintes prises sur le
  commit 019e80121, avant le lot) ;
- « maintien » : le maintien chaque mois, l'écart avec le plus favorable gardé au
  bulletin ; à la fin de la période et à la sortie, une alerte donne le reste dû, à
  verser par une ligne « Régularisation de congés payés » ;
- l'indemnité compensatrice de fin de contrat compare toujours les deux.

Profils : heures, forfait jours, sortie en cours de mois (deux générateurs).
"""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest

from app.modules.payroll.engine.valorisation_conges import (
    CODE_ALERTE_REGULARISATION,
    LIBELLE_REGULARISATION_CONGES,
    MAINTIEN,
    PLUS_FAVORABLE,
    alerte_de_fin_de_periode,
    ecart_des_bulletins,
    ecart_du_mois,
    montant_regularise,
    parametres_de_valorisation,
    valider_valorisation_conges,
    valorisation_de_la_societe,
    valorisation_des_parametres,
)
from tests.unit.payroll.profils_salaries import SOCIETE, alertes, banc  # noqa: F401

pytestmark = pytest.mark.unit


# ------------------------------------------------------------------ domaine pur


def test_sans_reglage_le_plus_favorable():
    assert valorisation_des_parametres(None) == PLUS_FAVORABLE
    assert valorisation_des_parametres({}) == PLUS_FAVORABLE
    assert valorisation_des_parametres({"valorisation_conges": "autre"}) == PLUS_FAVORABLE
    assert valorisation_des_parametres({"valorisation_conges": "maintien"}) == MAINTIEN
    assert valorisation_de_la_societe({"settings": None}) == PLUS_FAVORABLE
    assert valorisation_de_la_societe({"settings": {"valorisation_conges": "maintien"}}) == MAINTIEN


def test_la_cle_n_est_posee_qu_au_maintien():
    """entreprise.json et l'empreinte : sans réglage, pas une clé de plus."""
    assert parametres_de_valorisation({"settings": {}}) == {}
    assert parametres_de_valorisation({"settings": {"valorisation_conges": "plus_favorable"}}) == {}
    assert parametres_de_valorisation({"settings": {"valorisation_conges": "maintien"}}) == {
        "valorisation_conges": "maintien"
    }


def test_validation_du_reglage():
    assert valider_valorisation_conges(None) is None
    assert valider_valorisation_conges("maintien") == "maintien"
    with pytest.raises(ValueError, match="Maintien chaque mois"):
        valider_valorisation_conges("dixieme")


def test_ecart_du_mois_jamais_negatif():
    assert ecart_du_mois(576.92, 800.0) == {"maintien": 576.92, "plus_favorable": 800.0, "ecart": 223.08}
    assert ecart_du_mois(900.0, 800.0) == {"maintien": 900.0, "plus_favorable": 900.0, "ecart": 0.0}


def test_la_ligne_de_regularisation_se_reconnait_accents_ou_non():
    lignes = [
        {"libelle": LIBELLE_REGULARISATION_CONGES, "gain": 120.0},
        {"libelle": "REGULARISATION DE CONGES PAYES 2026", "montant": 30.5},
        {"libelle": "Indemnité de congés payés", "gain": 500.0},
    ]
    assert montant_regularise(lignes) == 150.5
    assert ecart_des_bulletins(
        [{"valorisation_conges": {"ecart": 40.0}}, {"calcul_du_brut": [lignes[0]]}, {}]
    ) == {"ecart_avant_mois": 40.0, "regularise_avant_mois": 120.0}


PHOTO = {"valorisation": {"mode": "maintien", "debut": "2026-06-01", "ecart_avant_mois": 180.0, "regularise_avant_mois": 0.0}}


def test_alerte_seulement_au_dernier_mois_de_la_periode_ou_a_la_sortie():
    assert alerte_de_fin_de_periode(PHOTO, ecart_mois=20.0, regularise_mois=0.0, annee=2027, mois=4, sortie=False) is None
    alerte = alerte_de_fin_de_periode(PHOTO, ecart_mois=20.0, regularise_mois=0.0, annee=2027, mois=5, sortie=False)
    assert alerte["code"] == CODE_ALERTE_REGULARISATION
    assert alerte["montant"] == 200.0
    assert alerte["critique"] is False and alerte["severity"] == "warning"
    assert "du 01/06/2026 au 31/05/2027" in alerte["message"]
    assert "200,00 €" in alerte["message"] and LIBELLE_REGULARISATION_CONGES in alerte["message"]
    sortie = alerte_de_fin_de_periode(PHOTO, ecart_mois=0.0, regularise_mois=0.0, annee=2026, mois=11, sortie=True)
    assert sortie["montant"] == 180.0 and "à la sortie" in sortie["message"]


def test_une_fois_regularise_l_alerte_se_tait():
    assert alerte_de_fin_de_periode(PHOTO, ecart_mois=20.0, regularise_mois=200.0, annee=2027, mois=5, sortie=False) is None
    reste = alerte_de_fin_de_periode(PHOTO, ecart_mois=20.0, regularise_mois=150.0, annee=2027, mois=5, sortie=False)
    assert reste["montant"] == 50.0


def test_bulletins_d_avant_illisibles_l_alerte_le_dit():
    photo = {"valorisation": {"mode": "maintien", "debut": "2026-06-01", "ecart_avant_mois": None}}
    alerte = alerte_de_fin_de_periode(photo, ecart_mois=10.0, regularise_mois=0.0, annee=2027, mois=5, sortie=False)
    assert "n'ont pas pu être relus" in alerte["message"]


# ------------------------------------------------------------------ moteur


def _contexte(parametres_paie=None):
    """Un jour de congé de 7 h à 16,4836 €/h ; dixième de la période précédente plus favorable."""
    return SimpleNamespace(
        baremes={},
        duree_hebdo_contrat=35.0,
        entreprise={"parametres_paie": parametres_paie or {}},
        cumuls={
            "reference_dixieme_conges": {
                "coefficient_jours_evenements": 1.0,
                "periode_precedente": {"base": 40000.0, "droits": 25.0, "restants": 25.0},
                "periode_en_cours": {"base": None, "droits": 0.0, "restants": 0.0},
                "alertes": [],
            }
        },
        alertes_baremes=[],
    )


def test_moteur_sans_reglage_verse_le_dixieme_plus_favorable():
    from app.modules.payroll.engine.calcul_conges import calculer_indemnite_conges

    ctx = _contexte()
    resultat = calculer_indemnite_conges(ctx, 5.0, 16.4836)
    assert resultat["methode_retenue"] == "1/10ème"
    assert resultat["montant_indemnite"] == 800.0
    assert not hasattr(ctx, "valorisation_conges_du_mois")


def test_moteur_au_maintien_verse_le_maintien_et_garde_l_ecart():
    from app.modules.payroll.engine.calcul_conges import calculer_indemnite_conges

    ctx = _contexte({"valorisation_conges": "maintien"})
    resultat = calculer_indemnite_conges(ctx, 5.0, 16.4836)
    assert resultat["methode_retenue"] == "Maintien"
    assert resultat["montant_indemnite"] == resultat["montant_retenue"] == 576.93
    assert ctx.valorisation_conges_du_mois == {"maintien": 576.93, "plus_favorable": 800.0, "ecart": 223.07}


# ------------------------------------------------------- bulletin complet (bac à sable)

#: Un congé du lundi 5 au vendredi 9/10/2026 (5 jours), au planning prévu : avant la
#: sortie du 15/10 du profil « sortie en cours de mois ».
CONGES = {j: "conges_payes" for j in (5, 6, 7, 8, 9)}
PROFILS_CP = ("heures", "forfait_jours", "sortie_en_cours_de_mois")


@pytest.fixture
def dixieme_favorable(monkeypatch, banc):  # noqa: F811
    """Le dixième de la période précédente vaut 60 000 € (droits 25 j, ouvrés) : il dépasse le
    maintien. La période de référence commence le 1er novembre : octobre 2026 est son dernier mois."""
    from app.modules.absences.application import queries as absences_queries
    from app.modules.payroll.infrastructure import reference_dixieme
    from app.shared.domain.dixieme_conges import BaseDixieme

    banc.base.tables["company_leave_settings"] = [
        {"company_id": SOCIETE, "cp_reference_period_start_month": 11, "cp_counting_unit": "ouvre"}
    ]
    monkeypatch.setattr(
        absences_queries,
        "get_absence_balances_for_payslip",
        lambda *_a, **_k: {
            "conges_payes_periode_precedente": {"acquis": 25.0, "solde": 25.0},
            "conges_payes": {"acquis": 20.0, "solde": 20.0},
        },
    )
    monkeypatch.setattr(
        reference_dixieme, "base_de_reference", lambda *_a, **_k: BaseDixieme(60000.0)
    )
    return banc


def _reglage(banc, valeur):  # noqa: F811
    societe = banc.base.tables["companies"][0]
    reglages = dict(societe.get("settings") or {})
    if valeur is None:
        reglages.pop("valorisation_conges", None)
    else:
        reglages["valorisation_conges"] = valeur
    societe["settings"] = reglages


def _lignes_cp(donnees: dict) -> list[tuple]:
    return [
        (l.get("libelle"), l.get("gain"), l.get("perte"))
        for l in donnees.get("details_conges") or []
    ]


def _empreinte(donnees: dict) -> str:
    return hashlib.sha256(
        json.dumps(donnees, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


#: Empreintes de `payslip_data`, calculées sur le commit 019e80121 (avant CP-MAINT)
#: par ce même test : sans réglage, le bulletin doit rester identique à l'octet.
EMPREINTES_AVANT_CP_MAINT = {
    # brut 3 123,09 ; « Indemnité de congés payés (règle du 1/10ème) » 1 200,00 (maintien 576,91)
    "heures": "5aef49529b63f433fa4c6286268a397e984b8fd0c0e2a5eedbe041d7faf6e3f9",
    # brut 4 430,92 ; dixième 1 200,00 (maintien 969,08)
    "forfait_jours": "6cb4a81ef6ec1a5efb2cb9a3d1f5abdbb3d62472e2ea3b9440fc22df1979bebc",
    # brut 14 289,67 ; dixième 1 200,00, plus l'indemnité compensatrice du CDD
    "sortie_en_cours_de_mois": "65912d3b3375be43b048713836771cab0caace51fd07d9f0d69ccc15630bae2a",
}


@pytest.mark.parametrize("profil", PROFILS_CP)
def test_sans_reglage_le_bulletin_est_identique_a_avant_le_lot(dixieme_favorable, profil):
    _reglage(dixieme_favorable, None)
    donnees = dixieme_favorable.generer(profil, jours=CONGES)
    assert "valorisation_conges" not in donnees
    assert CODE_ALERTE_REGULARISATION not in alertes(donnees)
    assert _empreinte(donnees) == EMPREINTES_AVANT_CP_MAINT[profil]


@pytest.mark.parametrize("profil", PROFILS_CP)
def test_reglage_explicite_plus_favorable_egal_sans_reglage(dixieme_favorable, profil):
    _reglage(dixieme_favorable, None)
    sans = dixieme_favorable.generer(profil, jours=CONGES)
    _reglage(dixieme_favorable, "plus_favorable")
    explicite = dixieme_favorable.generer(profil, jours=CONGES)
    assert _empreinte(sans) == _empreinte(explicite)


def _indemnite(donnees: dict) -> float:
    return round(sum(float(g or 0) for lib, g, _p in _lignes_cp(donnees) if "indemnit" in str(lib).lower()
                     and "compensatrice" not in str(lib).lower()), 2)


def _retenue(donnees: dict) -> float:
    return round(sum(float(p or 0) for lib, _g, p in _lignes_cp(donnees) if "absence" in str(lib).lower()), 2)


def _alerte(donnees: dict) -> dict | None:
    return next(
        (a for a in donnees.get("alertes_baremes") or [] if a.get("code") == CODE_ALERTE_REGULARISATION),
        None,
    )


def _bulletin_de_septembre(ecart: float) -> dict:
    return {
        "id": "bulletin-septembre",
        "employee_id": None,
        "company_id": SOCIETE,
        "year": 2026,
        "month": 9,
        "contract_period_id": None,
        "origine": None,
        "payslip_data": {"salaire_brut": 2500.0, "valorisation_conges": {"mode": "maintien", "ecart": ecart}},
    }


@pytest.mark.parametrize("profil", PROFILS_CP)
def test_au_maintien_le_mois_verse_le_maintien_et_la_fin_de_periode_alerte(dixieme_favorable, profil):
    """Octobre 2026 est le dernier mois de la période (du 01/11/2025 au 31/10/2026) : l'alerte
    donne l'écart du mois plus celui de septembre (50 €), et se tait une fois régularisé."""
    from tests.unit.payroll.profils_salaries import fiche

    banc_ = dixieme_favorable
    _reglage(banc_, None)
    sans = banc_.generer(profil, jours=CONGES)

    _reglage(banc_, "maintien")
    septembre = _bulletin_de_septembre(50.0)
    septembre["employee_id"] = fiche(profil)["id"]
    banc_.base.tables["payslips"] = [septembre]
    avec = banc_.generer(profil, jours=CONGES)

    bloc = avec["valorisation_conges"]
    assert bloc["mode"] == "maintien"
    # Le mois paie le maintien : indemnité = retenue, et l'écart est ce que le plus favorable versait de plus.
    assert _lignes_cp(avec)
    assert _indemnite(avec) == _retenue(avec)
    assert bloc["ecart"] == round(_indemnite(sans) - _indemnite(avec), 2)
    if profil == "sortie_en_cours_de_mois":
        # La précarité et l'indemnité compensatrice du CDD suivent le brut du contrat : elles
        # baissent aussi ; la régularisation saisie les rétablit.
        assert avec["salaire_brut"] < round(sans["salaire_brut"] - bloc["ecart"], 2)
    else:
        assert round(avec["salaire_brut"], 2) == round(sans["salaire_brut"] - bloc["ecart"], 2)
    assert bloc["ecart"] > 0, "le dixième doit être plus favorable dans ce cas"
    assert "selon le réglage de la société" in (avec.get("arbitrage_conges") or "")
    attendu = round(bloc["ecart"] + 50.0, 2)
    alerte = _alerte(avec)
    assert alerte is not None and alerte["montant"] == attendu
    assert alerte["critique"] is False

    # La RH saisit la régularisation : le reste dû tombe à zéro, l'alerte se tait.
    regularise = banc_.generer(
        profil,
        jours=CONGES,
        saisies=[{"name": LIBELLE_REGULARISATION_CONGES, "amount": attendu}],
    )
    assert regularise["valorisation_conges"]["regularise"] == attendu
    assert _alerte(regularise) is None


def _sans_empreinte_des_entrees(donnees: dict) -> dict:
    copie = json.loads(json.dumps(donnees, default=str))
    (copie.get("parametres") or {}).pop("empreinte_entrees", None)
    return copie


@pytest.mark.parametrize("profil", ("heures", "forfait_jours"))
def test_au_maintien_un_bulletin_sans_conge_ne_change_que_d_empreinte(dixieme_favorable, profil):
    """Hors du dernier mois de la période et de la sortie, un mois sans congé garde ses lignes et
    ses montants. Seule l'empreinte des entrées change (le réglage en fait partie) : le brouillon
    passe « À recalculer », et sa régénération le redonne à l'identique."""
    dixieme_favorable.base.tables["company_leave_settings"][0]["cp_reference_period_start_month"] = 6
    _reglage(dixieme_favorable, None)
    sans = dixieme_favorable.generer(profil)
    _reglage(dixieme_favorable, "maintien")
    avec = dixieme_favorable.generer(profil)
    assert "valorisation_conges" not in avec
    assert sans["parametres"]["empreinte_entrees"] != avec["parametres"]["empreinte_entrees"]
    assert _empreinte(_sans_empreinte_des_entrees(sans)) == _empreinte(_sans_empreinte_des_entrees(avec))
