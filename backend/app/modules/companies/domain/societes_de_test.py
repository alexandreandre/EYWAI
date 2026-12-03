"""Sociétés de test : des sociétés fictives où l'on essaie Martine sans toucher aux vraies.

Un expert-comptable ou une RH y dépose des DSN et y lance des paies d'essai. Une société
de test porte la marque `companies.societe_de_test` (migration 20261203000000) : la base
refuse de la poser sur une société dont une DSN a réellement été envoyée.

En libre-service, un compte qui est RH ou admin d'au moins une société crée une société
vierge (sans groupe, sans SIRET, sans convention), dont il est le seul à avoir l'accès.
Cinq au plus par compte. Il peut la supprimer tant qu'elle n'a ni salarié ni bulletin ;
sinon, il la vide d'abord avec « Réinitialiser ».

Règles pures : rien ici ne lit la base.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

LIMITE_PAR_COMPTE = 5
PREFIXE = "Test — "
LONGUEUR_MIN = 2
LONGUEUR_MAX = 80
ROLES_CREATEURS = frozenset({"admin", "rh"})
ROLE_DU_CREATEUR = "rh"

# « Test — », « test - », « TEST : » déjà tapés en tête du nom : on ne les double pas.
_PREFIXE_TAPE = re.compile(r"^\s*test\s*[—–\-:]\s*", re.IGNORECASE)

MESSAGE_REINITIALISER = (
    "Cette société de test a des salariés ou des bulletins. Videz-la d'abord avec "
    "« Réinitialiser », puis supprimez-la."
)


class SocieteDeTestRefusee(Exception):
    """Refus métier, avec le statut HTTP qui le dit le mieux."""

    statut = 400


class NomInvalide(SocieteDeTestRefusee):
    statut = 400


class CreationNonPermise(SocieteDeTestRefusee):
    statut = 403


class LimiteAtteinte(SocieteDeTestRefusee):
    statut = 409


class SocieteIntrouvable(SocieteDeTestRefusee):
    statut = 404


class PasUneSocieteDeTest(SocieteDeTestRefusee):
    statut = 400


class SuppressionNonPermise(SocieteDeTestRefusee):
    statut = 403


class ConfirmationIncorrecte(SocieteDeTestRefusee):
    statut = 400


class SocieteNonVide(SocieteDeTestRefusee):
    statut = 409


class FonctionnaliteIndisponible(SocieteDeTestRefusee):
    statut = 503


MESSAGE_INDISPONIBLE = (
    "Les sociétés de test ne sont pas encore ouvertes : la base attend sa mise à jour. "
    "Réessayez plus tard."
)


def nom_de_societe_de_test(saisi: str | None) -> str:
    """Le nom affiché : celui saisi, espaces resserrés, précédé de « Test — »."""
    nom = " ".join((saisi or "").split())
    nom = _PREFIXE_TAPE.sub("", nom).strip()
    if len(nom) < LONGUEUR_MIN:
        raise NomInvalide(
            f"Donnez un nom d'au moins {LONGUEUR_MIN} caractères à la société de test."
        )
    if len(nom) > LONGUEUR_MAX:
        raise NomInvalide(
            f"Le nom de la société de test ne dépasse pas {LONGUEUR_MAX} caractères."
        )
    return f"{PREFIXE}{nom}"


def avec_prefixe_de_test(nom: str | None) -> str:
    """Le nom d'une société de test garde « Test — », même réécrit par une DSN.

    Sans contrôle de longueur : le nom vient alors d'une déclaration, pas d'une saisie.
    """
    reste = _PREFIXE_TAPE.sub("", " ".join((nom or "").split())).strip()
    return f"{PREFIXE}{reste}" if reste else PREFIXE.strip()


def peut_creer(
    est_admin_plateforme: bool, acces: Iterable[tuple[str | None, bool]]
) -> bool:
    """RH ou admin d'au moins une société, hors compte en consultation.

    `acces` : (rôle, lecture_seule) de chaque accès actif du compte. Un compte en
    consultation ne modifie rien, nulle part (app/core/consultation.py).
    """
    if est_admin_plateforme:
        return True
    acces = list(acces)
    if any(lecture_seule for _, lecture_seule in acces):
        return False
    return any(role in ROLES_CREATEURS for role, _ in acces)


def limite_atteinte(deja_creees: int) -> bool:
    return deja_creees >= LIMITE_PAR_COMPTE


def message_limite() -> str:
    return (
        f"Vous avez déjà créé {LIMITE_PAR_COMPTE} sociétés de test, le maximum par compte. "
        "Supprimez-en une pour en créer une autre."
    )


def peut_supprimer(
    user_id: str,
    est_admin_plateforme: bool,
    role_dans_la_societe: str | None,
    createur: str | None,
) -> bool:
    """Son créateur, un admin de la société ou un admin de la plateforme."""
    if est_admin_plateforme:
        return True
    if role_dans_la_societe is None:
        return False
    if createur and str(createur) == str(user_id):
        return True
    return role_dans_la_societe == "admin"


def confirmation_valide(saisie: str | None, nom: str | None) -> bool:
    """Le nom tapé pour confirmer : à l'identique, aux espaces près."""
    def norme(texte: str | None) -> str:
        return " ".join((texte or "").split())

    return bool(norme(nom)) and norme(saisie) == norme(nom)
