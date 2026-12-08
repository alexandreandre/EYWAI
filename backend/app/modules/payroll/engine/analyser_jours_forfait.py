from app.core.logging import get_logger, log_payroll_debug

logger = get_logger("modules.payroll.engine.analyser_jours_forfait")
# moteur_paie/analyser_jours_forfait.py
"""
Module d'analyse des jours travaillés pour les employés en forfait jour.

Ce module analyse les calendriers prévus et réels pour les employés en forfait jour,
où les données sont stockées en jours (0/1) plutôt qu'en heures.
"""

import sys
from app.modules.activite_partielle.domain.calendrier import TYPE_JOUR as TYPE_ACTIVITE_PARTIELLE
from datetime import date
from typing import Dict, Any, List
from collections import defaultdict
import json

from app.modules.payroll.planning_repli import (
    reel_forfait_avec_repli_planning_si_sans_pointage,
)
from app.modules.payroll.application.analyzer import (
    _MAINTIEN_EVENT_META_KEYS,
    _conserver_evenement_a_zero_heure,
)


def _metadata_for_aggregated_event_forfait(
    evenements_finaux: List[Dict[str, Any]],
    mois: int,
    annee: int,
    jour: int,
    type_ev: str,
) -> Dict[str, Any]:
    """Reprend les métadonnées perdues lors de l'agrégation (ex. arret_type).

    Équivalent forfait de `analyzer._metadata_for_aggregated_event`, qui n'apparie
    que sur le mois : ici la clé d'agrégation porte aussi l'année, l'appariement la
    reprend pour ne pas confondre deux mois homonymes d'années différentes.
    """
    meta: Dict[str, Any] = {}
    for ev in evenements_finaux:
        if ev.get("mois", mois) != mois or ev.get("annee", annee) != annee:
            continue
        if ev.get("jour") != jour or ev.get("type") != type_ev:
            continue
        for k in _MAINTIEN_EVENT_META_KEYS:
            if k in ev and k not in meta:
                meta[k] = ev[k]
        if meta.get("arret_type"):
            break
    return meta


#: FJ-LIGNES (M5, 03/12) : jours payés non travaillés que le bulletin du forfait
#: doit montrer, alors que le planning les pose à 0 jour.
TYPES_PAYES_PRESENTES_AU_FORFAIT = ("conges_payes", "evenement_familial")

#: Absences qui se posent aussi à la demi-journée (`quotite_absence` = 0,5).
TYPES_A_LA_DEMI_JOURNEE = frozenset({"conges_payes", "rtt", "absence_non_remuneree"})


def part_travaillee_d_une_demi_journee(jour_prevu: dict[str, Any]) -> float:
    """Part travaillée d'un jour d'absence posé à la demi-journée, 0 sinon.

    Un RTT du matin laisse l'après-midi travaillé : 0,5 jour. Avant le 08/12, la
    journée entière sortait des jours travaillés du forfait.
    """
    if jour_prevu.get("type") not in TYPES_A_LA_DEMI_JOURNEE:
        return 0.0
    try:
        quotite = float(jour_prevu.get("quotite_absence") or 1.0)
    except (TypeError, ValueError):
        return 0.0
    return round(1.0 - quotite, 2) if 0.0 < quotite < 1.0 else 0.0


def jours_payes_a_presenter_au_forfait(
    planned_data_all_months: list[dict[str, Any]],
    actual_data_all_months: list[dict[str, Any]],
    date_debut_periode: date | None,
    date_fin_periode: date | None,
) -> list[dict[str, Any]]:
    """Congés payés et événements familiaux du planning d'un forfait jours, non travaillés.

    L'analyse du mois les écarte (0 jour, rien à retenir) : le bulletin n'en
    portait aucune ligne (retour d'Elsa du 03/12, M5). Ils sont rendus à part,
    pour l'impression seulement (`calcul_brut_forfait.lignes_des_jours_payes_au_forfait`) :
    le calendrier du calcul ne change pas. Un jour travaillé (réel à 1) n'en est pas un,
    sauf une demi-journée : le réel y dit l'autre moitié du jour.
    """
    travailles = {
        (j.get("annee"), j.get("mois"), j.get("jour"))
        for j in actual_data_all_months
        if (j.get("heures_faites") or 0) == 1
    }
    jours: list[dict[str, Any]] = []
    for j in planned_data_all_months:
        if j.get("type") not in TYPES_PAYES_PRESENTES_AU_FORFAIT:
            continue
        try:
            jour = date(int(j["annee"]), int(j["mois"]), int(j["jour"]))
        except (KeyError, TypeError, ValueError):
            continue
        if date_debut_periode and date_fin_periode and not (date_debut_periode <= jour <= date_fin_periode):
            continue
        if (j.get("annee"), j.get("mois"), j.get("jour")) in travailles and not (
            part_travaillee_d_une_demi_journee(j)
        ):
            continue
        evenement = {
            "jour": jour.day,
            "mois": jour.month,
            "annee": jour.year,
            "type": j["type"],
            "date_complete": jour.isoformat(),
        }
        for cle in ("quotite_absence", "demi_journee", "source_absence"):
            if cle in j:
                evenement[cle] = j[cle]
        jours.append(evenement)
    return sorted(jours, key=lambda e: e["date_complete"])


def analyser_jours_forfait_du_mois(
    planned_data_all_months: List[Dict[str, Any]],
    actual_data_all_months: List[Dict[str, Any]],
    annee: int,
    mois: int,
    employee_name: str,
    date_debut_periode: date | None = None,
    date_fin_periode: date | None = None,
) -> List[Dict[str, Any]]:
    """
    Analyse les jours travaillés pour un employé en forfait jour.

    Pour le forfait jour :
    - heures_prevues = 1 → Jour prévu (travaillé)
    - heures_prevues = 0 → Jour non prévu (non travaillé)
    - heures_faites = 1 → Jour travaillé (fait)
    - heures_faites = 0 → Jour non travaillé (fait)

    Args:
        planned_data_all_months: Liste des jours prévus (M-1, M, M+1)
        actual_data_all_months: Liste des jours réels (M-1, M, M+1)
        annee: Année du mois à analyser
        mois: Mois à analyser
        employee_name: Nom de l'employé (pour les logs)
        date_debut_periode: Date de début de la période de paie (optionnel)
        date_fin_periode: Date de fin de la période de paie (optionnel)

    Returns:
        Liste d'événements de paie adaptés au forfait jour
        Si date_debut_periode et date_fin_periode sont fournies, filtre selon la période.
        Sinon, filtre uniquement le mois demandé (comportement par défaut).
    """
    log_payroll_debug(logger, f'INFO: Analyse des jours forfait pour {employee_name} - {mois:02d}/{annee}...')

    prevu_data = planned_data_all_months
    # Repli « sans pointage » mois par mois, comme le générateur des heures : une
    # période de paie à cheval prend des jours du mois d'avant, qui sans repli
    # restaient sans réel et devenaient des absences injustifiées (24/11).
    mois_a_couvrir = {(annee, mois)} | {
        (j.get("annee", annee), j["mois"]) for j in prevu_data if j.get("mois")
    }
    # Un réel resté en heures (import de relevés d'avant le 24/11) sur un jour
    # prévu travaillé dit un jour travaillé : ramené à 1, il ne devient jamais une
    # absence injustifiée. Sur un arrêt, un congé ou un jour chômé, il reste tel
    # quel : à 1, le jour non travaillé disparaîtrait du bulletin.
    type_prevu = {
        (j.get("annee", annee), j.get("mois"), j.get("jour")): j.get("type")
        for j in prevu_data
    }
    reel_data = [
        {**j, "heures_faites": 1}
        if isinstance(j.get("heures_faites"), (int, float))
        and not isinstance(j.get("heures_faites"), bool)
        and j["heures_faites"] > 1
        and type_prevu.get((j.get("annee", annee), j.get("mois"), j.get("jour")), "travail")
        == "travail"
        else j
        for j in actual_data_all_months
    ]
    for annee_m, mois_m in sorted(mois_a_couvrir):
        reel_data = reel_forfait_avec_repli_planning_si_sans_pointage(
            prevu_data, reel_data, annee=annee_m, mois=mois_m
        )
    log_payroll_debug(logger, f'DEBUG: nb_jours_prevus={len(prevu_data)}, nb_jours_reels={len(reel_data)}')

    # Debug : Afficher la répartition par mois
    if date_debut_periode and date_fin_periode:
        log_payroll_debug(logger, f"DEBUG: Période de paie : du {date_debut_periode.strftime('%d/%m/%Y')} au {date_fin_periode.strftime('%d/%m/%Y')}")
        prevu_par_mois = {}
        reel_par_mois = {}
        for j in prevu_data:
            m = j.get("mois", "?")
            prevu_par_mois[m] = prevu_par_mois.get(m, 0) + 1
        for j in reel_data:
            m = j.get("mois", "?")
            reel_par_mois[m] = reel_par_mois.get(m, 0) + 1
        log_payroll_debug(logger, f'DEBUG: Jours prévus par mois: {prevu_par_mois}')
        log_payroll_debug(logger, f'DEBUG: Jours réels par mois: {reel_par_mois}')

    # Étape 1 : Regrouper les données par semaine ISO
    semaines = defaultdict(
        lambda: {"prevu": [], "reel": [], "jours_non_travailles": []}
    )

    for j in prevu_data:
        jour_date = date(j["annee"], j["mois"], j["jour"])
        cle_semaine = jour_date.isocalendar()[:2]
        if j.get("type") == "travail":
            semaines[cle_semaine]["prevu"].append(j)
        else:
            semaines[cle_semaine]["jours_non_travailles"].append(j)

    for j in reel_data:
        jour_date = date(j["annee"], j["mois"], j["jour"])
        cle_semaine = jour_date.isocalendar()[:2]
        semaines[cle_semaine]["reel"].append(j)

    # Étape 2 : Analyser chaque semaine
    evenements_finaux = []

    for cle_semaine, data in semaines.items():
        demi_journees: set[tuple[int, int]] = set()
        # On ajoute les jours non-travaillés prévus (congés, fériés, etc.)
        for jour_prevu in data["jours_non_travailles"]:
            if jour_prevu.get("type") == TYPE_ACTIVITE_PARTIELLE:
                # Jour chômé : payé par les lignes d'activité partielle.
                continue
            part_travaillee = part_travaillee_d_une_demi_journee(jour_prevu)
            if part_travaillee:
                # L'absence ET l'autre moitié du jour, que le réel (0 ou 1 au
                # forfait) ne sait pas dire.
                demi_journees.add((jour_prevu["mois"], jour_prevu["jour"]))
                evenements_finaux.append(jour_prevu)
                evenements_finaux.append(
                    {
                        "jour": jour_prevu["jour"],
                        "mois": jour_prevu["mois"],
                        "annee": jour_prevu.get("annee", annee),
                        "type": "travail_base",
                        "heures": part_travaillee,
                    }
                )
                continue
            jour_travaille_reel = any(
                j["jour"] == jour_prevu["jour"]
                and j["mois"] == jour_prevu["mois"]
                and (j.get("heures_faites") or 0) == 1  # Jour travaillé = 1
                for j in data["reel"]
            )
            if not jour_travaille_reel:
                # Le jour non travaillé prévu n'a pas été travaillé → événement valide
                evenements_finaux.append(jour_prevu)

        # Traitement des jours travaillés réels
        for jour_reel in sorted(data["reel"], key=lambda x: (x["mois"], x["jour"])):
            heures_faites = jour_reel.get("heures_faites", 0)

            # En forfait jour, heures_faites = 1 signifie "jour travaillé"
            if heures_faites != 1 or (jour_reel["mois"], jour_reel["jour"]) in demi_journees:
                continue

            # Vérifier si ce jour était prévu comme jour travaillé
            jour_prevu = next(
                (
                    j
                    for j in data["prevu"]
                    if j["jour"] == jour_reel["jour"] and j["mois"] == jour_reel["mois"]
                ),
                None,
            )

            heures_prevues = jour_prevu.get("heures_prevues", 0) if jour_prevu else 0

            # Si le jour était prévu (heures_prevues = 1), c'est un jour travaillé normal
            if heures_prevues == 1:
                evenements_finaux.append(
                    {
                        "jour": jour_reel["jour"],
                        "mois": jour_reel["mois"],
                        "annee": jour_reel.get("annee", annee),
                        "type": "travail_base",
                        "heures": 1.0,  # 1 jour travaillé
                    }
                )
            else:
                # Jour travaillé mais non prévu → jour supplémentaire (rare en forfait jour)
                # On le traite comme un jour travaillé normal
                evenements_finaux.append(
                    {
                        "jour": jour_reel["jour"],
                        "mois": jour_reel["mois"],
                        "annee": jour_reel.get("annee", annee),
                        "type": "travail_base",
                        "heures": 1.0,
                    }
                )

        # Traitement des absences (jours prévus mais non travaillés)
        for jour_prevu in sorted(data["prevu"], key=lambda x: (x["mois"], x["jour"])):
            heures_prevues = jour_prevu.get("heures_prevues", 0)

            # Seulement les jours prévus comme travaillés (heures_prevues = 1)
            if heures_prevues != 1:
                continue

            jour_reel = next(
                (
                    j
                    for j in data["reel"]
                    if j["jour"] == jour_prevu["jour"]
                    and j["mois"] == jour_prevu["mois"]
                ),
                None,
            )

            heures_faites = jour_reel.get("heures_faites", 0) if jour_reel else 0

            # Si le jour était prévu mais pas fait → absence
            if heures_faites != 1:
                # Déterminer le type d'absence selon le type du jour prévu
                type_jour = jour_prevu.get("type", "travail")

                if type_jour == "travail":
                    # Absence injustifiée (jour prévu comme travaillé mais non fait)
                    ev_absence = {
                        "jour": jour_prevu["jour"],
                        "mois": jour_prevu["mois"],
                        "annee": jour_prevu.get("annee", annee),
                        "type": "absence_injustifiee_base",
                        "heures": 1.0,  # 1 jour d'absence
                    }
                    evenements_finaux.append(ev_absence)
                    # Debug pour les absences de janvier/février
                    if ev_absence["mois"] in [1, 2]:
                        log_payroll_debug(logger, f"DEBUG: Absence détectée : {ev_absence['jour']:02d}/{ev_absence['mois']:02d}/{ev_absence['annee']}")
                # Les autres types (congés, fériés) sont déjà gérés dans jours_non_travailles

    # Étape 3 : Agréger et filtrer selon la période de paie ou le mois
    agregats = defaultdict(float)
    jours_sans_heures = {}

    for ev in evenements_finaux:
        # Construire la date complète de l'événement
        ev_annee = ev.get("annee", annee)
        ev_mois = ev.get("mois", mois)
        ev_jour = ev.get("jour")

        if ev_jour is None:
            continue

        ev_date = date(ev_annee, ev_mois, ev_jour)

        # Filtrer selon la période de paie si fournie, sinon selon le mois
        if date_debut_periode and date_fin_periode:
            # Filtrer selon la période de paie (peut s'étendre sur plusieurs mois)
            if not (date_debut_periode <= ev_date <= date_fin_periode):
                if "absence" in ev.get("type", ""):
                    log_payroll_debug(logger, f"DEBUG: Événement d'absence exclu (hors période) : {ev_date.strftime('%d/%m/%Y')} (événement: {ev.get('type')})")
                continue
        else:
            # Comportement par défaut : filtrer uniquement le mois demandé
            if ev_mois != mois:
                continue

        # Clé d'agrégation incluant jour, mois, année et type pour préserver l'information du mois
        key = (ev["jour"], ev_mois, ev_annee, ev["type"])

        # Si l'événement a déjà un champ 'heures', on l'utilise
        if "heures" in ev:
            agregats[key] += ev.get("heures", 0.0)
        elif ev.get("heures_prevues") is not None:
            # Sinon, on utilise heures_prevues si disponible
            ev["heures"] = ev["heures_prevues"]
            agregats[key] += ev.get("heures", 0.0)
        else:
            # Jours sans heures (weekends, etc.) - préserver mois et année
            jours_sans_heures[key] = {**ev, "mois": ev_mois, "annee": ev_annee}

    # Créer la liste finale des événements agrégés avec mois et année.
    # Un jour d'arrêt est posé `heures_prevues=0` : sans l'exception
    # TYPES_SIGNIFICATIFS_A_ZERO_HEURE (miroir de l'analyseur horaire), le filtre
    # `v > 0` le supprimait ici même — l'arrêt n'atteignait jamais
    # `calcul_brut_forfait` et n'était donc jamais déduit, alors que le maintien
    # employeur, lui, était bien réinjecté en aval.
    evenements_agreges: List[Dict[str, Any]] = []
    for k, v in agregats.items():
        jour_ev, mois_ev, annee_ev, type_ev = k
        meta = _metadata_for_aggregated_event_forfait(
            evenements_finaux, mois_ev, annee_ev, jour_ev, type_ev
        )
        if v <= 0 and not _conserver_evenement_a_zero_heure(type_ev, meta):
            continue
        ev_out: Dict[str, Any] = {
            "jour": jour_ev,
            "mois": mois_ev,
            "annee": annee_ev,
            "type": type_ev,
            "heures": round(v, 2),
        }
        # Métadonnées perdues par l'agrégation (arret_type, subrogation_active…) :
        # `_extraire_arret_pour_maintien` en dépend pour qualifier l'arrêt.
        ev_out.update(meta)
        evenements_agreges.append(ev_out)
    evenements_agreges.extend(jours_sans_heures.values())

    # Debug : Compter les absences par mois
    absences_par_mois = {}
    for ev in evenements_agreges:
        if "absence" in ev.get("type", ""):
            m = ev.get("mois", "?")
            absences_par_mois[m] = absences_par_mois.get(m, 0) + 1

    if absences_par_mois:
        log_payroll_debug(logger, f'DEBUG: Absences détectées par mois: {absences_par_mois}')

    log_payroll_debug(logger, f'DEBUG: evenements_agreges={len(evenements_agreges)} événements')
    return sorted(
        evenements_agreges,
        key=lambda x: (x.get("annee", annee), x.get("mois", mois), x.get("jour", 0)),
    )


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    parser = argparse.ArgumentParser(
        description="Analyse les jours travaillés pour un employé en forfait jour."
    )
    parser.add_argument("nom_employe", type=str, help="Le nom du dossier de l'employé.")
    parser.add_argument("--annee", type=int, default=date.today().year)
    parser.add_argument("--mois", type=int, default=date.today().month)
    args = parser.parse_args()

    try:
        chemin_employe = Path("data/employes") / args.nom_employe

        # Charger les données prévues et réelles
        chemin_calendrier_prevu = (
            chemin_employe / "calendriers" / f"{args.mois:02d}.json"
        )
        chemin_horaires_reels = chemin_employe / "horaires" / f"{args.mois:02d}.json"

        if not chemin_calendrier_prevu.exists():
            raise FileNotFoundError(
                f"Le fichier calendrier prévu est introuvable pour {args.nom_employe}"
            )

        prevu_data = json.loads(
            chemin_calendrier_prevu.read_text(encoding="utf-8")
        ).get("calendrier_prevu", [])
        reel_data = []
        if chemin_horaires_reels.exists():
            reel_data = json.loads(
                chemin_horaires_reels.read_text(encoding="utf-8")
            ).get("calendrier_reel", [])

        # Ajouter les informations d'année et mois
        for j in prevu_data:
            j["annee"] = args.annee
            j["mois"] = args.mois
        for j in reel_data:
            j["annee"] = args.annee
            j["mois"] = args.mois

        evenements = analyser_jours_forfait_du_mois(
            prevu_data, reel_data, args.annee, args.mois, args.nom_employe
        )

        output_path = chemin_employe / "evenements_paie" / f"{args.mois:02d}.json"
        output_data = {
            "periode": {"annee": args.annee, "mois": args.mois},
            "calendrier_analyse": evenements,
        }

        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(output_data, f, indent=2, ensure_ascii=False)

        logger.info(f"✅ Fichier d'événements généré avec succès : {output_path}")

    except Exception as e:
        logger.warning(f'\nERREUR : {e}')

        logger.exception("Exception")
        sys.exit(1)
