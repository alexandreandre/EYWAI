"""Réglages DSN d'une société, lus et modifiés depuis l'application.

Jusqu'ici, la table ``company_dsn_settings`` ne se remplissait que par les
scripts de reprise (``backend/scripts/dsn_settings_reprise.py``) : une société
créée dans l'application, celle d'un cabinet par exemple, n'avait aucun moyen
de saisir son émetteur ni ses contacts, et sa DSN restait bloquée (retour de
l'expert-comptable du 16/12/2026).

Deux gestes :

- reprendre une DSN déjà déposée : en-tête, contacts, organismes et versements
  sont repris tels quels (``extraire_depuis_dsn``), à condition que le fichier
  soit bien celui de cette société (SIREN de l'entreprise déclarée) ;
- corriger à la main l'émetteur, les contacts, le NAF et l'IDCC. Les blocs repris
  du cabinet (organismes, versements, rubriques d'établissement, assujettissements)
  ne se modifient pas ici et restent tels quels.
"""

from __future__ import annotations

import dataclasses
import re
from typing import Any, Dict, List, Mapping, Optional

from app.modules.dsn_export.domain.conformance import lire_rubriques
from app.modules.dsn_export.domain.settings import (
    SOURCE_REPRISE,
    ContactDeclaration,
    DsnSettings,
    extraire_depuis_dsn,
    identifiant_urssaf,
    normaliser_idcc,
    normaliser_naf,
    normaliser_telephone,
)

#: Champs simples que la gestionnaire corrige à la main.
CHAMPS_MODIFIABLES = (
    "emetteur_siren",
    "emetteur_nic",
    "emetteur_raison_sociale",
    "emetteur_rue",
    "emetteur_code_postal",
    "emetteur_ville",
    "contact_emetteur_nom",
    "contact_emetteur_email",
    "contact_emetteur_telephone",
    "naf",
    "idcc",
)

RUBRIQUE_SIREN_ENTREPRISE = "S21.G00.06.001"


class RepriseRefusee(ValueError):
    """Le fichier ne peut pas servir de modèle pour cette société."""


def _chiffres(valeur: Any) -> str:
    return re.sub(r"\D", "", str(valeur or ""))


def _texte(valeur: Any) -> str:
    return str(valeur or "").strip()


def source_de_l_urssaf(societe: Mapping[str, Any], parametres: DsnSettings) -> Optional[str]:
    """D'où vient le SIRET de l'Urssaf destinataire, None s'il manque."""
    if not identifiant_urssaf(dict(societe), parametres):
        return None
    for versement in parametres.versements:
        organisme = str(versement.get("organisme") or "")
        if versement.get("urssaf") and organisme.isdigit() and len(organisme) == 14:
            return "reprise_dsn"
    return "fiche_societe"


def resume(societe: Mapping[str, Any], parametres: DsnSettings) -> Dict[str, Any]:
    """Ce que l'écran affiche : les champs modifiables, les manques, l'Urssaf."""
    return {
        **{champ: getattr(parametres, champ) for champ in CHAMPS_MODIFIABLES},
        "contacts_declaration": [
            dataclasses.asdict(contact) for contact in parametres.contacts_declaration
        ],
        "manques": parametres.manques(),
        "complet": parametres.est_complet(),
        "urssaf_siret": identifiant_urssaf(dict(societe), parametres) or None,
        "urssaf_source": source_de_l_urssaf(societe, parametres),
        "nombre_versements": len(parametres.versements),
        "nombre_organismes_complementaires": len(parametres.organismes_complementaires),
        "source": parametres.source,
        "source_fichier": parametres.source_fichier or None,
        "source_date": parametres.source_date or None,
    }


def _contacts(bruts: Any) -> List[ContactDeclaration]:
    contacts: List[ContactDeclaration] = []
    for brut in bruts or []:
        if not isinstance(brut, Mapping):
            continue
        contact = ContactDeclaration(
            nom=_texte(brut.get("nom")),
            telephone=normaliser_telephone(brut.get("telephone")),
            email=_texte(brut.get("email")),
            code_destinataire=_chiffres(brut.get("code_destinataire")).zfill(2)[:2] or "01",
        )
        if contact.nom or contact.email or contact.telephone:
            contacts.append(contact)
    return contacts


def appliquer_modifications(
    parametres: DsnSettings, modifications: Mapping[str, Any]
) -> DsnSettings:
    """Les corrections de la gestionnaire, sans toucher aux blocs repris du cabinet.

    Une clé absente ne change rien ; une clé présente à vide efface la valeur.
    """
    valeurs: Dict[str, Any] = {}
    for champ in CHAMPS_MODIFIABLES:
        if champ not in modifications:
            continue
        brut = modifications.get(champ)
        if champ == "naf":
            valeurs[champ] = normaliser_naf(brut)
        elif champ == "idcc":
            valeurs[champ] = normaliser_idcc(brut)
        elif champ == "contact_emetteur_telephone":
            valeurs[champ] = normaliser_telephone(brut)
        elif champ in ("emetteur_siren", "emetteur_nic", "emetteur_code_postal"):
            valeurs[champ] = _chiffres(brut)
        else:
            valeurs[champ] = _texte(brut)
    if "contacts_declaration" in modifications:
        valeurs["contacts_declaration"] = _contacts(modifications.get("contacts_declaration"))
    return dataclasses.replace(parametres, **valeurs)


def erreurs_de_saisie(parametres: DsnSettings) -> List[str]:
    """Formats que DSN-VAL refuserait, dits avant d'enregistrer."""
    erreurs: List[str] = []
    if parametres.emetteur_siren and len(parametres.emetteur_siren) != 9:
        erreurs.append("Le SIREN de l'émetteur compte 9 chiffres.")
    if parametres.emetteur_nic and len(parametres.emetteur_nic) != 5:
        erreurs.append("Le NIC de l'émetteur compte 5 chiffres.")
    if parametres.emetteur_code_postal and len(parametres.emetteur_code_postal) != 5:
        erreurs.append("Le code postal de l'émetteur compte 5 chiffres.")
    adresses = [parametres.contact_emetteur_email] + [
        c.email for c in parametres.contacts_declaration
    ]
    if any(a and "@" not in a for a in adresses):
        erreurs.append("Une adresse électronique de contact n'est pas valide.")
    return erreurs


def siren_de_la_societe(societe: Mapping[str, Any]) -> str:
    siren = _chiffres(societe.get("siren"))
    if len(siren) == 9:
        return siren
    siret = _chiffres(societe.get("siret"))
    return siret[:9] if len(siret) >= 9 else ""


def reprendre(
    societe: Mapping[str, Any], contenu: bytes, *, fichier: str = ""
) -> DsnSettings:
    """Le paramétrage d'une DSN déposée, si elle est bien celle de la société."""
    rubriques = lire_rubriques(contenu)
    if not any(code.startswith("S10.G00.01.") for code, _ in rubriques):
        raise RepriseRefusee(
            "Ce fichier n'est pas une DSN lisible : choisissez le fichier .dsn ou .txt "
            "déposé sur net-entreprises."
        )
    declaree = next(
        (_chiffres(v) for code, v in rubriques if code == RUBRIQUE_SIREN_ENTREPRISE), ""
    )
    attendue = siren_de_la_societe(societe)
    if declaree and attendue and declaree != attendue:
        raise RepriseRefusee(
            f"Cette DSN déclare l'entreprise de SIREN {declaree}, pas celle-ci "
            f"({attendue}). Choisissez une DSN de cette société."
        )
    parametres = extraire_depuis_dsn(contenu, fichier=fichier)
    return dataclasses.replace(parametres, source=SOURCE_REPRISE, source_fichier=fichier)


def fusionner_reprise(existant: DsnSettings, repris: DsnSettings) -> DsnSettings:
    """La reprise remplace l'en-tête, les contacts et les versements, mais ne perd
    pas ce qu'une DSN ne porte pas toujours : les contrats des organismes
    complémentaires (repris des fiches de paramétrage OC) et la quotité des
    forfaits jours, gardés quand le fichier n'en dit rien."""
    return dataclasses.replace(
        repris,
        organismes_complementaires=repris.organismes_complementaires
        or existant.organismes_complementaires,
        quotite_forfait_jours=repris.quotite_forfait_jours or existant.quotite_forfait_jours,
        rubriques_etablissement=repris.rubriques_etablissement
        or existant.rubriques_etablissement,
    )
