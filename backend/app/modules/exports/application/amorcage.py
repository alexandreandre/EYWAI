"""Signalements d'amorçage au changement de logiciel (nature 08, motif 07).

Lecture seule : le fichier est construit et rendu, rien n'est rangé ni déposé.
Fichier d'essai tant que la DSN réelle est fermée (`etat_conformite.DEPOSABLE`).
"""

from __future__ import annotations

import base64
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.modules.dsn_export.domain import etat_conformite
from app.modules.dsn_export.domain.amorcage import (
    amorcages_depuis_mensuelle,
    fichier_de_tous,
)
from app.modules.dsn_export.domain.norme import norme_du_signalement
from app.modules.exports.infrastructure.export_dsn import (
    generate_dsn_file,
    get_company_data,
)

_PARIS = ZoneInfo("Europe/Paris")
ENCODAGE = "iso-8859-15"


def changement_de_logiciel(company_id: str, periode: str, *, essai: bool = True) -> dict[str, Any]:
    """Un signalement par salarié de la DSN du mois `periode`, dans un seul envoi."""
    essai = bool(essai) or not etat_conformite.DEPOSABLE
    aujourd_hui = datetime.now(_PARIS).date()
    mensuelle = generate_dsn_file(
        company_id,
        periode,
        "dsn_mensuelle_normale",
        essai=essai,
        pour_signalement=True,
        norme=norme_du_signalement(aujourd_hui),
    )
    siret = str(get_company_data(company_id).get("siret") or "")
    amorcages = amorcages_depuis_mensuelle(
        mensuelle.decode(ENCODAGE), siret=siret, constitue_le=aujourd_hui
    )
    contenu = fichier_de_tous(amorcages)
    suffixe = "_essai" if essai else ""
    return {
        "nom_fichier": f"adv_changement_logiciel_{periode.replace('-', '_')}{suffixe}.dsn",
        # Le fichier en octets ISO-8859-15, comme la DSN mensuelle : le texte seul
        # serait réencodé en UTF-8 par le navigateur.
        "contenu_base64": base64.b64encode(contenu.encode(ENCODAGE)).decode("ascii"),
        "essai": essai,
        "salaries": [{"nom": a.nom, "prenom": a.prenom} for a in amorcages],
        "message": (
            f"{len(amorcages)} signalements d'amorçage (changement de logiciel) dans un seul "
            "fichier. Chacun rend le dernier taux PAS du salarié sous 5 jours (compte rendu "
            "de type 94, à déposer ensuite dans Taux PAS)."
            + (" Fichier d'essai : à déposer en mode test." if essai else "")
        ),
    }
