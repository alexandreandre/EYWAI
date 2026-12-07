"""
Commandes (cas d'usage écriture) du module schedules.

Délèguent au repository et aux providers (infrastructure), règles du domain.
Comportement identique à l'ancien router. Lève ScheduleAppError.
"""
from app.core.logging import get_logger, log_app_debug
from app.shared.domain.pluriel import accord, pluriel

logger = get_logger("modules.schedules.application.commands")

import calendar as cal_mod
import json
from datetime import date
from typing import Any, Dict, List, Tuple

from app.modules.schedules.application import queries
from app.modules.schedules.application.exceptions import ScheduleAppError
from app.modules.schedules.application.service import (
    get_employee_company_and_statut,
    normalize_actual_hours_for_employee,
    normalize_planned_calendar_for_employee,
)
from app.modules.schedules.domain import rules as domain_rules
from app.modules.schedules.domain.arrondi_pointages import garder_les_arrondis
from app.modules.schedules.domain.horaires_pointes import garder_les_horaires
from app.modules.schedules.domain.exceptions import ScheduleNotFoundError
from app.modules.schedules.infrastructure.mappers import (
    extract_calendrier_prevu_from_planned_calendar,
    extract_calendrier_reel_from_actual_hours,
)
from app.modules.schedules.infrastructure.providers import (
    forfait_jour_provider,
    payroll_analyzer_provider,
)
from app.modules.schedules.infrastructure.queries import employee_company_reader
from app.modules.schedules.infrastructure.arrets_valides import arrets_valides_reader
from app.modules.schedules.infrastructure.repository import schedule_repository
from app.modules.payroll.planning_repli import appliquer_repli_sans_pointage_par_mois


def update_planned_calendar(
    employee_id: str,
    payload: Any,
    *,
    materialiser_absences: bool = True,
) -> Dict[str, str]:
    """
    Met à jour (ou crée) le calendrier prévu dans employee_schedules.
    payload : objet avec .year, .month, .calendrier_prevu (liste d'entrées Pydantic).

    materialiser_absences : la SAISIE RH d'un jour CP/RTT crée la demande
    validée correspondante. Les flux d'IMPORT (pointages, reprises) passent
    False : un relevé de pointeuse n'est pas une décision RH d'accorder un
    congé.
    """
    try:
        log_app_debug(logger, f"\n{'=' * 70}")
        log_app_debug(logger, '🔵 POST /planned-calendar - DEBUT')
        log_app_debug(logger, f"{'=' * 70}")
        log_app_debug(logger, f'Employee ID: {employee_id}')
        log_app_debug(logger, f'Year: {payload.year}, Month: {payload.month}')
        log_app_debug(logger, f"Nombre d'entrées calendrier: {len(payload.calendrier_prevu)}")

        company_id, employee_statut = get_employee_company_and_statut(employee_id)
        log_app_debug(logger, f'Company ID récupéré: {company_id}')
        log_app_debug(logger, f'Statut employé: {employee_statut}')

        calendrier_prevu_raw = [
            entry.model_dump() for entry in payload.calendrier_prevu
        ]
        # Demi-journée d'un CP/RTT saisi au calendrier : elle accompagne la
        # demande créée plus bas, jamais l'entrée du planning (clé serveur).
        demi_journees_saisies: Dict[int, str] = {
            int(entree.jour): entree.demi_journee
            for entree in payload.calendrier_prevu
            if getattr(entree, "demi_journee", None) in ("matin", "apres_midi")
            and entree.type in ("conges_payes", "rtt")
        }
        # Fusion sur l'existant : le payload client n'embarque pas toujours
        # les métadonnées d'absence, et un remplacement les effacerait.
        #
        # Un mois inexistant renvoie {"calendrier_prevu": []} sans lever :
        # l'exception ne survient donc que sur une vraie panne de lecture —
        # précisément le cas où écraser le mois avec le payload appauvri
        # détruirait des absences validées. On refuse d'écrire, en 503 pour
        # que l'appel soit rejouable.
        try:
            existant = queries.get_planned_calendar(
                employee_id, payload.year, payload.month
            ).get("calendrier_prevu", [])
        except Exception as e:
            logger.warning(
                "Calendrier existant illisible (%s) — enregistrement refusé.", e
            )
            raise ScheduleAppError(
                "unavailable",
                "Planning existant illisible : enregistrement refusé pour ne pas "
                "écraser d'éventuelles absences validées. Réessayez.",
                status_code=503,
            ) from e
        avert_requalification: List[Dict[str, Any]] = []
        existant_par_jour: Dict[int, Dict[str, Any]] = {}
        for e in existant or []:
            jour_e = domain_rules.coerce_jour(e.get("jour")) if isinstance(e, dict) else None
            if jour_e is not None:
                existant_par_jour[jour_e] = e
        calendrier_prevu_raw = domain_rules.merge_planned_entries(
            existant, calendrier_prevu_raw, warnings=avert_requalification
        )
        # Saisie RH directe d'un jour CP/RTT au calendrier : repérer les jours
        # NOUVELLEMENT typés (pas déjà projetés par une demande — origine
        # 'absence' — ni déjà de ce type avant la fusion) pour matérialiser la
        # demande validée après l'enregistrement, avec la photo du jour
        # d'avant (elle sert à la restauration si la demande est annulée).
        jours_absences_saisis: Dict[str, List[int]] = {}
        photos_avant: Dict[str, Dict[str, Any]] = {}
        for entry in calendrier_prevu_raw:
            type_jour = entry.get("type")
            if type_jour not in ("conges_payes", "rtt"):
                continue
            if entry.get("origine") == "absence":
                continue
            avant = existant_par_jour.get(entry.get("jour"))
            if avant and avant.get("type") == type_jour:
                continue  # jour historique, pas une saisie de ce push
            jours_absences_saisis.setdefault(type_jour, []).append(entry["jour"])
            if avant:
                iso = date(payload.year, payload.month, entry["jour"]).isoformat()
                photos_avant[iso] = {
                    "type": avant.get("type"),
                    "heures_prevues": avant.get("heures_prevues"),
                }
        calendrier_prevu_normalized = normalize_planned_calendar_for_employee(
            calendrier_prevu_raw, employee_statut
        )
        if domain_rules.is_forfait_jour(employee_statut):
            log_app_debug(logger, f'✅ Normalisation forfait jour appliquée: {len(calendrier_prevu_normalized)} entrées normalisées')

        json_content = {
            "periode": {"mois": payload.month, "annee": payload.year},
            "calendrier_prevu": calendrier_prevu_normalized,
        }
        log_app_debug(logger, '\n📦 JSON Content créé:')
        log_app_debug(logger, f"   - periode: {json_content['periode']}")
        log_app_debug(logger, f"   - calendrier_prevu: {len(json_content['calendrier_prevu'])} entrées")

        log_app_debug(logger, "\n🔄 Tentative d'upsert avec on_conflict='employee_id,year,month'")
        log_app_debug(logger, '   Données upsert: employee_id, company_id, year, month, planned_calendar')
        log_app_debug(logger, f'   Taille du calendrier: {len(calendrier_prevu_normalized)} entrées')

        schedule_repository.upsert_schedule(
            employee_id,
            company_id,
            payload.year,
            payload.month,
            planned_calendar=json_content,
        )

        log_app_debug(logger, '\n✅ Upsert réussi!')

        # « Une saisie RH enregistre un fait » : les jours CP/RTT posés au
        # calendrier deviennent des demandes VALIDÉES (une par jour), et le
        # retypage d'un jour issu d'une telle demande l'annule. Import
        # paresseux (couplage schedules → absences limité à ce point), et
        # échec non bloquant : le planning est enregistré, l'écart éventuel
        # est signalé dans warnings.
        #
        # NOTE permissions : ce POST n'exige que schedules.update, alors que
        # valider une demande exige ailleurs le niveau RH. Aujourd'hui la
        # saisie du planning EST un acte RH (aucun rôle planificateur non-RH
        # en usage) ; si un tel rôle apparaît, ajouter un garde explicite ici.
        if materialiser_absences and (jours_absences_saisis or avert_requalification):
            try:
                from app.modules.absences.application.commands import (
                    cancel_planning_absences_for_requalified_days,
                    create_absences_from_planning,
                )

                if avert_requalification:
                    avert_requalification.extend(
                        cancel_planning_absences_for_requalified_days(
                            employee_id,
                            year=payload.year,
                            month=payload.month,
                            requalifications=list(avert_requalification),
                        )
                    )
                if jours_absences_saisis:
                    avert_requalification.extend(
                        create_absences_from_planning(
                            employee_id,
                            company_id,
                            year=payload.year,
                            month=payload.month,
                            jours_par_type=jours_absences_saisis,
                            photos_avant=photos_avant or None,
                            demi_journees={
                                jour: demi
                                for jour, demi in demi_journees_saisies.items()
                                if any(jour in jours for jours in jours_absences_saisis.values())
                            }
                            or None,
                        )
                    )
            except Exception:
                logger.exception(
                    "Synchronisation absences depuis le planning échouée (%s %s/%s)",
                    employee_id,
                    payload.month,
                    payload.year,
                )
                avert_requalification.append(
                    {
                        "code": "sync_absences_echouee",
                        "detail": (
                            "Planning enregistré, mais la création automatique "
                            "des demandes de congé a échoué : saisissez-les "
                            "dans Gestion des congés."
                        ),
                    }
                )

        log_app_debug(logger, f"{'=' * 70}\n")
        return {
            "status": "success",
            "message": "Planning prévisionnel enregistré.",
            # Requalifications de jours d'absence validée : l'édition
            # délibérée reste permise, mais jamais silencieuse.
            "warnings": avert_requalification,
        }

    except ScheduleAppError:
        raise
    except Exception as e:
        logger.warning('\n❌ ERREUR dans update_planned_calendar:')
        log_app_debug(logger, f'   Type: {type(e).__name__}')
        log_app_debug(logger, f'   Message: {str(e)}')
        logger.exception("Exception")
        log_app_debug(logger, f"{'=' * 70}\n")
        raise ScheduleAppError("error", str(e), status_code=500) from e


def update_actual_hours(employee_id: str, payload: Any) -> Dict[str, str]:
    """
    Met à jour (ou crée) les heures réelles dans employee_schedules.
    payload : objet avec .year, .month, .calendrier_reel.
    """
    try:
        log_app_debug(logger, f"\n{'=' * 70}")
        log_app_debug(logger, '🟢 POST /actual-hours - DEBUT')
        log_app_debug(logger, f"{'=' * 70}")
        log_app_debug(logger, f'Employee ID: {employee_id}')
        log_app_debug(logger, f'Year: {payload.year}, Month: {payload.month}')
        log_app_debug(logger, f"Nombre d'entrées calendrier réel: {len(payload.calendrier_reel)}")

        company_id, employee_statut = get_employee_company_and_statut(employee_id)
        log_app_debug(logger, f'Company ID récupéré: {company_id}')
        log_app_debug(logger, f'Statut employé: {employee_statut}')

        # `debut` / `fin` : absents du corps, le serveur garde les siens ;
        # envoyés (même vides), c'est une saisie ou un effacement à l'écran
        # (primes liées à la prise de poste, 17/11 ; arrivée saisie à la main, 27/11).
        calendrier_reel_raw = [
            {
                k: v
                for k, v in entry.model_dump().items()
                if k not in ("arrondi", "retard")
                and (k not in ("debut", "fin") or v or k in entry.model_fields_set)
                # Retard : seulement s'il est marqué ou retiré à l'écran.
                or (k == "retard" and v is not None)
            }
            for entry in payload.calendrier_reel
        ]
        reel_stocke = (
            schedule_repository.get_actual_hours(employee_id, payload.year, payload.month)
            or {}
        ).get("calendrier_reel") or []
        calendrier_reel_raw = garder_les_arrondis(
            garder_les_horaires(calendrier_reel_raw, reel_stocke), reel_stocke
        )
        calendrier_reel_normalized = normalize_actual_hours_for_employee(
            calendrier_reel_raw, employee_statut
        )
        # Aucun réel sur un jour d'absence, quel que soit le chemin d'écriture
        # (un réel > 0 y compte les heures comme travaillées et efface
        # l'absence du bulletin). Le prévu stocké est passé pour préserver le
        # réel des demi-journées de CP (quotite_absence < 1).
        prevu_stocke = (
            schedule_repository.get_planned_calendar(
                employee_id, payload.year, payload.month
            )
            or {}
        ).get("calendrier_prevu") or []
        calendrier_reel_normalized = (
            domain_rules.normalize_actual_hours_on_absence_days(
                calendrier_reel_normalized,
                calendrier_prevu=prevu_stocke,
            )
        )
        if domain_rules.is_forfait_jour(employee_statut):
            log_app_debug(logger, f'✅ Normalisation forfait jour appliquée aux heures réelles: {len(calendrier_reel_normalized)} entrées normalisées')

        json_content = {
            "periode": {"mois": payload.month, "annee": payload.year},
            "calendrier_reel": calendrier_reel_normalized,
        }
        log_app_debug(logger, '\n📦 JSON Content créé:')
        log_app_debug(logger, f"   - periode: {json_content['periode']}")
        log_app_debug(logger, f"   - calendrier_reel: {len(json_content['calendrier_reel'])} entrées")

        log_app_debug(logger, "\n🔄 Tentative d'upsert avec on_conflict='employee_id,year,month'")
        log_app_debug(logger, '   Données upsert: employee_id, company_id, year, month, actual_hours')
        log_app_debug(logger, f'   Taille du calendrier réel: {len(calendrier_reel_normalized)} entrées')

        schedule_repository.upsert_schedule(
            employee_id,
            company_id,
            payload.year,
            payload.month,
            actual_hours=json_content,
        )

        log_app_debug(logger, '\n✅ Upsert réussi!')
        log_app_debug(logger, f"{'=' * 70}\n")
        return {"status": "success", "message": "Heures réelles enregistrées."}

    except ScheduleAppError:
        raise
    except Exception as e:
        logger.warning('\n❌ ERREUR dans update_actual_hours:')
        log_app_debug(logger, f'   Type: {type(e).__name__}')
        log_app_debug(logger, f'   Message: {str(e)}')
        logger.exception("Exception")
        log_app_debug(logger, f"{'=' * 70}\n")
        raise ScheduleAppError("error", str(e), status_code=500) from e


def effacer_heures_des_jours(
    employee_id: str,
    year: int,
    month: int,
    jours: List[int],
    *,
    auteur: str | None = None,
) -> Dict[str, Any]:
    """Efface les heures saisies sur des jours d'arrêt ou d'absence non travaillée.

    Chaque jour du réel repasse au type du prévu, à 0 h : c'est la correction
    que propose le refus de génération `heures_sur_jour_d_arret`. Sont acceptés
    exactement les jours que ce refus peut signaler (`jours_sans_heures`, même
    source : le prévu et les arrêts validés), week-ends d'arrêt compris. Tout
    autre jour (travaillé, demi-journée de congé, samedi hors arrêt) est
    refusé, et rien n'est écrit. Journalisé avec les heures d'avant.
    """
    from datetime import date as _date

    from app.modules.schedules.domain.conflits_arret import (
        derniere_entree_par_jour,
        jours_sans_heures,
        libelle_des_dates,
    )

    demandes = sorted(set(int(j) for j in jours))
    dernier = cal_mod.monthrange(year, month)[1]
    hors_mois = [j for j in demandes if not 1 <= j <= dernier]
    if hors_mois:
        raise ScheduleAppError(
            "validation",
            f"{accord(len(hors_mois), 'Jour')} {', '.join(map(str, hors_mois))} hors du mois {month:02d}/{year}. "
            "Rien n'a été modifié.",
            status_code=422,
        )

    company_id, _ = get_employee_company_and_statut(employee_id)
    # Même sélection que la garde : la dernière entrée d'un jour en double fait foi.
    prevu_par_jour = {
        cle[2]: entree
        for cle, entree in derniere_entree_par_jour(
            [
                {**e, "annee": year, "mois": month}
                for e in extract_calendrier_prevu_from_planned_calendar(
                    schedule_repository.get_planned_calendar(employee_id, year, month)
                )
                if isinstance(e, dict)
            ]
        ).items()
    }
    try:
        arrets = arrets_valides_reader.par_salarie(
            [employee_id], _date(year, month, 1), _date(year, month, dernier)
        ).get(str(employee_id), [])
    except Exception as exc:  # noqa: BLE001 — dit à l'écran, rien n'est écrit
        logger.warning("[calendrier] Arrêts validés illisibles pour %s : %s", employee_id, exc)
        raise ScheduleAppError(
            "indisponible",
            "Les arrêts n'ont pas pu être lus : impossible de savoir quels jours "
            "effacer. Réessayez dans un instant. Rien n'a été modifié.",
            status_code=503,
        ) from exc
    effacables = {cle[2] for cle in jours_sans_heures(list(prevu_par_jour.values()), arrets)}
    refuses = [j for j in demandes if j not in effacables]
    if refuses:
        quels = libelle_des_dates((year, month, j) for j in refuses)
        constat = (
            "n'est ni un jour d'arrêt ni une absence au planning : ses heures"
            if len(refuses) == 1
            else "ne sont ni des jours d'arrêt ni des absences au planning : leurs heures"
        )
        raise ScheduleAppError(
            "validation",
            f"{quels[:1].upper()}{quels[1:]} {constat} ne sont pas effacées. "
            "Rien n'a été modifié.",
            status_code=422,
        )

    actual_hours = dict(schedule_repository.get_actual_hours(employee_id, year, month) or {})
    avant: List[Dict[str, Any]] = []
    calendrier_reel: List[Dict[str, Any]] = []
    for entree in extract_calendrier_reel_from_actual_hours(actual_hours):
        jour = domain_rules.coerce_jour(entree.get("jour")) if isinstance(entree, dict) else None
        if jour in demandes:
            avant.append(
                {
                    "jour": jour,
                    "type_avant": entree.get("type"),
                    "heures_avant": entree.get("heures_faites"),
                }
            )
            entree = {**entree, "type": prevu_par_jour[jour].get("type"), "heures_faites": 0}
        calendrier_reel.append(entree)

    schedule_repository.upsert_schedule(
        employee_id,
        company_id,
        year,
        month,
        actual_hours={
            **actual_hours,
            "periode": {"annee": year, "mois": month},
            "calendrier_reel": calendrier_reel,
        },
    )
    logger.info(
        "[calendrier] Heures effacées sur jours d'arrêt : employé %s, %02d/%d, par %s — %s",
        employee_id,
        month,
        year,
        auteur or "inconnu",
        avant,
    )
    return {
        "status": "success",
        "year": year,
        "month": month,
        "jours": demandes,
        "message": (
            f"Heures effacées {libelle_des_dates((year, month, j) for j in demandes)}."
        ),
    }


def _dates_to_process(year: int, month: int) -> List[Dict[str, int]]:
    """Retourne [M-1, M, M+1] en (year, month)."""
    dates_to_process = []
    for i in [-1, 0, 1]:
        d = date(year, month, 15)
        target_month, target_year = (d.month + i, d.year)
        if target_month == 0:
            target_month, target_year = (12, target_year - 1)
        elif target_month == 13:
            target_month, target_year = (1, target_year + 1)
        dates_to_process.append({"year": target_year, "month": target_month})
    return dates_to_process


def _build_planned_actual_from_rows(
    rows: List[Dict[str, Any]], dates_to_process: List[Dict[str, int]]
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Construit planned_data_all_months et actual_data_all_months avec annee, mois sur chaque entrée."""
    db_data_map = {(row["year"], row["month"]): row for row in rows}
    planned_data_all_months = []
    actual_data_all_months = []
    for date_info in dates_to_process:
        y, m = date_info["year"], date_info["month"]
        db_row = db_data_map.get((y, m))
        if db_row:
            planned_list = extract_calendrier_prevu_from_planned_calendar(
                db_row.get("planned_calendar")
            )
            actual_list = extract_calendrier_reel_from_actual_hours(
                db_row.get("actual_hours")
            )
            for entry in planned_list:
                entry = dict(entry)
                entry.update({"annee": y, "mois": m})
                planned_data_all_months.append(entry)
            for entry in actual_list:
                entry = dict(entry)
                entry.update({"annee": y, "mois": m})
                actual_data_all_months.append(entry)
    return planned_data_all_months, actual_data_all_months


def calculate_payroll_events(employee_id: str, year: int, month: int) -> Dict[str, Any]:
    """
    Calcule les événements de paie pour un employé sur un mois (M-1, M, M+1).
    Utilise payroll_analyzer ou forfait jour selon le statut.
    """
    try:
        log_app_debug(logger, f"\n--- Début du calcul de paie pour l'employé {employee_id} ({month}/{year}) ---")

        employee_data = employee_company_reader.get_employee_for_payroll_events(
            employee_id
        )
        employee_name = employee_data["employee_folder_name"]
        duree_hebdo = employee_data.get("duree_hebdomadaire")
        employee_statut = employee_data.get("statut")
        company_id = employee_data.get("company_id")
        if not duree_hebdo:
            raise ScheduleAppError(
                "validation",
                "La durée hebdomadaire du contrat n'est pas définie.",
                status_code=400,
            )

        is_employee_forfait_jour = domain_rules.is_forfait_jour(employee_statut)
        if is_employee_forfait_jour:
            logger.info(f'✅ Employé en forfait jour détecté (statut: {employee_statut})')

        date_debut_periode = None
        date_fin_periode = None
        if is_employee_forfait_jour and company_id:
            try:
                parametres_paie = employee_company_reader.get_company_parametres_paie(
                    company_id
                )
                if parametres_paie is not None:
                    date_debut_periode, date_fin_periode = (
                        forfait_jour_provider.definir_periode_de_paie(
                            parametres_paie, employee_statut, year, month
                        )
                    )
                    if date_debut_periode and date_fin_periode:
                        logger.info(f"✅ Période de paie calculée pour forfait jour : du {date_debut_periode.strftime('%d/%m/%Y')} au {date_fin_periode.strftime('%d/%m/%Y')}")
            except Exception as e:
                logger.warning(f'⚠️ Impossible de calculer la période de paie pour le forfait jour: {e}. Utilisation du filtrage par mois.')
                logger.exception("Exception")

        dates_to_process = _dates_to_process(year, month)
        year_months = [(d["year"], d["month"]) for d in dates_to_process]
        rows = schedule_repository.get_schedules_for_months(employee_id, year_months)

        log_app_debug(logger, '\n' + '=' * 20 + ' ESPION 1 : DONNÉES BRUTES DE SUPABASE ' + '=' * 20)
        try:
            log_app_debug(logger, json.dumps(rows, indent=2))
        except TypeError:
            log_app_debug(logger, rows)
        log_app_debug(logger, '=' * 67 + '\n')
        log_app_debug(logger, f'-> Données de {len(rows)} mois récupérées depuis Supabase.')

        planned_data_all_months, actual_data_all_months = (
            _build_planned_actual_from_rows(rows, dates_to_process)
        )
        actual_data_all_months = appliquer_repli_sans_pointage_par_mois(
            planned_data_all_months,
            actual_data_all_months,
            year_months,
            is_forfait_jour=is_employee_forfait_jour,
        )

        log_app_debug(logger, '\n' + '=' * 20 + " ESPION 2 : DONNÉES PRÊTES POUR L'ANALYSEUR " + '=' * 20)
        log_app_debug(logger, "Contenu de la variable 'planned_data_all_months' :")
        log_app_debug(logger, json.dumps(planned_data_all_months, indent=2))
        log_app_debug(logger, '=' * 75 + '\n')

        if is_employee_forfait_jour:
            payroll_events_list = forfait_jour_provider.analyser_jours_forfait_du_mois(
                planned_data_all_months=planned_data_all_months,
                actual_data_all_months=actual_data_all_months,
                annee=year,
                mois=month,
                employee_name=employee_name,
                date_debut_periode=date_debut_periode,
                date_fin_periode=date_fin_periode,
            )
            if date_debut_periode and date_fin_periode:
                logger.info('✅ Analyseur forfait jour utilisé avec période de paie')
            else:
                logger.info('✅ Analyseur forfait jour utilisé (filtrage par mois)')
        else:
            weekly_map = None
            if company_id:
                try:
                    from app.modules.modulation.application.reference_resolution import (
                        resolve_effective_weekly_hours_map,
                    )

                    weekly_map = resolve_effective_weekly_hours_map(
                        str(company_id), year, float(duree_hebdo)
                    )
                except Exception as e:
                    logger.warning(
                        "Référence horaire effective non appliquée: %s", e
                    )

            payroll_events_list = payroll_analyzer_provider.analyser_horaires(
                planned_data_all_months=planned_data_all_months,
                actual_data_all_months=actual_data_all_months,
                duree_hebdo_contrat=duree_hebdo,
                annee=year,
                mois=month,
                employee_name=employee_name,
                modulation_weekly_hours=weekly_map,
            )
            logger.info('✅ Analyseur normal (heures) utilisé')
            if company_id and weekly_map:
                try:
                    from app.modules.modulation.application.payroll_hook import (
                        sync_employee_modulation_counter,
                    )

                    sync_employee_modulation_counter(
                        company_id, employee_id, year
                    )
                except Exception as e:
                    logger.warning(
                        "Sync compteur modulation ignorée: %s", e
                    )
        logger.info(f'-> Analyse terminée : {len(payroll_events_list)} événements de paie générés.')

        # Lot 4 : l'injection des HS approuvées dans payroll_events est
        # SUPPRIMÉE — l'approbation écrit désormais l'excédent dans le
        # calendrier réel (_appliquer_decision_hs), que l'analyseur vient de
        # qualifier ci-dessus. Garder les deux canaux payait les HS deux fois.

        result_json = {
            "periode": {"annee": year, "mois": month},
            "calendrier_analyse": payroll_events_list,
        }
        schedule_repository.update_payroll_events(employee_id, year, month, result_json)
        logger.info('-> Résultat sauvegardé avec succès.')

        return {
            "status": "success",
            "message": f"{len(payroll_events_list)} événements de paie calculés.",
        }

    except ScheduleAppError:
        raise
    except ScheduleNotFoundError as e:
        raise ScheduleAppError("not_found", str(e), status_code=404) from e
    except Exception as e:
        logger.exception("Exception")
        raise ScheduleAppError("error", str(e), status_code=500) from e


def apply_schedule_model(request: Any, current_user: Any) -> Dict[str, Any]:
    """
    Applique un modèle de planning à plusieurs employés pour un mois donné.
    request : objet avec .employee_ids, .year, .month, .week_configs.
    current_user : objet avec .active_company_id, .has_rh_access_in_company(company_id).
    """
    company_id = current_user.active_company_id
    if not company_id:
        raise ScheduleAppError(
            "validation", "Aucune entreprise active", status_code=400
        )
    if not current_user.has_rh_access_in_company(company_id):
        raise ScheduleAppError("forbidden", "Accès réservé aux RH", status_code=403)
    if not request.employee_ids:
        raise ScheduleAppError(
            "validation", "Aucun employé sélectionné", status_code=400
        )
    if request.month < 1 or request.month > 12:
        raise ScheduleAppError("validation", "Mois invalide", status_code=400)
    if request.year < 2020 or request.year > 2100:
        raise ScheduleAppError("validation", "Année invalide", status_code=400)

    try:
        avertissements: List[Dict[str, Any]] = []
        num_days_in_month = cal_mod.monthrange(request.year, request.month)[1]
        first_day_of_month = date(request.year, request.month, 1)
        day_keys = [
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        ]

        for employee_id in request.employee_ids:
            try:
                company_id_emp, employee_statut = (
                    employee_company_reader.get_company_and_statut(employee_id)
                )
            except ScheduleNotFoundError:
                raise ScheduleAppError(
                    "not_found",
                    f"Employé {employee_id} non trouvé ou sans entreprise associée",
                    status_code=404,
                )
            is_employee_forfait_jour = domain_rules.is_forfait_jour(employee_statut)

            calendrier_prevu = []
            for day in range(1, num_days_in_month + 1):
                current_date = date(request.year, request.month, day)
                day_of_week = current_date.weekday()
                week_of_month = ((day + first_day_of_month.weekday() - 1) // 7) + 1
                week_number = min(week_of_month, 5)

                week_config = request.week_configs.get(week_number)
                if not week_config:
                    raise ScheduleAppError(
                        "validation",
                        f"Configuration manquante pour la semaine {week_number}",
                        status_code=400,
                    )

                day_key = day_keys[day_of_week]
                day_config = getattr(week_config, day_key)
                is_work_day = day_config.type in ["work", "travail"]
                if is_employee_forfait_jour:
                    heures_prevues = 1 if is_work_day else 0
                else:
                    heures_prevues = day_config.hours if is_work_day else 0

                calendar_entry = {
                    "jour": day,
                    "type": day_config.type,
                    "heures_prevues": heures_prevues,
                }
                calendrier_prevu.append(calendar_entry)

            # Le modèle régénère le mois entier : sans fusion préservante, il
            # écraserait les jours d'absence validés et leurs métadonnées
            # (nature d'arrêt, subrogation) — le bulletin perdrait maintien et
            # IJSS. Même refus 503 que update_planned_calendar si la lecture
            # échoue : écrire à l'aveugle serait précisément le danger.
            try:
                existant = queries.get_planned_calendar(
                    employee_id, request.year, request.month
                ).get("calendrier_prevu", [])
            except Exception as lecture_exc:
                logger.warning(
                    "Calendrier existant illisible (%s) — modèle non appliqué.",
                    lecture_exc,
                )
                raise ScheduleAppError(
                    "unavailable",
                    "Planning existant illisible : application du modèle "
                    "refusée pour ne pas écraser d'éventuelles absences "
                    "validées. Réessayez.",
                    status_code=503,
                ) from lecture_exc
            avert_employe: List[Dict[str, Any]] = []
            calendrier_prevu = domain_rules.merge_planned_entries(
                existant,
                calendrier_prevu,
                preserve_absence_days=True,
                warnings=avert_employe,
            )
            for a in avert_employe:
                avertissements.append({"employee_id": employee_id, **a})

            planned_calendar_json = {"calendrier_prevu": calendrier_prevu}

            if schedule_repository.exists_schedule(
                employee_id, request.year, request.month
            ):
                schedule_repository.update_planned_calendar_only(
                    employee_id,
                    request.year,
                    request.month,
                    planned_calendar_json,
                )
            else:
                schedule_repository.insert_schedule(
                    employee_id,
                    company_id_emp,
                    request.year,
                    request.month,
                    planned_calendar_json,
                )

        return {
            "status": "success",
            "message": f"Le modèle a été appliqué à {pluriel(len(request.employee_ids), 'employé')}",
            "details": {
                "year": request.year,
                "month": request.month,
                "employee_count": len(request.employee_ids),
            },
            "warnings": avertissements,
        }

    except ScheduleAppError:
        raise
    except Exception as e:
        logger.exception("Exception")
        raise ScheduleAppError(
            "error",
            f"Erreur lors de l'application du modèle: {str(e)}",
            status_code=500,
        ) from e
