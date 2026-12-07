"""Mi-temps thérapeutique (TPT-a) : le bulletin se génère, mais ne se valide pas.

Constat du 03/12/2026 (Cartol, octobre) : un salarié en mi-temps thérapeutique
travaille une partie de chaque jour d'arrêt. La garde « heures saisies un jour
d'arrêt » refusait toute génération (`jours_sans_heures`), quel que soit le type
d'arrêt : pas de bulletin du tout.

Désormais :
- la garde, l'écran et l'import ne voient plus ces heures comme un conflit ;
- le moteur les écarte encore (il ne sait pas les payer : TPT-b) ;
- le bulletin porte une alerte **critique** (`alertes_baremes[].critique`,
  code `mi_temps_therapeutique_non_paye`) qui l'écarte de « Valider les
  bulletins prêts » et que la validation refuse, aux deux générateurs.

Les générateurs tournent pour de vrai jusqu'au bout du bac à sable, aux heures
et au forfait jours ; seules leurs lectures en base et le calcul du bulletin
sont doublés.
"""

from __future__ import annotations

from datetime import date

import pytest

from app.modules.payroll.documents import payslip_generator as pg
from app.modules.payroll.documents.bac_a_sable import BacASable
from app.modules.payroll.engine.controles_convention import avertissements_de_generation
from app.modules.payroll.engine.mi_temps_therapeutique import (
    CODE_ALERTE_MI_TEMPS_PAYE,
    CODE_ALERTE_MI_TEMPS_SANS_SAISIE,
    alerte_mi_temps_sans_saisie,
    appliquer_mi_temps_therapeutique,
)
from app.modules.payslips.application.comparison_service import raison_du_refus
from app.modules.payslips.application.dto import PayslipBadRequestError
from app.modules.payslips.domain.coherence import raisons_de_ne_pas_valider
from app.modules.payslips.domain.revue_du_mois import revue_du_mois
from app.modules.payslips.infrastructure.payslip_list_meta import payslip_list_meta
from app.modules.schedules.domain.conflits_arret import (
    CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE,
    alerte_mi_temps_therapeutique,
    ecarter_heures_en_conflit,
    jours_en_conflit,
    jours_sans_heures,
)
from app.modules.schedules.domain.periode_a_saisir import periode_a_saisir
from app.modules.schedules.infrastructure.arrets_valides import arrets_valides_reader
from tests.unit.payroll.test_empreinte_activite_partielle import _generer_forfait
from tests.unit.payroll.test_filet_heures_sur_arret import (  # noqa: F401 — fixture `moteur`
    ANNEE,
    EMP,
    JOURS_POINTES,
    MOIS,
    _Base,
    _heures_sup,
    _prevu,
    _reel_de_septembre,
    moteur,
)

pytestmark = pytest.mark.unit

TPT = "mi_temps_therapeutique"
#: L'arrêt validé, saisi jour par jour comme l'impose un mi-temps thérapeutique.
ARRET_TPT = {
    "employee_id": EMP,
    "type": "arret_maladie",
    "arret_type": TPT,
    "status": "validated",
    "subrogation_active": True,
    "selected_days": [f"2026-09-{j:02d}" for j in range(1, 31)],
}
#: 9 jours ouvrés pointés à 7 h, et le samedi 12 (couvert par l'arrêt) à 7 h.
MESSAGE_HEURES = (
    "Mi-temps thérapeutique du 1er au 30 septembre : heures travaillées pas encore "
    "payées par Martine (70 h saisies, écartées du calcul). Bulletin à ne pas valider."
)
MESSAGE_FORFAIT = (
    "Mi-temps thérapeutique du 1er au 30 septembre : temps travaillé pas encore payé "
    "par Martine (chaque jour compte comme un arrêt complet). Bulletin à ne pas valider."
)


def _prevu_tpt(*, avec_type_d_arret: bool = True) -> list[dict]:
    """Septembre en arrêt ; les jours ouvrés portent le type d'arrêt posé par la
    validation, sauf si le planning l'a perdu."""
    prevu = _prevu(ANNEE, MOIS, en_arret=True)
    for entree in prevu:
        if entree["type"] == "arret_maladie":
            if avec_type_d_arret:
                entree["arret_type"] = TPT
            else:
                entree.pop("arret_type", None)
    return prevu


class _BaseTPT(_Base):
    def __init__(self, *, forfait: bool = False, avec_type_d_arret: bool = True, samedi: bool = True):
        super().__init__(_reel_de_septembre(samedi=samedi), compensation=False)
        self.lignes[1]["planned_calendar"] = {
            "calendrier_prevu": _prevu_tpt(avec_type_d_arret=avec_type_d_arret)
        }
        self.forfait = forfait

    def lire(self, table: str, colonnes: str):
        if table == "absence_requests":
            return [dict(ARRET_TPT)]
        if table == "employees":
            fiche = super().lire(table, colonnes)
            fiche.update(salaire_de_base={"type": "mensuel", "valeur": 2500.0})
            if self.forfait:
                fiche.update(is_forfait_jour=True, statut="Cadre", duree_hebdomadaire=None)
            return fiche
        return super().lire(table, colonnes)


@pytest.fixture(autouse=True)
def _sans_report_d_arret(monkeypatch):
    """Le report d'un arrêt vers le bulletin suivant a ses propres tests : la base
    factice n'a pas de bulletins."""
    from app.modules.payroll.application import arrets_reportes

    monkeypatch.setattr(arrets_reportes, "preparer_le_report", lambda *_a, **_k: arrets_reportes.Report())


@pytest.fixture
def calcul_au_forfait(monkeypatch):
    """Le calcul du bulletin au forfait, doublé comme aux heures (fixture `moteur`)."""
    from app.modules.payroll.documents import payslip_run_forfait

    monkeypatch.setattr(
        payslip_run_forfait,
        "run_payslip_generation_forfait",
        lambda *_a, **_k: {"alertes_baremes": [], "salaire_brut": 0.0, "net_a_payer": 0.0},
    )


def _generer_heures(monkeypatch, base: _BaseTPT) -> dict:
    monkeypatch.setattr(pg, "supabase", base)
    monkeypatch.setattr(arrets_valides_reader, "par_salarie", lambda *_a, **_k: {EMP: [ARRET_TPT]})
    monkeypatch.setattr(pg, "alertes_des_paniers_du_mois", lambda *_a, **_k: [])
    return pg.process_payslip_generation(EMP, ANNEE, MOIS, bac_a_sable=BacASable())


def _alertes(resultat: dict, code: str) -> list[dict]:
    return [a for a in resultat["payslip_data"]["alertes_baremes"] if a.get("code") == code]


# --- Le module pur : garde, écran et import ne voient plus de conflit ------------


#: Les entrées datées, comme le générateur et la période à saisir les passent.
DATE = {"annee": ANNEE, "mois": MOIS}


def _prevu_du_jour(jour: int, **extra) -> dict:
    return {"jour": jour, "type": "arret_maladie", "heures_prevues": 0.0, **DATE, **extra}


def _reel_du_jour(jour: int, heures: float) -> dict:
    return {"jour": jour, "type": "travail", "heures_faites": heures, **DATE}


class TestPasDeConflit:
    def test_un_jour_de_mi_temps_n_est_pas_un_jour_sans_heures(self):
        prevu = [_prevu_du_jour(7, arret_type=TPT), _prevu_du_jour(8, arret_type="maladie_simple")]

        assert list(jours_sans_heures(prevu)) == [(ANNEE, MOIS, 8)]
        assert sorted(jours_sans_heures(prevu, avec_mi_temps_therapeutique=True)) == [
            (ANNEE, MOIS, 7),
            (ANNEE, MOIS, 8),
        ]

    def test_les_heures_du_mi_temps_ne_sont_pas_en_conflit(self):
        prevu = [_prevu_du_jour(7, arret_type=TPT), _prevu_du_jour(8, arret_type="maladie_simple")]
        reel = [_reel_du_jour(7, 4.0), _reel_du_jour(8, 4.0)]

        assert [c.jour for c in jours_en_conflit(prevu, reel)] == [8]

    def test_la_demande_validee_suffit_quand_le_planning_a_perdu_le_type(self):
        prevu = [_prevu_du_jour(7)]
        reel = [_reel_du_jour(7, 4.0)]
        arret = {**ARRET_TPT, "selected_days": ["2026-09-07"]}

        assert jours_en_conflit(prevu, reel, [arret]) == []

    def test_un_conge_pose_sur_un_jour_du_mi_temps_reste_un_conge(self):
        prevu = [
            {"jour": 7, "type": "conges_payes", "heures_prevues": 0.0, **DATE, "arret_type": TPT}
        ]
        arret = {**ARRET_TPT, "selected_days": ["2026-09-07"]}

        assert [c.jour for c in jours_en_conflit(prevu, [_reel_du_jour(7, 4.0)], [arret])] == [7]

    def test_le_filet_du_moteur_n_ecarte_plus_les_heures_du_mi_temps(self):
        """TPT-b : elles se paient ; seules celles d'un arrêt ordinaire sont écartées."""
        prevu = [_prevu_du_jour(7, arret_type=TPT), _prevu_du_jour(8, arret_type="maladie_simple")]
        reel = [_reel_du_jour(7, 4.0), _reel_du_jour(8, 4.0)]

        reel_calcule, jours = ecarter_heures_en_conflit(prevu, reel)

        assert [e["heures_faites"] for e in reel_calcule] == [4.0, 0.0]
        assert [j.jour for j in jours] == [8]

    @pytest.mark.parametrize("forfait", [False, True], ids=["heures", "forfait_jours"])
    def test_la_periode_a_saisir_n_a_aucun_conflit_donc_la_garde_laisse_generer(self, forfait):
        from app.modules.payslips.application.commands import (
            _check_heures_sur_jour_d_arret,
        )

        prevu = _prevu_tpt()
        reel = _reel_de_septembre()
        periode = periode_a_saisir(
            annee=ANNEE,
            mois=MOIS,
            fenetre=(date(2026, 9, 1), date(2026, 9, 30)),
            calendriers={(ANNEE, MOIS): (prevu, reel)},
            forfait=forfait,
            absences_validees=[ARRET_TPT],
        )

        assert periode.conflits == ()
        _check_heures_sur_jour_d_arret({"id": EMP, "first_name": "Ana"}, periode)

    def test_un_arret_ordinaire_est_toujours_refuse(self):
        from app.modules.payslips.application.commands import (
            PayslipHeuresSurArretError,
            _check_heures_sur_jour_d_arret,
        )

        periode = periode_a_saisir(
            annee=ANNEE,
            mois=MOIS,
            fenetre=(date(2026, 9, 1), date(2026, 9, 30)),
            calendriers={(ANNEE, MOIS): (_prevu(ANNEE, MOIS, en_arret=True), _reel_de_septembre())},
            absences_validees=[{**ARRET_TPT, "arret_type": "maladie_simple"}],
        )

        with pytest.raises(PayslipHeuresSurArretError):
            _check_heures_sur_jour_d_arret({"id": EMP, "first_name": "Ana"}, periode)


# --- TPT-b : les deux générateurs paient le temps travaillé -------------------

#: Septembre sans le samedi : 9 jours ouvrés pointés à 7 h sur 22 jours de
#: mi-temps prévus à 7,8 h (contrat de 39 h, journée du contrat). Sans saisie au
#: réel : les 12 jours des semaines sans aucun pointage (1-4, 21-25, 28-30) à 50 %
#: par défaut (3,9 h) ; le vendredi 18, dans une semaine pointée, arrêt entier.
#: 63 h faites ; 50 % par défaut les 8 jours de la semaine du 21/09, la seule sans
#: aucune saisie (celle du 31/08 est pointée par le lundi 31 août, travaillé).
QUOTITE_SEPTEMBRE = round((63 + 8 * 3.9) / (22 * 7.8), 4)
#: Les jours ouvrés de septembre sans saisie au réel.
JOURS_SANS_SAISIE = [1, 2, 3, 4, 18, 21, 22, 23, 24, 25, 28, 29, 30]


def _evenements(moteur, type_: str) -> dict[int, float]:  # noqa: F811
    return {int(e["jour"]): float(e.get("heures") or 0) for e in moteur.analyse if e.get("type") == type_}


class TestGenerateurAuxHeures:
    def test_le_jour_retient_le_prevu_moins_le_fait(self, monkeypatch, moteur):  # noqa: F811
        _generer_heures(monkeypatch, _BaseTPT(samedi=False))

        # Le salaire est mensualisé : les heures faites se paient en ne retenant,
        # chaque jour, que le prévu moins le fait.
        arrets = _evenements(moteur, "arret_maladie")
        assert arrets[7] == 0.8  # 7,8 h prévues, 7 h faites
        # Semaine du 31/08 pointée par le lundi 31 août, travaillé hors du mi-temps
        # (décision du 07/12) : du 1er au 4, rien au réel, arrêts entiers.
        assert arrets[1] == 7.8
        assert arrets[18] == 7.8  # semaine pointée, rien ce jour : arrêt entier
        assert arrets[21] == 3.9  # semaine sans rien au réel : 50 % par défaut
        assert round(sum(arrets.values()), 2) == round(9 * 0.8 + 8 * 3.9 + 5 * 7.8, 2)
        assert _heures_sup(moteur.analyse) == 0
        quotites = {e.get("quotite_mi_temps") for e in moteur.analyse if e.get("type") == "arret_maladie"}
        assert quotites == {QUOTITE_SEPTEMBRE}

    def test_plus_d_alerte_critique_mais_ce_qui_a_ete_paye(self, monkeypatch, moteur):  # noqa: F811
        resultat = _generer_heures(monkeypatch, _BaseTPT(samedi=False))

        assert _alertes(resultat, CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE) == []
        assert _alertes(resultat, "heures_sur_arret_ecartees") == []
        payee = _alertes(resultat, CODE_ALERTE_MI_TEMPS_PAYE)
        assert len(payee) == 1 and payee[0]["critique"] is False
        assert payee[0]["message"] == (
            "Mi-temps thérapeutique du 01/09 au 30/09 : 63 h travaillées et 31,2 h par défaut "
            "payées sur 171,6 h prévues ; quotité 55 % : maintien sur la part non travaillée, "
            "IJ plafonnées à la perte de gain. Vérifiez les heures saisies."
        )
        sans_saisie = _alertes(resultat, CODE_ALERTE_MI_TEMPS_SANS_SAISIE)
        assert len(sans_saisie) == 1 and sans_saisie[0]["critique"] is False
        assert sans_saisie[0]["message"] == (
            "Mi-temps thérapeutique : heures non saisies du 21/09 au 30/09 : 50 % retenus par "
            "défaut ; du 01/09 au 04/09 et le 18/09, dans une semaine pointée : journée entière "
            "retenue, saisissez le réel pour un calcul exact."
        )
        assert [j["jour"] for j in sans_saisie[0]["jours"]] == JOURS_SANS_SAISIE
        assert raisons_de_ne_pas_valider(resultat["payslip_data"]) == []

    def test_planning_sans_type_d_arret_la_demande_validee_suffit(self, monkeypatch, moteur):  # noqa: F811
        resultat = _generer_heures(monkeypatch, _BaseTPT(avec_type_d_arret=False, samedi=False))

        assert len(_alertes(resultat, CODE_ALERTE_MI_TEMPS_PAYE)) == 1
        assert _evenements(moteur, "arret_maladie")[7] == 0.8


class TestGenerateurAuForfait:
    def test_le_bulletin_dit_la_demi_journee_retenue(self, monkeypatch, moteur, calcul_au_forfait):  # noqa: F811
        resultat = _generer_forfait(monkeypatch, _BaseTPT(forfait=True))

        assert _alertes(resultat, CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE) == []
        payee = _alertes(resultat, CODE_ALERTE_MI_TEMPS_PAYE)
        assert len(payee) == 1 and payee[0]["critique"] is False
        assert "part non travaillée (50 % par défaut" in payee[0]["message"]
        # Les jours ouvrés sans rien au réel sont nommés, comme aux heures.
        sans_saisie = _alertes(resultat, CODE_ALERTE_MI_TEMPS_SANS_SAISIE)
        assert len(sans_saisie) == 1 and sans_saisie[0]["critique"] is False
        assert sans_saisie[0]["message"].startswith("Mi-temps thérapeutique : réel non saisi ")

    def test_chaque_jour_retient_la_part_non_travaillee(self):
        from app.modules.payroll.engine.analyser_jours_forfait import (
            analyser_jours_forfait_du_mois,
        )
        from app.modules.payroll.engine.calcul_brut_forfait import (
            _jours_evenement_absence,
        )

        prevu = [
            {**_prevu_du_jour(j, arret_type=TPT), "heures_prevues": 0} for j in (7, 8, 9)
        ]
        reel = [
            {"jour": 7, "type": "travail", "heures_faites": 1, **DATE},
            {"jour": 9, "type": "travail", "heures_faites": 0, **DATE},
        ]
        prevu2, reel2, mois = appliquer_mi_temps_therapeutique(prevu, reel, None, forfait=True, journee=1.0)
        evenements = analyser_jours_forfait_du_mois(prevu2, reel2, ANNEE, MOIS, "Salarie")

        jours = {e["jour"]: _jours_evenement_absence(e) for e in evenements if e.get("type") == "arret_maladie"}
        # Travaillé (lundi 7) : une demi-journée ; marqué 0 (mercredi 9) : la
        # journée ; sans saisie (mardi 8) : la moitié par défaut, même dans une
        # semaine saisie. Au forfait, un 0 posé ne vaut que pour son jour (07/12).
        assert jours == {7: 0.5, 8: 0.5, 9: 1.0}
        assert not [e for e in evenements if e.get("type") == "travail_base"]
        assert mois[(ANNEE, MOIS)].quotite == round(1.0 / 3, 4)
        assert mois[(ANNEE, MOIS)].jours_sans_saisie == (date(ANNEE, MOIS, 8),)
        assert mois[(ANNEE, MOIS)].jours_par_defaut == (date(ANNEE, MOIS, 8),)

    def test_un_zero_pose_ne_vaut_que_pour_son_jour(self):
        """Lundi 7 marqué 0 : arrêt entier ce jour-là ; les autres jours de la
        semaine, sans saisie, restent à la moitié (planning_repli : seul un 0
        posé dit « non travaillé »)."""
        prevu = [{**_prevu_du_jour(j, arret_type=TPT), "heures_prevues": 0} for j in (7, 8, 9, 10, 11)]
        reel = [{"jour": 7, "type": "travail", "heures_faites": 0, **DATE}]

        prevu2, _, mois = appliquer_mi_temps_therapeutique(prevu, reel, None, forfait=True, journee=1.0)

        assert {e["jour"]: e["heures_prevues"] for e in prevu2} == {7: 0.0, 8: 0.5, 9: 0.5, 10: 0.5, 11: 0.5}
        assert mois[(ANNEE, MOIS)].jours_par_defaut == tuple(date(ANNEE, MOIS, j) for j in (8, 9, 10, 11))
        alerte = alerte_mi_temps_sans_saisie(mois[(ANNEE, MOIS)])
        assert [j["jour"] for j in alerte["jours"]] == [8, 9, 10, 11]
        assert "du 08/09 au 11/09 : 50 % retenus par défaut" in alerte["message"]
        assert "semaine pointée" not in alerte["message"]

    def test_une_semaine_sans_aucune_saisie_retient_la_moitie(self):
        prevu = [{**_prevu_du_jour(j, arret_type=TPT), "heures_prevues": 0} for j in (7, 14, 15)]
        reel = [{"jour": 7, "type": "travail", "heures_faites": 1, **DATE}]

        prevu2, _, mois = appliquer_mi_temps_therapeutique(prevu, reel, None, forfait=True, journee=1.0)

        assert {e["jour"]: e["heures_prevues"] for e in prevu2} == {7: 0.5, 14: 0.5, 15: 0.5}
        assert mois[(ANNEE, MOIS)].jours_par_defaut == (date(ANNEE, MOIS, 14), date(ANNEE, MOIS, 15))


# --- Jour du mi-temps sans aucune saisie au réel : 50 % par défaut (06/12) -------


def _prevu_tpt_du_jour(jour: int, heures_avant: float = 7.8) -> dict:
    return _prevu_du_jour(
        jour,
        arret_type=TPT,
        entree_avant_absence={"type": "travail", "heures_prevues": heures_avant},
    )


class TestJourSansSaisie:
    """Décisions des 06 et 07/12/2026. Un jour du mi-temps sans aucune saisie (ni
    entrée, ni heures) retient 50 % de la journée prévue dans une semaine
    (lundi-dimanche) sans aucune saisie (Cartol, octobre : du 26 au 30/10, après
    la fenêtre de pointage) ; dans une semaine pointée, un jour quelconque saisi,
    c'est un arrêt entier (la badgeuse n'écrit rien un jour sans badge). Un jour
    saisi à 0 h, ou sans saisie dans une semaine pointée, retient le prévu DU JOUR."""

    #: Lundi 7, mardi 8, vendredi 11 (3,75 h) ; lundi 14, mardi 15, vendredi 18 (3,75 h).
    def _appliquer(self, reel: list[dict]):
        prevu = [
            _prevu_tpt_du_jour(7), _prevu_tpt_du_jour(8), _prevu_tpt_du_jour(11, 3.75),
            _prevu_tpt_du_jour(14), _prevu_tpt_du_jour(15), _prevu_tpt_du_jour(18, 3.75),
        ]
        prevu2, _, mois = appliquer_mi_temps_therapeutique(prevu, reel, None, forfait=False, journee=7.0)
        return {e["jour"]: e for e in prevu2}, mois[(ANNEE, MOIS)]

    def test_semaine_sans_aucune_saisie_la_moitie_de_la_journee_prevue(self):
        jours, mois = self._appliquer([_reel_du_jour(7, 4.0)])

        assert jours[14]["heures_prevues"] == 3.9 and jours[14]["quotite_absence"] == 0.5
        assert jours[18]["heures_prevues"] == 1.88  # vendredi de 3,75 h
        assert mois.jours_par_defaut == (date(ANNEE, MOIS, 14), date(ANNEE, MOIS, 15), date(ANNEE, MOIS, 18))
        assert mois.fait_par_defaut == round(3.9 + 3.9 + 1.875, 2)

    def test_semaine_pointee_un_jour_sans_saisie_est_un_arret_entier(self):
        """La badgeuse : lundi badgé, mardi et vendredi sans rien."""
        jours, mois = self._appliquer([_reel_du_jour(7, 4.0)])

        assert jours[8]["heures_prevues"] == 7.8 and "quotite_absence" not in jours[8]
        assert jours[11]["heures_prevues"] == 3.75  # le prévu du jour, pas la journée
        assert date(ANNEE, MOIS, 8) in mois.jours_sans_saisie
        assert date(ANNEE, MOIS, 8) not in mois.jours_par_defaut
        assert not jours[8].get("temps_mi_temps_paye")
        assert jours[7].get("temps_mi_temps_paye") and jours[14].get("temps_mi_temps_paye")

    def test_une_saisie_un_jour_hors_du_mi_temps_rend_la_semaine_pointee(self):
        """Décision du 07/12 : la semaine est pointée dès qu'un jour quelconque y
        est saisi au réel (celui qui badge et ne badge pas ce jour-là n'est pas
        venu). Lundi 7 travaillé hors du mi-temps, badgé : mardi 8 et vendredi
        11, du mi-temps, sans rien, sont des arrêts entiers ; la semaine du 14,
        sans rien du tout, reste à 50 %."""
        prevu = [
            {"jour": 7, "type": "travail", "heures_prevues": 7.8, **DATE},
            _prevu_tpt_du_jour(8), _prevu_tpt_du_jour(11, 3.75), _prevu_tpt_du_jour(14),
        ]

        prevu2, _, mois = appliquer_mi_temps_therapeutique(
            prevu, [_reel_du_jour(7, 7.8)], None, forfait=False, journee=7.0
        )

        jours = {e["jour"]: e for e in prevu2}
        assert jours[8]["heures_prevues"] == 7.8 and not jours[8].get("temps_mi_temps_paye")
        assert jours[11]["heures_prevues"] == 3.75
        assert jours[14]["heures_prevues"] == 3.9 and jours[14]["quotite_absence"] == 0.5
        assert mois[(ANNEE, MOIS)].jours_par_defaut == (date(ANNEE, MOIS, 14),)
        alerte = alerte_mi_temps_sans_saisie(mois[(ANNEE, MOIS)])
        assert "le 14/09 : 50 % retenus par défaut" in alerte["message"]
        assert "le 08/09 et le 11/09, dans une semaine pointée : journée entière retenue" in alerte["message"]

    def test_un_zero_saisi_sur_un_jour_de_travail_pointe_la_semaine(self):
        """Décision du 07/12 (point 6) : toute saisie au réel pointe la semaine, 0
        compris, sur un jour de travail. Lundi 7 « travail » saisi à 0, du mardi 8
        au vendredi 11 en mi-temps sans saisie : quatre journées d'arrêt entier."""
        prevu = [
            {"jour": 7, "type": "travail", "heures_prevues": 7.8, **DATE},
            *[_prevu_tpt_du_jour(j) for j in (8, 9, 10, 11)],
        ]

        prevu2, _, mois = appliquer_mi_temps_therapeutique(
            prevu, [_reel_du_jour(7, 0.0)], None, forfait=False, journee=7.8
        )

        jours = {e["jour"]: e for e in prevu2}
        assert [jours[j]["heures_prevues"] for j in (8, 9, 10, 11)] == [7.8] * 4
        assert not any(jours[j].get("temps_mi_temps_paye") for j in (8, 9, 10, 11))
        assert mois[(ANNEE, MOIS)].jours_par_defaut == ()
        alerte = alerte_mi_temps_sans_saisie(mois[(ANNEE, MOIS)])
        assert alerte["message"] == (
            "Mi-temps thérapeutique : heures non saisies du 08/09 au 11/09, dans une semaine "
            "pointée : journée entière retenue, saisissez le réel pour un calcul exact."
        )
        assert [j["jour"] for j in alerte["jours"]] == [8, 9, 10, 11]

    @pytest.mark.parametrize("type_du_jour", ["conges_payes", "repos", "weekend", "ferie"])
    def test_un_zero_rempli_par_l_ecran_ne_pointe_pas_la_semaine(self, type_du_jour):
        """Un 0 sur un congé, un repos, un week-end ou un férié est rempli par l'écran :
        il ne pointe pas la semaine (J.-E.P., octobre : les congés du 19 au 23/10
        portent 0,0 au réel)."""
        prevu = [{"jour": 7, "type": type_du_jour, "heures_prevues": 0.0, **DATE}, _prevu_tpt_du_jour(8)]
        reel = [
            {"jour": 7, "type": type_du_jour, "heures_faites": 0.0, **DATE},
            {"jour": 12, "type": "weekend", "heures_faites": 0.0, **DATE},
        ]

        prevu2, _, mois = appliquer_mi_temps_therapeutique(prevu, reel, None, forfait=False, journee=7.0)

        assert {e["jour"]: e for e in prevu2}[8]["heures_prevues"] == 3.9
        assert mois[(ANNEE, MOIS)].jours_par_defaut == (date(ANNEE, MOIS, 8),)

    def test_un_zero_un_samedi_de_travail_ne_pointe_pas_la_semaine(self):
        prevu = [{"jour": 12, "type": "travail", "heures_prevues": 4.0, **DATE}, _prevu_tpt_du_jour(8)]

        _, _, mois = appliquer_mi_temps_therapeutique(
            prevu, [_reel_du_jour(12, 0.0)], None, forfait=False, journee=7.0
        )

        assert mois[(ANNEE, MOIS)].jours_par_defaut == (date(ANNEE, MOIS, 8),)

    def test_une_entree_sans_heures_n_est_pas_une_saisie(self):
        reel = [_reel_du_jour(7, 4.0), {"jour": 14, "type": "travail", "heures_faites": None, **DATE}]

        jours, mois = self._appliquer(reel)

        assert jours[14]["heures_prevues"] == 3.9
        assert date(ANNEE, MOIS, 14) in mois.jours_par_defaut

    def test_un_jour_saisi_a_zero_retient_le_prevu_du_jour(self):
        reel = [_reel_du_jour(7, 4.0), _reel_du_jour(8, 0.0), _reel_du_jour(11, 0.0)]

        jours, mois = self._appliquer(reel)

        assert jours[8]["heures_prevues"] == 7.8 and "quotite_absence" not in jours[8]
        assert jours[11]["heures_prevues"] == 3.75
        assert date(ANNEE, MOIS, 8) not in mois.jours_sans_saisie

    def test_le_repli_sur_le_planning_n_est_pas_une_saisie(self):
        reel = [
            _reel_du_jour(7, 4.0),
            {"jour": 14, "type": "travail", "heures_faites": 7.8, "source_repli_planning": True, **DATE},
        ]

        jours, mois = self._appliquer(reel)

        assert jours[14]["heures_prevues"] == 3.9
        assert date(ANNEE, MOIS, 14) in mois.jours_par_defaut

    def test_l_alerte_nomme_les_jours_des_deux_cas(self):
        _, mois = self._appliquer([_reel_du_jour(7, 4.0)])

        alerte = alerte_mi_temps_sans_saisie(mois)

        assert alerte["code"] == CODE_ALERTE_MI_TEMPS_SANS_SAISIE
        assert alerte["severity"] == "warning" and alerte["critique"] is False
        assert alerte["message"] == (
            "Mi-temps thérapeutique : heures non saisies du 14/09 au 15/09 et le 18/09 : 50 % "
            "retenus par défaut ; le 08/09 et le 11/09, dans une semaine pointée : journée "
            "entière retenue, saisissez le réel pour un calcul exact."
        )
        assert [j["jour"] for j in alerte["jours"]] == [8, 11, 14, 15, 18]

    def test_un_week_end_ne_coupe_pas_la_plage(self):
        from app.modules.payroll.engine.mi_temps_therapeutique import MiTempsDuMois

        # Vendredi 04/09, lundi 07/09 : une plage ; jeudi 10/09 seul.
        jours = (date(2026, 9, 4), date(2026, 9, 7), date(2026, 9, 10))
        alerte = alerte_mi_temps_sans_saisie(
            MiTempsDuMois(jours=jours, prevu=21.0, fait=10.5, jours_sans_saisie=jours, jours_par_defaut=jours)
        )

        assert "heures non saisies du 04/09 au 07/09 et le 10/09 : 50 % retenus" in alerte["message"]

    def test_tout_saisi_aucune_alerte(self):
        _, mois = self._appliquer([_reel_du_jour(j, 4.0) for j in (7, 8, 11, 14, 15, 18)])

        assert alerte_mi_temps_sans_saisie(mois) is None
        assert alerte_mi_temps_sans_saisie(None) is None


class TestFerieDansLeMiTemps:
    """Décision du 07/12 : un férié chômé compris dans le mi-temps est un jour du
    mi-temps. La part travaillée (quotité × prévu du jour) est payée comme un
    férié chômé (C. trav. L3133-3) ; seule la part non travaillée est retenue et
    couverte par l'arrêt. Au forfait : une demi-journée à 50 %."""

    @staticmethod
    def _prevu(heures_du_ferie: float = 0.0) -> list[dict]:
        return [
            _prevu_tpt_du_jour(9),
            _prevu_tpt_du_jour(10),
            {"jour": 11, "type": "ferie", "heures_prevues": heures_du_ferie, "arret_type": TPT, **DATE},
        ]

    def test_aux_heures_seule_la_part_non_travaillee_est_retenue(self):
        from app.modules.payroll.engine.mi_temps_therapeutique import CLE_FERIE_RETENU

        prevu2, _, mois = appliquer_mi_temps_therapeutique(
            self._prevu(), [_reel_du_jour(9, 3.9), _reel_du_jour(10, 3.9)], None, forfait=False, journee=7.8
        )

        ferie = {e["jour"]: e for e in prevu2}[11]
        assert ferie["type"] == "ferie"  # payé comme férié pour sa part travaillée
        assert ferie[CLE_FERIE_RETENU] == 3.9 and ferie["quotite_mi_temps"] == 0.5
        # Le férié n'entre pas dans la quotité, tirée des jours travaillés.
        assert mois[(ANNEE, MOIS)].quotite == 0.5
        assert date(ANNEE, MOIS, 11) not in mois[(ANNEE, MOIS)].jours_sans_saisie

    def test_le_prevu_du_ferie_est_celui_du_jour(self):
        from app.modules.payroll.engine.mi_temps_therapeutique import CLE_FERIE_RETENU

        prevu2, _, _ = appliquer_mi_temps_therapeutique(
            self._prevu(heures_du_ferie=3.75), [_reel_du_jour(9, 3.9), _reel_du_jour(10, 3.9)], None,
            forfait=False, journee=7.8,
        )

        assert {e["jour"]: e for e in prevu2}[11][CLE_FERIE_RETENU] == 1.88

    def test_au_forfait_une_demi_journee(self):
        from app.modules.payroll.engine.mi_temps_therapeutique import CLE_FERIE_RETENU

        prevu = [{**e, "heures_prevues": 0} if e["type"] != "ferie" else e for e in self._prevu()]
        reel = [{"jour": j, "type": "travail", "heures_faites": 1, **DATE} for j in (9, 10)]

        prevu2, _, _ = appliquer_mi_temps_therapeutique(prevu, reel, None, forfait=True, journee=1.0)

        assert {e["jour"]: e for e in prevu2}[11][CLE_FERIE_RETENU] == 0.5

    def test_le_ferie_porte_sa_part_jusqu_au_moteur(self):
        """L'analyse garde la part retenue sur l'événement du férié, aux deux générateurs."""
        from app.modules.payroll.application.analyzer import analyser_horaires_du_mois
        from app.modules.payroll.engine.analyser_jours_forfait import analyser_jours_forfait_du_mois
        from app.modules.payroll.engine.mi_temps_therapeutique import CLE_FERIE_RETENU

        prevu2, reel2, _ = appliquer_mi_temps_therapeutique(
            self._prevu(), [_reel_du_jour(9, 3.9), _reel_du_jour(10, 3.9)], None, forfait=False, journee=7.8
        )
        evs = analyser_horaires_du_mois(prevu2, reel2, 39.0, ANNEE, MOIS, "Salarie")
        assert [e[CLE_FERIE_RETENU] for e in evs if e["type"] == "ferie"] == [3.9]

        prevu = [{**e, "heures_prevues": 0} if e["type"] != "ferie" else e for e in self._prevu()]
        reel = [{"jour": j, "type": "travail", "heures_faites": 1, **DATE} for j in (9, 10)]
        prevu2, reel2, _ = appliquer_mi_temps_therapeutique(prevu, reel, None, forfait=True, journee=1.0)
        evs = analyser_jours_forfait_du_mois(prevu2, reel2, ANNEE, MOIS, "Salarie")
        assert [e[CLE_FERIE_RETENU] for e in evs if e["type"] == "ferie"] == [0.5]


class TestSansSoldeLaMemeSemaine:
    """Relecture du 06/12 : les heures d'un jour du mi-temps ne sont pas des heures
    faites en plus qui rattraperaient un sans solde de la même semaine."""

    def test_un_jour_du_mi_temps_travaille_ne_rattrape_pas_le_sans_solde(self):
        from app.modules.payroll.application.analyzer import analyser_horaires_du_mois

        prevu = [
            {"jour": 7, "type": "absence_non_remuneree", "heures_prevues": 7.8, **DATE},
            _prevu_tpt_du_jour(8),
        ]
        reel = [_reel_du_jour(8, 7.8)]  # mi-temps travaillé en entier
        prevu2, reel2, _ = appliquer_mi_temps_therapeutique(prevu, reel, None, forfait=False, journee=7.8)

        evenements = analyser_horaires_du_mois(prevu2, reel2, 39.0, ANNEE, MOIS, "Salarie")

        sans_solde = [e for e in evenements if e.get("type") == "absence_non_remuneree"]
        assert [round(float(e.get("heures") or 0), 2) for e in sans_solde] == [7.8]


class TestMaintienEtIJ:
    def _contexte(self):
        from types import SimpleNamespace

        return SimpleNamespace(salaire_base_mensuel=2000.0)

    def test_l_ij_est_plafonnee_a_la_perte_de_gain_de_la_quotite_du_mois(self):
        from app.modules.payroll.engine.maintien_salaire_service import (
            _perte_de_gain_journaliere_mi_temps,
        )

        arret = {"arret_type": TPT, "quotite_mi_temps": 0.4, "quotite_temps_partiel": 1.0}
        assert _perte_de_gain_journaliere_mi_temps(arret, self._contexte()) == pytest.approx(
            2000 * 0.6 * 12 / 365
        )

    def test_la_quotite_ne_vaut_que_pour_le_mi_temps(self):
        from app.modules.payroll.engine.maintien_salaire_service import (
            _quotite_mi_temps,
        )

        assert _quotite_mi_temps({"arret_type": TPT, "quotite_mi_temps": 0.37}) == 0.37
        assert _quotite_mi_temps({"arret_type": "maladie_simple", "quotite_mi_temps": 0.37}) is None
        assert _quotite_mi_temps({"arret_type": TPT, "quotite_mi_temps": 1.0}) is None
        assert _quotite_mi_temps({"arret_type": TPT}) is None


def test_sans_mi_temps_aucune_alerte():
    prevu = [
        {**_prevu_du_jour(7, arret_type="maladie_simple")},
        {"jour": 8, "type": "travail", "heures_prevues": 7.0, **DATE},
    ]

    assert alerte_mi_temps_therapeutique(prevu, [], date(2026, 9, 1), date(2026, 9, 30)) is None


def test_un_mi_temps_hors_de_la_periode_ne_compte_pas():
    prevu = [_prevu_du_jour(7, arret_type=TPT)]

    assert alerte_mi_temps_therapeutique(prevu, [], date(2026, 10, 1), date(2026, 10, 31)) is None


# --- L'alerte écarte le bulletin de la validation --------------------------------


def _bulletin_avec_l_alerte() -> dict:
    alerte = alerte_mi_temps_therapeutique(
        _prevu_tpt(), [ARRET_TPT], date(2026, 9, 1), date(2026, 9, 30)
    )
    return {"alertes_baremes": [alerte]}


class TestValidation:
    def test_la_validation_la_refuse(self):
        raisons = raisons_de_ne_pas_valider(_bulletin_avec_l_alerte())

        assert len(raisons) == 1
        assert raisons[0].startswith("Mi-temps thérapeutique du 1er au 30 septembre")
        assert raisons[0].endswith("Bulletin à ne pas valider.")

    def test_valider_les_bulletins_prets_dit_pourquoi(self):
        raison = raison_du_refus(
            PayslipBadRequestError(" ".join(raisons_de_ne_pas_valider(_bulletin_avec_l_alerte())))
        )

        assert raison is not None and "Mi-temps thérapeutique" in raison

    def test_une_alerte_critique_d_un_autre_code_ne_bloque_pas_la_validation(self):
        donnees = {
            "alertes_baremes": [
                {"code": "activite_partielle_sans_taux", "critique": True, "message": "AP"}
            ]
        }

        assert raisons_de_ne_pas_valider(donnees) == []

    def test_la_liste_la_montre_et_la_revue_la_classe_critique(self):
        donnees = _bulletin_avec_l_alerte()
        message = donnees["alertes_baremes"][0]["message"]

        # Une alerte sur la ligne : l'écran la met « à revoir » et ne la valide pas en lot.
        assert message in payslip_list_meta(donnees)["warnings"]
        assert message in avertissements_de_generation(donnees)
        revue = revue_du_mois(
            [{"identifiant": EMP, "prenom": "Ana", "nom": "Test", "payslip_data": donnees}]
        )
        assert [(a.rule_id, a.level) for a in revue[0].alertes] == [
            (CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE, "CRITIQUE")
        ]


def test_jours_pointes_de_reference():
    """Garde-fou du jeu d'essai : 9 jours ouvrés + le samedi = 70 h."""
    assert len(JOURS_POINTES) == 9


# Les deux générateurs appliquent le mi-temps : voir le calcul complet
# (`test_mi_temps_therapeutique_calcul_complet.py`), aux heures et au forfait jours.
