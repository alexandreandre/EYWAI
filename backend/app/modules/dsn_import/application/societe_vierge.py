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

from app.modules.companies.domain.societes_de_test import avec_prefixe_de_test
from app.modules.dsn_import.application.perimetre import (
    ImportRefuse,
    PerimetreImport,
    siret_lisible,
    verifier_les_sirets,
)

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


# --- Société active de test ---------------------------------------------------
#
# Quand la société active est une société de test, le dépôt la remplit elle, et
# elle seule (super admin compris) : jamais une vraie société qui aurait le même
# SIRET, jamais une société créée à côté.

MESSAGE_CIBLE_HORS_SOCIETE_DE_TEST = (
    "Vous êtes dans une société de test : le dépôt va dans cette société, et nulle part "
    "ailleurs. Changez de société active pour importer ailleurs. Rien n'a été importé."
)


def message_plusieurs_etablissements(nom: str, nombre: int) -> str:
    return (
        f"La société de test {nom} reçoit les DSN d'un seul établissement ; ce dépôt en "
        f"porte {nombre}. Déposez les fichiers d'un seul établissement. Rien n'a été importé."
    )


def message_autre_siret(nom: str, siret_societe: str, siret_fichier: str) -> str:
    actuel = siret_lisible(siret_societe) if siret_societe else "aucun SIRET"
    return (
        f"La société de test {nom} n'est plus vide et porte {actuel} ; ce dépôt porte "
        f"{siret_lisible(siret_fichier)}. Réinitialisez-la, ou créez une autre société de "
        "test. Rien n'a été importé."
    )


def cible_de_la_societe_de_test(
    perimetre: Optional[PerimetreImport], target_company_id: Optional[str]
) -> Optional[str]:
    """La société que vise le dépôt : la société de test active, s'il y en a une."""
    if perimetre is None or not perimetre.societe_de_test:
        return target_company_id
    if target_company_id and str(target_company_id) != perimetre.societe_de_test:
        raise ImportRefuse(MESSAGE_CIBLE_HORS_SOCIETE_DE_TEST)
    return perimetre.societe_de_test


def sirets_dans_la_societe_de_test(
    societe: Mapping[str, Any], sirets: list[str], vierge: bool
) -> dict[str, Optional[str]]:
    """Chaque SIRET du fichier va dans la société de test ; ou refus clair.

    Vierge : elle prend l'identité de la DSN. Déjà remplie : seulement le même SIRET."""
    cid = str(societe["id"])
    nom = str(societe.get("company_name") or "")
    if len(sirets) > 1:
        raise ImportRefuse(message_plusieurs_etablissements(nom, len(sirets)))
    if not vierge:
        actuel = "".join(ch for ch in str(societe.get("siret") or "") if ch.isdigit())
        if sirets and sirets[0] != actuel:
            raise ImportRefuse(message_autre_siret(nom, actuel, sirets[0]))
    return {siret: cid for siret in sirets}


def resoudre_les_sirets(
    sirets: list[str],
    perimetre: Optional[PerimetreImport],
    target_company_id: Optional[str],
    *,
    trouver_societe: Callable[[str], Optional[Mapping[str, Any]]],
    lire_societe: Callable[[str], Optional[Mapping[str, Any]]],
    est_vierge: Callable[[str], bool],
) -> tuple[dict[str, Optional[str]], Optional[str], Optional[str]]:
    """(SIRET résolus, société cible, société vierge à remplir) d'un dépôt.

    Société active de test : tout va dans elle, ou refus (`ImportRefuse`) ; aucune
    autre société n'est cherchée par SIRET. Sinon, contrôle habituel des SIRET
    (`verifier_les_sirets`), la cible inchangée."""
    if perimetre is not None and perimetre.societe_de_test:
        cible = str(cible_de_la_societe_de_test(perimetre, target_company_id))
        societe = lire_societe(cible) or {"id": cible}
        vierge = est_vierge(cible)
        resolus = sirets_dans_la_societe_de_test(societe, sirets, vierge)
        return resolus, cible, (cible if vierge else None)
    resolus = verifier_les_sirets(
        sirets, perimetre, trouver_societe, target_company_id=target_company_id
    )
    return resolus, target_company_id, None


def societe_remplie_du_lot(summary: Mapping[str, Any] | None) -> Optional[str]:
    """La société que l'aperçu a choisi de remplir, ou None."""
    cible = (summary or {}).get(CLE) or {}
    cid = str(cible.get("company_id") or "") if isinstance(cible, Mapping) else ""
    return cid or None


def identite_de_la_dsn(
    payload: Mapping[str, Any],
    settings_actuels: Mapping[str, Any] | None,
    *,
    societe_de_test: bool = False,
) -> dict[str, Any]:
    """Les colonnes `companies` que la DSN pose sur la société vierge.

    Une société de test garde « Test — » devant le nom de la DSN ; sa raison
    sociale reste celle de la déclaration (ses fichiers d'essai la portent)."""
    donnees: dict[str, Any] = {
        k: payload[k] for k in CHAMPS_D_IDENTITE if payload.get(k) is not None
    }
    if not donnees.get("raison_sociale") and donnees.get("company_name"):
        donnees["raison_sociale"] = donnees["company_name"]
    if societe_de_test and donnees.get("company_name"):
        donnees["company_name"] = avec_prefixe_de_test(donnees["company_name"])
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
