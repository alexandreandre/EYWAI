"""Poser une même absence à plusieurs salariés (séance du 04/12 : le pont du
12 et du 13, payé en CP). Mêmes contrôles que la création unitaire ; la
réponse dit, salarié par salarié, ce qui est en base après l'appel : posé,
déjà posé, resté en attente, refusé (relecture du 04/12)."""

from contextlib import ExitStack
from datetime import date
from unittest.mock import patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.calendar_write_context import MESSAGE_CALENDRIER_RESERVE, CalendrierReserve
from app.core.security import get_current_user
from app.main import app
from app.modules.absences.api import router as module_router
from app.modules.users.schemas.responses import CompanyAccess, User

_SOCIETE = "aaaaaaaa-1111-1111-1111-111111111111"
_A = "cccccccc-3333-3333-3333-333333333331"
_B = "cccccccc-3333-3333-3333-333333333332"
_C = "cccccccc-3333-3333-3333-333333333333"
_D = "cccccccc-3333-3333-3333-333333333334"


def _utilisateur(role: str) -> User:
    return User(
        id="dddddddd-4444-4444-4444-444444444444", email="rh@societe-a.fr",
        first_name="Rita", last_name="Aitch", is_platform_admin=False, is_group_admin=False,
        accessible_companies=[CompanyAccess(company_id=_SOCIETE, company_name="Société A", role=role, is_primary=True)],
        active_company_id=_SOCIETE,
    )


@pytest.fixture
def client_rh():
    app.dependency_overrides[get_current_user] = lambda: _utilisateur("rh")
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


@pytest.fixture
def client_salarie():
    app.dependency_overrides[get_current_user] = lambda: _utilisateur("collaborateur")
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


_PONT = {"type": "conge_paye", "selected_days": ["2026-11-12", "2026-11-13"]}


# --------------------------------------------------------------------------
# Le résultat salarié par salarié (la création unitaire est doublée)
# --------------------------------------------------------------------------


def test_chaque_salarie_passe_par_la_creation_unitaire_et_son_etat_est_dit(client_rh):
    appels = []

    def creer(demande, utilisateur):
        appels.append(demande)
        if demande.employee_id == _B:
            raise HTTPException(status_code=400, detail="Impossible de créer une demande d'absence après le dernier jour travaillé (31/10/2026).")
        if demande.employee_id == _C:
            raise module_router._RienAPoser("Rien n'est posé : du 12/11/2026 au 13/11/2026 (déjà posé : congé payé, demande validée).")
        if demande.employee_id == _D:
            raise module_router._PoseInachevee(
                400, "Validation impossible. La demande est restée en attente et n'a pas pu être annulée.",
                statut="en_attente", absence_id="abs-d",
            )
        return {"id": "abs-a", "notes": ["Jour non posé : le 12/11/2026 (avant l'entrée du 13/11/2026)."]}

    with patch("app.modules.absences.api.router._creer_une_demande", side_effect=creer):
        reponse = client_rh.post(
            "/api/absences/requests/bulk",
            json={**_PONT, "employee_ids": [_A, _B, " ", _C, _A, "", _D]},
        )

    assert reponse.status_code == 200, reponse.text
    corps = reponse.json()
    # Un salarié en double n'est posé qu'une fois ; un identifiant vide n'est pas une ligne.
    assert [d.employee_id for d in appels] == [_A, _B, _C, _D]
    assert all(d.type == "conge_paye" and [j.isoformat() for j in d.selected_days] == _PONT["selected_days"] for d in appels)
    assert (corps["crees"], corps["deja_poses"], corps["en_attente"], corps["refuses"]) == (1, 1, 1, 1)
    par_salarie = {r["employee_id"]: r for r in corps["resultats"]}
    assert par_salarie[_A]["statut"] == "cree"
    assert par_salarie[_A]["notes"] == ["Jour non posé : le 12/11/2026 (avant l'entrée du 13/11/2026)."]
    assert par_salarie[_B]["statut"] == "refuse"
    assert "après le dernier jour travaillé" in par_salarie[_B]["raison"]
    assert par_salarie[_C]["statut"] == "deja_pose"
    assert par_salarie[_C]["raison"].startswith("Rien n'est posé")
    assert par_salarie[_D] == {
        "employee_id": _D, "statut": "en_attente", "absence_id": "abs-d",
        "raison": "Validation impossible. La demande est restée en attente et n'a pas pu être annulée.",
        "avertissement": None, "notes": [],
    }
    assert corps["notes"] == []


def test_une_panne_pour_un_salarie_n_arrete_pas_les_autres(client_rh):
    def creer(demande, utilisateur):
        if demande.employee_id == _A:
            raise RuntimeError("panne")
        return {"id": "abs-b"}

    with patch("app.modules.absences.api.router._creer_une_demande", side_effect=creer):
        reponse = client_rh.post("/api/absences/requests/bulk", json={**_PONT, "employee_ids": [_A, _B]})

    corps = reponse.json()
    assert reponse.status_code == 200
    assert corps["resultats"][0] == {
        "employee_id": _A, "statut": "refuse", "absence_id": None,
        "raison": "La demande n'a pas été enregistrée.", "avertissement": None, "notes": [],
    }
    assert corps["resultats"][1]["statut"] == "cree"


def test_le_justificatif_joint_a_chaque_demande_est_dit(client_rh):
    with patch("app.modules.absences.api.router._creer_une_demande", return_value={"id": "x"}):
        reponse = client_rh.post(
            "/api/absences/requests/bulk",
            json={**_PONT, "employee_ids": [_A, _B], "attachment_url": "rh/pont.pdf", "filename": "pont.pdf"},
        )
    assert reponse.json()["notes"] == ["Le justificatif est joint à la demande de chaque salarié (2 demandes)."]


def test_reserve_a_la_rh(client_salarie):
    with patch("app.modules.absences.api.router._creer_une_demande") as creer:
        reponse = client_salarie.post("/api/absences/requests/bulk", json={**_PONT, "employee_ids": [_A]})
    assert reponse.status_code == 403
    creer.assert_not_called()


def test_sans_salarie_type_non_propose_ou_trop_de_salaries_rien_n_est_cree(client_rh):
    with patch("app.modules.absences.api.router._creer_une_demande") as creer:
        vide = client_rh.post("/api/absences/requests/bulk", json={**_PONT, "employee_ids": ["", "  "]})
        demi_hors_jours = client_rh.post(
            "/api/absences/requests/bulk",
            json={**_PONT, "employee_ids": [_A], "demi_journees": {"2026-11-20": "matin"}},
        )
        jtc = client_rh.post("/api/absences/requests/bulk", json={**_PONT, "type": "jtc", "employee_ids": [_A]})
        parental = client_rh.post(
            "/api/absences/requests/bulk",
            json={"type": "sans_solde", "event_subtype": "conge_parental_education",
                  "date_debut": "2026-11-12", "date_fin": "2026-12-31", "employee_ids": [_A]},
        )
        trop = client_rh.post(
            "/api/absences/requests/bulk",
            json={**_PONT, "employee_ids": [f"salarie-{n}" for n in range(201)]},
        )
    for reponse in (vide, demi_hors_jours, jtc, parental, trop):
        assert reponse.status_code == 422
    assert "plusieurs salariés est réservée" in jtc.text
    assert "Au plus 200 salariés à la fois (201 cochés)" in trop.text
    creer.assert_not_called()


# --------------------------------------------------------------------------
# Le vrai chemin de création : jours déjà posés, solde, pose inachevée
# --------------------------------------------------------------------------


def _ligne(employee_id: str, jours: list[str], statut: str = "pending") -> dict:
    return {
        "id": f"abs-{employee_id[-1]}", "employee_id": employee_id, "company_id": _SOCIETE,
        "type": "conge_paye", "selected_days": jours, "status": statut, "comment": None,
        "created_at": "2026-11-01T09:00:00", "demi_journees": None,
    }


@pytest.fixture
def creation_doublee():
    """Tout ce qui lit ou écrit la base autour de la création unitaire."""
    etat = {"existantes": {}, "disponible": 10.0, "validation": None, "statuts": {}, "annulations": []}
    creees: list = []

    def creer(demande, **_):
        creees.append(demande)
        ligne = _ligne(demande.employee_id, [j.isoformat() for j in demande.selected_days])
        etat["statuts"][ligne["id"]] = "pending"
        return ligne

    def changer_statut(rid, statut, **_):
        if statut == "validated" and etat["validation"] is not None:
            etat["validation"](rid)
        if statut == "cancelled":
            if etat.get("annulation_impossible"):
                raise RuntimeError("base indisponible")
            etat["annulations"].append(rid)
        etat["statuts"][rid] = statut
        return {**_ligne(_A, ["2026-11-12", "2026-11-13"]), "id": rid, "status": statut}

    with ExitStack() as pile:
        p = pile.enter_context
        p(patch("app.modules.absences.api.router._resolve_create_absence_employee_id", side_effect=lambda u, e: e))
        p(patch("app.modules.absences.application.commands.absence_repository.list_by_employee_id",
                side_effect=lambda eid: etat["existantes"].get(eid, [])))
        p(patch("app.modules.absences.application.commands.absence_repository.get_by_id",
                side_effect=lambda rid: {"id": rid, "status": etat["statuts"].get(rid)} if rid in etat["statuts"] else None))
        p(patch("app.modules.absences.application.commands.get_employee_hire_date", return_value="2020-01-01"))
        # Solde : la règle réelle (message), le solde disponible doublé.
        p(patch("app.modules.absences.application.queries._parse_hire_date", return_value=date(2020, 1, 1)))
        # Le même dépôt sert aux deux modules : celui des soldes est remplacé à part.
        p(patch("app.modules.absences.application.queries.absence_repository")).list_by_employee_id.return_value = []
        p(patch("app.modules.absences.application.queries._leave_context", return_value=(None, None, None, None)))
        p(patch("app.modules.absences.application.queries._cp_balance_extras", return_value={}))
        p(patch("app.modules.cet.application.queries.get_cet_cp_extra_committed_for_absences", return_value=0.0))
        p(patch("app.modules.absences.domain.rules.get_available_conge_paye_days",
                side_effect=lambda *a, **k: etat["disponible"]))
        p(patch("app.modules.absences.api.router.commands.create_absence_request", side_effect=creer))
        p(patch("app.modules.absences.application.commands.update_absence_request_status", side_effect=changer_statut))
        p(patch("app.modules.absences.api.router.absence_router.update_absence", side_effect=lambda rid, patch_: None))
        p(patch("app.modules.absences.api.router.note_bulletins_valides", return_value=None))
        p(patch("app.modules.absences.api.router._notify_rh_status_change"))
        p(patch("app.modules.absences.api.router._enrich_single_absence_row", side_effect=lambda r: dict(r)))
        yield etat, creees


def test_le_solde_de_conges_payes_depasse_est_dit_par_salarie(client_rh, creation_doublee):
    etat, _ = creation_doublee
    etat["disponible"] = 1.0
    reponse = client_rh.post("/api/absences/requests/bulk", json={**_PONT, "employee_ids": [_A]})
    resultat = reponse.json()["resultats"][0]
    assert resultat["statut"] == "cree"
    assert resultat["avertissement"] == (
        "Solde de congés payés insuffisant : 1 jour disponible pour 2 jours demandés ; "
        "le solde passe en négatif"
    )


def test_le_solde_de_conges_payes_depasse_est_dit_en_saisie_unitaire(client_rh, creation_doublee):
    etat, _ = creation_doublee
    etat["disponible"] = 0.0
    reponse = client_rh.post("/api/absences/requests", json={**_PONT, "employee_id": _A})
    assert reponse.status_code == 201, reponse.text
    assert reponse.json()["avertissement"].startswith(
        "Solde de congés payés insuffisant : 0 jour disponible pour 2 jours demandés"
    )


def test_un_jour_deja_pose_n_est_pas_pose_une_seconde_fois(client_rh, creation_doublee):
    etat, creees = creation_doublee
    etat["existantes"][_A] = [_ligne(_A, ["2026-11-12"], "validated")]
    etat["existantes"][_B] = [_ligne(_B, ["2026-11-12", "2026-11-13"], "pending")]

    reponse = client_rh.post("/api/absences/requests/bulk", json={**_PONT, "employee_ids": [_A, _B, _C]})

    corps = reponse.json()
    par_salarie = {r["employee_id"]: r for r in corps["resultats"]}
    # A : le 13 seul est posé, le 12 est dit.
    assert par_salarie[_A]["statut"] == "cree"
    assert par_salarie[_A]["notes"] == [
        "Jour non posé : le 12/11/2026 (déjà posé : congé payé, demande validée)."
    ]
    # B : la même pose relancée — rien de plus.
    assert par_salarie[_B]["statut"] == "deja_pose"
    assert par_salarie[_B]["raison"] == (
        "Rien n'est posé : du 12/11/2026 au 13/11/2026 (déjà posé : congé payé, demande en "
        "attente). Validez ou refusez d'abord la demande en attente."
    )
    assert par_salarie[_C]["statut"] == "cree"
    assert {d.employee_id: [j.isoformat() for j in d.selected_days] for d in creees} == {
        _A: ["2026-11-13"],
        _C: ["2026-11-12", "2026-11-13"],
    }


def test_une_validation_echouee_ne_laisse_pas_de_demande_orpheline(client_rh, creation_doublee):
    etat, _ = creation_doublee

    def calendrier_reserve(rid):
        raise CalendrierReserve(MESSAGE_CALENDRIER_RESERVE)

    etat["validation"] = calendrier_reserve
    reponse = client_rh.post("/api/absences/requests/bulk", json={**_PONT, "employee_ids": [_A]})

    resultat = reponse.json()["resultats"][0]
    assert resultat["statut"] == "refuse"
    assert resultat["raison"] == f"{MESSAGE_CALENDRIER_RESERVE} Rien n'est posé."
    assert etat["annulations"] == ["abs-1"]
    assert etat["statuts"]["abs-1"] == "cancelled"


def test_une_demande_qui_n_a_pas_pu_etre_annulee_est_dite_en_attente(client_rh, creation_doublee):
    etat, _ = creation_doublee
    etat["annulation_impossible"] = True

    def panne(rid):
        raise RuntimeError("panne de la base")

    etat["validation"] = panne
    reponse = client_rh.post("/api/absences/requests/bulk", json={**_PONT, "employee_ids": [_A]})

    corps = reponse.json()
    assert corps["en_attente"] == 1 and corps["crees"] == 0
    resultat = corps["resultats"][0]
    assert resultat["statut"] == "en_attente"
    assert resultat["absence_id"] == "abs-1"
    assert "restée en attente" in resultat["raison"]


def test_une_validation_ecrite_sans_planning_est_dite(client_rh, creation_doublee):
    """Le statut « validée » est écrit, la projection échoue, l'annulation
    aussi : la demande reste validée et l'écran le dit (rien n'est caché)."""
    etat, _ = creation_doublee
    etat["annulation_impossible"] = True

    def projection_en_panne(rid):
        etat["statuts"][rid] = "validated"
        raise RuntimeError("projection en panne")

    etat["validation"] = projection_en_panne
    reponse = client_rh.post("/api/absences/requests", json={**_PONT, "employee_id": _A})

    assert reponse.status_code == 500
    assert "Le congé est validé mais son planning n'a peut-être pas été mis à jour" in reponse.json()["detail"]
