"""Le premier bulletin d'un salarié neuf, dans une société sans taux AT/MP.

QA de la vague 1 (04/12, e2e 46) : dans une société de test neuve, le tout
premier calcul du bulletin d'octobre répondait 500 « erreur interne de
Martine ». Cause : la société n'a pas de taux AT/MP (créée à la main, ou avant
sa première DSN ; la réinitialisation l'efface aussi), et la cotisation AT/MP
faisait `None / 100.0` (TypeError). Les barèmes des tests n'avaient pas de
ligne AT/MP : rien ne le voyait.

Désormais le bulletin se calcule, AT/MP à 0, avec une alerte critique qui dit
de renseigner le taux puis de régénérer (avertir, pas bloquer ; la validation
groupée l'écarte). Les deux générateurs (heures et forfait jours) passent par
le même calcul des cotisations : les deux sont joués ici, par la vraie
génération (`commands.generate_payslip`), sur une base en mémoire. Données
fictives.
"""

from __future__ import annotations

import copy

import pytest

from app.core import database
from app.modules.payroll.documents import payslip_run_forfait, payslip_run_heures, pdf_du_bulletin
from app.modules.payroll.engine.calcul_cotisations import (
    CODE_TAUX_AT_MP_MANQUANT,
    MESSAGE_TAUX_AT_MP_MANQUANT,
    taux_at_mp_de_la_societe,
)
from app.modules.payslips.application import commands
from app.modules.payslips.application.dto import GeneratePayslipInput
from tests.unit.base_en_memoire import BaseEnMemoire
from tests.unit.payslips.test_theoreme_chemin_complet import _baremes_de_paie, _Imprimeur, _Stockage

pytestmark = pytest.mark.unit

SOCIETE, SALARIE = "societe-vierge", "salarie-neuf"

#: La ligne AT/MP telle qu'elle est en base (`payroll_config.cotisations`).
LIGNE_AT_MP = {
    "id": "at_mp",
    "base": "brut",
    "libelle": "Accidents du travail",
    "patronal": "specifique_entreprise",
    "salarial": None,
}

PROFILS = {
    "heures": {"statut": "Non-Cadre", "is_forfait_jour": False, "duree_hebdomadaire": 35},
    "forfait jours": {"statut": "Cadre forfait jour", "is_forfait_jour": True, "duree_hebdomadaire": None},
}


def _salarie(profil: str) -> dict:
    """Comme l'écran « Nouveau salarié » le crée (e2e 46) : fiche complète, sans planning."""
    return {
        "id": SALARIE,
        "user_id": SALARIE,
        "company_id": SOCIETE,
        "employee_folder_name": "fictif_neuf",
        "username": "prenom.fictif",
        "first_name": "Prenom",
        "last_name": "FICTIF",
        "nir": "290017505612320",
        "date_naissance": "1990-01-15",
        "adresse": {"rue": "1 rue Fictive", "code_postal": "75001", "ville": "Paris"},
        "job_title": "Fonction fictive",
        "hire_date": "2026-09-01",
        "contract_type": "CDI",
        "is_temps_partiel": False,
        "salaire_de_base": {"valeur": 2000 if profil == "heures" else 4000},
        "classification_conventionnelle": {},
        "specificites_paie": {},
        "is_subject_to_residence_permit": False,
        "employment_status": "actif",
        **PROFILS[profil],
    }


@pytest.fixture
def societe_vierge(monkeypatch):
    def preparer(profil: str) -> BaseEnMemoire:
        base = BaseEnMemoire(
            {
                # Ce que `POST /api/company/societes-de-test` crée : ni SIRET, ni
                # convention, ni adresse, ni taux AT/MP.
                "companies": [
                    {
                        "id": SOCIETE,
                        "company_name": "Société fictive vierge",
                        "raison_sociale": "Société fictive vierge",
                        "is_active": True,
                        "societe_de_test": True,
                        "taux_at_mp": None,
                    }
                ],
                "employees": [_salarie(profil)],
                "employee_schedules": [],
                "payslips": [],
                "monthly_inputs": [],
            }
        )
        base.brancher(monkeypatch)
        monkeypatch.setattr(type(database.supabase), "storage", property(lambda _self: _Stockage()))
        monkeypatch.setattr(pdf_du_bulletin, "HTML", _Imprimeur)
        baremes = _baremes_de_paie()
        baremes["cotisations"]["cotisations"].append(dict(LIGNE_AT_MP))
        for module, nom in (
            (payslip_run_heures, "run_payslip_generation_heures"),
            (payslip_run_forfait, "run_payslip_generation_forfait"),
        ):
            moteur = getattr(module, nom)
            monkeypatch.setattr(
                module,
                nom,
                lambda *a, _m=moteur, **k: _m(*a, **{**k, "baremes_override": copy.deepcopy(baremes)}),
            )
        return base

    return preparer


@pytest.mark.parametrize("profil", PROFILS)
def test_le_premier_bulletin_se_calcule_et_dit_que_le_taux_at_mp_manque(societe_vierge, profil):
    base = societe_vierge(profil)

    resultat = commands.generate_payslip(
        GeneratePayslipInput(
            employee_id=SALARIE,
            year=2026,
            month=10,
            # Comme l'e2e 46 : ni planning ni reprise posés.
            force_calendrier_incomplet=True,
            partir_de_cumuls_a_zero=True,
        )
    )

    assert resultat.status == "success", resultat.message
    donnees = base.ligne("payslips", employee_id=SALARIE, year=2026, month=10)["payslip_data"]
    alertes = [a for a in donnees.get("alertes_baremes") or [] if a.get("code") == CODE_TAUX_AT_MP_MANQUANT]
    assert alertes == [
        {
            "code": CODE_TAUX_AT_MP_MANQUANT,
            "severity": "warning",
            "critique": True,
            "message": MESSAGE_TAUX_AT_MP_MANQUANT,
        }
    ]


def test_le_taux_at_mp_de_la_societe():
    def societe(taux):
        return {"parametres_paie": {"taux_specifiques": {"taux_at_mp": taux}}}

    assert taux_at_mp_de_la_societe(societe(None)) is None
    assert taux_at_mp_de_la_societe(societe("")) is None
    assert taux_at_mp_de_la_societe({}) is None
    assert taux_at_mp_de_la_societe(societe(2.2)) == 2.2
    assert taux_at_mp_de_la_societe(societe("1.5")) == 1.5
    assert taux_at_mp_de_la_societe(societe(0)) == 0.0


# --- QA du 04/12 (e2e 46) : l'acompte saisi, le brouillon d'octobre recalculé tout seul ---


def _brouillon_d_octobre_force(societe_vierge, monkeypatch, profil):
    """Société sans planning : octobre généré en forçant le calendrier (comme la
    46), en brouillon calculé. Rend la base en mémoire."""
    from decimal import Decimal

    from app.modules.saisies_avances.application import service as avances_service

    base = societe_vierge(profil)
    monkeypatch.setattr(
        avances_service,
        "build_advance_available",
        lambda *_a, **_k: {"available_amount": Decimal("5000"), "reference_net_salary": Decimal("2000")},
    )
    monkeypatch.setattr(avances_service, "get_accounting_account", lambda *_a: "4251")
    octobre = commands.generate_payslip(
        GeneratePayslipInput(
            employee_id=SALARIE, year=2026, month=10, force_calendrier_incomplet=True, partir_de_cumuls_a_zero=True
        )
    )
    assert octobre.status == "success", octobre.message
    # Les valeurs par défaut de la vraie table, que la base en mémoire n'a pas.
    base.ligne("payslips", employee_id=SALARIE, year=2026, month=10).update(
        {"status": "brouillon", "origine": "calcule"}
    )
    return base


def _saisir_un_acompte_deja_verse_le_14_octobre():
    from datetime import date
    from decimal import Decimal
    from types import SimpleNamespace

    from app.modules.saisies_avances.application import commands as avances
    from app.modules.saisies_avances.application.dto import UserContext

    return avances.create_salary_advance(
        SimpleNamespace(
            employee_id=SALARIE,
            requested_amount=Decimal("300"),
            requested_date=date(2026, 10, 14),
            advance_type="acompte_salaire",
            repayment_mode="single",
            repayment_months=1,
            request_comment=None,
            prime_label=None,
            prime_id=None,
            prime_expected_amount=None,
            plafond_net_override=False,
            plafond_net_override_reason=None,
            deja_verse_le=date(2026, 10, 14),
            mode_de_versement=None,
        ),
        UserContext(user_id="rh-fictive", role="rh", active_company_id=SOCIETE),
    )


@pytest.mark.effets_en_base
@pytest.mark.parametrize("profil", PROFILS)
def test_l_acompte_deja_verse_recalcule_le_brouillon_force_au_calendrier(societe_vierge, monkeypatch, profil):
    """Octobre généré en forçant le calendrier (comme la 46) : la saisie d'un
    acompte « déjà versé le 14/10 » régénère ce brouillon tout de suite (S1b),
    en forçant à nouveau : avant, la régénération était refusée et l'écran
    disait « n'a pas pu être recalculé tout seul »."""
    base = _brouillon_d_octobre_force(societe_vierge, monkeypatch, profil)
    avant = base.ligne("payslips", employee_id=SALARIE, year=2026, month=10)["payslip_data"]
    assert [a["code"] for a in avant["avertissements_forces"]] == ["calendrier_incomplet_force"]

    reponse = _saisir_un_acompte_deja_verse_le_14_octobre()

    assert reponse["a_regenerer"] is None, reponse["a_regenerer"]
    assert reponse["bulletins_recalcules"] == "Bulletin d'octobre 2026 (brouillon) recalculé avec ce changement."
    donnees = base.ligne("payslips", employee_id=SALARIE, year=2026, month=10)["payslip_data"]
    assert "recalcul_en_attente" not in donnees
    assert donnees["remboursements_avances"]["total_rembourse"] == 300.0
    # Le forçage reste écrit : le geste suivant le refera.
    assert [a["code"] for a in donnees["avertissements_forces"]] == ["calendrier_incomplet_force"]


@pytest.mark.effets_en_base
@pytest.mark.parametrize("profil", PROFILS)
def test_brouillon_non_force_au_calendrier_devenu_incomplet_refuse_et_garde_sa_marque(
    societe_vierge, monkeypatch, profil
):
    """Brouillon généré sur un calendrier complet (aucun forçage écrit), dont des
    jours manquent depuis : le geste sur l'avance ne le recalcule pas en forçant
    (il paierait ces jours en entier sans le dire). Refus, marque gardée, et la
    réponse dit pourquoi ; il ne se valide pas avant d'être régénéré."""
    base = _brouillon_d_octobre_force(societe_vierge, monkeypatch, profil)
    ligne = base.ligne("payslips", employee_id=SALARIE, year=2026, month=10)
    donnees = dict(ligne["payslip_data"])
    donnees.pop("avertissements_forces")
    ligne["payslip_data"] = donnees

    reponse = _saisir_un_acompte_deja_verse_le_14_octobre()

    assert reponse["bulletins_recalcules"] is None, reponse["bulletins_recalcules"]
    assert reponse["a_regenerer"] and "n'a pas pu être recalculé tout seul" in reponse["a_regenerer"], reponse[
        "a_regenerer"
    ]
    assert "jours à compléter" in reponse["a_regenerer"], reponse["a_regenerer"]
    apres = base.ligne("payslips", employee_id=SALARIE, year=2026, month=10)["payslip_data"]
    assert apres.get("recalcul_en_attente"), apres.keys()
