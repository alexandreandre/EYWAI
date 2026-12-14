"""Cotisations de retraite sur un temps plein : S21.G00.40.044 et S21.G00.40.085.

Cahier technique DSN 2026.1 : 40.044 « Salarié à temps partiel cotisant à temps
plein », « 01 - pour la vieillesse régime de base », « 02 - pour la vieillesse
régime de base et la retraite complémentaire ».
Cahier technique DSN 2027.1.3, en P27V01 seulement :
- 40.085 « Maintien d'assiette pour les salariés en forfait jours réduits »
  (p. 216) : 01 et 02 comme ci-dessus, « 03 - pour la retraite complémentaire » ;
  interdite hors de l'unité « 20 - forfait jour » (CCH-16 de 40.011, p. 189) ;
- 40.044 devient interdite si la modalité (40.014) n'est pas un temps partiel
  (CCH-12, p. 191) : un forfait jours réduit se déclare à temps plein.

La valeur se lit sur le bulletin : les lignes de surcotisation que le moteur a
réellement posées (engine/retraite_progressive). Le réglage de la fiche
(`specificites_paie.retraite_progressive`) ne suffit pas : au forfait jours
au-delà de 1,7 SMIC, ou sur un brut nul, le moteur ne pose rien, et déclarer la
rubrique annoncerait un temps plein sans base 22 ni 24.

La complémentaire seule (forfait jours au-delà de 1,7 SMIC, avenant 23 de
l'Agirc-Arrco) n'a pas de valeur dans le cahier 2026 : la rubrique reste vide
et l'aperçu le dit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Optional

from app.modules.dsn_export.domain.norme import NORME_P26
from app.modules.payroll.engine.retraite_progressive import COMPLEMENTAIRE, VIEILLESSE_DE_BASE, lire_reglage

RUBRIQUE_TEMPS_PARTIEL = "S21.G00.40.044"
RUBRIQUE_FORFAIT_JOURS = "S21.G00.40.085"

VIEILLESSE_DE_BASE_CODE = "01"
BASE_ET_COMPLEMENTAIRE = "02"
COMPLEMENTAIRE_SEULE = "03"

UNITE_FORFAIT_JOURS = "20"
#: Modalités à temps partiel (40.014) où la 40.044 reste permise en P27V01.
MODALITES_TEMPS_PARTIEL = frozenset({"20", "41", "42"})

_IDS_VIEILLESSE = frozenset(s for _, s, _ in VIEILLESSE_DE_BASE)
_IDS_COMPLEMENTAIRE = frozenset(s for _, s, _ in COMPLEMENTAIRE)


@dataclass(frozen=True)
class TempsPleinDeclare:
    code: Optional[str] = None
    avertissement: Optional[str] = None
    rubrique: str = RUBRIQUE_TEMPS_PARTIEL


def _poses(lignes: Iterable[Any], ids: frozenset) -> bool:
    return any(
        isinstance(l, dict)
        and str(l.get("coti_id") or "") in ids
        and (float(l.get("montant_salarial") or 0.0) or float(l.get("montant_patronal") or 0.0))
        for l in lignes or ()
    )


def salarie_cotisant_a_temps_plein(
    specificites_paie: Any,
    period: str,
    lignes_du_bulletin: Iterable[Any],
    *,
    norme: str = NORME_P26,
    unite: str = "",
    modalite: str = "",
) -> TempsPleinDeclare:
    """La rubrique du mois « AAAA-MM » et sa valeur, ou rien.

    ``lignes_du_bulletin`` : les lignes de cotisation du bulletin du mois.
    ``unite`` et ``modalite`` (40.011, 40.014) : elles choisissent la rubrique en
    P27V01 ; en P26V01, 40.044 sert à tous.
    """
    try:
        reglage = lire_reglage(specificites_paie)
    except ValueError as erreur:
        return TempsPleinDeclare(avertissement=str(erreur))
    try:
        annee, mois = (int(x) for x in str(period)[:7].split("-"))
    except ValueError:
        return TempsPleinDeclare()
    if reglage is None or not reglage.couvre(annee, mois):
        return TempsPleinDeclare()
    en_p26 = norme == NORME_P26
    forfait = not en_p26 and unite == UNITE_FORFAIT_JOURS
    rubrique = RUBRIQUE_FORFAIT_JOURS if forfait else RUBRIQUE_TEMPS_PARTIEL
    lignes = list(lignes_du_bulletin or ())
    vieillesse = _poses(lignes, _IDS_VIEILLESSE)
    complementaire = _poses(lignes, _IDS_COMPLEMENTAIRE)
    if not vieillesse and not complementaire:
        return TempsPleinDeclare(
            avertissement=(
                "retraite progressive sur la fiche, mais aucune surcotisation au bulletin du mois "
                "(forfait jours au-delà de 1,7 SMIC, brut nul ou aucune cotisation cochée) : "
                f"{rubrique} non déclarée"
            )
        )
    if not en_p26 and not forfait and modalite not in MODALITES_TEMPS_PARTIEL:
        return TempsPleinDeclare(
            avertissement=(
                "surcotisation de retraite progressive, mais la fiche est à temps plein : "
                f"{rubrique} est réservée au temps partiel en 2027, rubrique laissée vide. "
                "Mettez la durée du travail de la fiche à jour"
            )
        )
    if vieillesse:
        return TempsPleinDeclare(
            BASE_ET_COMPLEMENTAIRE if complementaire else VIEILLESSE_DE_BASE_CODE, rubrique=rubrique
        )
    if forfait:
        return TempsPleinDeclare(COMPLEMENTAIRE_SEULE, rubrique=rubrique)
    return TempsPleinDeclare(
        avertissement=(
            f"retraite complémentaire seule sur un temps plein : {rubrique} n'a pas de "
            f"valeur pour ce cas au cahier {'2026' if en_p26 else '2027'}, rubrique laissée vide "
            "(à vérifier avec l'Agirc-Arrco)"
        )
    )
