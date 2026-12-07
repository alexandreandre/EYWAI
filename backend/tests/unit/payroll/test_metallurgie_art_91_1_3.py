"""Métallurgie, art. 91.1.3 : année civile, et pas de crédit neuf sans reprise.

Cas rejoués sur des dates inspirées de l'audit du 02/11/2026 (Cartol), sans
donnée de salarié. Texte : Légifrance, relu le 03/11/2026 et le 06/12/2026
(version modifiée par l'avenant du 10/06/2024, en vigueur depuis le 27/06/2024) :
« en cas de nouvel arrêt de travail postérieur à l'arrêt de travail à cheval sur
deux années civiles et séparé du précédent par une reprise effective du travail,
le salarié bénéficie du crédit total […] ».
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.modules.payroll.domain.baremes_maintien import METALLURGIE, PLASTURGIE
from app.modules.payroll.domain.paliers_affiches import ALERTE_SANS_REPRISE, alertes_du_bareme
from app.modules.payroll.engine.paliers_convention import (
    ArretDuPlan,
    arrets_pour_le_plan,
    ecarts_entre_chaines,
    plan_conventionnel,
)

pytestmark = pytest.mark.unit

ANCIENNETE = date(2019, 1, 1)  # de 5 à 10 ans sur toute la période : 120 jours


def _plan(arrets, bareme=METALLURGIE):
    return plan_conventionnel(
        arrets, bareme=bareme, est_cadre=False, date_anciennete=ANCIENNETE
    )


def _jours_de(plan, annee):
    return [j for j in plan.taux_par_jour if j.year == annee]


def test_at_puis_maladie_sans_reprise_pas_de_credit_neuf():
    """AT à cheval sur deux ans, crédit épuisé, maladie le lendemain : rien."""
    plan = _plan(
        [
            ArretDuPlan(date(2025, 3, 7), date(2026, 3, 31), "accident_travail"),
            ArretDuPlan(date(2026, 4, 1), date(2026, 9, 30), "maladie_simple"),
        ]
    )
    assert len(_jours_de(plan, 2025)) == 120
    assert _jours_de(plan, 2026) == []


def test_at_puis_maladie_sans_reprise_consomme_le_reste_du_credit():
    """AT de 30 jours, maladie le lendemain : 90 jours restent, pas 120."""
    plan = _plan(
        [
            ArretDuPlan(date(2026, 1, 1), date(2026, 1, 30), "accident_travail"),
            ArretDuPlan(date(2026, 1, 31), date(2026, 9, 30), "maladie_simple"),
        ]
    )
    assert len(_jours_de(plan, 2026)) == 120


def test_avec_reprise_effective_un_nouvel_arret_ouvre_le_credit():
    """Deux jours travaillés entre les deux : le crédit de l'année s'applique."""
    plan = _plan(
        [
            ArretDuPlan(date(2025, 3, 7), date(2026, 3, 31), "accident_travail"),
            ArretDuPlan(date(2026, 4, 3), date(2026, 9, 30), "maladie_simple"),
        ]
    )
    assert len(_jours_de(plan, 2026)) == 120


def test_le_credit_se_compte_sur_l_annee_civile():
    """Absences séparées par une reprise : 120 jours au plus dans l'année."""
    plan = _plan(
        [
            ArretDuPlan(date(2026, 2, 1), date(2026, 4, 30), "maladie_simple"),
            ArretDuPlan(date(2026, 6, 1), date(2026, 9, 30), "maladie_simple"),
        ]
    )
    assert len(_jours_de(plan, 2026)) == 120


def test_l_annee_suivante_rouvre_le_credit_apres_reprise():
    plan = _plan(
        [
            ArretDuPlan(date(2026, 6, 1), date(2026, 11, 30), "maladie_simple"),
            ArretDuPlan(date(2027, 2, 1), date(2027, 3, 31), "maladie_simple"),
        ]
    )
    assert len(_jours_de(plan, 2027)) == 59


def test_la_plasturgie_ne_change_pas():
    """Colorplast et Comitech : le rang repart à chaque arrêt, comme avant."""
    arrets = [
        ArretDuPlan(date(2026, 1, 5), date(2026, 3, 31), "accident_travail"),
        ArretDuPlan(date(2026, 4, 1), date(2026, 5, 31), "maladie_simple"),
    ]
    plan = plan_conventionnel(
        arrets, bareme=PLASTURGIE, est_cadre=False, date_anciennete=ANCIENNETE
    )
    premier_de_la_maladie = date(2026, 4, 1)
    assert plan.taux_par_jour.get(premier_de_la_maladie) == 1.0


# --- Écart sans aucun jour travaillé (Cartol, J.N.B., 06/12/2026) ---------
#
# Arrêt du 01/01/2024 au 31/05/2026, crédit épuisé le 29/04/2024 ; juin 2026 au
# planning « travail », mais bulletin de Quadra à 0 € et 0 h : aucune reprise
# effective. Nouvel arrêt dès le 01/07/2026 : pas de crédit neuf (Quadra : rien).

PREMIER = ArretDuPlan(date(2024, 1, 1), date(2026, 5, 31), "maladie_simple")


def test_un_mois_sans_travail_entre_deux_arrets_n_ouvre_pas_de_credit():
    plan = _plan(
        [
            PREMIER,
            ArretDuPlan(date(2026, 7, 1), date(2026, 10, 31), "maladie_simple", reprise_avant=False),
        ]
    )
    assert len(_jours_de(plan, 2024)) == 120
    assert _jours_de(plan, 2026) == []
    second = plan.arret_du_jour(date(2026, 10, 1))
    assert second.sans_reprise_depuis == date(2026, 5, 31)


def test_sans_reprise_le_reste_du_credit_continue():
    """Arrêt chevauchant (31 jours en 2025, 31 en 2026), un mois sans travail,
    nouvel arrêt : le reste du même crédit (58 jours), pas le crédit de l'année."""
    premier = ArretDuPlan(date(2025, 12, 1), date(2026, 1, 31), "maladie_simple")

    def second(reprise):
        return ArretDuPlan(date(2026, 3, 2), date(2026, 9, 30), "maladie_simple", reprise_avant=reprise)

    sans_reprise = _plan([premier, second(False)])
    assert len(_jours_de(sans_reprise, 2026)) == 31 + 58
    assert max(sans_reprise.taux_par_jour) == date(2026, 3, 2) + timedelta(days=57)
    # Témoin : reprise inconnue, le crédit de l'année (120 jours en 2026).
    assert len(_jours_de(_plan([premier, second(None)]), 2026)) == 120


def test_reprise_inconnue_ou_constatee_le_credit_d_avant():
    """Martine ne sait pas, ou un jour est travaillé : la règle d'avant (crédit neuf)."""
    for reprise in (None, True):
        plan = _plan(
            [
                PREMIER,
                ArretDuPlan(date(2026, 7, 1), date(2026, 10, 31), "maladie_simple", reprise_avant=reprise),
            ]
        )
        assert len(_jours_de(plan, 2026)) == 120
        assert plan.arret_du_jour(date(2026, 10, 1)).sans_reprise_depuis is None


def test_sans_reprise_rien_ne_change_pour_la_plasturgie():
    arrets = [
        ArretDuPlan(date(2026, 1, 5), date(2026, 3, 31), "accident_travail"),
        ArretDuPlan(date(2026, 5, 4), date(2026, 5, 31), "maladie_simple", reprise_avant=False),
    ]
    plan = plan_conventionnel(
        arrets, bareme=PLASTURGIE, est_cadre=False, date_anciennete=ANCIENNETE
    )
    assert plan.taux_par_jour.get(date(2026, 5, 4)) == 1.0
    assert plan.arret_du_jour(date(2026, 5, 4)).sans_reprise_depuis is None


def test_la_reprise_avant_se_lit_dans_les_arrets_connus():
    arrets = arrets_pour_le_plan(
        [
            {"debut": "2024-01-01", "fin": "2026-05-31", "type": "maladie_simple"},
            {"debut": "2026-07-01", "fin": "2026-10-31", "type": "maladie_simple", "reprise_avant": False},
        ],
        date(2026, 10, 1),
        date(2026, 10, 31),
        "maladie_simple",
    )
    assert [a.reprise_avant for a in arrets] == [None, False]
    assert _jours_de(_plan(arrets), 2026) == []


def test_l_alerte_dit_pourquoi_le_credit_ne_repart_pas():
    plan = _plan(
        [
            PREMIER,
            ArretDuPlan(date(2026, 7, 1), date(2026, 10, 31), "maladie_simple", reprise_avant=False),
        ]
    )
    alertes = alertes_du_bareme(
        METALLURGIE,
        {"maintien_applicable": True},
        plan,
        date(2026, 10, 1),
        date(2026, 10, 31),
        statut="Non-Cadre",
        debut_periode=date(2026, 10, 1),
        fin_periode=date(2026, 10, 31),
    )
    assert ALERTE_SANS_REPRISE.format(fin="31/05/2026") in alertes
    assert (
        "Pas de reprise effective du travail depuis l'arrêt terminé le 31/05/2026 : "
        "pas de nouveau crédit (art. 91.1.3)"
    ) in alertes


def test_sans_arret_a_cheval_sur_un_1er_janvier_la_regle_d_avant():
    """Portée du texte : arrêt du 03/11 au 19/12/2025, congés du 22/12 au 02/01,
    arrêt dès le 05/01/2026. L'arrêt d'avant ne chevauche aucun 1er janvier :
    le crédit de 2026 s'ouvre en entier, même sans reprise."""
    plan = _plan(
        [
            ArretDuPlan(date(2025, 11, 3), date(2025, 12, 19), "maladie_simple"),
            ArretDuPlan(date(2026, 1, 5), date(2026, 6, 30), "maladie_simple", reprise_avant=False),
        ]
    )
    assert len(_jours_de(plan, 2025)) == 47
    assert len(_jours_de(plan, 2026)) == 120
    assert plan.arret_du_jour(date(2026, 1, 5)).sans_reprise_depuis is None


def test_l_ecart_est_celui_de_la_derniere_chaine():
    """Deux familles qui se chevauchent : l'écart part de la fin de la dernière
    chaîne rejouée (l'accident du 20/01), comme la date de l'alerte."""
    maladie = ArretDuPlan(date(2025, 10, 1), date(2026, 3, 31), "maladie_simple")
    accident = ArretDuPlan(date(2025, 12, 15), date(2026, 1, 20), "accident_travail")
    suivant = ArretDuPlan(date(2026, 5, 4), date(2026, 9, 30), "maladie_simple", reprise_avant=False)
    assert ecarts_entre_chaines([maladie, accident, suivant])[-1] == (suivant, date(2026, 1, 20))
    plan = _plan([maladie, accident, suivant])
    assert plan.arret_du_jour(date(2026, 5, 4)).sans_reprise_depuis == date(2026, 1, 20)


# --- Série sans reprise ouverte par un arrêt à cheval (relecture du 06/12/2026)
#
# Tant qu'aucune reprise effective n'a eu lieu depuis l'arrêt à cheval sur un
# 1er janvier, chaque arrêt suivant reste dans la même série : pas de crédit
# neuf, et l'alerte vaut pour chacun. La condition « à cheval » se lit sur
# l'arrêt qui a ouvert la série, pas sur la chaîne qui précède.

C_NOVEMBRE = ArretDuPlan(date(2026, 11, 5), date(2026, 12, 31), "maladie_simple", reprise_avant=False)


def _alertes_de_decembre(plan):
    return alertes_du_bareme(
        METALLURGIE,
        {"maintien_applicable": True},
        plan,
        date(2026, 12, 1),
        date(2026, 12, 31),
        statut="Non-Cadre",
        debut_periode=date(2026, 12, 1),
        fin_periode=date(2026, 12, 31),
    )


def test_trois_arrets_sans_reprise_le_troisieme_reste_dans_la_serie():
    """A à cheval (2024-2026), B après un mois sans travail, C après quelques
    jours sans travail : ni B ni C n'ouvrent de crédit."""
    second = ArretDuPlan(date(2026, 7, 1), date(2026, 10, 31), "maladie_simple", reprise_avant=False)
    plan = _plan([PREMIER, second, C_NOVEMBRE])
    assert len(_jours_de(plan, 2024)) == 120
    assert _jours_de(plan, 2026) == []
    assert plan.arret_du_jour(date(2026, 7, 1)).sans_reprise_depuis == date(2026, 5, 31)
    assert plan.arret_du_jour(date(2026, 11, 5)).sans_reprise_depuis == date(2026, 10, 31)
    assert (
        "Pas de reprise effective du travail depuis l'arrêt terminé le 31/10/2026 : "
        "pas de nouveau crédit (art. 91.1.3)"
    ) in _alertes_de_decembre(plan)


def test_un_accident_du_lendemain_ne_rouvre_pas_la_serie():
    """B, accident du travail dès le lendemain de A : même série ; C après un
    écart sans travail n'ouvre pas de crédit non plus."""
    accident = ArretDuPlan(date(2026, 6, 1), date(2026, 10, 31), "accident_travail")
    plan = _plan([PREMIER, accident, C_NOVEMBRE])
    assert [j for j in _jours_de(plan, 2026) if j >= date(2026, 11, 5)] == []
    assert plan.arret_du_jour(date(2026, 11, 5)).sans_reprise_depuis == date(2026, 10, 31)
    assert (
        "Pas de reprise effective du travail depuis l'arrêt terminé le 31/10/2026 : "
        "pas de nouveau crédit (art. 91.1.3)"
    ) in _alertes_de_decembre(plan)


def test_une_reprise_dans_la_serie_rouvre_le_credit():
    """Témoin : une reprise constatée avant B ferme la série ; C suit B, qui
    n'est à cheval sur aucun 1er janvier : la règle d'avant (crédit neuf)."""
    second = ArretDuPlan(date(2026, 7, 1), date(2026, 10, 31), "maladie_simple", reprise_avant=True)
    plan = _plan([PREMIER, second, C_NOVEMBRE])
    assert plan.arret_du_jour(date(2026, 11, 5)).sans_reprise_depuis is None
    assert plan.arret_du_jour(date(2026, 7, 1)).sans_reprise_depuis is None


# --- Reprise non lue (bulletins illisibles) : l'alerte seulement si elle compte
# (relecture du 07/12 : jamais d'alerte de métallurgie en plasturgie).

def _douteux():
    return ArretDuPlan(date(2026, 7, 1), date(2026, 10, 31), "maladie_simple", reprise_non_lue=True)


def test_une_reprise_non_lue_se_dit_quand_la_regle_aurait_joue():
    plan = _plan([PREMIER, _douteux()])
    assert plan.arret_du_jour(date(2026, 7, 1)).reprise_non_lue_depuis == date(2026, 5, 31)
    assert plan.reprise_non_lue


def test_une_reprise_non_lue_ne_dit_rien_quand_la_regle_ne_jouait_pas():
    # Pas d'arrêt à cheval sur un 1er janvier : la règle d'avant de toute façon.
    plan = _plan([ArretDuPlan(date(2026, 1, 5), date(2026, 5, 31), "maladie_simple"), _douteux()])
    assert plan.arret_du_jour(date(2026, 7, 1)).reprise_non_lue_depuis is None
    assert not plan.reprise_non_lue
    # Plasturgie : la reprise effective n'y joue jamais.
    plasturgie = plan_conventionnel(
        [PREMIER, _douteux()], bareme=PLASTURGIE, est_cadre=False, date_anciennete=ANCIENNETE
    )
    assert not plasturgie.reprise_non_lue


def test_la_reprise_non_lue_se_lit_dans_les_arrets_connus():
    arrets = arrets_pour_le_plan(
        [
            {"debut": "2024-01-01", "fin": "2026-05-31", "type": "maladie_simple"},
            {"debut": "2026-07-01", "fin": "2026-10-31", "type": "maladie_simple", "reprise_non_lue": True},
        ],
        date(2026, 10, 1),
        date(2026, 10, 31),
        "maladie_simple",
    )
    assert [a.reprise_non_lue for a in arrets] == [False, True]
