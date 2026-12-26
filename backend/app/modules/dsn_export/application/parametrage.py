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
- corriger à la main l'émetteur, les contacts, le NAF, l'IDCC et l'Urssaf qui
  encaisse (son SIRET, l'IBAN et le BIC du prélèvement). Les autres blocs repris
  du cabinet (organismes complémentaires, autres versements, rubriques
  d'établissement, assujettissements) ne se modifient pas ici et restent tels quels.

L'Urssaf se saisissait jusqu'ici dans le « N° URSSAF » de la fiche société, que
seule l'équipe Martine peut modifier : un cabinet ne trouvait pas où le mettre
(courriel de l'expert-comptable du 16/12/2026).
"""

from __future__ import annotations

import dataclasses
import re
from typing import Any, Dict, List, Mapping, Optional

from app.modules.dsn_export.domain.contrats_complementaires import contrats_saisis
from app.modules.dsn_export.domain.conformance import lire_rubriques
from app.shared.utils.iban import iban_problem, normalize_iban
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

#: Urssaf qui encaisse : SIRET (S21.G00.20.001 et 22.001), IBAN et BIC du prélèvement.
CHAMPS_URSSAF = ("urssaf_siret", "urssaf_iban", "urssaf_bic")

#: Mode de paiement d'un versement saisi : prélèvement SEPA (S21.G00.20.010).
MODE_PRELEVEMENT = "05"

_BIC = re.compile(r"^[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?$")


class RepriseRefusee(ValueError):
    """Le fichier ne peut pas servir de modèle pour cette société."""


def _chiffres(valeur: Any) -> str:
    return re.sub(r"\D", "", str(valeur or ""))


def _texte(valeur: Any) -> str:
    return str(valeur or "").strip()


def versement_urssaf(parametres: DsnSettings) -> Optional[Dict[str, Any]]:
    """Le versement à l'Urssaf, repris d'une DSN ou saisi ; None s'il n'y en a pas."""
    return next((v for v in parametres.versements if v.get("urssaf")), None)


def source_de_l_urssaf(societe: Mapping[str, Any], parametres: DsnSettings) -> Optional[str]:
    """D'où vient le SIRET de l'Urssaf destinataire, None s'il manque."""
    if not identifiant_urssaf(dict(societe), parametres):
        return None
    for versement in parametres.versements:
        organisme = str(versement.get("organisme") or "")
        if versement.get("urssaf") and organisme.isdigit() and len(organisme) == 14:
            return "saisie" if versement.get("saisi") else "reprise_dsn"
    return "fiche_societe"


def manques_de_la_societe(societe: Mapping[str, Any], parametres: DsnSettings) -> List[str]:
    """Ce qui manque pour déposer : les manques de l'en-tête, puis l'Urssaf."""
    manques = list(parametres.manques())
    if not identifiant_urssaf(dict(societe), parametres):
        manques.append("SIRET de l'Urssaf destinataire")
    urssaf = versement_urssaf(parametres)
    prelevement = str((urssaf or {}).get("mode") or MODE_PRELEVEMENT) == MODE_PRELEVEMENT
    if urssaf and prelevement and not urssaf.get("iban"):
        manques.append("IBAN du prélèvement Urssaf")
    return manques


def resume(societe: Mapping[str, Any], parametres: DsnSettings) -> Dict[str, Any]:
    """Ce que l'écran affiche : les champs modifiables, les manques, l'Urssaf."""
    manques = manques_de_la_societe(societe, parametres)
    urssaf = versement_urssaf(parametres) or {}
    return {
        **{champ: getattr(parametres, champ) for champ in CHAMPS_MODIFIABLES},
        "contacts_declaration": [
            dataclasses.asdict(contact) for contact in parametres.contacts_declaration
        ],
        "manques": manques,
        "complet": not manques,
        "urssaf_siret": identifiant_urssaf(dict(societe), parametres) or None,
        "urssaf_source": source_de_l_urssaf(societe, parametres),
        "urssaf_iban": str(urssaf.get("iban") or ""),
        "urssaf_bic": str(urssaf.get("bic") or ""),
        "nombre_versements": len(parametres.versements),
        "nombre_organismes_complementaires": len(parametres.organismes_complementaires),
        "organismes_complementaires": [dict(c) for c in parametres.organismes_complementaires],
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
    if any(champ in modifications for champ in CHAMPS_URSSAF):
        valeurs["versements"] = _versements_avec_urssaf(parametres.versements, modifications)
    if "organismes_complementaires" in modifications:
        # Contrats saisis à la main (lot OC) : la liste envoyée remplace l'ancienne.
        valeurs["organismes_complementaires"] = contrats_saisis(
            modifications.get("organismes_complementaires") or []
        )
    return dataclasses.replace(parametres, **valeurs)


def _versements_avec_urssaf(
    versements: List[Dict[str, Any]], modifications: Mapping[str, Any]
) -> List[Dict[str, Any]]:
    """Les versements, celui de l'Urssaf mis à jour (créé s'il manque, retiré si
    son SIRET est effacé). Les autres organismes ne bougent pas. Un versement
    repris d'une DSN et laissé tel quel garde sa provenance."""
    copies = [dict(v) for v in versements]
    index = next((i for i, v in enumerate(copies) if v.get("urssaf")), None)
    actuel = copies[index] if index is not None else {}
    siret = (
        _chiffres(modifications.get("urssaf_siret"))
        if "urssaf_siret" in modifications
        else str(actuel.get("organisme") or "")
    )
    if not siret:
        if index is not None:
            del copies[index]
        return copies
    if index is None:
        # Un versement repris sans marque Urssaf mais du même organisme : c'est lui.
        index = next(
            (i for i, v in enumerate(copies) if str(v.get("organisme") or "") == siret), None
        )
        actuel = copies[index] if index is not None else {}
    iban = (
        normalize_iban(str(modifications.get("urssaf_iban") or ""))
        if "urssaf_iban" in modifications
        else str(actuel.get("iban") or "")
    )
    bic = (
        _texte(modifications.get("urssaf_bic")).replace(" ", "").upper()
        if "urssaf_bic" in modifications
        else str(actuel.get("bic") or "")
    )
    nouveau = {**actuel, "organisme": siret, "urssaf": "1"}
    for cle, valeur in (("iban", iban), ("bic", bic)):
        if valeur:
            nouveau[cle] = valeur
        else:
            nouveau.pop(cle, None)
    change = any(
        str(nouveau.get(cle) or "") != str(actuel.get(cle) or "")
        for cle in ("organisme", "iban", "bic")
    )
    if actuel and actuel.get("urssaf") and not change:
        return copies  # rien de touché : le versement repris reste tel quel
    nouveau.setdefault("mode", MODE_PRELEVEMENT)
    nouveau["saisi"] = "1"
    if index is None:
        copies.insert(0, nouveau)
    else:
        copies[index] = nouveau
    return copies


def erreurs_de_saisie(
    parametres: DsnSettings, modifications: Optional[Mapping[str, Any]] = None
) -> List[str]:
    """Formats que DSN-VAL refuserait, dits avant d'enregistrer.

    L'Urssaf n'est contrôlée que si elle vient d'être saisie : un versement
    repris d'une DSN ne doit pas bloquer la correction d'un contact.
    """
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
    saisie = modifications is not None and any(c in modifications for c in CHAMPS_URSSAF)
    urssaf = versement_urssaf(parametres) if saisie else None
    if urssaf:
        siret = str(urssaf.get("organisme") or "")
        if len(siret) == 18:
            erreurs.append(
                "Le SIRET de l'Urssaf compte 14 chiffres : un numéro à 18 chiffres est "
                "le n° de compte cotisant, que la DSN ne demande pas."
            )
        elif len(siret) != 14:
            erreurs.append("Le SIRET de l'Urssaf compte 14 chiffres.")
        if urssaf.get("iban"):
            probleme = iban_problem(str(urssaf["iban"]))
            if probleme:
                erreurs.append(f"Prélèvement Urssaf : {probleme}")
        if urssaf.get("bic") and not _BIC.match(str(urssaf["bic"])):
            erreurs.append("Le BIC du prélèvement Urssaf compte 8 ou 11 caractères.")
    if modifications is not None and "organismes_complementaires" in modifications:
        ordres = [str(c.get("ordre") or "") for c in parametres.organismes_complementaires]
        if len(ordres) != len(set(ordres)):
            erreurs.append(
                "Deux contrats complémentaires ont le même ordre : les blocs des salariés "
                "ne sauraient pas lequel viser."
            )
        if any(not str(c.get("organisme") or "") for c in parametres.organismes_complementaires):
            erreurs.append("Chaque contrat complémentaire a besoin du code de son organisme.")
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
