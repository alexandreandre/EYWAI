"""Mutuelle pendant un congé sans solde de tout le mois, métallurgie (L22 bis, 28/11/2026).

CCN métallurgie, annexe 9, art. 9.2.b (KALIARTI000046315266) et 15.2.b (KALIARTI000046315320),
ouverts le 28/11/2026 : la suspension « non indemnisée » vise « notamment » le congé sabbatique, le
congé parental d'éducation total, le congé pour création d'entreprise et le « congé sans solde, tel
que convenu après accord entre l'employeur et le salarié ». Garanties maintenues le mois où la
suspension intervient (cotisation due) et le mois civil suivant (« aucune cotisation n'est due ») ;
au-delà, l'assureur prélève directement le salarié qui reste affilié. Rien au bulletin.

Dans Martine, sabbatique et création d'entreprise se saisissent (et s'importent) en sans solde.
Un arrêt de travail n'est pas une suspension non indemnisée (IJSS) : il garde la mutuelle, même
retenu en entier sans maintien. Aux deux générateurs.
"""

from __future__ import annotations

import calendar
from datetime import date, timedelta

import pytest

from app.modules.payroll.documents import payslip_generator as pg
from app.modules.payroll.documents import payslip_generator_forfait as pgf
from app.modules.payroll.engine.conge_parental import (
    CODE_MUTUELLE_DU_MOIS_DE_DEBUT,
    CODE_MUTUELLE_SANS_REMUNERATION,
    CODE_MUTUELLE_SUSPENDUE,
)
from app.shared.domain.suspension_non_indemnisee import periodes_de_suspension
from tests.unit.payroll.profils_salaries import ANNEE, DEUX_GENERATEURS, MOIS, alertes, banc  # noqa: F401

pytestmark = pytest.mark.unit

MUTUELLE = {"adhesion": True, "libelle": "Mutuelle fictive", "montant_salarial": 30.0, "montant_patronal": 40.0}


def _ouvres(debut: date, fin: date) -> list[str]:
    out, jour = [], debut
    while jour <= fin:
        if jour.weekday() < 5:
            out.append(jour.isoformat())
        jour += timedelta(days=1)
    return out


def _demande(debut: date, fin: date) -> dict:
    return {"type": "sans_solde", "status": "validated", "selected_days": _ouvres(debut, fin)}


def _planning(demandes: list[dict], types_du_mois: dict[int, object] | None = None):
    """Les jours des demandes en absence non rémunérée, au mois et aux mois voisins."""
    jours = {date.fromisoformat(j) for d in demandes for j in d["selected_days"]}
    par_mois: dict[tuple[int, int], dict[int, object]] = {}
    for m in (MOIS - 1, MOIS, MOIS + 1):
        par_mois[(ANNEE, m)] = {
            j: "absence_non_remuneree"
            for j in range(1, calendar.monthrange(ANNEE, m)[1] + 1)
            if date(ANNEE, m, j) in jours
        }
    du_mois = par_mois.pop((ANNEE, MOIS))
    du_mois.update(types_du_mois or {})
    return du_mois, par_mois


@pytest.fixture
def metallurgie(monkeypatch):
    payload = {"idcc": "3248", "libelle": "Métallurgie"}
    monkeypatch.setattr(pg, "build_convention_collective_payload", lambda *_a, **_k: dict(payload))
    monkeypatch.setattr(pgf, "build_convention_collective_payload", lambda *_a, **_k: dict(payload))


def _generer(banc, profil, demandes, types_du_mois=None):  # noqa: F811
    jours, voisins = _planning(demandes, types_du_mois)
    specificites = {"prelevement_a_la_source": {"taux": 0.0, "is_personnalise": True}, "mutuelle": dict(MUTUELLE)}
    return banc.generer(
        profil,
        jours=jours,
        jours_des_mois_voisins=voisins,
        absences=demandes,
        fiche_en_plus={"specificites_paie": specificites},
    )


def _mutuelle(donnees: dict) -> list[dict]:
    s = donnees.get("structure_cotisations") or {}
    return [l for l in s.get("bloc_principales") or [] if isinstance(l, dict) and l.get("coti_id") == "mutuelle"]


def _cotise(donnees: dict, coti_id: str) -> float:
    s = donnees.get("structure_cotisations") or {}
    lignes = [l for b in ("bloc_principales", "bloc_csg_non_deductible") for l in s.get(b) or [] if isinstance(l, dict)]
    lignes += list((s.get("bloc_autres_contributions") or {}).get("lignes") or [])
    return round(
        sum(float(l.get("montant_salarial") or 0) + float(l.get("montant_patronal") or 0)
            for l in lignes if l.get("coti_id") == coti_id),
        2,
    )


def _mentions(donnees: dict, code: str) -> list[dict]:
    return [a for a in donnees.get("alertes_baremes") or [] if isinstance(a, dict) and a.get("code") == code]


#: Sans solde depuis le 14/09, jusqu'au 30/11 : octobre est le mois civil suivant le début.
DEPUIS_SEPTEMBRE = [_demande(date(2026, 9, 14), date(2026, 11, 30))]


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_sans_solde_de_tout_le_mois_apres_le_debut_aucune_mutuelle(banc, metallurgie, profil):  # noqa: F811
    donnees = _generer(banc, profil, DEPUIS_SEPTEMBRE)

    assert _mutuelle(donnees) == []
    assert _cotise(donnees, "forfait_social") == 0.0
    assert _cotise(donnees, "csg_deductible") == 0.0
    assert float(donnees.get("net_a_payer") or 0) == pytest.approx(0.0, abs=0.01)
    (mention,) = _mentions(donnees, CODE_MUTUELLE_SUSPENDUE)
    assert mention["severity"] == "info"
    assert "Congé sans solde depuis le 14/09/2026" in mention["message"]
    assert "annexe 9, art. 9.2.b" in mention["message"]
    assert CODE_MUTUELLE_SANS_REMUNERATION not in alertes(donnees)


@pytest.mark.parametrize("profil", ("heures",))
def test_sans_solde_qui_commence_le_mois_mutuelle_due(banc, metallurgie, profil):  # noqa: F811
    donnees = _generer(banc, profil, [_demande(date(2026, 10, 1), date(2026, 11, 30))])

    (ligne,) = _mutuelle(donnees)
    assert (ligne["montant_salarial"], ligne["montant_patronal"]) == (30.0, 40.0)
    (mention,) = _mentions(donnees, CODE_MUTUELLE_DU_MOIS_DE_DEBUT)
    assert mention["severity"] == "info"


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_deux_demandes_separees_par_un_week_end_une_seule_suspension(banc, metallurgie, profil):  # noqa: F811
    """Du 14/09 au vendredi 02/10, puis du lundi 05/10 au 30/11 : la suspension a commencé en
    septembre, octobre n'a rien à cotiser."""
    demandes = [_demande(date(2026, 9, 14), date(2026, 10, 2)), _demande(date(2026, 10, 5), date(2026, 11, 30))]
    donnees = _generer(banc, profil, demandes)

    assert _mutuelle(donnees) == []
    assert len(_mentions(donnees, CODE_MUTUELLE_SUSPENDUE)) == 1


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_sans_solde_qui_finit_dans_le_mois_mutuelle_due(banc, metallurgie, profil):  # noqa: F811
    donnees = _generer(banc, profil, [_demande(date(2026, 9, 14), date(2026, 10, 16))])

    assert len(_mutuelle(donnees)) == 1
    assert _mentions(donnees, CODE_MUTUELLE_SUSPENDUE) == []


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_un_arret_dans_le_mois_garde_la_mutuelle(banc, metallurgie, profil):  # noqa: F811
    """Sans solde depuis septembre, arrêt maladie du 19 au 30/10 : l'arrêt est indemnisé par la
    Sécurité sociale, le mois n'est pas entièrement une suspension non indemnisée."""
    arret = {
        j: {"type": "arret_maladie", "arret_type": "maladie"}
        for j in range(19, 31)
        if date(ANNEE, MOIS, j).weekday() < 5
    }
    demandes = [_demande(date(2026, 9, 14), date(2026, 10, 16)), _demande(date(2026, 11, 2), date(2026, 11, 30))]
    donnees = _generer(banc, profil, demandes, arret)

    assert len(_mutuelle(donnees)) == 1
    assert _mentions(donnees, CODE_MUTUELLE_SUSPENDUE) == []


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_arret_de_tout_le_mois_sans_maintien_garde_la_mutuelle(banc, metallurgie, profil):  # noqa: F811
    arret = {
        j: {"type": "arret_maladie", "arret_type": "maladie"}
        for j in range(1, 32)
        if date(ANNEE, MOIS, j).weekday() < 5
    }
    donnees = _generer(banc, profil, [], arret)

    assert len(_mutuelle(donnees)) == 1
    assert _mentions(donnees, CODE_MUTUELLE_SUSPENDUE) == []


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_sans_solde_au_planning_sans_demande_inchange(banc, metallurgie, profil):  # noqa: F811
    """Sans demande validée, pas de bornes : la mutuelle reste (comportement d'avant)."""
    jours = {
        j: "absence_non_remuneree"
        for j in range(1, 32)
        if date(ANNEE, MOIS, j).weekday() < 5
    }
    donnees = _generer(banc, profil, [], jours)

    assert len(_mutuelle(donnees)) == 1
    assert _mentions(donnees, CODE_MUTUELLE_SUSPENDUE) == []


@pytest.mark.parametrize("profil", DEUX_GENERATEURS)
def test_hors_metallurgie_sans_solde_inchange_sans_alerte(banc, profil):  # noqa: F811
    """Hors métallurgie, seule le congé parental porte l'alerte demandée ; le sans solde reste tel quel."""
    donnees = _generer(banc, profil, DEPUIS_SEPTEMBRE)

    assert len(_mutuelle(donnees)) == 1
    assert not any("mutuelle" in c for c in alertes(donnees))


def test_periodes_chainees_par_dessus_un_week_end():
    demandes = [_demande(date(2026, 9, 14), date(2026, 10, 2)), _demande(date(2026, 10, 5), date(2026, 11, 30))]
    assert periodes_de_suspension(demandes) == [{"debut": "2026-09-14", "fin": "2026-11-30"}]
    # Un jour ouvré d'écart : deux suspensions.
    demandes = [_demande(date(2026, 9, 14), date(2026, 10, 2)), _demande(date(2026, 10, 6), date(2026, 11, 30))]
    assert len(periodes_de_suspension(demandes)) == 2
    # Un arrêt ou une demande refusée ne comptent pas.
    assert periodes_de_suspension([{"type": "arret_maladie", "selected_days": ["2026-10-01"]}]) == []
    assert periodes_de_suspension([{**_demande(date(2026, 10, 1), date(2026, 10, 2)), "status": "refused"}]) == []
