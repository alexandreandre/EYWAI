"""Mi-temps thérapeutique (TPT-b) : payer le temps travaillé, retenir le reste.

Un jour de mi-temps thérapeutique est un jour d'arrêt où le salarié travaille
une partie du temps (demande d'arrêt de type « Mi-temps thérapeutique », saisie
jour par jour). Avant TPT-b, le bulletin se générait mais ces heures étaient
écartées, sous une alerte critique. Ici, avant l'analyse des horaires :

- **aux heures** : la retenue du jour est le prévu moins le fait (le prévu est
  l'horaire du jour avant l'arrêt, sinon la journée du contrat) ; les heures
  faites restent au réel et se paient comme des heures normales (heures sup
  seulement au-delà de la durée de la semaine, comme tout jour). Un jour saisi
  à 0 h retient le prévu du jour (arrêt entier) ;
- **jour sans saisie** (ni entrée, ni heures ; le repli sur le planning n'en est
  pas une) : dans une semaine (lundi-dimanche) sans AUCUNE saisie au réel, 50 % de
  la journée prévue, comme Quadra (Cartol, octobre 2026 : du 26 au 30/10, après
  la fenêtre de pointage) ; dans une semaine pointée, un arrêt entier : celui qui
  badge et ne badge pas ce jour-là n'est pas venu (la badgeuse n'écrit rien un
  jour sans badge). Toute saisie au réel pointe la semaine, 0 compris, sur un
  jour de travail ou un jour d'arrêt du mi-temps ; seul un 0 sur un congé, un
  repos, un week-end ou un férié ne la pointe pas (l'écran les remplit). Le
  bulletin nomme ces jours (décisions des 06 et 07/12/2026) ;
- **au forfait jours** : le réel ne dit que « jour travaillé » (1) ou non (0).
  Un jour du mi-temps retient la part non travaillée, `1 − quotité`, avec une
  quotité de 50 % par défaut (rien en base ne dit la quotité prescrite) ; un
  jour marqué 0 au réel est un jour d'arrêt entier, et ce jour-là seulement : un
  jour sans saisie reste à 50 %, quelle que soit la semaine (seul un 0 posé dit
  « non travaillé », `planning_repli`) ;
- **férié chômé compris dans le mi-temps** : un jour du mi-temps. Sa part
  travaillée (quotité du mois × prévu du jour) est payée comme un férié chômé
  (C. trav. L3133-3) ; seule la part non travaillée est retenue, et couverte
  par l'arrêt (`CLE_FERIE_RETENU`, lue par `feries_retenus_avec_leur_absence`).
  Au forfait, une demi-journée à 50 % (décision du 07/12/2026) ;
- la **quotité du mois** (fait ÷ prévu sur les jours du mi-temps) est posée sur
  ces jours (`quotite_mi_temps`) : le maintien ne garantit que la part non
  travaillée (légal et barème), et l'IJ est plafonnée à la perte de gain (CSS R323-3) ;
- un jour du mi-temps où du temps est fait ou payé porte `temps_mi_temps_paye` :
  le moteur le compte comme un jour couvert (pas d'« absence intégrale du mois »).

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

#: Quotité de travail retenue faute de temps saisi : chaque jour au forfait
#: jours ; aux heures, un jour sans aucune saisie au réel (décision du 06/12/2026).
QUOTITE_PAR_DEFAUT = 0.5
QUOTITE_FORFAIT_PAR_DEFAUT = QUOTITE_PAR_DEFAUT

#: Code de l'alerte (non critique) qui dit comment le mi-temps a été payé.
CODE_ALERTE_MI_TEMPS_PAYE = "mi_temps_therapeutique_paye"
#: Code de l'alerte (non critique) qui nomme les jours du mi-temps sans saisie au réel.
CODE_ALERTE_MI_TEMPS_SANS_SAISIE = "mi_temps_therapeutique_sans_saisie"
#: Marque d'un jour du mi-temps où du temps est fait ou payé (jour couvert du mois).
CLE_TEMPS_PAYE = "temps_mi_temps_paye"
#: Clé des saisies du mois : les arrêts de mi-temps validés, passés au calcul du forfait.
CLE_SAISIE_MI_TEMPS_VALIDES = "mi_temps_therapeutique_valides"
#: Sur un férié compris dans le mi-temps : la part retenue avec l'arrêt (heures, ou
#: jour au forfait) ; le reste du férié est payé. 0 : rien n'est retenu.
CLE_FERIE_RETENU = "ferie_mi_temps_retenu"


@dataclass(frozen=True)
class MiTempsDuMois:
    """Ce que le mi-temps thérapeutique a donné pour un mois."""

    jours: tuple[date, ...] = ()
    #: Aux heures : heures prévues et faites sur ces jours ; au forfait : jours.
    prevu: float = 0.0
    fait: float = 0.0
    forfait: bool = False
    #: Jours sans aucune saisie au réel (à 50 % ou entiers, voir `jours_par_defaut`).
    jours_sans_saisie: tuple[date, ...] = ()
    #: Aux heures : la part de `fait` posée par défaut sur ces jours.
    fait_par_defaut: float = 0.0
    #: Parmi eux, ceux d'une semaine sans aucune saisie : retenus à 50 %.
    jours_par_defaut: tuple[date, ...] = ()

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


def _lundi(cle: tuple[int, int, int]) -> date:
    d = date(*cle)
    return date.fromordinal(d.toordinal() - d.weekday())


def _prevu_du_jour(entree: Mapping[str, Any], journee: float) -> float:
    """L'horaire du jour avant l'arrêt, sinon la journée du contrat."""
    avant = entree.get("entree_avant_absence")
    heures = _nombre(avant.get("heures_prevues")) if isinstance(avant, Mapping) else 0.0
    return heures if heures > 0 else journee


def _prevu_du_ferie(entree: Mapping[str, Any], journee: float, *, forfait: bool) -> float:
    """Ce que le férié aurait été travaillé : au forfait, la journée ; aux heures,
    l'horaire du jour (avant l'arrêt, sinon au planning), sinon la journée du contrat."""
    if forfait:
        return journee
    prevu = _prevu_du_jour(entree, 0.0)
    if prevu <= 0:
        prevu = _nombre(entree.get("heures_prevues"))
    return prevu if prevu > 0 else journee


#: Jours dont un 0 au réel est rempli par l'écran : ce 0 ne pointe pas la semaine
#: (repos, week-end, férié ; RTT et congé sans solde sont des congés, comme
#: tout type qui dit « conge »).
_TYPES_A_ZERO_REMPLI = frozenset({"repos", "weekend", "ferie", "rtt", "absence_non_remuneree"})


def _zero_rempli_par_l_ecran(cle: tuple[int, int, int], type_du_jour: str) -> bool:
    """Un congé, un repos, un week-end ou un férié : l'écran y remplit 0."""
    return (
        date(*cle).weekday() >= 5
        or type_du_jour in _TYPES_A_ZERO_REMPLI
        or "conge" in type_du_jour
    )


def _semaines_pointees(
    reel: Sequence[Mapping[str, Any]],
    jours_du_mi_temps: set[tuple[int, int, int]],
    type_prevu: Mapping[tuple[int, int, int], str],
) -> set[date]:
    """Les lundis des semaines où le salarié a saisi quelque chose au réel.

    Toute saisie pointe la semaine, 0 compris, sur un jour de travail ou un jour
    d'arrêt du mi-temps. Seul un 0 sur un congé, un repos, un week-end ou un
    férié ne la pointe pas : l'écran les remplit (J.-E.P., octobre : les congés
    du 19 au 23/10 portent 0,0 au réel). Décisions du 07/12/2026 (points 3 et 6).
    Le type du jour est celui du planning, sinon celui du réel."""
    lundis: set[date] = set()
    for entree in reel:
        cle = _cle(entree)
        if cle is None or entree.get("source_repli_planning"):
            continue
        heures = entree.get("heures_faites")
        if heures in (None, ""):
            continue
        if _nombre(heures) > 0 or cle in jours_du_mi_temps:
            lundis.add(_lundi(cle))
            continue
        type_du_jour = type_prevu.get(cle) or str(entree.get("type") or "")
        if not _zero_rempli_par_l_ecran(cle, type_du_jour):
            lundis.add(_lundi(cle))
    return lundis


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

    # Ce qui est saisi au réel : des heures (0 compris). Une entrée sans heures,
    # ou le repli sur le planning d'un mois sans pointage, n'est pas une saisie.
    fait_par_cle: dict[tuple[int, int, int], float] = {}
    for entree in reel:
        cle = _cle(entree)
        if cle is None or cle not in cles or entree.get("source_repli_planning"):
            continue
        if entree.get("heures_faites") in (None, ""):
            continue
        fait_par_cle[cle] = round(fait_par_cle.get(cle, 0.0) + _nombre(entree.get("heures_faites")), 2)
    zero_explicite = {cle for cle, fait in fait_par_cle.items() if fait == 0}
    # Aux heures, semaines pointées (toute saisie, 0 compris, hors 0 rempli par
    # l'écran) : un jour du mi-temps sans saisie y est un arrêt entier ; ailleurs,
    # 50 % par défaut. Au forfait, un 0 posé ne vaut que pour son jour : sans
    # saisie, toujours 50 %.
    derniere = {(_cle(e)): i for i, e in enumerate(prevu) if _cle(e) is not None}
    jours_d_arret = {
        cle for cle in cles if cle in derniere and est_un_arret(str(prevu[derniere[cle]].get("type") or ""))
    }
    type_prevu = {cle: str(prevu[i].get("type") or "") for cle, i in derniere.items()}
    semaines_saisies = set() if forfait else _semaines_pointees(reel, jours_d_arret, type_prevu)

    par_mois: dict[tuple[int, int], dict[str, Any]] = {}
    nouveau_prevu: list[dict] = []
    feries: list[dict] = []
    retires_du_reel: set[tuple[int, int, int]] = set()
    for i, entree in enumerate(prevu):
        cle = _cle(entree)
        if cle in cles and derniere.get(cle) == i and entree.get("type") == "ferie":
            # Férié chômé du mi-temps : sa part retenue se pose une fois la
            # quotité du mois connue (plus bas).
            copie = {**entree, "mi_temps_therapeutique": True}
            copie["_prevu_du_ferie"] = _prevu_du_ferie(entree, journee, forfait=forfait)
            feries.append(copie)
            nouveau_prevu.append(copie)
            continue
        if cle not in cles or derniere.get(cle) != i or not est_un_arret(str(entree.get("type") or "")):
            nouveau_prevu.append(entree)
            continue
        cumul = par_mois.setdefault(
            (cle[0], cle[1]),
            {"jours": [], "prevu": 0.0, "fait": 0.0, "sans_saisie": [], "par_defaut": [], "defaut": 0.0},
        )
        cumul["jours"].append(date(*cle))
        sans_saisie = cle not in fait_par_cle
        par_defaut = sans_saisie and _lundi(cle) not in semaines_saisies
        if sans_saisie:
            cumul["sans_saisie"].append(date(*cle))
        if par_defaut:
            cumul["par_defaut"].append(date(*cle))
        copie = dict(entree)
        if forfait:
            travaille = (not sans_saisie and cle not in zero_explicite) or par_defaut
            part = QUOTITE_PAR_DEFAUT if travaille else 0.0
            cumul["prevu"] += 1.0
            cumul["fait"] += part
            if part > 0:
                # La part non travaillée, en jour ; le « 1 » du réel est retiré
                # pour que l'arrêt du jour atteigne le bulletin.
                copie["heures_prevues"] = round(1.0 - part, 4)
                retires_du_reel.add(cle)
            else:
                # Arrêt entier : la journée (0 au planning du forfait = 1 jour).
                copie["heures_prevues"] = 0.0
            fait = part
        else:
            heures_prevues = _prevu_du_jour(entree, journee)
            if par_defaut:
                # Semaine sans rien au réel : 50 % de la journée prévue.
                fait = heures_prevues * QUOTITE_PAR_DEFAUT
                cumul["defaut"] += fait
            elif sans_saisie:
                # Semaine pointée, ce jour sans rien : arrêt entier.
                fait = 0.0
            else:
                fait = min(fait_par_cle[cle], heures_prevues)
            cumul["prevu"] += heures_prevues
            cumul["fait"] += fait
            absent = round(heures_prevues - fait, 2)
            if fait > 0 and absent > 0:
                copie["heures_prevues"] = absent
                copie["quotite_absence"] = round(absent / heures_prevues, 4)
            elif fait > 0:
                # Journée entière travaillée : aucune retenue ce jour-là.
                copie["heures_prevues"] = 0.0
            else:
                # Arrêt entier (saisi à 0 h, ou sans saisie dans une semaine
                # pointée) : le prévu DU JOUR, pas la journée du contrat.
                copie["heures_prevues"] = round(heures_prevues, 2)
        copie["mi_temps_therapeutique"] = True
        if fait > 0:
            copie[CLE_TEMPS_PAYE] = True
        nouveau_prevu.append(copie)

    mois = {
        cle_mois: MiTempsDuMois(
            jours=tuple(sorted(c["jours"])),
            prevu=round(c["prevu"], 2),
            fait=round(c["fait"], 2),
            forfait=forfait,
            jours_sans_saisie=tuple(sorted(c["sans_saisie"])),
            fait_par_defaut=round(c["defaut"], 2),
            jours_par_defaut=tuple(sorted(c["par_defaut"])),
        )
        for cle_mois, c in par_mois.items()
    }
    for entree in nouveau_prevu:
        if entree.get("mi_temps_therapeutique") and entree.get("type") != "ferie":
            quotite = mois[(int(entree["annee"]), int(entree["mois"]))].quotite
            if quotite is not None:
                entree["quotite_mi_temps"] = quotite
    for ferie in feries:
        # La quotité du mois (tirée des jours travaillés), 50 % sans elle.
        du_mois = mois.get((int(ferie["annee"]), int(ferie["mois"])))
        quotite = du_mois.quotite if du_mois is not None else None
        if quotite is None:
            quotite = QUOTITE_PAR_DEFAUT
        prevu_du_ferie = ferie.pop("_prevu_du_ferie")
        ferie["quotite_mi_temps"] = quotite
        ferie[CLE_FERIE_RETENU] = round((1.0 - quotite) * prevu_du_ferie, 4 if forfait else 2)
        if quotite > 0:
            ferie[CLE_TEMPS_PAYE] = True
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
    elif mi_temps.fait_par_defaut > 0:
        detail = (
            f"{_heures_fr(mi_temps.fait - mi_temps.fait_par_defaut)} h travaillées et "
            f"{_heures_fr(mi_temps.fait_par_defaut)} h par défaut payées sur "
            f"{_heures_fr(mi_temps.prevu)} h prévues"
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


def _plages(jours: Sequence[date]) -> str:
    """« le 18/09 », « du 21/09 au 30/09 », jointes ; un week-end ne coupe pas une plage."""
    plages: list[list[date]] = []
    for jour in sorted(set(jours)):
        if plages:
            dernier = plages[-1][-1]
            entre = [date.fromordinal(o) for o in range(dernier.toordinal() + 1, jour.toordinal())]
            if all(j.weekday() >= 5 for j in entre):
                plages[-1].append(jour)
                continue
        plages.append([jour])
    textes = [
        f"le {p[0]:%d/%m}" if len(p) == 1 else f"du {p[0]:%d/%m} au {p[-1]:%d/%m}" for p in plages
    ]
    return textes[0] if len(textes) == 1 else f"{', '.join(textes[:-1])} et {textes[-1]}"


def alerte_mi_temps_sans_saisie(mi_temps: MiTempsDuMois | None) -> dict[str, Any] | None:
    """Les jours du mi-temps sans rien au réel (avertissement) : à 50 % dans une
    semaine sans aucune saisie, entiers dans une semaine pointée."""
    if mi_temps is None or not mi_temps.jours_sans_saisie:
        return None
    if mi_temps.forfait:
        quoi = "réel non saisi"
        suite = "saisissez 1 (travaillé) ou 0 (non travaillé) au réel"
    else:
        quoi = "heures non saisies"
        suite = "saisissez le réel pour un calcul exact"
    defaut = set(mi_temps.jours_par_defaut)
    entiers = [j for j in mi_temps.jours_sans_saisie if j not in defaut]
    parties = []
    if defaut:
        parties.append(f"{_plages(sorted(defaut))} : {_pourcent(1 - QUOTITE_PAR_DEFAUT)} retenus par défaut")
    if entiers:
        parties.append(f"{_plages(entiers)}, dans une semaine pointée : journée entière retenue")
    return {
        "code": CODE_ALERTE_MI_TEMPS_SANS_SAISIE,
        "severity": "warning",
        "critique": False,
        "message": f"Mi-temps thérapeutique : {quoi} {' ; '.join(parties)}, {suite}.",
        "jours": [{"annee": j.year, "mois": j.month, "jour": j.day} for j in mi_temps.jours_sans_saisie],
    }


def marquer_les_jours_payes(
    planned_calendar: Mapping[str, Any] | None,
    prevu_corrige: Sequence[Mapping[str, Any]],
    annee: int,
    mois: int,
) -> dict[str, Any]:
    """Le planning du mois (tel qu'en base), où chaque jour du mi-temps qui paie du
    temps porte `temps_mi_temps_paye` : le moteur le compte comme un jour couvert.
    Rien d'autre ne change (les heures du planning restent celles de la base)."""
    payes = {
        int(e["jour"])
        for e in prevu_corrige
        if e.get(CLE_TEMPS_PAYE) and _cle(e) is not None and (int(e["annee"]), int(e["mois"])) == (annee, mois)
    }
    donnees = dict(planned_calendar or {})
    if not payes:
        return donnees
    donnees["calendrier_prevu"] = [
        {**e, CLE_TEMPS_PAYE: True}
        if isinstance(e, Mapping) and str(e.get("jour") or "").isdigit() and int(e["jour"]) in payes
        else e
        for e in donnees.get("calendrier_prevu") or []
    ]
    return donnees


__all__ = [
    "CLE_FERIE_RETENU",
    "CLE_SAISIE_MI_TEMPS_VALIDES",
    "CLE_TEMPS_PAYE",
    "CODE_ALERTE_MI_TEMPS_PAYE",
    "CODE_ALERTE_MI_TEMPS_SANS_SAISIE",
    "QUOTITE_FORFAIT_PAR_DEFAUT",
    "QUOTITE_PAR_DEFAUT",
    "MiTempsDuMois",
    "alerte_mi_temps_paye",
    "alerte_mi_temps_sans_saisie",
    "appliquer_mi_temps_therapeutique",
    "marquer_les_jours_payes",
]
