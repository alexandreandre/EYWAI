"""Contrats complémentaires (bloc S21.G00.15) saisis à la main ou lus sur une fiche de
paramétrage d'organisme (DSN-FPOC), lot OC du 26/12/2026.

Cas d'origine : la fiche AG2R La Mondiale d'une société de test (émise le 15/01/2026, un
scan sans texte) liste trois contrats P0942 : santé au forfait, prévoyance des cadres
(tranches A, B, C), prévoyance des non-cadres (suspendus, réservistes, mi-temps
thérapeutique). Jusqu'ici, les contrats ne se reprenaient que d'une DSN déposée.

Règles, sans I/O :
- un contrat = référence (15.001), organisme (15.002), délégataire (15.003, facultatif),
  nature (15.004, « 01 » par défaut, comme le builder), ordre (15.005) ;
- l'ordre est l'identifiant que les blocs 70 des salariés référencent : un contrat déjà
  connu garde le sien ; un nouveau prend le premier ordre libre ;
- une saisie à la main sans référence est écartée (le builder l'ignorerait).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping

NATURE_PAR_DEFAUT = "01"

#: Types de base (rubrique 79.001 / 78.001 des fiches) lus le plus souvent.
LIBELLES_BASE = {
    "11": "Tranche A",
    "13": "Tranche B",
    "14": "Tranche C",
    "15": "Tranche D",
    "20": "Forfait",
    "31": "Salaire brut",
}


def _texte(valeur: Any) -> str:
    return re.sub(r"\s+", " ", str(valeur or "")).strip()


def _code(valeur: Any) -> str:
    return re.sub(r"\s+", "", str(valeur or "")).upper()


def nettoyer_contrat(brut: Mapping[str, Any]) -> Dict[str, str]:
    """Les rubriques du bloc 15 nettoyées ; les autres clés (`type_population` repris
    d'une DSN…) sont gardées telles quelles."""
    autres = {
        k: v
        for k, v in brut.items()
        if k not in ("reference", "organisme", "delegataire", "nature", "ordre", "libelle")
        and v not in (None, "")
    }
    contrat = {
        **autres,
        "reference": _code(brut.get("reference")),
        "organisme": _code(brut.get("organisme")),
        "delegataire": _code(brut.get("delegataire")),
        "nature": _code(brut.get("nature")) or NATURE_PAR_DEFAUT,
        "ordre": _code(brut.get("ordre")),
    }
    libelle = _texte(brut.get("libelle"))
    if libelle:
        contrat["libelle"] = libelle
    return contrat


def _ordres(contrats: Iterable[Mapping[str, Any]]) -> set[int]:
    pris = set()
    for c in contrats:
        try:
            pris.add(int(str(c.get("ordre") or "")))
        except ValueError:
            continue
    return pris


def contrats_saisis(bruts: Iterable[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """La liste saisie à la main : nettoyée, sans contrat sans référence, chaque contrat
    avec un ordre (les ordres saisis sont gardés, les manquants prennent le premier libre)."""
    propres = [nettoyer_contrat(b) for b in bruts or [] if isinstance(b, Mapping)]
    propres = [c for c in propres if c["reference"]]
    pris = _ordres(propres)
    suivant = 1
    for c in propres:
        if c["ordre"]:
            continue
        while suivant in pris:
            suivant += 1
        c["ordre"] = str(suivant)
        pris.add(suivant)
    return propres


def fusionner_contrats(
    existants: Iterable[Mapping[str, Any]], proposes: Iterable[Mapping[str, Any]]
) -> List[Dict[str, str]]:
    """Les contrats existants, puis ceux de la fiche qui manquent. Un contrat déjà connu
    (même référence et même organisme) garde son ordre et ses valeurs ; on complète
    seulement un délégataire ou un libellé vides."""
    resultat = [nettoyer_contrat(c) for c in existants or [] if isinstance(c, Mapping)]
    pris = _ordres(resultat)
    for brut in proposes or []:
        if not isinstance(brut, Mapping):
            continue
        neuf = nettoyer_contrat(brut)
        if not neuf["reference"]:
            continue
        connu = next(
            (
                c
                for c in resultat
                if c["reference"] == neuf["reference"]
                and (not c["organisme"] or not neuf["organisme"] or c["organisme"] == neuf["organisme"])
            ),
            None,
        )
        if connu is not None:
            for cle in ("delegataire", "libelle", "organisme"):
                if not connu.get(cle) and neuf.get(cle):
                    connu[cle] = neuf[cle]
            continue
        suivant = 1
        while suivant in pris:
            suivant += 1
        neuf["ordre"] = str(suivant)
        pris.add(suivant)
        resultat.append(neuf)
    return resultat


def _taux(valeur: Any) -> str:
    """« 4,715 % » → « 4.715 » ; vide si illisible."""
    t = str(valeur or "").replace("%", "").replace(",", ".").replace(" ", "").strip()
    try:
        float(t)
    except ValueError:
        return ""
    return t


def _montant(valeur: Any) -> str:
    t = str(valeur or "").replace("€", "").replace(",", ".").replace(" ", "").strip()
    try:
        float(t)
    except ValueError:
        return ""
    return t


def nettoyer_ligne(brut: Mapping[str, Any]) -> Dict[str, str]:
    """Une ligne de cotisation de la fiche (contrat, population, base, taux ou montant)."""
    base = _code(brut.get("type_base"))
    return {
        "organisme": _code(brut.get("organisme")),
        "delegataire": _code(brut.get("delegataire")),
        "reference": _code(brut.get("reference")),
        "libelle_contrat": _texte(brut.get("libelle_contrat")),
        "debut_validite": _code(brut.get("debut_validite")),
        "periodicite": _texte(brut.get("periodicite")),
        "code_option": _code(brut.get("code_option")),
        "code_population": _code(brut.get("code_population")),
        "libelle_population": _texte(brut.get("libelle_population")),
        "type_base": base,
        "libelle_base": _texte(brut.get("libelle_base")) or LIBELLES_BASE.get(base, ""),
        "taux": _taux(brut.get("taux")),
        "montant": _montant(brut.get("montant")),
    }


def proposition_de_la_fiche(lignes_brutes: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    """Ce que la fiche propose : les lignes nettoyées et un contrat par référence."""
    lignes = [nettoyer_ligne(l) for l in lignes_brutes or [] if isinstance(l, Mapping)]
    lignes = [l for l in lignes if l["reference"]]
    contrats: List[Dict[str, str]] = []
    for l in lignes:
        if any(c["reference"] == l["reference"] and c["organisme"] == l["organisme"] for c in contrats):
            continue
        contrats.append(
            nettoyer_contrat(
                {
                    "reference": l["reference"],
                    "organisme": l["organisme"],
                    "delegataire": l["delegataire"],
                    "libelle": l["libelle_contrat"],
                }
            )
        )
    return {"contrats": contrats, "lignes": lignes}


__all__ = [
    "LIBELLES_BASE",
    "NATURE_PAR_DEFAUT",
    "contrats_saisis",
    "fusionner_contrats",
    "nettoyer_contrat",
    "nettoyer_ligne",
    "proposition_de_la_fiche",
]
