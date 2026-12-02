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
    ligne = base.ligne("dsn_import_batches", id=lot)
    assert ligne["status"] == "committed"
    ligne["created_at"] = f"2026-12-02T08:{len(base.tables['dsn_import_batches']):02d}:00+00:00"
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
        ("payslips", {"id": "b1", "employee_id": "x", "status": "valide"}, "bulletin(s) de paie validé(s) ou remis"),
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


def test_un_depot_suivi_d_un_mensuel_dit_l_ordre_dans_lequel_defaire(base, comptes, monkeypatch, client):
    """Point 12 : un historique puis un mensuel validés ; seul le dernier dépôt s'annule."""
    lot = _deposer(base, comptes, monkeypatch)
    base.tables["dsn_import_batches"].append(
        {"id": "lot-mensuel", "status": "committed", "uploaded_by": RH, "created_at": "2026-12-02T10:00:00+00:00",
         "summary": {"espace": "societe", "import_mode": "monthly", "sirets_resolus": {SIRET_C: SOCIETE_A},
                     "valide_le": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
                     "target_company_id": SOCIETE_A,
                     "commit_report": {"target_company_id": SOCIETE_A, "companies": {SIRET_C: SOCIETE_A}}}}
    )
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False
    assert apercu["refus"].startswith("Un dépôt mensuel (validé le ")
    assert "Martine ne sait pas annuler ce second dépôt" in apercu["refus"]
    assert "seul le dernier dépôt d'une société s'annule" in apercu["refus"]
    assert "Alexandre" not in apercu["refus"]
    # L'historique le dit aussi, lot par lot, calculé par le serveur.
    with patch.object(service, "list_batches", return_value=[dict(l) for l in base.tables["dsn_import_batches"]]):
        lots = {b["id"]: b for b in client(_compte()).get("/api/dsn-import/batches").json()["batches"]}
    assert lots[lot]["annulable"] is False and "Un dépôt mensuel" in lots[lot]["annulable_raison"]
    # Le mensuel, dépôt ordinaire : il ne s'annule pas, et l'historique n'en dit rien.
    assert lots["lot-mensuel"]["annulable"] is False and lots["lot-mensuel"]["annulable_raison"] is None


def test_l_ordre_dit_d_annuler_d_abord_le_plus_recent_quand_il_s_annule():
    ancien = {"id": "a", "status": "committed", "created_at": "2026-12-02T08:00:00+00:00",
              "summary": {annulation_depot.CLE_PHOTO: {"company_id": SOCIETE_A}}}
    recent = {"id": "b", "status": "committed", "created_at": "2026-12-02T09:00:00+00:00",
              "summary": {annulation_depot.CLE_PHOTO: {"company_id": SOCIETE_A}}}
    assert annulation_depot.annulabilite(recent, [ancien, recent]) == (True, None)
    annulable, raison = annulation_depot.annulabilite(ancien, [ancien, recent])
    assert annulable is False and "Annulez d'abord celui du 02/12/2026 à 10h00, puis celui-ci." in raison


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


def test_lot_sans_photo_refuse_avec_la_raison(base, comptes, monkeypatch):
    """Point 8 : plus de repli « remettre vierge » sans photo."""
    lot = _deposer(base, comptes, monkeypatch)
    del base.ligne("dsn_import_batches", id=lot)["summary"][annulation_depot.CLE_PHOTO]
    avant = _etat(base)
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False
    assert "validé avant le 02/12" in apercu["refus"] and "Contactez l'équipe Martine" in apercu["refus"]
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    with pytest.raises(AnnulationRefusee):
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert _etat(base) == avant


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
    with patch.object(annulation_depot.repo, "lire_le_lot", return_value=None):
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


# --- Relecture du 02/12 au soir --------------------------------------------------------


def test_un_salarie_cree_a_la_main_apres_le_depot_refuse_l_annulation_et_est_nomme(
    base, comptes, monkeypatch
):
    """Point 1 (bloquant) : créé à la main sans e-mail, il a lui aussi une adresse
    technique @dsn-import ; il n'est pas du lot, l'annulation ne le prend pas."""
    lot = _deposer(base, comptes, monkeypatch)
    base.tables["employees"].append(
        {"id": "e-main", "user_id": "e-main", "company_id": SOCIETE_A, "first_name": "Marc",
         "last_name": "MANUEL", "employee_folder_name": "MANUEL_Marc"}
    )
    base.tables["user_company_accesses"].append(
        {"id": "acc-main", "user_id": "e-main", "company_id": SOCIETE_A, "role": "collaborateur"}
    )
    comptes.emails["e-main"] = "import.manuel@dsn-import.eywai.fr"
    avant = _etat(base)
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False
    assert "1 salarié(s) de la société ne viennent pas de ce dépôt (Marc MANUEL)" in apercu["refus"]
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    with pytest.raises(AnnulationRefusee):
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert _etat(base) == avant
    assert "e-main" in comptes.emails


def test_l_apercu_donne_le_decompte_par_table_de_ce_qui_sera_retire(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    lignes = apercu["lignes_a_retirer"]
    assert lignes["employees"] == 2
    assert lignes["company_collective_agreements"] == 1
    assert lignes["employee_schedules"] >= 2
    assert "company_leave_settings" not in lignes  # réglage d'avant le dépôt
    assert "user_company_accesses" not in lignes and "audit_logs" not in lignes


def test_une_table_illisible_a_la_photo_refuse_la_validation(base, comptes, monkeypatch):
    """Point 2 : relue une fois, puis refus ; rien n'est importé."""
    from app.modules.dsn_import.application.perimetre import ImportRefuse
    from app.modules.dsn_import.infrastructure import repository

    original = repository.ids_des_lignes

    def illisible(table, company_id):
        if table == "notifications":
            raise RuntimeError("délai dépassé")
        return original(table, company_id)

    monkeypatch.setattr(repository, "ids_des_lignes", illisible)
    with pytest.raises(ImportRefuse) as refus:
        _deposer(base, comptes, monkeypatch)
    assert "n'a pas pu lire l'état de la société avant le dépôt" in refus.value.message
    assert "Rien n'a été importé" in refus.value.message
    societe = base.ligne("companies", id=SOCIETE_A)
    assert societe["company_name"] == NOM_VIERGE and societe["siret"] is None
    assert base.lignes("employees", company_id=SOCIETE_A) == []


def test_une_table_illisible_une_fois_est_relue(base, comptes, monkeypatch):
    from app.modules.dsn_import.infrastructure import repository

    original = repository.ids_des_lignes
    deja: set[str] = set()

    def une_fois(table, company_id):
        if table == "notifications" and table not in deja:
            deja.add(table)
            raise RuntimeError("délai dépassé")
        return original(table, company_id)

    monkeypatch.setattr(repository, "ids_des_lignes", une_fois)
    lot = _deposer(base, comptes, monkeypatch)
    photo = base.ligne("dsn_import_batches", id=lot)["summary"][annulation_depot.CLE_PHOTO]
    assert "notifications" in photo["tables_lues"]


def test_une_societe_illisible_a_la_photo_refuse_la_validation(base, monkeypatch):
    """Point 11."""
    from app.modules.dsn_import.application import commit
    from app.modules.dsn_import.application.perimetre import ImportRefuse

    monkeypatch.setattr(commit.repo, "find_company_by_id", lambda _cid: None)
    with pytest.raises(ImportRefuse) as refus:
        commit._photo_avant_depot(SOCIETE_A)
    assert "société illisible" in refus.value.message


def test_un_lot_illisible_n_efface_jamais_son_resume(base, comptes, monkeypatch):
    """Point 3 : la marque ne s'écrit que sur une relecture réussie, clé `annulation` seule."""
    from app.modules.dsn_import.infrastructure import repository

    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    original = repository.lire_le_lot
    appels = {"n": 0}

    def panne_a_la_fin(batch_id):
        appels["n"] += 1
        # Lot (1), puis une relecture avant chaque étape (2 à 6) ; la relecture de fin tombe.
        if appels["n"] >= 7:
            raise RuntimeError("base injoignable")
        return original(batch_id)

    monkeypatch.setattr(repository, "lire_le_lot", panne_a_la_fin)
    with pytest.raises(AnnulationInterrompue) as arret:
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert "historique" in arret.value.message
    summary = base.ligne("dsn_import_batches", id=lot)["summary"]
    assert summary[annulation_depot.CLE_PHOTO]["company_id"] == SOCIETE_A
    assert summary["commit_report"]["societe_remplie"]["company_id"] == SOCIETE_A
    assert summary["annulation"]["etat"] == "en_cours" and summary["annulation"]["etape"] == "identite"
    # Un lot illisible d'emblée : refus, rien n'est écrit.
    monkeypatch.setattr(repository, "lire_le_lot", lambda _b: (_ for _ in ()).throw(RuntimeError("x")))
    with pytest.raises(AnnulationRefusee) as refus:
        annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert "n'a pas pu lire ce dépôt" in refus.value.message


def test_un_bulletin_apparu_juste_avant_les_fiches_ne_retire_rien(base, comptes, monkeypatch):
    """Point 4 : les fiches passent en premier, la garde juste avant ; rien ne part."""
    from app.modules.dsn_import.infrastructure import repository

    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    original = repository.lignes_de_paie
    appels = {"n": 0}

    def bulletin_au_troisieme_appel(company_id):
        appels["n"] += 1
        lignes = original(company_id)
        if appels["n"] >= 3:  # examen, première garde, puis la garde des fiches
            lignes["payslips"] = 1
        return lignes

    monkeypatch.setattr(repository, "lignes_de_paie", bulletin_au_troisieme_appel)
    avant = {k: v for k, v in _etat(base).items() if k != "dsn_import_batches"}
    with pytest.raises(AnnulationRefusee) as refus:
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert "bulletin" in refus.value.message and "Rien n'a été retiré" in refus.value.message
    assert {k: v for k, v in _etat(base).items() if k != "dsn_import_batches"} == avant
    assert "annulation" not in base.ligne("dsn_import_batches", id=lot)["summary"]


def test_un_arret_en_route_dit_ce_qui_est_retire_et_que_relancer_finit(base, comptes, monkeypatch):
    """Points 3 et 7 : une fiche bloquée au premier tour, d'autres lignes parties, puis
    un bulletin : jamais « rien n'a été retiré » ; ce qui l'a été, et « Relancez »."""
    from app.modules.dsn_import.infrastructure import repository

    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    retirer, paie = repository.retirer_les_lignes, repository.lignes_de_paie
    essais = {"fiches": 0, "paie": 0}

    def fiches_bloquees_une_fois(table, company_id, ids):
        if table == "employees" and not essais["fiches"]:
            essais["fiches"] += 1
            raise RuntimeError("violates foreign key constraint")
        return retirer(table, company_id, ids)

    def bulletin_au_quatrieme_appel(company_id):
        essais["paie"] += 1
        lignes = paie(company_id)
        if essais["paie"] >= 4:  # examen, garde, fiches (1er tour), fiches (2e tour)
            lignes["payslips"] = 1
        return lignes

    monkeypatch.setattr(repository, "retirer_les_lignes", fiches_bloquees_une_fois)
    monkeypatch.setattr(repository, "lignes_de_paie", bulletin_au_quatrieme_appel)
    with pytest.raises(AnnulationRefusee) as refus:
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    message = refus.value.message
    assert "Rien n'a été retiré" not in message and "rien n'a été retiré" not in message
    assert "déjà retiré des données de la société" in message and "Relancez" in message
    marque = base.ligne("dsn_import_batches", id=lot)["summary"]["annulation"]
    assert marque["etat"] == "interrompue" and marque["message"] == message
    assert len(base.lignes("employees", company_id=SOCIETE_A)) == 2
    # L'aperçu le redit, et le refus de paie ne prétend pas que rien n'est parti.
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["annulation_en_suspens"] == message
    assert apercu["possible"] is False and "Rien n'a été retiré" not in apercu["refus"]
    assert "Cette annulation a déjà retiré" in apercu["refus"] and "relancez" in apercu["refus"]


def test_un_refus_a_la_premiere_garde_laisse_le_lot_comme_avant(base, comptes, monkeypatch):
    """Point 7 : rien n'est retiré, la marque « en cours » est effacée."""
    from app.modules.dsn_import.infrastructure import repository

    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    original = repository.lignes_de_paie
    appels = {"n": 0}

    def bulletin_au_deuxieme_appel(company_id):
        appels["n"] += 1
        lignes = original(company_id)
        if appels["n"] >= 2:
            lignes["payslips"] = 1
        return lignes

    monkeypatch.setattr(repository, "lignes_de_paie", bulletin_au_deuxieme_appel)
    avant = {k: v for k, v in _etat(base).items() if k != "dsn_import_batches"}
    with pytest.raises(AnnulationRefusee):
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    lot_ = base.ligne("dsn_import_batches", id=lot)
    assert "annulation" not in lot_["summary"] and lot_["status"] == "committed"
    assert {k: v for k, v in _etat(base).items() if k != "dsn_import_batches"} == avant


def test_deux_annulations_simultanees_la_seconde_est_refusee(base, comptes, monkeypatch):
    """Point 6 : le passage « en cours » est conditionnel à l'état lu."""
    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    original = annulation_depot.examiner

    def l_autre_passe_entre_temps(batch, perimetre=None, **k):
        examen = original(batch, perimetre, **k)
        ligne = base.ligne("dsn_import_batches", id=lot)
        ligne["summary"] = {**ligne["summary"], "annulation": {"etat": "en_cours", "jeton": "autre"}}
        ligne["updated_at"] = "2026-12-02T21:00:00+00:00"
        return examen

    monkeypatch.setattr(annulation_depot, "examiner", l_autre_passe_entre_temps)
    avant = {k: v for k, v in _etat(base).items() if k != "dsn_import_batches"}
    with pytest.raises(AnnulationRefusee) as refus:
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert "Une autre annulation de ce dépôt vient de commencer" in refus.value.message
    assert base.ligne("dsn_import_batches", id=lot)["summary"]["annulation"]["jeton"] == "autre"
    assert {k: v for k, v in _etat(base).items() if k != "dsn_import_batches"} == avant


def test_une_equipe_qui_porte_les_droits_d_un_compte_garde_reste(base, comptes, monkeypatch):
    """Point 9 : retirer l'équipe emporterait les droits d'équipe de la collègue."""
    lot = _deposer(base, comptes, monkeypatch)
    base.tables.setdefault("teams", []).extend(
        [{"id": "equipe-droits", "company_id": SOCIETE_A}, {"id": "equipe-vide", "company_id": SOCIETE_A}]
    )
    base.tables.setdefault("user_permission_team_scopes", []).append(
        {"id": "portee-1", "company_id": SOCIETE_A, "team_id": "equipe-droits", "user_permission_id": "perm-col"}
    )
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["equipes_gardees"] == 1 and apercu["lignes_a_retirer"]["teams"] == 1
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    resultat = annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert [t["id"] for t in base.lignes("teams", company_id=SOCIETE_A)] == ["equipe-droits"]
    assert base.lignes("user_permission_team_scopes", id="portee-1")
    assert resultat["equipes_gardees"] == 1 and "équipe(s) gardée(s)" in resultat["message"]


def test_les_acces_gardes_ne_comptent_que_les_vrais_comptes(base, comptes, monkeypatch):
    """Point 10 : un compte technique resté sans fiche n'est pas un « accès gardé »."""
    lot = _deposer(base, comptes, monkeypatch)
    base.tables["user_company_accesses"].append(
        {"id": "acc-orphelin", "user_id": "orphelin", "company_id": SOCIETE_A, "role": "collaborateur"}
    )
    comptes.emails["orphelin"] = "import.orphelin@dsn-import.eywai.fr"
    assert annulation_depot.apercu(lot, perimetre=_perimetre_rh())["acces_gardes"] == 2


@pytest.mark.parametrize(
    ("lot", "annulable", "raison"),
    [
        ({"status": "committed", "summary": {annulation_depot.CLE_PHOTO: {"company_id": SOCIETE_A}}}, True, None),
        ({"status": "previewed", "summary": {}}, False, None),
        # Un ancien dépôt sans photo : aucune raison affichée aux clients (point 7).
        ({"status": "committed", "summary": {"commit_report": {"societe_remplie": {"company_id": SOCIETE_A}}}},
         False, None),
        ({"status": "committed", "summary": {"commit_report": {"companies": {SIRET_C: SOCIETE_A}}}},
         False, None),
        ({"status": "committing", "updated_at": "MAINTENANT",
          "summary": {annulation_depot.CLE_PHOTO: {"company_id": SOCIETE_A}}}, False, "validation de ce dépôt est en cours"),
        ({"status": "committing", "updated_at": "IL_Y_A_UNE_HEURE",
          "summary": {annulation_depot.CLE_PHOTO: {"company_id": SOCIETE_A}}}, True, None),
        ({"status": "committing", "updated_at": "IL_Y_A_UNE_HEURE", "summary": {}}, False, None),
        ({"status": "failed", "summary": {annulation_depot.CLE_PHOTO: {"company_id": SOCIETE_A}}}, True, None),
        ({"status": "failed", "summary": {"annulation": {"etat": "faite"},
                                          annulation_depot.CLE_PHOTO: {"company_id": SOCIETE_A}}}, False, None),
    ],
)
def test_le_serveur_dit_si_un_lot_s_annule(lot, annulable, raison):
    """Point 5 : l'écran ne devine plus ; une validation bloquée 30 minutes s'annule
    si elle a sa photo."""
    maintenant = datetime.now(timezone.utc)
    instants = {"MAINTENANT": maintenant, "IL_Y_A_UNE_HEURE": maintenant - timedelta(hours=1)}
    lot = {"id": "l", "created_at": "2026-12-02T08:00:00+00:00", **lot}
    if lot.get("updated_at") in instants:
        lot["updated_at"] = instants[lot["updated_at"]].isoformat()
    resultat = annulation_depot.annulabilite(lot, [lot])
    assert resultat[0] is annulable
    assert (resultat[1] is None) if raison is None else (raison in resultat[1])


# --- Seconde relecture du 02/12 ------------------------------------------------------


def test_l_apercu_annonce_en_clair_ce_qui_a_ete_cree_apres_le_depot(base, comptes, monkeypatch):
    """Point 1 (décision d'Alexandre) : les réglages créés après le dépôt partent
    aussi ; l'aperçu le dit en clair, sans nom de table, avec un repli lisible."""
    lot = _deposer(base, comptes, monkeypatch)
    ajouts = {
        "company_services": 2,
        "document_templates": 1,
        "company_net_entreprises_config": 1,
        "company_cet_settings": 1,  # sans libellé : repli
        "legal_obligation_overrides": 2,  # sans libellé : repli
    }
    for table, n in ajouts.items():
        base.tables.setdefault(table, []).extend(
            {"id": f"{table}-{i}", "company_id": SOCIETE_A} for i in range(n)
        )
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["crees_apres"] == [
        "2 services", "les réglages Net-Entreprises", "1 modèle de document", "3 autres réglages",
    ]
    assert "la convention collective" in apercu["donnees_dsn"]
    assert "les totaux DSN d'un mois" in apercu["donnees_dsn"]
    texte = " ".join(apercu["crees_apres"] + apercu["donnees_dsn"])
    assert "_" not in texte  # aucun nom de table
    # Et l'annulation les retire bien.
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    for table in ajouts:
        assert base.lignes(table, company_id=SOCIETE_A) == [], table


def test_ordre_les_fiches_d_abord_puis_la_reprise_puis_les_fichiers(base, comptes, monkeypatch):
    """Point 2 : chemins des fichiers lus avant toute écriture ; fiches, puis reprise de
    la paie, puis fichiers."""
    from app.modules.dsn_import.infrastructure import repository

    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    journal: list[str] = []
    for nom_fn in ("fichiers_du_dossier", "retirer_les_lignes", "retirer_les_fichiers"):
        original = getattr(repository, nom_fn)

        def espion(*a, _f=original, _n=nom_fn, **k):
            journal.append(f"{_n}:{a[0]}" if _n == "retirer_les_lignes" else _n)
            return _f(*a, **k)

        monkeypatch.setattr(repository, nom_fn, espion)
    annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    ecritures = [e for e in journal if not e.startswith("fichiers_du_dossier")]
    assert ecritures[0] == "retirer_les_lignes:employees"
    assert journal.index("retirer_les_lignes:employees") > max(
        i for i, e in enumerate(journal) if e == "fichiers_du_dossier"
    )
    assert journal.index("retirer_les_lignes:company_payroll_takeover") > journal.index("retirer_les_lignes:employees")
    assert journal.index("retirer_les_fichiers") > journal.index("retirer_les_lignes:company_payroll_takeover")


def test_un_bulletin_en_cours_de_generation_refuse_l_annulation(base, comptes, monkeypatch):
    """Point 2 : verrou de génération actif pour un salarié du lot ; expiré, il ne compte pas."""
    lot = _deposer(base, comptes, monkeypatch)
    salarie = base.lignes("employees", company_id=SOCIETE_A)[0]["id"]
    expire = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    base.tables.setdefault("payslip_generation_locks", []).append(
        {"employee_id": salarie, "year": 2026, "month": 11, "locked_until": expire}
    )
    assert annulation_depot.apercu(lot, perimetre=_perimetre_rh())["possible"] is True
    base.tables["payslip_generation_locks"][0]["locked_until"] = (
        datetime.now(timezone.utc) + timedelta(minutes=1)
    ).isoformat()
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False and "en cours de génération" in apercu["refus"]


def test_une_lecture_ratee_des_elements_ne_fait_pas_passer_le_depot_pour_des_saisies(
    base, comptes, monkeypatch
):
    """Point 4 : les éléments du lot se lisent strictement."""
    from app.modules.dsn_import.infrastructure import repository

    lot = _deposer(base, comptes, monkeypatch)
    monkeypatch.setattr(repository, "elements_du_lot", lambda _b: (_ for _ in ()).throw(RuntimeError("délai")))
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False
    assert "n'a pas pu lire les salariés de la société ou ceux du dépôt" in apercu["refus"]
    assert "ne viennent pas de ce dépôt" not in apercu["refus"]


def test_l_echec_d_une_validation_n_ecrase_jamais_le_resume(base, monkeypatch):
    """Mineur 6 : `run_commit` n'écrit que `commit_report`, sur une relecture stricte."""
    from app.modules.dsn_import.infrastructure import repository

    base.tables["dsn_import_batches"].append(
        {"id": "lot-x", "status": "committing", "uploaded_by": RH,
         "summary": {annulation_depot.CLE_PHOTO: {"company_id": SOCIETE_A}, "import_mode": "onboarding"}}
    )
    monkeypatch.setattr(service, "commit_batch", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("panne")))
    service.run_commit("lot-x")
    ligne = base.ligne("dsn_import_batches", id="lot-x")
    assert ligne["status"] == "failed"
    assert ligne["summary"][annulation_depot.CLE_PHOTO] == {"company_id": SOCIETE_A}
    assert ligne["summary"]["commit_report"]["errors"]
    # Lot illisible après l'échec : seul le statut s'écrit, le résumé reste.
    ligne["status"] = "committing"
    monkeypatch.setattr(repository, "lire_le_lot", lambda _b: (_ for _ in ()).throw(RuntimeError("base")))
    service.run_commit("lot-x")
    ligne = base.ligne("dsn_import_batches", id="lot-x")
    assert ligne["status"] == "failed" and ligne["summary"][annulation_depot.CLE_PHOTO] == {"company_id": SOCIETE_A}


def test_un_compte_active_pendant_l_annulation_est_garde(base, comptes, monkeypatch):
    """Mineur 9 : l'adresse est relue juste avant de supprimer le compte."""
    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    un = base.lignes("employees", company_id=SOCIETE_A)[0]["user_id"]
    original = annulation_depot.examiner

    def activation_entre_temps(batch, perimetre=None, **k):
        examen = original(batch, perimetre, **k)
        comptes.emails[un] = "salarie@exemple-fictif.fr"
        return examen

    monkeypatch.setattr(annulation_depot, "examiner", activation_entre_temps)
    resultat = annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert resultat["comptes_retires"] == 1 and resultat["comptes_gardes_adresse_reelle"] == 1
    assert un in comptes.emails and base.lignes("profiles", id=un)
    assert "activé(s) à une vraie adresse" in resultat["message"]


def test_l_ordre_se_juge_sur_la_date_de_validation():
    """Mineur 5 : déposé avant, validé après, c'est lui le plus récent."""
    a = {"id": "a", "status": "committed", "created_at": "2026-12-02T08:00:00+00:00",
         "summary": {annulation_depot.CLE_PHOTO: {"company_id": SOCIETE_A}, "valide_le": "2026-12-02T12:00:00+00:00"}}
    b = {"id": "b", "status": "committed", "created_at": "2026-12-02T09:00:00+00:00",
         "summary": {annulation_depot.CLE_PHOTO: {"company_id": SOCIETE_A}, "valide_le": "2026-12-02T10:00:00+00:00"}}
    assert annulation_depot.annulabilite(a, [a, b]) == (True, None)
    assert annulation_depot.annulabilite(b, [a, b])[0] is False


def test_un_lot_dont_l_annulation_a_rendu_l_identite_ne_bloque_plus(base, comptes, monkeypatch):
    """Mineur 5 : il ne compte plus parmi les dépôts plus anciens."""
    lot = _deposer(base, comptes, monkeypatch)
    ancien = {"id": "lot-ancien", "status": "committed", "uploaded_by": RH, "created_at": "2026-12-01T08:00:00+00:00",
              "summary": {"target_company_id": SOCIETE_A, "valide_le": "2026-12-01T08:05:00+00:00",
                          "annulation": {"etat": "interrompue", "identite_rendue": False}}}
    base.tables["dsn_import_batches"].append(ancien)
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False and "Un dépôt plus ancien" in apercu["refus"]
    ancien["summary"]["annulation"]["identite_rendue"] = True
    assert annulation_depot.apercu(lot, perimetre=_perimetre_rh())["possible"] is True


def test_un_nouveau_depot_efface_les_vieux_cumuls_du_disque(base, comptes, disque, monkeypatch):
    """Mineur 8 : un dépôt annulé sur une autre instance a pu laisser des cumuls ;
    le dépôt suivant dans une société vierge les efface avant d'écrire (sauf
    dossier d'un homonyme d'une autre société)."""
    for dossier in ("FICTIF_Anne", "EXEMPLE_Paul"):
        (disque / dossier / "cumuls").mkdir(parents=True)
        (disque / dossier / "cumuls" / "12.json").write_text("{}")
    base.tables["employees"].append({"id": "homonyme", "company_id": SOCIETE_B, "employee_folder_name": "EXEMPLE_Paul"})
    lot = _deposer(base, comptes, monkeypatch)
    assert not (disque / "FICTIF_Anne" / "cumuls" / "12.json").exists()
    assert (disque / "EXEMPLE_Paul" / "cumuls" / "12.json").exists()
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    resultat = annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert "Un nouveau dépôt peut être fait tout de suite." in resultat["message"]


# --- Troisième relecture du 02/12 ----------------------------------------------------


def test_la_relance_retrouve_les_fichiers_lus_avant_l_arret(base, comptes, monkeypatch):
    """Point 1 : arrêtée à l'étape des fichiers, les fiches et leurs lignes sont déjà
    parties ; la relance retrouve les chemins notés au départ (attestation de sortie)."""
    from app.modules.dsn_import.infrastructure import repository

    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    salarie = base.lignes("employees", company_id=SOCIETE_A)[0]["id"]
    base.tables.setdefault("exit_documents", []).append(
        {"id": "attestation-1", "company_id": SOCIETE_A, "employee_id": salarie,
         "storage_path": f"{SOCIETE_A}/sorties/attestation.pdf"}
    )
    comptes.fichiers.setdefault("exit_documents", set()).add(f"{SOCIETE_A}/sorties/attestation.pdf")
    original = repository.retirer_les_fichiers
    monkeypatch.setattr(repository, "retirer_les_fichiers", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("stockage")))
    with pytest.raises(AnnulationInterrompue) as arret:
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert "fichiers" in arret.value.message and "Relancez" in arret.value.message
    assert base.lignes("exit_documents", company_id=SOCIETE_A) == []  # la ligne est partie
    marque = base.ligne("dsn_import_batches", id=lot)["summary"]["annulation"]
    assert f"{SOCIETE_A}/sorties/attestation.pdf" in marque["a_retirer"]["fichiers"]["exit_documents"]
    monkeypatch.setattr(repository, "retirer_les_fichiers", original)
    annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert comptes.fichiers["exit_documents"] == set()
    assert comptes.fichiers["creation_compte"] == set()


def test_un_en_cours_abandonne_est_une_annulation_interrompue(base, comptes, monkeypatch, client):
    """Point 2 : un serveur coupé en route laisse « en cours » ; après 15 minutes, c'est
    une annulation interrompue, au serveur comme à l'écran, avec ce qui est déjà retiré."""
    lot = _deposer(base, comptes, monkeypatch)
    vieux = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat()
    base.ligne("dsn_import_batches", id=lot)["summary"]["annulation"] = {
        "etat": "en_cours", "debut": vieux, "depuis": vieux, "etape": "fichiers",
        "deja_retire": ["les salariés du dépôt et leurs données"],
    }
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is True
    assert "serveur interrompu" in apercu["annulation_en_suspens"]
    assert "une partie des fichiers du dépôt" in apercu["annulation_en_suspens"]
    with patch.object(service, "list_batches", return_value=[dict(l) for l in base.tables["dsn_import_batches"]]):
        lots = {b["id"]: b for b in client(_compte()).get("/api/dsn-import/batches").json()["batches"]}
    assert lots[lot]["annulable"] is True and "serveur interrompu" in lots[lot]["annulation_en_suspens"]
    assert "a_retirer" not in lots[lot]["summary"]["annulation"]
    # Un refus ne prétend jamais que rien n'est parti.
    base.tables["payslips"].append({"id": "b1", "company_id": SOCIETE_A})
    refus = annulation_depot.apercu(lot, perimetre=_perimetre_rh())["refus"]
    assert "Rien n'a été retiré" not in refus and "Cette annulation a déjà retiré" in refus
    # Encore récent : « en cours », pas de bouton.
    base.tables["payslips"].clear()
    recent = datetime.now(timezone.utc).isoformat()
    base.ligne("dsn_import_batches", id=lot)["summary"]["annulation"].update(debut=recent, depuis=recent)
    assert annulation_depot.annulabilite(base.ligne("dsn_import_batches", id=lot), [])[0] is False
    assert annulation_depot.phrase_en_suspens(base.ligne("dsn_import_batches", id=lot)) == "Annulation en cours…"


def test_un_arret_dont_la_marque_ne_s_ecrit_pas_dit_quand_meme_pourquoi(base, comptes, monkeypatch):
    """Point 2 : `arret()` protégé ; le refus arrive à l'écran même si la marque échoue."""
    from app.modules.dsn_import.infrastructure import repository

    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    retirer, paie = repository.retirer_les_lignes, repository.lignes_de_paie
    essais = {"fiches": 0, "paie": 0}

    def fiches_bloquees_une_fois(table, company_id, ids):
        if table == "employees" and not essais["fiches"]:
            essais["fiches"] += 1
            raise RuntimeError("violates foreign key constraint")
        return retirer(table, company_id, ids)

    def bulletin_au_quatrieme_appel(company_id):
        essais["paie"] += 1
        lignes = paie(company_id)
        if essais["paie"] >= 4:
            lignes["payslips"] = 1
        return lignes

    original = annulation_depot._marquer

    def marque_impossible(batch_id, annulation, **champs):
        if (annulation or {}).get("etat") == "interrompue":
            raise RuntimeError("base injoignable")
        return original(batch_id, annulation, **champs)

    monkeypatch.setattr(repository, "retirer_les_lignes", fiches_bloquees_une_fois)
    monkeypatch.setattr(repository, "lignes_de_paie", bulletin_au_quatrieme_appel)
    monkeypatch.setattr(annulation_depot, "_marquer", marque_impossible)
    with pytest.raises(AnnulationRefusee) as refus:
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert "bulletin" in refus.value.message and "Relancez" in refus.value.message


def test_seuls_les_reglages_du_depot_sont_rendus(base, comptes, monkeypatch):
    """Point 3 : `settings.dsn_import` rendu ; un réglage changé après le dépôt reste."""
    lot = _deposer(base, comptes, monkeypatch)
    societe = base.ligne("companies", id=SOCIETE_A)
    societe["settings"] = {**(societe.get("settings") or {}), "dsn_import": {"organismes": ["urssaf"]},
                           "jour_de_paiement": 5}
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["reglages_gardes"] == 1
    resultat = annulation_depot.annuler(
        lot, confirmation=societe["company_name"], perimetre=_perimetre_rh(), user_id=RH
    )
    assert base.ligne("companies", id=SOCIETE_A)["settings"] == {"jour_de_paiement": 5}
    assert "1 réglage(s) de la société changé(s) après le dépôt" in resultat["message"]


def test_les_fichiers_des_salaries_ne_restent_pas_orphelins(base, comptes, monkeypatch):
    """Point 4 : contrats, pièces d'identité, documents de salariés, justificatifs
    d'absence, documents générés (PDF et Word)."""
    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    s = base.lignes("employees", company_id=SOCIETE_A)[0]["id"]
    lignes = {
        "contracts": {"file_path": f"{SOCIETE_A}/{s}/contrat.pdf"},
        "employee_documents": {"storage_path": f"employees/{s}/documents/attestation.pdf"},
        "absence_request_justificatifs": {"storage_path": f"{s}/justificatif.pdf"},
        "generated_documents": {"file_url": f"{SOCIETE_A}/doc.pdf", "docx_file_url": f"{SOCIETE_A}/doc.docx"},
    }
    for table, chemins in lignes.items():
        base.tables.setdefault(table, []).append({"id": f"{table}-1", "company_id": SOCIETE_A, "employee_id": s, **chemins})
    stockage = {
        "contracts": {f"{SOCIETE_A}/{s}/contrat.pdf"},
        "piece_identite": {f"{SOCIETE_A}/{s}/piece.pdf"},
        "exit_documents": {f"employees/{s}/documents/attestation.pdf"},
        "leave_attachments": {f"{s}/justificatif.pdf"},
        "generated_documents": {f"{SOCIETE_A}/doc.pdf", f"{SOCIETE_A}/doc.docx"},
    }
    for bucket, chemins in stockage.items():
        comptes.fichiers.setdefault(bucket, set()).update(chemins)
    annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    for bucket in stockage:
        assert comptes.fichiers[bucket] == set(), bucket


def test_salaries_journaux_et_comptes_vraiment_supprimes(base, comptes, monkeypatch):
    """Mineur 5 : `employee_*` va avec les salariés, les journaux à part ; un compte
    qui a un accès ailleurs n'est pas compté parmi les comptes supprimés."""
    resultat = annulation_depot.ce_qui_sera_retire(
        {"employee_leave_adjustments": 3, "hr_deadline_reminder_logs": 4, "company_services": 1}
    )
    assert resultat == {"donnees_dsn": [], "crees_apres": ["1 service"], "journaux": 4}
    lot = _deposer(base, comptes, monkeypatch)
    un = base.lignes("employees", company_id=SOCIETE_A)[0]["user_id"]
    base.tables["user_company_accesses"].append({"id": "acc-ailleurs", "user_id": un, "company_id": SOCIETE_B})
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["comptes"] == 1 and apercu["comptes_gardes_ailleurs"] == 1


def test_identite_rendue_tient_compte_de_la_premiere_tentative(base, comptes, monkeypatch):
    """Mineur 6."""
    from app.modules.dsn_import.infrastructure import repository

    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    base.ligne("dsn_import_batches", id=lot)["summary"]["annulation"] = {
        "etat": "interrompue", "deja_retire": ["l'identité de la société"], "message": "arrêtée"
    }
    monkeypatch.setattr(repository, "retirer_les_lignes", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("panne")))
    with pytest.raises(AnnulationInterrompue):
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert base.ligne("dsn_import_batches", id=lot)["summary"]["annulation"]["identite_rendue"] is True


def test_un_echec_boeth_ne_fait_pas_sortir_la_fiche_du_lot(base, comptes, monkeypatch):
    """Mineur 7 : la fiche créée reste reconnue comme celle du lot."""
    from app.modules.dsn_import.application import boeth_import

    monkeypatch.setattr(
        boeth_import, "apply_dsn_boeth_on_commit", lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("boeth"))
    )
    lot = _deposer(base, comptes, monkeypatch)
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is True and apercu["salaries"] == 2
    rapport = base.ligne("dsn_import_batches", id=lot)["summary"]["commit_report"]
    assert any(w.get("type") == "boeth_conflict" for w in rapport["warnings"])


# --- Brouillons et sociétés de test (02/12 au soir) ------------------------------------


def _brouillons(base: BaseEnMemoire, n: int = 3) -> list[str]:
    salaries = [s["id"] for s in base.lignes("employees", company_id=SOCIETE_A)]
    ids = [f"brouillon-{i}" for i in range(n)]
    base.tables.setdefault("payslips", []).extend(
        {"id": b, "company_id": SOCIETE_A, "employee_id": salaries[i % len(salaries)], "status": "brouillon",
         "year": 2026, "month": 2}
        for i, b in enumerate(ids)
    )
    return ids


def test_annuler_un_depot_avec_des_brouillons_les_supprime_et_les_annonce(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    _brouillons(base, 3)
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is True and apercu["refus"] is None
    assert apercu["brouillons"] == 3 and apercu["reinitialisable"] is False
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    resultat = annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert base.lignes("payslips", company_id=SOCIETE_A) == []
    assert base.lignes("employees", company_id=SOCIETE_A) == []
    assert resultat["brouillons_retires"] == 3 and resultat["vierge"] is True
    assert "3 bulletin(s) en brouillon" in resultat["message"]
    assert base.ligne("companies", id=SOCIETE_A)["company_name"] == NOM_VIERGE


def test_refus_maintenu_pour_un_bulletin_valide_dans_une_societe_non_marquee(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    _brouillons(base, 2)
    salarie = base.lignes("employees", company_id=SOCIETE_A)[0]["id"]
    base.tables["payslips"].append(
        {"id": "valide-1", "company_id": SOCIETE_A, "employee_id": salarie, "status": "valide"}
    )
    avant = _etat(base)
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False and apercu["reinitialisable"] is False
    assert "1 bulletin(s) de paie validé(s) ou remis" in apercu["refus"]
    assert "on ne défait jamais une paie" in apercu["refus"] and "Réinitialiser" not in apercu["refus"]
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    with pytest.raises(AnnulationRefusee) as refus:
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert "validé(s) ou remis" in refus.value.message
    assert _etat(base) == avant  # ni les brouillons, ni le bulletin validé, ni le lot


def test_dans_une_societe_de_test_le_refus_propose_de_reinitialiser(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    base.ligne("companies", id=SOCIETE_A)["societe_de_test"] = True
    base.tables.setdefault("dsn_transmissions", []).append({"id": "dsn-1", "company_id": SOCIETE_A})
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False and apercu["reinitialisable"] is True
    assert "DSN a été préparée ou envoyée" in apercu["refus"]
    assert apercu["refus"].endswith(annulation_depot.PROPOSE_DE_REINITIALISER)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    with pytest.raises(AnnulationRefusee) as refus:
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert "Réinitialiser cette société de test" in refus.value.message


def test_un_brouillon_valide_pendant_l_annulation_reste_et_arrete_tout(base, comptes, monkeypatch):
    """Juste avant les fiches : un brouillon validé entre l'aperçu et son retrait
    n'est pas retiré, et la garde des fiches refuse (un bulletin validé est un
    document du salarié)."""
    from app.modules.dsn_import.infrastructure import repository

    lot = _deposer(base, comptes, monkeypatch)
    ids = _brouillons(base, 3)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    original = repository.retirer_les_brouillons

    def validation_juste_avant(company_id, a_retirer):
        base.ligne("payslips", id=ids[0])["status"] = "valide"
        return original(company_id, a_retirer)

    monkeypatch.setattr(repository, "retirer_les_brouillons", validation_juste_avant)
    with pytest.raises(AnnulationRefusee) as refus:
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    message = refus.value.message
    assert "validé(s) ou remis" in message and "déjà retiré les bulletins en brouillon" in message
    assert [b["id"] for b in base.lignes("payslips", company_id=SOCIETE_A)] == [ids[0]]
    assert len(base.lignes("employees", company_id=SOCIETE_A)) == 2  # les fiches n'ont pas bougé
    assert base.ligne("dsn_import_batches", id=lot)["summary"]["annulation"]["etat"] == "interrompue"


def test_un_brouillon_calcule_pendant_l_annulation_refuse(base, comptes, monkeypatch):
    """Un brouillon que l'aperçu n'a pas compté (calculé entre-temps) : refus, rien
    n'est retiré ; relancer le compte."""
    from app.modules.dsn_import.infrastructure import repository

    lot = _deposer(base, comptes, monkeypatch)
    nom = base.ligne("companies", id=SOCIETE_A)["company_name"]
    original = annulation_depot.examiner

    def calcule_apres_l_examen(*a, **k):
        examen = original(*a, **k)
        _brouillons(base, 1)
        return examen

    monkeypatch.setattr(annulation_depot, "examiner", calcule_apres_l_examen)
    with pytest.raises(AnnulationRefusee) as refus:
        annulation_depot.annuler(lot, confirmation=nom, perimetre=_perimetre_rh(), user_id=RH)
    assert "calculé(s) pendant l'annulation" in refus.value.message
    assert "Rien n'a été retiré" in refus.value.message
    assert len(base.lignes("employees", company_id=SOCIETE_A)) == 2
    assert repository.bulletins_de_la_societe(SOCIETE_A)


def test_un_brouillon_en_cours_de_calcul_refuse_l_annulation(base, comptes, monkeypatch):
    lot = _deposer(base, comptes, monkeypatch)
    _brouillons(base, 1)
    salarie = base.lignes("employees", company_id=SOCIETE_A)[0]["id"]
    base.tables.setdefault("payslip_generation_locks", []).append(
        {"employee_id": salarie, "locked_until": (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()}
    )
    apercu = annulation_depot.apercu(lot, perimetre=_perimetre_rh())
    assert apercu["possible"] is False and "en cours de génération" in apercu["refus"]
