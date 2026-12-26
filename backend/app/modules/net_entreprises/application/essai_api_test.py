"""Essai de l'API DSN sur l'environnement de test de net-entreprises.

Chemin séparé du dépôt réel : le connecteur `submit_dsn` reste fermé, et ce module
ne parle qu'aux adresses de test (`api_dsn_test.HOTES_DE_TEST`).

Réel seulement si le serveur porte le mot de passe du compte de test
(`NET_ENTREPRISES_TEST_PASSWORD`) et le déclarant
(`NET_ENTREPRISES_TEST_DECLARANT` = « siret;nom;prénom »), posés à la main dans
Cloud Run. Sinon tout est simulé, et chaque réponse le dit.

Une connexion refusée verrouille l'essai réel pour toutes les sociétés (le compte
est commun) : la marque est gardée en base dans la config net-entreprises de la
société qui a essayé, et seul un geste « autoriser un nouvel essai » la lève.
Répéter un mauvais mot de passe peut bloquer le compte.

Les taux PAS d'un retour 94 de test sont montrés, jamais appliqués.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.core.logging import get_logger
from app.modules.net_entreprises.domain.dsn_de_test import sous_le_siret_de_test
from app.modules.net_entreprises.infrastructure import repository
from app.modules.net_entreprises.infrastructure.api_dsn_test import (
    HOTES_DE_TEST,
    NATURE_TAUX_PAS,
    AuthentificationRefusee,
    ClientApiDsnTest,
    Declarant,
    Jeton,
    ListeRetours,
    ResultatDepot,
    Retour,
)

logger = get_logger("modules.net_entreprises.essai_api_test")

STATUT_REFUS = "api_test_refusee"
MODE_REEL = "reel"
MODE_SIMULE = "simule"
MESSAGE_SIMULE = (
    "Réponse simulée : le mot de passe du compte de test n'est pas posé sur le serveur, "
    "rien n'est parti vers net-entreprises."
)
_BRUT_MAX = 4000
_PARIS = ZoneInfo("Europe/Paris")

_client = ClientApiDsnTest()
_jeton: Jeton | None = None
_jeton_valable_jusqu: datetime | None = None


# --- Identifiants et verrou ---------------------------------------------------


def identifiants_poses() -> tuple[Declarant, str] | None:
    motdepasse = os.getenv("NET_ENTREPRISES_TEST_PASSWORD") or ""
    morceaux = [m.strip() for m in (os.getenv("NET_ENTREPRISES_TEST_DECLARANT") or "").split(";")]
    if not motdepasse or len(morceaux) != 3 or not all(morceaux):
        return None
    return Declarant(siret=morceaux[0].replace(" ", ""), nom=morceaux[1], prenom=morceaux[2]), motdepasse


def mode() -> str:
    return MODE_REEL if identifiants_poses() else MODE_SIMULE


#: Refus vu par cette instance du serveur, gardé même si la base n'a pas pu l'écrire.
_refus_local: str | None = None

MESSAGE_VERROU_ILLISIBLE = (
    "Le verrou de l'essai réel n'a pas pu être lu : essai réel suspendu, réessayez plus tard."
)


def refus_en_cours() -> str | None:
    """Message du refus qui verrouille l'essai réel, ou None. Verrou illisible : fermé."""
    if _refus_local:
        return _refus_local
    try:
        configs = repository.list_all_configs_ou_erreur()
    except Exception:  # noqa: BLE001 — base indisponible : on ne retente pas le compte commun
        logger.exception("Verrou de l'essai API illisible")
        return MESSAGE_VERROU_ILLISIBLE
    for config in configs:
        if config.get("last_test_status") == STATUT_REFUS:
            return config.get("last_test_message") or "Connexion refusée lors d'un essai précédent."
    return None


def autoriser_nouvel_essai() -> int:
    """Lève le verrou après vérification du compte (super-admin). Rend le nombre de
    marques levées."""
    global _refus_local
    local, _refus_local = _refus_local, None
    levees = 0
    for config in repository.list_all_configs():
        if config.get("last_test_status") == STATUT_REFUS and config.get("company_id"):
            repository.update_test_result(
                str(config["company_id"]),
                "api_test_autorisee",
                "Nouvel essai de l'API de test autorisé.",
            )
            levees += 1
    return levees or (1 if local else 0)


def etat() -> dict[str, Any]:
    ident = identifiants_poses()
    refus = refus_en_cours() if ident else None
    return {
        "mode": MODE_REEL if ident else MODE_SIMULE,
        "declarant_pose": bool(ident),
        "siret_de_test_fin": (ident[0].siret[-4:] if ident else None),
        "verrouille": bool(refus),
        "message_verrou": refus,
        "hotes": sorted(HOTES_DE_TEST),
        "message": (
            "Essai réel possible, réservé à l'administrateur de la plateforme (compte de test commun) : "
            "une seule tentative de connexion, puis verrou si elle échoue."
            if ident and not refus
            else (refus or MESSAGE_SIMULE)
        ),
    }


def _oublier_jeton() -> None:
    global _jeton, _jeton_valable_jusqu
    _jeton, _jeton_valable_jusqu = None, None


def _jeton_reel(company_id: str) -> Jeton:
    """Jeton gardé jusqu'à une minute avant son expiration ; une connexion sinon."""
    global _jeton, _jeton_valable_jusqu, _refus_local
    maintenant = datetime.now(UTC)
    if _jeton and _jeton_valable_jusqu and maintenant < _jeton_valable_jusqu:
        return _jeton
    ident = identifiants_poses()
    if not ident:
        raise AuthentificationRefusee("Mot de passe du compte de test absent.", 0)
    refus = refus_en_cours()
    if refus:
        raise AuthentificationRefusee(f"Essai réel verrouillé : {refus}", 0)
    declarant, motdepasse = ident
    try:
        jeton = _client.authentifier(declarant, motdepasse)
    except AuthentificationRefusee as exc:
        _refus_local = str(exc) or "Connexion refusée lors d'un essai précédent."
        try:
            repository.upsert_config(
                company_id,
                {
                    "last_test_status": STATUT_REFUS,
                    "last_test_message": str(exc),
                    "last_test_at": maintenant.isoformat(),
                },
            )
        except Exception:  # noqa: BLE001 — le verrou local tient sur cette instance
            logger.exception("Refus de connexion non enregistré en base")
        raise
    expire: datetime | None = None
    if jeton.expire_le:
        try:
            expire = parsedate_to_datetime(jeton.expire_le)
        except (TypeError, ValueError):
            expire = None
    _jeton = jeton
    _jeton_valable_jusqu = (expire or maintenant + timedelta(minutes=30)) - timedelta(minutes=1)
    return jeton


def _appel_avec_jeton(company_id: str, appel):
    """Un appel ; si le jeton a expiré entre-temps, une reconnexion puis un second appel."""
    try:
        return appel(_jeton_reel(company_id))
    except AuthentificationRefusee as exc:
        if exc.statut != 401 or "xpiration du jeton" not in (exc.realm or ""):
            raise
        _oublier_jeton()
        return appel(_jeton_reel(company_id))


# --- Dépôt ------------------------------------------------------------------


def _brut_lisible(brut: Any) -> str:
    texte = brut if isinstance(brut, str) else repr(brut)
    return texte[:_BRUT_MAX]


def _resultat(depot: ResultatDepot, mode_appel: str, periode: str, changees: int) -> dict[str, Any]:
    return {
        "mode": mode_appel,
        "periode": periode,
        "accepte": depot.accepte,
        "statut_http": depot.statut_http,
        "id_flux": depot.id_flux,
        "message": depot.message if mode_appel == MODE_REEL else f"{depot.message} {MESSAGE_SIMULE}",
        "rubriques_siret_changees": changees,
        "reponse_brute": _brut_lisible(depot.brut),
    }


def deposer(company_id: str, periode: str, contenu: bytes, siret_societe: str) -> dict[str, Any]:
    """Dépose un fichier d'essai déjà généré. Refuse tout fichier qui n'est pas d'essai."""
    ident = identifiants_poses()
    siret_de_test = ident[0].siret if ident else "00000000000000"
    fichier, changees = sous_le_siret_de_test(contenu, siret_societe, siret_de_test)
    if not ident:
        empreinte = hashlib.sha1(fichier).hexdigest()[:12].upper()
        depot = ResultatDepot(
            accepte=True,
            statut_http=200,
            id_flux=f"SIMULE-{empreinte}",
            message="Accusé d'enregistrement (simulé).",
            brut={"simule": True, "octets": len(fichier)},
        )
        return _resultat(depot, MODE_SIMULE, periode, changees)
    depot = _appel_avec_jeton(company_id, lambda j: _client.deposer(j, fichier))
    logger.info(
        "Dépôt API de test : company=%s période=%s http=%s flux=%s",
        company_id, periode, depot.statut_http, depot.id_flux,
    )
    return _resultat(depot, MODE_REEL, periode, changees)


def deposer_la_dsn_du_mois(company_id: str, periode: str) -> dict[str, Any]:
    """Génère la DSN mensuelle du mois en fichier d'essai et la dépose."""
    from app.modules.exports.infrastructure.export_dsn import (
        generate_dsn_file,
        get_company_data,
    )

    contenu = generate_dsn_file(company_id, periode, "dsn_mensuelle_normale", essai=True)
    siret_societe = str(get_company_data(company_id).get("siret") or "")
    return deposer(company_id, periode, contenu, siret_societe)


# --- Retours ----------------------------------------------------------------


def _retour_dict(r: Retour) -> dict[str, Any]:
    data = asdict(r)
    data["libelle_nature"] = r.libelle_nature
    data["taux_pas"] = r.nature == NATURE_TAUX_PAS
    data["telechargeable"] = r.telechargeable
    return data


def _liste_dict(liste: ListeRetours, mode_appel: str) -> dict[str, Any]:
    return {
        "mode": mode_appel,
        "retours": [_retour_dict(r) for r in liste.retours],
        "prochain_appel_apres": liste.prochain_appel_apres,
        "message": (
            MESSAGE_SIMULE
            if mode_appel == MODE_SIMULE
            else ("Aucun retour publié pour l'instant." if not liste.retours else "")
        ),
    }


def _retours_simules(id_flux: str) -> ListeRetours:
    return ListeRetours(
        retours=[
            Retour(id_flux=id_flux, nature="10", statut="OK", id="SIMULE-10"),
            Retour(id_flux=id_flux, nature="11", statut="OK", id="SIMULE-11"),
        ]
    )


def retours_du_flux(company_id: str, id_flux: str) -> dict[str, Any]:
    if mode() == MODE_SIMULE:
        return _liste_dict(_retours_simules(id_flux or "SIMULE"), MODE_SIMULE)
    liste = _appel_avec_jeton(company_id, lambda j: _client.lister_retours_flux(j, id_flux))
    return _liste_dict(liste, MODE_REEL)


def retours_recents(company_id: str, minutes: int = 60) -> dict[str, Any]:
    """Retours publiés depuis `minutes` (heure de Paris), plage bornée à 24 h."""
    minutes = max(1, min(int(minutes or 60), 24 * 60))
    if mode() == MODE_SIMULE:
        return _liste_dict(ListeRetours(), MODE_SIMULE)
    debut = (datetime.now(_PARIS) - timedelta(minutes=minutes)).strftime("%Y%m%d%H%M%S")
    liste = _appel_avec_jeton(company_id, lambda j: _client.lister_retours_declarant(j, debut))
    return _liste_dict(liste, MODE_REEL)


def taux_pas_du_retour(company_id: str, url: str) -> dict[str, Any]:
    """Retour 94 : taux lus et rapprochés des salariés, montrés sans rien écrire."""
    if mode() == MODE_SIMULE:
        return {"mode": MODE_SIMULE, "apercu": None, "message": MESSAGE_SIMULE}
    contenu = _appel_avec_jeton(company_id, lambda j: _client.telecharger(j, url))
    from app.modules.pas_rates.application.ingest import (
        FichierInvalide,
        apercu_to_dict,
        preparer_apercu,
    )

    try:
        ident = identifiants_poses()
        apercu = preparer_apercu(
            company_id,
            contenu,
            "retour-94-test.dsn",
            source="crm",
            # Le retour porte le SIREN du compte de test, sous lequel la DSN est partie.
            siren_permis=ident[0].siret[:9] if ident else None,
        )
    except FichierInvalide as exc:
        return {"mode": MODE_REEL, "apercu": None, "message": f"Retour 94 illisible : {exc}"}
    return {
        "mode": MODE_REEL,
        "apercu": apercu_to_dict(apercu),
        "message": "Environnement de test : ces taux sont montrés, jamais appliqués.",
    }

