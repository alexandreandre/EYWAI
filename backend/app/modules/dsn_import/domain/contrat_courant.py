"""Le contrat et le salaire de base qu'une fiche reprend de plusieurs mois de DSN (02/12/2026).

Un dépôt de janvier à septembre déclare chaque salarié neuf fois : la fiche se
remplit avec son dernier contrat déclaré, pas avec le premier (avant, le contrat
de janvier donnait le salaire, le taux d'impôt, le type et la fin de contrat).

Le salaire de base est la rubrique « Salaire de base » de la DSN (S21.G00.51,
type 010) d'un mois complet de ce contrat, et non plus le brut total du mois
(heures supplémentaires, primes et absences comprises). Mesuré le 01/12 sur les
DSN de septembre du cabinet : il redonne le salaire de la fiche de LEWIS 40 fois
sur 40, de Cartol 83 fois sur 87, de MAJI 13 fois sur 14.

Règles, revues le 01/12 (relecture neuve) :
- les lignes d'un versement ne comptent que pour leur contrat (S21.G00.51.010) :
  le parseur range tous les versements du mois sous le dernier contrat lu ;
- un contrat se reconnaît à son numéro et à sa date de début (Comitech : un
  apprentissage reprend le numéro d'un CDD clos la veille) ;
- un « contrat » d'un jour, clos le jour même et sans salaire de base, n'est pas
  un contrat : c'est une prime versée après le départ (Quadra, LEWIS et Cartol) ;
- deux contrats le même mois : le contrat sans fin, puis le plus récent ;
- à 39 heures (quotité de 169 h pour 151,67 h), le 010 porte les heures
  structurelles : la base est le 010 moins la ligne de ces heures (type 018) ;
  sans cette ligne, le 010 ramené à la référence en majorant les heures au-delà
  de 25 % (C. trav. L3121-36) ;
- le salaire est « à vérifier », avec son motif, dès qu'il ne vient pas d'un
  mois complet qui soit le dernier mois du contrat.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Iterable, List, Optional

from app.modules.dsn_import.domain.model import ContratBlock, IndividuBlock
from app.modules.dsn_import.domain.rubriques import DISPOSITIFS_APPRENTISSAGE

TYPE_SALAIRE_DE_BASE = "010"
#: « Salaire rétabli – reconstitué » : le mois plein d'un mois incomplet.
TYPE_SALAIRE_RETABLI = "003"
#: « Heures supplémentaires structurelles » (39 h) : comprises dans le 010.
TYPE_HEURES_STRUCTURELLES = "018"
#: Majoration légale des huit premières heures supplémentaires (C. trav. L3121-36).
MAJORATION_HEURES_STRUCTURELLES = 1.25

MOTIF_MOIS_INCOMPLET = (
    "Mois incomplet (entrée ou sortie en cours de mois) : salaire du mois plein reconstitué, à vérifier."
)
MOTIF_SANS_010 = "Pas de « salaire de base » dans la DSN : brut total du mois, primes comprises, à vérifier."


@dataclass(frozen=True)
class SalaireDeBase:
    valeur: float
    a_verifier: bool
    motif: Optional[str] = None


# --- Lecture des blocs -------------------------------------------------------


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


def _jour(valeur: str) -> Optional[date]:
    """« JJMMAAAA » (ou « AAAA-MM-JJ ») → date."""
    v = (valeur or "").strip()
    try:
        if len(v) == 10 and v[4] == "-":
            return date.fromisoformat(v)
        v = v.replace("-", "").replace("/", "")
        if len(v) == 8 and v.isdigit():
            return date(int(v[4:8]), int(v[2:4]), int(v[0:2]))
    except ValueError:
        return None
    return None


def _debut(ct: ContratBlock) -> Optional[date]:
    return _jour(ct.date_debut or ct.rubriques.get("S21.G00.40.001", ""))


def _fin(ct: ContratBlock) -> Optional[date]:
    if ct.fin_contrat and ct.fin_contrat.date_fin:
        return _jour(ct.fin_contrat.date_fin)
    return None


def _numero(ct: ContratBlock) -> str:
    return (ct.numero_contrat or "").strip()


def lignes(ct: ContratBlock, type_code: str) -> List:
    """Les lignes de rémunération de ce type qui appartiennent à ce contrat."""
    numero = _numero(ct)
    out = []
    for ver in ct.versements:
        for rem in ver.remunerations:
            if _type(rem.type_code) != type_code or _montant(rem) <= 0:
                continue
            numero_ligne = (rem.rubriques.get("S21.G00.51.010") or "").strip()
            if numero and numero_ligne and numero_ligne != numero:
                continue
            out.append(rem)
    return out


def _periode(rem) -> tuple[Optional[date], Optional[date]]:
    return _jour(rem.rubriques.get("S21.G00.51.001", "")), _jour(rem.rubriques.get("S21.G00.51.002", ""))


def _mois_complet(rem) -> bool:
    """La ligne couvre tout un mois civil (du 1er au dernier jour)."""
    debut, fin = _periode(rem)
    if not debut or not fin:
        return False
    return (
        debut.day == 1
        and (debut.year, debut.month) == (fin.year, fin.month)
        and fin.day == calendar.monthrange(fin.year, fin.month)[1]
    )


def _contrat_fantome(ct: ContratBlock) -> bool:
    """Un jour, clos le jour même, sans salaire de base : une prime après le départ."""
    debut, fin = _debut(ct), _fin(ct)
    return bool(debut and fin and debut == fin and not lignes(ct, TYPE_SALAIRE_DE_BASE))


def seulement_des_versements_apres_depart(ind: IndividuBlock) -> bool:
    """Un ancien salarié que les DSN déposées ne déclarent que par une prime après son
    départ : ses dates d'entrée et de sortie ne sont pas les vraies (relecture du 01/12 :
    Cartol 10, MBC 8, Comitech 3, Colorplast 2, LEWIS 1)."""
    return bool(ind.contrats) and all(_contrat_fantome(c) for c in ind.contrats)


# --- Le contrat de la fiche --------------------------------------------------


def _cle(t: tuple[int, ContratBlock]) -> tuple:
    index, ct = t
    return (ct.periode_dsn or "", _fin(ct) is None, _debut(ct) or date.min, index)


def dernier_contrat(ind: IndividuBlock) -> Optional[ContratBlock]:
    """Le contrat du dernier mois déclaré ; ce mois-là, le contrat sans fin puis le
    plus récent. Un contrat fantôme (prime après départ) ne compte pas."""
    if not ind.contrats:
        return None
    vrais = [c for c in ind.contrats if not _contrat_fantome(c)] or ind.contrats
    return max(enumerate(vrais), key=_cle)[1]


def _meme_contrat(a: ContratBlock, b: ContratBlock) -> bool:
    if _numero(a) and _numero(b) and _numero(a) != _numero(b):
        return False
    da, db = _debut(a), _debut(b)
    return not (da and db and da != db)


# --- L'ancienneté venue du contrat précédent ---------------------------------

#: Nature S21.G00.40.007 : 01 CDI, 02 CDD de droit privé.
NATURE_CDI = "01"
NATURE_CDD = "02"


def _code_nature(ct: ContratBlock) -> str:
    v = (ct.nature or "").strip()
    return v.zfill(2) if v.isdigit() else v


def _sans_interruption(fin: date, debut: date) -> bool:
    """Le contrat suivant commence le lendemain, ou après un samedi et un dimanche."""
    if debut <= fin:
        return False
    return all((fin + timedelta(days=k)).weekday() >= 5 for k in range(1, (debut - fin).days))


def debut_de_l_anciennete(ind: IndividuBlock, contrat: ContratBlock) -> Optional[date]:
    """Le début d'un contrat précédent que la loi compte dans l'ancienneté de celui-ci,
    ou None (02/12/2026).

    - CDD suivi sans interruption d'un CDI : « le salarié conserve l'ancienneté qu'il
      avait acquise au terme du contrat à durée déterminée » (C. trav. L1243-11) ;
    - apprentissage suivi d'un CDI ou d'un CDD dans la même entreprise : « la durée du
      contrat d'apprentissage est prise en compte pour le calcul de la rémunération et
      l'ancienneté » (C. trav. L6222-16) ; tenu ici sans interruption, comme le CDD.

    Avant, la fiche partait du début du contrat en cours : l'ancienneté du CDD était
    perdue (prime d'ancienneté, prévoyance, indemnités de sortie)."""
    debut = _debut(contrat)
    if not debut:
        return None
    precedents = [
        c
        for c in ind.contrats
        if not _contrat_fantome(c) and not _meme_contrat(c, contrat) and _fin(c) and _debut(c) and _debut(c) < debut
    ]
    if not precedents:
        return None
    precedent = max(precedents, key=lambda c: (_fin(c), c.periode_dsn or ""))
    if not _sans_interruption(_fin(precedent), debut):
        return None
    apprentissage = (precedent.dispositif or "").strip() in DISPOSITIFS_APPRENTISSAGE
    cdd_puis_cdi = _code_nature(precedent) == NATURE_CDD and _code_nature(contrat) == NATURE_CDI
    if not (apprentissage or cdd_puis_cdi):
        return None
    return debut_de_l_anciennete(ind, precedent) or _debut(precedent)


# --- Le salaire de base ------------------------------------------------------


def _base_35_heures(montant: float, ct: ContratBlock, heures_structurelles: float = 0.0) -> float:
    """Le 010 d'un contrat au-delà de la durée de référence, ramené à la référence."""
    unite = (ct.unite_quotite or "").strip()
    quotite, reference = _float(ct.quotite), _float(ct.quotite_reference)
    if unite != "10" or reference <= 60 or quotite <= reference + 0.01:
        return round(montant, 2)
    if heures_structurelles > 0:
        return round(montant - heures_structurelles, 2)
    heures_payees = reference + (quotite - reference) * MAJORATION_HEURES_STRUCTURELLES
    taux_horaire = round(montant / heures_payees, 4)
    return round(taux_horaire * reference, 2)


def _jours_couverts(rems: Iterable) -> Optional[tuple[int, int]]:
    """(jours couverts par les lignes, jours du mois), en jours civils."""
    bornes = [_periode(r) for r in rems]
    debuts = [d for d, _ in bornes if d]
    fins = [f for _, f in bornes if f]
    if not debuts or not fins:
        return None
    debut, fin = min(debuts), max(fins)
    if fin < debut or (debut.year, debut.month) != (fin.year, fin.month):
        return None
    return (fin - debut + timedelta(days=1)).days, calendar.monthrange(fin.year, fin.month)[1]


def salaire_de_base_du_contrat(ind: IndividuBlock, contrat: ContratBlock) -> Optional[SalaireDeBase]:
    """Le salaire mensuel de base lu sur le type 010, ou None si la DSN n'en porte pas."""
    meme = [c for c in ind.contrats if _meme_contrat(c, contrat) and not _contrat_fantome(c)] or [contrat]
    dernier_mois = max(c.periode_dsn or "" for c in meme)
    for c in sorted(meme, key=lambda c: c.periode_dsn or "", reverse=True):
        complets = [r for r in lignes(c, TYPE_SALAIRE_DE_BASE) if _mois_complet(r)]
        if not complets:
            continue
        structurelles = sum(_montant(r) for r in lignes(c, TYPE_HEURES_STRUCTURELLES) if _mois_complet(r))
        valeur = _base_35_heures(sum(_montant(r) for r in complets), c, structurelles)
        if (c.periode_dsn or "") == dernier_mois:
            return SalaireDeBase(valeur, False)
        mois = (c.periode_dsn or "")[5:7] + "/" + (c.periode_dsn or "")[:4]
        return SalaireDeBase(
            valeur,
            True,
            f"Dernier mois incomplet : salaire du dernier mois complet ({mois}), à vérifier "
            "(augmentation ou changement de durée possibles depuis).",
        )
    base = lignes(contrat, TYPE_SALAIRE_DE_BASE)
    if not base:
        return None
    somme_010 = sum(_montant(r) for r in base)
    # Mois incomplet : le 010 est proratisé ; le salaire rétabli (003) redonne le mois
    # plein, mais il peut porter primes ou indemnités : plafonné au 010 ramené au mois.
    retabli = sum(_montant(r) for r in lignes(contrat, TYPE_SALAIRE_RETABLI))
    jours = _jours_couverts(base)
    plafond = somme_010 * jours[1] / jours[0] if jours and jours[0] > 0 else somme_010
    valeur = max(somme_010, min(retabli, plafond))
    return SalaireDeBase(_base_35_heures(valeur, contrat), True, MOTIF_MOIS_INCOMPLET)
