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
from datetime import date
from types import SimpleNamespace

import pytest

from app.modules.payroll.engine.valorisation_conges import (
    CODE_ALERTE_LECTURE,
    CODE_ALERTE_REGULARISATION,
    CODE_ALERTE_TROP_VERSE,
    LIBELLE_REGULARISATION_CONGES,
    MAINTIEN,
    MAINTIEN_REGULARISATION,
    PLUS_FAVORABLE,
    alerte_de_regularisation,
    bloc_et_alerte_du_bulletin,
    ecart_du_mois,
    montant_regularise,
    mouvement_du_bulletin,
    parametres_de_valorisation,
    restes_par_periode,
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
    assert valider_valorisation_conges("maintien_regularisation") == "maintien_regularisation"
    with pytest.raises(ValueError, match="régularisation au dixième une fois par an"):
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
    assert mouvement_du_bulletin(2026, 9, {"ecart": 40.0, "regularise": 120.0}) == {
        "annee": 2026, "mois": 9, "ecart": 40.0, "regularise": 120.0, "absorbe": 0.0,
    }
    assert mouvement_du_bulletin(2026, 9, None) is None


def _mv(annee, mois, ecart=0.0, regularise=0.0, absorbe=0.0):
    return {"annee": annee, "mois": mois, "ecart": ecart, "regularise": regularise, "absorbe": absorbe}


#: Période du 01/06/2026 au 31/05/2027 : 180 € gardés en octobre.
OCTOBRE = _mv(2026, 10, ecart=180.0)


def _alerte_pure(mouvements, annee, mois, sortie=False):
    return alerte_de_regularisation(mouvements, mois_debut=6, annee=annee, mois=mois, sortie=sortie)


def test_alerte_seulement_au_dernier_mois_de_la_periode_ou_a_la_sortie():
    assert _alerte_pure([OCTOBRE, _mv(2027, 4, ecart=20.0)], 2027, 4) is None
    alerte = _alerte_pure([OCTOBRE, _mv(2027, 5, ecart=20.0)], 2027, 5)
    assert alerte["code"] == CODE_ALERTE_REGULARISATION
    assert alerte["montant"] == 200.0
    assert alerte["critique"] is False and alerte["severity"] == "warning"
    assert "du 01/06/2026 au 31/05/2027" in alerte["message"]
    assert "200,00 €" in alerte["message"] and LIBELLE_REGULARISATION_CONGES in alerte["message"]
    assert "à la fin de la période" in alerte["message"]
    sortie = _alerte_pure([OCTOBRE, _mv(2026, 11)], 2026, 11, sortie=True)
    assert sortie["montant"] == 180.0 and "à la sortie" in sortie["message"]


def test_au_maintien_seul_le_reste_du_se_dit_une_fois_par_an():
    """Retour du 28/12/2026 : au réglage « Maintien », pas d'alerte dans l'année. Le reste
    dû (L3141-24) se dit au dernier mois de la période et à la sortie, en point à arbitrer."""
    def alerte(mouvements, annee, mois, sortie=False):
        return alerte_de_regularisation(
            mouvements, mois_debut=6, annee=annee, mois=mois, sortie=sortie, mode=MAINTIEN
        )

    mai = alerte([OCTOBRE, _mv(2027, 5)], 2027, 5)
    assert mai["montant"] == 180.0 and mai["a_arbitrer"] is True and mai["severity"] == "info"
    assert "le dixième donnait 180,00 € de plus" in mai["message"] and "L3141-24" in mai["message"]
    assert len(mai["message"]) < 260
    # Les mois suivants se taisent, jusqu'au dernier mois de la période d'après.
    for annee, mois in ((2026, 11), (2027, 1), (2027, 6), (2027, 12)):
        assert alerte([OCTOBRE, _mv(2027, 5), _mv(annee, mois)], annee, mois) is None
    assert alerte([OCTOBRE, _mv(2028, 5)], 2028, 5)["montant"] == 180.0
    assert alerte([OCTOBRE, _mv(2026, 11)], 2026, 11, sortie=True)["montant"] == 180.0


@pytest.mark.parametrize("mode", [MAINTIEN, MAINTIEN_REGULARISATION])
def test_au_maintien_le_dixieme_non_calculable_se_dit_une_fois(mode):
    """Bulletins d'avant absents : rien le mois du congé, un rappel au dernier mois."""
    ctx = _contexte_bulletin(mode, calcule=dict(CALCULE, plus_favorable=576.93, ecart=0.0))
    ctx.dixieme_conges_a_verifier = True
    bloc, alertes_ = bloc_et_alerte_du_bulletin(ctx, [], 2026, 11, sortie=False)
    assert alertes_ == [] and bloc["dixieme_a_verifier"] is True

    garde = mouvement_du_bulletin(2026, 11, bloc)
    decembre = {**_mv(2026, 12), "dixieme_a_verifier": True}
    mai = _contexte_bulletin(mode, historique=[garde, decembre])
    _, alertes_ = bloc_et_alerte_du_bulletin(mai, [], 2027, 5, sortie=False)
    assert _codes(alertes_) == ["conges_dixieme_non_compare"]
    assert "11/2026, 12/2026" in alertes_[0]["message"] and alertes_[0]["a_arbitrer"] is True
    # La période suivante ne le répète pas.
    assert bloc_et_alerte_du_bulletin(
        _contexte_bulletin(mode, historique=[garde, decembre]), [], 2028, 5, sortie=False
    ) == (None, [])


def test_l_alerte_des_bulletins_deja_calcules_ne_s_affiche_plus_au_maintien():
    from app.modules.payroll.engine.controles_convention import (
        avertissements_de_generation,
        extraire_alertes_rh_depuis_bulletin,
    )

    ancienne = {"code": "dixieme_conges_a_verifier", "message": "Bulletin 06/2025 absent : …"}
    for mode, vu in ((MAINTIEN, False), (MAINTIEN_REGULARISATION, False), (PLUS_FAVORABLE, True), (None, True)):
        donnees = {"alertes_baremes": [ancienne], **({"valorisation_conges": {"mode": mode}} if mode else {})}
        assert bool(avertissements_de_generation(donnees)) is vu
        assert bool(extraire_alertes_rh_depuis_bulletin(donnees)) is vu


def test_une_fois_regularise_l_alerte_se_tait():
    assert _alerte_pure([OCTOBRE, _mv(2027, 5, ecart=20.0, regularise=200.0)], 2027, 5) is None
    reste = _alerte_pure([OCTOBRE, _mv(2027, 5, ecart=20.0, regularise=150.0)], 2027, 5)
    assert reste["montant"] == 50.0


def test_regularisation_tardive_solde_d_abord_la_periode_close():
    """D1 : 300 € gardés sur la période 2026-2027, l'alerte de mai ignorée, 300 € saisis en
    juin. En juin, plus de reste ; la période suivante n'est pas réduite de 300 €."""
    gardes = [_mv(2026, 10, ecart=300.0), _mv(2027, 5)]
    mai = _alerte_pure(gardes, 2027, 5)
    assert mai["montant"] == 300.0

    # Tant que la période close a un reste, l'alerte revient chaque mois, période et montant.
    for annee, mois in ((2027, 6), (2027, 7), (2027, 11)):
        chaque_mois = _alerte_pure([*gardes, _mv(annee, mois)], annee, mois)
        assert chaque_mois["montant"] == 300.0
        assert "du 01/06/2026 au 31/05/2027 (close) : 300,00 €" in chaque_mois["message"]
        assert "dès ce mois" in chaque_mois["message"]
        assert chaque_mois["periodes"] == [{"debut": "2026-06-01", "fin": "2027-05-31", "reste": 300.0}]

    juin = [*gardes, _mv(2027, 6, regularise=300.0)]
    assert _alerte_pure(juin, 2027, 6) is None
    assert restes_par_periode(juin, 6) == {date(2026, 6, 1): 0.0, date(2027, 6, 1): 0.0}

    # La période 2027-2028 garde ses propres écarts : 40 € en octobre, dus en mai 2028.
    suite = [*juin, _mv(2027, 10, ecart=40.0)]
    assert _alerte_pure([*suite, _mv(2028, 5)], 2028, 5)["montant"] == 40.0


def test_l_excedent_d_une_regularisation_compte_pour_la_periode_du_mois():
    """Versé au-delà des périodes closes : l'excédent vient en avance sur la période en cours."""
    mouvements = [_mv(2026, 10, ecart=100.0), _mv(2027, 6, regularise=150.0), _mv(2027, 10, ecart=80.0)]
    assert restes_par_periode(mouvements, 6) == {date(2026, 6, 1): 0.0, date(2027, 6, 1): 30.0}
    assert _alerte_pure([*mouvements, _mv(2028, 5)], 2028, 5)["montant"] == 30.0


# ------------------------------------------------- bloc du bulletin (photographie)


def _contexte_bulletin(mode=MAINTIEN_REGULARISATION, *, historique=(), calcule=None, lecture="ok", mois_debut=6):
    valorisation = {"lecture": lecture, "mois_debut": mois_debut}
    if lecture == "ok":
        valorisation["historique"] = list(historique)
    ctx = SimpleNamespace(
        entreprise={"parametres_paie": {} if mode == PLUS_FAVORABLE else {"valorisation_conges": mode}},
        cumuls={"reference_dixieme_conges": {"valorisation": valorisation}},
    )
    if calcule is not None:
        ctx.valorisation_conges_du_mois = calcule
    return ctx


def _bloc_alerte(*args, **kwargs):
    """(bloc, alerte de régularisation ou de lecture) ; les autres alertes se testent à part."""
    bloc, alertes = bloc_et_alerte_du_bulletin(*args, **kwargs)
    principales = [a for a in alertes if a["code"] in (CODE_ALERTE_REGULARISATION, CODE_ALERTE_LECTURE)]
    assert len(principales) <= 1
    return bloc, (principales[0] if principales else None)


def _codes(alertes):
    return [a["code"] for a in alertes]


#: Le moteur au maintien : 576,93 € versés, le dixième aurait donné 800 €.
CALCULE = {"maintien": 576.93, "plus_favorable": 800.0, "ecart": 223.07}


def test_ecart_apres_correction_a_la_main_de_la_ligne():
    """D3 : maintien 576,93 €, dixième 800 €, ligne corrigée à 800 € : écart 0."""
    corrigee = [{"libelle": "Indemnité de congés payés", "gain": 800.0, "correction": {"type": "correction"}}]
    bloc, alerte = _bloc_alerte(_contexte_bulletin(calcule=CALCULE), corrigee, 2027, 5, sortie=False)
    assert bloc["ecart"] == 0.0 and bloc["verse"] == 800.0
    assert alerte is None
    # Corrigée à 700 € : reste 100 € (le plus avantageux moins le versé, jamais négatif).
    a_700 = [{**corrigee[0], "gain": 700.0}]
    bloc, alerte = _bloc_alerte(_contexte_bulletin(calcule=CALCULE), a_700, 2027, 5, sortie=False)
    assert bloc["ecart"] == 100.0 and alerte["montant"] == 100.0
    # Sans correction : l'écart du moteur, au centime.
    brute = [{"libelle": "Indemnité de congés payés", "gain": 576.93}]
    bloc, _ = _bloc_alerte(_contexte_bulletin(calcule=CALCULE), brute, 2027, 5, sortie=False)
    assert bloc["ecart"] == 223.07 and "verse" not in bloc


def test_ecart_nul_au_maintien_ni_reste_ni_alerte():
    nul = ecart_du_mois(900.0, 800.0)
    bloc, alerte = _bloc_alerte(
        _contexte_bulletin(calcule=nul), [{"libelle": "Indemnité de congés payés", "gain": 900.0}], 2027, 5, sortie=False
    )
    assert bloc["ecart"] == 0.0 and alerte is None
    bloc, alerte = _bloc_alerte(_contexte_bulletin(calcule=nul), [], 2026, 11, sortie=True)
    assert alerte is None


def test_retour_au_defaut_les_ecarts_gardes_restent_dus():
    """D2 : réglage retiré, la fin de période et la sortie signalent encore le reste dû,
    lu sur les bulletins, et la régularisation saisie au défaut le solde."""
    ctx = _contexte_bulletin(PLUS_FAVORABLE, historique=[OCTOBRE])
    assert _bloc_alerte(ctx, [], 2027, 4, sortie=False) == (None, None)
    bloc, alerte = _bloc_alerte(ctx, [], 2027, 5, sortie=False)
    assert alerte["montant"] == 180.0 and bloc["mode"] == PLUS_FAVORABLE
    _, sortie = _bloc_alerte(ctx, [], 2026, 12, sortie=True)
    assert sortie["montant"] == 180.0 and "à la sortie" in sortie["message"]
    regul = [{"libelle": LIBELLE_REGULARISATION_CONGES, "gain": 180.0}]
    bloc, alerte = _bloc_alerte(ctx, regul, 2027, 5, sortie=False)
    assert alerte is None and bloc["regularise"] == 180.0
    # Sans ligne de régularisation ni écart gardé : au défaut, rien, même la lecture échouée.
    assert _bloc_alerte(_contexte_bulletin(PLUS_FAVORABLE), [], 2027, 5, sortie=True) == (None, None)
    assert _bloc_alerte(_contexte_bulletin(PLUS_FAVORABLE, lecture="echec"), [], 2027, 5, sortie=True) == (None, None)


def test_au_defaut_la_regularisation_saisie_s_inscrit_meme_lecture_echouee():
    """R2 : société revenue au défaut, lecture en échec, 300 € saisis ce mois-là. Le bloc les
    garde (sinon ils ne sont inscrits nulle part, et réclamés chaque mois) et l'alerte dit
    que les bulletins d'avant n'ont pas été relus."""
    regul = [{"libelle": LIBELLE_REGULARISATION_CONGES, "gain": 300.0}]
    bloc, alertes = bloc_et_alerte_du_bulletin(
        _contexte_bulletin(PLUS_FAVORABLE, lecture="echec"), regul, 2027, 6, sortie=False
    )
    assert bloc is not None and bloc["regularise"] == 300.0 and bloc["mode"] == PLUS_FAVORABLE
    assert _codes(alertes) == [CODE_ALERTE_LECTURE]
    # Le mois suivant relit ce bulletin : les 300 € soldent la période close, plus rien n'est réclamé.
    juillet = _contexte_bulletin(
        PLUS_FAVORABLE, historique=[_mv(2026, 10, ecart=300.0), mouvement_du_bulletin(2027, 6, bloc)]
    )
    assert bloc_et_alerte_du_bulletin(juillet, [], 2027, 7, sortie=False) == (None, [])
    # Lecture réussie, aucun écart gardé : la ligne est inscrite quand même.
    bloc, alertes = bloc_et_alerte_du_bulletin(_contexte_bulletin(PLUS_FAVORABLE), regul, 2027, 2, sortie=False)
    assert bloc["regularise"] == 300.0 and alertes == []


def test_bulletins_d_avant_illisibles_l_alerte_le_dit():
    """D6 : au maintien, jamais silencieux, même un mois sans congé (sans bloc ajouté)."""
    bloc, alerte = _bloc_alerte(_contexte_bulletin(lecture="echec"), [], 2027, 2, sortie=False)
    assert bloc is None
    assert alerte["code"] == CODE_ALERTE_LECTURE and "n'ont pas pu être relus" in alerte["message"]
    bloc, alerte = _bloc_alerte(_contexte_bulletin(lecture="echec", calcule=CALCULE), [], 2027, 5, sortie=False)
    assert bloc["ecart"] == 223.07 and alerte["code"] == CODE_ALERTE_LECTURE
    # Photographie absente (référence du dixième en échec) : même alerte.
    sans_photo = SimpleNamespace(entreprise={"parametres_paie": {"valorisation_conges": MAINTIEN}}, cumuls={})
    assert _bloc_alerte(sans_photo, [], 2027, 2, sortie=False)[1]["code"] == CODE_ALERTE_LECTURE


def test_au_cdd_le_plancher_l1242_16_paie_deja_l_ecart():
    """D4 : 30 000 € sur le contrat pour 25 jours ; 10 jours pris, payés au maintien 100 €/j
    contre 120 €/j au dixième (200 € gardés) ; période en cours 17 500 €. Le minimum légal du
    CDD verse déjà l'écart : aucune régularisation demandée au-delà."""
    from app.modules.payroll.engine.iccp_fin_contrat import (
        PeriodeConges,
        indemnite_fin_de_contrat,
    )

    detail = indemnite_fin_de_contrat(
        [PeriodeConges("2025-2026", 12500.0, 10.0, 0.0), PeriodeConges("2026-2027", 17500.0, 15.0, 15.0)],
        taux=0.10,
        valeur_jour=100.0,
        plancher_contrat=True,
    ).resume()
    assert detail["plancher"] == 2000.0 and detail["total"] == 2000.0  # 3 000 − 10 × 100
    gardes = [_mv(2026, 3, ecart=200.0)]
    ctx = _contexte_bulletin(historique=gardes)
    bloc, alerte = _bloc_alerte(ctx, [], 2026, 10, sortie=True, detail_fin_contrat=detail)
    assert alerte is None
    assert bloc["absorbe_par_plancher"] == 250.0  # 2 000 − 1 750 retenus par période
    # Sans plancher (CDI), les 200 € restent dus à la sortie.
    _, alerte = _bloc_alerte(ctx, [], 2026, 10, sortie=True, detail_fin_contrat=None)
    assert alerte["montant"] == 200.0 and "à la sortie" in alerte["message"]
    # Le plancher n'est pas touché au défaut : seule l'alerte en tient compte.
    assert detail["total"] == 2000.0


def _detail_du_cdd(deja_verse=0.0):
    """10 jours pris pendant le contrat (période close, 12 000 €), 15 restants (18 000 €) ; un
    jour vaut 100 € au maintien, 120 € au dixième."""
    from app.modules.payroll.engine.iccp_fin_contrat import (
        PeriodeConges,
        indemnite_fin_de_contrat,
    )

    return indemnite_fin_de_contrat(
        [PeriodeConges("2025-2026", 12000.0, 10.0, 0.0), PeriodeConges("2026-2027", 18000.0, 15.0, 15.0)],
        taux=0.10,
        valeur_jour=100.0,
        plancher_contrat=True,
        deja_verse=deja_verse,
    ).resume()


def test_au_cdd_le_minimum_ne_repaie_pas_la_regularisation_deja_versee():
    """R3 : 10 jours, 1 000 € au maintien, 1 200 € au dixième, 200 € régularisés pendant le
    contrat, puis la sortie avec le minimum L1242-16. Rien n'est payé deux fois, aucune alerte."""
    sans_deduction = _detail_du_cdd()
    assert sans_deduction["total"] == 2000.0  # 3 000 − 1 000 : les 200 € versés deux fois
    detail = _detail_du_cdd(deja_verse=200.0)
    assert detail["plancher"] == 1800.0 and detail["total"] == 1800.0  # 3 000 − 1 000 − 200
    historique = [_mv(2026, 3, ecart=200.0), _mv(2026, 5, regularise=200.0)]
    bloc, alertes = bloc_et_alerte_du_bulletin(
        _contexte_bulletin(historique=historique), [], 2026, 10, sortie=True, detail_fin_contrat=detail
    )
    assert alertes == []
    assert "absorbe_par_plancher" not in (bloc or {})


def test_le_plancher_ne_vaut_jamais_un_trop_verse():
    """Ce que le minimum ajoute au-delà des écarts gardés est dû par la loi : ce n'est pas un
    trop-versé, il ne s'affiche pas comme tel."""
    bloc, alertes = bloc_et_alerte_du_bulletin(
        _contexte_bulletin(historique=[_mv(2026, 3, ecart=50.0)]), [], 2026, 10, sortie=True,
        detail_fin_contrat=_detail_du_cdd(),
    )
    assert alertes == [] and bloc["absorbe_par_plancher"] == 200.0  # brut : 2 000 − 1 800


def test_un_trop_verse_s_affiche():
    """R3 : un reste dû négatif (trop-versé) est affiché, jamais tu : à la fin de la période et
    à la sortie."""
    historique = [_mv(2026, 10, ecart=100.0), _mv(2027, 2, regularise=150.0)]
    fin = bloc_et_alerte_du_bulletin(_contexte_bulletin(historique=historique), [], 2027, 5, sortie=False)[1]
    assert _codes(fin) == [CODE_ALERTE_TROP_VERSE]
    assert fin[0]["montant"] == 50.0 and fin[0]["severity"] == "info" and fin[0]["critique"] is False
    assert "50,00 €" in fin[0]["message"] and "du 01/06/2026 au 31/05/2027" in fin[0]["message"]
    sortie = bloc_et_alerte_du_bulletin(_contexte_bulletin(historique=historique), [], 2027, 3, sortie=True)[1]
    assert _codes(sortie) == [CODE_ALERTE_TROP_VERSE] and "à la sortie" in sortie[0]["message"]
    # En cours de période, une avance n'est pas encore un trop-versé.
    assert bloc_et_alerte_du_bulletin(_contexte_bulletin(historique=historique), [], 2027, 3, sortie=False) == (None, [])


def test_au_maintien_le_minimum_compare_les_regularisations_du_contrat():
    """R3, moteur : au maintien, les régularisations de congés versées pendant le contrat
    (bulletins relus et ligne du mois) entrent dans ce que le minimum compare ; au défaut,
    le minimum ne change pas."""
    from app.modules.payroll.engine.valorisation_conges import (
        regularise_pendant_le_contrat,
    )

    historique = [_mv(2026, 3, ecart=200.0), _mv(2026, 5, regularise=150.0)]
    du_mois = [{"libelle": LIBELLE_REGULARISATION_CONGES, "gain": 50.0}]
    assert regularise_pendant_le_contrat(_contexte_bulletin(historique=historique), du_mois) == 200.0
    assert regularise_pendant_le_contrat(_contexte_bulletin(PLUS_FAVORABLE, historique=historique), du_mois) == 0.0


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


@pytest.mark.parametrize("mode", [MAINTIEN, MAINTIEN_REGULARISATION])
def test_moteur_au_maintien_le_dixieme_inconnu_ne_fait_pas_d_alerte(mode):
    """Retour du 28/12/2026 : la liste des bulletins absents n'a rien à faire au maintien."""
    from app.modules.payroll.engine.calcul_conges import calculer_indemnite_conges

    def calcul(parametres):
        ctx = _contexte(parametres)
        periode = ctx.cumuls["reference_dixieme_conges"]["periode_precedente"]
        periode.update(base=None, alertes=["Bulletins absents de Martine : 06/2025 à 09/2025."])
        return ctx, calculer_indemnite_conges(ctx, 5.0, 16.4836)

    ctx, resultat = calcul({"valorisation_conges": mode})
    assert resultat["montant_indemnite"] == 576.93
    assert ctx.alertes_baremes == [] and ctx.dixieme_conges_a_verifier is True
    # Une prime comptée dans la base est à vérifier, mais le dixième, lui, est comparé.
    compare = _contexte({"valorisation_conges": mode})
    compare.cumuls["reference_dixieme_conges"]["periode_precedente"]["alertes"] = ["Prime x : à vérifier."]
    calculer_indemnite_conges(compare, 5.0, 16.4836)
    assert compare.valorisation_conges_du_mois["ecart"] > 0
    assert not hasattr(compare, "dixieme_conges_a_verifier")
    au_defaut, _ = calcul({})
    [alerte] = au_defaut.alertes_baremes
    assert alerte["message"] == (
        "Bulletins absents de Martine : 06/2025 à 09/2025. "
        "Dixième non comparé, congés payés au maintien : salaires de la période d'acquisition incomplets."
    )


@pytest.mark.parametrize("mode", [MAINTIEN, MAINTIEN_REGULARISATION])
def test_moteur_au_maintien_verse_le_maintien_et_garde_l_ecart(mode):
    from app.modules.payroll.engine.calcul_conges import calculer_indemnite_conges

    ctx = _contexte({"valorisation_conges": mode})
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
    # Les heures du congé, gardées sur sa ligne depuis le 09/12/2026 pour l'onglet
    # « Détail » : aucun montant n'en dépend.
    conges = [{k: v for k, v in l.items() if k != "heures"} for l in donnees.get("details_conges") or []]
    donnees = {**donnees, "details_conges": conges}
    # La marque « grille » de l'impôt, pour la DSN (01/01/2027) : aucun montant non plus.
    synthese = donnees["synthese_net"]
    impot = {k: v for k, v in synthese["impot_prelevement_a_la_source"].items() if k != "grille"}
    donnees["synthese_net"] = {**synthese, "impot_prelevement_a_la_source": impot}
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


@pytest.mark.parametrize("mode", [MAINTIEN, MAINTIEN_REGULARISATION])
@pytest.mark.parametrize("profil", PROFILS_CP)
def test_au_maintien_le_mois_verse_le_maintien_et_la_fin_de_periode_alerte(dixieme_favorable, profil, mode):
    """Octobre 2026 est le dernier mois de la période (du 01/11/2025 au 31/10/2026) : l'alerte
    donne l'écart du mois plus celui de septembre (50 €), et se tait une fois régularisé."""
    from tests.unit.payroll.profils_salaries import fiche

    banc_ = dixieme_favorable
    _reglage(banc_, None)
    sans = banc_.generer(profil, jours=CONGES)

    _reglage(banc_, mode)
    septembre = _bulletin_de_septembre(50.0)
    septembre["employee_id"] = fiche(profil)["id"]
    banc_.base.tables["payslips"] = [septembre]
    avec = banc_.generer(profil, jours=CONGES)

    bloc = avec["valorisation_conges"]
    assert bloc["mode"] == mode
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
    # D7 : l'écart du mois se lit à l'onglet « Détail », sur la ligne de l'indemnité.
    explication = next(
        l.get("explication") for l in avec["details_conges"] if str(l.get("libelle")).startswith("Indemnité de congés payés")
    )
    assert f"{bloc['ecart']:,.2f} €".replace(",", " ").replace(".", ",") in explication
    attendu = round(bloc["ecart"] + 50.0, 2)
    alerte = _alerte(avec)
    assert alerte is not None and alerte["montant"] == attendu
    assert alerte["critique"] is False
    assert alerte.get("a_arbitrer", False) is (mode == MAINTIEN)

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
def test_au_maintien_un_bulletin_sans_conge_ne_change_pas(dixieme_favorable, profil):
    """Hors du dernier mois de la période et de la sortie, un mois sans congé garde ses lignes, ses
    montants et l'empreinte de ses entrées : poser le réglage ne le met pas « À recalculer »."""
    dixieme_favorable.base.tables["company_leave_settings"][0]["cp_reference_period_start_month"] = 6
    _reglage(dixieme_favorable, None)
    sans = dixieme_favorable.generer(profil)
    _reglage(dixieme_favorable, "maintien")
    avec = dixieme_favorable.generer(profil)
    assert "valorisation_conges" not in avec
    assert sans["parametres"]["empreinte_entrees"] == avec["parametres"]["empreinte_entrees"]
    assert _empreinte(_sans_empreinte_des_entrees(sans)) == _empreinte(_sans_empreinte_des_entrees(avec))


# ------------------------------------------- relecture, sortie, corrections (bac à sable)


@pytest.mark.parametrize("profil", ("heures", "forfait_jours"))
def test_retour_au_defaut_le_bulletin_signale_encore_les_ecarts_gardes(dixieme_favorable, profil):
    """D2 : les écarts se lisent sur les bulletins, quel que soit le réglage. Septembre a gardé
    50 € au maintien ; la société est revenue au défaut ; octobre, dernier mois de la période,
    les signale encore (et verse le plus favorable)."""
    from tests.unit.payroll.profils_salaries import fiche

    _reglage(dixieme_favorable, None)
    septembre = _bulletin_de_septembre(50.0)
    septembre["employee_id"] = fiche(profil)["id"]
    dixieme_favorable.base.tables["payslips"] = [septembre]
    donnees = dixieme_favorable.generer(profil, jours=CONGES)
    alerte = _alerte(donnees)
    assert alerte is not None and alerte["montant"] == 50.0
    assert donnees["valorisation_conges"]["mode"] == PLUS_FAVORABLE
    assert "1/10" in " ".join(str(l) for l, _g, _p in _lignes_cp(donnees))


@pytest.mark.parametrize("profil", ("heures", "forfait_jours"))
def test_au_maintien_ecart_nul_ni_alerte_ni_reste(dixieme_favorable, monkeypatch, profil):
    """Le maintien l'emporte (base du dixième 10 000 €) : écart nul, pas d'alerte en fin de période."""
    from app.modules.payroll.infrastructure import reference_dixieme
    from app.shared.domain.dixieme_conges import BaseDixieme

    monkeypatch.setattr(reference_dixieme, "base_de_reference", lambda *_a, **_k: BaseDixieme(10000.0))
    _reglage(dixieme_favorable, "maintien")
    donnees = dixieme_favorable.generer(profil, jours=CONGES)
    assert donnees["valorisation_conges"]["ecart"] == 0.0
    assert _alerte(donnees) is None


def test_sortie_hors_fin_de_periode_alerte_a_la_sortie(dixieme_favorable):
    """Sortie le 15/10/2026, période du 01/06/2026 au 31/05/2027 : l'alerte vient à la sortie,
    moins ce que le minimum légal du CDD verse déjà (D4)."""
    dixieme_favorable.base.tables["company_leave_settings"][0]["cp_reference_period_start_month"] = 6
    _reglage(dixieme_favorable, MAINTIEN_REGULARISATION)
    donnees = dixieme_favorable.generer("sortie_en_cours_de_mois", jours=CONGES)
    assert donnees.get("bulletin_de_sortie") is True
    bloc = donnees["valorisation_conges"]
    assert bloc["ecart"] > 0
    attendu = round(bloc["ecart"] - bloc.get("absorbe_par_plancher", 0.0), 2)
    alerte = _alerte(donnees)
    if attendu > 0:
        assert alerte["montant"] == attendu and "à la sortie" in alerte["message"]
    else:
        assert alerte is None


def test_sortie_d_un_cdi_hors_fin_de_periode_alerte_a_la_sortie(dixieme_favorable, monkeypatch):
    """Départ d'un CDI le 31/10/2026 (pas de minimum du CDD) : tout l'écart, « à la sortie »."""
    dixieme_favorable.base.tables["company_leave_settings"][0]["cp_reference_period_start_month"] = 6
    _reglage(dixieme_favorable, MAINTIEN_REGULARISATION)
    from app.modules.payroll.engine import bulletin as module_bulletin

    monkeypatch.setattr(module_bulletin, "_est_bulletin_de_sortie", lambda *_a, **_k: True)
    donnees = dixieme_favorable.generer("heures", jours=CONGES)
    bloc = donnees["valorisation_conges"]
    alerte = _alerte(donnees)
    assert bloc["ecart"] > 0 and "absorbe_par_plancher" not in bloc
    assert alerte["montant"] == bloc["ecart"] and "à la sortie" in alerte["message"]


def _ligne_de_l_indemnite(donnees: dict) -> dict:
    return next(l for l in donnees["details_conges"] if str(l.get("libelle")).startswith("Indemnité de congés payés"))


@pytest.mark.parametrize("profil", ("heures", "forfait_jours"))
def test_au_maintien_la_ligne_corrigee_au_dixieme_n_a_plus_d_ecart(dixieme_favorable, profil):
    """D3 : la RH corrige à la main l'indemnité au montant du dixième : écart 0, pas d'alerte."""
    from app.modules.payroll.engine.corrections_manuelles import CorrectionDeLigne

    _reglage(dixieme_favorable, "maintien")
    avant = dixieme_favorable.generer(profil, jours=CONGES)
    from app.modules.payroll.engine.codes_des_lignes import code_de_ligne_de_gain

    plus_favorable = avant["valorisation_conges"]["plus_favorable"]
    ligne = _ligne_de_l_indemnite(avant)
    # La ligne (jours × valeur d'un jour) se corrige par son taux.
    correction = CorrectionDeLigne(
        ligne=str(code_de_ligne_de_gain(ligne)),
        libelle="Indemnité de congés payés",
        motif="Dixième versé ce mois",
        taux=plus_favorable / float(ligne["quantite"]),
    )
    apres = dixieme_favorable.generer(
        profil, jours=CONGES, saisies=[correction.saisie_du_mois({})]
    )
    assert _indemnite(apres) == plus_favorable, "la correction doit porter sur la ligne"
    assert apres["valorisation_conges"]["ecart"] == 0.0
    assert apres["valorisation_conges"]["verse"] == plus_favorable
    assert _alerte(apres) is None


def test_la_regularisation_de_conges_n_alerte_pas_au_dixieme_de_sortie():
    """D5 : la ligne « Régularisation de congés payés » est une indemnité de congés, pas un
    rappel de salaire sans période : pas d'alerte de double compte."""
    from app.shared.domain.dixieme_conges import calculer_base_dixieme

    base = calculer_base_dixieme(3000.0, [{"libelle": LIBELLE_REGULARISATION_CONGES, "gain": 200.0}])
    assert not base.alertes
    assert base.base == 3000.0
    rappel = calculer_base_dixieme(3000.0, [{"libelle": "Régularisation salaire", "gain": 200.0}])
    assert any("double compte" in a for a in rappel.alertes)


def test_sortie_avec_regularisation_de_conges_sans_alerte_parasite(dixieme_favorable):
    """D5 au bulletin de sortie (calcul_brut) : la régularisation saisie ne déclenche pas
    `dixieme_sortie_a_verifier`."""
    _reglage(dixieme_favorable, "maintien")
    donnees = dixieme_favorable.generer(
        "sortie_en_cours_de_mois",
        jours=CONGES,
        saisies=[{"name": LIBELLE_REGULARISATION_CONGES, "amount": 150.0}],
    )
    assert donnees["valorisation_conges"]["regularise"] == 150.0
    assert "dixieme_sortie_a_verifier" not in alertes(donnees)


# ------------------------------------------------ écran : quitter le maintien (D2)


def _bulletin(employee_id, annee, mois, bloc, contrat=None):
    return {
        "id": f"{employee_id}-{annee}-{mois}",
        "employee_id": employee_id,
        "company_id": SOCIETE,
        "contract_period_id": contrat,
        "year": annee,
        "month": mois,
        "payslip_data": {"salaire_brut": 2500.0, **({"valorisation_conges": bloc} if bloc else {})},
    }


def test_reste_du_de_la_societe_du_contrat_en_cours():
    """R4 et R5 : contrat en cours seulement (période ≥ son début, contrat nul compris), sur
    trois ans glissants avant le mois."""
    from app.modules.payroll.infrastructure.reference_dixieme import (
        reste_du_de_la_societe,
    )
    from tests.unit.base_en_memoire import BaseEnMemoire

    base = BaseEnMemoire({
        "employees": [
            {"id": "a", "company_id": SOCIETE, "hire_date": "2026-09-01"},
            {"id": "b", "company_id": SOCIETE, "hire_date": "2020-01-06"},
            {"id": "c", "company_id": SOCIETE, "hire_date": "2026-01-05"},
            {"id": "d", "company_id": SOCIETE, "hire_date": "2020-01-06", "date_debut_execution": "2020-01-06"},
        ],
        "payslips": [
            _bulletin("a", 2026, 3, {"ecart": 500.0}),  # contrat d'avant (réembauche) : hors du compte
            _bulletin("a", 2026, 10, {"ecart": 120.0}),
            _bulletin("a", 2026, 11, None),
            _bulletin("b", 2026, 10, {"ecart": 80.0}),
            _bulletin("b", 2027, 6, {"ecart": 0.0, "regularise": 80.0}),
            _bulletin("c", 2026, 9, {"ecart": 30.5}, contrat="cdd-1"),  # contrat terminé
            _bulletin("d", 2024, 6, {"ecart": 40.0}),  # 36 mois avant juin 2027 : compté
            _bulletin("d", 2024, 5, {"ecart": 70.0}),  # 37 mois : prescrit
        ],
    })
    assert reste_du_de_la_societe(base, SOCIETE, 6, annee=2027, mois=6) == {"montant": 160.0, "salaries": 2}


def test_l_historique_ne_lit_que_le_contrat_en_cours_et_trois_ans():
    """R4 : réembauche sur la même fiche, contrat nul : l'ancien contrat ne se mêle pas au
    nouveau. R5 : trois ans glissants avant le mois du bulletin."""
    from app.modules.payroll.infrastructure.reference_dixieme import (
        lire_historique_valorisation,
    )
    from tests.unit.base_en_memoire import BaseEnMemoire

    base = BaseEnMemoire({"payslips": [
        _bulletin("e", 2026, 2, {"ecart": 300.0}),
        _bulletin("e", 2026, 4, {"ecart": 0.0, "regularise": 100.0}),
        _bulletin("e", 2026, 9, {"ecart": 20.0}),
        _bulletin("e", 2026, 10, {"ecart": 99.0}),  # le mois du bulletin : jamais relu
    ]})
    lus = lire_historique_valorisation(base, "e", 2026, 10, debut_contrat=date(2026, 9, 1))
    assert [(m["annee"], m["mois"]) for m in lus] == [(2026, 9)]
    anciens = BaseEnMemoire({"payslips": [
        _bulletin("f", 2023, 9, {"ecart": 1.0}),
        _bulletin("f", 2023, 10, {"ecart": 2.0}),
    ]})
    lus = lire_historique_valorisation(anciens, "f", 2026, 10, debut_contrat=date(2020, 1, 6))
    assert [(m["annee"], m["mois"]) for m in lus] == [(2023, 10)]


def test_la_fiche_societe_ne_lit_le_reste_du_qu_au_maintien(monkeypatch):
    from unittest.mock import MagicMock, patch

    from app.modules.companies.application import queries

    lecture = MagicMock(return_value={"montant": 42.0, "salaries": 1})

    def details(settings):
        with patch.object(
            queries, "fetch_company_with_employees_and_payslips",
            return_value={"company_data": {"id": "c1", "settings": settings}, "employees": [], "payslips": []},
        ), patch(
            "app.modules.payroll.application.payroll_kpi_queries.resolve_company_payroll_series", return_value=[]
        ), patch.object(queries, "lire_bascule", return_value=None), patch(
            "app.modules.payroll.infrastructure.reference_dixieme.reste_du_de_la_societe", lecture
        ), patch("app.core.database.get_supabase_admin_client", return_value=MagicMock()), patch(
            "app.modules.absences.infrastructure.leave_settings_repository.get_leave_policy",
            return_value=SimpleNamespace(cp_reference_period_start_month=6),
        ):
            return queries.get_company_details_and_kpis(company_id="c1", current_user=MagicMock()).company_data

    assert "valorisation_conges_reste_du" not in details({})
    lecture.assert_not_called()
    assert details({"valorisation_conges": "maintien"})["valorisation_conges_reste_du"] == {"montant": 42.0, "salaries": 1}
    lecture.side_effect = RuntimeError("base")
    assert details({"valorisation_conges": "maintien"})["valorisation_conges_reste_du"] == {"montant": None, "salaries": None}


def test_l_historique_lit_le_dixieme_a_verifier_des_anciens_bulletins():
    """Avant le 28/12/2026, le dixième non calculable était dans les alertes, pas dans le bloc."""
    from app.modules.payroll.infrastructure.reference_dixieme import lire_historique_valorisation
    from tests.unit.base_en_memoire import BaseEnMemoire

    ancien = _bulletin("g", 2026, 10, {"mode": "maintien", "ecart": 0.0})
    ancien["payslip_data"]["alertes_baremes"] = [{"code": "dixieme_conges_a_verifier", "message": "…"}]
    nouveau = _bulletin("g", 2026, 11, {"mode": "maintien", "ecart": 0.0, "dixieme_a_verifier": True})
    sans = _bulletin("g", 2026, 9, {"mode": "maintien", "ecart": 0.0})
    lus = lire_historique_valorisation(BaseEnMemoire({"payslips": [sans, ancien, nouveau]}), "g", 2026, 12)
    assert [bool(m.get("dixieme_a_verifier")) for m in lus] == [False, True, True]


def test_reembauche_aucun_reste_du_herite(dixieme_favorable):
    """R4 : sortie avec régularisation sur un premier contrat, réembauche le 01/09/2026 sur la
    même fiche (bulletins à contrat nul). Octobre, dernier mois de la période, ne réclame que
    l'écart du nouveau contrat : rien d'hérité, ni reste dû ni trop-versé."""
    from tests.unit.payroll.profils_salaries import fiche

    _reglage(dixieme_favorable, "maintien")
    salarie = fiche("heures")["id"]
    anciens = [
        {**_bulletin(salarie, 2026, 2, {"mode": "maintien", "ecart": 300.0}), "id": "ancien-2"},
        {**_bulletin(salarie, 2026, 4, {"mode": "maintien", "ecart": 0.0, "regularise": 100.0}), "id": "ancien-4"},
    ]
    dixieme_favorable.base.tables["payslips"] = anciens
    donnees = dixieme_favorable.generer(
        "heures", jours=CONGES, fiche_en_plus={"hire_date": "2026-09-01"}
    )
    bloc = donnees["valorisation_conges"]
    alerte = _alerte(donnees)
    assert alerte is not None and alerte["montant"] == bloc["ecart"]
    assert CODE_ALERTE_TROP_VERSE not in alertes(donnees)


@pytest.mark.parametrize(
    ("reglage", "attendu"),
    [
        # Plancher du contrat : 876,74 − 1 jour déjà payé (98,48) = 778,26 ; au maintien, les
        # 5 € régularisés pendant le contrat sont aussi déjà versés : 773,26 (par période 766,39).
        ("maintien", 773.26),
        (None, 778.26),
    ],
)
def test_le_minimum_du_cdd_deduit_les_regularisations_au_maintien_seulement(reglage, attendu):
    """R3, calcul du brut (commun aux deux générateurs) : au maintien, le minimum L1242-16 ne
    repaie pas une régularisation de congés versée pendant le contrat ; au défaut, il ne change pas."""
    from app.modules.payroll.engine.calcul_brut import calculer_salaire_brut
    from tests.unit.payroll.test_cdd_cp_sortie import _contexte_feroral, _lignes_gain

    ctx = _contexte_feroral()
    if reglage:
        ctx.entreprise.setdefault("parametres_paie", {})["valorisation_conges"] = reglage
    ctx.cumuls["reference_dixieme_conges"] = {
        "valorisation": {"lecture": "ok", "mois_debut": 6, "historique": [_mv(2026, 5, regularise=5.0)]}
    }
    res = calculer_salaire_brut(ctx, [], date(2026, 7, 1), date(2026, 7, 31), [])
    iccp = next(v for k, v in _lignes_gain(res).items() if "compensatrice de congés" in k)
    assert iccp == pytest.approx(attendu, abs=0.01)


# ------------------------------------------------------------ « À recalculer »


@pytest.mark.parametrize(
    ("mois_du_conge", "type_du_jour", "change"),
    [
        (10, "conges_payes", True),
        (9, "conges_payes", True),  # la fenêtre de paie peut commencer le mois d'avant
        (11, "conges_payes", False),
        (10, "travail", False),
    ],
)
def test_poser_le_reglage_ne_perime_que_les_bulletins_avec_des_conges(mois_du_conge, type_du_jour, change):
    """Un brouillon « À recalculer » ne se valide pas : poser le réglage sur une
    société ne doit bloquer que les bulletins dont il peut changer les congés."""
    from app.modules.payroll.application.empreinte_entrees_service import empreinte_des_lectures

    calendrier = {"planned_calendar": {"calendrier_prevu": [{"jour": 5, "type": type_du_jour}]}}

    def empreinte(reglages: dict) -> str:
        return empreinte_des_lectures(
            year=2026, month=10, calendriers={(2026, mois_du_conge): calendrier}, absences=[], saisies=[],
            employee={}, company={"settings": reglages},
        )

    assert (empreinte({}) != empreinte({"valorisation_conges": "maintien"})) is change
    # Du maintien au maintien avec régularisation, les montants sont les mêmes : rien à recalculer.
    assert empreinte({"valorisation_conges": "maintien"}) == empreinte({"valorisation_conges": "maintien_regularisation"})
