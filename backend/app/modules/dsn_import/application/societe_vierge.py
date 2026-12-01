"""Dépôt des DSN dans une société vierge (demande d'Alexandre du 01/12/2026).

Un RH (l'expert-comptable) se place dans une société vide de Martine (ni SIRET,
ni salarié, ni bulletin : une coquille préparée pour lui) et y dépose les DSN
d'un client : c'est cette société qui se remplit (nom, SIRET, adresse, code NAF, taux AT, convention de la
DSN, salariés, cumuls), au lieu d'en créer une autre à côté.

Seulement quand tout est clair : l'import vient d'un RH (pas de l'équipe Martine,
qui garde son rattachement manuel), sa société active est vierge
(`repository.societe_est_vierge` ; une société qui a déjà son SIRET n'est jamais
réécrite), et les fichiers
ne portent qu'un seul établissement, inconnu de Martine. Sinon, rien ne change :
chaque SIRET se résout comme avant (`perimetre.py`).

Le choix est fait à l'aperçu et gardé dans le résumé du lot (`CLE`) ; la
validation le relit et vérifie que la société est toujours vierge avant d'écrire.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Optional

from app.modules.dsn_import.application.perimetre import PerimetreImport

#: Clé du résumé du lot : {"company_id", "company_name"} de la société remplie.
CLE = "remplit_la_societe_active"

#: Ce que la DSN écrit sur une société (créée, mise à jour ou vierge remplie) :
#: des colonnes de `companies`. Pas « address » : la table n'a que l'adresse à
#: plat ; l'envoyer faisait refuser toute l'écriture (essai réel du 01/12).
CHAMPS_D_IDENTITE = (
    "company_name",
    "raison_sociale",
    "siret",
    "siren",
    "code_naf",
    "naf_ape",
    "effectif",
    "adresse_rue",
    "adresse_code_postal",
    "adresse_ville",
    "taux_at_mp",
    "paie_jour_de_fin",
    "paie_occurrence",
)


def message_plus_vierge(nom: str) -> str:
    return (
        f"La société {nom} n'est plus vide depuis l'aperçu (salariés ou bulletins) : "
        "rien n'a été importé. Déposez de nouveau les fichiers."
    )


def societe_a_remplir(
    perimetre: Optional[PerimetreImport],
    sirets_resolus: Mapping[str, Optional[str]],
    est_vierge: Callable[[str], bool],
) -> Optional[str]:
    """La société active du RH, si le dépôt doit la remplir ; sinon None."""
    if perimetre is None or perimetre.super_admin:
        return None
    active = str(perimetre.societe_active or "")
    if not active or not perimetre.couvre(active):
        return None
    if len(sirets_resolus) != 1:
        return None
    (societe_du_siret,) = sirets_resolus.values()
    if societe_du_siret is not None:
        return None
    return active if est_vierge(active) else None


def societe_remplie_du_lot(summary: Mapping[str, Any] | None) -> Optional[str]:
    """La société que l'aperçu a choisi de remplir, ou None."""
    cible = (summary or {}).get(CLE) or {}
    cid = str(cible.get("company_id") or "") if isinstance(cible, Mapping) else ""
    return cid or None


def identite_de_la_dsn(
    payload: Mapping[str, Any], settings_actuels: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Les colonnes `companies` que la DSN pose sur la société vierge."""
    donnees: dict[str, Any] = {
        k: payload[k] for k in CHAMPS_D_IDENTITE if payload.get(k) is not None
    }
    if not donnees.get("raison_sociale") and donnees.get("company_name"):
        donnees["raison_sociale"] = donnees["company_name"]
    patch: dict[str, Any] = {}
    if payload.get("dsn_organismes"):
        patch["organismes"] = payload["dsn_organismes"]
    if payload.get("dsn_bordereaux"):
        patch["bordereaux"] = payload["dsn_bordereaux"]
    if patch:
        settings = dict(settings_actuels or {})
        settings["dsn_import"] = {**(settings.get("dsn_import") or {}), **patch}
        donnees["settings"] = settings
    donnees["dsn_sync_mode"] = "transition"
    return donnees
