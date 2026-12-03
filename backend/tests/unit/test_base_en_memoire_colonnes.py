"""La base en mémoire refuse ce que la vraie base refuserait : une colonne absente.

Le 03/12, « Modifier l'avance » a cassé au premier clic d'Elsa : l'écriture
n'avait jamais été jouée contre une vraie base. Les tests sur la base en
mémoire vérifient désormais chaque colonne écrite contre le schéma réel
(tests/fixtures/schema_colonnes.json).
"""

from __future__ import annotations

import pytest

from tests.unit.base_en_memoire import BaseEnMemoire


def test_une_colonne_absente_de_la_vraie_table_est_refusee_a_l_ecriture():
    base = BaseEnMemoire({"salary_advance_payments": [{"id": "v1", "payment_amount": 1027.44}]})
    with pytest.raises(AssertionError, match=r"salary_advance_payments : colonne\(s\) absente\(s\) de la vraie base : montant_invente"):
        base.table("salary_advance_payments").update({"montant_invente": 300}).eq("id", "v1").execute()
    with pytest.raises(AssertionError, match="colonne_inventee"):
        base.table("salary_advance_payments").insert([{"advance_id": "a1", "colonne_inventee": 1}]).execute()
    with pytest.raises(AssertionError, match="colonne_inventee"):
        base.table("salary_advance_payments").upsert({"id": "v1", "colonne_inventee": 1}, on_conflict="id").execute()


def test_les_colonnes_reelles_passent_dont_updated_at_des_versements():
    base = BaseEnMemoire({"salary_advance_payments": [{"id": "v1", "payment_amount": 1027.44}]})
    base.table("salary_advance_payments").update(
        {"payment_amount": 300, "payment_date": "2026-10-14", "updated_at": "2026-12-03T07:00:00Z"}
    ).eq("id", "v1").execute()
    assert base.ligne("salary_advance_payments", id="v1")["payment_amount"] == 300


def test_une_table_inconnue_du_schema_n_est_pas_verifiee():
    base = BaseEnMemoire()
    base.table("table_de_test_seulement").insert({"n_importe_quoi": 1}).execute()
    assert base.lignes("table_de_test_seulement") == [{"id": base.lignes("table_de_test_seulement")[0]["id"], "n_importe_quoi": 1}]
