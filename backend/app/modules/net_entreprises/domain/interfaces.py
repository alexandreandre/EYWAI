"""Ports (interfaces) du domaine net_entreprises.

Le connecteur abstrait permet de brancher différentes implémentations (manuel, API
certificat, API déclarant) sans modifier la couche application.
"""

from __future__ import annotations

from typing import Any, Dict, Optional, Protocol, runtime_checkable

from app.modules.net_entreprises.domain.value_objects import (
    ConnectionTestResult,
    IjDecomptesFetchResult,
    TransmissionResult,
)


class NetEntreprisesError(Exception):
    """Erreur générique côté connecteur Net-entreprises."""


class NetEntreprisesNotConfigured(NetEntreprisesError):
    """La connexion API n'est pas configurée / pas encore branchée."""


MESSAGE_SOCIETE_DE_TEST = (
    "Société de test : ses DSN sont des fichiers d'essai, aucune n'est déposée sur "
    "net-entreprises en son nom. Rien n'est marqué comme déposé."
)


class DepotRefuseSocieteDeTest(ValueError):
    """Aucune DSN d'une société de test n'est déposée ni marquée déposée.

    Pendant de la garde de la migration 20261203000000, qui refuse la marque
    « société de test » à une société dont une DSN est partie.
    """

    def __init__(self, message: str = MESSAGE_SOCIETE_DE_TEST) -> None:
        super().__init__(message)


@runtime_checkable
class AbstractNetEntreprisesConnector(Protocol):
    """Contrat d'un connecteur Net-entreprises.

    Toute implémentation DOIT être tolérante : ne jamais laisser remonter
    d'exception non maîtrisée vers l'appelant de production (le service encapsule
    déjà les appels, mais les connecteurs renvoient un résultat structuré).
    """

    mode: str

    def test_connection(self, config: Dict[str, Any]) -> ConnectionTestResult:
        """Teste la connexion avec la config fournie."""
        ...

    def submit_dsn(
        self,
        config: Dict[str, Any],
        xml_content: bytes,
        metadata: Dict[str, Any],
    ) -> TransmissionResult:
        """Dépose le fichier DSN et retourne le résultat de la transmission."""
        ...

    def get_status(
        self, config: Dict[str, Any], net_entreprises_ref: str
    ) -> Optional[TransmissionResult]:
        """Récupère le statut d'un dépôt précédent (accusé / CRM)."""
        ...

    def fetch_ij_decomptes(
        self,
        config: Dict[str, Any],
        *,
        period: str,
        siret: str,
    ) -> IjDecomptesFetchResult:
        """Récupère les décomptes IJSS CPAM pour une période."""
        ...
