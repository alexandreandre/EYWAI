"""Signalements d'amorçage (nature 08) : changement de logiciel (motif 07), embauche (01).

Lecture seule : le fichier est construit et rendu, rien n'est rangé ni déposé.
Fichier d'essai tant que la DSN réelle est fermée (`etat_conformite.DEPOSABLE`),
et toujours pour une société de test.
"""

from __future__ import annotations

import base64
import re
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.modules.dsn_export.domain import etat_conformite
from app.modules.dsn_export.domain.amorcage import (
    MOTIF_CHANGEMENT_LOGICIEL,
    MOTIF_EMBAUCHE,
    Amorcage,
    amorcage_d_embauche,
    amorcages_depuis_mensuelle,
    fichier_de_tous,
)
from app.modules.dsn_export.domain.norme import avis_norme_du_signalement, norme_du_signalement
from app.modules.dsn_export.domain.societe_de_test import essai_impose
from app.modules.dsn_export.infrastructure import settings_repository
from app.modules.exports.infrastructure.export_dsn import (
    fichiers_des_embauches,
    generate_dsn_file,
    get_company_data,
)

_PARIS = ZoneInfo("Europe/Paris")
ENCODAGE = "iso-8859-15"
_PERIODE = re.compile(r"\d{4}-(0[1-9]|1[0-2])")


def signalements(
    company_id: str, periode: str, *, motif: str = MOTIF_CHANGEMENT_LOGICIEL, essai: bool = True
) -> dict[str, Any]:
    """Le fichier des signalements du mois pour ce motif."""
    if not _PERIODE.fullmatch(periode or ""):
        raise ValueError("Mois illisible : AAAA-MM attendu.")
    if motif == MOTIF_EMBAUCHE:
        return embauches_du_mois(company_id, periode, essai=essai)
    if motif == MOTIF_CHANGEMENT_LOGICIEL:
        return changement_de_logiciel(company_id, periode, essai=essai)
    raise ValueError("Motif de signalement inconnu : embauche (01) ou changement de logiciel (07).")


def changement_de_logiciel(company_id: str, periode: str, *, essai: bool = True) -> dict[str, Any]:
    """Un signalement par salarié de la DSN du mois `periode`, dans un seul envoi."""
    societe = get_company_data(company_id)
    essai = _essai(societe, essai)
    _exiger_l_emetteur(company_id)
    aujourd_hui = datetime.now(_PARIS).date()
    mensuelle = generate_dsn_file(
        company_id,
        periode,
        "dsn_mensuelle_normale",
        essai=essai,
        pour_signalement=True,
        norme=norme_du_signalement(aujourd_hui),
    )
    amorcages = amorcages_depuis_mensuelle(
        mensuelle.decode(ENCODAGE), siret=str(societe.get("siret") or ""), constitue_le=aujourd_hui
    )
    return _rendu(
        amorcages,
        nom=f"adv_changement_logiciel_{periode.replace('-', '_')}",
        essai=essai,
        aujourd_hui=aujourd_hui,
        message=(
            f"{len(amorcages)} signalements d'amorçage (changement de logiciel) dans un seul "
            f"fichier. {_RETOUR}"
        ),
    )


def embauches_du_mois(company_id: str, periode: str, *, essai: bool = True) -> dict[str, Any]:
    """Un signalement par salarié entré dans le mois `periode`, dans un seul envoi.
    Un salarié qui ne peut pas être signalé est rendu dans `exclus`, avec la raison."""
    essai = _essai(get_company_data(company_id), essai)
    maintenant = datetime.now(_PARIS)
    lignes = fichiers_des_embauches(
        company_id,
        periode,
        essai=essai,
        norme=norme_du_signalement(maintenant.date()),
        aujourd_hui=maintenant.date(),
    )
    if lignes:
        _exiger_l_emetteur(company_id)
    amorcages: list[Amorcage] = []
    avis: list[dict[str, str]] = []
    exclus: list[dict[str, str]] = []
    for ligne in lignes:
        fiche = ligne["fiche"]
        qui = {
            "nom": str(fiche.get("last_name") or ""),
            "prenom": str(fiche.get("first_name") or ""),
        }
        raison = ligne.get("raison")
        if not raison:
            try:
                amorcages.append(
                    amorcage_d_embauche(
                        ligne["texte"], constitue_a=maintenant, rang=len(amorcages) + 1
                    )
                )
                if ligne.get("avis"):
                    avis.append({**qui, "raison": " ; ".join(ligne["avis"])})
                continue
            except ValueError as exc:
                raison = str(exc)
        exclus.append({**qui, "raison": raison})
    if amorcages:
        pluriel = "s" if len(amorcages) > 1 else ""
        message = f"{len(amorcages)} signalement{pluriel} d'embauche dans un fichier. {_RETOUR}"
    elif exclus:
        message = "Aucun signalement d'embauche possible ce mois-là."
    else:
        message = "Aucun contrat ne commence ce mois-là : rien à signaler."
    return _rendu(
        amorcages,
        nom=f"adv_embauche_{periode.replace('-', '_')}",
        essai=essai,
        aujourd_hui=maintenant.date(),
        message=message,
        exclus=exclus,
        avis=avis,
    )


_RETOUR = (
    "Chacun rend le dernier taux PAS du salarié sous 5 jours (compte rendu de type 94, "
    "à déposer ensuite dans Taux PAS)."
)


def _exiger_l_emetteur(company_id: str) -> None:
    """Sans émetteur ni contacts (S10.G00.01, S10.G00.02, S20.G00.07), tout le
    fichier serait refusé."""
    manques = settings_repository.charger(company_id).manques()
    if manques:
        raise ValueError(f"Réglages DSN de la société à compléter : {', '.join(manques)}.")


def _essai(societe: dict[str, Any], essai: bool) -> bool:
    return essai_impose(societe, essai) or not etat_conformite.DEPOSABLE


def _rendu(
    amorcages: list[Amorcage],
    *,
    nom: str,
    essai: bool,
    aujourd_hui: date,
    message: str,
    exclus: list[dict[str, str]] | None = None,
    avis: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """La réponse de la route ; sans signalement, pas de fichier."""
    contenu = fichier_de_tous(amorcages).encode(ENCODAGE) if amorcages else b""
    suffixe = "_essai" if essai else ""
    phrases = [message]
    if amorcages:
        phrases.append("Fichier d'essai : à déposer en mode test." if essai else "")
        phrases.append(avis_norme_du_signalement(aujourd_hui) or "")
    return {
        "nom_fichier": f"{nom}{suffixe}.dsn",
        # Le fichier en octets ISO-8859-15, comme la DSN mensuelle : le texte seul
        # serait réencodé en UTF-8 par le navigateur.
        "contenu_base64": base64.b64encode(contenu).decode("ascii"),
        "essai": essai,
        "salaries": [{"nom": a.nom, "prenom": a.prenom} for a in amorcages],
        "exclus": exclus or [],
        "avis": avis or [],
        "message": " ".join(filter(None, phrases)),
    }
