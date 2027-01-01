"""Trace d'un report de RTT, dans la note de l'année qui le reçoit.

Le report s'ajoute au solde d'ouverture de l'année suivante, où rien d'autre ne
le distingue d'une correction à la main. Écrit dans la même ligne et du même
coup que ce solde, il dit les jours reportés et les RTT pris à ce moment-là : de
quoi le refaire sans le compter deux fois, après une coupure ou quand un RTT de
décembre est saisi ou annulé après coup.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, NamedTuple

_TAILLE_DE_LA_NOTE = 2000
_SEPARATEUR = " | "


class ReportRtt(NamedTuple):
    jours: float
    pris: float


def _motif(annee: int) -> re.Pattern[str]:
    return re.compile(rf"Report des RTT {annee} : (\d+(?:,\d+)?) j \((\d+(?:,\d+)?) pris\)")


def _nombre(jours: float) -> str:
    return f"{jours:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def report_ecrit(note: str | None, annee: int) -> ReportRtt | None:
    """Le report des RTT de `annee` d'après la note ; None sans report."""
    trouve = _motif(annee).search(note or "")
    return ReportRtt(*(float(n.replace(",", ".")) for n in trouve.groups())) if trouve else None


def note_avec_report(note: str | None, annee: int, report: ReportRtt | None) -> str | None:
    """La note, avec ce report à la place de l'ancien ; sans aucun avec None.

    Le reste ne bouge pas : « Import CP bulletin », en tête, est lu par le calcul.
    La trace passe avant une éventuelle coupure : sans elle, le report ne se
    referait plus."""
    parties = [
        p for p in (note or "").split(_SEPARATEUR) if p.strip() and not _motif(annee).search(p)
    ]
    if report is None:
        return _SEPARATEUR.join(parties) or None
    trace = f"Report des RTT {annee} : {_nombre(report.jours)} j ({_nombre(report.pris)} pris)"
    reste = _SEPARATEUR.join(parties)[: _TAILLE_DE_LA_NOTE - len(_SEPARATEUR) - len(trace)]
    return f"{reste}{_SEPARATEUR}{trace}" if reste else trace


def a_cloturer(statut: Mapping[str, Any], report: ReportRtt | None) -> tuple[float, bool]:
    """(jours à reporter ou à perdre, clôture à faire ou à refaire).

    `statut` : cf. `get_rtt_year_end_status`. Une année close ne se rouvre que si
    les RTT pris ont changé depuis le report : le droit, lui, se recalcule avec
    les réglages du jour, et ceux de l'année suivante ne doivent rien y changer.
    Un report resté à côté d'une perte validée (coupure entre les deux
    écritures) se refait aussi, pour ses jours : ils n'ont pas encore été perdus.
    """
    restants = float(statut["remaining"])
    if not statut["already_closed"]:
        return restants, restants > 0 or report is not None
    if report is None:
        return restants, False
    pris = float(statut["pris"])
    if abs(report.pris - pris) < 0.005 and not float(statut["forfeited"]):
        return restants, False
    return max(0.0, round(report.jours + report.pris - pris, 2)), True
