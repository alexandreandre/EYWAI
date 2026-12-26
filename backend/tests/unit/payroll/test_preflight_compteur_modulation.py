"""Écran d'avant paie : au compteur de modulation reporté, l'écart d'heures dit
ce que le bulletin paiera (retour d'Elsa du 09/12/2026, Cartol : « 23 h sup,
est-ce que tu déduis la modulation ? »).

La prévision lit les fonctions du bulletin ; ici, son texte et son branchement.
Le chiffre lui-même a été comparé aux brouillons d'octobre de Cartol (75 sur 75
au centième, solde de début, heures, payé, solde de fin).
"""

from __future__ import annotations

from unittest.mock import patch

from app.modules.payroll.application import preflight_anomalies
from app.modules.payroll.application.prevision_compteur_modulation import (
    PrevisionCompteur,
    phrase_du_compteur,
    prevoir_les_compteurs,
)
from app.modules.payroll.documents.payslip_generator import (
    heures_sup_saisies_du_mois,
    mois_lus_par_le_bulletin,
)
from app.modules.payroll.schemas.preflight_responses import PreflightAnomaly

_PREVISION = "app.modules.payroll.application.prevision_compteur_modulation"


def _prevision(**champs) -> PrevisionCompteur:
    base = dict(
        solde_avant=14.0,
        heures_du_mois=22.58,
        paye_25=22.58,
        paye_50=0.0,
        solde_apres=14.0,
        plafond=14.0,
        sortie=False,
        heures_saisies=False,
    )
    base.update(champs)
    return PrevisionCompteur(**base)


class TestPhraseDuCompteur:
    def test_fin_de_periode_tout_est_paye(self):
        prevision = _prevision(paye_25=36.58, solde_apres=0.0, fin_de_periode=True)
        assert phrase_du_compteur(prevision).endswith(
            "36,58 h à payer en heures sup, tout le compteur étant payé en fin de période de modulation."
        )

    def test_fin_de_periode_un_manque_est_efface(self):
        prevision = _prevision(
            solde_avant=2.0, heures_du_mois=-7.01, paye_25=0.0, solde_apres=0.0,
            fin_de_periode=True, manque_efface=5.01,
        )
        assert phrase_du_compteur(prevision).endswith(
            "fin de la période de modulation, rien à payer : le manque de 5,01 h est effacé, sans retenue."
        )

    def test_compteur_plein_tout_est_paye(self):
        assert phrase_du_compteur(_prevision()) == (
            "Compteur de modulation : 14 h au début, +22,58 h sur la période, "
            "14 h ensuite : 22,58 h à payer en heures sup."
        )

    def test_compteur_a_remplir_d_abord(self):
        # E.D., octobre : 0,85 + 27,90 = 28,75 ; 14 gardées, 14,75 payées (Quadra aussi).
        phrase = phrase_du_compteur(
            _prevision(solde_avant=0.85, heures_du_mois=27.9, paye_25=14.75, solde_apres=14.0)
        )
        assert phrase == (
            "Compteur de modulation : 0,85 h au début, +27,9 h sur la période, "
            "14 h ensuite : 14,75 h à payer en heures sup."
        )

    def test_periode_negative_rien_a_payer(self):
        phrase = phrase_du_compteur(
            _prevision(heures_du_mois=-33.09, paye_25=0.0, solde_apres=-19.09)
        )
        assert phrase == (
            "Compteur de modulation : 14 h au début, −33,09 h sur la période, "
            "−19,09 h ensuite : rien à payer."
        )

    def test_toujours_au_compteur(self):
        phrase = phrase_du_compteur(
            _prevision(solde_avant=26.1, heures_du_mois=20.93, paye_25=0.0, solde_apres=47.03, plafond=None)
        )
        assert phrase.endswith("rien à payer, le salarié est réglé « toujours au compteur ».")

    def test_heures_a_50(self):
        phrase = phrase_du_compteur(_prevision(heures_du_mois=24.46, paye_25=23.39, paye_50=1.07))
        assert "24,46 h à payer en heures sup (dont 1,07 h à 50 %)." in phrase

    def test_sortie(self):
        phrase = phrase_du_compteur(
            _prevision(solde_avant=6.65, heures_du_mois=20.72, paye_25=27.37, solde_apres=0.0, plafond=0.0, sortie=True)
        )
        assert phrase.endswith("27,37 h à payer en heures sup, tout le compteur étant payé au départ.")

    def test_heures_saisies_a_la_main(self):
        phrase = phrase_du_compteur(
            _prevision(heures_du_mois=20.0, paye_25=10.0, solde_apres=24.0, heures_saisies=True)
        )
        assert phrase.endswith("10 h saisies à la main, payées en heures sup.")


def _ecart(eid: str, *, forfait: bool = False, message: str = "Écart significatif entre planifié et réel (+22,1 h).") -> PreflightAnomaly:
    return PreflightAnomaly(
        id=f"{eid}:ecart_heures",
        employee_id=eid,
        employee_name=eid,
        type="ecart_heures",
        severity="bloquant",
        status="a_traiter",
        ecart=None if forfait else 22.11,
        is_forfait_jour=forfait,
        message=message,
    )


class TestBranchement:
    def test_le_message_dit_ce_que_le_bulletin_paiera(self):
        anomalies = [_ecart("a"), _ecart("b")]
        with patch(f"{_PREVISION}.societe_au_compteur_reporte", return_value=True), patch(
            f"{_PREVISION}.prevoir_les_compteurs", return_value={"a": _prevision()}
        ):
            resultat = preflight_anomalies._avec_le_compteur_de_modulation("c", 2026, 10, anomalies)
        assert resultat[0].message == (
            "Écart avec le planning : +22,1 h. Au bulletin, les semaines se comptent sur "
            "l'horaire du contrat. Compteur de modulation : 14 h au début, +22,58 h sur la "
            "période, 14 h ensuite : 22,58 h à payer en heures sup."
        )
        # Sans prévision (lecture impossible, autre règle) : le message d'écart reste.
        assert resultat[1].message == anomalies[1].message

    def test_forfait_jours_jamais_lu(self):
        anomalies = [_ecart("a", forfait=True, message="Écart entre jours prévus et jours travaillés (-14 j).")]
        with patch(f"{_PREVISION}.societe_au_compteur_reporte", return_value=True), patch(
            f"{_PREVISION}.prevoir_les_compteurs"
        ) as prevoir:
            resultat = preflight_anomalies._avec_le_compteur_de_modulation("c", 2026, 10, anomalies)
        prevoir.assert_not_called()
        assert resultat == anomalies

    def test_societe_sans_compteur_reporte(self):
        anomalies = [_ecart("a")]
        with patch(f"{_PREVISION}.societe_au_compteur_reporte", return_value=False), patch(
            f"{_PREVISION}.prevoir_les_compteurs"
        ) as prevoir:
            resultat = preflight_anomalies._avec_le_compteur_de_modulation("c", 2026, 10, anomalies)
        prevoir.assert_not_called()
        assert resultat == anomalies

    def test_reglage_illisible_garde_le_message(self):
        anomalies = [_ecart("a")]
        with patch(f"{_PREVISION}.societe_au_compteur_reporte", side_effect=RuntimeError("panne")):
            resultat = preflight_anomalies._avec_le_compteur_de_modulation("c", 2026, 10, anomalies)
        assert resultat == anomalies

    def test_une_prevision_en_panne_garde_l_ecran(self):
        anomalies = [_ecart("a")]
        with patch(f"{_PREVISION}.societe_au_compteur_reporte", return_value=True), patch(
            f"{_PREVISION}.prevoir_les_compteurs", side_effect=RuntimeError("can't start new thread")
        ):
            resultat = preflight_anomalies._avec_le_compteur_de_modulation("c", 2026, 10, anomalies)
        assert resultat == anomalies

    def test_un_salarie_en_echec_n_empeche_pas_les_autres(self):
        vues = []

        def prevoir(company_id, eid, year, month, *, fenetre=None):
            vues.append(fenetre)
            if eid == "b":
                raise RuntimeError("lecture impossible")
            return _prevision()

        with (
            patch(f"{_PREVISION}.prevoir_le_compteur", side_effect=prevoir),
            patch(
                "app.modules.payroll.application.periode_variables_service.resoudre_fenetre_variables",
                return_value="la période",
            ) as periode,
        ):
            resultat = prevoir_les_compteurs("c", ["a", "b", "a"], 2026, 10)
        assert set(resultat) == {"a"}
        # La période de la société est lue une fois, pour tous les salariés.
        assert periode.call_count == 1
        assert vues == ["la période", "la période"]

    def test_une_periode_illisible_laisse_chaque_salarie_la_relire(self):
        def prevoir(company_id, eid, year, month, *, fenetre=None):
            assert fenetre is None
            return _prevision()

        with (
            patch(f"{_PREVISION}.prevoir_le_compteur", side_effect=prevoir),
            patch(
                "app.modules.payroll.application.periode_variables_service.resoudre_fenetre_variables",
                side_effect=RuntimeError("base injoignable"),
            ),
        ):
            assert set(prevoir_les_compteurs("c", ["a"], 2026, 10)) == {"a"}


class TestPiecesDuBulletin:
    def test_trois_mois_lus_autour_du_bulletin(self):
        assert mois_lus_par_le_bulletin(2026, 1) == [
            {"year": 2025, "month": 12},
            {"year": 2026, "month": 1},
            {"year": 2026, "month": 2},
        ]
        assert mois_lus_par_le_bulletin(2026, 12) == [
            {"year": 2026, "month": 11},
            {"year": 2026, "month": 12},
            {"year": 2027, "month": 1},
        ]

    def test_heures_sup_saisies(self):
        assert heures_sup_saisies_du_mois([]) == {}
        assert heures_sup_saisies_du_mois(None) == {}
        saisies = [
            {"name": "Heures supplémentaires", "payroll_quantity": 4},
            {"name": "Heures supplémentaires 50 %", "payroll_quantity": 2},
        ]
        assert heures_sup_saisies_du_mois(saisies) == {
            "heures_supplementaires_conjoncturelles": 4.0,
            "heures_supplementaires_conjoncturelles_50": 2.0,
        }
