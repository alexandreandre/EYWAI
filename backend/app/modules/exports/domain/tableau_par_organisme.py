"""Tableau des charges, détail par organisme : la mise en ordre du modèle de la gestionnaire
de paie (« Tableau des charges » de Quadra, août 2026 ; reçu le 28/12/2026).

Les montants sont ceux de `tableau_des_charges`, au centime ; seule la présentation change :

- l'URSSAF se lit en trois temps : le total hors solde de la taxe d'apprentissage, le solde,
  puis le total ; l'AGS et l'assurance chômage ont leur propre total ;
- l'assurance chômage est au taux de droit commun, le bonus-malus sur sa ligne, à l'URSSAF ;
- la maladie, les allocations familiales et la CSG/CRDS se détaillent comme sur le bordereau
  (7 % et 6 %, 3,45 % et 1,80 %, 2,40 % et 0,50 %). Un taux qui n'est pas dans la table reste
  sur une seule ligne : un changement de barème ne fausse rien ;
- les lignes suivent toujours le même ordre, d'un mois à l'autre.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Tuple

from app.modules.exports.domain.accounting_plan import ORGANISME_INCONNU, ORGANISME_URSSAF
from app.modules.exports.domain.tableau_des_charges import (
    ORGANISME_DGFIP,
    ORGANISME_SOLDE_TA,
    LigneDeCharge,
    TableauDesCharges,
)

TOTAL_AGS_CHOMAGE = "URSSAF - AGS et assurance chômage"
LIBELLE_AUTRES = "Autres (organisme non rattaché)"

#: Taux d'une ligne du bulletin → ses composantes. La dernière prend le reste au centime.
VENTILATIONS: Dict[Tuple[str, float], Tuple[Tuple[str, float], ...]] = {
    ("securite_sociale_maladie", 13.0): (
        ("Maladie, maternité, invalidité, décès", 7.0), ("Maladie, taux complémentaire", 6.0)),
    ("allocations_familiales", 5.25): (
        ("Allocations familiales, taux réduit", 3.45), ("Allocations familiales, complément", 1.8)),
    ("csg_non_deductible", 2.9): (("CSG non déductible", 2.4), ("CRDS", 0.5)),
    ("csg_non_deductible", 9.7): (
        ("CSG non déductible sur heures sup", 9.2), ("CRDS sur heures sup", 0.5)),
}

#: L'ordre des lignes du modèle ; une ligne absente de la liste vient à la fin de sa caisse.
_ORDRE = (
    "securite_sociale_maladie", "at_mp",
    "retraite_secu_plafond", "vieillesse_plafonnee", "surcotisation_vieillesse_plafonnee",
    "retraite_secu_deplafond", "vieillesse_deplafonnee", "surcotisation_vieillesse_deplafonnee",
    "fnal", "csa", "dialogue_social", "reduction_generale", "exoneration_jei",
    "allocations_familiales", "csg_deductible", "cpf_cdd", "bonus_malus_chomage", "CFP",
    "taxe_apprentissage", "versement_mobilite", "autres_contributions", "forfait_social",
    "reduction_hs_salariale", "exoneration_apprenti_salariale", "deduction_hs_patronale",
    "csg_non_deductible",
    "ags", "assurance_chomage",
    "apec", "retraite_comp_t1", "retraite_comp_t2", "ceg_t1", "ceg_t2", "cet",
    "surcotisation_apec", "surcotisation_retraite_comp_t1", "surcotisation_retraite_comp_t2",
    "surcotisation_ceg_t1", "surcotisation_ceg_t2", "surcotisation_cet",
    "reduction_generale_retraite",
    "mutuelle", "prevoyance_cadre", "prevoyance_non_cadre", "prevoyance",
)
_RANG = {coti_id: i for i, coti_id in enumerate(_ORDRE)}

#: « (import DSN) », « (bulletin) », « (Quadra) » : d'où vient le réglage, pas ce que c'est.
_PROVENANCE = re.compile(r"\s*\((?:import[^)]*|bulletin|quadra)\)", re.IGNORECASE)


@dataclass
class Bloc:
    """Des lignes puis leur total. Un bloc qui `cumule` reprend le total du bloc précédent."""

    titre: str
    lignes: List[LigneDeCharge] = field(default_factory=list)
    salarial: float = 0.0
    patronal: float = 0.0

    @property
    def total(self) -> float:
        return round(self.salarial + self.patronal, 2)


def taux_chomage_de_droit_commun(period: str) -> float:
    """4,05 % jusqu'en avril 2025, puis celui de la DSN (CTP 772) : une seule valeur à tenir."""
    from app.modules.dsn_export.domain.agregats import TAUX_CHOMAGE_DROIT_COMMUN

    return 4.05 if period < "2025-05" else TAUX_CHOMAGE_DROIT_COMMUN


def _libelle(ligne: LigneDeCharge) -> str:
    texte = _PROVENANCE.sub("", ligne.libelle).strip() or ligne.libelle
    majuscules = texte.upper()
    # « Prévoyance Groupama » pour les cadres et pour les autres : la catégorie se dit.
    if ligne.coti_id == "prevoyance_cadre" and "CADRE" not in majuscules:
        texte = f"{texte}, cadres"
    elif ligne.coti_id == "prevoyance_non_cadre" and "CADRE" not in majuscules and " NC" not in majuscules:
        texte = f"{texte}, non-cadres"
    return texte


def _rang(ligne: LigneDeCharge) -> int:
    if ligne.coti_id in _RANG:
        return _RANG[ligne.coti_id]
    # CSG sans identifiant (activité partielle) : avec la CSG.
    return _RANG["csg_non_deductible"] if "CSG" in ligne.libelle.upper() else len(_ORDRE)


def _parts(ligne: LigneDeCharge, composantes: Tuple[Tuple[str, float], ...]) -> Optional[List[LigneDeCharge]]:
    """La ligne en composantes ; None si base × taux ne redonne pas le montant (régularisation)."""
    salariale = bool(ligne.montant_salarial)
    if salariale and ligne.montant_patronal:
        return None
    montant = ligne.montant_salarial or ligne.montant_patronal
    marge = 0.01 * (ligne.nb_salaries + 1) + 1e-9
    if abs(sum(t for _, t in composantes) * ligne.base / 100.0 - montant) > marge:
        return None
    parts, reste = [], montant
    for i, (libelle, taux) in enumerate(composantes):
        part = round(ligne.base * taux / 100.0, 2) if i < len(composantes) - 1 else round(reste, 2)
        reste = round(reste - part, 2)
        parts.append(replace(
            ligne, libelle=libelle, code="",
            montant_salarial=part if salariale else 0.0, montant_patronal=0.0 if salariale else part,
            taux_salarial=taux if salariale else None, taux_patronal=None if salariale else taux,
        ))
    return parts


def _detailler(ligne: LigneDeCharge, period: str) -> List[LigneDeCharge]:
    taux = ligne.taux_total
    if taux is None:
        return [ligne]
    if ligne.coti_id == "assurance_chomage":
        droit_commun = taux_chomage_de_droit_commun(period)
        module = round(taux - droit_commun, 4)
        if not module:
            return [ligne]
        parts = _parts(ligne, ((ligne.libelle, droit_commun), ("Assurance chômage, bonus-malus", module)))
        if parts is None:
            return [ligne]
        return [parts[0], replace(parts[1], coti_id="bonus_malus_chomage")]
    composantes = VENTILATIONS.get((ligne.coti_id, round(taux, 2)))
    return (_parts(ligne, composantes) if composantes else None) or [ligne]


def _regrouper(lignes: List[LigneDeCharge]) -> List[LigneDeCharge]:
    """Même cotisation, même libellé, même taux : une ligne (deux réglages de prévoyance
    identiques, l'apprenti à 4 % et la part à 4 % des autres salariés)."""
    vues: Dict[Tuple[Any, ...], LigneDeCharge] = {}
    for ligne in lignes:
        cle = (ligne.coti_id, ligne.code, ligne.libelle, ligne.taux_salarial, ligne.taux_patronal)
        deja = vues.get(cle)
        if deja is None:
            vues[cle] = replace(ligne)
            continue
        deja.base = round(deja.base + ligne.base, 2)
        deja.montant_salarial = round(deja.montant_salarial + ligne.montant_salarial, 2)
        deja.montant_patronal = round(deja.montant_patronal + ligne.montant_patronal, 2)
    return list(vues.values())


def _bloc(titre: str, lignes: List[LigneDeCharge], avant: Optional[Bloc] = None) -> Bloc:
    return Bloc(
        titre=titre, lignes=lignes,
        salarial=round(sum(l.montant_salarial for l in lignes) + (avant.salarial if avant else 0.0), 2),
        patronal=round(sum(l.montant_patronal for l in lignes) + (avant.patronal if avant else 0.0), 2),
    )


def blocs_par_organisme(tableau: TableauDesCharges, period: str) -> List[Bloc]:
    """Les blocs du tableau, dans l'ordre du modèle. La somme des caisses est le total général."""
    preparees: Dict[str, List[LigneDeCharge]] = {}
    libelles: Dict[str, str] = {}
    for section in tableau.sections:
        lignes = section.lignes
        if section.organisme != ORGANISME_DGFIP:
            triees = sorted(lignes, key=lambda l: (_rang(l), l.code, -abs(l.base), l.libelle, -(l.taux_total or 0.0)))
            detaillees = [p for l in triees for p in _detailler(replace(l, libelle=_libelle(l)), period)]
            lignes = sorted(_regrouper(detaillees), key=_rang)
        preparees[section.organisme] = lignes
        libelles[section.organisme] = section.libelle

    blocs: List[Bloc] = []
    solde = preparees.pop(ORGANISME_SOLDE_TA, [])
    if ORGANISME_URSSAF in preparees or solde:
        urssaf = preparees.pop(ORGANISME_URSSAF, [])
        chomage = [l for l in urssaf if l.coti_id in ("ags", "assurance_chomage")]
        reste = [l for l in urssaf if l.coti_id not in ("ags", "assurance_chomage")]
        if solde:
            if reste:
                blocs.append(_bloc("Total URSSAF hors solde de la taxe d'apprentissage", reste))
            annee = int(period[:4]) + 1
            blocs.append(_bloc(
                f"URSSAF (solde de la taxe d'apprentissage compris, payé en avril {annee})",
                solde, blocs[-1] if reste else None,
            ))
        elif reste:
            blocs.append(_bloc("URSSAF", reste))
        if chomage:
            blocs.append(_bloc(TOTAL_AGS_CHOMAGE, chomage))
    for organisme, lignes in preparees.items():
        titre = LIBELLE_AUTRES if organisme == ORGANISME_INCONNU else libelles[organisme]
        blocs.append(_bloc(titre, lignes))
    return blocs
