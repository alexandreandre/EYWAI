"""Créer et supprimer une société de test, en libre-service.

Règles : app/modules/companies/domain/societes_de_test.py. Les droits se vérifient
ici, pas dans le routeur : toute entrée passe par les mêmes gardes.
"""

from __future__ import annotations

from typing import Any

from app.core.logging import get_logger
from app.modules.audit.infrastructure.repository import audit_repository
from app.modules.companies.domain import societes_de_test as regles
from app.modules.companies.infrastructure import societes_de_test_repository as depot

logger = get_logger("modules.companies.application.societes_de_test")


def _acces_actifs(current_user: Any) -> list:
    return list(getattr(current_user, "accessible_companies", None) or [])


def _role_dans(current_user: Any, company_id: str):
    for acces in _acces_actifs(current_user):
        if str(acces.company_id) == str(company_id):
            return acces.role
    return None


def peut_creer(current_user: Any) -> bool:
    return regles.peut_creer(
        bool(getattr(current_user, "is_platform_admin", False)),
        (
            (acces.role, bool(getattr(acces, "lecture_seule", False)))
            for acces in _acces_actifs(current_user)
        ),
    )


def creer(nom_saisi: str, current_user: Any) -> dict[str, Any]:
    """Une société vierge, marquée « de test », dont le créateur est le seul RH.

    Même forme qu'une société créée par l'import d'une DSN : une ligne `companies`
    sans groupe, sans SIRET ni convention. Aucun e-mail n'est envoyé. La société
    principale du créateur ne change pas.
    """
    if not peut_creer(current_user):
        raise regles.CreationNonPermise(
            "Il faut être RH ou administrateur d'une société pour créer une société de test."
        )
    nom = regles.nom_de_societe_de_test(nom_saisi)
    user_id = str(current_user.id)
    try:
        deja = depot.compter_creees_par(user_id)
        if regles.limite_atteinte(deja):
            raise regles.LimiteAtteinte(regles.message_limite())
        societe = depot.inserer_societe(
            {
                "company_name": nom,
                "raison_sociale": nom,
                "is_active": True,
                "societe_de_test": True,
                "societe_de_test_creee_par": user_id,
            }
        )
    except regles.SocieteDeTestRefusee:
        raise
    except Exception as exc:
        # Migration 20261203000000 pas encore appliquée : colonne absente.
        if "societe_de_test" in str(exc):
            raise regles.FonctionnaliteIndisponible(regles.MESSAGE_INDISPONIBLE) from exc
        raise
    company_id = str(societe["id"])
    try:
        depot.inserer_acces(
            {
                "user_id": user_id,
                "company_id": company_id,
                "role": regles.ROLE_DU_CREATEUR,
                "is_primary": False,
                "is_active": True,
                "lecture_seule": False,
                "role_template_id": None,
            }
        )
    except Exception:
        # Sans accès, la société serait invisible de tous : on la retire.
        logger.exception("Accès du créateur non créé : société de test %s retirée", company_id)
        depot.retirer_la_societe_creee(company_id)
        raise

    audit_repository.log(
        company_id,
        user_id,
        getattr(current_user, "email", None),
        "company.societe_de_test.create",
        "company",
        company_id,
        {"company_name": nom},
    )
    return {
        "company_id": company_id,
        "company_name": nom,
        "societe_de_test": True,
        "restantes": max(regles.LIMITE_PAR_COMPTE - deja - 1, 0),
    }


def _retirer_les_fichiers(company_id: str, logo_url: Any) -> None:
    """Le logo et les pièces de la société, au mieux : la société est déjà supprimée."""
    try:
        from app.modules.companies.domain.pieces_societe import TYPES_DE_PIECES, dossier_du_type
        from app.modules.companies.infrastructure import pieces_repository
        from app.modules.uploads.infrastructure import providers as logos
        from app.modules.uploads.infrastructure.mappers import storage_path_from_logo_url

        chemin = storage_path_from_logo_url(logo_url)
        if chemin:
            logos.remove_logo_files([chemin])
        for type_piece in TYPES_DE_PIECES:
            dossier = dossier_du_type(company_id, type_piece)
            for ligne in pieces_repository.lister_dossier(dossier):
                if ligne.get("name"):
                    pieces_repository.supprimer(f"{dossier}/{ligne['name']}")
    except Exception:
        logger.exception("Fichiers de la société de test %s non retirés", company_id)


def supprimer(company_id: str, confirmation: str, current_user: Any) -> dict[str, Any]:
    """Supprime une société de test vide (ni salarié, ni bulletin).

    `super_admin.infrastructure.commands.delete_company_permanent` n'est pas
    réutilisée : elle supprime salariés et bulletins sans rien demander, et retire
    les accès avant la société, en plusieurs instructions ; un échec en cours de
    route laisserait une société sans accès. Ici, la fonction SQL
    `supprimer_societe_de_test` : une transaction, tout part ou rien. Puis ses
    fichiers (logo, pièces) sont retirés du stockage.
    """
    societe = depot.lire_societe(company_id)
    est_admin_plateforme = bool(getattr(current_user, "is_platform_admin", False))
    role = _role_dans(current_user, company_id)
    if not societe or (role is None and not est_admin_plateforme):
        raise regles.SocieteIntrouvable("Société introuvable.")
    if not societe.get("societe_de_test"):
        raise regles.PasUneSocieteDeTest(
            "Seule une société de test peut être supprimée ici."
        )
    if not regles.peut_supprimer(
        str(current_user.id),
        est_admin_plateforme,
        role,
        societe.get("societe_de_test_creee_par"),
    ):
        raise regles.SuppressionNonPermise(
            "Seul le compte qui a créé cette société de test, ou un administrateur, "
            "peut la supprimer."
        )
    nom = societe.get("company_name") or ""
    if not regles.confirmation_valide(confirmation, nom):
        raise regles.ConfirmationIncorrecte(
            f"Pour confirmer, tapez le nom exact de la société : « {nom} »."
        )
    if depot.a_des_lignes("employees", company_id) or depot.a_des_lignes(
        "payslips", company_id
    ):
        raise regles.SocieteNonVide(regles.MESSAGE_REINITIALISER)

    try:
        depot.supprimer_societe_de_test(company_id)
    except depot.RefusDeLaBase as refus:
        logger.warning("Suppression de la société de test %s refusée : %s", company_id, refus)
        if refus.code == "MTS01":
            raise regles.PasUneSocieteDeTest(refus.message) from refus
        if refus.code in ("PGRST202", "42883"):
            raise regles.FonctionnaliteIndisponible(regles.MESSAGE_INDISPONIBLE) from refus
        if refus.code == "MTS02":
            raise regles.SocieteNonVide(refus.message) from refus
        raise regles.SocieteNonVide(regles.MESSAGE_REINITIALISER) from refus
    _retirer_les_fichiers(company_id, societe.get("logo_url"))

    audit_repository.log(
        company_id,
        str(current_user.id),
        getattr(current_user, "email", None),
        "company.societe_de_test.delete",
        "company",
        company_id,
        {"company_name": nom},
    )
    return {"company_id": company_id, "company_name": nom, "supprimee": True}
