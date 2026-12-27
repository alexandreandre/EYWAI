"""Du compteur de modulation au bulletin d'un temps partiel : lignes à 10 % et
25 %, aucune heure sup comptée (pas de déduction patronale), prime d'ancienneté de
la métallurgie, limite, écran d'avant paie, « À recalculer », DSN (27/12/2026)."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.modules.dsn_export.domain.remuneration_map import _is_hs_aleatoire
from app.modules.modulation.domain.heures_complementaires import CLE_COMPLEMENTAIRES_DU_COMPTEUR
from app.modules.payroll.application.prevision_compteur_modulation import (
    complementaires_saisies,
    phrase_du_compteur,
)
from app.modules.payroll.engine import calcul_brut
from app.modules.payroll.engine.calcul_brut import calculer_salaire_brut
from app.modules.payroll.engine.controles_convention import controle_heures_complementaires
from app.modules.payroll.engine.corrections_manuelles import (
    CLE_HEURES_COMPLEMENTAIRES_DECLAREES,
    HeuresComplementairesDeclarees,
)
from app.modules.payroll.engine.temps_travail_mois import TempsDuMois, ratio_du_temps_paye
from app.modules.payslips.infrastructure.payslip_list_meta import payslip_list_meta
from tests.unit.payroll.helpers import build_test_contexte
from tests.unit.payroll.test_chaine_du_compteur_de_modulation import MOUVEMENTS, _bulletin, _lire_avec
from tests.unit.payroll.test_heures_complementaires_declarees import JANVIER, _calendrier, _lignes_hc
from tests.unit.payroll.test_preflight_compteur_modulation import _prevision
from tests.unit.payroll.test_prime_anciennete_lisible import DEBUT, FIN, _avec_prorata, _contexte
from tests.unit.payroll.test_valides_au_bac_a_sable import (  # noqa: F401 — fixtures
    _verdicts_oublies,
    arriere_plan,
)

pytestmark = pytest.mark.unit


def _brut(**saisie):
    contexte = build_test_contexte(duree_hebdo=20.0, salaire_base=1300.0, is_temps_partiel=True)
    contexte.year = 2026
    contexte.contrat.setdefault("saisie_du_mois", {}).update(saisie)
    return contexte, calculer_salaire_brut(contexte, _calendrier(), *JANVIER, [])


DU_COMPTEUR = {"hc1": 5.0, "hc2": 2.0, "dixieme": 5.0, "payees": 7.0}


def test_le_compteur_paie_a_10_puis_25_sans_heure_sup():
    contexte, resultat = _brut(**{CLE_COMPLEMENTAIRES_DU_COMPTEUR: DU_COMPTEUR})
    a_10, a_25 = _lignes_hc(resultat)
    assert (a_10["libelle"], a_10["quantite"]) == ("Heures complémentaires majorées à 10%", 5.0)
    assert (a_25["libelle"], a_25["quantite"]) == ("Heures complémentaires majorées à 25%", 2.0)
    # Taux de base 15 € (1 300 € ÷ 86,67 h) : × 1,10 et × 1,25.
    assert a_10["taux"] == pytest.approx(16.5, abs=0.01) and a_25["taux"] == pytest.approx(18.75, abs=0.01)
    # Déduction forfaitaire patronale : heures sup seulement (BOSS § 570, Urssaf).
    assert resultat["total_heures_supp"] == 0
    # Réduction salariale et exonération d'impôt : comme les heures sup (BOSS § 110).
    assert resultat["remuneration_brute_heures_supp"] == round(a_10["gain"] + a_25["gain"], 2)
    # Rien n'a été saisi à la main : le bulletin ne le dit pas.
    assert getattr(contexte, "heures_complementaires_declarees", None) is None


def test_une_saisie_a_la_main_passe_avant_le_compteur():
    contexte, resultat = _brut(
        **{
            CLE_COMPLEMENTAIRES_DU_COMPTEUR: DU_COMPTEUR,
            CLE_HEURES_COMPLEMENTAIRES_DECLAREES: {"hc1": 1.0, "hc2": 0.0},
        }
    )
    assert [l["quantite"] for l in _lignes_hc(resultat)] == [1.0]
    assert contexte.heures_complementaires_declarees["hc1"] == 1.0


def test_sans_compteur_rien_ne_change():
    _, resultat = _brut()
    assert _lignes_hc(resultat) == []


# --- La limite, sur la période ---------------------------------------------------


def _controle(payees, *, idcc="3248", hc1=1.0):
    return controle_heures_complementaires(
        SimpleNamespace(
            duree_hebdo_contrat=28.0,
            heures_complementaires_mois=payees,
            saisie_du_mois={
                CLE_COMPLEMENTAIRES_DU_COMPTEUR: {"hc1": hc1, "hc2": 0.0, "dixieme": 36.4, "payees": payees}
            },
            contrat={"remuneration": {"convention_collective": {"idcc": idcc}}},
        )
    )


def test_la_limite_se_compte_sur_la_periode():
    # 28 h, trois mois : dixième 36,40 h, cinquième 72,80 h (métallurgie, art. 117.2).
    assert _controle(20.0) == [] and _controle(72.8) == []
    alerte = _controle(73.0)[0]
    assert alerte["code"] == "temps_partiel_heures_complementaires_limite"
    assert "73,00 h payées depuis le début de la période" in alerte["message"]
    assert "72,80 h (un cinquième" in alerte["message"]
    # Hors métallurgie : le dixième. Rien de payé ce mois-ci : rien à dire.
    assert "36,40 h (un dixième" in _controle(40.0, idcc="1486")[0]["message"]
    assert _controle(80.0, hc1=0.0) == []


# --- La prime d'ancienneté de la métallurgie (art. 142) -----------------------------


def test_la_prime_varie_avec_les_heures_complementaires():
    temps = TempsDuMois(
        unite="heures", reference=121.33, quotite=0.8, reference_heures_sup=151.67,
        heures_complementaires=0.61,
    )
    ctx = _avec_prorata(_contexte(forfait=False, classe=4, date_entree="2021-06-14"))
    ligne = calcul_brut._calculer_prime_anciennete(
        ctx, date_debut_periode=DEBUT, date_fin_periode=FIN, temps_du_mois=temps
    )
    # 51,58 € pour un mois plein : 121,34 h + 0,61 h, pour leur durée, sur 151,67 h.
    assert ligne["gain"] == round(51.58 * (0.8 + 0.61 / 151.67), 2)
    assert ligne["libelle"].endswith("au taux de 1,95 %, au prorata du temps payé)")
    # Nommées dans le libellé, elles feraient passer la prime pour des heures en DSN.
    assert not _is_hs_aleatoire(ligne["libelle"].lower())
    assert "+ 0,61 h (heures complémentaires du mois)" in ligne["explication"]
    assert "heures sup" not in ligne["libelle"]


def test_sans_heure_complementaire_le_detail_ne_change_pas():
    detail = ratio_du_temps_paye(TempsDuMois(unite="heures", reference=151.67)).detail
    assert "heures_complementaires" not in detail


# --- L'écran d'avant paie ------------------------------------------------------------


def test_la_phrase_dit_heures_complementaires():
    phrase = phrase_du_compteur(
        _prevision(solde_avant=12.11, heures_du_mois=2.5, paye_25=0.0, complementaires_10=0.61)
    )
    assert phrase.endswith("14 h ensuite : 0,61 h à payer en heures complémentaires.")
    phrase = phrase_du_compteur(
        _prevision(paye_25=14.0, complementaires_10=2.0, complementaires_25=1.5, fin_de_periode=True)
    )
    assert phrase.endswith(
        "14 h à payer en heures sup et 3,5 h en heures complémentaires (dont 1,5 h à 25 %), "
        "tout le compteur étant payé en fin de période de modulation."
    )


def test_la_phrase_dit_quand_seules_les_complementaires_sont_saisies():
    phrase = phrase_du_compteur(
        _prevision(
            paye_25=10.0, complementaires_10=6.0, complementaires_25=1.0,
            seules_complementaires_saisies=True, solde_apres=1.0,
        )
    )
    assert phrase.endswith(
        "7 h saisies à la main, payées en heures complémentaires (dont 1 h à 25 %), "
        "et 10 h à payer en heures sup."
    )


def test_les_heures_tapees_au_bulletin_sont_lues_par_la_prevision():
    saisie = HeuresComplementairesDeclarees(hc1=3.0, hc2=1.0).saisie_du_mois({"employee_id": "e"})
    assert complementaires_saisies([{"name": "Prime"}, saisie]) == (3.0, 1.0)
    assert complementaires_saisies([{"name": "Prime"}]) is None
    assert complementaires_saisies(None) is None


# --- « À recalculer » -------------------------------------------------------------------


DIXIEMES = {"2026-04": 12.1333, "2026-05": 12.1333}


def _compteur(mois_a_10, mois_a_25=0.0, **plus):
    return {
        "solde_avant": 16.0, "heures_du_mois": 3.0, "paye_25": 0.0, "paye_50": 0.0,
        "complementaires_10": mois_a_10, "complementaires_25": mois_a_25, "semaines": [],
        "temps_partiel": {"regimes": {}, "dixiemes": DIXIEMES, **plus},
    }


def _liste(avril, mai):
    from app.modules.payroll.application import empreinte_entrees_service as service

    from tests.unit.payroll.test_valides_au_bac_a_sable import _lectures

    ligne_avril = {
        "id": "b-avril", "year": 2026, "month": 4, "status": "valide", "origine": "importe",
        "compteur_du_bulletin": avril,
    }
    ligne_mai = {**_bulletin(), "compteur_du_bulletin": mai}
    with (
        patch.object(service, "lire_lectures_salarie", return_value=_lectures()),
        patch.object(service, "lire_mouvements_du_compteur", return_value=MOUVEMENTS),
    ):
        return service.annoter_a_recalculer("e1", [ligne_mai, ligne_avril])[0]


def test_un_mois_d_avant_qui_a_paye_plus_a_10_perime_celui_ci(arriere_plan):
    """Avril refait paie 10 h à 10 % au lieu de 0, le solde du compteur ne bouge
    pas : mai, qui en payait 20 à 10 %, n'a plus droit qu'à 14,27."""
    juste = _liste(_compteur(0.0), _compteur(20.0))
    assert juste["a_recalculer"] is False
    assert "compteur_du_bulletin" not in juste
    perime = _liste(_compteur(10.0), _compteur(20.0))
    assert perime["a_recalculer"] is True
    assert perime["raison_a_recalculer"].startswith("Le compteur de modulation a changé")
    # Saisies à la main : payées comme saisies, un mois d'avant n'y change rien.
    assert _liste(_compteur(10.0), _compteur(20.0, saisies="toutes"))["a_recalculer"] is False


def test_un_temps_plein_ne_change_pas(arriere_plan):
    sans = {k: v for k, v in _compteur(0.0).items() if k not in ("temps_partiel",)}
    ligne, _ = _lire_avec(MOUVEMENTS, {**_bulletin(), "compteur_du_bulletin": sans})
    assert ligne["a_recalculer"] is False


def test_la_liste_garde_le_detail_du_compteur():
    detail = _compteur(1.0)
    meta = payslip_list_meta({"modulation_account": {"compteur_reporte": detail}})
    assert meta["compteur_du_bulletin"] == detail
    assert payslip_list_meta({})["compteur_du_bulletin"] is None
    assert payslip_list_meta(None)["compteur_du_bulletin"] is None


# --- La DSN ---------------------------------------------------------------------------------


def test_la_dsn_les_declare_en_heures_sup_ou_complementaires():
    """Type 017 (« Heures supplémentaires ou complémentaires aléatoires »)."""
    assert _is_hs_aleatoire("heures complémentaires majorées à 10%")
    assert _is_hs_aleatoire("heures complémentaires majorées à 25%")
