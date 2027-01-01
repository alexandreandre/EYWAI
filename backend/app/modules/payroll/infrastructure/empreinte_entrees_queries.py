"""Lectures groupées pour l'empreinte d'entrée d'un bulletin.

Une passe par salarié : fiche, société, calendriers de la fenêtre, absences
validées, saisies des mois demandés, notes de frais de la plage, et les
compléments de l'empreinte complémentaire (trois lectures jointes). Pas une
requête par bulletin.
"""

from __future__ import annotations

import calendar
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.core.database import supabase
from app.modules.payroll.domain.empreinte_entrees import mois_de_la_fenetre, saisie_pour_empreinte

logger = logging.getLogger(__name__)

#: `employment_status` : la sortie d'un salarié parti au départ clôturé se lit
#: sur le départ de son contrat (`resolve_date_sortie`), comme au calcul ; sans
#: lui, la relecture le croyait actif, sans sortie, et un bulletin généré après
#: la clôture passait aussitôt « La fiche du salarié a changé » (tournage H.5,
#: 20/10/2026). Le statut n'est pas haché : seule la date de sortie en dépend.
FICHE_COLONNES = (
    "id, company_id, salaire_de_base, classification_conventionnelle, "
    "duree_hebdomadaire, is_temps_partiel, statut, is_forfait_jour, hire_date, "
    "seniority_reference_date, prior_service_months, contract_end_date, "
    "contract_type, elements_variables, avantages_en_nature, specificites_paie, "
    "job_title, date_conclusion_contrat, date_debut_execution, current_exit_id, "
    "employment_status"
)

SAISIE_COLONNES = (
    "year, month, name, amount, catalog_prime_id, is_socially_taxed, is_taxable, "
    "payroll_quantity, sur_le_net, export_code, quantity_kind, situation_repas, "
    "description, participation_campaign_id, participation_bulletin_id, correction_ligne"
)

SOCIETE_COLONNES = (
    "id, idcc, effectif, taux_at_mp, taux_vm, taux_fnal, "
    "paie_jour_de_fin, paie_occurrence, settings, adresse_code_postal, adresse_ville"
)


@dataclass(frozen=True)
class Complements:
    """Ce que le moteur lit hors de l'empreinte d'entrée, pour tous les mois du salarié.

    Le tri par mois (formules de la fiche, départ du mois, salaire jusqu'à la
    fin du mois…) se fait ensuite, sans I/O (`complements_du_mois`).
    """

    mutuelles: list[dict[str, Any]] = field(default_factory=list)
    sorties: list[dict[str, Any]] = field(default_factory=list)
    ajustements_conges: list[dict[str, Any]] = field(default_factory=list)
    #: Jours de fractionnement validés : ils entrent dans le solde de congés.
    fractionnement: list[dict[str, Any]] = field(default_factory=list)
    reglages_conges: dict[str, Any] | None = None
    conges_anciennete: dict[str, Any] | None = None
    historique_salaire: list[dict[str, Any]] = field(default_factory=list)
    maintien: dict[str, Any] | None = None
    jei: dict[str, Any] | None = None
    #: Réglage d'activité partielle de la société (taux, plancher, plafond,
    #: dates) : `lignes_du_calendrier` en tire la retenue et l'indemnité.
    activite_partielle: dict[str, Any] | None = None
    #: Réglages du compteur d'heures de la société, et la règle propre du salarié.
    reglages_compteur: dict[str, Any] | None = None
    regle_heures_sup: str | None = None


@dataclass(frozen=True)
class LecturesEmpreinte:
    employee: dict[str, Any]
    company: dict[str, Any]
    calendriers: dict[tuple[int, int], dict[str, Any]]
    absences: list[dict[str, Any]]
    saisies_par_mois: dict[tuple[int, int], list[dict[str, Any]]]
    notes_de_frais: list[dict[str, Any]]
    surcharges_fenetre: dict[tuple[int, int], date] = field(default_factory=dict)
    #: None : illisibles (les parties complémentaires ne se comparent pas).
    complements: Complements | None = None
    #: Mouvements du compteur de modulation ; None : pas lus (aucun bulletin au
    #: compteur) ou illisibles, le compteur ne se compare pas.
    mouvements_compteur: list[dict[str, Any]] | None = None


def _ids_mutuelle_de_la_fiche(employee: Mapping[str, Any]) -> list[str]:
    """Les formules de la fiche, mois surchargés compris (`overrides_mensuels`)."""
    specificites = employee.get("specificites_paie")
    if isinstance(specificites, str):
        try:
            specificites = json.loads(specificites)
        except ValueError:
            return []
    if not isinstance(specificites, Mapping):
        return []
    blocs = [specificites.get("mutuelle")]
    surcharges = specificites.get("overrides_mensuels")
    if isinstance(surcharges, Mapping):
        blocs += [s.get("mutuelle") for s in surcharges.values() if isinstance(s, Mapping)]
    ids: set[str] = set()
    for bloc in blocs:
        if isinstance(bloc, Mapping):
            ids.update(str(i) for i in (bloc.get("mutuelle_type_ids") or []) if i)
    return sorted(ids)


def _une_ligne(valeur: Any) -> dict[str, Any] | None:
    """Une ligne (objet, ou première d'une liste) ; None si rien."""
    if isinstance(valeur, Mapping):
        return dict(valeur)
    if isinstance(valeur, list) and valeur and isinstance(valeur[0], Mapping):
        return dict(valeur[0])
    return None


def _lignes(valeur: Any) -> list[dict[str, Any]]:
    return [dict(l) for l in (valeur or []) if isinstance(l, Mapping)] if isinstance(valeur, list) else []


#: Départs, ajustements de congés et salaire daté, joints au salarié (une lecture).
#: Deux clés relient salarié et départs (`employee_exits.employee_id` et
#: `employees.current_exit_id`) : on nomme celle des départs DU salarié.
_SALARIE_JOINT = (
    "id, hs_routing_override, "
    "employee_exits!employee_exits_employee_id_fkey"
    "(exit_type, status, last_working_day, calculated_indemnities), "
    "employee_leave_adjustments(*), "
    "employee_cp_fractionnement_grants(grant_year, days_granted, status), "
    "salary_history(effective_date, ancien_salaire, nouveau_salaire, company_id)"
)
#: Réglages de congés, de maintien de salaire et JEI, joints à la société.
_SOCIETE_JOINTE = (
    "id, company_leave_settings(*), company_cp_seniority_settings(*), "
    "company_maintenance_settings(*), company_jei_settings(*), "
    "company_activite_partielle(*), company_modulation_settings(*)"
)


def lire_complements(
    employee: Mapping[str, Any], company: Mapping[str, Any] | None
) -> Complements:
    """Mutuelles de la fiche, départs, congés, salaire daté, réglages société.

    Trois lectures (jointures par clé étrangère). Les mêmes à la génération et
    à la liste : c'est ce qui garantit qu'un bulletin relu sans changement
    reste à jour.
    """
    employee_id = str(employee.get("id") or "")
    company_id = str((company or {}).get("id") or employee.get("company_id") or "")
    ids = _ids_mutuelle_de_la_fiche(employee)
    mutuelles: list[dict[str, Any]] = []
    if ids:
        resp = supabase.table("company_mutuelle_types").select("*").in_("id", ids).execute()
        mutuelles = _lignes(resp.data if resp else None)
    resp = supabase.table("employees").select(_SALARIE_JOINT).eq("id", employee_id).limit(1).execute()
    salarie = _une_ligne(resp.data if resp else None) or {}
    societe: dict[str, Any] = {}
    if company_id:
        resp = supabase.table("companies").select(_SOCIETE_JOINTE).eq("id", company_id).limit(1).execute()
        societe = _une_ligne(resp.data if resp else None) or {}
    return Complements(
        mutuelles=mutuelles,
        sorties=_lignes(salarie.get("employee_exits")),
        ajustements_conges=_lignes(salarie.get("employee_leave_adjustments")),
        fractionnement=[
            {"grant_year": g.get("grant_year"), "days_granted": g.get("days_granted")}
            for g in _lignes(salarie.get("employee_cp_fractionnement_grants"))
            if g.get("status") == "validated" and g.get("days_granted")
        ],
        reglages_conges=_une_ligne(societe.get("company_leave_settings")),
        conges_anciennete=_une_ligne(societe.get("company_cp_seniority_settings")),
        # Le moteur lit le salaire daté du salarié DANS sa société.
        historique_salaire=[
            h
            for h in _lignes(salarie.get("salary_history"))
            if company_id and str(h.get("company_id") or "") == company_id
        ],
        maintien=_une_ligne(societe.get("company_maintenance_settings")),
        jei=_une_ligne(societe.get("company_jei_settings")),
        activite_partielle=_une_ligne(societe.get("company_activite_partielle")),
        reglages_compteur=_une_ligne(societe.get("company_modulation_settings")),
        regle_heures_sup=salarie.get("hs_routing_override"),
    )


def _mois_a_lire(periodes: list[tuple[int, int]]) -> list[tuple[int, int]]:
    vus: set[tuple[int, int]] = set()
    for year, month in periodes:
        vus.update(mois_de_la_fenetre(year, month))
    return sorted(vus)


def _plage_dates(mois: list[tuple[int, int]]) -> tuple[str, str] | None:
    if not mois:
        return None
    premier, dernier = mois[0], mois[-1]
    debut = date(premier[0], premier[1], 1)
    fin = date(dernier[0], dernier[1], calendar.monthrange(dernier[0], dernier[1])[1])
    return debut.isoformat(), fin.isoformat()


def _lire_surcharges_fenetre(
    company_id: str, periodes: list[tuple[int, int]]
) -> dict[tuple[int, int], date]:
    """Surcharges `company_variable_periods` des mois demandés et du mois d'avant."""
    from app.modules.payroll.application.periode_variables_service import _mois_precedent
    from postgrest.exceptions import APIError

    mois: set[tuple[int, int]] = set(periodes)
    for year, month in periodes:
        mois.add(_mois_precedent(year, month))
    annees = sorted({y for y, _ in mois})
    try:
        resp = (
            supabase.table("company_variable_periods")
            .select("year, month, end_date")
            .eq("company_id", str(company_id))
            .in_("year", annees)
            .execute()
        )
    except APIError as exc:
        if str(getattr(exc, "code", "") or "") == "PGRST205":
            return {}
        raise
    except Exception:  # noqa: BLE001 — table illisible : la règle société s'applique
        return {}
    retenues: dict[tuple[int, int], date] = {}
    for row in (resp.data if resp else None) or []:
        try:
            cle = (int(row["year"]), int(row["month"]))
        except (KeyError, TypeError, ValueError):
            continue
        if cle not in mois or not row.get("end_date"):
            continue
        try:
            retenues[cle] = date.fromisoformat(str(row["end_date"])[:10])
        except ValueError:
            continue
    return retenues


_EMPREINTES_DES_BULLETINS = (
    "id, year, month, status, contract_period_id, "
    "empreinte_entrees:payslip_data->parametres->>empreinte_entrees, "
    "empreinte_cumuls_precedents:payslip_data->parametres->>empreinte_cumuls_precedents, "
    "empreinte_complementaire:payslip_data->parametres->empreinte_complementaire, "
    "compteur_solde_avant:payslip_data->modulation_account->compteur_reporte->solde_avant, "
    "compteur_solde_apres:payslip_data->modulation_account->compteur_reporte->solde_apres, "
    "compteur_solde_verifie:payslip_data->parametres->compteur_solde_verifie, "
    "compteur_du_bulletin:payslip_data->modulation_account->compteur_reporte"
)


def lire_mouvements_du_compteur(employee_id: str) -> list[dict[str, Any]]:
    """Les mouvements actifs du compteur du salarié, comme le bulletin les lit."""
    from app.modules.modulation.infrastructure import repository as modulation

    return modulation.list_movements_for_employee(str(employee_id))


def lire_empreintes_des_bulletins(employee_id: str) -> list[dict[str, Any]]:
    """Mois, statut, origine et empreintes de chaque bulletin du salarié — pas le bulletin.

    Sans la colonne `origine` (migration de reprise pas encore appliquée), tous
    les bulletins valent calculés, comme dans la liste.
    """
    from postgrest.exceptions import APIError

    for colonnes in (f"{_EMPREINTES_DES_BULLETINS}, origine", _EMPREINTES_DES_BULLETINS):
        try:
            resp = (
                supabase.table("payslips")
                .select(colonnes)
                .eq("employee_id", employee_id)
                .execute()
            )
        except APIError:
            if "origine" not in colonnes:
                raise
            continue
        return list((resp.data if resp else None) or [])
    return []


def lire_bulletin_enregistre(employee_id: str, year: int, month: int) -> dict[str, Any] | None:
    """Le bulletin enregistré du mois (id, statut, données), ou None.

    Celui du contrat de la fiche [D3].
    """
    resp = (
        supabase.table("payslips")
        .select("id, status, payslip_data")
        .match({"employee_id": str(employee_id), "year": int(year), "month": int(month)})
        .is_("contract_period_id", "null")
        .limit(1)
        .execute()
    )
    lignes = (resp.data if resp else None) or []
    return lignes[0] if lignes else None


def poser_empreintes_verifiees(
    payslip_id: str,
    parametres: Mapping[str, Any],
    empreinte_lue: str | None,
    *,
    statut: str = "valide",
) -> str | None:
    """Pose de nouvelles empreintes sur un bulletin vérifié au bac à sable, rien d'autre.

    Relu juste avant d'écrire : un bulletin recalculé entre-temps (empreinte
    d'entrée différente de celle lue) ou qui n'a plus le statut de la
    vérification (`statut` : validé, ou brouillon depuis le lot 43) n'est pas
    touché. L'écriture exige aussi la date de mise à jour relue : un bulletin
    recalculé entre la relecture et l'écriture n'est pas écrasé. Rend la date de
    mise à jour posée par la base (`updated_at`), ou None si rien n'est écrit.
    """
    resp = (
        supabase.table("payslips")
        .select("status, payslip_data, updated_at")
        .eq("id", payslip_id)
        .limit(1)
        .execute()
    )
    lignes = (resp.data if resp else None) or []
    if not lignes or lignes[0].get("status") != statut:
        return None
    donnees = lignes[0].get("payslip_data")
    if not isinstance(donnees, Mapping):
        return None
    actuels = donnees.get("parametres") if isinstance(donnees.get("parametres"), Mapping) else {}
    if actuels.get("empreinte_entrees") != empreinte_lue:
        return None
    nouvelles = {**donnees, "parametres": {**actuels, **parametres}}
    ecriture = (
        supabase.table("payslips")
        .update({"payslip_data": nouvelles})
        .eq("id", payslip_id)
        .eq("status", statut)
    )
    if lignes[0].get("updated_at"):
        ecriture = ecriture.eq("updated_at", lignes[0]["updated_at"])
    ecrit = ecriture.execute()
    rendues = (ecrit.data if ecrit else None) or []
    return str(rendues[0].get("updated_at")) if rendues and rendues[0].get("updated_at") else None


def lire_lectures_salarie(
    employee_id: str, periodes: list[tuple[int, int]]
) -> LecturesEmpreinte | None:
    """Tout ce qu'il faut pour l'empreinte des bulletins `periodes` de ce salarié."""
    if not employee_id or not periodes:
        return None
    fiche = (
        supabase.table("employees")
        .select(FICHE_COLONNES)
        .eq("id", employee_id)
        .maybe_single()
        .execute()
    )
    employee = (fiche.data if fiche else None) or None
    if not employee:
        return None
    from app.modules.payroll.documents.payslip_generator import resolve_date_sortie

    employee = {**employee, "exit_last_working_day": resolve_date_sortie(employee)}
    company_id = employee.get("company_id")
    company: dict[str, Any] = {}
    if company_id:
        societe = (
            supabase.table("companies")
            .select(SOCIETE_COLONNES)
            .eq("id", company_id)
            .maybe_single()
            .execute()
        )
        company = (societe.data if societe else None) or {}

    fenetre = _mois_a_lire(periodes)
    annees = sorted({y for y, _ in fenetre})
    mois = sorted({m for _, m in fenetre})
    plannings = (
        supabase.table("employee_schedules")
        # `cumuls` : ceux du mois d'avant, pour l'empreinte des cumuls précédents.
        .select("year, month, planned_calendar, actual_hours, cumuls")
        .eq("employee_id", employee_id)
        .in_("year", annees)
        .in_("month", mois)
        .execute()
    )
    calendriers: dict[tuple[int, int], dict[str, Any]] = {}
    for row in (plannings.data if plannings else None) or []:
        try:
            calendriers[(int(row["year"]), int(row["month"]))] = row
        except (KeyError, TypeError, ValueError):
            continue

    absences_res = (
        supabase.table("absence_requests")
        .select("type, selected_days")
        .eq("employee_id", employee_id)
        .eq("status", "validated")
        .execute()
    )
    absences = list((absences_res.data if absences_res else None) or [])

    periodes_demandees = set(periodes)
    annees_saisies = sorted({y for y, _ in periodes_demandees})
    mois_saisies = sorted({m for _, m in periodes_demandees})
    saisies_res = (
        supabase.table("monthly_inputs")
        .select(SAISIE_COLONNES)
        .eq("employee_id", employee_id)
        .in_("year", annees_saisies)
        .in_("month", mois_saisies)
        .execute()
    )
    saisies_par_mois: dict[tuple[int, int], list[dict[str, Any]]] = {}
    for row in (saisies_res.data if saisies_res else None) or []:
        try:
            cle = (int(row["year"]), int(row["month"]))
        except (KeyError, TypeError, ValueError):
            continue
        # `.in_(year).in_(month)` peut ramener un mois d'une autre année.
        if cle not in periodes_demandees:
            continue
        saisies_par_mois.setdefault(cle, []).append(saisie_pour_empreinte(row))

    notes: list[dict[str, Any]] = []
    plage = _plage_dates(fenetre)
    if plage:
        notes_res = (
            supabase.table("expense_reports")
            .select("type, amount, date")
            .eq("employee_id", employee_id)
            .eq("status", "validated")
            .gte("date", plage[0])
            .lte("date", plage[1])
            .execute()
        )
        notes = list((notes_res.data if notes_res else None) or [])

    surcharges_fenetre = _lire_surcharges_fenetre(company_id, periodes) if company_id else {}

    try:
        complements: Complements | None = lire_complements(employee, company)
    except Exception:  # noqa: BLE001 — lecture ratée : les parties complémentaires ne se comparent pas
        logger.warning("Compléments de l'empreinte illisibles (%s)", employee_id, exc_info=True)
        complements = None

    return LecturesEmpreinte(
        employee=employee,
        company=company,
        calendriers=calendriers,
        absences=absences,
        saisies_par_mois=saisies_par_mois,
        notes_de_frais=notes,
        surcharges_fenetre=surcharges_fenetre,
        complements=complements,
    )
