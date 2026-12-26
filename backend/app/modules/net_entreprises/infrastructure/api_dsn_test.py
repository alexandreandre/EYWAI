"""Client de l'API DSN de net-entreprises, environnement de TEST éditeurs seulement.

Source : guide d'implémentation de l'API DSN v6.9 du 04/09/2026
(`data/_sources/net-entreprises/`) : § 3.1 authentification, § 3.2 dépôt,
§ 3.4 retours, § 3.5 téléchargement, § 7 format des messages, § 9.1.6 code 401,
§ 10.2 adresses.

Ce client ne parle qu'aux adresses de test éditeurs : tout autre hôte est refusé
avant l'appel, y compris une adresse de téléchargement renvoyée par le serveur.
Il ne touche pas au garde-fou du dépôt réel (`NetEntreprisesApiConnector.submit_dsn`),
qui reste fermé.

Le mot de passe n'est jamais gardé ici : il est passé à `authentifier` et oublié.
"""

from __future__ import annotations

import gzip
import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit
from xml.sax import saxutils

import httpx

from app.modules.net_entreprises.domain.interfaces import NetEntreprisesError

HOTE_AUTHENTIFICATION = "test-services.net-entreprises.fr"
HOTE_DEPOT = "depot-edit.dsnrg.net-entreprises.fr"
HOTE_CONSULTATION = "consultation-edit.dsnrg.net-entreprises.fr"
HOTE_TELECHARGEMENT = "telechargement-edit.dsnrg.net-entreprises.fr"
HOTES_DE_TEST = frozenset(
    {HOTE_AUTHENTIFICATION, HOTE_DEPOT, HOTE_CONSULTATION, HOTE_TELECHARGEMENT}
)

URL_AUTHENTIFICATION = f"https://{HOTE_AUTHENTIFICATION}/authentifier/1.0/"
URL_DEPOT = f"https://{HOTE_DEPOT}/deposer-dsn/2.0/"
URL_RETOURS_FLUX = f"https://{HOTE_CONSULTATION}/lister-retours-flux/2.0/"
URL_RETOURS_DECLARANT = f"https://{HOTE_CONSULTATION}/lister-retours-declarant/2.0/"

# § 3.1.1 : « 25 – DSN Régime Général (Code 97 sur l'environnement de test éditeurs) ».
SERVICE_DSN_RG_TEST = "97"
# § 8.1 : « Client-DSN (<logiciel>/<version>; <éditeur>) ».
USER_AGENT = "Client-DSN (Martine/1.0; Martine)"
DELAI_SECONDES = 60.0

NATURES: dict[str, str] = {
    "10": "Accusé d'enregistrement ou avis de rejet",
    "11": "Certificat de conformité ou bilan d'anomalies",
    "20": "Bilan d'identification des salariés",
    "21": "Contrôles inter-déclarations",
    "50": "Accusé de distribution à l'organisme complémentaire",
    "51": "Compte rendu de l'organisme complémentaire",
    "60": "Accusé de réception de l'Urssaf",
    "61": "Compte rendu de l'Urssaf",
    "70": "Accusé de réception de l'Agirc-Arrco",
    "71": "Compte rendu de l'Agirc-Arrco",
    "92": "Accusé de réception de la DGFiP",
    "93": "Compte rendu de la DGFiP (données agrégées)",
    "94": "Taux de prélèvement à la source (DGFiP)",
    "95": "Taux sur taux (DGFiP)",
}
NATURE_TAUX_PAS = "94"


class HoteRefuse(NetEntreprisesError):
    """Adresse hors de l'environnement de test : aucun appel n'est fait."""


class AuthentificationRefusee(NetEntreprisesError):
    """Le serveur refuse les identifiants (401 ou 403). Ne pas réessayer seul."""

    def __init__(self, message: str, statut: int, realm: str = "") -> None:
        super().__init__(message)
        self.statut = statut
        self.realm = realm


class ErreurApi(NetEntreprisesError):
    """Réponse inattendue du serveur de test."""

    def __init__(self, message: str, statut: int = 0) -> None:
        super().__init__(message)
        self.statut = statut


@dataclass(frozen=True)
class Declarant:
    siret: str
    nom: str
    prenom: str


@dataclass(frozen=True)
class Jeton:
    valeur: str
    expire_le: str | None = None


@dataclass
class ResultatDepot:
    accepte: bool
    statut_http: int
    id_flux: str | None
    message: str
    brut: Any = None


@dataclass
class Retour:
    id_flux: str
    nature: str
    statut: str
    id: str | None = None
    url: str | None = None
    publication: str | None = None
    production: str | None = None

    @property
    def libelle_nature(self) -> str:
        return NATURES.get(self.nature, f"Retour de nature {self.nature}")

    @property
    def telechargeable(self) -> bool:
        return bool(self.url)


@dataclass
class ListeRetours:
    retours: list[Retour] = field(default_factory=list)
    prochain_appel_apres: str | None = None


def verifier_hote(url: str) -> str:
    """Rend l'URL si elle vise une adresse de test en HTTPS, sinon lève HoteRefuse."""
    morceaux = urlsplit(url or "")
    hote = (morceaux.hostname or "").lower()
    if morceaux.scheme != "https" or hote not in HOTES_DE_TEST:
        raise HoteRefuse(
            f"Adresse refusée ({hote or 'vide'}) : seules les adresses de test "
            "de net-entreprises sont permises."
        )
    if morceaux.port not in (None, 443):
        raise HoteRefuse(f"Port refusé ({morceaux.port}) sur {hote}.")
    return url


def _xml_identifiants(declarant: Declarant, motdepasse: str) -> bytes:
    e = saxutils.escape
    corps = (
        "<identifiants>"
        f"<siret>{e(declarant.siret)}</siret>"
        f"<nom>{e(declarant.nom)}</nom>"
        f"<prenom>{e(declarant.prenom)}</prenom>"
        f"<motdepasse>{e(motdepasse)}</motdepasse>"
        f"<service>{SERVICE_DSN_RG_TEST}</service>"
        "</identifiants>"
    )
    return corps.encode("utf-8")


def _realm(reponse: httpx.Response) -> str:
    entete = reponse.headers.get("WWW-Authenticate") or ""
    if "realm=" in entete:
        return entete.split("realm=", 1)[1].strip().strip("\"«» ")
    return entete.strip()


def _json_ou_texte(reponse: httpx.Response) -> Any:
    try:
        return reponse.json()
    except (ValueError, json.JSONDecodeError):
        return reponse.text


def _chercher(donnee: Any, cles: tuple) -> str | None:
    """Première valeur texte trouvée sous l'une des clés, à toute profondeur."""
    if isinstance(donnee, dict):
        for cle, valeur in donnee.items():
            if cle.lower() in cles and isinstance(valeur, (str, int)):
                return str(valeur)
        for valeur in donnee.values():
            trouve = _chercher(valeur, cles)
            if trouve:
                return trouve
    elif isinstance(donnee, list):
        for valeur in donnee:
            trouve = _chercher(valeur, cles)
            if trouve:
                return trouve
    return None


def _id_flux(brut: Any) -> str | None:
    """Identifiant du flux dans l'accusé ou l'avis de rejet, JSON ou XML."""
    if isinstance(brut, str):
        trouve = re.search(r"<\s*id_?flux\s*>\s*([0-9A-Za-z._-]+)\s*<", brut, re.IGNORECASE)
        return trouve.group(1) if trouve else None
    return _chercher(brut, ("idflux", "id_flux", "identifiantflux")) or _chercher(
        brut, ("id",)
    )


def lire_retours(donnee: Any) -> list[Retour]:
    """Lit `{"retours": {"flux": [{"id", "retour": [...]}]}}` (§ 3.4.4), avec tolérance."""
    if not isinstance(donnee, dict):
        return []
    racine = donnee.get("retours") or {}
    if not isinstance(racine, dict):
        return []
    flux = racine.get("flux") or []
    if isinstance(flux, dict):
        flux = [flux]
    out: list[Retour] = []
    for un_flux in flux:
        if not isinstance(un_flux, dict):
            continue
        id_flux = str(un_flux.get("id") or un_flux.get("idflux") or "")
        retours = un_flux.get("retour") or []
        if isinstance(retours, dict):
            retours = [retours]
        for r in retours:
            if not isinstance(r, dict):
                continue
            out.append(
                Retour(
                    id_flux=id_flux,
                    nature=str(r.get("nature") or "").strip(),
                    statut=str(r.get("statut") or "").strip(),
                    id=(str(r["id"]) if r.get("id") else None),
                    url=(str(r["url"]).replace(" ", "") if r.get("url") else None),
                    publication=r.get("publication"),
                    production=r.get("production"),
                )
            )
    return out


class ClientApiDsnTest:
    """Appels HTTP vers l'environnement de test. Sans état hormis le client HTTP."""

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport

    def _client(self) -> httpx.Client:
        return httpx.Client(
            transport=self._transport,
            timeout=DELAI_SECONDES,
            follow_redirects=False,
            headers={"User-Agent": USER_AGENT},
        )

    def authentifier(self, declarant: Declarant, motdepasse: str) -> Jeton:
        """§ 3.1 : une seule requête, jamais de nouvel essai sur refus."""
        url = verifier_hote(URL_AUTHENTIFICATION)
        with self._client() as client:
            reponse = client.post(
                url,
                content=_xml_identifiants(declarant, motdepasse),
                headers={"Content-Type": "application/xml"},
            )
        if reponse.status_code in (401, 403):
            realm = _realm(reponse)
            raise AuthentificationRefusee(
                f"Connexion refusée par net-entreprises (HTTP {reponse.status_code}"
                + (f", « {realm} »" if realm else "")
                + "). Aucun nouvel essai : vérifier le compte sur le site de test d'abord.",
                reponse.status_code,
                realm,
            )
        if reponse.status_code != 200:
            raise ErreurApi(
                f"Authentification : réponse HTTP {reponse.status_code} inattendue.",
                reponse.status_code,
            )
        valeur = reponse.text.strip()
        if not valeur:
            raise ErreurApi("Authentification : jeton vide.", 200)
        return Jeton(valeur=valeur, expire_le=reponse.headers.get("Expires"))

    @staticmethod
    def _autorisation(jeton: Jeton) -> dict[str, str]:
        return {"Authorization": f"DSNLogin jeton={jeton.valeur}"}

    def deposer(self, jeton: Jeton, contenu_dsn: bytes) -> ResultatDepot:
        """§ 3.2 et § 7 : flux DSN en ISO-8859-1, compressé en gzip, un seul S20."""
        url = verifier_hote(URL_DEPOT)
        with self._client() as client:
            reponse = client.post(
                url,
                content=gzip.compress(contenu_dsn),
                headers={
                    **self._autorisation(jeton),
                    "Content-Type": "text/plain; charset=iso-8859-1",
                    "Content-Encoding": "gzip",
                    "Accept-Encoding": "gzip",
                },
            )
        if reponse.status_code in (401, 403):
            raise AuthentificationRefusee(
                f"Dépôt refusé : jeton refusé (HTTP {reponse.status_code}, « {_realm(reponse)} »).",
                reponse.status_code,
                _realm(reponse),
            )
        brut = _json_ou_texte(reponse)
        id_flux = _id_flux(brut)
        if reponse.status_code == 200:
            return ResultatDepot(
                accepte=True,
                statut_http=200,
                id_flux=id_flux,
                message="Accusé d'enregistrement reçu : la DSN de test est prise en charge.",
                brut=brut,
            )
        if reponse.status_code == 422:
            return ResultatDepot(
                accepte=False,
                statut_http=422,
                id_flux=id_flux,
                message="Avis de rejet : la DSN de test n'est pas prise en charge.",
                brut=brut,
            )
        raise ErreurApi(
            f"Dépôt : réponse HTTP {reponse.status_code} inattendue.", reponse.status_code
        )

    def _lister(self, jeton: Jeton, url: str) -> ListeRetours:
        verifier_hote(url)
        with self._client() as client:
            reponse = client.get(url, headers=self._autorisation(jeton))
        if reponse.status_code in (401, 403):
            raise AuthentificationRefusee(
                f"Consultation refusée (HTTP {reponse.status_code}, « {_realm(reponse)} »).",
                reponse.status_code,
                _realm(reponse),
            )
        if reponse.status_code != 200:
            raise ErreurApi(
                f"Consultation : réponse HTTP {reponse.status_code} inattendue.",
                reponse.status_code,
            )
        return ListeRetours(
            retours=lire_retours(_json_ou_texte(reponse)),
            prochain_appel_apres=reponse.headers.get("Expires"),
        )

    def lister_retours_flux(self, jeton: Jeton, id_flux: str) -> ListeRetours:
        """§ 3.4.1 : retours d'un flux déposé."""
        propre = "".join(c for c in (id_flux or "") if c.isalnum() or c in ".-_")
        if not propre:
            raise ErreurApi("Identifiant de flux vide.")
        return self._lister(jeton, f"{URL_RETOURS_FLUX}{propre}")

    def lister_retours_declarant(
        self, jeton: Jeton, debut: str, fin: str | None = None
    ) -> ListeRetours:
        """§ 3.4.2 : retours publiés sur une plage (yyyyMMddHHmmss)."""
        for valeur in (debut, fin):
            if valeur is not None and (len(valeur) != 14 or not valeur.isdigit()):
                raise ErreurApi(f"Date de plage invalide : {valeur}")
        suffixe = debut + (f"/{fin}" if fin else "")
        return self._lister(jeton, f"{URL_RETOURS_DECLARANT}{suffixe}")

    def telecharger(self, jeton: Jeton, url: str) -> bytes:
        """§ 3.5 : l'URL vient de la liste des retours, son hôte est revérifié."""
        verifier_hote(url)
        with self._client() as client:
            reponse = client.get(
                url, headers={**self._autorisation(jeton), "Accept-Encoding": "gzip"}
            )
        if reponse.status_code in (401, 403):
            raise AuthentificationRefusee(
                f"Téléchargement refusé (HTTP {reponse.status_code}).", reponse.status_code
            )
        if reponse.status_code == 410:
            raise ErreurApi("Ce retour n'est plus disponible (plus de 3 mois).", 410)
        if reponse.status_code != 200:
            raise ErreurApi(
                f"Téléchargement : réponse HTTP {reponse.status_code} inattendue.",
                reponse.status_code,
            )
        return reponse.content
