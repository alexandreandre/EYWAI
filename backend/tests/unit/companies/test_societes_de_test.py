"""Sociétés de test en libre-service : création, suppression, visibilité, marque.

Un compte RH ou admin crée une société vierge marquée « de test », dont il est le
seul à avoir l'accès ; cinq au plus par compte. Il la supprime tant qu'elle n'a ni
salarié ni bulletin. La base refuse la marque sur une société dont une DSN est
partie (migration 20261203000000).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.modules.companies.application import societes_de_test as service
from app.modules.companies.domain import societes_de_test as regles
from app.modules.users.application.queries import get_my_companies
from app.modules.users.schemas.responses import CompanyAccess, User
from tests.unit.base_en_memoire import BaseEnMemoire

pytestmark = pytest.mark.unit

CREATEUR = "11111111-1111-4111-8111-111111111111"
AUTRE = "22222222-2222-4222-8222-222222222222"
ADMIN_PLATEFORME = "33333333-3333-4333-8333-333333333333"
SOCIETE_REELLE = "aaaaaaaa-0000-4000-8000-000000000001"
SOCIETE_SCRIPT = "bbbbbbbb-0000-4000-8000-000000000002"


def _compte(user_id: str, *acces: CompanyAccess, admin_plateforme: bool = False) -> User:
    return User(
        id=user_id,
        email=f"{user_id[:4]}@exemple.test",
        is_platform_admin=admin_plateforme,
        accessible_companies=list(acces),
        active_company_id=acces[0].company_id if acces else None,
    )


def _acces(company_id: str, role: str = "rh", **autres) -> CompanyAccess:
    return CompanyAccess(
        company_id=company_id, company_name="Société", role=role, is_primary=False, **autres
    )


def _base(*societes: dict) -> BaseEnMemoire:
    return BaseEnMemoire(
        {
            "companies": [
                {"id": SOCIETE_REELLE, "company_name": "Société réelle", "is_active": True,
                 "societe_de_test": False, "societe_de_test_creee_par": None},
                {"id": SOCIETE_SCRIPT, "company_name": "Société test vierge", "is_active": True,
                 "societe_de_test": True, "societe_de_test_creee_par": None},
                *societes,
            ],
            "user_company_accesses": [],
            "employees": [],
            "payslips": [],
            "audit_logs": [],
        }
    )


@pytest.fixture(autouse=True)
def _suppression_en_memoire(monkeypatch):
    """La fonction SQL `supprimer_societe_de_test` (rejouée sur un Postgres jetable) est
    jouée ici par un DELETE filtré sur la marque, sur la base en mémoire."""
    from app.modules.companies.infrastructure import societes_de_test_repository as depot

    monkeypatch.setattr(depot, "supprimer_societe_de_test", depot.retirer_la_societe_creee)
    monkeypatch.setattr(service, "_retirer_les_fichiers", lambda *_a: None)


def _societe_de_test(company_id: str, createur: str, nom: str = "Test — Essai") -> dict:
    return {"id": company_id, "company_name": nom, "is_active": True,
            "societe_de_test": True, "societe_de_test_creee_par": createur}


# ----- Règles -----


@pytest.mark.parametrize(
    ("saisi", "attendu"),
    [
        ("Plasturgie", "Test — Plasturgie"),
        ("  Cabinet   essai  ", "Test — Cabinet essai"),
        ("Test — Plasturgie", "Test — Plasturgie"),
        ("test - Plasturgie", "Test — Plasturgie"),
        ("TEST: Métallurgie", "Test — Métallurgie"),
    ],
)
def test_le_nom_est_precede_de_test_sans_doublon(saisi, attendu):
    assert regles.nom_de_societe_de_test(saisi) == attendu


@pytest.mark.parametrize("saisi", ["", "   ", "A", "Test — ", "x" * 81])
def test_un_nom_vide_trop_court_ou_trop_long_est_refuse(saisi):
    with pytest.raises(regles.NomInvalide):
        regles.nom_de_societe_de_test(saisi)


@pytest.mark.parametrize(
    ("acces", "admin_plateforme", "attendu"),
    [
        ([("rh", False)], False, True),
        ([("admin", False)], False, True),
        ([("collaborateur", False), ("rh", False)], False, True),
        ([("collaborateur", False)], False, False),
        ([("collaborateur_rh", False)], False, False),
        ([("custom", False)], False, False),
        ([("rh", True)], False, False),  # compte en consultation : il ne modifie rien
        ([("rh", False), ("collaborateur", True)], False, False),
        ([], False, False),
        ([], True, True),
    ],
)
def test_qui_peut_creer(acces, admin_plateforme, attendu):
    assert regles.peut_creer(admin_plateforme, acces) is attendu


@pytest.mark.parametrize(
    ("user_id", "admin_plateforme", "role", "createur", "attendu"),
    [
        (CREATEUR, False, "rh", CREATEUR, True),
        (AUTRE, False, "rh", CREATEUR, False),
        (AUTRE, False, "admin", CREATEUR, True),
        (AUTRE, False, "admin", None, True),
        (AUTRE, False, "rh", None, False),
        (CREATEUR, False, None, CREATEUR, False),  # plus d'accès à la société
        (ADMIN_PLATEFORME, True, None, CREATEUR, True),
    ],
)
def test_qui_peut_supprimer(user_id, admin_plateforme, role, createur, attendu):
    assert regles.peut_supprimer(user_id, admin_plateforme, role, createur) is attendu


def test_la_confirmation_est_le_nom_exact_aux_espaces_pres():
    assert regles.confirmation_valide(" Test —  Essai ", "Test — Essai")
    assert not regles.confirmation_valide("test — essai", "Test — Essai")
    assert not regles.confirmation_valide("Essai", "Test — Essai")
    assert not regles.confirmation_valide("", "")


# ----- Création -----


def test_un_rh_cree_une_societe_vierge_marquee_dont_il_a_seul_l_acces(monkeypatch):
    base = _base()
    base.brancher(monkeypatch)
    compte = _compte(CREATEUR, _acces(SOCIETE_REELLE, "rh"))

    resultat = service.creer("Plasturgie", compte)

    societe = base.ligne("companies", id=resultat["company_id"])
    assert societe["company_name"] == "Test — Plasturgie"
    assert societe["raison_sociale"] == "Test — Plasturgie"
    assert societe["societe_de_test"] is True
    assert societe["societe_de_test_creee_par"] == CREATEUR
    assert societe["is_active"] is True
    for colonne in ("group_id", "siret", "siren", "idcc"):
        assert societe.get(colonne) is None
    acces = base.lignes("user_company_accesses", company_id=resultat["company_id"])
    assert [(a["user_id"], a["role"], a["is_primary"], a["is_active"], a["lecture_seule"])
            for a in acces] == [(CREATEUR, "rh", False, True, False)]
    assert resultat["restantes"] == 4
    journal = base.ligne("audit_logs", action="company.societe_de_test.create")
    assert journal["company_id"] == resultat["company_id"]
    assert journal["user_id"] == CREATEUR


def test_un_collaborateur_ne_cree_rien(monkeypatch):
    base = _base()
    base.brancher(monkeypatch)
    compte = _compte(CREATEUR, _acces(SOCIETE_REELLE, "collaborateur"))

    with pytest.raises(regles.CreationNonPermise):
        service.creer("Plasturgie", compte)
    assert len(base.lignes("companies")) == 2
    assert base.lignes("user_company_accesses") == []


def test_cinq_societes_de_test_par_compte_au_plus(monkeypatch):
    miennes = [_societe_de_test(f"cccccccc-0000-4000-8000-00000000000{i}", CREATEUR) for i in range(5)]
    base = _base(*miennes)
    base.brancher(monkeypatch)
    compte = _compte(CREATEUR, _acces(SOCIETE_REELLE, "rh"))

    with pytest.raises(regles.LimiteAtteinte, match="déjà créé 5 sociétés de test"):
        service.creer("Une de trop", compte)
    assert len(base.lignes("companies")) == 7


def test_la_limite_ne_compte_que_les_societes_du_createur(monkeypatch):
    # Cinq d'un autre compte, et la société de test créée par nos scripts.
    autres = [_societe_de_test(f"dddddddd-0000-4000-8000-00000000000{i}", AUTRE) for i in range(5)]
    miennes = [_societe_de_test(f"cccccccc-0000-4000-8000-00000000000{i}", CREATEUR) for i in range(4)]
    base = _base(*autres, *miennes)
    base.brancher(monkeypatch)
    compte = _compte(CREATEUR, _acces(SOCIETE_REELLE, "admin"))

    resultat = service.creer("Cinquième", compte)
    assert resultat["restantes"] == 0


def test_sans_acces_du_createur_la_societe_est_retiree(monkeypatch):
    base = _base()
    base.brancher(monkeypatch)
    from app.modules.companies.infrastructure import (
        societes_de_test_repository as depot,
    )

    def refus(_ligne):
        raise RuntimeError("accès refusé")

    monkeypatch.setattr(depot, "inserer_acces", refus)
    with pytest.raises(RuntimeError):
        service.creer("Plasturgie", _compte(CREATEUR, _acces(SOCIETE_REELLE, "rh")))
    assert [s["id"] for s in base.lignes("companies")] == [SOCIETE_REELLE, SOCIETE_SCRIPT]


# ----- Visibilité -----


def test_un_autre_compte_ne_voit_pas_la_societe(monkeypatch):
    """Le sélecteur d'un compte ordinaire, ce sont ses accès : la société de test
    n'en a qu'un, celui de son créateur."""
    base = _base()
    base.brancher(monkeypatch)
    creee = service.creer("Plasturgie", _compte(CREATEUR, _acces(SOCIETE_REELLE, "rh")))

    assert {a["user_id"] for a in base.lignes("user_company_accesses")} == {CREATEUR}
    collegue = _compte(AUTRE, _acces(SOCIETE_REELLE, "admin"))
    assert creee["company_id"] not in {c.company_id for c in get_my_companies(collegue)}


def test_l_admin_plateforme_ne_voit_pas_les_societes_de_test_des_autres(monkeypatch):
    base = _base(
        _societe_de_test("cccccccc-0000-4000-8000-000000000001", CREATEUR, "Test — Cabinet"),
        _societe_de_test("cccccccc-0000-4000-8000-000000000002", ADMIN_PLATEFORME, "Test — Moi"),
        _societe_de_test("cccccccc-0000-4000-8000-000000000003", AUTRE, "Test — Ouverte"),
    )
    base.brancher(monkeypatch)
    admin = _compte(
        ADMIN_PLATEFORME,
        _acces("cccccccc-0000-4000-8000-000000000003", "rh"),
        admin_plateforme=True,
    )

    visibles = {c.company_name: c for c in get_my_companies(admin)}

    assert "Test — Cabinet" not in visibles
    assert {"Société réelle", "Société test vierge", "Test — Moi", "Test — Ouverte"} <= set(visibles)
    assert visibles["Société test vierge"].societe_de_test is True
    assert visibles["Société réelle"].societe_de_test is False
    assert visibles["Test — Moi"].societe_de_test_creee_par == ADMIN_PLATEFORME


# ----- Suppression -----


SOCIETE_A_SUPPRIMER = "eeeeeeee-0000-4000-8000-000000000001"


def _createur_de_la_societe(role: str = "rh") -> User:
    return _compte(CREATEUR, _acces(SOCIETE_A_SUPPRIMER, role), _acces(SOCIETE_REELLE, "rh"))


def test_le_createur_supprime_sa_societe_de_test_vide(monkeypatch):
    base = _base(_societe_de_test(SOCIETE_A_SUPPRIMER, CREATEUR))
    base.brancher(monkeypatch)

    resultat = service.supprimer(SOCIETE_A_SUPPRIMER, "Test — Essai", _createur_de_la_societe())

    assert resultat["supprimee"] is True
    assert base.lignes("companies", id=SOCIETE_A_SUPPRIMER) == []
    assert base.ligne("audit_logs", action="company.societe_de_test.delete")["user_id"] == CREATEUR


@pytest.mark.parametrize("table", ["employees", "payslips"])
def test_une_societe_avec_salarie_ou_bulletin_renvoie_vers_reinitialiser(monkeypatch, table):
    base = _base(_societe_de_test(SOCIETE_A_SUPPRIMER, CREATEUR))
    base.tables[table].append({"id": "x", "company_id": SOCIETE_A_SUPPRIMER})
    base.brancher(monkeypatch)

    with pytest.raises(regles.SocieteNonVide, match="Réinitialiser"):
        service.supprimer(SOCIETE_A_SUPPRIMER, "Test — Essai", _createur_de_la_societe())
    assert base.lignes("companies", id=SOCIETE_A_SUPPRIMER)


def test_une_vraie_societe_ne_se_supprime_pas_ici_meme_par_l_admin_plateforme(monkeypatch):
    base = _base()
    base.brancher(monkeypatch)
    admin = _compte(ADMIN_PLATEFORME, admin_plateforme=True)

    with pytest.raises(regles.PasUneSocieteDeTest):
        service.supprimer(SOCIETE_REELLE, "Société réelle", admin)
    assert base.lignes("companies", id=SOCIETE_REELLE)


def test_un_autre_rh_de_la_societe_ne_la_supprime_pas(monkeypatch):
    base = _base(_societe_de_test(SOCIETE_A_SUPPRIMER, CREATEUR))
    base.brancher(monkeypatch)
    collegue = _compte(AUTRE, _acces(SOCIETE_A_SUPPRIMER, "rh"))

    with pytest.raises(regles.SuppressionNonPermise):
        service.supprimer(SOCIETE_A_SUPPRIMER, "Test — Essai", collegue)
    assert base.lignes("companies", id=SOCIETE_A_SUPPRIMER)


def test_un_compte_sans_acces_ne_la_trouve_pas(monkeypatch):
    base = _base(_societe_de_test(SOCIETE_A_SUPPRIMER, CREATEUR))
    base.brancher(monkeypatch)

    with pytest.raises(regles.SocieteIntrouvable):
        service.supprimer(SOCIETE_A_SUPPRIMER, "Test — Essai", _compte(AUTRE, _acces(SOCIETE_REELLE)))


def test_le_nom_tape_doit_etre_exact(monkeypatch):
    base = _base(_societe_de_test(SOCIETE_A_SUPPRIMER, CREATEUR))
    base.brancher(monkeypatch)

    with pytest.raises(regles.ConfirmationIncorrecte, match="« Test — Essai »"):
        service.supprimer(SOCIETE_A_SUPPRIMER, "Essai", _createur_de_la_societe())
    assert base.lignes("companies", id=SOCIETE_A_SUPPRIMER)


def test_un_refus_de_la_base_dit_de_reinitialiser(monkeypatch):
    base = _base(_societe_de_test(SOCIETE_A_SUPPRIMER, CREATEUR))
    base.brancher(monkeypatch)
    from app.modules.companies.infrastructure import (
        societes_de_test_repository as depot,
    )

    def refus(_company_id):
        raise depot.RefusDeLaBase("MTS03", "salariés ou bulletins")

    monkeypatch.setattr(depot, "supprimer_societe_de_test", refus)
    with pytest.raises(regles.SocieteNonVide, match="Réinitialiser"):
        service.supprimer(SOCIETE_A_SUPPRIMER, "Test — Essai", _createur_de_la_societe())

    # Une coupure réseau n'est pas présentée comme des « données rattachées ».
    def coupure(_company_id):
        raise ConnectionError("réseau coupé")

    monkeypatch.setattr(depot, "supprimer_societe_de_test", coupure)
    with pytest.raises(ConnectionError):
        service.supprimer(SOCIETE_A_SUPPRIMER, "Test — Essai", _createur_de_la_societe())


def test_sans_la_migration_la_creation_dit_503(monkeypatch, client_de):
    from app.modules.companies.infrastructure import societes_de_test_repository as depot

    def colonne_absente(_user_id):
        raise RuntimeError("column companies.societe_de_test_creee_par does not exist")

    monkeypatch.setattr(depot, "compter_creees_par", colonne_absente)
    client = client_de(_compte(CREATEUR, _acces(SOCIETE_REELLE, "rh")))
    reponse = client.post("/api/company/societes-de-test", json={"nom": "Plasturgie"})
    assert reponse.status_code == 503
    assert reponse.json()["detail"] == regles.MESSAGE_INDISPONIBLE


# ----- Routes -----


@pytest.fixture
def client_de():
    from app.main import app

    def ouvrir(compte: User) -> TestClient:
        app.dependency_overrides[get_current_user] = lambda: compte
        return TestClient(app)

    yield ouvrir
    app.dependency_overrides.pop(get_current_user, None)


def test_route_de_creation(monkeypatch, client_de):
    base = _base()
    base.brancher(monkeypatch)
    client = client_de(_compte(CREATEUR, _acces(SOCIETE_REELLE, "rh")))

    reponse = client.post("/api/company/societes-de-test", json={"nom": "Plasturgie"})

    assert reponse.status_code == 201
    corps = reponse.json()
    assert corps["company_name"] == "Test — Plasturgie"
    assert corps["societe_de_test"] is True
    assert corps["restantes"] == 4


def test_route_de_creation_refusee_au_collaborateur(monkeypatch, client_de):
    _base().brancher(monkeypatch)
    client = client_de(_compte(CREATEUR, _acces(SOCIETE_REELLE, "collaborateur")))

    reponse = client.post("/api/company/societes-de-test", json={"nom": "Plasturgie"})
    assert reponse.status_code == 403


def test_route_de_creation_au_dela_de_cinq(monkeypatch, client_de):
    miennes = [_societe_de_test(f"cccccccc-0000-4000-8000-00000000000{i}", CREATEUR) for i in range(5)]
    _base(*miennes).brancher(monkeypatch)
    client = client_de(_compte(CREATEUR, _acces(SOCIETE_REELLE, "rh")))

    reponse = client.post("/api/company/societes-de-test", json={"nom": "Une de trop"})
    assert reponse.status_code == 409
    assert "Supprimez-en une" in reponse.json()["detail"]


def test_route_de_suppression(monkeypatch, client_de):
    base = _base(_societe_de_test(SOCIETE_A_SUPPRIMER, CREATEUR))
    base.brancher(monkeypatch)
    client = client_de(_createur_de_la_societe())

    reponse = client.delete(
        f"/api/company/societes-de-test/{SOCIETE_A_SUPPRIMER}",
        params={"confirmation": "Test — Essai"},
    )
    assert reponse.status_code == 200
    assert base.lignes("companies", id=SOCIETE_A_SUPPRIMER) == []


def test_route_de_suppression_d_une_societe_non_vide(monkeypatch, client_de):
    base = _base(_societe_de_test(SOCIETE_A_SUPPRIMER, CREATEUR))
    base.tables["employees"].append({"id": "x", "company_id": SOCIETE_A_SUPPRIMER})
    base.brancher(monkeypatch)
    client = client_de(_createur_de_la_societe())

    reponse = client.delete(
        f"/api/company/societes-de-test/{SOCIETE_A_SUPPRIMER}",
        params={"confirmation": "Test — Essai"},
    )
    assert reponse.status_code == 409
    assert "Réinitialiser" in reponse.json()["detail"]


def test_route_de_suppression_identifiant_invalide(client_de):
    client = client_de(_createur_de_la_societe())
    reponse = client.delete("/api/company/societes-de-test/pas-un-uuid", params={"confirmation": "x"})
    assert reponse.status_code == 422


def test_un_compte_en_consultation_ne_cree_rien(monkeypatch):
    """La garde commune des comptes en consultation laisse passer les lectures
    seulement : la création est refusée avant d'atteindre la route."""
    from app.core.consultation import permis_en_consultation

    assert not permis_en_consultation("POST", "/api/company/societes-de-test", {})
    assert not permis_en_consultation(
        "DELETE", f"/api/company/societes-de-test/{SOCIETE_A_SUPPRIMER}", {}
    )


# ----- Migration -----


MIGRATION = (
    Path(__file__).resolve().parents[4]
    / "supabase/migrations/20261203000000_societe_de_test.sql"
)


def _sql() -> str:
    return " ".join(re.sub(r"--[^\n]*", "", MIGRATION.read_text(encoding="utf-8")).split())


def test_la_migration_pose_les_gardes():
    """Rejouée deux fois sur un Postgres jetable (02/12) : idempotente ; marque par
    UPDATE refusée, SIRET réel partagé par une société de test, suppression complète."""
    sql = _sql()
    assert "alter table public.companies drop constraint if exists companies_siret_key" in sql
    assert "on public.companies (siret) where not societe_de_test" in sql
    assert "current_setting('martine.marquer_societes_de_test', true)" in sql
    assert "perform set_config('martine.marquer_societes_de_test', 'on', true)" in sql
    assert "t.status in ('sent', 'acknowledged', 'rejected')" in sql
    assert "create or replace function public.supprimer_societe_de_test(p_company_id uuid)" in sql
    assert "security definer" in sql
    assert "grant execute on function public.supprimer_societe_de_test(uuid) to service_role" in sql
    for identifiant in (
        "ff624b95-108a-4b2c-98af-9381f772f383",
        "30cbc5a2-76c5-4ebf-ab8c-a6ca244defcb",
        "497432a3-b74e-4709-bfb6-bcf41ab0d4bb",
    ):
        assert identifiant in sql
