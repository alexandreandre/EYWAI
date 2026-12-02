"""Import DSN par un RH ou un administrateur de société (E4, 30/11/2026).

Trois cas de SIRET (sa société, celle d'un autre client, inconnu), le
cloisonnement des lots, et le super admin inchangé. Base en mémoire, DSN
synthétiques, aucun nom réel.
"""

from __future__ import annotations

import sys
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.modules.dsn_import.application import service
from app.modules.dsn_import.application.perimetre import (
    ImportRefuse,
    PerimetreImport,
    lot_visible,
    perimetre_de_l_utilisateur,
)
from app.modules.users.schemas.responses import CompanyAccess, User
from tests.unit.base_en_memoire import BaseEnMemoire
from tests.unit.dsn_import.dsn_synthetique import (
    SIREN_A,
    SIREN_B,
    SIREN_C,
    SIRET_A,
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
SOCIETE_A = "c0000000-0000-0000-0000-00000000000a"  # celle du RH
SOCIETE_B = "c0000000-0000-0000-0000-00000000000b"  # celle d'un autre client
NOM_SOCIETE_B = "Concurrente Secrète SARL"


def _compte(*, role: str = "rh", super_admin: bool = False, lecture_seule: bool = False) -> User:
    return User(
        id=RH,
        email="rh@cabinet-fictif.fr",
        is_platform_admin=super_admin,
        accessible_companies=[
            CompanyAccess(
                company_id=SOCIETE_A,
                company_name="Société A",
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


@pytest.fixture
def base(monkeypatch) -> BaseEnMemoire:
    """Deux sociétés de deux clients ; les accès de la société A (le RH et une collègue)."""
    memoire = BaseEnMemoire(
        {
            "companies": [
                {"id": SOCIETE_A, "company_name": "Société A", "siret": SIRET_A, "siren": SIREN_A},
                {"id": SOCIETE_B, "company_name": NOM_SOCIETE_B, "siret": SIRET_B, "siren": SIREN_B},
            ],
            "user_company_accesses": [
                {"user_id": RH, "company_id": SOCIETE_A, "role": "rh", "is_primary": True,
                 "lecture_seule": False, "is_active": True},
                {"user_id": COLLEGUE, "company_id": SOCIETE_A, "role": "admin", "is_primary": True,
                 "lecture_seule": False, "is_active": True},
                {"user_id": AUTRE_CLIENT, "company_id": SOCIETE_B, "role": "admin", "is_primary": True,
                 "lecture_seule": False, "is_active": True},
            ],
            "employees": [],
            "dsn_import_batches": [],
            "dsn_import_items": [],
            "profiles": [
                {"id": RH, "first_name": "Rita", "last_name": "Fictive"},
                {"id": COLLEGUE, "first_name": "Colette", "last_name": "Exemple"},
            ],
            "payslips": [],
            "company_payroll_takeover": [],
            "employee_schedules": [],
        }
    )
    for module in list(sys.modules.values()):
        if module is not None and getattr(module, "get_supabase_admin_client", None) is not None:
            name = getattr(module, "__name__", "")
            if name.startswith("app."):
                monkeypatch.setattr(module, "get_supabase_admin_client", lambda: memoire, raising=False)
    memoire.brancher(monkeypatch)
    from app.modules.dsn_import.application import siren_lookup

    monkeypatch.setattr(siren_lookup, "lookup_company_name_by_siren", lambda _s: None)
    return memoire


def _fichier(siren: str, nic: str, nir13: str = "2900175000001") -> tuple[str, bytes]:
    salarie = Salarie(nir_fictif(nir13), "FICTIF", "Anne")
    return (f"dsn-{siren}.dsn", dsn(siren, nic, 2026, 1, [(salarie, Paie(brut=2000.0, net_fiscal=1560.0))]))


# --- Qui importe --------------------------------------------------------------


def test_le_perimetre_est_celui_des_societes_ou_il_est_rh_ou_admin():
    assert perimetre_de_l_utilisateur(_compte(role="rh")).societes == {SOCIETE_A}
    assert perimetre_de_l_utilisateur(_compte(role="admin")).societes == {SOCIETE_A}
    for role in ("collaborateur", "collaborateur_rh", "custom"):
        assert perimetre_de_l_utilisateur(_compte(role=role)) is None
    assert perimetre_de_l_utilisateur(_compte(lecture_seule=True)) is None
    admin = perimetre_de_l_utilisateur(_compte(role="collaborateur", super_admin=True))
    assert admin.super_admin and admin.couvre(SOCIETE_B)


# --- Les trois cas de SIRET ----------------------------------------------------


def test_siret_de_sa_societe_l_import_va_vers_elle(base):
    resultat = service.parse_and_stage(
        [_fichier(SIREN_A, "00010")], uploaded_by=RH, perimetre=_perimetre_rh()
    )
    lot = base.ligne("dsn_import_batches", id=resultat["batch_id"])
    assert lot["summary"]["sirets_resolus"] == {SIRET_A: SOCIETE_A}
    assert lot["summary"]["espace"] == "societe"
    assert lot["uploaded_by"] == RH


def test_siret_d_un_autre_client_refus_sans_rien_ecrire_ni_dire_son_nom(base):
    with pytest.raises(ImportRefuse) as refus:
        service.parse_and_stage(
            [_fichier(SIREN_B, "00019")], uploaded_by=RH, perimetre=_perimetre_rh()
        )
    assert "98 765 432 400019".replace(" ", "")[:3] in refus.value.message.replace(" ", "")
    assert NOM_SOCIETE_B not in refus.value.message
    assert "Concurrente" not in refus.value.message
    assert base.tables["dsn_import_batches"] == []
    assert base.tables["dsn_import_items"] == []


def test_siret_inconnu_la_societe_sera_creee(base):
    resultat = service.parse_and_stage(
        [_fichier(SIREN_C, "00011")], uploaded_by=RH, perimetre=_perimetre_rh()
    )
    lot = base.ligne("dsn_import_batches", id=resultat["batch_id"])
    assert lot["summary"]["sirets_resolus"] == {SIRET_C: None}
    # Pas de groupe pour un RH : l'élément « groupe » est écarté dès l'aperçu.
    groupes = [it for it in resultat["items"] if it["item_type"] == "group"]
    assert all(it["action"] == "skip" for it in groupes)


def test_le_super_admin_importe_comme_avant_vers_n_importe_quelle_societe(base):
    admin = perimetre_de_l_utilisateur(_compte(super_admin=True))
    resultat = service.parse_and_stage([_fichier(SIREN_B, "00019")], uploaded_by=RH, perimetre=admin)
    lot = base.ligne("dsn_import_batches", id=resultat["batch_id"])
    assert lot["summary"]["sirets_resolus"] == {SIRET_B: SOCIETE_B}
    assert lot["summary"]["espace"] == "super_admin"


def test_un_salarie_d_un_autre_client_au_meme_nir_n_est_ni_montre_ni_rattache(base):
    nir = nir_fictif("2900175000001")
    base.tables["employees"].append(
        {"id": "salarie-b", "company_id": SOCIETE_B, "nir": nir, "first_name": "Anne", "last_name": "FICTIF"}
    )
    resultat = service.parse_and_stage(
        [_fichier(SIREN_A, "00010")], uploaded_by=RH, perimetre=_perimetre_rh()
    )
    salarie = next(it for it in resultat["items"] if it["item_type"] == "employee")
    assert not salarie.get("is_existing")
    assert salarie.get("existing_company_name") is None
    assert NOM_SOCIETE_B not in repr(resultat)


# --- Validation : société créée, sans groupe, avec les accès de la société active --


def _lot_a_valider(base: BaseEnMemoire, siret: str, *, uploaded_by: str = RH) -> str:
    base.tables["dsn_import_batches"].append(
        {"id": "lot-1", "uploaded_by": uploaded_by, "status": "committing", "siren": siret[:9],
         "summary": {"import_mode": "onboarding", "espace": "societe", "sirets_resolus": {siret: None}},
         "preview": {}}
    )
    base.tables["dsn_import_items"] += [
        {"id": "i-g", "batch_id": "lot-1", "item_type": "group", "source_ref": f"group:{siret[:9]}",
         "action": "create", "mapped_payload": {"siren": siret[:9], "group_name": "Groupe fictif"}},
        {"id": "i-e", "batch_id": "lot-1", "item_type": "establishment", "source_ref": f"etab:{siret}",
         "action": "create", "mapped_payload": {"siret": siret, "siren": siret[:9],
                                                 "company_name": "Nouvelle société fictive"}},
    ]
    return "lot-1"


@pytest.fixture
def sans_effets_annexes(monkeypatch):
    from app.modules.dsn_import.application import commit

    monkeypatch.setattr(commit, "_bootstrap_leave_settings_for_companies", lambda *_a, **_k: None)
    monkeypatch.setattr(commit, "_mark_companies_dsn_transition", lambda *_a, **_k: None)


def test_siret_inconnu_societe_creee_sans_groupe_avec_les_acces_de_la_societe_active(
    base, sans_effets_annexes
):
    from app.modules.dsn_import.application.commit import commit_batch

    lot = _lot_a_valider(base, SIRET_C)
    rapport = commit_batch(lot, perimetre=_perimetre_rh())

    societe = base.ligne("companies", siret=SIRET_C)
    assert not societe.get("group_id")
    assert base.tables.get("company_groups", []) == []
    acces = {(a["user_id"], a["role"]) for a in base.lignes("user_company_accesses", company_id=societe["id"])}
    assert acces == {(RH, "rh"), (COLLEGUE, "admin")}
    assert all(not a["is_primary"] for a in base.lignes("user_company_accesses", company_id=societe["id"]))
    assert rapport["acces_copies"] == {societe["id"]: 2}


def test_validation_refusee_si_un_siret_corrige_vise_un_autre_client(base, sans_effets_annexes):
    from app.modules.dsn_import.application.commit import commit_batch

    lot = _lot_a_valider(base, SIRET_C)
    avant = [dict(c) for c in base.tables["companies"]]
    with pytest.raises(ImportRefuse):
        commit_batch(
            lot,
            payload_edits={f"etab:{SIRET_C}": {"siret": SIRET_B}},
            perimetre=_perimetre_rh(),
        )
    assert base.tables["companies"] == avant
    assert base.lignes("user_company_accesses", company_id=SOCIETE_B)[0]["user_id"] == AUTRE_CLIENT


def test_le_super_admin_valide_comme_avant_avec_un_groupe(base, sans_effets_annexes):
    from app.modules.dsn_import.application.commit import commit_batch

    lot = _lot_a_valider(base, SIRET_C)
    commit_batch(lot, perimetre=PerimetreImport(user_id=RH, super_admin=True))
    societe = base.ligne("companies", siret=SIRET_C)
    assert societe.get("group_id")  # le groupe du SIREN, comme avant
    assert base.lignes("user_company_accesses", company_id=societe["id"]) == []


# --- Cloisonnement des lots ----------------------------------------------------


def _lots(base: BaseEnMemoire) -> None:
    base.tables["dsn_import_batches"] += [
        {"id": "a-moi", "uploaded_by": RH, "siren": SIREN_C, "status": "previewed",
         "created_at": "2026-11-30T10:00:00",
         "summary": {"espace": "societe", "sirets_resolus": {SIRET_C: None}}},
        {"id": "de-ma-collegue", "uploaded_by": COLLEGUE, "siren": SIREN_A, "status": "committed",
         "created_at": "2026-11-29T10:00:00",
         "summary": {"espace": "societe", "sirets_resolus": {SIRET_A: SOCIETE_A},
                     "commit_report": {"companies": {SIRET_A: SOCIETE_A}}}},
        # Lu sans périmètre par l'équipe Martine : il peut nommer un autre client.
        {"id": "de-l-equipe-martine", "uploaded_by": "equipe-martine", "siren": SIREN_A,
         "status": "committed", "created_at": "2026-11-27T10:00:00",
         "summary": {"espace": "super_admin", "sirets_resolus": {SIRET_A: SOCIETE_A}}},
        {"id": "d-un-autre-client", "uploaded_by": AUTRE_CLIENT, "siren": SIREN_B, "status": "committed",
         "created_at": "2026-11-28T10:00:00",
         "summary": {"espace": "societe", "sirets_resolus": {SIRET_B: SOCIETE_B},
                     "commit_report": {"companies": {SIRET_B: SOCIETE_B}}}},
    ]


def test_le_rh_ne_voit_que_ses_lots_et_ceux_de_ses_societes(base):
    _lots(base)
    ids = [lot["id"] for lot in service.list_batches(perimetre=_perimetre_rh())]
    assert ids == ["a-moi", "de-ma-collegue"]
    assert service.get_batch_detail("d-un-autre-client", perimetre=_perimetre_rh()) is None
    with pytest.raises(LookupError):
        service.save_workforce_resolutions("d-un-autre-client", [], perimetre=_perimetre_rh())
    with pytest.raises(LookupError):
        service.begin_commit("d-un-autre-client", perimetre=_perimetre_rh())


def test_le_lot_d_un_autre_compte_avec_un_siret_encore_inconnu_reste_cache():
    lot = {"uploaded_by": "quelqu-un", "summary": {"espace": "societe", "target_company_id": SOCIETE_A,
                                                   "sirets_resolus": {SIRET_A: SOCIETE_A, SIRET_C: None}}}
    assert not lot_visible(lot, _perimetre_rh())
    assert lot_visible(lot, None)


def test_le_super_admin_voit_tous_les_lots(base):
    _lots(base)
    ids = {lot["id"] for lot in service.list_batches(perimetre=PerimetreImport(user_id=RH, super_admin=True))}
    assert ids == {"a-moi", "de-ma-collegue", "de-l-equipe-martine", "d-un-autre-client"}


def test_les_decisions_d_effectifs_visent_les_salaries_des_ecarts():
    summary = {"workforce_reconciliation": {"gaps": [{"gap_id": "g1", "employee_id": "salarie-a"}]}}
    alignees = service.aligner_les_resolutions_sur_les_ecarts(
        summary,
        [{"gap_id": "g1", "employee_id": "salarie-d-un-autre-client", "action": "ignore"},
         {"gap_id": "inconnu", "employee_id": "x", "action": "delete_permanently"}],
    )
    assert alignees == [{"gap_id": "g1", "employee_id": "salarie-a", "action": "ignore"}]


# --- Routes ---------------------------------------------------------------------


@pytest.fixture
def client():
    from app.main import app

    comptes: dict[str, User] = {}

    def connecter(user: User) -> TestClient:
        comptes["courant"] = user
        app.dependency_overrides[get_current_user] = lambda: comptes["courant"]
        return TestClient(app)

    try:
        yield connecter
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_route_un_collaborateur_ne_depose_pas_de_dsn(client):
    http = client(_compte(role="collaborateur"))
    with patch.object(service, "parse_and_stage") as parse:
        reponse = http.post("/api/dsn-import/parse", files=[("files", _fichier(SIREN_A, "00010"))])
    assert reponse.status_code == 403
    assert "responsables RH" in reponse.json()["detail"]
    parse.assert_not_called()


def test_route_le_refus_d_un_siret_est_un_403_en_francais(client):
    http = client(_compte(role="rh"))
    with patch.object(service, "parse_and_stage", side_effect=ImportRefuse("Le fichier contient …")):
        reponse = http.post("/api/dsn-import/parse", files=[("files", _fichier(SIREN_B, "00019"))])
    assert reponse.status_code == 403
    assert reponse.json()["detail"] == "Le fichier contient …"


def test_route_le_rh_depose_avec_son_perimetre(client):
    http = client(_compte(role="rh"))
    with patch.object(
        service,
        "parse_and_stage",
        return_value={"batch_id": "b", "summary": {}, "anomalies": [], "items": [], "can_commit": True},
    ) as parse:
        reponse = http.post("/api/dsn-import/parse", files=[("files", _fichier(SIREN_A, "00010"))])
    assert reponse.status_code == 200
    perimetre = parse.call_args.kwargs["perimetre"]
    assert perimetre.societes == {SOCIETE_A} and not perimetre.super_admin
    assert parse.call_args.kwargs["uploaded_by"] == RH


@pytest.mark.parametrize(
    ("methode", "chemin", "corps"),
    [
        ("get", "/api/dsn-import/coverage/admin-summary", None),
        ("get", "/api/dsn-import/coverage/admin-matrix", None),
        ("post", "/api/dsn-import/coverage/revoke-period", {"company_id": SOCIETE_A, "period": "2026-01"}),
    ],
)
def test_route_les_actions_de_l_equipe_martine_restent_super_admin(client, methode, chemin, corps):
    http = client(_compte(role="admin"))
    with patch("app.modules.dsn_import.api.dependencies.supabase") as table:
        table.table.return_value.select.return_value.eq.return_value.eq.return_value.execute.return_value.data = []
        reponse = getattr(http, methode)(chemin, json=corps) if corps else getattr(http, methode)(chemin)
    assert reponse.status_code == 403


def test_route_activation_d_un_salarie_hors_de_ses_societes_refusee(client):
    http = client(_compte(role="rh"))
    with patch.object(service, "activate_imported_employee") as activer:
        reponse = http.post(
            "/api/dsn-import/employees/activate",
            json={"employee_id": "e", "company_id": SOCIETE_B, "email": "x@fictif.fr"},
        )
    assert reponse.status_code == 403
    activer.assert_not_called()


def test_route_le_lot_d_un_autre_client_est_introuvable(client):
    http = client(_compte(role="rh"))
    with patch.object(service, "get_batch_detail", return_value=None) as detail:
        reponse = http.get("/api/dsn-import/batches/d-un-autre-client")
    assert reponse.status_code == 404
    assert detail.call_args.kwargs["perimetre"].societes == {SOCIETE_A}


def test_route_une_societe_cible_hors_de_ses_societes_est_refusee(client):
    http = client(_compte(role="rh"))
    with patch.object(service, "parse_and_stage") as parse:
        reponse = http.post(
            f"/api/dsn-import/parse?target_company_id={SOCIETE_B}",
            files=[("files", _fichier(SIREN_A, "00010"))],
        )
    assert reponse.status_code == 403
    assert "Rien n'a été importé" in reponse.json()["detail"]
    parse.assert_not_called()


def test_un_lot_depose_sur_une_societe_dont_il_a_perdu_l_acces_est_cache():
    lot = {"uploaded_by": RH, "summary": {"espace": "societe", "sirets_resolus": {SIRET_B: SOCIETE_B}}}
    assert not lot_visible(lot, _perimetre_rh())
    lot_a_creer = {"uploaded_by": RH, "summary": {"espace": "societe", "sirets_resolus": {SIRET_C: None}}}
    assert lot_visible(lot_a_creer, _perimetre_rh())


def test_les_comptes_salaries_de_la_societe_active_ne_suivent_pas(base, sans_effets_annexes):
    from app.modules.dsn_import.application.commit import commit_batch

    base.tables["user_company_accesses"].append(
        {"user_id": "salarie-de-a", "company_id": SOCIETE_A, "role": "collaborateur",
         "is_primary": True, "lecture_seule": False, "is_active": True}
    )
    commit_batch(_lot_a_valider(base, SIRET_C), perimetre=_perimetre_rh())
    societe = base.ligne("companies", siret=SIRET_C)
    utilisateurs = {a["user_id"] for a in base.lignes("user_company_accesses", company_id=societe["id"])}
    assert utilisateurs == {RH, COLLEGUE}


def test_une_societe_creee_qui_ne_peut_pas_etre_partagee_est_retiree(base, sans_effets_annexes, monkeypatch):
    from app.modules.dsn_import.application.commit import commit_batch
    from app.modules.dsn_import.infrastructure import repository

    def panne(*_a, **_k):
        raise RuntimeError("base injoignable")

    monkeypatch.setattr(repository, "copy_company_accesses", panne)
    rapport = commit_batch(_lot_a_valider(base, SIRET_C), perimetre=_perimetre_rh())
    assert base.lignes("companies", siret=SIRET_C) == []
    assert rapport["stats"]["failed"] >= 1


def test_les_corrections_d_un_rh_se_limitent_aux_champs_de_l_ecran():
    from app.modules.dsn_import.application.perimetre import corrections_permises

    corrections = corrections_permises(
        {"emp:x:1": {"last_name": "Nouveau", "company_id": SOCIETE_B, "user_id": "u", "email": "a@b.fr",
                     "employee_folder_name": "autre", "salaire_brut": "2000"}}
    )
    assert corrections == {"emp:x:1": {"last_name": "Nouveau", "salaire_brut": "2000"}}


def test_la_validation_d_un_rh_ne_verse_pas_une_societe_dans_la_fiche(base, sans_effets_annexes, monkeypatch):
    from app.modules.dsn_import.application import commit

    vus = []
    monkeypatch.setattr(
        commit, "_commit_employee",
        lambda payload, *_a, **_k: vus.append(dict(payload)) or ("e", False, {"id": "e"}),
    )
    base.tables["dsn_import_batches"].append(
        {"id": "lot-2", "uploaded_by": RH, "status": "committing", "summary": {"espace": "societe"}}
    )
    base.tables["dsn_import_items"].append(
        {"id": "i-s", "batch_id": "lot-2", "item_type": "employee", "source_ref": f"emp:{SIRET_A}:1",
         "action": "update", "mapped_payload": {"siret": SIRET_A, "nir": "1", "last_name": "A"}}
    )
    commit.commit_batch(
        "lot-2",
        payload_edits={f"emp:{SIRET_A}:1": {"company_id": SOCIETE_B, "last_name": "B"}},
        perimetre=_perimetre_rh(),
    )
    assert vus and "company_id" not in vus[0] and vus[0]["last_name"] == "B"


def test_les_elements_d_un_gros_lot_se_lisent_tous():
    """Plus de 1 000 éléments : la lecture va page par page (plafond PostgREST)."""
    from app.modules.dsn_import.infrastructure import repository

    lignes = [{"id": f"{i:05d}", "batch_id": "gros"} for i in range(2350)]

    class Requete:
        def __init__(self):
            self.debut, self.fin = 0, None

        def select(self, *_a, **_k): return self
        def eq(self, *_a): return self
        def order(self, *_a, **_k): return self

        def range(self, debut, fin):
            self.debut, self.fin = debut, fin
            return self

        def execute(self):
            fin = min(self.fin, self.debut + 999)  # jamais plus de 1 000 lignes
            return type("R", (), {"data": lignes[self.debut: fin + 1]})()

    class Client:
        def table(self, _nom): return Requete()

    from unittest import mock

    with mock.patch.object(repository, "get_supabase_admin_client", lambda: Client()):
        assert len(repository.list_items("gros")) == 2350



# --- Société créée : qui la verra, dit avant de valider --------------------------


def test_l_apercu_nomme_les_comptes_qui_verront_la_societe_creee(base):
    base.tables["user_company_accesses"].append(
        {"user_id": "salarie-de-a", "company_id": SOCIETE_A, "role": "collaborateur",
         "is_primary": True, "lecture_seule": False, "is_active": True}
    )
    resultat = service.parse_and_stage(
        [_fichier(SIREN_C, "00011")], uploaded_by=RH, perimetre=_perimetre_rh()
    )
    lot = base.ligne("dsn_import_batches", id=resultat["batch_id"])
    # La liste même de la copie : le RH et sa collègue, pas le compte salarié.
    assert lot["summary"]["partage_des_societes_creees"] == {"comptes": ["Colette Exemple", "Rita Fictive"]}
    from app.modules.dsn_import.infrastructure import repository

    assert {c["user_id"] for c in repository.comptes_a_partager(SOCIETE_A)} == {RH, COLLEGUE}


def test_pas_de_partage_annonce_quand_rien_n_est_cree(base):
    resultat = service.parse_and_stage(
        [_fichier(SIREN_A, "00010")], uploaded_by=RH, perimetre=_perimetre_rh()
    )
    assert "partage_des_societes_creees" not in resultat["summary"]


# --- Société déjà payée dans Martine : ses DSN partent de Martine ------------------


@pytest.mark.parametrize(
    ("table", "ligne"),
    [
        ("company_payroll_takeover", {"company_id": SOCIETE_A, "cutoff_year": 2026, "cutoff_month": 9}),
        ("payslips", {"id": "b1", "company_id": SOCIETE_A, "year": 2026, "month": 10, "origine": "calcule"}),
    ],
)
def test_le_rh_ne_reimporte_pas_une_societe_deja_payee_dans_martine(base, table, ligne):
    base.tables[table].append(ligne)
    with pytest.raises(ImportRefuse) as refus:
        service.parse_and_stage([_fichier(SIREN_A, "00010")], uploaded_by=RH, perimetre=_perimetre_rh())
    assert refus.value.message == (
        "Société A est déjà payée dans Martine : ses DSN partent de Martine. Rien n'a été importé."
    )
    assert base.tables["dsn_import_batches"] == []


def test_le_super_admin_importe_toujours_une_societe_deja_payee(base):
    base.tables["company_payroll_takeover"].append(
        {"company_id": SOCIETE_A, "cutoff_year": 2026, "cutoff_month": 9}
    )
    admin = perimetre_de_l_utilisateur(_compte(super_admin=True))
    resultat = service.parse_and_stage([_fichier(SIREN_A, "00010")], uploaded_by=RH, perimetre=admin)
    assert base.ligne("dsn_import_batches", id=resultat["batch_id"])


def test_une_paie_posee_apres_l_apercu_est_refusee_a_la_validation(base, sans_effets_annexes):
    from app.modules.dsn_import.application.commit import commit_batch

    resultat = service.parse_and_stage(
        [_fichier(SIREN_A, "00010")], uploaded_by=RH, perimetre=_perimetre_rh()
    )
    base.tables["company_payroll_takeover"].append(
        {"company_id": SOCIETE_A, "cutoff_year": 2026, "cutoff_month": 9}
    )
    avant = [dict(e) for e in base.tables["employees"]]
    with pytest.raises(ImportRefuse):
        service.begin_commit(resultat["batch_id"], perimetre=_perimetre_rh())
    with pytest.raises(ImportRefuse):
        commit_batch(resultat["batch_id"], perimetre=_perimetre_rh())
    assert base.tables["employees"] == avant


# --- Société vierge : le dépôt la remplit (01/12) ----------------------------------


def _societe_a_vierge(base: BaseEnMemoire) -> None:
    """Société A sans SIRET, sans salarié, sans bulletin : la coquille de l'expert-comptable."""
    societe = base.ligne("companies", id=SOCIETE_A)
    societe["siret"] = None
    societe["siren"] = None
    societe["company_name"] = "Société test vierge"


def test_societe_vierge_l_apercu_la_choisit_au_lieu_d_en_creer_une(base):
    _societe_a_vierge(base)
    resultat = service.parse_and_stage(
        [_fichier(SIREN_C, "00011")], uploaded_by=RH, perimetre=_perimetre_rh()
    )
    lot = base.ligne("dsn_import_batches", id=resultat["batch_id"])
    assert lot["summary"]["remplit_la_societe_active"] == {
        "company_id": SOCIETE_A, "company_name": "Société test vierge"
    }
    assert lot["summary"]["target_company_id"] == SOCIETE_A
    assert "partage_des_societes_creees" not in lot["summary"]


@pytest.mark.parametrize("cas", ["avec_siret", "avec_salarie", "avec_bulletin", "deux_etablissements", "super_admin"])
def test_societe_vierge_pas_remplie_hors_du_cas_clair(base, cas):
    _societe_a_vierge(base)
    fichiers = [_fichier(SIREN_C, "00011")]
    perimetre = _perimetre_rh()
    if cas == "avec_siret":
        base.ligne("companies", id=SOCIETE_A)["siret"] = SIRET_A
    elif cas == "avec_salarie":
        base.tables["employees"].append({"id": "s1", "company_id": SOCIETE_A, "nir": "1"})
    elif cas == "avec_bulletin":
        base.tables["payslips"].append({"id": "b0", "company_id": SOCIETE_A, "year": 2025, "month": 12})
    elif cas == "deux_etablissements":
        fichiers.append(_fichier(SIREN_C, "00029", nir13="1850375000002"))
    elif cas == "super_admin":
        perimetre = perimetre_de_l_utilisateur(_compte(super_admin=True))
    try:
        resultat = service.parse_and_stage(fichiers, uploaded_by=RH, perimetre=perimetre)
    except ImportRefuse:
        # Un bulletin dans la société active : refus « déjà payée » ; rien n'est rempli.
        assert cas == "avec_bulletin"
        return
    assert "remplit_la_societe_active" not in resultat["summary"]
    assert base.ligne("companies", id=SOCIETE_A)["company_name"] == "Société test vierge"


def test_societe_vierge_deux_etablissements_l_apercu_dit_qu_elle_reste_vide(base):
    """Relecture du 01/12 : deux SIRET, la société vide n'est pas remplie, et l'aperçu le dit."""
    _societe_a_vierge(base)
    fichiers = [_fichier(SIREN_C, "00011"), _fichier(SIREN_C, "00029", nir13="1850375000002")]
    resultat = service.parse_and_stage(fichiers, uploaded_by=RH, perimetre=_perimetre_rh())
    assert resultat["summary"]["societe_vierge_non_remplie"] == {
        "company_name": "Société test vierge", "etablissements": 2
    }
    assert "partage_des_societes_creees" in resultat["summary"]


def test_convention_inconnue_de_martine_dite_a_l_apercu(base):
    """Relecture du 01/12 : le catalogue ne connaît pas la convention de la DSN (ici 1486) ;
    avant, la validation l'ignorait en silence alors que l'écran annonçait « sa convention »."""
    resultat = service.parse_and_stage([_fichier(SIREN_C, "00011")], uploaded_by=RH, perimetre=_perimetre_rh())
    codes = [a.get("code") for a in resultat["anomalies"]]
    assert "convention_inconnue" in codes
    (alerte,) = [a for a in resultat["anomalies"] if a.get("code") == "convention_inconnue"]
    assert "IDCC 1486" in alerte["message"] and alerte["severity"] == "warning"


def test_convention_du_catalogue_rien_a_dire(base):
    base.tables["collective_agreements_catalog"] = [{"id": "cc-1486", "idcc": "1486"}]
    resultat = service.parse_and_stage([_fichier(SIREN_C, "00011")], uploaded_by=RH, perimetre=_perimetre_rh())
    assert "convention_inconnue" not in [a.get("code") for a in resultat["anomalies"]]


def test_societe_non_vierge_deux_etablissements_rien_a_dire(base):
    fichiers = [_fichier(SIREN_C, "00011"), _fichier(SIREN_C, "00029", nir13="1850375000002")]
    resultat = service.parse_and_stage(fichiers, uploaded_by=RH, perimetre=_perimetre_rh())
    assert "societe_vierge_non_remplie" not in resultat["summary"]


def test_societe_vierge_la_validation_la_remplit_sans_creer_de_societe(base, sans_effets_annexes, monkeypatch):
    from app.modules.dsn_import.application import commit
    from app.modules.dsn_import.application.commit import commit_batch

    # La création de fiche (comptes, auth) est testée ailleurs : on note la société visée.
    visees: list[str] = []

    def _salarie(payload, source_ref, company_by_siret, *_a, **_k):
        visees.append(company_by_siret[source_ref.split(":")[1]])
        return ("e1", True, {"id": "e1", "company_id": visees[-1]})

    monkeypatch.setattr(commit, "_commit_employee", _salarie)
    _societe_a_vierge(base)
    # La convention de la DSN synthétique (IDCC 1486) est au catalogue.
    base.tables["collective_agreements_catalog"] = [{"id": "cc-1486", "idcc": "1486"}]
    base.tables["company_collective_agreements"] = []
    resultat = service.parse_and_stage(
        [_fichier(SIREN_C, "00011")], uploaded_by=RH, perimetre=_perimetre_rh()
    )
    nb_societes = len(base.tables["companies"])
    rapport = commit_batch(resultat["batch_id"], perimetre=_perimetre_rh())

    assert len(base.tables["companies"]) == nb_societes  # aucune société créée
    societe = base.ligne("companies", id=SOCIETE_A)
    assert societe["siret"] == SIRET_C and societe["siren"] == SIREN_C
    assert societe["company_name"] != "Société test vierge"
    assert societe["dsn_sync_mode"] == "transition"
    assert rapport["societe_remplie"]["company_id"] == SOCIETE_A
    assert rapport["societe_remplie"]["avant"] == "Société test vierge"
    assert rapport["companies"] == {SIRET_C: SOCIETE_A}
    assert visees == [SOCIETE_A]
    # La convention de la DSN est posée sur la société remplie.
    assert societe["idcc"] == "1486"
    assert base.lignes("company_collective_agreements", company_id=SOCIETE_A) == [
        {"company_id": SOCIETE_A, "collective_agreement_id": "cc-1486", **{
            k: v for k, v in base.lignes("company_collective_agreements", company_id=SOCIETE_A)[0].items()
            if k not in ("company_id", "collective_agreement_id")
        }}
    ]
    # Les accès de la société ne bougent pas (personne n'est ajouté ni retiré).
    acces = {(a["user_id"], a["role"]) for a in base.lignes("user_company_accesses", company_id=SOCIETE_A)}
    assert acces == {(RH, "rh"), (COLLEGUE, "admin")}


def test_societe_vierge_qui_recoit_un_salarie_apres_l_apercu_est_refusee(base, sans_effets_annexes):
    from app.modules.dsn_import.application.commit import commit_batch

    _societe_a_vierge(base)
    resultat = service.parse_and_stage(
        [_fichier(SIREN_C, "00011")], uploaded_by=RH, perimetre=_perimetre_rh()
    )
    base.tables["employees"].append({"id": "arrive-entre-temps", "company_id": SOCIETE_A, "nir": "9"})
    avant = [dict(c) for c in base.tables["companies"]]
    with pytest.raises(ImportRefuse) as refus:
        service.begin_commit(resultat["batch_id"], perimetre=_perimetre_rh())
    assert "n'est plus vide" in refus.value.message
    with pytest.raises(ImportRefuse):
        commit_batch(resultat["batch_id"], perimetre=_perimetre_rh())
    assert base.tables["companies"] == avant


@pytest.mark.parametrize("cible_renvoyee_par_l_ecran", [None, SOCIETE_A])
def test_societe_vierge_remplie_que_l_ecran_renvoie_la_cible_ou_non(
    base, sans_effets_annexes, monkeypatch, cible_renvoyee_par_l_ecran
):
    """Défaut trouvé par l'essai réel du 01/12 : l'écran renvoie à la validation la
    cible que l'aperçu lui a donnée ; la société devait quand même prendre l'identité."""
    from app.modules.dsn_import.application import commit

    monkeypatch.setattr(commit, "_commit_employee", lambda *_a, **_k: ("e1", True, {"id": "e1"}))
    _societe_a_vierge(base)
    resultat = service.parse_and_stage(
        [_fichier(SIREN_C, "00011")], uploaded_by=RH, perimetre=_perimetre_rh()
    )
    assert service.begin_commit(
        resultat["batch_id"], target_company_id=cible_renvoyee_par_l_ecran, perimetre=_perimetre_rh()
    )
    rapport = commit.commit_batch(
        resultat["batch_id"], target_company_id=cible_renvoyee_par_l_ecran, perimetre=_perimetre_rh()
    )
    societe = base.ligne("companies", id=SOCIETE_A)
    assert societe["siret"] == SIRET_C
    assert rapport["societe_remplie"]["company_id"] == SOCIETE_A


def test_une_autre_cible_que_la_societe_vierge_ne_la_remplit_pas(base, sans_effets_annexes, monkeypatch):
    from app.modules.dsn_import.application import commit

    monkeypatch.setattr(commit, "_commit_employee", lambda *_a, **_k: ("e1", True, {"id": "e1"}))
    _societe_a_vierge(base)
    resultat = service.parse_and_stage(
        [_fichier(SIREN_C, "00011")], uploaded_by=RH, perimetre=PerimetreImport(user_id=RH, super_admin=True)
    )
    # Lot de l'équipe Martine : pas de remplissage, même vers une société vierge.
    rapport = commit.commit_batch(resultat["batch_id"], perimetre=PerimetreImport(user_id=RH, super_admin=True))
    assert rapport.get("societe_remplie") is None
    assert base.ligne("companies", id=SOCIETE_A)["siret"] is None


def test_deux_dsn_differentes_du_meme_mois_le_serveur_refuse_la_validation(base, sans_effets_annexes):
    """Relecture du 02/12 : l'écran peut passer outre `can_commit` (réconciliation des
    effectifs) ; le serveur ne valide pas deux DSN du même mois qu'il ne sait pas départager."""
    _societe_a_vierge(base)
    resultat = service.parse_and_stage(
        [_fichier(SIREN_C, "00011"), _fichier(SIREN_C, "00011", nir13="2900175000002")],
        uploaded_by=RH,
        perimetre=_perimetre_rh(),
    )
    assert resultat["can_commit"] is False
    with pytest.raises(ValueError) as refus:
        service.begin_commit(resultat["batch_id"], perimetre=_perimetre_rh())
    assert "ne devine pas" in str(refus.value)
    assert base.ligne("dsn_import_batches", id=resultat["batch_id"])["status"] != "committing"
