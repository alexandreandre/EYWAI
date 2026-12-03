"""Périmètre d'un import DSN : qui importe, et vers quelles sociétés (E4, 30/11/2026).

L'import DSN était réservé à l'équipe Martine (super admin), qui importe vers
n'importe quelle société : rien ne change pour elle. Un RH ou un administrateur
de société importe désormais lui aussi, mais seulement vers ses sociétés. Chaque
SIRET du fichier se résout ainsi :

- société où il est RH ou administrateur : l'import va vers elle ;
- société existante où il ne l'est pas : refus, rien n'est écrit, et le message
  ne dit pas son nom (un autre client de Martine) ;
- SIRET inconnu : la société est créée, sans groupe, et reçoit les mêmes accès
  (utilisateurs et rôles) que la société active de l'importeur.

Le périmètre voyage avec l'import (aperçu, validation en arrière-plan) et
s'active autour du travail par `perimetre_actif` : les lectures du dépôt qui
traversent les sociétés (salarié par NIR dans toute la base, société par SIRET
ou par identifiant) le consultent et ne rendent rien hors du périmètre. Une
écriture vers une société d'un autre client ne peut donc pas partir, même par un
chemin que le contrôle des SIRET aurait manqué.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

#: Les rôles d'une société qui importent ses DSN. Le collaborateur RH, le rôle
#: personnalisé et le compte en consultation ne le font pas.
ROLES_QUI_IMPORTENT = frozenset({"admin", "rh"})

#: Refus de la route quand le compte n'est RH ou administrateur nulle part.
MESSAGE_SANS_DROIT = (
    "L'import des DSN est réservé aux responsables RH et aux administrateurs de la "
    "société. Demandez à l'administrateur de votre société de vous en donner le rôle."
)


class ImportRefuse(PermissionError):
    """Refus d'un import pour une raison d'accès : rien n'a été écrit."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


def siret_lisible(siret: str) -> str:
    """« 12345678900012 » → « 123 456 789 00012 »."""
    s = "".join(ch for ch in str(siret or "") if ch.isdigit())
    if len(s) != 14:
        return str(siret or "")
    return f"{s[:3]} {s[3:6]} {s[6:9]} {s[9:]}"


def message_siret_d_un_autre_compte(siret: str) -> str:
    """Le refus d'un SIRET déjà suivi par un autre compte, sans le nom de la société.

    Court (l'écran tronque au-delà de 220 caractères)."""
    return (
        f"L'établissement {siret_lisible(siret)} de ce fichier est suivi dans Martine par "
        "un autre compte : rien n'a été importé. S'il est à vous, demandez à son "
        "administrateur de vous y donner accès."
    )


MESSAGE_SOCIETE_CIBLE_HORS_PERIMETRE = (
    "Vous n'avez pas accès à la société choisie pour cet import. Rien n'a été importé."
)


@dataclass
class PerimetreImport:
    """Qui importe, et les sociétés où il en a le droit.

    `societes` : celles où il est RH ou administrateur. `creees` : celles que
    l'import en cours vient de créer (elles reçoivent ses accès). Pour le super
    admin, tout est couvert.

    `societe_de_test` : la société active, quand c'est une société de test. Le
    dépôt va alors dans elle seule, super admin compris : aucune autre société
    (une vraie qui aurait le même SIRET, un salarié du même NIR ailleurs) n'est
    lue ni écrite.
    """

    user_id: str
    super_admin: bool = False
    societes: frozenset[str] = frozenset()
    societe_active: str | None = None
    creees: set[str] = field(default_factory=set)
    societe_de_test: str | None = None

    def couvre(self, company_id: Any) -> bool:
        cid = str(company_id or "")
        if self.societe_de_test:
            return cid == self.societe_de_test
        if self.super_admin:
            return True
        return bool(cid) and (cid in self.societes or cid in self.creees)

    @property
    def restreint(self) -> bool:
        """L'import est-il limité ? Toujours pour un RH ; pour le super admin,
        seulement dans une société de test."""
        return not self.super_admin or bool(self.societe_de_test)

    def societes_visibles(self) -> frozenset[str]:
        """Les sociétés où les lectures du dépôt peuvent chercher."""
        if self.societe_de_test:
            return frozenset({self.societe_de_test})
        return frozenset(self.societes | self.creees)

    def vers_dict(self) -> dict[str, Any]:
        """Ce que le lot garde de son auteur : ni la liste de ses sociétés (un
        collègue qui voit le lot n'a pas à les connaître)."""
        return {
            "user_id": self.user_id,
            "super_admin": self.super_admin,
            "societe_active": self.societe_active,
            "societe_de_test": self.societe_de_test,
        }


def perimetre_de_l_utilisateur(user: Any) -> PerimetreImport | None:
    """Le périmètre d'un compte, ou None s'il n'importe nulle part.

    Le super admin importe partout. Un autre compte importe vers les sociétés où il
    est RH ou administrateur, hors consultation, et seulement si sa société active
    en fait partie : c'est d'elle qu'une société créée par l'import reçoit ses accès.
    """
    user_id = str(user.id or "")
    if user.is_platform_admin:
        return PerimetreImport(user_id=user_id, super_admin=True)
    societes = frozenset(
        str(acces.company_id)
        for acces in user.accessible_companies or []
        if acces.role in ROLES_QUI_IMPORTENT and not getattr(acces, "lecture_seule", False)
    )
    active = str(user.active_company_id) if user.active_company_id else None
    if not societes or active not in societes:
        return None
    return PerimetreImport(user_id=user_id, societes=societes, societe_active=active)


_COURANT: ContextVar[PerimetreImport | None] = ContextVar(
    "perimetre_import_dsn", default=None
)


@contextmanager
def perimetre_actif(perimetre: PerimetreImport | None) -> Iterator[None]:
    """Restreint les lectures du dépôt au périmètre, le temps du bloc.

    Sans périmètre, ou pour le super admin hors société de test, rien n'est
    restreint : comportement d'avant."""
    if perimetre is None or not perimetre.restreint:
        yield
        return
    jeton = _COURANT.set(perimetre)
    try:
        yield
    finally:
        _COURANT.reset(jeton)


def perimetre_courant() -> PerimetreImport | None:
    """Le périmètre restreint en cours, ou None (super admin hors société de test,
    hors import)."""
    return _COURANT.get()


# --- SIRET du fichier ---------------------------------------------------------


def _siret_de_la_reference(source_ref: str) -> str:
    parties = str(source_ref or "").split(":")
    return parties[1] if len(parties) > 1 else ""


def sirets_des_elements(
    items: Iterable[Mapping[str, Any]],
    payload_edits: Mapping[str, Mapping[str, Any]] | None = None,
) -> list[str]:
    """Tous les SIRET qu'un import touchera : ceux des établissements (corrigés à
    l'aperçu compris), ceux des références des salariés, cumuls, absences, sorties."""
    edits = payload_edits or {}
    vus: dict[str, None] = {}
    for it in items:
        payload = it.get("mapped_payload") or {}
        candidats = [payload.get("siret"), _siret_de_la_reference(str(it.get("source_ref") or ""))]
        if it.get("item_type") == "establishment":
            candidats.append((edits.get(str(it.get("source_ref") or "")) or {}).get("siret"))
        for siret in candidats:
            s = "".join(ch for ch in str(siret or "") if ch.isdigit())
            if len(s) == 14:
                vus.setdefault(s, None)
    return list(vus)


def verifier_les_sirets(
    sirets: Iterable[str],
    perimetre: PerimetreImport | None,
    trouver_societe: Callable[[str], Mapping[str, Any] | None],
    *,
    target_company_id: str | None = None,
) -> dict[str, str | None]:
    """{siret: société existante ou None (à créer)} ; lève `ImportRefuse` au premier
    SIRET d'une société hors du périmètre, ou si la société cible n'en est pas.

    `trouver_societe` lit la base sans restriction : c'est elle qui sait qu'un
    SIRET existe ailleurs. Le super admin passe sans contrôle."""
    resolus: dict[str, str | None] = {}
    if target_company_id and perimetre is not None and not perimetre.couvre(target_company_id):
        raise ImportRefuse(MESSAGE_SOCIETE_CIBLE_HORS_PERIMETRE)
    for siret in sirets:
        societe = trouver_societe(siret)
        cid = str(societe["id"]) if societe and societe.get("id") else None
        if cid and perimetre is not None and not perimetre.couvre(cid):
            raise ImportRefuse(message_siret_d_un_autre_compte(siret))
        resolus[siret] = cid
    return resolus


# --- Corrections de l'aperçu ---------------------------------------------------

#: Ce qu'un RH peut corriger à l'aperçu (les champs de l'écran). Les corrections
#: se versent telles quelles dans la fiche du salarié : une colonne hors de cette
#: liste (`company_id`, `user_id`, `email`…) déplacerait une fiche chez un autre
#: client ou prendrait un compte.
CHAMPS_CORRIGEABLES = frozenset(
    {
        "company_name",
        "raison_sociale",
        "group_name",
        "siret",
        "first_name",
        "last_name",
        "nom_usage",
        "nir",
        "hire_date",
        "contract_end_date",
        "job_title",
        "salaire_brut",
        "salaire_de_base",
        "is_temps_partiel",
        "duree_hebdomadaire",
    }
)


def corrections_permises(
    payload_edits: Mapping[str, Mapping[str, Any]] | None,
) -> dict[str, dict[str, Any]]:
    """Les corrections d'aperçu d'un RH, réduites aux champs de l'écran."""
    return {
        str(ref): {k: v for k, v in (champs or {}).items() if k in CHAMPS_CORRIGEABLES}
        for ref, champs in (payload_edits or {}).items()
        if isinstance(champs, Mapping)
    }


# --- Lots visibles ------------------------------------------------------------


def societes_du_lot(batch: Mapping[str, Any]) -> set[str]:
    """Les sociétés qu'un lot vise : cible, sociétés résolues à l'aperçu, celles
    que la validation a créées ou mises à jour."""
    summary = batch.get("summary") or {}
    societes: set[str] = set()
    if summary.get("target_company_id"):
        societes.add(str(summary["target_company_id"]))
    for cid in (summary.get("sirets_resolus") or {}).values():
        if cid:
            societes.add(str(cid))
    rapport = summary.get("commit_report") or {}
    if rapport.get("target_company_id"):
        societes.add(str(rapport["target_company_id"]))
    for cid in (rapport.get("companies") or {}).values():
        if cid:
            societes.add(str(cid))
    return societes


def lot_visible(batch: Mapping[str, Any] | None, perimetre: PerimetreImport | None) -> bool:
    """Un RH voit les lots qui ne visent que ses sociétés : les siens (une société
    encore à créer y compris), et ceux d'un autre compte sur ses seules sociétés.

    Un lot d'un autre compte dont un SIRET n'est pas encore une société reste
    caché ; un lot qui vise une société dont il a perdu l'accès aussi, même s'il
    l'a déposé lui-même."""
    if not batch:
        return False
    if perimetre is None or perimetre.super_admin:
        return True
    summary = batch.get("summary") or {}
    if summary.get("espace") != "societe":
        # Un lot de l'équipe Martine (ou d'avant l'import par le RH) a été lu sans
        # périmètre : il peut nommer la société d'un autre client (salarié déjà
        # présent ailleurs). Il reste à l'équipe Martine.
        return False
    societes = societes_du_lot(batch)
    if not all(perimetre.couvre(c) for c in societes):
        return False
    if str(batch.get("uploaded_by") or "") == perimetre.user_id:
        return True
    creees = (summary.get("commit_report") or {}).get("companies") or {}
    sirets_inconnus = [
        s
        for s, cid in (summary.get("sirets_resolus") or {}).items()
        if not cid and not creees.get(s)
    ]
    return bool(societes) and not sirets_inconnus
