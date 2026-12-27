"""Compteur de modulation reporté (accord de modulation mensuelle) — domaine pur.

Règle de l'accord de Cartol (note de Gaëlle du 03/12/2026, méthode de la RH de
Cartol, feuille « 3-Heures supplémentaires » de 05/2025) :

- par jour, l'écart entre les heures faites et l'horaire contractuel, positif
  ou négatif ; un jour de repos de modulation pris est un écart négatif du
  jour (−7,83 h), sans débit à part ;
- par semaine entière (lundi au dimanche), 25 % = min(total, 8), négatif
  compris, et 50 % = ce qui dépasse 8 h (au-delà de 43 h pour un contrat de
  35 h) ;
- par mois : compteur = solde d'avant + heures du mois (25 % + 50 %), crédité
  heure pour heure, jamais majoré ; au-delà du plafond (14 h), l'excédent est
  payé en heures supplémentaires, le 50 % du mois d'abord, le reste à 25 %, et
  le compteur revient au plafond ; sinon rien n'est payé et le compteur est
  reporté tel quel.

Fin de la période de modulation (CCN métallurgie, art. 101.5.2 : en fin de
période, les heures au-delà de la moyenne sont payées en heures sup ; un manque
ne réduit pas le salaire) : le bulletin du dernier mois de la période paie tout
le solde positif et remet le compteur à 0, manque compris. La période se lit
sur `reference_period_months` (1 à 12) et le mois de `cycle_start_week_iso`
(janvier sans date). Cartol : 12 mois à partir de janvier, l'année civile
(bulletins Quadra de 2026, `periode-modulation-cartol-26-12.md`). Un salarié
réglé « toujours au compteur » garde son solde : l'alerte du bulletin dit
qu'il est à régler (payé ou pris en repos).

Réglage, sans migration : `hs_routing_policy = account_all`,
`account_credit_source = surplus_over_modulated` (« surplus au-delà du
modulé »), `max_account_balance_hours` = le plafond. Les autres réglages ne
changent rien.

Heures seulement : le forfait jours n'a pas de compteur d'heures.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, is_dataclass, replace
from datetime import date, timedelta
from typing import Any

#: Au-delà de 43 h dans la semaine, les heures sup passent à 50 %.
SEUIL_50_HEBDO = 43.0
#: Source d'une demande de récupération posée en congé (`_stamp_source_absence_conges`).
SOURCE_REPOS_DE_MODULATION = "recuperation_modulation"
#: Clé des saisies du mois où le générateur pose le bilan des semaines.
CLE_BILAN_DES_SEMAINES = "compteur_modulation_semaines"


def est_compteur_reporte(settings: Any) -> bool:
    """Le mode « compteur de modulation reporté » est-il réglé pour ces réglages ?"""
    return (
        getattr(settings, "hour_account_enabled", False) is True
        and getattr(settings, "hs_routing_policy", None) == "account_all"
        and getattr(settings, "account_credit_source", None) == "surplus_over_modulated"
        and isinstance(getattr(settings, "max_account_balance_hours", None), (int, float))
    )


def fin_de_periode_de_modulation(year: int, month: int, settings: Any) -> bool:
    """Le mois de paie `month` est-il le dernier de sa période de modulation ?

    Période de `reference_period_months` mois (1 à 12) qui commence au mois de
    `cycle_start_week_iso` (janvier sans date). Avec une date de départ, les
    périodes se comptent depuis elle (une période de 5 mois ne retombe pas
    chaque année sur les mêmes mois) ; avant elle, aucune fin."""
    try:
        n = int(getattr(settings, "reference_period_months", 12) or 12)
    except (TypeError, ValueError):
        n = 12
    n = min(max(n, 1), 12)
    depart = getattr(settings, "cycle_start_week_iso", None)
    if isinstance(depart, date):
        rang = (int(year) * 12 + int(month)) - (depart.year * 12 + depart.month)
        if rang < 0:
            return False
    else:
        rang = int(month) - 1
    return (rang + 1) % n == 0


def s_applique_au_compteur_reporte(duree_hebdo: Any) -> bool:
    """Le compteur reporté vaut pour tout contrat en heures, temps partiel compris.

    La RH de Cartol met ses temps partiels en modulation (feuille de 05/2025 :
    un 28 h au compteur, plafond de 14 h ; bulletins Quadra de 2026 : un 28 h et
    un 20 h, « SOLDE MODUL. » chaque mois) ; l'accord peut viser le temps
    partiel (C. trav. art. L3121-44). Celui qui n'a pas de modulation (feuille
    de 05/2025 : « n'a pas de modulation - payer en heures complémentaires »)
    porte la règle « toujours payées » sur sa fiche. Durée nulle ou illisible
    (forfait) : pas de compteur d'heures."""
    try:
        return float(duree_hebdo) > 0
    except (TypeError, ValueError):
        return False


def au_compteur_reporte_avec_sa_regle(settings: Any, regle_propre: str | None) -> bool:
    """Le salarié est-il au compteur reporté, sa règle propre (« toujours
    payées », « toujours au compteur ») lue avant celle de la société ?"""
    if (
        regle_propre
        and regle_propre != getattr(settings, "hs_routing_policy", None)
        and is_dataclass(settings)
        and getattr(settings, "hour_account_enabled", False) is True
    ):
        settings = replace(settings, hs_routing_policy=regle_propre)
    return est_compteur_reporte(settings)


def est_repos_de_modulation_pris(mouvement: Mapping[str, Any]) -> bool:
    """Le débit posé à la validation d'un repos de modulation : dans ce mode, le
    jour est déjà un écart négatif de sa semaine, il ne se débite pas deux fois."""
    return (
        str(mouvement.get("movement_type") or "") == "debit_recovery"
        and str(mouvement.get("source") or "") == "absence"
    )


def mouvements_du_compteur(mouvements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Les mouvements qui font le compteur dans ce mode : tous, sauf les débits
    des repos pris (comptés dans les écarts des semaines)."""
    return [m for m in mouvements if not est_repos_de_modulation_pris(m)]


def solde_avant_la_paie_du_mois(
    mouvements: list[dict[str, Any]], annee: int, mois: int
) -> float:
    """Le solde dont part le bulletin du mois : tous les mouvements jusqu'à ce
    mois, sauf ce que sa propre paie a posé. Une seule règle pour le calcul et
    pour savoir si le compteur a changé depuis (« À recalculer »)."""
    from app.modules.modulation.domain.hour_account_rules import (
        mouvements_hors_paie_du_mois,
        solde_au,
    )

    return solde_au(
        mouvements_du_compteur(mouvements_hors_paie_du_mois(mouvements, annee, mois)), annee, mois
    )


def variation_posee_par_la_paie_du_mois(
    mouvements: list[dict[str, Any]], annee: int, mois: int
) -> float:
    """Ce que le bulletin du mois a posé au compteur, tel qu'il y est aujourd'hui
    (0 sans mouvement) : à comparer à ce que le bulletin dit avoir posé."""
    from app.modules.modulation.domain.hour_account_rules import (
        compute_balance_from_movements,
        pose_par_la_paie_du_mois,
    )

    return compute_balance_from_movements(
        [m for m in mouvements if pose_par_la_paie_du_mois(m, annee, mois)]
    )


def _lundi(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _date(j: Mapping[str, Any]) -> date | None:
    try:
        return date(int(j["annee"]), int(j["mois"]), int(j["jour"]))
    except (KeyError, TypeError, ValueError):
        return None


def _repos_pose_sur_un_jour_de_travail(p: Mapping[str, Any]) -> bool:
    """Un jour de travail du modèle passé en « repos » au planning, son horaire
    gardé (Cartol, 21/09-25/10/2026 : 7,83 h ou 3,75 h) : un repos de modulation
    pris, que la RH compte en écart négatif du jour."""
    return str(p.get("type") or "") in ("repos", "weekend") and float(
        p.get("heures_prevues") or 0.0
    ) > 0


def _heures_prevues_du_jour(p: Mapping[str, Any]) -> float:
    """L'horaire de travail du jour : le sien, ou celui qu'une absence a remplacé."""
    if str(p.get("type") or "") == "travail" or _repos_pose_sur_un_jour_de_travail(p):
        return float(p.get("heures_prevues") or 0.0)
    avant = p.get("entree_avant_absence")
    if isinstance(avant, Mapping) and str(avant.get("type") or "") == "travail":
        return float(avant.get("heures_prevues") or 0.0)
    return 0.0


def _horaire_usuel_par_jour_de_semaine(planned_all: list[dict[str, Any]]) -> dict[int, float]:
    """L'horaire de travail le plus fréquent de chaque jour de la semaine
    (lundi = 0) au planning : celui du modèle de semaine."""
    vus: dict[int, dict[float, int]] = {}
    for p in planned_all:
        d = _date(p)
        if d is None or str(p.get("type") or "") != "travail":
            continue
        heures = float(p.get("heures_prevues") or 0.0)
        if heures > 0:
            compte = vus.setdefault(d.weekday(), {})
            compte[heures] = compte.get(heures, 0) + 1
    return {jour: max(compte, key=lambda h: (compte[h], h)) for jour, compte in vus.items()}


def _absence_sans_horaire(p: Mapping[str, Any]) -> bool:
    """Un jour d'absence (congé, arrêt, férié…) posé sans l'horaire qu'il a
    remplacé (`entree_avant_absence`) : congés posés avant la photo du planning."""
    return (
        str(p.get("type") or "") not in ("travail", "repos", "weekend", "")
        and not isinstance(p.get("entree_avant_absence"), Mapping)
        and float(p.get("heures_prevues") or 0.0) <= 0
    )


def horaire_contractuel_par_jour(
    planned_all: list[dict[str, Any]],
    duree_hebdo: float,
    duree_par_lundi: Mapping[date, float] | None = None,
) -> dict[date, float]:
    """L'horaire contractuel de chaque jour de travail prévu, au centième.

    L'horaire du planning, sans dépasser le contrat dans la semaine : le
    surplus est retiré des derniers jours (Cartol : 7 h 50 du lundi au jeudi et
    3 h 45 le vendredi au planning = 35 h 05 ; la RH compte 7,83 et 3,67).
    Un jour d'absence posé sans son horaire d'avant compte l'horaire usuel de
    son jour de semaine : sinon le vendredi d'une semaine avec un congé le
    lundi garde 3,75 h au lieu de 3,67 (−0,08 h au compteur, 3 bulletins
    d'octobre 2026)."""
    usuel = _horaire_usuel_par_jour_de_semaine(planned_all)
    par_semaine: dict[date, list[tuple[date, float]]] = {}
    for p in planned_all:
        d = _date(p)
        heures = _heures_prevues_du_jour(p)
        if d is not None and heures <= 0 and _absence_sans_horaire(p):
            heures = usuel.get(d.weekday(), 0.0)
        if d is None or heures <= 0:
            continue
        par_semaine.setdefault(_lundi(d), []).append((d, heures))
    horaire: dict[date, float] = {}
    for lundi, jours in par_semaine.items():
        # Horaire daté : la semaine coupée par un changement de durée a son seuil.
        plafond = float((duree_par_lundi or {}).get(lundi, duree_hebdo) or 0.0)
        cumul = 0.0
        for d, heures in sorted(jours):
            retenu = max(0.0, min(heures, plafond - cumul)) if plafond > 0 else heures
            cumul += heures
            horaire[d] = round(retenu, 2)
    return horaire


def _dans(d: date, bornes: tuple[date | None, date | None]) -> bool:
    debut, fin = bornes
    return (debut is None or d >= debut) and (fin is None or d <= fin)


def ecarts_des_semaines(
    planned_all: list[dict[str, Any]],
    actual_all: list[dict[str, Any]],
    fenetre: tuple[date, date],
    duree_hebdo: float,
    *,
    contrat: tuple[date | None, date | None] = (None, None),
    mois_sans_pointage: Any = None,
    duree_par_lundi: Mapping[date, float] | None = None,
) -> dict[date, float]:
    """Écart (fait − contractuel) de chaque semaine dont le lundi est dans la
    fenêtre, par lundi.

    - jour de travail prévu et pointé : heures faites − horaire contractuel ;
      prévu sans pointage (ou mois sans aucun pointage) : neutre ;
    - repos de modulation pris (congé posé par une demande de récupération, ou
      jour de travail du modèle passé en repos au planning) : − horaire
      contractuel du jour ;
    - congé payé, arrêt, férié, école, RTT, absence non rémunérée : neutres
      (payés ou retenus ailleurs) ;
    - jour non prévu (repos, week-end) travaillé : + heures faites.
    Hors contrat (avant l'entrée, après la sortie), rien ne compte.
    """
    debut, fin = fenetre
    horaire = horaire_contractuel_par_jour(planned_all, duree_hebdo, duree_par_lundi)
    reel: dict[date, float] = {}
    for j in actual_all:
        d = _date(j)
        # Le repli sur le planning (mois sans pointage) n'est pas un pointage.
        if d is None or j.get("source_repli_planning") or j.get("heures_faites") in (None, ""):
            continue
        reel[d] = float(j.get("heures_faites") or 0.0)

    ecarts: dict[date, float] = {}
    vus: set[date] = set()

    def ajouter(d: date, ecart: float) -> None:
        lundi = _lundi(d)
        ecarts[lundi] = round(ecarts.get(lundi, 0.0) + round(ecart, 2), 2)

    def dans_la_periode(d: date) -> bool:
        return debut <= _lundi(d) <= fin and _dans(d, contrat)

    for p in planned_all:
        d = _date(p)
        if d is None or not dans_la_periode(d):
            continue
        vus.add(d)
        type_prevu = str(p.get("type") or "")
        if type_prevu == "travail":
            if mois_sans_pointage is not None and mois_sans_pointage(d):
                continue
            if d in reel:
                ajouter(d, reel[d] - horaire.get(d, 0.0))
            continue
        if (
            type_prevu == "conges_payes"
            and str(p.get("source_absence") or "") == SOURCE_REPOS_DE_MODULATION
        ):
            ajouter(d, -horaire.get(d, 0.0))
            continue
        if _repos_pose_sur_un_jour_de_travail(p):
            ajouter(d, reel.get(d, 0.0) - horaire.get(d, 0.0))
            continue
        if type_prevu in ("repos", "weekend") and reel.get(d, 0.0) > 0:
            ajouter(d, reel[d])
    for d, faites in reel.items():
        if d not in vus and faites > 0 and dans_la_periode(d):
            ajouter(d, faites)
    return dict(sorted(ecarts.items()))


_JOURS = ("lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche")
CODE_ALERTE_PERIODE = "modulation_periode_semaines_entieres"


def alerte_periode_en_semaines(
    fin: date | None, *, sortie: date | None = None
) -> dict[str, Any] | None:
    """Le compteur compte des semaines entières (du lundi au dimanche) : une
    période de paie qui ne finit pas un dimanche coupe une semaine entre deux
    bulletins. L'alerte du bulletin le dit ; None quand la période finit un
    dimanche, ou au jour de la sortie (dernier bulletin : rien à couper)."""
    if fin is None or fin.weekday() == 6 or (sortie is not None and fin == sortie):
        return None
    return {
        "code": CODE_ALERTE_PERIODE,
        "critique": False,
        "severity": "warning",
        "message": (
            f"Compteur de modulation : la période de paie finit le {_JOURS[fin.weekday()]} "
            f"{fin:%d/%m}, pas un dimanche. Période à régler en semaines entières "
            "(du lundi au dimanche), puis recalculer le bulletin."
        ),
        "donnee_non_officielle": False,
    }


CODE_ALERTE_REPOS_NON_COMPTE = "modulation_repos_non_compte"


def repos_de_modulation_non_comptes(
    planned_all: list[dict[str, Any]],
    demandes: list[Mapping[str, Any]],
    fenetre: tuple[date, date],
    *,
    contrat: tuple[date | None, date | None] = (None, None),
) -> list[date]:
    """Les jours d'une récupération de modulation validée que le compteur ne
    compte pas : son débit est écarté (`mouvements_du_compteur`), et le
    planning de ce jour ne porte pas de repos de modulation (repos sans
    horaire, autre congé). Le repos disparaît alors du compteur (C.R., Cartol,
    02/10/2026 : congé payé posé le même jour, −3,67 h). Une récupération
    prise en heures laisse le jour en « travail » : elle n'est pas visée."""
    debut, fin = fenetre
    jours: set[date] = set()
    for demande in demandes:
        if str(demande.get("type") or "") != "recuperation_modulation":
            continue
        for brut in demande.get("selected_days") or []:
            try:
                jours.add(date.fromisoformat(str(brut)[:10]))
            except ValueError:
                continue
    perdus = []
    for p in planned_all:
        d = _date(p)
        if d is None or d not in jours or not (debut <= _lundi(d) <= fin) or not _dans(d, contrat):
            continue
        type_prevu = str(p.get("type") or "")
        compte = type_prevu == "travail" or _repos_pose_sur_un_jour_de_travail(p) or (
            type_prevu == "conges_payes"
            and str(p.get("source_absence") or "") == SOURCE_REPOS_DE_MODULATION
        )
        if not compte:
            perdus.append(d)
    return sorted(set(perdus))


def alerte_repos_non_comptes(jours: list[str] | list[date]) -> dict[str, Any] | None:
    """L'alerte du bulletin pour les repos de modulation que le compteur ne compte pas."""
    dates = sorted({date.fromisoformat(str(j)[:10]) for j in jours or []})
    if not dates:
        return None
    liste = ", ".join(f"{d:%d/%m}" for d in dates)
    if len(dates) > 1:
        sujet = f"les repos de modulation du {liste} ne sont pas comptés"
    else:
        sujet = f"le repos de modulation du {liste} n'est pas compté"
    return {
        "code": CODE_ALERTE_REPOS_NON_COMPTE,
        "critique": False,
        "severity": "warning",
        "message": (
            f"Compteur de modulation : {sujet}. Ce jour-là, le planning porte "
            "un autre congé ou un repos sans horaire. Retirez l'absence en trop ou remettez "
            "l'horaire du jour au planning, puis recalculez le bulletin."
        ),
        "donnee_non_officielle": False,
    }


CODE_ALERTE_FIN_DE_PERIODE = "modulation_fin_de_periode"


def alerte_fin_de_periode(detail: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """L'alerte du bulletin du dernier mois de la période de modulation : ce qui
    a été payé et effacé, ou le solde à régler d'un salarié « toujours au
    compteur ». Aussi, ce mois-là ou au départ, ce que des heures saisies à la
    main ont laissé au compteur (`reste_a_regler`). None hors de ces cas."""
    if not isinstance(detail, Mapping):
        return None
    if detail.get("reste_a_regler"):
        return _alerte_reste_a_regler(detail)
    if not detail.get("fin_de_periode"):
        return None
    if detail.get("plafond") is None:
        solde = float(detail.get("solde_apres") or 0.0)
        if solde == 0:
            return None
        if solde > 0:
            message = (
                f"Fin de la période de modulation : {_heures(solde)} restent au compteur de ce "
                "salarié réglé « toujours au compteur ». À régler : "
                + (
                    "heures complémentaires payées (« Heures du mois » du bulletin)"
                    if (detail.get("temps_partiel") or {}).get("en_cours") == "partiel"
                    else "heures sup payées (saisie du mois)"
                )
                + " ou repos à prendre."
            )
        else:
            message = (
                f"Fin de la période de modulation : un manque de {_heures(-solde)} reste au "
                "compteur de ce salarié réglé « toujours au compteur ». À régler : l'effacer "
                "ou le reprendre sur la période suivante."
            )
    else:
        sup = round(float(detail.get("paye_25") or 0.0) + float(detail.get("paye_50") or 0.0), 2)
        complementaires = round(
            float(detail.get("complementaires_10") or 0.0)
            + float(detail.get("complementaires_25") or 0.0),
            2,
        )
        efface = float(detail.get("manque_efface") or 0.0)
        morceaux = []
        if sup > 0:
            morceaux.append(f"{_heures(sup)} payées en heures sup")
        if complementaires > 0:
            morceaux.append(f"{_heures(complementaires)} payées en heures complémentaires")
        if efface > 0:
            morceaux.append(f"manque de {_heures(efface)} effacé, sans retenue")
        message = (
            "Fin de la période de modulation : compteur soldé"
            + (f" ({', '.join(morceaux)})" if morceaux else "")
            + ", il repart de 0."
        )
    return {
        "code": CODE_ALERTE_FIN_DE_PERIODE,
        "critique": False,
        "severity": "info",
        "message": message,
        "donnee_non_officielle": False,
    }


def _alerte_reste_a_regler(detail: Mapping[str, Any]) -> dict[str, Any] | None:
    solde = float(detail.get("solde_apres") or 0.0)
    moment = (
        "Départ du salarié"
        if detail.get("reste_a_regler") == "depart"
        else "Fin de la période de modulation"
    )
    if solde > 0:
        message = (
            f"{moment} : {_heures(solde)} au compteur ne sont pas payées, à cause des heures "
            "saisies à la main ce mois-ci. À régler : retirer la saisie (tout le compteur est "
            "alors payé) ou y ajouter ces heures."
        )
    elif solde < 0:
        message = (
            f"{moment} : un manque de {_heures(-solde)} reste au compteur, à cause des heures "
            "saisies à la main ce mois-ci. À régler : retirer la saisie ou la réduire."
        )
    else:
        return None
    return {
        "code": CODE_ALERTE_FIN_DE_PERIODE,
        "critique": False,
        "severity": "warning",
        "message": message,
        "donnee_non_officielle": False,
    }


def _heures(h: float) -> str:
    return f"{h:.2f}".replace(".", ",") + " h"


def repartir_la_semaine(total: float, duree_hebdo: float) -> tuple[float, float]:
    """(25 %, 50 %) d'une semaine : 25 % = min(total, 43 − contrat), négatif
    compris ; 50 % = ce qui dépasse."""
    seuil25 = max(SEUIL_50_HEBDO - float(duree_hebdo or 0.0), 0.0)
    return round(min(total, seuil25), 2), round(max(total - seuil25, 0.0), 2)


@dataclass(frozen=True)
class BilanDesSemaines:
    semaines: tuple[tuple[date, float, float, float], ...]
    heures_25: float
    heures_50: float

    def en_saisie(self) -> dict[str, Any]:
        """Sous la forme que les saisies du mois transportent (JSON)."""
        return {
            "semaines": [
                {"lundi": lundi.isoformat(), "ecart": total, "h25": h25, "h50": h50}
                for lundi, total, h25, h50 in self.semaines
            ],
            "heures_25": self.heures_25,
            "heures_50": self.heures_50,
        }


def bilan_des_semaines(
    ecarts: Mapping[date, float],
    duree_hebdo: float,
    duree_par_lundi: Mapping[date, float] | None = None,
) -> BilanDesSemaines:
    semaines = []
    h25 = h50 = 0.0
    for lundi, total in sorted(ecarts.items()):
        a, b = repartir_la_semaine(total, (duree_par_lundi or {}).get(lundi, duree_hebdo))
        semaines.append((lundi, round(total, 2), a, b))
        h25 += a
        h50 += b
    return BilanDesSemaines(tuple(semaines), round(h25, 2), round(h50, 2))


@dataclass(frozen=True)
class CompteurDuMois:
    solde_avant: float
    heures_25: float
    heures_50: float
    paye_25: float
    paye_50: float
    solde_apres: float
    semaines: list[dict[str, Any]] = field(default_factory=list)
    #: Dernier mois de la période : le solde a été réglé (payé, manque effacé).
    fin_de_periode: bool = False
    #: Manque effacé en fin de période (heures, positif), jamais retenu.
    manque_efface: float = 0.0
    #: Temps partiel : heures payées en heures complémentaires (à 10 %, à 25 %) ;
    #: `paye_25` et `paye_50` ne comptent alors que les heures sup.
    complementaires_10: float = 0.0
    complementaires_25: float = 0.0
    #: Temps partiel : le compte de ses heures complémentaires ; None à temps plein.
    temps_partiel: dict[str, Any] | None = None

    @property
    def heures_du_mois(self) -> float:
        return round(self.heures_25 + self.heures_50, 2)

    @property
    def paye(self) -> float:
        return round(
            self.paye_25 + self.paye_50 + self.complementaires_10 + self.complementaires_25, 2
        )

    @property
    def mouvement(self) -> float:
        """Ce que le mois pose au compteur : heures du mois − heures payées."""
        return round(self.solde_apres - self.solde_avant, 2)


def compteur_du_mois(
    solde_avant: float,
    heures_25: float,
    heures_50: float,
    plafond: float | None,
    *,
    paye_impose: tuple[float, float] | None = None,
    semaines: list[dict[str, Any]] | None = None,
    fin_de_periode: bool = False,
) -> CompteurDuMois:
    """Le compteur du mois et les heures sup qu'il paie.

    `fin_de_periode` : dernier mois de la période de modulation ; tout le solde
    positif est payé (le 50 % du mois d'abord) et le compteur revient à 0, un
    manque aussi, sans retenue. Sans effet pour « toujours au compteur »
    (`plafond` None) et pour des heures saisies à la main.

    `plafond` None : tout reste au compteur, rien n'est payé (salarié réglé
    « toujours au compteur »).
    `paye_impose` : heures sup saisies à la main (25 %, 50 %) ; elles sont
    payées telles quelles et le compteur garde le reste (avant − payé + mois)."""
    solde_avant = round(float(solde_avant or 0.0), 2)
    heures_25 = round(float(heures_25 or 0.0), 2)
    heures_50 = round(max(float(heures_50 or 0.0), 0.0), 2)
    compteur = round(solde_avant + heures_25 + heures_50, 2)
    if fin_de_periode and paye_impose is None and plafond is not None:
        paye = round(max(compteur, 0.0), 2)
        p50 = round(min(heures_50, paye), 2)
        p25 = round(paye - p50, 2)
        return CompteurDuMois(
            solde_avant=solde_avant,
            heures_25=heures_25,
            heures_50=heures_50,
            paye_25=p25,
            paye_50=p50,
            solde_apres=0.0,
            semaines=list(semaines or []),
            fin_de_periode=True,
            manque_efface=round(max(-compteur, 0.0), 2),
        )
    if paye_impose is not None:
        p25 = round(max(float(paye_impose[0] or 0.0), 0.0), 2)
        p50 = round(max(float(paye_impose[1] or 0.0), 0.0), 2)
    else:
        paye = 0.0 if plafond is None else round(max(compteur - float(plafond), 0.0), 2)
        p50 = round(min(heures_50, paye), 2)
        p25 = round(paye - p50, 2)
    return CompteurDuMois(
        solde_avant=solde_avant,
        heures_25=heures_25,
        heures_50=heures_50,
        paye_25=p25,
        paye_50=p50,
        solde_apres=round(compteur - p25 - p50, 2),
        semaines=list(semaines or []),
    )
