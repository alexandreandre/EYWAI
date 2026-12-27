"""Temps partiel au compteur de modulation reporté : ce que le compteur paie est
fait d'heures complémentaires, pas d'heures sup (27/12/2026, Cartol).

CCN métallurgie (IDCC 3248, version consolidée au 20/02/2026) :
- art. 101.5.2 : au-delà de la durée moyenne du contrat sur la période de
  décompte, les heures d'un temps partiel sont des heures complémentaires ;
- art. 117.2 : 10 % dans la limite du dixième de la durée du contrat, 25 %
  au-delà, au plus un cinquième.

Le dixième se compte sur la période de modulation, au fil des mois : chaque mois
écoulé ouvre un dixième de sa durée contractuelle ; ce que les bulletins d'avant
ont payé à 10 % s'en déduit. Le compte commence au plus tard de : début de la
période, entrée, passage à temps partiel, premier bulletin tenu ici (ce qui a
été payé ailleurs n'est pas connu).

Les heures faites à temps plein avant un passage à temps partiel restent des
heures sup. Elles sont au fond du compteur : les heures complémentaires sortent
d'abord, elles au-delà (ou en fin de période, ou au départ). Une semaine est à
temps plein si son lundi l'est.

Fonctions pures : le bulletin les calcule, la liste des bulletins les rejoue
pour savoir si un mois d'avant refait change le partage (« À recalculer »).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

#: Ce que le bilan des semaines et le détail du compteur portent d'un temps partiel.
CLE_TEMPS_PARTIEL = "temps_partiel"
#: Les heures complémentaires que le compteur paie, dans les saisies du mois du
#: moteur : `hc1`, `hc2`, et leur compte sur la période (`dixieme`, `payees`).
CLE_COMPLEMENTAIRES_DU_COMPTEUR = "heures_complementaires_du_compteur"

Mois = tuple[int, int]
#: Les bulletins du salarié : (mois, détail du compteur de modulation).
Details = Iterable[tuple[Mois, Mapping[str, Any]]]


@dataclass(frozen=True)
class Partage:
    """Les heures payées par le compteur d'un temps partiel, à leur nom."""

    heures_sup_25: float
    heures_sup_50: float
    complementaires_10: float
    complementaires_25: float
    #: Heures ouvertes à 10 % depuis le début du compte, ce mois compris.
    dixieme: float
    #: Heures complémentaires payées par les bulletins d'avant, depuis ce début.
    deja_a_10: float
    deja_payees: float
    #: Heures faites à temps plein encore au compteur après ce mois.
    temps_plein_restant: float

    @property
    def payees_sur_la_periode(self) -> float:
        return round(self.deja_payees + self.complementaires_10 + self.complementaires_25, 2)


def _h(valeur: Any) -> float:
    try:
        return float(valeur or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _date(valeur: Any) -> date | None:
    try:
        return date.fromisoformat(str(valeur)[:10]) if valeur else None
    except ValueError:
        return None


def _cle(mois: Mois) -> str:
    return f"{mois[0]:04d}-{mois[1]:02d}"


def heures_payees(detail: Mapping[str, Any]) -> float:
    """Toutes les heures que le compteur a payées ce mois-là, quel que soit leur nom."""
    return round(
        sum(
            _h(detail.get(cle))
            for cle in ("paye_25", "paye_50", "complementaires_10", "complementaires_25")
        ),
        2,
    )


def _temps_plein_du_mois(
    au_fond: float | None, detail: Mapping[str, Any], passage: date
) -> tuple[float, float]:
    """(heures sup payées, heures de temps plein restantes) d'un mois.

    `au_fond` : heures de temps plein au compteur avant ce mois ; None au mois du
    passage, où tout ce qui était au compteur en est."""
    avant = _h(detail.get("solde_avant"))
    fond = avant if au_fond is None else min(au_fond, max(avant, 0.0))
    a_temps_plein = sum(
        _h(s.get("ecart"))
        for s in detail.get("semaines") or []
        if isinstance(s, Mapping) and (_date(s.get("lundi")) or passage) < passage
    )
    compteur = avant + _h(detail.get("heures_du_mois"))
    fond = max(0.0, min(fond + a_temps_plein, compteur))
    payees = heures_payees(detail)
    sup = max(0.0, min(payees, payees - (compteur - fond)))
    return round(sup, 2), round(fond - sup, 2)


def partager_les_heures_payees(
    detail: Mapping[str, Any], mois: Mois, details_d_avant: Details
) -> Partage:
    """Le partage des heures payées ce mois-ci entre heures sup et heures
    complémentaires (10 %, 25 %).

    `detail` : le compteur du mois (solde d'avant, heures, heures payées, semaines)
    et, sous `temps_partiel`, `dixiemes` ({"2026-10": 12.1333} : les mois du
    compte, celui-ci compris) et `passage` (date du passage à temps partiel, ou
    rien). `details_d_avant` : le même détail des bulletins d'avant."""
    partiel = detail.get(CLE_TEMPS_PARTIEL) or {}
    dixiemes = {str(k): _h(v) for k, v in (partiel.get("dixiemes") or {}).items()}
    passage = _date(partiel.get("passage"))
    avant = sorted(
        ((m, d) for m, d in details_d_avant if isinstance(d, Mapping) and m < mois),
        key=lambda ligne: ligne[0],
    )

    du_compte = [(m, d) for m, d in avant if _cle(m) in dixiemes]
    premier = _cle(du_compte[0][0]) if du_compte else _cle(mois)
    dixieme = round(sum(h for cle, h in dixiemes.items() if cle >= premier), 2)
    deja_a_10 = round(sum(_h(d.get("complementaires_10")) for _, d in du_compte), 2)
    deja_payees = round(
        deja_a_10 + sum(_h(d.get("complementaires_25")) for _, d in du_compte), 2
    )

    sup, reste = 0.0, 0.0
    if passage is not None:
        mois_du_passage = (passage.year, passage.month)
        depuis = [(m, d) for m, d in avant if m >= mois_du_passage]
        # Sans le bulletin du mois du passage, on ne sait pas ce que le compteur
        # gardait du temps plein : tout est compté en heures complémentaires.
        if mois == mois_du_passage or (depuis and depuis[0][0] == mois_du_passage):
            fond: float | None = None
            for _, d in depuis:
                _, fond = _temps_plein_du_mois(fond, d, passage)
            sup, reste = _temps_plein_du_mois(fond, detail, passage)

    payees = heures_payees(detail)
    # Au-delà de 43 h dans une semaine, le compteur paie à 50 % : il le garde.
    sup_50 = round(min(_h(detail.get("paye_50")), payees), 2)
    sup_25 = round(min(max(sup - sup_50, 0.0), payees - sup_50), 2)
    complementaires = round(payees - sup_50 - sup_25, 2)
    a_10 = round(min(complementaires, max(dixieme - deja_a_10, 0.0)), 2)
    return Partage(
        heures_sup_25=sup_25,
        heures_sup_50=sup_50,
        complementaires_10=a_10,
        complementaires_25=round(complementaires - a_10, 2),
        dixieme=dixieme,
        deja_a_10=deja_a_10,
        deja_payees=deja_payees,
        temps_plein_restant=reste,
    )


def partage_change(detail: Any, mois: Mois, details_d_avant: Details) -> bool:
    """Un mois d'avant refait change-t-il le nom des heures payées ce mois-ci ?

    Faux pour un temps plein, un bulletin d'avant cette règle et des heures
    saisies à la main (elles sont payées comme elles ont été saisies)."""
    partiel = detail.get(CLE_TEMPS_PARTIEL) if isinstance(detail, Mapping) else None
    if not isinstance(partiel, Mapping) or partiel.get("saisies"):
        return False
    juste = partager_les_heures_payees(detail, mois, details_d_avant)
    return any(
        abs(attendu - _h(detail.get(cle))) >= 0.005
        for cle, attendu in (
            ("paye_25", juste.heures_sup_25),
            ("paye_50", juste.heures_sup_50),
            ("complementaires_10", juste.complementaires_10),
            ("complementaires_25", juste.complementaires_25),
        )
    )


def mois_de_la_periode(year: int, month: int, settings: Any) -> set[str]:
    """Les mois de paie de la période de modulation, du premier à celui-ci."""
    from app.modules.modulation.domain.compteur_reporte import fin_de_periode_de_modulation

    mois = {_cle((year, month))}
    a, m = year, month
    for _ in range(11):
        a, m = (a, m - 1) if m > 1 else (a - 1, 12)
        if fin_de_periode_de_modulation(a, m, settings):
            break
        mois.add(_cle((a, m)))
    return mois


def complementaires_du_compteur(saisie_du_mois: Any) -> dict[str, float] | None:
    """Ce que le compteur paie en heures complémentaires ce mois-ci, ou None."""
    lues = (
        saisie_du_mois.get(CLE_COMPLEMENTAIRES_DU_COMPTEUR)
        if isinstance(saisie_du_mois, Mapping)
        else None
    )
    if not isinstance(lues, Mapping):
        return None
    return {cle: round(_h(lues.get(cle)), 2) for cle in ("hc1", "hc2", "dixieme", "payees")}


__all__ = [
    "CLE_COMPLEMENTAIRES_DU_COMPTEUR",
    "CLE_TEMPS_PARTIEL",
    "Partage",
    "complementaires_du_compteur",
    "heures_payees",
    "mois_de_la_periode",
    "partage_change",
    "partager_les_heures_payees",
]
