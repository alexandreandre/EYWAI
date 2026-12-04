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
    def __init__(self, *, forfait: bool = False, avec_type_d_arret: bool = True):
        super().__init__(_reel_de_septembre(), compensation=False)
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

    def test_le_moteur_les_ecarte_encore_et_les_marque(self):
        prevu = [_prevu_du_jour(7, arret_type=TPT), _prevu_du_jour(8, arret_type="maladie_simple")]
        reel = [_reel_du_jour(7, 4.0), _reel_du_jour(8, 4.0)]

        reel_calcule, jours = ecarter_heures_en_conflit(prevu, reel)

        assert [e["heures_faites"] for e in reel_calcule] == [0.0, 0.0]
        assert [(j.jour, j.mi_temps_therapeutique) for j in jours] == [(7, True), (8, False)]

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


# --- Les deux générateurs : bulletin calculé, alerte critique ------------------


class TestGenerateurAuxHeures:
    def test_le_bulletin_porte_l_alerte_critique(self, monkeypatch, moteur):  # noqa: F811
        resultat = _generer_heures(monkeypatch, _BaseTPT())

        alertes = _alertes(resultat, CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE)
        assert len(alertes) == 1
        assert alertes[0]["critique"] is True
        assert alertes[0]["message"] == MESSAGE_HEURES
        assert MESSAGE_HEURES in resultat["warnings"]

    def test_les_heures_restent_ecartees_sans_heure_sup_ni_alerte_a_effacer(self, monkeypatch, moteur):  # noqa: F811
        resultat = _generer_heures(monkeypatch, _BaseTPT())

        assert _heures_sup(moteur.analyse) == 0
        # « Effacez-les du calendrier » serait un mauvais conseil : elles sont vraies.
        assert _alertes(resultat, "heures_sur_arret_ecartees") == []

    def test_planning_sans_type_d_arret_la_demande_validee_suffit(self, monkeypatch, moteur):  # noqa: F811
        resultat = _generer_heures(monkeypatch, _BaseTPT(avec_type_d_arret=False))

        alertes = _alertes(resultat, CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE)
        assert [a["message"] for a in alertes] == [MESSAGE_HEURES]
        assert _alertes(resultat, "heures_sur_arret_ecartees") == []


class TestGenerateurAuForfait:
    def test_le_bulletin_porte_l_alerte_critique(self, monkeypatch, moteur, calcul_au_forfait):  # noqa: F811
        resultat = _generer_forfait(monkeypatch, _BaseTPT(forfait=True))

        alertes = _alertes(resultat, CODE_ALERTE_MI_TEMPS_THERAPEUTIQUE)
        assert len(alertes) == 1
        assert alertes[0]["critique"] is True
        assert alertes[0]["message"] == MESSAGE_FORFAIT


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
