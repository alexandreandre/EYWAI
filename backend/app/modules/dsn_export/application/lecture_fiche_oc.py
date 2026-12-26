"""Lire une fiche de paramétrage d'organisme complémentaire (DSN-FPOC) par l'IA (lot OC).

La fiche reçue est souvent un scan sans texte : chaque page est rendue en image et lue
par un modèle de vision (OpenRouter, déjà utilisé pour les pointages), quelques
centimes par fiche. Rien n'est écrit : la RH voit la proposition, la corrige, puis
l'ajoute à ses contrats.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from app.modules.dsn_export.domain.contrats_complementaires import proposition_de_la_fiche

logger = logging.getLogger(__name__)

#: Gemini Flash (3.6 : le 2.5 a quitté OpenRouter fin 2026) : tableaux tournés, JSON fiable, peu cher.
MODELE_FICHE_OC = "google/gemini-3.6-flash"


class LectureFicheImpossible(RuntimeError):
    pass


_CHAMPS = (
    "organisme",
    "delegataire",
    "reference",
    "libelle_contrat",
    "debut_validite",
    "periodicite",
    "code_option",
    "code_population",
    "libelle_population",
    "type_base",
    "libelle_base",
    "taux",
    "montant",
)

SCHEMA_LIGNES: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["lignes"],
    "properties": {
        "lignes": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": list(_CHAMPS),
                "properties": {champ: {"type": "string"} for champ in _CHAMPS},
            },
        }
    },
}

CONSIGNE = """Tu lis une « fiche de paramétrage » DSN d'un organisme complémentaire (prévoyance,
santé, retraite supplémentaire), souvent un scan, parfois tourné de 90°. Recopie chaque
ligne du tableau des contrats (cotisations individuelles et autres), sans en oublier ni en
inventer. Pour chaque ligne :
- organisme : code organisme (rubriques 15.002 / 20.001), ex. « P0942 » ;
- delegataire : code délégataire (15.003 / 20.008), vide s'il n'y en a pas ;
- reference : référence du contrat (15.001 / 55.003), ex. « 3000845P » ;
- libelle_contrat : le libellé sous la référence (« Prévoyance », « Santé ») ;
- debut_validite : la date de début de validité telle qu'écrite (JJMMAAAA) ;
- periodicite : « Mois », « Trimestre »… ;
- code_option : code option (70.004 / 73.002), vide s'il est vide ;
- code_population : code population (70.005 / 55.002), ex. « 021 », « S10 » ;
- libelle_population : son libellé (« NON CADRES », « ART 2.1 ET 2.2 », « NC SUSPENDUS ») ;
- type_base : type de base ou forfait (79.001), ex. « 11 », « 13 », « 14 », « 20 » ;
- libelle_base : le libellé de la base ou du forfait (« Tranche A Prev. », « Montant forfaitaire Prev. CF ») ;
- taux : le taux sans le signe %, point décimal (« 4.715 »), vide si c'est un montant ;
- montant : le montant en euros sans le signe €, point décimal (« 62.32 »), vide si c'est un taux.
Si une cellule est vide sur la fiche, laisse la chaîne vide. Une page sans tableau : liste vide."""


def lire_fiche_oc(contenu: bytes, nom_fichier: str) -> Dict[str, Any]:
    """{"contrats", "lignes", "pages", "avertissements"} ; refuse si rien n'est lisible."""
    from app.shared.infrastructure.ai.structured_vision import extract_structured_json_from_image
    from app.shared.infrastructure.documents.text_extraction import (
        DocumentExtractionError,
        render_document_pages,
    )

    try:
        document = render_document_pages(contenu, nom_fichier)
    except DocumentExtractionError as exc:
        raise LectureFicheImpossible(str(exc)) from exc
    lignes: List[Dict[str, Any]] = []
    avertissements = list(document.warnings)
    for page in document.pages:
        try:
            resultat = extract_structured_json_from_image(
                system_prompt=CONSIGNE,
                user_prompt=f"Page {page.page_index + 1} de la fiche : recopie les lignes du tableau.",
                image_bytes=page.png_bytes,
                mime_type=page.vision_mime_type,
                json_schema=SCHEMA_LIGNES,
                schema_name="fiche_parametrage_oc",
                model=MODELE_FICHE_OC,
            )
        except ValueError as exc:  # clé OpenRouter absente
            raise LectureFicheImpossible(str(exc)) from exc
        if resultat is None:
            avertissements.append(f"Page {page.page_index + 1} illisible.")
            continue
        lignes.extend(l for l in resultat.data.get("lignes") or [] if isinstance(l, dict))
    proposition = proposition_de_la_fiche(lignes)
    if not proposition["lignes"]:
        raise LectureFicheImpossible(
            "Aucun contrat lu sur cette fiche. Vérifiez qu'il s'agit d'une fiche de paramétrage."
        )
    return {**proposition, "pages": len(document.pages), "avertissements": avertissements}


__all__ = ["LectureFicheImpossible", "MODELE_FICHE_OC", "lire_fiche_oc"]
