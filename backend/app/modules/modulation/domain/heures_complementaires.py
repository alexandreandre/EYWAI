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

Un contrat qui change de régime (35 h → 28 h, ou l'inverse) a deux réserves au
compteur : les heures faites à temps plein, des heures sup, et celles faites à
temps partiel, des heures complémentaires. Celles du régime en cours sortent
d'abord, celles d'avant sont au fond (payées au-delà, en fin de période ou au
départ). Une semaine est à temps plein si son lundi l'est.

Fonctions pures : le bulletin les calcule, la liste des bulletins les rejoue
pour savoir si un mois d'avant refait change le partage (« À recalculer »).
"""

from __future__ import annotations

import calendar
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

#: Ce que le bilan des semaines et le détail du compteur portent d'un temps partiel.
CLE_TEMPS_PARTIEL = "temps_partiel"
#: Les heures complémentaires que le compteur paie, dans les saisies du mois du
#: moteur : `hc1`, `hc2`, et leur compte sur la période (`dixieme`, `payees`).
CLE_COMPLEMENTAIRES_DU_COMPTEUR = "heures_complementaires_du_compteur"
#: Ce que la RH a saisi à la main ce mois-ci (`temps_partiel.saisies`) : les heures
#: sup (rien n'est alors payé d'office), ou les seules complémentaires (les heures
#: sup du compteur restent payées).
SAISIES_TOUTES = "toutes"
SAISIES_COMPLEMENTAIRES = "complementaires"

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
    #: Les bulletins d'avant dont le partage a tenu compte ("2026-10").
    mois_lus: list[str] = field(default_factory=list)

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


def _lecteur_de_regime(partiel: Mapping[str, Any]) -> Callable[[date], bool]:
    """Le contrat était-il à temps plein ce jour-là ? Avant le premier passage
    noté, il était dans l'autre régime ; sans passage, à temps partiel."""
    passages = sorted(
        (jour, str(regime))
        for cle, regime in (partiel.get("regimes") or {}).items()
        if (jour := _date(cle)) is not None
    )

    def a_temps_plein(jour: date) -> bool:
        if not passages:
            return False
        depuis = [regime for le, regime in passages if le <= jour]
        return depuis[-1] == "plein" if depuis else passages[0][1] != "plein"

    return a_temps_plein


@dataclass(frozen=True)
class _Reserves:
    """Ce que le compteur porte avant de payer le mois, par régime. Du même signe
    toutes les deux : le manque de l'une se comble d'abord sur l'autre."""

    temps_plein: float
    temps_partiel: float
    #: Heures à 50 % du mois faites dans une semaine à temps plein.
    a_50_temps_plein: float

    @property
    def compteur(self) -> float:
        return round(self.temps_plein + self.temps_partiel, 2)


def _part_du_temps_plein(heures: float, compteur: float) -> float:
    return round(max(min(compteur, 0.0), min(heures, max(compteur, 0.0))), 2)


def _reserves_du_mois(
    veille: tuple[float, float] | None,
    detail: Mapping[str, Any],
    mois: Mois,
    a_temps_plein: Callable[[date], bool],
) -> _Reserves:
    """`veille` : (heures de temps plein, solde) laissés par le bulletin d'avant ;
    None au premier bulletin lu, où le solde repris est du régime de la semaine
    d'avant sa première semaine. Ce qui a bougé entre les deux (mouvement de la
    RH, bulletin manquant) est du régime en cours."""
    avant = _h(detail.get("solde_avant"))
    semaines = [
        (lundi, s)
        for s in detail.get("semaines") or []
        if isinstance(s, Mapping) and (lundi := _date(s.get("lundi"))) is not None
    ]
    if veille is None:
        premiere = min((lundi for lundi, _ in semaines), default=date(*mois, 1))
        plein = avant if a_temps_plein(premiere - timedelta(days=7)) else 0.0
    else:
        plein, solde = veille
        if a_temps_plein(_dernier_jour(mois)):
            plein += avant - solde
    pleines = [s for lundi, s in semaines if a_temps_plein(lundi)]
    compteur = round(avant + _h(detail.get("heures_du_mois")), 2)
    plein = _part_du_temps_plein(
        _part_du_temps_plein(plein, avant) + sum(_h(s.get("ecart")) for s in pleines), compteur
    )
    return _Reserves(
        temps_plein=plein,
        temps_partiel=round(compteur - plein, 2),
        a_50_temps_plein=round(sum(_h(s.get("h50")) for s in pleines), 2),
    )


def _apres_la_paie(reserves: _Reserves, detail: Mapping[str, Any]) -> tuple[float, float]:
    """(heures de temps plein, solde) encore au compteur une fois le mois payé,
    chaque heure sous le nom que le bulletin lui a donné."""
    a_50 = _h(detail.get("paye_50"))
    if (detail.get(CLE_TEMPS_PARTIEL) or {}).get("saisies") != SAISIES_TOUTES:
        # D'office, le 50 % d'une semaine à temps partiel n'est pas du temps plein.
        a_50 = min(a_50, reserves.a_50_temps_plein)
    solde = detail.get("solde_apres")
    # Le solde du bulletin : en fin de période, un manque y est effacé.
    solde = reserves.compteur - heures_payees(detail) if solde is None else _h(solde)
    plein = reserves.temps_plein - _h(detail.get("paye_25")) - a_50
    return _part_du_temps_plein(plein, solde), round(solde, 2)


def _dernier_jour(mois: Mois) -> date:
    return date(*mois, calendar.monthrange(*mois)[1])


def _depuis_le_dernier_zero(
    avant: list[tuple[Mois, Mapping[str, Any]]], detail: Mapping[str, Any], partiel: Mapping[str, Any]
) -> list[tuple[Mois, Mapping[str, Any]]]:
    """Les bulletins à relire pour séparer les réserves : depuis celui d'avant le
    premier changement de régime (ce qui a bougé après lui est du nouveau régime),
    ou depuis le dernier mois ouvert sur un compteur à 0."""
    passages = [jour for cle in partiel.get("regimes") or {} if (jour := _date(cle)) is not None]
    if not passages or abs(_h(detail.get("solde_avant"))) < 0.005:
        return []
    premier = min(passages)
    depuis = sum(1 for m, _ in avant if m < (premier.year, premier.month))
    utiles = avant[max(depuis - 1, 0):]
    for rang in range(len(utiles) - 1, -1, -1):
        if abs(_h(utiles[rang][1].get("solde_avant"))) < 0.005:
            return utiles[rang:]
    return utiles


def _dixieme_des_heures_reprises(partiel: Mapping[str, Any], premier: str) -> float:
    """Revenu à temps plein, un salarié peut avoir au compteur des heures faites à
    temps partiel avant `premier`, le premier bulletin lu : elles ont au moins le
    dixième d'un mois de cet horaire. 0 quand il n'y en a pas."""
    if partiel.get("en_cours") != "plein":
        return 0.0
    passages = sorted((str(jour), regime) for jour, regime in (partiel.get("regimes") or {}).items())
    if passages and passages[0][1] == "partiel":
        depuis = passages[0][0][:7]
    else:
        depuis = str(partiel.get("entree") or "")
    return _h(partiel.get("dernier_dixieme")) if depuis < premier else 0.0


def partager_les_heures_payees(
    detail: Mapping[str, Any], mois: Mois, details_d_avant: Details
) -> Partage:
    """Le partage des heures payées ce mois-ci entre heures sup et heures
    complémentaires (10 %, 25 %).

    `detail` : le compteur du mois (solde d'avant, heures, heures payées, semaines)
    et, sous `temps_partiel`, `dixiemes` ({"2026-10": 12.1333} : les mois à temps
    partiel de la période), `regimes` (les passages de l'un à l'autre), `periode`
    (son premier mois), `entree` (celui du contrat), `en_cours` et
    `dernier_dixieme`. `details_d_avant` : le même détail des bulletins d'avant,
    chaque heure payée sous son nom ; ceux d'un contrat d'avant ne comptent pas."""
    partiel = detail.get(CLE_TEMPS_PARTIEL) or {}
    dixiemes = {str(k): _h(v) for k, v in (partiel.get("dixiemes") or {}).items()}
    avant = sorted(
        (
            (m, d)
            for m, d in details_d_avant
            if isinstance(d, Mapping) and m < mois and _cle(m) >= str(partiel.get("entree") or "")
        ),
        key=lambda ligne: ligne[0],
    )

    debut = str(partiel.get("periode") or min(dixiemes, default=_cle(mois)))
    du_compte = [(m, d) for m, d in avant if _cle(m) >= debut]
    premier = _cle(du_compte[0][0]) if du_compte else _cle(mois)
    dixieme = round(
        max(
            sum(h for cle, h in dixiemes.items() if cle >= premier),
            _dixieme_des_heures_reprises(partiel, premier),
        ),
        2,
    )
    deja_a_10 = round(sum(_h(d.get("complementaires_10")) for _, d in du_compte), 2)
    deja_payees = round(
        deja_a_10 + sum(_h(d.get("complementaires_25")) for _, d in du_compte), 2
    )

    a_temps_plein = _lecteur_de_regime(partiel)
    relus = _depuis_le_dernier_zero(avant, detail, partiel)
    veille: tuple[float, float] | None = None
    for m, d in relus:
        veille = _apres_la_paie(_reserves_du_mois(veille, d, m, a_temps_plein), d)
    reserves = _reserves_du_mois(veille, detail, mois, a_temps_plein)

    payees = heures_payees(detail)
    if a_temps_plein(_dernier_jour(mois)):
        sup = min(payees, max(reserves.temps_plein, 0.0))
    else:
        sup = min(max(payees - reserves.temps_partiel, 0.0), max(reserves.temps_plein, 0.0))
    # Au-delà de 43 h dans une semaine, le compteur paie à 50 % : il le garde,
    # et n'entame les heures de temps plein que si la semaine l'était.
    sup_50 = round(min(_h(detail.get("paye_50")), payees), 2)
    sup_25 = round(
        min(max(sup - min(sup_50, reserves.a_50_temps_plein), 0.0), payees - sup_50), 2
    )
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
        temps_plein_restant=_apres_la_paie(
            reserves,
            {"paye_25": sup_25, "paye_50": sup_50, "complementaires_10": complementaires},
        )[0],
        mois_lus=sorted({_cle(m) for m, _ in (*du_compte, *relus)}),
    )


def partage_change(detail: Any, mois: Mois, details_d_avant: Details) -> bool:
    """Un mois d'avant refait change-t-il le nom des heures payées ce mois-ci ?

    Faux pour un temps plein, un bulletin d'avant cette règle et des heures
    saisies à la main (elles sont payées comme elles ont été saisies ; les heures
    sup restent calculées quand seules les complémentaires sont saisies). Faux
    aussi quand un des bulletins lus au calcul manque ici : on ne sait pas."""
    partiel = detail.get(CLE_TEMPS_PARTIEL) if isinstance(detail, Mapping) else None
    if not isinstance(partiel, Mapping) or partiel.get("saisies") == SAISIES_TOUTES:
        return False
    details_d_avant = list(details_d_avant)
    connus = {_cle(m) for m, d in details_d_avant if isinstance(d, Mapping)}
    if any(cle not in connus for cle in partiel.get("mois_lus") or []):
        return False
    a_partager, compares = detail, ("paye_25", "paye_50", "complementaires_10", "complementaires_25")
    if partiel.get("saisies"):
        # Le partage se refait sur ce que le compteur aurait payé sans la saisie.
        p25, p50 = partiel.get("d_office") or (0.0, 0.0)
        a_partager = {
            **detail, "paye_25": p25, "paye_50": p50,
            "complementaires_10": 0.0, "complementaires_25": 0.0,
        }
        compares = ("paye_25", "paye_50")
    juste = partager_les_heures_payees(a_partager, mois, details_d_avant)
    attendues = {
        "paye_25": juste.heures_sup_25,
        "paye_50": juste.heures_sup_50,
        "complementaires_10": juste.complementaires_10,
        "complementaires_25": juste.complementaires_25,
    }
    return any(abs(attendues[cle] - _h(detail.get(cle))) >= 0.005 for cle in compares)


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
    "SAISIES_COMPLEMENTAIRES",
    "SAISIES_TOUTES",
    "Partage",
    "complementaires_du_compteur",
    "heures_payees",
    "mois_de_la_periode",
    "partage_change",
    "partager_les_heures_payees",
]
