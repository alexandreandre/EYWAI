"""« Réinitialiser cette société de test » (02/12/2026 au soir).

Une société de test pleine (salariés, bulletins validés et brouillons, DSN de
test, avances, prêts, dépôts DSN, fichiers, cumuls sur le disque) redevient
vierge ; le nom, la marque et les accès des autres comptes restent. Une vraie
société est refusée. Base en mémoire, comptes et stockage simulés : aucun nom
réel.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.modules.dsn_import.application import annulation_depot, reinitialisation
from app.modules.dsn_import.application.perimetre import PerimetreImport, perimetre_de_l_utilisateur
from app.modules.dsn_import.application.reinitialisation import (
    ReinitialisationInterrompue,
    ReinitialisationRefusee,
)
from app.modules.dsn_import.infrastructure.tables_de_la_societe import TABLES_DE_LA_SOCIETE
from app.modules.users.schemas.responses import CompanyAccess, User
from tests.unit.base_en_memoire import BaseEnMemoire

RH = "aaaaaaaa-0000-0000-0000-00000000000a"
EXPERT = "aaaaaaaa-0000-0000-0000-00000000000b"
U1 = "bbbbbbbb-0000-0000-0000-000000000001"  # compte de l'import, seulement ici
U2 = "bbbbbbbb-0000-0000-0000-000000000002"  # compte de l'import, aussi dans une autre société
U3 = "bbbbbbbb-0000-0000-0000-000000000003"  # salarié activé à sa vraie adresse
U9 = "bbbbbbbb-0000-0000-0000-000000000009"
E1, E2, E3, E9 = (f"e0000000-0000-0000-0000-00000000000{i}" for i in (1, 2, 3, 9))
TEST = "c0000000-0000-0000-0000-0000000000a1"  # la société de test
VRAIE = "c0000000-0000-0000-0000-0000000000b1"  # une vraie société
AUTRE = "c0000000-0000-0000-0000-0000000000c1"
NOM = "Société test fictive"


def _compte(*, lecture_seule: bool = False, societe: str = TEST) -> User:
    return User(
        id=RH,
        email="rh@cabinet-fictif.fr",
        is_platform_admin=False,
        accessible_companies=[
            CompanyAccess(company_id=societe, company_name=NOM, role="rh", is_primary=True,
                          lecture_seule=lecture_seule)
        ],
        active_company_id=societe,
    )


def _perimetre(societe: str = TEST) -> PerimetreImport:
    perimetre = perimetre_de_l_utilisateur(_compte(societe=societe))
    assert perimetre is not None
    return perimetre


class Comptes:
    """Les comptes de connexion et le stockage, simulés."""

    def __init__(self) -> None:
        self.emails: dict[str, str] = {}
        self.fichiers: dict[str, set[str]] = {}
        self.pannes_de_suppression = 0

    def email(self, user_id: str):
        return self.emails.get(user_id)

    def supprimer(self, user_id: str) -> None:
        if self.pannes_de_suppression:
            self.pannes_de_suppression -= 1
            raise RuntimeError("service des comptes indisponible")
        self.emails.pop(user_id, None)

    def lister(self, bucket: str, prefixe: str) -> list[str]:
        return sorted(c for c in self.fichiers.get(bucket, set()) if c.startswith(prefixe + "/"))

    def retirer(self, bucket: str, chemins: list[str]) -> int:
        self.fichiers.get(bucket, set()).difference_update(chemins)
        return len(chemins)


@pytest.fixture
def comptes(monkeypatch) -> Comptes:
    from app.modules.dsn_import.infrastructure import repository

    faux = Comptes()
    faux.emails.update({
        RH: "rh@cabinet-fictif.fr",
        EXPERT: "expert@cabinet-fictif.fr",
        U1: "import.1@dsn-import.eywai.fr",
        U2: "import.2@dsn-import.eywai.fr",
        U3: "salarie.trois@exemple-fictif.fr",
        U9: "salarie.neuf@exemple-fictif.fr",
    })
    faux.fichiers = {
        "payslips": {f"{TEST}/{E1}/bulletins/b1.pdf", f"{TEST}/{E2}/bulletins/b2.pdf",
                     f"{VRAIE}/{E9}/bulletins/b9.pdf"},
        "creation_compte": {f"{TEST}/{U1}/creation_compte.pdf"},
        "exports": {f"exports/{TEST}/recap.xlsx", f"exports/{VRAIE}/recap.xlsx"},
        "generated_documents": {f"{TEST}/{E1}/attestation.pdf"},
        "advance_payments": {f"{E1}/preuve.png"},
    }
    monkeypatch.setattr(repository, "email_du_compte", faux.email)
    monkeypatch.setattr(repository, "supprimer_le_compte_de_connexion", faux.supprimer)
    monkeypatch.setattr(repository, "fichiers_du_dossier", faux.lister)
    monkeypatch.setattr(repository, "retirer_les_fichiers", faux.retirer)
    return faux


@pytest.fixture
def disque(tmp_path, monkeypatch):
    from app.modules.dsn_import.application import cumuls

    monkeypatch.setattr(cumuls, "payroll_engine_employee_folder", lambda nom: tmp_path / nom)
    for dossier in ("FICTIF_Un", "FICTIF_Deux", "FICTIF_Neuf"):
        (tmp_path / dossier / "cumuls").mkdir(parents=True)
        (tmp_path / dossier / "cumuls" / "01.json").write_text("{}")
    return tmp_path


def _societe(cid: str, nom: str, *, de_test: bool) -> dict:
    return {
        "id": cid, "company_name": nom, "raison_sociale": "ACME FICTIVE", "siret": "12345678900011",
        "siren": "123456789", "idcc": "0292", "effectif": 12, "taux_at_mp": 1.5,
        "adresse_ville": "Ville fictive", "dsn_sync_mode": "transition", "is_active": True,
        "settings": {"dsn_import": {"organismes": ["X"]}, "effectif_seuils": {"2026": 12}},
        "logo_url": "https://stockage.fictif/logo.png", "logo_scale": 1.0, "group_id": None,
        "societe_de_test": de_test, "societe_de_test_creee_par": RH if de_test else None,
        "updated_at": "2026-12-02T20:00:00+00:00",
    }


@pytest.fixture
def base(monkeypatch, comptes, disque) -> BaseEnMemoire:
    """Une société de test pleine, une vraie société, et une autre société."""
    memoire = BaseEnMemoire(
        {
            "companies": [
                _societe(TEST, NOM, de_test=True),
                _societe(VRAIE, "Vraie société SARL", de_test=False),
                {"id": AUTRE, "company_name": "Autre société", "societe_de_test": False},
            ],
            "employees": [
                {"id": E1, "user_id": U1, "company_id": TEST, "first_name": "Anne", "last_name": "FICTIF",
                 "employee_folder_name": "FICTIF_Un"},
                {"id": E2, "user_id": U2, "company_id": TEST, "first_name": "Paul", "last_name": "FICTIF",
                 "employee_folder_name": "FICTIF_Deux"},
                {"id": E3, "user_id": U3, "company_id": TEST, "first_name": "Lea", "last_name": "EXEMPLE",
                 "employee_folder_name": None},
                {"id": E9, "user_id": U9, "company_id": VRAIE, "first_name": "Marc", "last_name": "AUTRE",
                 "employee_folder_name": "FICTIF_Neuf"},
            ],
            "profiles": [
                {"id": RH, "company_id": TEST}, {"id": EXPERT, "company_id": TEST},
                {"id": U1, "company_id": TEST}, {"id": U2, "company_id": TEST},
                {"id": U3, "company_id": TEST}, {"id": U9, "company_id": VRAIE},
            ],
            "user_company_accesses": [
                {"id": "acc-rh", "user_id": RH, "company_id": TEST, "role": "rh"},
                {"id": "acc-expert", "user_id": EXPERT, "company_id": TEST, "role": "rh"},
                {"id": "acc-u1", "user_id": U1, "company_id": TEST, "role": "collaborateur"},
                {"id": "acc-u2", "user_id": U2, "company_id": TEST, "role": "collaborateur"},
                {"id": "acc-u2-autre", "user_id": U2, "company_id": AUTRE, "role": "collaborateur"},
                {"id": "acc-u3", "user_id": U3, "company_id": TEST, "role": "collaborateur"},
                {"id": "acc-u9", "user_id": U9, "company_id": VRAIE, "role": "collaborateur"},
            ],
            "user_permissions": [
                {"id": "perm-expert", "user_id": EXPERT, "company_id": TEST},
                {"id": "perm-u1", "user_id": U1, "company_id": TEST},
                {"id": "perm-u3", "user_id": U3, "company_id": TEST},
            ],
            "teams": [{"id": "equipe-droits", "company_id": TEST}, {"id": "equipe-vide", "company_id": TEST}],
            "user_permission_team_scopes": [
                {"id": "portee", "company_id": TEST, "team_id": "equipe-droits", "user_permission_id": "perm-expert"},
            ],
            "payslips": [
                {"id": "b1", "company_id": TEST, "employee_id": E1, "status": "valide"},
                {"id": "b2", "company_id": TEST, "employee_id": E2, "status": "valide"},
                {"id": "b3", "company_id": TEST, "employee_id": E3, "status": "valide"},
                {"id": "b4", "company_id": TEST, "employee_id": E1, "status": "brouillon"},
                {"id": "b9", "company_id": VRAIE, "employee_id": E9, "status": "valide"},
            ],
            "dsn_transmissions": [{"id": "dsn-1", "company_id": TEST, "period": "2026-10"}],
            "monthly_inputs": [{"id": f"saisie-{i}", "company_id": TEST} for i in range(2)],
            "absence_requests": [{"id": "absence-1", "company_id": TEST, "employee_id": E2}],
            "salary_advances": [{"id": "avance-1", "company_id": TEST, "employee_id": E1}],
            "salary_advance_payments": [
                {"id": "versement-1", "company_id": TEST, "proof_file_path": f"{E1}/preuve.png"},
            ],
            "employee_loans": [{"id": "pret-1", "company_id": TEST, "employee_id": E2}],
            "salary_seizures": [{"id": "saisie-sal-1", "company_id": TEST, "employee_id": E2}],
            "company_payroll_takeover": [{"id": "bascule-1", "company_id": TEST, "mois": "2026-09"}],
            "company_dsn_payroll_totals": [
                {"company_id": TEST, "period": "2026-09"}, {"company_id": TEST, "period": "2026-10"},
            ],
            "company_collective_agreements": [{"id": "cc-1", "company_id": TEST}],
            "generated_documents": [
                {"id": "doc-1", "company_id": TEST, "file_url": f"{TEST}/{E1}/attestation.pdf"},
            ],
            "audit_logs": [{"id": "log-1", "company_id": TEST}],
            "support_tickets": [{"id": "ticket-1", "company_id": TEST}],
            "dsn_import_batches": [
                {"id": "lot-test", "status": "committed", "created_at": "2026-12-01T08:00:00+00:00",
                 "summary": {"target_company_id": TEST,
                             "commit_report": {"target_company_id": TEST, "companies": {"s1": TEST}}}},
                {"id": "lot-apercu", "status": "previewed", "created_at": "2026-12-01T09:00:00+00:00",
                 "summary": {"sirets_resolus": {"s1": TEST}}},
                {"id": "lot-partage", "status": "committed", "created_at": "2026-12-01T10:00:00+00:00",
                 "updated_at": "2026-12-01T10:00:00+00:00",
                 "summary": {"commit_report": {"companies": {"s1": TEST, "s2": AUTRE}}}},
                {"id": "lot-vraie", "status": "committed", "created_at": "2026-12-01T11:00:00+00:00",
                 "summary": {"target_company_id": VRAIE, "commit_report": {"companies": {"s9": VRAIE}}}},
            ],
            "dsn_import_items": [
                {"id": "item-1", "batch_id": "lot-test", "item_type": "employee", "target_id": E1},
                {"id": "item-2", "batch_id": "lot-apercu", "item_type": "employee"},
                {"id": "item-9", "batch_id": "lot-vraie", "item_type": "employee", "target_id": E9},
            ],
            "payslip_generation_locks": [],
        }
    )
    for module in list(sys.modules.values()):
        if module is not None and getattr(module, "get_supabase_admin_client", None) is not None:
            if getattr(module, "__name__", "").startswith("app."):
                monkeypatch.setattr(module, "get_supabase_admin_client", lambda: memoire, raising=False)
    memoire.brancher(monkeypatch)
    return memoire


def _etat(base: BaseEnMemoire) -> dict:
    return {nom: [dict(l) for l in lignes] for nom, lignes in base.tables.items() if lignes}


# --- La réinitialisation qui réussit ------------------------------------------------


def test_reinitialiser_une_societe_de_test_pleine_la_rend_vierge_et_garde_les_acces(base, comptes, disque):
    apercu = reinitialisation.apercu(TEST, perimetre=_perimetre())
    assert apercu["possible"] is True and apercu["refus"] is None and apercu["nom"] == NOM
    assert apercu["salaries"] == 3
    assert (apercu["bulletins"], apercu["bulletins_valides"], apercu["bulletins_brouillons"]) == (4, 3, 1)
    assert (apercu["dsn"], apercu["avances"], apercu["prets"], apercu["saisies_sur_salaire"]) == (1, 1, 1, 1)
    assert apercu["saisies"] == 2 and apercu["absences"] == 1 and apercu["bascule"] is True
    assert apercu["lots"] == 2 and apercu["lots_gardes"] == 1
    assert apercu["comptes"] == 1 and apercu["comptes_gardes_ailleurs"] == 1
    assert apercu["acces_gardes"] == 2  # RH et expert-comptable
    assert apercu["acces_retires"] == 1  # le salarié activé à sa vraie adresse : son accès ici part
    assert apercu["equipes_gardees"] == 1
    assert apercu["fichiers"] == 6 and apercu["cumuls"] == 2
    assert "4 bulletins de paie (3 validés et 1 en brouillon)." in apercu["retire"]
    assert "1 DSN de test préparée dans Martine." in apercu["retire"]
    assert "2 saisies du mois, 1 absence, 1 avance ou acompte, 1 prêt et 1 saisie sur salaire." in apercu["retire"]
    assert "La reprise de la paie." in apercu["retire"]
    assert (
        "L'accès à cette société de 1 salarié dont le compte est à sa vraie adresse (le compte reste)."
        in apercu["retire"]
    )
    assert apercu["garde"][0] == f"Le nom « {NOM} », le logo et la marque « société de test »."
    assert apercu["nom_rendu"] == NOM  # aucun dépôt n'a photographié la société : le nom reste
    assert "_" not in " ".join(apercu["retire"] + apercu["garde"])  # aucun nom de table

    resultat = reinitialisation.reinitialiser(
        TEST, confirmation=f"  {NOM.upper()} ", perimetre=_perimetre(), user_id=RH
    )

    # Toutes les lignes des tables de la société sont parties, sauf ce qui est gardé.
    gardees = reinitialisation.TABLES_GARDEES | {"teams"}
    for table in TABLES_DE_LA_SOCIETE:
        if table not in gardees:
            assert base.lignes(table, company_id=TEST) == [], table
    assert [t["id"] for t in base.lignes("teams", company_id=TEST)] == ["equipe-droits"]
    # L'identité vidée ; le nom, la marque et le logo restent.
    societe = base.ligne("companies", id=TEST)
    assert societe["company_name"] == NOM and societe["raison_sociale"] == NOM
    assert societe["societe_de_test"] is True and societe["societe_de_test_creee_par"] == RH
    assert societe["logo_url"] == "https://stockage.fictif/logo.png"
    assert societe["siret"] is None and societe["siren"] is None and societe["idcc"] is None
    assert societe["settings"] == {} and societe["effectif"] == 0 and societe["dsn_sync_mode"] is None
    assert societe["taux_at_mp"] is None and societe["adresse_ville"] is None
    # Les accès RH et expert-comptable restent, avec leurs droits.
    acces = {a["user_id"] for a in base.lignes("user_company_accesses", company_id=TEST)}
    assert acces == {RH, EXPERT}
    assert base.lignes("user_permissions", id="perm-expert") and base.lignes("user_permission_team_scopes", id="portee")
    assert {RH, EXPERT} <= set(comptes.emails)
    # Le salarié à sa vraie adresse : son accès et ses droits ici partent, son compte reste.
    assert U3 in comptes.emails and base.lignes("profiles", id=U3)
    assert base.lignes("user_permissions", id="perm-u3") == []
    # Le compte de l'import seulement ici : supprimé ; celui qui a un accès ailleurs : gardé.
    assert U1 not in comptes.emails and base.lignes("profiles", id=U1) == []
    assert base.lignes("user_permissions", id="perm-u1") == []
    assert U2 in comptes.emails and base.lignes("user_company_accesses", id="acc-u2-autre")
    # Le journal et l'assistance restent.
    assert base.lignes("audit_logs", id="log-1") and base.lignes("support_tickets", id="ticket-1")
    # Les dépôts de la société partent ; celui qui a aussi écrit ailleurs reste, noté.
    lots = {l["id"] for l in base.tables["dsn_import_batches"]}
    assert lots == {"lot-partage", "lot-vraie"}
    assert {i["id"] for i in base.tables["dsn_import_items"]} == {"item-9"}
    partage = base.ligne("dsn_import_batches", id="lot-partage")
    assert partage["summary"]["societes_reinitialisees"] == [TEST]
    assert TEST not in annulation_depot.societes_ecrites(partage)
    # Les fichiers et les cumuls de la société partent ; ceux de la vraie société restent.
    assert comptes.fichiers["payslips"] == {f"{VRAIE}/{E9}/bulletins/b9.pdf"}
    assert comptes.fichiers["exports"] == {f"exports/{VRAIE}/recap.xlsx"}
    assert not comptes.fichiers["creation_compte"] and not comptes.fichiers["advance_payments"]
    assert not list(disque.glob("FICTIF_U*/cumuls/*.json")) and not list(disque.glob("FICTIF_D*/cumuls/*.json"))
    assert (disque / "FICTIF_Neuf" / "cumuls" / "01.json").exists()
    # La vraie société n'a pas bougé.
    assert base.ligne("companies", id=VRAIE)["siret"] == "12345678900011"
    assert base.lignes("payslips", company_id=VRAIE) and base.lignes("employees", company_id=VRAIE)

    assert resultat["vierge"] is True and resultat["salaries"] == 3 and resultat["bulletins"] == 4
    assert resultat["comptes_retires"] == 1 and resultat["comptes_gardes_ailleurs"] == 1
    assert resultat["acces_retires"] == 1 and resultat["nom_rendu"] == NOM
    assert resultat["lots_retires"] == 2 and resultat["fichiers_retires"] == 6 and resultat["cumuls_effaces"] == 2
    assert resultat["message"].startswith(f"« {NOM} » est remise à vide : 3 salariés, 4 bulletins")
    assert "Un nouveau dépôt de DSN peut être fait tout de suite." in resultat["message"]
    from app.modules.dsn_import.infrastructure.repository import societe_est_vierge

    assert societe_est_vierge(TEST)


def test_apres_la_reinitialisation_un_depot_de_la_societe_s_annule_de_nouveau(base, comptes):
    """Le dépôt gardé (il a aussi écrit ailleurs) ne bloque plus l'annulation d'un
    nouveau dépôt dans la société remise à vide."""
    reinitialisation.reinitialiser(TEST, confirmation=NOM, perimetre=_perimetre(), user_id=RH)
    nouveau = {"id": "lot-nouveau", "status": "committed", "created_at": "2026-12-03T08:00:00+00:00",
               "summary": {annulation_depot.CLE_PHOTO: {"company_id": TEST}}}
    lots = [*annulation_depot.repo.lots_valides_et_leurs_societes(), nouveau]
    assert annulation_depot._raison_d_ordre(nouveau, lots) is None
    assert [l for l in lots if TEST in annulation_depot.societes_ecrites(l) and l["id"] != "lot-nouveau"] == []


def test_le_nom_mal_tape_ne_retire_rien(base, comptes):
    avant = _etat(base)
    with pytest.raises(ReinitialisationRefusee) as refus:
        reinitialisation.reinitialiser(TEST, confirmation="Autre nom", perimetre=_perimetre(), user_id=RH)
    assert "ne correspond pas" in refus.value.message and "rien n'a été retiré" in refus.value.message
    assert _etat(base) == avant


# --- Les refus ----------------------------------------------------------------------


def test_refus_pour_une_societe_non_marquee(base, comptes):
    avant = _etat(base)
    apercu = reinitialisation.apercu(VRAIE, perimetre=_perimetre(VRAIE))
    assert apercu["possible"] is False and apercu["societe_de_test"] is False
    assert apercu["refus"].startswith("Réservé aux sociétés de test")
    assert "Rien n'a été retiré" in apercu["refus"] and apercu["retire"] == []
    with pytest.raises(ReinitialisationRefusee) as refus:
        reinitialisation.reinitialiser(
            VRAIE, confirmation="Vraie société SARL", perimetre=_perimetre(VRAIE), user_id=RH
        )
    assert refus.value.message.startswith("Réservé aux sociétés de test")
    assert _etat(base) == avant


def test_une_societe_sans_la_colonne_est_une_vraie_societe(base, comptes):
    """Avant la migration de la marque : la colonne absente vaut « pas de test »."""
    del base.ligne("companies", id=TEST)["societe_de_test"]
    apercu = reinitialisation.apercu(TEST, perimetre=_perimetre())
    assert apercu["possible"] is False and apercu["refus"].startswith("Réservé aux sociétés de test")


def test_une_societe_hors_du_perimetre_n_existe_pas(base, comptes):
    with pytest.raises(LookupError):
        reinitialisation.apercu(VRAIE, perimetre=_perimetre())


def test_un_bulletin_en_cours_de_calcul_refuse(base, comptes):
    base.tables["payslip_generation_locks"].append(
        {"employee_id": E1, "locked_until": (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()}
    )
    avant = _etat(base)
    apercu = reinitialisation.apercu(TEST, perimetre=_perimetre())
    assert apercu["possible"] is False and "en cours de calcul" in apercu["refus"]
    with pytest.raises(ReinitialisationRefusee):
        reinitialisation.reinitialiser(TEST, confirmation=NOM, perimetre=_perimetre(), user_id=RH)
    assert _etat(base) == avant


def test_un_bulletin_en_calcul_juste_avant_les_fiches_n_a_rien_retire(base, comptes, monkeypatch):
    """La garde est refaite juste avant les fiches : rien n'est parti, la marque est rendue."""
    from app.modules.dsn_import.infrastructure import repository

    original = repository.verrous_de_generation_actifs
    appels = {"n": 0}

    def verrou_au_troisieme_appel(ids):
        appels["n"] += 1
        return 1 if appels["n"] >= 3 else original(ids)  # examen, garde, puis fiches

    monkeypatch.setattr(repository, "verrous_de_generation_actifs", verrou_au_troisieme_appel)
    avant = {k: v for k, v in _etat(base).items() if k != "companies"}
    with pytest.raises(ReinitialisationRefusee) as refus:
        reinitialisation.reinitialiser(TEST, confirmation=NOM, perimetre=_perimetre(), user_id=RH)
    assert "en cours de calcul" in refus.value.message
    assert {k: v for k, v in _etat(base).items() if k != "companies"} == avant
    assert reinitialisation.CLE_MARQUE not in base.ligne("companies", id=TEST)["settings"]


def test_un_depot_en_cours_de_validation_refuse(base, comptes):
    base.ligne("dsn_import_batches", id="lot-apercu").update(
        status="committing", updated_at=datetime.now(timezone.utc).isoformat()
    )
    apercu = reinitialisation.apercu(TEST, perimetre=_perimetre())
    assert apercu["possible"] is False and "en cours de validation" in apercu["refus"]


# --- Arrêt et relance -------------------------------------------------------------------


def test_relance_apres_un_arret(base, comptes, monkeypatch):
    """Le service des comptes tombe en route : la phrase dit ce qui est parti, la
    marque le garde ; un nouveau clic finit le travail, comptes notés compris."""
    comptes.pannes_de_suppression = 1
    with pytest.raises(ReinitialisationInterrompue) as arret:
        reinitialisation.reinitialiser(TEST, confirmation=NOM, perimetre=_perimetre(), user_id=RH)
    message = arret.value.message
    assert "s'est arrêtée à l'étape « comptes et accès des salariés »" in message and "Relancez" in message
    assert "les salariés et leurs données (bulletins compris)" in message
    marque = base.ligne("companies", id=TEST)["settings"][reinitialisation.CLE_MARQUE]
    assert marque["etat"] == "interrompue" and marque["message"] == message
    # Les fiches sont parties, l'identité attend la fin.
    assert base.lignes("employees", company_id=TEST) == []
    assert base.ligne("companies", id=TEST)["siret"] == "12345678900011"
    assert U1 in comptes.emails  # compte non supprimé : seulement noté
    assert base.lignes("user_company_accesses", id="acc-u1") == []  # son accès, lui, est parti

    apercu = reinitialisation.apercu(TEST, perimetre=_perimetre())
    assert apercu["possible"] is True and apercu["reinitialisation_en_suspens"] == message

    resultat = reinitialisation.reinitialiser(TEST, confirmation=NOM, perimetre=_perimetre(), user_id=RH)
    assert U1 not in comptes.emails  # retrouvé par la marque, plus par sa fiche ni son accès
    assert resultat["vierge"] is True
    societe = base.ligne("companies", id=TEST)
    assert societe["siret"] is None and societe["settings"] == {}
    assert {a["user_id"] for a in base.lignes("user_company_accesses", company_id=TEST)} == {RH, EXPERT}


def test_une_reinitialisation_en_cours_bloque_un_second_clic(base, comptes):
    reglages = base.ligne("companies", id=TEST)["settings"]
    reglages[reinitialisation.CLE_MARQUE] = {"etat": "en_cours", "debut": datetime.now(timezone.utc).isoformat()}
    apercu = reinitialisation.apercu(TEST, perimetre=_perimetre())
    assert apercu["possible"] is False and "déjà en cours" in apercu["refus"]
    # Plus d'un quart d'heure : elle s'est arrêtée, on peut relancer.
    reglages[reinitialisation.CLE_MARQUE]["debut"] = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
    assert reinitialisation.apercu(TEST, perimetre=_perimetre())["possible"] is True


def test_deux_clics_simultanes_le_second_est_refuse(base, comptes, monkeypatch):
    original = reinitialisation.examiner

    def l_autre_passe_entre_temps(*a, **k):
        examen = original(*a, **k)
        base.ligne("companies", id=TEST)["updated_at"] = "2026-12-02T21:00:00+00:00"
        return examen

    monkeypatch.setattr(reinitialisation, "examiner", l_autre_passe_entre_temps)
    avant = {k: v for k, v in _etat(base).items() if k != "companies"}
    with pytest.raises(ReinitialisationRefusee) as refus:
        reinitialisation.reinitialiser(TEST, confirmation=NOM, perimetre=_perimetre(), user_id=RH)
    assert "vient de changer" in refus.value.message
    assert {k: v for k, v in _etat(base).items() if k != "companies"} == avant


# --- Routes ---------------------------------------------------------------------------


@pytest.fixture
def client():
    from app.main import app

    courant: dict[str, User] = {}

    def connecter(user: User) -> TestClient:
        courant["u"] = user
        app.dependency_overrides[get_current_user] = lambda: courant["u"]
        return TestClient(app)

    try:
        yield connecter
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_route_dit_si_la_societe_est_de_test(base, comptes, client):
    http = client(_compte())
    reponse = http.get(f"/api/dsn-import/societes/{TEST}/societe-de-test")
    assert reponse.status_code == 200 and reponse.json()["societe_de_test"] is True
    http = client(_compte(societe=VRAIE))
    assert http.get(f"/api/dsn-import/societes/{VRAIE}/societe-de-test").json()["societe_de_test"] is False


def test_route_apercu_puis_reinitialisation(base, comptes, client):
    http = client(_compte())
    apercu = http.get(f"/api/dsn-import/societes/{TEST}/reinitialisation")
    assert apercu.status_code == 200 and apercu.json()["possible"] is True
    assert apercu.json()["salaries"] == 3
    reponse = http.post(f"/api/dsn-import/societes/{TEST}/reinitialiser", json={"confirmation": NOM})
    assert reponse.status_code == 200 and reponse.json()["vierge"] is True


def test_route_une_vraie_societe_est_un_409(base, comptes, client):
    http = client(_compte(societe=VRAIE))
    reponse = http.post(f"/api/dsn-import/societes/{VRAIE}/reinitialiser", json={"confirmation": "Vraie société SARL"})
    assert reponse.status_code == 409 and reponse.json()["detail"].startswith("Réservé aux sociétés de test")
    assert base.lignes("payslips", company_id=VRAIE)


def test_route_un_compte_en_consultation_ne_reinitialise_pas(base, comptes, client):
    http = client(_compte(lecture_seule=True))
    avant = _etat(base)
    reponse = http.post(f"/api/dsn-import/societes/{TEST}/reinitialiser", json={"confirmation": NOM})
    assert reponse.status_code == 403
    assert _etat(base) == avant


def test_route_une_societe_d_un_autre_client_est_refusee(base, comptes, client):
    http = client(_compte())
    assert http.get(f"/api/dsn-import/societes/{VRAIE}/reinitialisation").status_code == 403


# --- Décisions du 02/12 au soir : nom d'avant, accès des salariés, colonne absente ----------

NOM_DE_LA_DSN = "SCI FICTIVE"


def _photo(nom: str, prise_le: str) -> dict:
    return {"company_id": TEST, "prise_le": prise_le, "vierge": True, "identite": {"company_name": nom}}


def _deux_depots_photographies(base: BaseEnMemoire) -> None:
    """La société remplie par une DSN (elle en porte le nom), après deux dépôts
    photographiés : un ancien, annulé depuis, puis un récent."""
    base.ligne("companies", id=TEST)["company_name"] = NOM_DE_LA_DSN
    base.ligne("dsn_import_batches", id="lot-test")["summary"][annulation_depot.CLE_PHOTO] = _photo(
        "SCI INTERMEDIAIRE FICTIVE", "2026-12-02T09:00:00+00:00"
    )
    base.tables["dsn_import_batches"].append(
        {"id": "lot-annule", "status": "failed", "created_at": "2026-12-01T07:00:00+00:00",
         "summary": {annulation_depot.CLE_PHOTO: _photo(NOM, "2026-12-01T07:00:00+00:00"),
                     "annulation": {"etat": "faite"}}}
    )


def test_le_nom_redevient_celui_d_avant_le_premier_depot(base, comptes):
    _deux_depots_photographies(base)
    apercu = reinitialisation.apercu(TEST, perimetre=_perimetre())
    assert apercu["nom"] == NOM_DE_LA_DSN and apercu["nom_rendu"] == NOM
    assert apercu["garde"][0].startswith(f"Le nom d'avant le premier dépôt : « {NOM_DE_LA_DSN} » redevient « {NOM} »")
    # On tape le nom d'aujourd'hui, celui que l'écran montre.
    resultat = reinitialisation.reinitialiser(TEST, confirmation=NOM_DE_LA_DSN, perimetre=_perimetre(), user_id=RH)
    societe = base.ligne("companies", id=TEST)
    assert societe["company_name"] == NOM and societe["raison_sociale"] == NOM
    assert societe["societe_de_test"] is True and societe["societe_de_test_creee_par"] == RH
    assert resultat["message"].startswith(f"« {NOM_DE_LA_DSN} » redevient « {NOM} », remise à vide")
    assert base.lignes("dsn_import_batches", id="lot-annule") == []


def test_la_relance_garde_le_nom_d_avant_meme_apres_le_retrait_des_depots(base, comptes, monkeypatch):
    """Arrêt à l'identité : les dépôts (et leur photo) sont déjà partis ; le nom rendu
    vient de la marque."""
    from app.modules.dsn_import.infrastructure import repository

    _deux_depots_photographies(base)
    original = repository.restaurer_l_identite
    pannes = {"n": 1}

    def panne_une_fois(*a, **k):
        if pannes["n"]:
            pannes["n"] -= 1
            raise RuntimeError("base indisponible")
        return original(*a, **k)

    monkeypatch.setattr(repository, "restaurer_l_identite", panne_une_fois)
    with pytest.raises(ReinitialisationInterrompue) as arret:
        reinitialisation.reinitialiser(TEST, confirmation=NOM_DE_LA_DSN, perimetre=_perimetre(), user_id=RH)
    assert "identité de la société" in arret.value.message
    assert base.lignes("dsn_import_batches", id="lot-annule") == []
    assert reinitialisation.apercu(TEST, perimetre=_perimetre())["nom_rendu"] == NOM
    reinitialisation.reinitialiser(TEST, confirmation=NOM_DE_LA_DSN, perimetre=_perimetre(), user_id=RH)
    assert base.ligne("companies", id=TEST)["company_name"] == NOM


def test_l_acces_d_un_salarie_rh_ou_admin_reste(base, comptes):
    """Un salarié qui est aussi RH de la société : sa fiche part, son accès RH reste."""
    base.ligne("user_company_accesses", id="acc-u3")["role"] = "rh"
    apercu = reinitialisation.apercu(TEST, perimetre=_perimetre())
    assert apercu["acces_retires"] == 0 and apercu["acces_gardes"] == 3
    reinitialisation.reinitialiser(TEST, confirmation=NOM, perimetre=_perimetre(), user_id=RH)
    assert base.lignes("user_company_accesses", id="acc-u3")
    assert base.lignes("employees", company_id=TEST) == []


def test_l_identite_vide_ne_touche_jamais_la_marque():
    societe = _societe(TEST, NOM, de_test=True)
    identite = reinitialisation.identite_vide(societe, "Nom rendu")
    assert "societe_de_test" not in identite and "societe_de_test_creee_par" not in identite
    assert identite["company_name"] == "Nom rendu" and identite["siret"] is None


def test_sans_la_colonne_de_la_marque_la_societe_est_refusee_sans_erreur(base, comptes, client):
    """Code déployé avant la migration : la colonne n'existe pas, la société n'est
    pas de test (refus clair), jamais une erreur 500."""
    for societe in base.tables["companies"]:
        societe.pop("societe_de_test", None)
        societe.pop("societe_de_test_creee_par", None)
    avant = _etat(base)
    http = client(_compte())
    marque = http.get(f"/api/dsn-import/societes/{TEST}/societe-de-test")
    assert marque.status_code == 200 and marque.json()["societe_de_test"] is False
    apercu = http.get(f"/api/dsn-import/societes/{TEST}/reinitialisation")
    assert apercu.status_code == 200 and apercu.json()["possible"] is False
    assert apercu.json()["refus"].startswith("Réservé aux sociétés de test")
    reponse = http.post(f"/api/dsn-import/societes/{TEST}/reinitialiser", json={"confirmation": NOM})
    assert reponse.status_code == 409 and reponse.json()["detail"].startswith("Réservé aux sociétés de test")
    assert _etat(base) == avant
    # « Annuler ce dépôt » ne propose pas non plus de réinitialiser.
    assert annulation_depot.est_une_societe_de_test(base.ligne("companies", id=TEST)) is False
