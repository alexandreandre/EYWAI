"""Modifier un arrêt déjà posé sans l'annuler (retour d'Elsa du 09/12/2026).

L.C. (Cartol) : pour retirer la subrogation, l'arrêt a été annulé puis ressaisi ;
en le ressaisissant, l'accident du travail est devenu un arrêt maladie. Ici, la
nature, le type d'arrêt et la subrogation changent sur la même demande.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from app.modules.absences.application import modifier_arret as mod
from app.modules.absences.domain.date_accident import (
    avec_date_accident,
    date_accident_de,
)
from app.modules.absences.domain.modification_arret import (
    champs_a_ecrire,
    cible_modification_arret,
    phrase_bulletins_apres_modification,
    refus_modification_arret,
)

pytestmark = pytest.mark.unit

JOURS = [f"2026-10-{j:02d}" for j in range(14, 24)]


def _arret(**extra: Any) -> dict[str, Any]:
    return {
        "id": "a1",
        "employee_id": "e1",
        "company_id": "c1",
        "type": "arret_at",
        "arret_type": "accident_travail",
        "status": "validated",
        "subrogation_active": True,
        "selected_days": JOURS,
        "demi_journees": None,
        **extra,
    }


def _plan(demande: dict[str, Any], **choix: Any) -> tuple[str | None, dict[str, Any], list[str]]:
    cible = cible_modification_arret(demande, **choix)
    refus = refus_modification_arret(demande, cible)
    maj, notes = champs_a_ecrire(demande, cible) if refus is None else ({}, [])
    return refus, maj, notes


# --- Règles (module pur) ---------------------------------------------------


def test_retirer_la_subrogation_garde_la_nature():
    refus, maj, _ = _plan(_arret(), subrogation_active=False)
    assert refus is None
    assert maj == {"subrogation_active": False}


def test_un_arret_maladie_redevient_un_accident_du_travail():
    demande = _arret(type="arret_maladie", arret_type="maladie_simple", subrogation_active=False)
    refus, maj, _ = _plan(demande, type_="arret_at", arret_type="accident_travail")
    assert refus is None
    assert maj == {"type": "arret_at", "arret_type": "accident_travail"}


def test_rien_ne_change_si_les_valeurs_sont_les_memes():
    refus, maj, _ = _plan(_arret(), type_="arret_at", arret_type="accident_travail", subrogation_active=True)
    assert refus is None
    assert maj == {}


def test_un_type_qui_ne_va_pas_avec_la_nature_est_refuse():
    refus, _, _ = _plan(_arret(), type_="arret_maladie")
    assert refus is not None
    assert "ne correspond pas à la nature" in refus


@pytest.mark.parametrize("statut, morceau", [("pending", "en attente"), ("cancelled", "annulé")])
def test_seul_un_arret_valide_se_modifie(statut, morceau):
    refus, _, _ = _plan(_arret(status=statut), subrogation_active=False)
    assert refus is not None and morceau in refus


def test_un_conge_n_est_pas_un_arret():
    refus, _, _ = _plan(_arret(type="conge_paye", arret_type=None), subrogation_active=False)
    assert refus == "Seul un arrêt de travail se modifie ici."


def test_une_nature_hors_arret_est_refusee():
    refus, _, _ = _plan(_arret(), type_="conge_paye")
    assert refus is not None and "nature d'arrêt" in refus


def test_passer_au_mi_temps_therapeutique_demande_de_ressaisir():
    refus, _, _ = _plan(_arret(), arret_type="mi_temps_therapeutique")
    assert refus is not None and "jour par jour" in refus


def test_un_mi_temps_therapeutique_change_sa_subrogation():
    demande = _arret(type="arret_maladie", arret_type="mi_temps_therapeutique")
    refus, maj, _ = _plan(demande, subrogation_active=False)
    assert refus is None and maj == {"subrogation_active": False}


def test_la_date_d_accident_est_retiree_quand_la_nature_change():
    demande = _arret(demi_journees=avec_date_accident(None, date(2026, 10, 14)))
    refus, maj, notes = _plan(demande, type_="arret_maladie", arret_type="maladie_simple")
    assert refus is None
    assert date_accident_de({"demi_journees": maj["demi_journees"]}) is None
    assert notes == ["La date de l'accident est retirée : elle ne vaut pas pour cette nature."]


def test_vers_une_maladie_professionnelle_la_date_est_a_redire():
    demande = _arret(demi_journees=avec_date_accident(None, date(2026, 10, 14)))
    _, maj, notes = _plan(demande, type_="arret_maladie_pro", arret_type="maladie_professionnelle")
    assert "demi_journees" in maj
    assert "première constatation" in notes[0]


def test_la_date_d_accident_reste_si_seule_la_subrogation_change():
    demande = _arret(demi_journees=avec_date_accident(None, date(2026, 10, 14)))
    _, maj, notes = _plan(demande, subrogation_active=False)
    assert maj == {"subrogation_active": False} and notes == []


def test_phrases_des_bulletins():
    assert phrase_bulletins_apres_modification([(2026, 10)], []) == ["Recalculez le bulletin de 10/2026."]
    assert phrase_bulletins_apres_modification([(2026, 9), (2026, 10)], [(2026, 9)]) == [
        "Recalculez le bulletin de 10/2026.",
        (
            "Le bulletin de 09/2026 est déjà validé : il ne change pas ; à régulariser au besoin "
            "sur un prochain bulletin."
        ),
    ]
    assert phrase_bulletins_apres_modification([(2026, 10), (2026, 11)], []) == [
        "Recalculez les bulletins de 10/2026 et 11/2026."
    ]


# --- Commande : la demande et le planning ensemble ---------------------------


class _Depot:
    def __init__(self, ligne: dict[str, Any]) -> None:
        self.ligne = dict(ligne)
        self.ecritures: list[dict[str, Any]] = []
        self.voisins: list[dict[str, Any]] = []

    def get_by_id(self, request_id: str) -> dict[str, Any] | None:
        return dict(self.ligne) if request_id == self.ligne["id"] else None

    def update(self, request_id: str, champs: dict[str, Any]) -> dict[str, Any]:
        self.ecritures.append(dict(champs))
        self.ligne.update(champs)
        return dict(self.ligne)

    def list_by_employee_id(self, employee_id: str) -> list[dict[str, Any]]:
        return [dict(self.ligne), *self.voisins]


class _Planning:
    def __init__(self, echecs: int = 0) -> None:
        self.appels: list[dict[str, Any]] = []
        self.echecs = echecs

    def rafraichir_meta_arret(self, employee_id, days, **kw):
        self.appels.append({"employee_id": employee_id, "days": days, **kw})
        if self.echecs:
            self.echecs -= 1
            raise RuntimeError("planning réservé")

    def update_calendar_from_days(self, *a, **k):
        raise AssertionError("une modification ne convertit aucun jour")


@pytest.fixture
def monte(monkeypatch):
    def _monter(ligne: dict[str, Any], echecs: int = 0):
        depot, planning = _Depot(ligne), _Planning(echecs)
        historique_demande: list[dict[str, Any]] = []
        monkeypatch.setattr(mod, "absence_repository", depot)
        monkeypatch.setattr(mod, "calendar_update_provider", planning)
        monkeypatch.setattr(mod, "attendre_calendriers_libres", lambda *a, **k: None)
        monkeypatch.setattr(mod, "relancer_si_calendrier_reserve", lambda f: f())
        monkeypatch.setattr(mod, "resolve_nombre_enfants_employee", lambda e: 2)

        def _historique(employee_id, year, *, exclude_request_id=None):
            historique_demande.append({"year": year, "exclude": exclude_request_id})
            return [{"debut": "2026-03-02"}]

        monkeypatch.setattr(mod, "build_historique_arrets_annee", _historique)
        monkeypatch.setattr(mod, "_phrases_bulletins", lambda demande, jours: ["Recalculez le bulletin de 10/2026."])
        # Règle de la société pour une subrogation vide : « oui » en accident du travail.
        monkeypatch.setattr(
            mod,
            "subrogations_effectives",
            lambda ds: {
                str(d["id"]): (
                    d["subrogation_active"]
                    if isinstance(d.get("subrogation_active"), bool)
                    else d.get("arret_type") == "accident_travail"
                )
                for d in ds
            },
        )
        return depot, planning, historique_demande

    return _monter


def test_la_demande_et_le_planning_prennent_la_nouvelle_valeur(monte):
    depot, planning, historique = monte(
        _arret(type="arret_maladie", arret_type="maladie_simple", subrogation_active=False)
    )
    out = mod.modifier_arret("a1", "c1", type_="arret_at", arret_type="accident_travail")
    assert depot.ecritures == [{"type": "arret_at", "arret_type": "accident_travail"}]
    (appel,) = planning.appels
    assert appel["arret_type"] == "accident_travail"
    assert appel["subrogation_active"] is False
    assert appel["days"] == [date(2026, 10, j) for j in range(14, 24)]
    assert appel["nombre_enfants"] == 2
    assert appel["historique_arrets_annee"] == [{"debut": "2026-03-02"}]
    assert historique == [{"year": 2026, "exclude": "a1"}]
    assert out["type"] == "arret_at"
    assert out["notes"] == [
        "Le motif du signalement DSN suit la nature : vérifiez « Signalements DSN ».",
        "Recalculez le bulletin de 10/2026.",
    ]


def test_sans_changement_rien_n_est_ecrit(monte):
    depot, planning, _ = monte(_arret())
    out = mod.modifier_arret("a1", "c1", subrogation_active=True)
    assert depot.ecritures == [] and planning.appels == []
    assert out["notes"] == ["Rien n'a changé."]


def test_un_planning_qui_echoue_rend_la_demande_d_avant(monte):
    depot, planning, _ = monte(_arret(), echecs=1)
    with pytest.raises(RuntimeError, match="n'a pas été modifié"):
        mod.modifier_arret("a1", "c1", subrogation_active=False)
    assert depot.ligne["subrogation_active"] is True
    assert [a["subrogation_active"] for a in planning.appels] == [False, True]


def test_l_arret_d_une_autre_societe_est_introuvable(monte):
    monte(_arret(company_id="autre"))
    with pytest.raises(LookupError):
        mod.modifier_arret("a1", "c1", subrogation_active=False)


def test_un_refus_ne_touche_a_rien(monte):
    depot, planning, _ = monte(_arret())
    with pytest.raises(ValueError, match="ne correspond pas"):
        mod.modifier_arret("a1", "c1", type_="arret_maladie")
    assert depot.ecritures == [] and planning.appels == []


# --- Création : la subrogation choisie est gardée ------------------------------


@pytest.mark.parametrize("choix", [False, True])
def test_la_subrogation_donnee_a_la_creation_est_gardee(choix):
    """Le 09/12, un arrêt posé « sans subrogation » par un script, puis validé sans
    la redire, avait pris le réglage de la société : la validation ne la recalcule
    que si elle est vide. La création l'écrit désormais."""
    from unittest.mock import patch

    from app.modules.absences.application import commands
    from app.modules.absences.schemas.requests import AbsenceRequestCreate

    demande = AbsenceRequestCreate(
        employee_id="e1", type="arret_at", arret_type="accident_travail",
        date_debut=date(2026, 10, 14), date_fin=date(2026, 10, 23), subrogation_active=choix,
    )
    with patch.object(commands, "get_employee_company_id", return_value="c1"), \
            patch.object(commands, "absence_repository") as repo:
        repo.list_by_employee_id.return_value = []
        repo.create.side_effect = lambda d: d
        ecrit = commands.create_absence_request(demande)
    assert ecrit["subrogation_active"] is choix


def test_sans_choix_la_validation_decide_toujours():
    from unittest.mock import patch

    from app.modules.absences.application import commands
    from app.modules.absences.schemas.requests import AbsenceRequestCreate

    demande = AbsenceRequestCreate(
        employee_id="e1", type="arret_maladie", arret_type="maladie_simple",
        date_debut=date(2026, 10, 14), date_fin=date(2026, 10, 15),
    )
    with patch.object(commands, "get_employee_company_id", return_value="c1"), \
            patch.object(commands, "absence_repository") as repo:
        repo.list_by_employee_id.return_value = []
        repo.create.side_effect = lambda d: d
        ecrit = commands.create_absence_request(demande)
    assert "subrogation_active" not in ecrit


# --- Route : PATCH /api/absences/requests/{id}/arret ----------------------------

_SOCIETE = "aaaaaaaa-1111-1111-1111-111111111111"


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.core.security import get_current_user
    from app.main import app
    from app.modules.users.schemas.responses import CompanyAccess, User

    def _rh() -> User:
        return User(
            id="dddddddd-4444-4444-4444-444444444444", email="rh@societe-a.fr",
            first_name="Rita", last_name="Aitch", is_platform_admin=False, is_group_admin=False,
            accessible_companies=[CompanyAccess(company_id=_SOCIETE, company_name="Société A", role="rh", is_primary=True)],
            active_company_id=_SOCIETE,
        )

    app.dependency_overrides[get_current_user] = _rh
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def _ligne(**extra: Any) -> dict[str, Any]:
    return {**_arret(company_id=_SOCIETE), "comment": None, "created_at": "2026-12-09T08:07:15+00:00", **extra}


def test_la_route_rend_l_arret_et_ses_notes(client):
    from unittest.mock import patch

    apres = {**_ligne(subrogation_active=False), "notes": ["Recalculez le bulletin de 10/2026."]}
    with patch("app.modules.absences.api.router.absence_router.get_absence_by_id", return_value=_ligne()), \
            patch("app.modules.absences.application.modifier_arret.modifier_arret", return_value=apres) as m, \
            patch("app.modules.absences.api.router.log_audit_event") as audit:
        r = client.patch("/api/absences/requests/a1/arret", json={"subrogation_active": False})
    assert r.status_code == 200, r.text
    assert r.json()["subrogation_active"] is False
    assert r.json()["notes"] == ["Recalculez le bulletin de 10/2026."]
    m.assert_called_once_with("a1", _SOCIETE, type_=None, arret_type=None, subrogation_active=False)
    details = audit.call_args.kwargs["details"]
    assert details["avant"]["subrogation_active"] is True and details["apres"]["subrogation_active"] is False


def test_la_route_rend_le_refus_en_400(client):
    from unittest.mock import patch

    with patch("app.modules.absences.api.router.absence_router.get_absence_by_id", return_value=_ligne()), \
            patch("app.modules.absences.application.modifier_arret.modifier_arret",
                  side_effect=ValueError("Seul un arrêt de travail se modifie ici.")):
        r = client.patch("/api/absences/requests/a1/arret", json={"type": "arret_at"})
    assert r.status_code == 400
    assert r.json()["detail"] == "Seul un arrêt de travail se modifie ici."



# --- Relecture du 09/12 -----------------------------------------------------------


def test_une_subrogation_vide_suit_la_regle_de_la_societe(monte):
    """Arrêt importé (subrogation vide) : la nature change, le planning reçoit la
    règle de la société pour la nouvelle nature, pas « oui » d'office."""
    depot, planning, _ = monte(_arret(type="arret_maladie", arret_type="maladie_simple", subrogation_active=None))
    mod.modifier_arret("a1", "c1", type_="arret_maladie", arret_type="ald")
    assert depot.ecritures == [{"arret_type": "ald"}]
    assert planning.appels[0]["subrogation_active"] is False


def test_le_retablissement_remet_la_regle_de_la_societe(monte):
    depot, planning, _ = monte(_arret(subrogation_active=None), echecs=1)
    with pytest.raises(RuntimeError):
        mod.modifier_arret("a1", "c1", subrogation_active=False)
    assert depot.ligne["subrogation_active"] is None
    assert [a["subrogation_active"] for a in planning.appels] == [False, True]


def test_le_conge_supplementaire_de_naissance_n_a_pas_de_subrogation():
    demande = _arret(type="arret_paternite", arret_type="paternite", subrogation_active=True)
    refus, maj, _ = _plan(demande, arret_type="conge_supplementaire_naissance")
    assert refus is None
    assert maj == {"arret_type": "conge_supplementaire_naissance", "subrogation_active": False}


def test_une_prolongation_voisine_est_nommee(monte):
    from app.modules.absences.domain.modification_arret import notes_si_la_nature_change

    demande = _arret(type="arret_maladie", arret_type="maladie_simple")
    voisin = {**_arret(id="a2", type="arret_maladie", arret_type="maladie_simple"),
              "selected_days": [f"2026-10-{j}" for j in range(25, 31)]}
    loin = {**_arret(id="a3", type="arret_maladie", arret_type="maladie_simple"),
            "selected_days": ["2026-11-20"]}
    notes = notes_si_la_nature_change(demande, {"type": "arret_at", "arret_type": "accident_travail"}, [voisin, loin])
    assert notes == [
        (
            "L'arrêt voisin du 25/10/2026 au 30/10/2026 reste « Arrêt maladie » : s'il prolonge celui-ci, "
            "modifiez-le aussi."
        ),
        "Le motif du signalement DSN suit la nature : vérifiez « Signalements DSN ».",
    ]


def test_seule_la_subrogation_ne_dit_rien_du_signalement():
    from app.modules.absences.domain.modification_arret import notes_si_la_nature_change

    assert notes_si_la_nature_change(_arret(), {"subrogation_active": False}, []) == []


def test_le_rafraichissement_ne_convertit_aucun_jour(monkeypatch):
    """Un jour remis en travail au calendrier (reprise anticipée) le reste ; les
    jours en arrêt et les repos de la période reçoivent la nouvelle valeur ; un
    mois sans planning n'est pas créé."""
    import copy
    from unittest.mock import MagicMock

    from app.modules.absences.infrastructure import providers

    octobre = [
        {"jour": 14, "type": "arret_maladie", "heures_prevues": 0, "arret_type": "maladie_simple", "subrogation_active": True},
        {"jour": 15, "type": "travail", "heures_prevues": 7},
        {"jour": 17, "type": "repos", "heures_prevues": 0},
        {"jour": 20, "type": "travail", "heures_prevues": 7},
    ]
    ecrit: dict[tuple, list] = {}

    def table(nom):
        t = MagicMock()

        def match(m):
            lecture = MagicMock()
            lecture.data = (
                {"planned_calendar": {"calendrier_prevu": copy.deepcopy(octobre)}} if m.get("month") == 10 else None
            )
            r = MagicMock()
            r.maybe_single.return_value.execute.return_value = lecture
            return r

        t.select.return_value.match.side_effect = match

        def update(valeurs):
            u = MagicMock()
            u.match.side_effect = lambda m: ecrit.setdefault((m["year"], m["month"]), valeurs["planned_calendar"]["calendrier_prevu"]) and MagicMock()
            return u

        t.update.side_effect = update
        return t

    monkeypatch.setattr(providers, "supabase", MagicMock(table=table))
    providers.CalendarUpdateProvider().rafraichir_meta_arret(
        "e1", [date(2026, 10, 14), date(2026, 10, 15), date(2026, 10, 17), date(2026, 11, 2)],
        arret_type="accident_travail", subrogation_active=False,
    )
    assert list(ecrit) == [(2026, 10)]
    jours = {e["jour"]: e for e in ecrit[(2026, 10)]}
    assert jours[14]["arret_type"] == "accident_travail" and jours[14]["subrogation_active"] is False
    assert jours[14]["date_fin_arret_reel"] == "2026-11-02"
    assert jours[15] == {"jour": 15, "type": "travail", "heures_prevues": 7}
    assert jours[17]["type"] == "repos" and jours[17]["subrogation_active"] is False
    assert jours[20] == {"jour": 20, "type": "travail", "heures_prevues": 7}
