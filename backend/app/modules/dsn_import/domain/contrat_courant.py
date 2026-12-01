"""Le contrat et le salaire de base qu'une fiche reprend de plusieurs mois de DSN (02/12/2026).

Un dépôt de janvier à septembre déclare chaque salarié neuf fois : la fiche se
remplit avec son dernier contrat déclaré, pas avec le premier (avant, le contrat
de janvier donnait le salaire, le taux d'impôt, le type et la fin de contrat).

Le salaire de base est la rubrique « Salaire de base » de la DSN (S21.G00.51,
type 010) d'un mois complet de ce contrat, et non plus le brut total du mois
(heures supplémentaires, primes et absences comprises). Mesuré le 01/12 sur les
DSN de septembre du cabinet : il redonne le salaire de la fiche de LEWIS 40 fois
sur 40, de Cartol 83 fois sur 87, de MAJI 13 fois sur 14.

À 39 heures (quotité de 169 h pour une référence de 151,67 h), le type 010 du
cabinet porte les heures structurelles majorées : la fiche garde la base de
35 heures, et Martine paie elle-même les heures au-delà. Le taux horaire se
retrouve en divisant par les heures payées (151,67 + 17,33 × 1,25, majoration
légale de 25 % des huit premières heures, C. trav. L3121-36) ; la base est ce
taux, arrondi au dix-millième, fois 151,67. Vérifié sur les fiches de
Colorplast et de Comitech au centime.
"""

from __future__ import annotations

import calendar
from typing import Iterable, Optional, Tuple

from app.modules.dsn_import.domain.model import ContratBlock, IndividuBlock

TYPE_SALAIRE_DE_BASE = "010"
#: « Salaire rétabli – reconstitué » : le mois plein d'un mois incomplet.
TYPE_SALAIRE_RETABLI = "003"
#: Majoration légale des huit premières heures supplémentaires (C. trav. L3121-36).
MAJORATION_HEURES_STRUCTURELLES = 1.25


def dernier_contrat(ind: IndividuBlock) -> Optional[ContratBlock]:
    """Le contrat du dernier mois déclaré (à égalité, le dernier lu)."""
    if not ind.contrats:
        return None
    return max(enumerate(ind.contrats), key=lambda t: (t[1].periode_dsn or "", t[0]))[1]


def _float(valeur: str) -> float:
    try:
        return float(str(valeur or "").replace(",", ".").strip() or 0)
    except ValueError:
        return 0.0


def _type(code: str) -> str:
    brut = (code or "").split(" - ", 1)[0].replace(" ", "")
    return brut.zfill(3)[:3] if brut.isdigit() else brut


def _montant(rem) -> float:
    if rem.montant:
        return rem.montant
    for cle, valeur in (rem.rubriques or {}).items():
        if cle.endswith(".013"):
            return _float(valeur)
    return 0.0


def _jjmmaaaa(valeur: str) -> Optional[Tuple[int, int, int]]:
    v = (valeur or "").replace("-", "").replace("/", "").strip()
    if len(v) != 8 or not v.isdigit():
        return None
    return int(v[0:2]), int(v[2:4]), int(v[4:8])


def _mois_complet(rem) -> bool:
    """La ligne couvre tout un mois civil (du 1er au dernier jour)."""
    debut = _jjmmaaaa((rem.rubriques or {}).get("S21.G00.51.001", ""))
    fin = _jjmmaaaa((rem.rubriques or {}).get("S21.G00.51.002", ""))
    if not debut or not fin:
        return False
    jd, md, ad = debut
    jf, mf, af = fin
    return jd == 1 and (md, ad) == (mf, af) and jf == calendar.monthrange(af, mf)[1]


def _lignes_010(contrat: ContratBlock) -> Iterable:
    for ver in contrat.versements:
        for rem in ver.remunerations:
            if _type(rem.type_code) == TYPE_SALAIRE_DE_BASE and _montant(rem) > 0:
                yield rem


def _base_35_heures(montant: float, contrat: ContratBlock) -> float:
    """Le 010 d'un contrat au-delà de la durée de référence, ramené à la référence."""
    unite = (contrat.unite_quotite or "").strip()
    quotite, reference = _float(contrat.quotite), _float(contrat.quotite_reference)
    if unite != "10" or reference <= 60 or quotite <= reference + 0.01:
        return round(montant, 2)
    heures_payees = reference + (quotite - reference) * MAJORATION_HEURES_STRUCTURELLES
    taux_horaire = round(montant / heures_payees, 4)
    return round(taux_horaire * reference, 2)


def salaire_de_base_du_contrat(
    ind: IndividuBlock, contrat: ContratBlock
) -> Optional[Tuple[float, bool]]:
    """(salaire mensuel de base, à vérifier) lu sur le type 010, ou None s'il manque.

    Le dernier mois complet de ce contrat (même numéro) ; à défaut (entrée en cours
    du dernier mois), le dernier mois, à vérifier, avec son salaire rétabli s'il
    est plus haut que le 010 proratisé.
    """
    numero = (contrat.numero_contrat or "").strip()
    meme_contrat = [
        c for c in ind.contrats if not numero or (c.numero_contrat or "").strip() == numero
    ] or [contrat]
    for c in sorted(meme_contrat, key=lambda c: c.periode_dsn or "", reverse=True):
        complets = [r for r in _lignes_010(c) if _mois_complet(r)]
        if complets:
            return _base_35_heures(sum(_montant(r) for r in complets), c), False
    lignes = list(_lignes_010(contrat))
    if not lignes:
        return None
    # Mois incomplet : le 010 est proratisé ; le salaire rétabli (type 003) redonne
    # le mois plein (13 fois sur 17 sur les DSN du cabinet, 01/12). À vérifier.
    retabli = sum(
        _montant(r)
        for ver in contrat.versements
        for r in ver.remunerations
        if _type(r.type_code) == TYPE_SALAIRE_RETABLI
    )
    montant = max(sum(_montant(r) for r in lignes), retabli)
    return _base_35_heures(montant, contrat), True
