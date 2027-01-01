"""Trace d'un report de RTT, dans la note de l'année qui le reçoit.

Le report s'ajoute au solde d'ouverture de l'année suivante, où rien d'autre ne
le distingue d'une correction à la main. Écrit dans la même ligne et du même
coup que ce solde, son montant permet de le refaire sans le compter deux fois :
après une coupure, ou quand un RTT de décembre est saisi ou annulé après coup.
"""

from __future__ import annotations

import re

_TAILLE_DE_LA_NOTE = 2000
_SEPARATEUR = " | "


def _motif(annee: int) -> re.Pattern[str]:
    return re.compile(rf"Report des RTT {annee} : (\d+(?:,\d+)?) j")


def report_ecrit(note: str | None, annee: int) -> float | None:
    """Jours de `annee` déjà reportés d'après la note ; None sans report."""
    trouve = _motif(annee).search(note or "")
    return float(trouve.group(1).replace(",", ".")) if trouve else None


def note_avec_report(note: str | None, annee: int, jours: float) -> str | None:
    """La note, avec ce report à la place de l'ancien ; sans lui à zéro jour.

    Le reste ne bouge pas : « Import CP bulletin », en tête, est lu par le calcul.
    La trace passe avant une éventuelle coupure : sans elle, le report ne se
    referait plus."""
    parties = [
        p for p in (note or "").split(_SEPARATEUR) if p.strip() and not _motif(annee).search(p)
    ]
    if jours <= 0:
        return _SEPARATEUR.join(parties) or None
    trace = f"Report des RTT {annee} : {f'{jours:.2f}'.rstrip('0').rstrip('.').replace('.', ',')} j"
    reste = _SEPARATEUR.join(parties)[: _TAILLE_DE_LA_NOTE - len(_SEPARATEUR) - len(trace)]
    return f"{reste}{_SEPARATEUR}{trace}" if reste else trace


def report_a_refaire(reporte: float | None, restants: float) -> bool:
    """Le report écrit ne vaut plus ce qui reste de l'année close."""
    return reporte is not None and abs(reporte - restants) >= 0.005
