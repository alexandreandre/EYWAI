"""Un dépôt DSN dans une société de test ne touche jamais une vraie société.

Une société de test prend le SIRET réel de la DSN déposée : la vraie société au même
SIRET doit rester intacte, et pouvoir exister à côté (index unique partiel).
"""

from __future__ import annotations

import pytest

from app.modules.dsn_import.application.perimetre import ImportRefuse, PerimetreImport
from app.modules.dsn_import.application.societe_vierge import (
    identite_de_la_dsn,
    resoudre_les_sirets,
)
from app.modules.dsn_import.infrastructure import repository as repo
from tests.unit.base_en_memoire import BaseEnMemoire

pytestmark = pytest.mark.unit

SIRET = "11111111100011"
TEST = "aaaaaaaa-0000-4000-8000-00000000000a"
REELLE = "bbbbbbbb-0000-4000-8000-00000000000b"


def _jamais(_siret):
    raise AssertionError("aucune société ne se cherche par SIRET dans une société de test")


def _resoudre(perimetre, *, vierge, siret_societe=None, sirets=(SIRET,), cible=None):
    return resoudre_les_sirets(
        list(sirets),
        perimetre,
        cible,
        trouver_societe=_jamais,
        lire_societe=lambda cid: {"id": cid, "company_name": "Test — Essai", "siret": siret_societe},
        est_vierge=lambda _cid: vierge,
    )


@pytest.mark.parametrize("super_admin", [False, True])
def test_le_depot_remplit_la_societe_de_test_active_jamais_la_vraie(super_admin):
    perimetre = PerimetreImport(
        user_id="u", super_admin=super_admin, societes=frozenset({TEST, REELLE}), societe_de_test=TEST
    )
    assert _resoudre(perimetre, vierge=True) == ({SIRET: TEST}, TEST, TEST)
    assert _resoudre(perimetre, vierge=False, siret_societe=SIRET) == ({SIRET: TEST}, TEST, None)
    # Toute lecture du dépôt est bornée à la société de test, super admin compris.
    assert perimetre.restreint and perimetre.couvre(TEST) and not perimetre.couvre(REELLE)
    assert perimetre.societes_visibles() == frozenset({TEST})


@pytest.mark.parametrize(
    ("options", "message"),
    [
        ({"vierge": False, "siret_societe": "22222222200022"}, "n'est plus vide"),
        ({"vierge": True, "sirets": (SIRET, "33333333300033")}, "un seul établissement"),
        ({"vierge": True, "cible": REELLE}, "nulle part ailleurs"),
    ],
)
def test_les_refus_clairs_dans_une_societe_de_test(options, message):
    perimetre = PerimetreImport(user_id="u", societes=frozenset({TEST, REELLE}), societe_de_test=TEST)
    with pytest.raises(ImportRefuse, match=message):
        _resoudre(perimetre, **options)


def test_une_societe_de_test_n_est_jamais_trouvee_par_son_siret(monkeypatch):
    base = BaseEnMemoire({"companies": [
        {"id": TEST, "siret": SIRET, "societe_de_test": True},
        {"id": REELLE, "siret": SIRET, "societe_de_test": False},
    ]})
    monkeypatch.setattr(repo, "get_supabase_admin_client", lambda: base)
    assert repo.find_company_by_siret_sans_perimetre(SIRET)["id"] == REELLE
    base.tables["companies"] = [c for c in base.tables["companies"] if c["id"] == TEST]
    assert repo.find_company_by_siret_sans_perimetre(SIRET) is None


def test_renommee_par_la_dsn_la_societe_de_test_garde_son_prefixe():
    payload = {"company_name": "PLASTIQUES DU JURA", "siret": SIRET}
    identite = identite_de_la_dsn(payload, {}, societe_de_test=True)
    assert identite["company_name"] == "Test — PLASTIQUES DU JURA"
    assert identite["raison_sociale"] == "PLASTIQUES DU JURA"
    assert identite_de_la_dsn(payload, {})["company_name"] == "PLASTIQUES DU JURA"
