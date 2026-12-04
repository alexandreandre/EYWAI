"""Mi-temps thérapeutique (TPT-b) : payer le temps travaillé, retenir le reste.

Un jour de mi-temps thérapeutique est un jour d'arrêt où le salarié travaille
une partie du temps (demande d'arrêt de type « Mi-temps thérapeutique », saisie
jour par jour). TPT-a laissait générer le bulletin mais écartait ces heures,
sous une alerte critique. Ici, avant l'analyse des horaires :

- **aux heures** : la retenue du jour est le prévu moins le fait (le prévu est
  l'horaire du jour avant l'arrêt, sinon la journée du contrat) ; les heures
  faites restent au réel et se paient comme des heures normales (heures sup
  seulement au-delà de la durée de la semaine, comme tout jour) ;
- **au forfait jours** : le réel ne dit que « jour travaillé » (1) ou non (0).
  Un jour du mi-temps retient la part non travaillée, `1 − quotité`, avec une
  quotité de 50 % par défaut (rien en base ne dit la quotité prescrite) ; un
  jour marqué 0 au réel est un jour d'arrêt entier ;
- la **quotité du mois** (fait ÷ prévu sur les jours du mi-temps) est posée sur
  ces jours (`quotite_mi_temps`) : le maintien ne garantit que la part non
  travaillée, et l'IJ est plafonnée à la perte de gain (CSS R323-3).

Module pur : le générateur lui passe le prévu, le réel et les arrêts validés, et
garde les siens intacts (l'empreinte d'entrée lit les lignes de la base).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.modules.schedules.domain.conflits_arret import (
    est_un_arret,
    jours_de_mi_temps_therapeutique,
)

#: Quotité de travail retenue au forfait jours, faute d'heures au réel.
QUOTITE_FORFAIT_PAR_DEFAUT = 0.5

#: Code de l'alerte (non critique) qui dit comment le mi-temps a été payé.
CODE_ALERTE_MI_TEMPS_PAYE = "mi_temps_therapeutique_paye"


@dataclass(frozen=True)
class MiTempsDuMois:
    """Ce que le mi-temps thérapeutique a donné pour un mois."""

    jours: tuple[date, ...] = ()
    #: Aux heures : heures prévues et faites sur ces jours ; au forfait : jours.
    prevu: float = 0.0
    fait: float = 0.0
    forfait: bool = False

    @property
    def quotite(self) -> float | None:
        if self.prevu <= 0:
            return None
        return round(min(self.fait / self.prevu, 1.0), 4)


def _nombre(valeur: Any) -> float:
    try:
        return float(valeur or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _cle(entree: Mapping[str, Any]) -> tuple[int, int, int] | None:
    try:
        return int(entree["annee"]), int(entree["mois"]), int(entree["jour"])
    except (KeyError, TypeError, ValueError):
        return None


def _prevu_du_jour(entree: Mapping[str, Any], journee: float) -> float:
    """L'horaire du jour avant l'arrêt, sinon la journée du contrat."""
    avant = entree.get("entree_avant_absence")
    heures = _nombre(avant.get("heures_prevues")) if isinstance(avant, Mapping) else 0.0
    return heures if heures > 0 else journee


def appliquer_mi_temps_therapeutique(
    calendrier_prevu: Sequence[Mapping[str, Any]],
    calendrier_reel: Sequence[Mapping[str, Any]],
    absences_validees: Sequence[Mapping[str, Any]] | None,
    *,
    forfait: bool,
    journee: float,
) -> tuple[list[dict], list[dict], dict[tuple[int, int], MiTempsDuMois]]:
    """Le prévu et le réel à analyser, et le mi-temps de chaque mois.

    Les entrées doivent être datées (`annee`, `mois`, `jour`). Les entrées
    touchées sont des copies ; les autres sont rendues telles quelles.
    """
    prevu = [dict(e) for e in calendrier_prevu if isinstance(e, Mapping)]
    reel = [dict(e) for e in calendrier_reel if isinstance(e, Mapping)]
    cles = {
        cle
        for cle in jours_de_mi_temps_therapeutique(prevu, [dict(a) for a in absences_validees or []])
        if None not in cle
    }
    if not cles:
        return prevu, reel, {}

    fait_par_cle: dict[tuple[int, int, int], float] = {}
    zero_explicite: set[tuple[int, int, int]] = set()
    for entree in reel:
        cle = _cle(entree)
        if cle is None or cle not in cles:
            continue
        fait_par_cle[cle] = round(fait_par_cle.get(cle, 0.0) + _nombre(entree.get("heures_faites")), 2)
        if entree.get("heures_faites") is not None and _nombre(entree.get("heures_faites")) == 0:
            zero_explicite.add(cle)

    par_mois: dict[tuple[int, int], dict[str, Any]] = {}
    nouveau_prevu: list[dict] = []
    retires_du_reel: set[tuple[int, int, int]] = set()
    derniere = {(_cle(e)): i for i, e in enumerate(prevu) if _cle(e) is not None}
    for i, entree in enumerate(prevu):
        cle = _cle(entree)
        if cle not in cles or derniere.get(cle) != i or not est_un_arret(str(entree.get("type") or "")):
            nouveau_prevu.append(entree)
            continue
        cumul = par_mois.setdefault((cle[0], cle[1]), {"jours": [], "prevu": 0.0, "fait": 0.0})
        cumul["jours"].append(date(*cle))
        copie = dict(entree)
        if forfait:
            travaille = cle not in zero_explicite
            part = QUOTITE_FORFAIT_PAR_DEFAUT if travaille else 0.0
            cumul["prevu"] += 1.0
            cumul["fait"] += part
            if part > 0:
                # La part non travaillée, en jour ; le « 1 » du réel est retiré
                # pour que l'arrêt du jour atteigne le bulletin.
                copie["heures_prevues"] = round(1.0 - part, 4)
                retires_du_reel.add(cle)
        else:
            heures_prevues = _prevu_du_jour(entree, journee)
            fait = min(fait_par_cle.get(cle, 0.0), heures_prevues)
            cumul["prevu"] += heures_prevues
            cumul["fait"] += fait
            absent = round(heures_prevues - fait, 2)
            if fait > 0 and absent > 0:
                copie["heures_prevues"] = absent
                copie["quotite_absence"] = round(absent / heures_prevues, 4)
            elif fait > 0:
                # Journée entière travaillée : aucune retenue ce jour-là.
                copie["heures_prevues"] = 0.0
        copie["mi_temps_therapeutique"] = True
        nouveau_prevu.append(copie)

    mois = {
        cle_mois: MiTempsDuMois(
            jours=tuple(sorted(c["jours"])),
            prevu=round(c["prevu"], 2),
            fait=round(c["fait"], 2),
            forfait=forfait,
        )
        for cle_mois, c in par_mois.items()
    }
    for entree in nouveau_prevu:
        if entree.get("mi_temps_therapeutique"):
            quotite = mois[(int(entree["annee"]), int(entree["mois"]))].quotite
            if quotite is not None:
                entree["quotite_mi_temps"] = quotite
    if retires_du_reel:
        reel = [e for e in reel if _cle(e) not in retires_du_reel]
    return nouveau_prevu, reel, mois


def _pourcent(quotite: float) -> str:
    return f"{round(quotite * 100):d} %"


def _heures_fr(heures: float) -> str:
    return f"{round(heures, 2):g}".replace(".", ",")


def alerte_mi_temps_paye(mi_temps: MiTempsDuMois | None) -> dict[str, Any] | None:
    """Ce que le bulletin dit du mi-temps (avertissement, jamais bloquant)."""
    if mi_temps is None or not mi_temps.jours:
        return None
    premier, dernier = mi_temps.jours[0], mi_temps.jours[-1]
    quand = (
        f"le {premier:%d/%m}" if premier == dernier else f"du {premier:%d/%m} au {dernier:%d/%m}"
    )
    quotite = mi_temps.quotite
    if mi_temps.forfait:
        detail = (
            f"chaque jour retient la part non travaillée ({_pourcent(1 - QUOTITE_FORFAIT_PAR_DEFAUT)} "
            "par défaut, le forfait ne dit pas le temps du jour) ; un jour sans travail se marque 0 au réel"
        )
    else:
        detail = (
            f"{_heures_fr(mi_temps.fait)} h travaillées payées sur {_heures_fr(mi_temps.prevu)} h prévues"
        )
    suite = (
        f" ; quotité {_pourcent(quotite)} : maintien sur la part non travaillée, IJ plafonnées à la perte de gain"
        if quotite is not None and 0 < quotite < 1
        else ""
    )
    return {
        "code": CODE_ALERTE_MI_TEMPS_PAYE,
        "severity": "warning",
        "critique": False,
        "message": f"Mi-temps thérapeutique {quand} : {detail}{suite}. Vérifiez les heures saisies.",
        "jours": [{"annee": j.year, "mois": j.month, "jour": j.day} for j in mi_temps.jours],
    }


__all__ = [
    "CODE_ALERTE_MI_TEMPS_PAYE",
    "QUOTITE_FORFAIT_PAR_DEFAUT",
    "MiTempsDuMois",
    "alerte_mi_temps_paye",
    "appliquer_mi_temps_therapeutique",
]
