"""« Solde initial » remplace le solde repris de l'année choisie (lot SOLDES).

Appel du 03/12 : « Donne-nous la main sur les soldes initiaux, on les corrige
nous-mêmes, on n'en parle plus. » Jusqu'ici, « Solde initial » ajoutait un
mouvement de plus, daté de l'année en cours : le solde repris restait, et le
nouveau s'y ajoutait.

Désormais : le solde repris de l'année (solde initial, et l'ajustement de
reprise de Cartol du 05/12, reconnu à son marqueur et au mois de la reprise)
passe « remplacé », gardé pour la trace, et un seul solde initial le remplace,
au mois de la reprise. Les compteurs (bulletin, compteur reporté de Cartol,
cache de l'écran) relisent le nouveau. Jamais de double compte silencieux.
"""

from __future__ import annotations

from datetime import date
from unittest.mock import patch

import pytest

from app.modules.modulation.application import hour_account_commands as cmd
from app.modules.modulation.application.payroll_hook import (
    apply_modulation_hour_account_to_calendar,
)
from app.modules.modulation.domain.hour_account_rules import (
    solde_au,
    solde_repris_de,
    soldes_repris,
)
from tests.unit.base_en_memoire import BaseEnMemoire

pytestmark = pytest.mark.unit

_SOCIETE = "aaaaaaaa-1111-1111-1111-111111111111"
_SALARIE = "bbbbbbbb-2222-2222-2222-222222222222"
_AILLEURS = "cccccccc-3333-3333-3333-333333333333"
_T = "employee_modulation_movements"

#: La note de la reprise de Cartol du 05/12 (script modulation-cartol/appliquer.py),
#: telle que les 64 lignes de la base la portent (lecture du 06/12).
_NOTE_REPRISE_CARTOL = (
    "modul-cartol-reprise-quadra-20-09 — solde Quadra au 20/09 = 23.50 h (reprise au 30/09)"
)


def _mvt(t, h, annee, mois, *, statut="validated", source="manual_rh", note=None, id=None):
    return {
        "id": id or f"{t}-{annee}-{mois}-{h}",
        "company_id": _SOCIETE,
        "employee_id": _SALARIE,
        "movement_type": t,
        "hours": h,
        "year": annee,
        "month": mois,
        "status": statut,
        "source": source,
        "note": note,
        "metadata": {},
    }


# --- Le solde repris, lu dans les mouvements ---


def test_le_solde_repris_est_le_solde_initial_de_l_annee():
    mvts = [
        _mvt("opening_balance", 54.55, 2026, 9, note="Solde de récupération repris de Quadra au 30/09/2026"),
        _mvt("credit_hs", 3.0, 2026, 10, source="payroll_auto"),
        _mvt("opening_balance", 9.0, 2025, None),
    ]
    repris = solde_repris_de(mvts, 2026)
    assert (repris.annee, repris.mois, repris.heures) == (2026, 9, 54.55)
    assert [m["movement_type"] for m in repris.mouvements] == ["opening_balance"]
    assert solde_repris_de(mvts, 2024) is None
    # L'année la plus récente d'abord.
    assert [s.annee for s in soldes_repris(mvts)] == [2026, 2025]


def test_l_ajustement_de_reprise_de_cartol_fait_partie_du_solde_repris():
    mvts = [
        _mvt("adjustment", 23.5, 2026, 9, note=_NOTE_REPRISE_CARTOL),
        # Ajustement RH ordinaire : pas une reprise.
        _mvt("adjustment", 2.0, 2026, 9, note="Oubli de septembre"),
        _mvt("adjustment", -1.0, 2026, 12, note=None),
        # Variation de la paie : jamais une reprise.
        _mvt("adjustment", -4.0, 2026, 10, source="payroll_auto", note="reprise"),
    ]
    repris = solde_repris_de(mvts, 2026)
    assert (repris.mois, repris.heures) == (9, 23.5)
    assert len(repris.mouvements) == 1


def test_le_mot_reprise_seul_ne_fait_pas_un_solde_repris():
    """Seul le marqueur du script de reprise compte, au mois de la reprise."""
    mvts = [
        _mvt("opening_balance", 54.55, 2026, 9),
        _mvt("adjustment", 3.0, 2026, 12, note="correction reprise Quadra"),
        _mvt("adjustment", -2.0, 2026, 12, note="reprise du travail"),
        _mvt("adjustment", 1.0, 2026, 9, note="Reprise Quadra"),
        # Le marqueur, mais pas au mois de sa reprise : pas un solde repris.
        _mvt("adjustment", 4.0, 2026, 10, note=_NOTE_REPRISE_CARTOL),
    ]
    repris = solde_repris_de(mvts, 2026)
    assert (repris.mois, repris.heures) == (9, 54.55)
    assert [m["movement_type"] for m in repris.mouvements] == ["opening_balance"]


def test_sans_solde_initial_le_mois_est_celui_de_la_reprise_de_cartol():
    mvts = [
        _mvt("adjustment", 23.5, 2026, 9, note=_NOTE_REPRISE_CARTOL),
        _mvt("adjustment", 3.0, 2026, 12, note="correction reprise Quadra"),
    ]
    repris = solde_repris_de(mvts, 2026)
    assert (repris.mois, repris.heures) == (9, 23.5)


#: Une seconde reprise du script, au 31/10 (relecture du 06/12 : même année,
#: autre mois que le solde initial).
_NOTE_REPRISE_OCTOBRE = (
    "modul-cartol-reprise-quadra-20-10 — solde Quadra au 20/10 = 4.00 h (reprise au 31/10)"
)


def test_les_reprises_de_tous_les_mois_de_l_annee_font_le_solde_repris():
    """Relecture du 06/12 : un ajustement de reprise d'un autre mois de l'année
    que le solde initial en fait partie ; sinon le nouveau solde s'y ajoute."""
    mvts = [
        _mvt("opening_balance", 54.55, 2026, 9, id="ouverture"),
        _mvt("adjustment", -31.05, 2026, 9, id="septembre", note=_NOTE_REPRISE_CARTOL),
        _mvt("adjustment", 4.0, 2026, 10, id="octobre", note=_NOTE_REPRISE_OCTOBRE),
        _mvt("adjustment", 2.0, 2026, 10, id="rh", note="Oubli d'octobre"),
        _mvt("adjustment", 1.0, 2025, 10, id="2025", note=_NOTE_REPRISE_OCTOBRE),
    ]
    repris = solde_repris_de(mvts, 2026)
    assert sorted(m["id"] for m in repris.mouvements) == ["octobre", "ouverture", "septembre"]
    assert repris.heures == 27.5
    # Le nouveau solde garde le mois du solde initial.
    assert repris.mois == 9


def test_un_solde_deja_remplace_ne_compte_plus():
    mvts = [
        _mvt("opening_balance", 54.55, 2026, 9, statut="cancelled"),
        _mvt("opening_balance", 60.0, 2026, 9),
    ]
    assert solde_repris_de(mvts, 2026).heures == 60.0


# --- Le geste : remplacer, jamais ajouter ---


class _Base:
    """Les mouvements du salarié en mémoire, derrière le vrai dépôt."""

    def __init__(self, monkeypatch, mouvements):
        self.base = BaseEnMemoire(
            {
                _T: mouvements,
                "employees": [
                    {"id": _SALARIE, "company_id": _SOCIETE, "hs_routing_override": None},
                    {"id": _AILLEURS, "company_id": "autre-societe", "hs_routing_override": None},
                ],
                "company_modulation_settings": [
                    {"company_id": _SOCIETE, "hour_account_enabled": True, "hs_routing_policy": "account_all",
                     "account_credit_source": "surplus_over_modulated", "max_account_balance_hours": 14.0,
                     "hs_franchise_hours_per_period": 14.0}
                ],
                "employee_modulation_counters": [],
            }
        )
        self.base.brancher(monkeypatch)

    def actifs(self):
        return [m for m in self.base.lignes(_T) if m["status"] in ("validated", "applied_payroll")]


def test_le_solde_initial_remplace_le_solde_repris(monkeypatch):
    b = _Base(monkeypatch, [
        _mvt("opening_balance", 54.55, 2026, 9, id="ancien",
             note="Solde de récupération repris de Quadra au 30/09/2026"),
        _mvt("credit_hs", 3.0, 2026, 10, source="payroll_auto", id="credit"),
    ])
    nouveau = cmd.remplacer_solde_initial(_SOCIETE, _SALARIE, 60.25, year=2026, validated_by="rh-1")

    # L'ancien reste, « remplacé » : hors du solde, gardé pour la trace.
    ancien = b.base.ligne(_T, id="ancien")
    assert ancien["status"] == "cancelled"
    assert ancien["metadata"]["remplace_par"] == nouveau.id
    assert ancien["note"] == "Solde de récupération repris de Quadra au 30/09/2026"
    # Un seul solde initial actif, au mois du solde repris, l'ancien dans sa note.
    ouvertures = [m for m in b.actifs() if m["movement_type"] == "opening_balance"]
    assert len(ouvertures) == 1
    assert (nouveau.year, nouveau.month, nouveau.hours) == (2026, 9, 60.25)
    assert nouveau.note == "Remplace le solde repris (54,55 h)"
    assert nouveau.metadata["solde_repris_avant"] == 54.55
    assert [m["id"] for m in nouveau.metadata["remplace"]] == ["ancien"]
    assert nouveau.metadata["remplace"][0]["note"] == "Solde de récupération repris de Quadra au 30/09/2026"
    # Le compteur relit le nouveau solde ; le reste ne bouge pas.
    assert solde_au(b.base.lignes(_T), 2026, 9) == 60.25
    assert solde_au(b.base.lignes(_T), 2026, 10) == 63.25
    assert b.base.ligne(_T, id="credit")["status"] == "validated"
    # Le cache de l'écran aussi.
    assert b.base.ligne("employee_modulation_counters", employee_id=_SALARIE, year=2026)[
        "account_balance_hours"
    ] == 63.25


def test_la_reprise_de_cartol_est_remplacee_en_entier(monkeypatch):
    b = _Base(monkeypatch, [
        _mvt("opening_balance", 54.55, 2026, 9, id="ouverture"),
        _mvt("adjustment", -31.05, 2026, 9, id="reprise", note=_NOTE_REPRISE_CARTOL),
        _mvt("adjustment", 2.0, 2026, 9, id="rh", note="Oubli de septembre"),
        _mvt("adjustment", 3.0, 2026, 12, id="correction", note="correction reprise Quadra"),
        _mvt("adjustment", -2.0, 2026, 12, id="travail", note="reprise du travail"),
    ])
    nouveau = cmd.remplacer_solde_initial(_SOCIETE, _SALARIE, 20.0, year=2026, note="Relevé Quadra corrigé")
    assert {m["id"] for m in b.base.lignes(_T, status="cancelled")} == {"ouverture", "reprise"}
    for garde in ("rh", "correction", "travail"):
        assert b.base.ligne(_T, id=garde)["status"] == "validated"
    # Daté du mois de la reprise (30/09), jamais de décembre.
    assert nouveau.month == 9
    assert nouveau.note == "Remplace le solde repris (23,5 h) ; Relevé Quadra corrigé"
    assert solde_au(b.base.lignes(_T), 2026, 9) == 22.0
    assert solde_au(b.base.lignes(_T), 2026, 12) == 23.0


def test_l_annee_choisie_est_celle_du_mouvement(monkeypatch):
    b = _Base(monkeypatch, [_mvt("opening_balance", 5.0, 2026, 9, id="2026")])
    nouveau = cmd.remplacer_solde_initial(_SOCIETE, _SALARIE, 8.0, year=2025)
    # 2025 n'avait pas de solde repris : rien n'est remplacé, rien de 2026 ne bouge.
    assert (nouveau.year, nouveau.month) == (2025, None)
    assert nouveau.note is None and nouveau.metadata == {}
    assert b.base.ligne(_T, id="2026")["status"] == "validated"


def test_sans_annee_le_geste_est_refuse(monkeypatch):
    b = _Base(monkeypatch, [])
    with pytest.raises(ValueError, match="année"):
        cmd.remplacer_solde_initial(_SOCIETE, _SALARIE, 0.0, year=None)
    assert b.base.lignes(_T) == []


def test_si_le_remplacement_echoue_le_nouveau_solde_ne_s_ajoute_pas(monkeypatch):
    b = _Base(monkeypatch, [_mvt("opening_balance", 54.55, 2026, 9, id="ancien")])
    with patch(f"{cmd.__name__}.repo.marquer_remplaces", side_effect=RuntimeError("réseau")):
        with pytest.raises(cmd.SoldeInitialNonRemplace, match="rien n'a changé"):
            cmd.remplacer_solde_initial(_SOCIETE, _SALARIE, 60.0, year=2026)
    # Le nouveau est annulé, gardé pour la trace ; l'ancien fait toujours le solde.
    assert [m["id"] for m in b.actifs()] == ["ancien"]
    assert solde_au(b.base.lignes(_T), 2026, 9) == 54.55


def test_un_remplacement_partiel_est_defait(monkeypatch):
    """Une ligne du solde repris a changé entre la lecture et le remplacement :
    une seule des deux passe « remplacée ». Rien ne reste à moitié fait."""
    b = _Base(monkeypatch, [
        _mvt("opening_balance", 54.55, 2026, 9, id="ouverture"),
        _mvt("adjustment", -31.05, 2026, 9, id="reprise", note=_NOTE_REPRISE_CARTOL),
    ])
    vrai = cmd.repo.marquer_remplaces

    def une_seule(ids, par):
        return vrai(ids[:1], par)

    with patch(f"{cmd.__name__}.repo.marquer_remplaces", side_effect=une_seule):
        with pytest.raises(cmd.SoldeInitialNonRemplace, match="rien n'a changé"):
            cmd.remplacer_solde_initial(_SOCIETE, _SALARIE, 60.0, year=2026)
    assert sorted(m["id"] for m in b.actifs()) == ["ouverture", "reprise"]
    assert b.base.ligne(_T, id="ouverture")["metadata"] == {}
    assert solde_au(b.base.lignes(_T), 2026, 9) == 23.5


def test_si_le_nouveau_solde_ne_peut_pas_etre_annule_l_appel_le_dit(monkeypatch):
    _Base(monkeypatch, [_mvt("opening_balance", 54.55, 2026, 9, id="ancien")])
    with (
        patch(f"{cmd.__name__}.repo.marquer_remplaces", return_value=[]),
        patch(f"{cmd.__name__}.repo.annuler_mouvement", side_effect=RuntimeError("réseau")),
    ):
        with pytest.raises(cmd.SoldeInitialNonRemplace, match="compté deux fois"):
            cmd.remplacer_solde_initial(_SOCIETE, _SALARIE, 60.0, year=2026)


def test_le_compteur_reporte_de_cartol_relit_le_nouveau_solde(monkeypatch):
    """Octobre de Cartol (plafond 14 h) : le solde d'avant est le solde remplacé."""
    b = _Base(monkeypatch, [
        _mvt("adjustment", 23.5, 2026, 9, id="reprise", note=_NOTE_REPRISE_CARTOL),
    ])
    bilan = {"semaines": [], "heures_25": 2.0, "heures_50": 0.0}
    bornes = (date(2026, 9, 21), date(2026, 10, 25))

    def octobre():
        return apply_modulation_hour_account_to_calendar(
            _SOCIETE, _SALARIE, 2026, 10, [], persister=False,
            bornes_variables=bornes, bilan_des_semaines=bilan,
        )[2].compteur_reporte

    assert octobre()["solde_avant"] == 23.5
    cmd.remplacer_solde_initial(_SOCIETE, _SALARIE, 5.0, year=2026)
    assert b.base.ligne(_T, id="reprise")["status"] == "cancelled"
    apres = octobre()
    assert apres["solde_avant"] == 5.0
    assert apres["solde_apres"] == 7.0


def test_les_reprises_d_un_autre_mois_sont_remplacees_aussi(monkeypatch):
    b = _Base(monkeypatch, [
        _mvt("opening_balance", 54.55, 2026, 9, id="ouverture"),
        _mvt("adjustment", 4.0, 2026, 10, id="octobre", note=_NOTE_REPRISE_OCTOBRE),
        _mvt("adjustment", 2.0, 2026, 10, id="rh", note="Oubli d'octobre"),
    ])
    nouveau = cmd.remplacer_solde_initial(_SOCIETE, _SALARIE, 20.0, year=2026)
    assert {m["id"] for m in b.base.lignes(_T, status="cancelled")} == {"ouverture", "octobre"}
    assert [m["id"] for m in nouveau.metadata["remplace"]] == ["ouverture", "octobre"]
    # Octobre : le nouveau solde et l'ajustement ordinaire, jamais la reprise d'octobre.
    assert solde_au(b.base.lignes(_T), 2026, 10) == 22.0


def test_l_ecran_compte_les_mouvements_remplaces(monkeypatch):
    _Base(monkeypatch, [
        _mvt("opening_balance", 54.55, 2026, 9, id="ouverture"),
        _mvt("adjustment", 4.0, 2026, 10, id="octobre", note=_NOTE_REPRISE_OCTOBRE),
    ])
    (solde,) = cmd.soldes_repris_du_salarie(_SALARIE)
    assert solde["hours"] == 58.55
    assert solde["movement_count"] == 2
    assert solde["months"] == [9, 10]


# --- Une erreur après l'écriture : relire la base (relecture du 06/12) ---


def _ecrit_puis_leve(vrai, combien=None):
    """Un faux dépôt : la base écrit (tout, ou les `combien` premières lignes),
    puis la réponse se perd."""

    def faux(ids, par):
        vrai(ids if combien is None else ids[:combien], par)
        raise TimeoutError("réponse perdue")

    return faux


def test_ecrit_puis_erreur_le_nouveau_solde_est_garde(monkeypatch):
    """Tout est passé « remplacé » avant l'erreur : la base le dit, le nouveau
    solde reste, le compteur est juste (jamais trop bas)."""
    b = _Base(monkeypatch, [_mvt("opening_balance", 54.55, 2026, 9, id="ancien")])
    with patch(f"{cmd.__name__}.repo.marquer_remplaces", side_effect=_ecrit_puis_leve(cmd.repo.marquer_remplaces)):
        nouveau = cmd.remplacer_solde_initial(_SOCIETE, _SALARIE, 60.0, year=2026)
    assert b.base.ligne(_T, id="ancien")["status"] == "cancelled"
    assert [m["id"] for m in b.actifs()] == [nouveau.id]
    assert solde_au(b.base.lignes(_T), 2026, 9) == 60.0


def test_ecrit_en_partie_puis_erreur_tout_est_remis(monkeypatch):
    """Une ligne sur deux passe « remplacée », puis l'erreur : elle revient, le
    nouveau solde est annulé, et « rien n'a changé » est vrai."""
    b = _Base(monkeypatch, [
        _mvt("opening_balance", 54.55, 2026, 9, id="ouverture"),
        _mvt("adjustment", -31.05, 2026, 9, id="reprise", note=_NOTE_REPRISE_CARTOL),
    ])
    with patch(
        f"{cmd.__name__}.repo.marquer_remplaces",
        side_effect=_ecrit_puis_leve(cmd.repo.marquer_remplaces, combien=1),
    ):
        with pytest.raises(cmd.SoldeInitialNonRemplace, match="rien n'a changé"):
            cmd.remplacer_solde_initial(_SOCIETE, _SALARIE, 60.0, year=2026)
    assert sorted(m["id"] for m in b.actifs()) == ["ouverture", "reprise"]
    assert b.base.ligne(_T, id="ouverture")["metadata"] == {}
    assert solde_au(b.base.lignes(_T), 2026, 9) == 23.5


def test_base_illisible_apres_l_erreur_le_message_ne_promet_rien(monkeypatch):
    """La base ne se relit pas : Martine ne sait pas ce qui est resté. Jamais
    « rien n'a changé » : le message dit de vérifier le compteur."""
    _Base(monkeypatch, [_mvt("opening_balance", 54.55, 2026, 9, id="ancien")])
    with (
        patch(f"{cmd.__name__}.repo.marquer_remplaces", side_effect=_ecrit_puis_leve(cmd.repo.marquer_remplaces)),
        patch(f"{cmd.__name__}.repo.mouvements_par_ids", side_effect=TimeoutError("réseau")),
    ):
        with pytest.raises(cmd.SoldeInitialNonRemplace) as erreur:
            cmd.remplacer_solde_initial(_SOCIETE, _SALARIE, 60.0, year=2026)
    message = str(erreur.value)
    assert "rien n'a changé" not in message
    assert "n'a pas pu relire" in message


# --- Les routes de l'écran ---


def _client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.core.security import get_current_user
    from app.modules.modulation.api.router import router
    from app.modules.users.schemas.responses import CompanyAccess, User

    compte = User(
        id="dddddddd-4444-4444-4444-444444444444",
        email="compte@societe-a.fr",
        first_name="R",
        last_name="H",
        is_platform_admin=False,
        is_group_admin=False,
        accessible_companies=[
            CompanyAccess(company_id=_SOCIETE, company_name="Société A", role="rh", is_primary=True)
        ],
        active_company_id=_SOCIETE,
    )
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_current_user] = lambda: compte
    return TestClient(app)


@pytest.fixture
def perimetre(monkeypatch):
    from fastapi import HTTPException

    from app.modules.modulation.api import router as routes

    def verifier(_self, societe, salarie):
        if salarie != _SALARIE or societe != _SOCIETE:
            raise HTTPException(status_code=404, detail="Ressource introuvable")

    monkeypatch.setattr(type(routes.access_control_service), "assert_employee_in_company", verifier)


def test_l_ecran_lit_le_solde_repris_puis_le_remplace(monkeypatch, perimetre):
    b = _Base(monkeypatch, [
        _mvt("opening_balance", 54.55, 2026, 9, id="ancien",
             note="Solde de récupération repris de Quadra au 30/09/2026"),
    ])
    client = _client()
    url = f"/api/modulation/employees/{_SALARIE}/opening-balances"
    assert client.get(url).json() == [
        {"year": 2026, "month": 9, "hours": 54.55,
         "notes": ["Solde de récupération repris de Quadra au 30/09/2026"],
         "movement_count": 1, "months": [9]},
    ]
    r = client.post(
        f"/api/modulation/employees/{_SALARIE}/opening-balance", json={"hours": 60.25, "year": 2026}
    )
    assert r.status_code == 200, r.text
    assert r.json()["metadata"]["solde_repris_avant"] == 54.55
    assert client.get(url).json()[0]["hours"] == 60.25
    assert len([m for m in b.actifs() if m["movement_type"] == "opening_balance"]) == 1


def test_une_requete_sans_annee_est_refusee(monkeypatch, perimetre):
    b = _Base(monkeypatch, [])
    r = _client().post(f"/api/modulation/employees/{_SALARIE}/opening-balance", json={"hours": 5})
    assert r.status_code == 400
    assert "année" in r.json()["detail"]
    assert b.base.lignes(_T) == []


def test_un_echec_du_remplacement_repond_un_message_clair(monkeypatch, perimetre):
    _Base(monkeypatch, [_mvt("opening_balance", 54.55, 2026, 9, id="ancien")])
    with patch(f"{cmd.__name__}.repo.marquer_remplaces", return_value=[]):
        r = _client().post(
            f"/api/modulation/employees/{_SALARIE}/opening-balance", json={"hours": 5, "year": 2026}
        )
    assert r.status_code == 409
    assert "rien n'a changé" in r.json()["detail"]


def test_un_solde_nul_ou_negatif_se_saisit(monkeypatch, perimetre):
    _Base(monkeypatch, [])
    url = f"/api/modulation/employees/{_SALARIE}/opening-balance"
    assert _client().post(url, json={"hours": 0, "year": 2026}).status_code == 200
    assert _client().post(url, json={"hours": -3.5, "year": 2026}).status_code == 200


def test_le_salarie_d_une_autre_societe_n_est_pas_touche(monkeypatch, perimetre):
    b = _Base(monkeypatch, [])
    r = _client().post(
        f"/api/modulation/employees/{_AILLEURS}/opening-balance", json={"hours": 5, "year": 2026}
    )
    assert r.status_code == 404
    assert b.base.lignes(_T) == []
