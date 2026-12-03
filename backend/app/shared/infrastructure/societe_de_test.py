"""Lecture de la marque « société de test » (companies.societe_de_test).

Une société de test est fictive (migration 20261203000000) : ses DSN sont des
fichiers d'essai, rien n'est déposé sur net-entreprises en son nom, et ses
salariés ne reçoivent aucun e-mail. Ce module ne fait que lire la marque ; les
modules qui l'appliquent l'appellent par son module
(`societe_de_test.est_societe_de_test`), pour qu'un test puisse la remplacer.
"""

from __future__ import annotations

from typing import Any, Optional

from app.core.database import get_supabase_admin_client
from app.core.logging import get_logger

logger = get_logger("shared.societe_de_test")


def est_societe_de_test(company_id: Optional[str], client: Any = None) -> bool:
    """Vrai si la société porte la marque. Faux si elle n'existe pas.

    Tant que la migration n'est pas appliquée, la colonne manque : aucune société
    n'est de test. Toute autre panne de lecture remonte à l'appelant, qui choisit
    de fermer ou d'ouvrir.
    """
    if not company_id or not str(company_id).strip():
        return False
    base = client or get_supabase_admin_client()
    try:
        lignes = (
            base.table("companies")
            .select("societe_de_test")
            .eq("id", str(company_id))
            .limit(1)
            .execute()
            .data
            or []
        )
    except Exception as exc:
        if "societe_de_test" in str(exc):
            logger.warning(
                "Colonne companies.societe_de_test absente — "
                "appliquer la migration 20261203000000_societe_de_test"
            )
            return False
        raise
    return bool(lignes and lignes[0].get("societe_de_test"))
