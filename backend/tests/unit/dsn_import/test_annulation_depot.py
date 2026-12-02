"""« Annuler ce dépôt » (lot V2, 02/12/2026).

Un dépôt de DSN remplit une société vierge ; l'annuler la remet telle qu'avant,
pour recommencer. Base en mémoire, DSN synthétiques, comptes et stockage
simulés : aucun nom réel.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.modules.dsn_import.application import annulation_depot, service
from app.modules.dsn_import.application.annulation_depot import (
    AnnulationInterrompue,
    AnnulationRefusee,
    LotAnnule,
)
from app.modules.dsn_import.application.perimetre import PerimetreImport, perimetre_de_l_utilisateur
from app.modules.users.schemas.responses import CompanyAccess, User
from tests.unit.base_en_memoire import BaseEnMemoire
from tests.unit.dsn_import.dsn_synthetique import (
    SIREN_B,
    SIREN_C,
    SIRET_B,
    SIRET_C,
    Paie,
    Salarie,
    dsn,
    nir_fictif,
)

RH = "aaaaaaaa-0000-0000-0000-00000000000a"
COLLEGUE = "aaaaaaaa-0000-0000-0000-00000000000b"
AUTRE_CLIENT = "aaaaaaaa-0000-0000-0000-00000000000c"
SOCIETE_A = "c0000000-0000-0000-0000-00000000000a"  # la société vierge du RH
SOCIETE_B = "c0000000-0000-0000-0000-00000000000b"  # celle d'un autre client
NOM_VIERGE = "Société test vierge"
REGLAGES_CONGES_D_AVANT = "d0000000-0000-0000-0000-0000000000c1"


def _compte(*, role: str = "rh", lecture_seule: bool = False, user_id: str = RH) -> User:
    return User(
        id=user_id,
        email="rh@cabinet-fictif.fr",
        is_platform_admin=False,
        accessible_companies=[
            CompanyAccess(
                company_id=SOCIETE_A,
                company_name=NOM_VIERGE,
                role=role,
                is_primary=True,
                lecture_seule=lecture_seule,
            )
        ],
        active_company_id=SOCIETE_A,
    )


def _perimetre_rh() -> PerimetreImport:
    perimetre = perimetre_de_l_utilisateur(_compte())
    assert perimetre is not None
    return perimetre


class Comptes:
    """Les comptes de connexion (Auth) et le stockage, simulés."""

    def __init__(self) -> None:
        self.emails: dict[str, str] = {}
        self.fichiers: dict[str, set[str]] = {}

    def email(self, user_id: str):
        return self.emails.get(user_id)

    def supprimer(self, user_id: str) -> None:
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
    faux.emails.update({RH: "rh@cabinet-fictif.fr", COLLEGUE: "collegue@cabinet-fictif.fr"})
    monkeypatch.setattr(repository, "email_du_compte", faux.email)
    monkeypatch.setattr(repository, "supprimer_le_compte_de_connexion", faux.supprimer)
    monkeypatch.setattr(repository, "fichiers_du_dossier", faux.lister)
    monkeypatch.setattr(repository, "retirer_les_fichiers", faux.retirer)
    return faux


@pytest.fixture
def disque(tmp_path, monkeypatch):
    """Le disque du conteneur (cumuls `data/employes/NOM_Prenom/cumuls/MM.json`)."""
    from app.modules.dsn_import.application import cumuls

    monkeypatch.setattr(cumuls, "payroll_engine_employee_folder", lambda nom: tmp_path / nom)
    return tmp_path


@pytest.fixture
def base(monkeypatch, comptes, disque) -> BaseEnMemoire:
    """La société vierge du RH (avec un réglage d'avant le dépôt), et celle d'un autre client."""
    memoire = BaseEnMemoire(
        {
            "companies": [
                {"id": SOCIETE_A, "company_name": NOM_VIERGE, "raison_sociale": NOM_VIERGE,
                 "siret": None, "siren": None, "idcc": None, "effectif": 0, "settings": {},
                 "dsn_sync_mode": None, "taux_at_mp": None},
                {"id": SOCIETE_B, "company_name": "Autre client SARL", "siret": SIRET_B, "siren": SIREN_B},
            ],
            "user_company_accesses": [
                {"id": "acc-rh", "user_id": RH, "company_id": SOCIETE_A, "role": "rh", "is_primary": True,
                 "lecture_seule": False, "is_active": True},
                {"id": "acc-col", "user_id": COLLEGUE, "company_id": SOCIETE_A, "role": "rh",
                 "is_primary": False, "lecture_seule": False, "is_active": True},
                {"id": "acc-autre", "user_id": AUTRE_CLIENT, "company_id": SOCIETE_B, "role": "admin",
                 "is_primary": True, "lecture_seule": False, "is_active": True},
            ],
            "user_permissions": [
                {"id": "perm-col", "user_id": COLLEGUE, "company_id": SOCIETE_A, "permission_id": "p1"},
            ],
            "company_leave_settings": [
                {"id": REGLAGES_CONGES_D_AVANT, "company_id": SOCIETE_A, "cp_counting_unit": "ouvrable"},
            ],
            "audit_logs": [{"id": "log-avant", "company_id": SOCIETE_A, "action": "company.create"}],
            "employees": [],
            "profiles": [
                {"id": RH, "first_name": "Rita", "last_name": "Fictive", "company_id": SOCIETE_A},
                {"id": COLLEGUE, "first_name": "Colette", "last_name": "Exemple", "company_id": SOCIETE_A},
            ],
            "dsn_import_batches": [],
            "dsn_import_items": [],
            "payslips": [],
            "company_payroll_takeover": [],
            "employee_schedules": [],
            "collective_agreements_catalog": [{"id": "cc-1486", "idcc": "1486"}],
            "company_collective_agreements": [],
        }
    )
    for module in list(sys.modules.values()):
        if module is not None and getattr(module, "get_supabase_admin_client", None) is not None:
            if getattr(module, "__name__", "").startswith("app."):
                monkeypatch.setattr(module, "get_supabase_admin_client", lambda: memoire, raising=False)
    memoire.brancher(monkeypatch)
    from app.modules.dsn_import.application import commit, siren_lookup

    monkeypatch.setattr(siren_lookup, "lookup_company_name_by_siren", lambda _s: None)
    monkeypatch.setattr(commit, "_bootstrap_leave_settings_for_companies", lambda *_a, **_k: None)
    return memoire


def _faux_salaries(base: BaseEnMemoire, comptes: Comptes):
    """`_commit_employee` : la fiche, son profil, son accès, son compte technique et
    son PDF d'identifiants, comme `create_employee_imported`."""

    def creer(payload, source_ref, company_by_siret, _action):
        cid = company_by_siret[source_ref.split(":")[1]]
        n = len(base.tables["employees"]) + 1
        uid = f"e0000000-0000-0000-0000-{n:012d}"
        base.tables["employees"].append(
            {"id": uid, "user_id": uid, "company_id": cid, "nir": payload.get("nir"),
             "first_name": payload.get("first_name"), "last_name": payload.get("last_name"),
             "employee_folder_name": f"FICTIF_Salarie{n}"}
        )
        base.tables["profiles"].append({"id": uid, "company_id": cid, "role": "collaborateur"})
        base.tables["user_company_accesses"].append(
            {"id": f"acc-{n}", "user_id": uid, "company_id": cid, "role": "collaborateur",
             "is_primary": True, "is_active": True}
        )
        comptes.emails[uid] = f"import.{n}@dsn-import.eywai.fr"
        comptes.fichiers.setdefault("creation_compte", set()).add(f"{cid}/{uid}/creation_compte.pdf")
        return uid, True, dict(base.ligne("employees", id=uid))

    return creer


def _deposer(base: BaseEnMemoire, comptes: Comptes, monkeypatch, *, reprendre: bool = True) -> str:
    """Le dépôt du RH dans sa société vierge : aperçu puis validation (deux salariés)."""
    from app.modules.dsn_import.application import commit

    monkeypatch.setattr(commit, "_commit_employee", _faux_salaries(base, comptes))
    salaries = [
        (Salarie(nir_fictif("2900175000001"), "FICTIF", "Anne"), Paie(brut=2000.0, net_fiscal=1560.0)),
        (Salarie(nir_fictif("1850375000002"), "EXEMPLE", "Paul"), Paie(brut=2500.0, net_fiscal=1950.0)),
    ]
    fichier = ("depot.dsn", dsn(SIREN_C, "00011", 2026, 1, salaries))
    resultat = service.parse_and_stage([fichier], uploaded_by=RH, perimetre=_perimetre_rh())
    lot = resultat["batch_id"]
    assert service.begin_commit(lot, perimetre=_perimetre_rh(), reprendre_les_cumuls=reprendre)
    commit.commit_batch(lot, perimetre=_perimetre_rh(), reprendre_les_cumuls=reprendre)
    assert base.ligne("dsn_import_batches", id=lot)["status"] == "committed"
    return lot


def _etat(base: BaseEnMemoire) -> dict:
    """Les lignes de la base (une lecture crée la table vide : elle ne compte pas)."""
    return {nom: [dict(l) for l in lignes] for nom, lignes in base.tables.items() if lignes}


# --- L'annulation qui réussit ----------------------------------------------------


def test_la_validation_garde_la_photo_de_la_societe_vierge(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    photo = base.ligne("dsn_import_batches", id=lot)["summary"][annulation_depot.CLE_PHOTO]
    assert photo["company_id"] == SOCIETE_A and photo["vierge"] is True
    assert photo["identite"]["company_name"] == NOM_VIERGE
    assert photo["identite"]["siret"] is None and photo["identite"]["settings"] == {}
    # Ce que la société avait déjà avant le dépôt.
    assert photo["lignes"]["company_leave_settings"] == [REGLAGES_CONGES_D_AVANT]
    assert "employees" not in photo["lignes"]
    # Ni la paie, ni les comptes, ni la trace ne sont photographiés (jamais vidés).
    assert "user_company_accesses" not in photo["tables_lues"]
    assert "audit_logs" not in photo["tables_lues"]
    assert "company_payroll_takeover" in photo["tables_lues"]


def test_annuler_un_depot_dans_une_societe_vierge_retire_tout_et_rend_l_identite(
    base, comptes, disque, monkeypatch
):
    lot = _deposer(base, comptes, monkeypatch)
    societe = base.ligne("companies", id=SOCIETE_A)
    nom_rempli = societe["company_name"]
    assert societe["siret"] == SIRET_C and societe["idcc"] == "1486"
    salaries = base.lignes("employees", company_id=SOCIETE_A)
    assert len(salaries) == 2
    importes = [s["id"] for s in salaries]
    # Ce que le dépôt a posé : la bascule, les soldes d'ouverture, les totaux DSN,
    # la convention, les cumuls sur le disque.
    assert base.lignes("company_payroll_takeover", company_id=SOCIETE_A)
    assert base.lignes("employee_schedules", company_id=SOCIETE_A)
    assert base.lignes("company_collective_agreements", company_id=SOCIETE_A)
    assert list(disque.glob("FICTIF_Salarie*/cumuls/01.json"))
    # Et ce qu'il a fait naître après (une sortie, une absence).
    base.tables.setdefault("employee_exits", []).append(
        {"id": "sortie-1", "company_id": SOCIETE_A, "employee_id": importes[0]}
    )
    base.tables.setdefault("exit_checklist_items", []).append(
        {"id": "etape-1", "company_id": SOCIETE_A, "exit_id": "sortie-1"}
    )
    base.tables.setdefault("absence_requests", []).append(
        {"id": "absence-1", "company_id": SOCIETE_A, "employee_id": importes[1]}
    )

    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is True and apercu["refus"] is None
    assert apercu["salaries"] == 2 and apercu["comptes"] == 2
    assert apercu["acces_gardes"] == 2  # le RH et sa collègue
    assert apercu["nom_actuel"] == nom_rempli and apercu["nom_avant"] == NOM_VIERGE
    assert apercu["bascule"] == "2026-01" and apercu["avec_photo"] is True

    resultat = annulation_depot.annuler(
        lot, confirmation=f"  {nom_rempli.upper()} ", perimetre=_perimetre_rh(), user_id=RH
    )

    # L'identité d'avant, colonne par colonne.
    societe = base.ligne("companies", id=SOCIETE_A)
    assert societe["company_name"] == NOM_VIERGE and societe["raison_sociale"] == NOM_VIERGE
    assert societe["siret"] is None and societe["siren"] is None and societe["idcc"] is None
    assert societe["settings"] == {} and societe["dsn_sync_mode"] is None and societe["effectif"] == 0
    # Tout ce que le dépôt a créé est retiré.
    for table in ("employees", "employee_schedules", "company_payroll_takeover", "company_dsn_payroll_totals",
                  "company_collective_agreements", "employee_exits", "exit_checklist_items",
                  "absence_requests"):
        assert base.lignes(table, company_id=SOCIETE_A) == [], table
    for uid in importes:
        assert base.lignes("profiles", id=uid) == []
        assert base.lignes("user_company_accesses", user_id=uid) == []
        assert uid not in comptes.emails
    assert comptes.fichiers["creation_compte"] == set()
    assert not list(disque.glob("FICTIF_Salarie*/cumuls/*.json"))
    # Ce qu'elle avait avant reste : ses réglages, les accès et droits des autres comptes, la trace.
    assert base.lignes("company_leave_settings", company_id=SOCIETE_A)[0]["id"] == REGLAGES_CONGES_D_AVANT
    acces = {(a["user_id"], a["role"]) for a in base.lignes("user_company_accesses", company_id=SOCIETE_A)}
    assert acces == {(RH, "rh"), (COLLEGUE, "rh")}
    assert base.lignes("user_permissions", user_id=COLLEGUE)
    assert base.lignes("profiles", id=RH) and base.lignes("profiles", id=COLLEGUE)
    assert RH in comptes.emails and COLLEGUE in comptes.emails
    assert base.lignes("audit_logs", id="log-avant")
    # La société d'un autre client n'a pas bougé.
    assert base.ligne("companies", id=SOCIETE_B)["siret"] == SIRET_B
    assert base.lignes("user_company_accesses", user_id=AUTRE_CLIENT)

    # Le compte rendu, et le lot marqué annulé.
    assert resultat["salaries_retires"] == 2 and resultat["comptes_retires"] == 2
    assert resultat["bascule_retiree"] is True and resultat["vierge"] is True
    assert resultat["cumuls_effaces"] == 2 and resultat["fichiers_retires"] == 2
    assert f"« {nom_rempli} » est redevenue « {NOM_VIERGE} »" in resultat["message"]
    assert "2 salarié(s) et 2 compte(s)" in resultat["message"]
    lot_annule = base.ligne("dsn_import_batches", id=lot)
    assert lot_annule["status"] == "failed"
    assert lot_annule["summary"]["annulation"]["etat"] == "faite"
    assert "Dépôt annulé le" in lot_annule["error_message"]
    from app.modules.dsn_import.infrastructure.repository import societe_est_vierge

    assert societe_est_vierge(SOCIETE_A)


def test_apres_l_annulation_la_societe_se_remplit_de_nouveau(base, comptes, monkeypatch):
    """« Recommencer à l'infini » : déposer, annuler, redéposer, annuler."""
    for _ in range(2):
        lot = _deposer(base, comptes, monkeypatch)
        nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
        assert base.ligne("companies", id=SOCIETE_A)["company_name"] == NOM_VIERGE
        assert base.lignes("employees", company_id=SOCIETE_A) == []


def test_le_nom_mal_tape_ne_retire_rien(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    avant = _etat(base)
    with pytest.raises(AnnulationRefusee) as refus:
        annulation_depot.annuler(lot, confirmation=NOM_VIERGE, perimetre=_perimetre_rh(), user_id=RH)
    assert "ne correspond pas" in refus.value.message and "rien n'a été retiré" in refus.value.message
    assert _etat(base) == avant


# --- Les refus : jamais une vraie paie --------------------------------------------


@pytest.mark.parametrize(
    ("table", "ligne", "attendu"),
    [
        ("payslips", {"id": "b1", "employee_id": "x", "statut": "brouillon"}, "bulletin(s) de paie"),
        ("dsn_transmissions", {"id": "d1", "period": "2026-02"}, "DSN a été préparée ou envoyée"),
        ("salary_advances", {"id": "a1"}, "avances ou acomptes"),
        ("salary_seizures", {"id": "s1"}, "saisies sur salaire"),
        ("employee_loans", {"id": "p1"}, "prêts"),
        ("monthly_inputs", {"id": "m1"}, "saisies du mois"),
    ],
)
def test_refus_quand_la_societe_a_de_la_paie(base, comptes, monkeypatch, table, ligne, attendu):
    lot = _deposer(base, comptes, monkeypatch)
    base.tables.setdefault(table, []).append({**ligne, "company_id": SOCIETE_A})
    avant = _etat(base)
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False and attendu in apercu["refus"]
    assert "on ne défait jamais une paie" in apercu["refus"]
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    with pytest.raises(AnnulationRefusee) as refus:
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert attendu in refus.value.message
    assert _etat(base) == avant  # rien d'écrit, pas même sur le lot


def test_refus_quand_un_salarie_a_un_compte_a_sa_vraie_adresse(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    un = base.lignes("employees", company_id=SOCIETE_A)[0]["user_id"]
    comptes.emails[un] = "salarie@exemple-fictif.fr"
    avant = _etat(base)
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False and "vraie adresse" in apercu["refus"]
    assert _etat(base) == avant


def test_refus_quand_un_autre_depot_valide_a_ecrit_dans_la_societe(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    base.tables["dsn_import_batches"].append(
        {"id": "lot-equipe", "status": "committed", "uploaded_by": "equipe", "created_at": "2026-12-02T10:00:00+00:00",
         "summary": {"target_company_id": SOCIETE_A, "commit_report": {"target_company_id": SOCIETE_A}}}
    )
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False and "Un autre dépôt validé" in apercu["refus"]


def test_refus_d_un_lot_qui_n_a_pas_rempli_de_societe_vierge(base, comptes):
    base.tables["dsn_import_batches"].append(
        {"id": "lot-cree", "status": "committed", "uploaded_by": RH,
         "summary": {"espace": "societe", "sirets_resolus": {SIRET_C: None},
                     "commit_report": {"companies": {SIRET_C: SOCIETE_A}, "societe_remplie": None}}}
    )
    apercu = annulation_depot.apercu("lot-cree", perimetre=_perimetre_rh())
    assert apercu["possible"] is False and "n'a pas rempli une société vide" in apercu["refus"]


def test_refus_quand_la_photo_dit_que_la_societe_n_etait_pas_vierge(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    base.ligne("dsn_import_batches", id=lot)["summary"][annulation_depot.CLE_PHOTO]["vierge"] = False
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False and "n'était pas vide avant ce dépôt" in apercu["refus"]


def test_lot_sans_photo_societe_non_vierge_refus(base, comptes, monkeypatch):
    """Lot validé avant la photo (01-02/12) : un salarié que le lot n'a pas créé, refus."""
    lot = _deposer(base, comptes, monkeypatch)
    del base.ligne("dsn_import_batches", id=lot)["summary"][annulation_depot.CLE_PHOTO]
    base.tables["employees"].append({"id": "saisi-a-la-main", "company_id": SOCIETE_A, "user_id": None})
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False
    assert "avant que Martine garde l'état d'avant" in apercu["refus"]
    assert "1 salarié(s) qu'il n'a pas créé(s)" in apercu["refus"]


def test_lot_sans_photo_qui_seul_a_rempli_la_societe_la_remet_vierge(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    del base.ligne("dsn_import_batches", id=lot)["summary"][annulation_depot.CLE_PHOTO]
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is True and apercu["avec_photo"] is False and apercu["nom_avant"] == NOM_VIERGE
    resultat = annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    societe = base.ligne("companies", id=SOCIETE_A)
    assert societe["company_name"] == NOM_VIERGE and societe["siret"] is None and societe["idcc"] is None
    assert "dsn_import" not in (societe["settings"] or {})
    assert base.lignes("employees", company_id=SOCIETE_A) == []
    assert resultat["vierge"] is True
    # Les accès des autres comptes restent, même sans photo.
    acces = {a["user_id"] for a in base.lignes("user_company_accesses", company_id=SOCIETE_A)}
    assert acces == {RH, COLLEGUE}


def test_un_rh_d_une_autre_societe_ne_voit_pas_le_lot(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    autre = PerimetreImport(user_id=AUTRE_CLIENT, societes={SOCIETE_B}, societe_active=SOCIETE_B)
    with pytest.raises(LookupError):
        annulation_depot.apercu(lot, perimetre=autre)


# --- Un lot annulé ne se revalide pas ---------------------------------------------


def test_un_lot_annule_ne_peut_pas_etre_revalide(base, comptes, monkeypatch):
    from app.modules.dsn_import.application.commit import commit_batch

    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert base.ligne("dsn_import_batches", id=lot)["status"] == "failed"
    avant = _etat(base)
    with pytest.raises(LotAnnule) as refus:
        service.begin_commit(lot, perimetre=_perimetre_rh())
    assert "a été annulé" in str(refus.value)
    with pytest.raises(LotAnnule):
        commit_batch(lot, perimetre=_perimetre_rh())
    with pytest.raises(LotAnnule):
        service.revalidate_preview(lot, perimetre=_perimetre_rh())
    with pytest.raises(LotAnnule):
        service.save_workforce_resolutions(lot, [], perimetre=_perimetre_rh())
    assert _etat(base) == avant
    # Et on ne l'annule pas deux fois.
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False and "déjà annulé" in apercu["refus"]


# --- Cumuls du disque ----------------------------------------------------------------


def test_le_dossier_de_cumuls_d_un_homonyme_d_une_autre_societe_reste(base, comptes, disque, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    dossier = base.lignes("employees", company_id=SOCIETE_A)[0]["employee_folder_name"]
    base.tables["employees"].append(
        {"id": "homonyme", "company_id": SOCIETE_B, "employee_folder_name": dossier}
    )
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    resultat = annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert (disque / dossier / "cumuls" / "01.json").exists()
    assert resultat["dossiers_partages"] == 1 and resultat["cumuls_effaces"] == 1
    assert "homonyme" in resultat["message"]


# --- Annulation interrompue, puis relancée -----------------------------------------


def test_une_annulation_interrompue_se_relance(base, comptes, monkeypatch):
    from app.modules.dsn_import.infrastructure import repository

    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    original = repository.retirer_le_compte_importe

    def panne(*_a, **_k):
        raise RuntimeError("service des comptes indisponible")

    monkeypatch.setattr(repository, "retirer_le_compte_importe", panne)
    with pytest.raises(AnnulationInterrompue) as arret:
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert "comptes des salariés" in arret.value.message and "Relancez" in arret.value.message
    lot_ = base.ligne("dsn_import_batches", id=lot)
    assert lot_["status"] == "committed"
    assert lot_["summary"]["annulation"]["etat"] == "interrompue"
    # L'identité attend la fin : la société n'est pas « vierge » à moitié vidée.
    assert base.ligne("companies", id=SOCIETE_A)["company_name"] == nom
    with pytest.raises(LotAnnule):
        service.begin_commit(lot, perimetre=_perimetre_rh())

    monkeypatch.setattr(repository, "retirer_le_compte_importe", original)
    resultat = annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert resultat["comptes_retires"] == 2
    assert base.ligne("companies", id=SOCIETE_A)["company_name"] == NOM_VIERGE
    assert base.ligne("dsn_import_batches", id=lot)["summary"]["annulation"]["etat"] == "faite"


def test_une_annulation_en_cours_bloque_un_second_clic(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    debut = datetime.now(timezone.utc).isoformat()
    base.ligne("dsn_import_batches", id=lot)["summary"]["annulation"] = {"etat": "en_cours", "debut": debut}
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False and "déjà en cours" in apercu["refus"]
    # Une annulation « en cours » depuis plus d'un quart d'heure s'est arrêtée : on peut relancer.
    vieux = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
    base.ligne("dsn_import_batches", id=lot)["summary"]["annulation"]["debut"] = vieux
    assert annulation_depot.apercu(lot, perimetre=_perimetre_rh())["possible"] is True


# --- Routes ------------------------------------------------------------------------


@pytest.fixture
def client():
    from app.main import app

    comptes_http: dict[str, User] = {}

    def connecter(user: User) -> TestClient:
        comptes_http["courant"] = user
        app.dependency_overrides[get_current_user] = lambda: comptes_http["courant"]
        return TestClient(app)

    try:
        yield connecter
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_route_un_lot_inconnu_rien_a_annuler(client):
    http = client(_compte())
    with patch.object(annulation_depot.repo, "get_batch", return_value=None):
        assert http.get("/api/dsn-import/batches/inconnu/annulation").status_code == 404
        reponse = http.post("/api/dsn-import/batches/inconnu/annuler", json={"confirmation": "X"})
    assert reponse.status_code == 404
    assert reponse.json()["detail"] == "Dépôt introuvable : rien à annuler."


def test_route_le_refus_est_un_409_en_francais(client):
    http = client(_compte())
    with patch.object(annulation_depot, "societe_du_lot", return_value=SOCIETE_A), patch.object(
        annulation_depot, "annuler", side_effect=AnnulationRefusee("La société a déjà 1 bulletin(s)…")
    ):
        reponse = http.post("/api/dsn-import/batches/lot/annuler", json={"confirmation": "X"})
    assert reponse.status_code == 409
    assert reponse.json()["detail"] == "La société a déjà 1 bulletin(s)…"


def test_route_un_compte_en_consultation_n_annule_pas(client):
    http = client(_compte(lecture_seule=True))
    with patch.object(annulation_depot, "societe_du_lot", return_value=SOCIETE_A), patch.object(
        annulation_depot, "annuler"
    ) as annuler:
        reponse = http.post("/api/dsn-import/batches/lot/annuler", json={"confirmation": "X"})
    assert reponse.status_code == 403
    annuler.assert_not_called()


def test_route_l_historique_ne_montre_pas_la_photo(client):
    http = client(_compte())
    lot = {"id": "l1", "uploaded_by": RH, "status": "committed", "file_names": [],
           "summary": {"espace": "societe", annulation_depot.CLE_PHOTO: {"company_id": SOCIETE_A}, "import_mode": "onboarding"}}
    with patch.object(service, "list_batches", return_value=[lot]):
        reponse = http.get("/api/dsn-import/batches")
    assert reponse.status_code == 200
    resume = reponse.json()["batches"][0]["summary"]
    assert annulation_depot.CLE_PHOTO not in resume and resume["import_mode"] == "onboarding"
