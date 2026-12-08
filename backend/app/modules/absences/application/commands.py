"""
Commandes (cas d'usage écriture) du module absences.

Utilise domain (règles) et infrastructure (repository, providers, queries).
- ValueError / LookupError : à traduire en HTTPException 400 / 404 par l'appelant.
"""

from __future__ import annotations
from app.core.logging import get_logger
from app.shared.domain.pluriel import pluriel

logger = get_logger("modules.absences.application.commands")

from datetime import date, timedelta
from typing import Any, Dict

from app.core.database import supabase
from app.modules.absences.domain.enums import (
    IJSS_ELIGIBLE_TYPES,
    type_calendrier_projete,
)
from app.modules.absences.domain.chevauchement_arret import refus_chevauchement_arret
from app.modules.absences.domain.date_accident import avec_date_accident, refus_date_accident
from app.modules.absences.domain.nature_arret import incoherence_nature_type_d_arret
from app.modules.absences.domain.jour_rendu_au_planning import phrase_jours_a_saisir
from app.modules.absences.domain.jours_deja_poses import TYPES_CONTROLES, jours_non_poses
from app.modules.absences.domain.rules import (
    quotite_demi_journees,
)
from app.core.calendar_write_context import relancer_si_calendrier_reserve
from app.modules.schedules.infrastructure.calendar_edit_repository import attendre_calendriers_libres
from app.modules.absences.infrastructure.providers import (
    calendar_update_provider,
    evenement_familial_provider,
)
from app.modules.absences.infrastructure.queries import (
    get_employee_company_id,
    get_employee_hire_date,
    get_employee_statut,
)
from app.shared.domain.conge_parental import (
    SOUS_TYPE_CONGE_PARENTAL,
    est_conge_parental,
    periode_de_la_demande,
    periode_du_jour,
    periodes_chainees,
)
from app.shared.domain.employment_rules import est_au_forfait_jours, is_forfait_jour
from app.modules.absences.infrastructure.repository import absence_repository
from app.modules.maintenance_settings.application.queries import get_maintenance_settings
from app.modules.absences.application.queries import (
    build_historique_arrets_annee,
    compute_subrogation_for_absence,
    get_cp_solde_restant,
    resolve_nombre_enfants_employee,
)


def _heures_par_jour_de_recuperation(
    employee_id: str, selected_days: list, heures_par_jour: dict | None = None
) -> dict[str, float]:
    """{jour ISO: heures} d'une récupération : les heures saisies (« 3,5 h le
    14/08 »), sinon les heures prévues au planning ce jour-là (un mercredi de 3 h
    retire 3 h), à défaut la durée hebdomadaire ÷ 5."""
    if heures_par_jour:
        return {
            str(jour)[:10]: round(float(h), 2) for jour, h in heures_par_jour.items()
        }
    resp = (
        supabase.table("employees")
        .select("duree_hebdomadaire, statut, is_forfait_jour")
        .eq("id", employee_id)
        .limit(1)
        .execute()
    )
    rows = resp.data or []
    duree = float(rows[0].get("duree_hebdomadaire") or 35) if rows else 35.0
    daily = round(duree / 5.0, 2)
    jours = [str(d)[:10] for d in selected_days]
    # Au forfait jours, le planning est en jours (1 = une journée), pas en heures.
    prevues = {} if rows and est_au_forfait_jours(rows[0]) else _heures_prevues(employee_id, jours)
    return {jour: prevues.get(jour, daily) for jour in jours}


def _heures_prevues(employee_id: str, jours: list[str]) -> dict[str, float]:
    """{jour ISO: heures} du planning, pour les seuls jours de travail."""
    prevues: dict[str, float] = {}
    for annee, mois in sorted({(int(j[:4]), int(j[5:7])) for j in jours}):
        lignes = (
            supabase.table("employee_schedules")
            .select("planned_calendar")
            .eq("employee_id", employee_id)
            .eq("year", annee)
            .eq("month", mois)
            .limit(1)
            .execute()
        ).data
        if not isinstance(lignes, list) or not lignes:
            continue
        for entree in (lignes[0].get("planned_calendar") or {}).get("calendrier_prevu") or []:
            try:
                iso = date(annee, mois, int(entree["jour"])).isoformat()
                heures = round(float(entree.get("heures_prevues") or 0), 2)
            except (KeyError, TypeError, ValueError):
                continue
            if iso in jours and entree.get("type") == "travail" and 0 < heures <= 12:
                prevues[iso] = heures
    return prevues


def _verifier_modulation_recovery(data: dict[str, Any]):
    """Vérifie settings + solde d'une récup modulation. Raises ValueError.

    Appelée AVANT d'écrire le statut « validated » : sinon un refus (solde
    insuffisant, modulation désactivée) laissait l'absence validée en base
    sans mouvement de débit.
    Retourne (heures à débiter, settings modulation).
    """
    from app.modules.modulation.application.hour_account_queries import (
        get_employee_account_balance,
    )
    from app.modules.modulation.domain.hour_account_rules import can_debit_recovery
    from app.modules.modulation.infrastructure import repository as modulation_repo

    company_id = str(data.get("company_id") or "")
    employee_id = str(data["employee_id"])
    settings = modulation_repo.get_modulation_settings(company_id)
    if not settings.hour_account_enabled or not settings.recovery_absence_enabled:
        raise ValueError(
            "La récupération sur compte modulation n'est pas activée pour cette entreprise."
        )
    from app.modules.modulation.domain.compteur_reporte import est_compteur_reporte

    if est_compteur_reporte(settings):
        # Compteur de modulation reporté : la règle propre du salarié d'abord,
        # lue ici, avant d'écrire le statut (« toujours payées » le sort du
        # compteur reporté : son repos se débite comme avant).
        regle = modulation_repo.get_hs_routing_override(employee_id)
        if regle and regle != settings.hs_routing_policy:
            from dataclasses import replace

            settings = replace(settings, hs_routing_policy=regle)
    days = data.get("selected_days") or []
    jours = _heures_par_jour_de_recuperation(
        employee_id, days, data.get("heures_par_jour") or None
    )
    hours = round(sum(jours.values()), 2)
    if hours <= 0:
        raise ValueError("Aucun jour sélectionné pour la récupération.")

    # Au-delà du solde, la récupération est enregistrée et le compteur passe
    # en négatif, comme un congé payé au-delà du solde (décision du 12/10) :
    # les prochaines heures sup mises au compteur le remboursent. Refuser
    # bloquait Elsa (Cartol, 16/11 : compteurs à 0 tant que les soldes de
    # départ ne sont pas saisis, et les heures du mois ne sont créditées qu'au
    # bulletin). La fenêtre de pose l'annonce avant d'enregistrer.
    balance = get_employee_account_balance(company_id, employee_id)
    if not can_debit_recovery(balance.account_balance_hours, hours):
        logger.info(
            "Récupération au-delà du compteur (salarié %s) : %.2f h pour %.2f h de solde",
            employee_id,
            hours,
            balance.account_balance_hours,
        )
    return hours, settings, jours


def _apply_modulation_recovery_on_validation(
    data: dict[str, Any], request_id: str, *, precheck=None
) -> None:
    """Débite le compte modulation lors de la validation d'une récup.

    `precheck` : résultat de _verifier_modulation_recovery déjà obtenu AVANT
    l'écriture du statut — revérifier ici pourrait échouer après coup et
    laisser l'absence validée sans débit.
    """
    from app.modules.modulation.application.hour_account_commands import (
        create_debit_recovery_movements,
    )

    company_id = str(data.get("company_id") or "")
    employee_id = str(data["employee_id"])
    hours, settings, jours = (
        precheck if precheck is not None else _verifier_modulation_recovery(data)
    )

    if settings.recovery_debit_timing != "on_validation":
        return
    from app.modules.modulation.domain.compteur_reporte import est_compteur_reporte

    if est_compteur_reporte(settings):
        # Compteur de modulation reporté (Cartol ; règle propre du salarié lue
        # par la vérification) : le jour de repos est un écart négatif de sa
        # semaine au bulletin ; un débit à part le compterait deux fois.
        return

    # Un débit par mois : le bulletin de chaque mois imprime ses prises et son
    # solde (une demande à cheval sur juillet et août se répartit).
    par_mois: dict[tuple[int, int], dict[str, float]] = {}
    for jour, heures_du_jour in sorted(jours.items()):
        ref = date.fromisoformat(jour)
        par_mois.setdefault((ref.year, ref.month), {})[jour] = heures_du_jour
    create_debit_recovery_movements(
        company_id,
        employee_id,
        par_mois,
        reference_id=request_id,
        note="Récupération (absence validée)",
    )


def create_absence_request(
    request_data: Any, *, enforce_conge_paye_balance: bool = False
) -> dict:
    """
    Crée une demande d'absence.
    Raises: ValueError (validation métier), LookupError (employé non trouvé).
    """
    selected_days = getattr(request_data, "selected_days", None) or []
    if not selected_days:
        raise ValueError("Veuillez sélectionner au moins un jour.")

    absence_type = getattr(request_data, "type", None)
    employee_id = getattr(request_data, "employee_id", None)
    event_subtype = getattr(request_data, "event_subtype", None)
    # Le maintien suit le type d'arrêt, la DSN et l'attestation la nature :
    # une combinaison qui les fait diverger est refusée avant toute écriture.
    incoherence = incoherence_nature_type_d_arret(
        absence_type, getattr(request_data, "arret_type", None)
    )
    if incoherence:
        raise ValueError(incoherence)
    demi_journees_raw = getattr(request_data, "demi_journees", None) or {}
    # Clés normalisées en ISO : c'est la forme stockée (jsonb) et lue partout.
    demi_journees = {
        (k if isinstance(k, str) else k.isoformat()): v
        for k, v in demi_journees_raw.items()
    }
    if demi_journees and is_forfait_jour(get_employee_statut(employee_id)):
        # Le forfait-jours se décompte à la journée (réel 0/1) : une
        # demi-journée débiterait 0,5 au solde sans ligne CP fiable au
        # bulletin (l'analyseur forfait n'a pas la granularité).
        raise ValueError(
            "La demi-journée de congé n'est pas disponible pour un salarié "
            "au forfait-jours (décompte à la journée)."
        )

    if enforce_conge_paye_balance and absence_type == "conge_paye":
        from app.modules.absences.application.queries import (
            assert_employee_conge_paye_request_allowed,
        )

        assert_employee_conge_paye_request_allowed(
            employee_id, selected_days, demi_journees=demi_journees
        )

    if enforce_conge_paye_balance and absence_type == "rtt":
        from app.modules.absences.application.queries import rtt_shortfall_message

        refus = rtt_shortfall_message(
            employee_id, selected_days, demi_journees=demi_journees
        )
        if refus:
            raise ValueError(
                f"{refus}. Rapprochez-vous de votre direction pour une demande hors solde."
            )

    if absence_type == "repos_senior":
        # Pas de « hors solde » : un repos senior n'existe que dans la limite
        # du droit de sa période (accord plasturgie du 18/04/2025).
        from app.modules.absences.application.queries import refus_repos_seniors

        refus = refus_repos_seniors(employee_id, selected_days, demi_journees=demi_journees)
        if refus:
            raise ValueError(refus)

    if absence_type == "evenement_familial":
        if not event_subtype:
            raise ValueError(
                "Pour un événement familial, veuillez sélectionner le type d'événement."
            )
        hire_date_raw = get_employee_hire_date(employee_id)
        hire_date = None
        if hire_date_raw:
            hire_date = (
                date.fromisoformat(hire_date_raw)
                if isinstance(hire_date_raw, str)
                else hire_date_raw
            )
        solde_data = evenement_familial_provider.get_solde_evenement(
            employee_id, event_subtype, hire_date
        )
        if solde_data["solde_restant"] <= 0:
            raise ValueError("Aucun jour restant pour cet événement familial.")
        jours_demandes = len(selected_days)
        if jours_demandes > solde_data["solde_restant"]:
            raise ValueError(
                f"Vous avez droit à {pluriel(solde_data['solde_restant'], 'jour')} pour cet événement. "
                f"Vous en avez demandé {jours_demandes}."
            )

    company_id = get_employee_company_id(employee_id)
    if not company_id:
        raise LookupError("Employé non trouvé.")

    if absence_type == "sans_solde":
        refus = _refus_chevauchement_conge_parental(
            {"type": absence_type, "event_subtype": event_subtype},
            selected_days,
            absence_repository.list_by_employee_id(employee_id) or [],
        )
        if refus:
            raise ValueError(refus)

    if absence_type in IJSS_ELIGIBLE_TYPES:
        refus = refus_chevauchement_arret(
            absence_type,
            selected_days,
            absence_repository.list_by_employee_id(employee_id) or [],
        )
        if refus:
            raise ValueError(refus)

    if absence_type == "recuperation_modulation":
        refus = _refus_recuperation_deja_posee(
            selected_days, absence_repository.list_by_employee_id(employee_id) or []
        )
        if refus:
            raise ValueError(refus)

    db_data = {
        "employee_id": employee_id,
        "company_id": company_id,
        "type": absence_type,
        "comment": getattr(request_data, "comment", None),
        "status": "pending",
        "selected_days": [
            d.isoformat() if hasattr(d, "isoformat") else d for d in selected_days
        ],
        "attachment_url": getattr(request_data, "attachment_url", None),
        "filename": getattr(request_data, "filename", None),
    }
    date_accident = getattr(request_data, "date_accident", None)
    date_accident = date_accident if isinstance(date_accident, date) else None
    if demi_journees or date_accident:
        db_data["demi_journees"] = avec_date_accident(demi_journees, date_accident)
    heures_par_jour_raw = getattr(request_data, "heures_par_jour", None) or {}
    if heures_par_jour_raw:
        db_data["heures_par_jour"] = {
            (k if isinstance(k, str) else k.isoformat()): float(v)
            for k, v in heures_par_jour_raw.items()
        }
    if absence_type == "evenement_familial" and event_subtype:
        db_data["event_subtype"] = event_subtype
    if est_conge_parental({"type": absence_type, "event_subtype": event_subtype}):
        # Congé parental d'éducation : un sans solde qui dit son nom (libellé,
        # DSN 632). La paie est celle du sans solde.
        db_data["event_subtype"] = SOUS_TYPE_CONGE_PARENTAL

    arret_type = getattr(request_data, "arret_type", None)
    if isinstance(arret_type, str) and arret_type:
        db_data["arret_type"] = arret_type

    return absence_repository.create(db_data)


def definir_date_accident(request_id: str, company_id: str, jour: date | None) -> Dict[str, Any]:
    """La date de l'accident d'un arrêt déjà saisi ; None la retire. Motif DSN
    seulement : ni bulletin, ni compteur."""
    demande = absence_repository.get_by_id(request_id)
    if not demande or str(demande.get("company_id")) != str(company_id):
        raise LookupError("Demande d'absence non trouvée.")
    if jour is not None:
        jours = sorted(str(j)[:10] for j in demande.get("selected_days") or [])
        premier = date.fromisoformat(jours[0]) if jours else None
        refus = refus_date_accident(str(demande.get("type")), jour, premier)
        if refus:
            raise ValueError(refus)
    return absence_repository.update(
        request_id, {"demi_journees": avec_date_accident(demande.get("demi_journees"), jour)}
    )


def update_absence_request_status(
    request_id: str,
    status: str,
    current_user_id: str | None = None,
    subrogation_active: bool | None = None,
) -> dict:
    """
    Met à jour le statut d'une demande (validated / rejected / cancelled).
    Raises: LookupError si demande non trouvée.
    """
    req_before = absence_repository.get_by_id(request_id)
    if not req_before:
        raise LookupError(f"Demande {request_id} non trouvée.")

    if status == "validated" and req_before.get("status") == "validated":
        # Garde de transition : re-valider recalculerait jours_payes (à 0,
        # ses propres jours comptant désormais comme « pris ») et
        # re-débiterait le compte modulation.
        raise ValueError("Demande déjà validée.")

    if (
        status == "rejected"
        and req_before.get("status") == "validated"
        and req_before.get("type") == "recuperation_modulation"
    ):
        # Refuser après coup garderait le débit et le jour posé : l'annulation,
        # elle, rend les heures et le planning.
        raise ValueError("Cette récupération est déjà validée : annulez-la pour rendre ses heures.")

    update_dict: dict[str, Any] = {"status": status}
    # Ce que l'écran doit dire après coup (jours rendus sans heures, mois créé
    # à compléter) : rendu sous la clé « notes » de la demande.
    notes: list[str] = []

    precheck_modulation = None
    if status == "validated" and req_before.get("type") == "recuperation_modulation":
        # Contrôle AVANT l'écriture du statut ; le résultat (heures, settings)
        # est réutilisé au débit pour ne pas revérifier après l'écriture — une
        # seconde vérification qui échouerait recréerait l'incohérence
        # « validée sans débit ».
        precheck_modulation = _verifier_modulation_recovery(req_before)

    if status == "validated" and req_before.get("type") == "conge_paye":
        # Décision du 12/10/2026 : un congé posé au-delà du solde reste payé
        # en entier (le bulletin paie chaque jour posé) et se décompte du
        # solde, qui passe en négatif ; le bulletin le signale. La gestionnaire
        # pose elle-même un congé sans solde si l'excédent ne doit pas être
        # payé. `jours_payes` vaut donc la demande entière, demi-journées
        # comprises ; les demandes d'avant gardent leur valeur.
        update_dict["jours_payes"] = quotite_demi_journees(
            req_before.get("selected_days") or [],
            req_before.get("demi_journees"),
        )

    if subrogation_active is not None:
        update_dict["subrogation_active"] = bool(subrogation_active)
    elif status == "validated" and req_before.get("arret_type"):
        emp_res = (
            supabase.table("employees")
            .select("*")
            .eq("id", req_before["employee_id"])
            .maybe_single()
            .execute()
        )
        employee_row = emp_res.data if emp_res else None
        if employee_row and req_before.get("subrogation_active") is None:
            settings_dict = get_maintenance_settings(
                str(employee_row.get("company_id") or "")
            ).model_dump(mode="json")
            resolved_sub = compute_subrogation_for_absence(
                req_before,
                employee_row,
                settings_dict,
                override=None,
            )
            update_dict["subrogation_active"] = resolved_sub

    if status == "cancelled" and req_before.get("status") == "validated":
        # Restauration AVANT l'écriture du statut : si elle échoue, la demande
        # reste validée et l'annulation peut être rejouée — l'inverse laisse
        # des jours gelés sans recours (retour Gaëlle 03/09, RC de salarié 044).
        employee_id = str(req_before["employee_id"])
        type_projete = type_calendrier_projete(str(req_before.get("type") or ""))
        couverts: set[str] = set()
        if type_projete:
            # Requête directe (PAS list_validated_for_employees : elle fusionne
            # les jours du planning en fausses absences, qui couvriraient tous
            # les jours à restaurer). Seule une AUTRE absence projetant le MÊME
            # type de jour possède encore ces cases ; les autres types sont
            # déjà protégés par le contrôle type/origine de la restauration.
            resp = (
                supabase.table("absence_requests")
                .select("id, type, selected_days, heures_par_jour")
                .eq("employee_id", employee_id)
                .eq("status", "validated")
                .neq("id", request_id)
                .execute()
            )
            for r in resp.data or []:
                if r.get("heures_par_jour"):
                    # Prise en heures : la journée reste travaillée, elle ne
                    # possède aucune case du planning.
                    continue
                if (
                    type_calendrier_projete(str(r.get("type") or ""))
                    != type_projete
                ):
                    continue
                couverts.update(str(d)[:10] for d in r.get("selected_days") or [])
        a_restaurer = [
            date.fromisoformat(str(d)[:10])
            for d in req_before.get("selected_days") or []
            if str(d)[:10] not in couverts
        ]
        if a_restaurer:
            attendre_calendriers_libres(employee_id, {(d.year, d.month) for d in a_restaurer})
            jours_a_saisir = relancer_si_calendrier_reserve(
                lambda: calendar_update_provider.restore_calendar_from_days(
                    employee_id, a_restaurer, str(req_before.get("type") or "")
                )
            )
            phrase = phrase_jours_a_saisir(jours_a_saisir or [])
            if phrase:
                notes.append(phrase)
        if req_before.get("type") == "recuperation_modulation":
            # Les heures reviennent au compteur (spec 2026-11-05 § 3.5). Après le
            # planning, avant le statut : rien n'est rendu si le planning échoue,
            # et l'annulation se rejoue (un débit déjà annulé n'est plus touché).
            from app.modules.modulation.application.hour_account_commands import (
                annuler_debits_de_recuperation,
            )

            annuler_debits_de_recuperation(request_id)

    if status == "validated" and not req_before.get("heures_par_jour"):
        # Un mois en cours d'enregistrement par une autre RH refuserait la
        # projection APRÈS l'écriture du statut : absence validée hors du
        # planning. On attend la fin de cet enregistrement, sinon rien n'est écrit.
        attendre_calendriers_libres(
            str(req_before["employee_id"]),
            {
                (int(str(d)[:4]), int(str(d)[5:7]))
                for d in req_before.get("selected_days") or []
            },
        )

    data = absence_repository.update(request_id, update_dict)
    if not data:
        raise LookupError("Demande introuvable après mise à jour.")

    if status == "validated":
        absence_type = data.get("type", "")
        if absence_type == "recuperation_modulation":
            _apply_modulation_recovery_on_validation(
                data, request_id, precheck=precheck_modulation
            )
        days_to_update = [
            date.fromisoformat(d) if isinstance(d, str) else d
            for d in data["selected_days"]
        ]
        arret_type = data.get("arret_type")
        settings_dict = get_maintenance_settings(
            str(data.get("company_id") or "")
        ).model_dump(mode="json")
        sub_active = data.get("subrogation_active")
        if sub_active is None and arret_type:
            emp_res = (
                supabase.table("employees")
                .select("*")
                .eq("id", data["employee_id"])
                .maybe_single()
                .execute()
            )
            employee_row = emp_res.data if emp_res else None
            if employee_row:
                sub_active = compute_subrogation_for_absence(
                    data, employee_row, settings_dict, override=subrogation_active
                )
                absence_repository.update(
                    request_id, {"subrogation_active": bool(sub_active)}
                )
                data["subrogation_active"] = sub_active
        nombre_enfants = resolve_nombre_enfants_employee(str(data["employee_id"]))
        historique: list[dict[str, Any]] = []
        if absence_type in IJSS_ELIGIBLE_TYPES and days_to_update:
            historique = build_historique_arrets_annee(
                str(data["employee_id"]),
                days_to_update[0].year,
                exclude_request_id=request_id,
            )
        if data.get("heures_par_jour"):
            # Repos compensateur pris en heures : la journée reste TRAVAILLÉE
            # au calendrier (le salarié est présent), seul le compteur est
            # débité — aucune projection.
            pass
        else:
            mois_a_saisir = relancer_si_calendrier_reserve(
                lambda: calendar_update_provider.update_calendar_from_days(
                    data["employee_id"],
                    days_to_update,
                    absence_type,
                    arret_type=str(arret_type) if arret_type else None,
                    subrogation_active=sub_active if isinstance(sub_active, bool) else None,
                    nombre_enfants=nombre_enfants,
                    historique_arrets_annee=historique or None,
                    demi_journees=data.get("demi_journees") or None,
                    **_meta_conge_parental(data),
                )
            )
            phrase = _phrase_mois_crees_a_saisir(mois_a_saisir or [])
            if phrase:
                notes.append(phrase)

    if notes:
        data["notes"] = notes
    return data


def _phrase_mois_crees_a_saisir(mois: list) -> str | None:
    """Un mois sans planning créé par la projection, ses autres jours à saisir."""
    lisibles = [f"{int(m):02d}/{int(a)}" for a, m in sorted(mois)]
    if not lisibles:
        return None
    if len(lisibles) == 1:
        debut = (
            f"Le planning de {lisibles[0]} n'existait pas : il est créé avec cette "
            "absence, et ses autres jours"
        )
    else:
        debut = (
            f"Les plannings de {', '.join(lisibles)} n'existaient pas : ils sont créés "
            "avec cette absence, et leurs autres jours"
        )
    # « Ne remplir que les jours vides » n'existe qu'à l'import de la
    # plateforme : la RH, elle, applique le modèle de semaine de la fiche, qui
    # garde les congés, arrêts et absences posés (e2e du 04/12).
    return (
        f"{debut} sont à saisir : fiche du salarié, onglet « Calendrier », ce mois-là, "
        "« Appliquer et enregistrer » sous le modèle de semaine type (l'absence posée "
        "reste)."
    )


def jours_a_ne_pas_poser(request_data: Any) -> dict[date, str]:
    """{jour: raison} des jours d'une pose déjà couverts pour ce salarié
    (congé, arrêt ou absence validé ou en attente) ou d'avant son entrée.

    Un congé posé deux fois débitait deux fois le solde (relecture du 04/12).
    Lève l'erreur de lecture : l'appelant décide quoi en dire.
    """
    type_absence = getattr(request_data, "type", None)
    jours = list(getattr(request_data, "selected_days", None) or [])
    if type_absence not in TYPES_CONTROLES or not jours:
        return {}
    employee_id = str(getattr(request_data, "employee_id", "") or "")
    existantes = absence_repository.list_by_employee_id(employee_id) or []
    brute = get_employee_hire_date(employee_id)
    try:
        date_entree = date.fromisoformat(str(brute)[:10]) if brute else None
    except ValueError:
        date_entree = None
    return jours_non_poses(
        type_absence,
        jours,
        getattr(request_data, "demi_journees", None),
        existantes,
        date_entree=date_entree,
        event_subtype=getattr(request_data, "event_subtype", None),
    )


def annuler_une_pose_inachevee(request_id: str) -> str | None:
    """Annule une demande créée par une pose dont la validation a échoué.

    La saisie RH crée la demande « en attente » puis la valide : un échec en
    cours de route laissait une demande en attente (qu'une relance doublait),
    ou validée sans son planning (relecture du 04/12). L'annulation rend au
    planning ce qui y a été écrit. Rend le statut qui reste en base : None si
    la demande n'existe plus, « cancelled » si elle est annulée, sinon le
    statut qu'elle garde (à dire à l'écran).
    """
    try:
        ligne = absence_repository.get_by_id(request_id)
    except Exception:
        logger.exception("Pose inachevée %s : demande illisible", request_id)
        return "inconnu"
    if not ligne:
        return None
    statut = str(ligne.get("status") or "")
    if statut not in ("pending", "validated"):
        return statut
    try:
        update_absence_request_status(request_id, "cancelled")
        return "cancelled"
    except Exception:
        logger.exception("Pose inachevée %s : annulation impossible", request_id)
    try:
        relue = absence_repository.get_by_id(request_id)
    except Exception:
        return statut
    return str((relue or {}).get("status") or statut) if relue else None


def _refus_recuperation_deja_posee(jours: list, existantes: list) -> str | None:
    """Une récupération ne se pose pas sur un jour déjà pris en récupération à
    la journée (rejeu du 02/12) : le compteur d'heures serait débité deux fois.
    Même règle que les calendriers (`joursDeRecuperationDuMois`) : demande en
    attente ou validée ; un jour en heures (`heures_par_jour`) laisse le reste
    de la journée, il ne compte pas. Une modification annule l'ancienne demande
    avant de recréer la nouvelle : elle n'est pas comptée ici."""
    demandes = {str(j)[:10] for j in jours}
    pris: dict[str, str] = {}
    for row in existantes:
        if row.get("type") != "recuperation_modulation":
            continue
        statut = row.get("status")
        if statut not in ("pending", "validated"):
            continue
        en_heures = {str(k)[:10] for k in (row.get("heures_par_jour") or {})}
        for j in {str(d)[:10] for d in row.get("selected_days") or []} - en_heures:
            if j in demandes:
                pris[j] = "pending" if statut == "pending" or pris.get(j) == "pending" else statut
    if not pris:
        return None
    dates = ", ".join(date.fromisoformat(j).strftime("%d/%m/%Y") for j in sorted(pris))
    geste = (
        "validez ou refusez la demande en attente, ou retirez"
        if "pending" in pris.values()
        else "modifiez la récupération existante, ou retirez"
    )
    if len(pris) == 1:
        return f"Récupération déjà posée le {dates} : {geste} ce jour."
    return f"Récupération déjà posée les {dates} : {geste} ces jours."


def _refus_chevauchement_conge_parental(
    nouvelle: Dict[str, Any], jours: list, existantes: list
) -> str | None:
    """Un congé parental ne recouvre pas un congé sans solde, ni l'inverse.

    Les deux écrivent le même type de jour : le second ne convertirait pas les
    jours du premier (ils resteraient en 501 au milieu d'un 632), et annuler
    l'un laisserait aux jours de l'autre le motif du premier."""
    demandes = {str(j)[:10] for j in jours}
    for row in existantes:
        if row.get("type") != "sans_solde" or row.get("status") not in ("pending", "validated"):
            continue
        if not (est_conge_parental(nouvelle) or est_conge_parental(row)):
            continue
        communs = sorted(demandes & {str(j)[:10] for j in row.get("selected_days") or []})
        if communs:
            autre = (
                "un congé parental d'éducation"
                if est_conge_parental(row)
                else "un congé sans solde"
            )
            return (
                f"Ces dates recouvrent {autre} déjà posé (à partir du "
                f"{date.fromisoformat(communs[0]).strftime('%d/%m/%Y')}) : modifiez-le "
                "ou annulez-le d'abord."
            )
    return None


def _meta_conge_parental(
    demande: Dict[str, Any], autres: list | None = None
) -> Dict[str, Any]:
    """Motif et bornes posés sur les jours d'un congé parental d'éducation.

    Une prolongation saisie le lendemain de la fin d'un congé déjà validé
    prend les bornes du congé entier (premier jour du premier, fin du
    dernier) : un seul congé, un seul bloc DSN 632. `autres` : les demandes
    déjà lues par l'appelant (import DSN, sur son propre client)."""
    if not est_conge_parental(demande):
        return {}
    periode = periode_de_la_demande(demande.get("selected_days"))
    if autres is None:
        autres = absence_repository.list_by_employee_id(str(demande.get("employee_id") or "")) or []
    autres = [r for r in autres if str(r.get("id") or "") != str(demande.get("id") or "")]
    if periode:
        chaine = periode_du_jour(
            periodes_chainees([*autres, {**demande, "status": "validated"}]), periode["debut"]
        )
        periode = chaine or periode
    return {"motif_absence": SOUS_TYPE_CONGE_PARENTAL, "periode_absence": periode}


def create_reconciliation_absence(
    employee_id: str,
    company_id: str,
    current_user_id: str,
    *,
    absence_type: str,
    selected_days: list,
    arret_type: str | None = None,
    comment: str | None = None,
    source: str = "dsn_import",
    supabase_client: Any = None,
    event_subtype: str | None = None,
) -> dict:
    """
    Crée une absence historique (bypass workflow / soldes CP).

    Réservé aux reprises : import DSN (``source='dsn_import'``) et arrêts lus sur
    les bulletins de l'ancien logiciel (``source='reprise_quadra'``, cf.
    scripts/reprise_arrets_quadra.py).
    """
    if source not in ("dsn_import", "reprise_quadra"):
        raise ValueError("Source de création non autorisée.")

    if not selected_days:
        raise ValueError("Aucun jour sélectionné pour l'absence DSN.")

    sb = supabase_client or supabase
    emp_res = (
        sb.table("employees")
        .select("id, company_id, employment_status")
        .eq("id", employee_id)
        .maybe_single()
        .execute()
    )
    employee = emp_res.data if emp_res else None
    if not employee or str(employee.get("company_id")) != str(company_id):
        raise LookupError("Employé non trouvé.")

    employment_status = str(employee.get("employment_status") or "actif").lower()
    if employment_status in ("en_sortie", "parti"):
        return {
            "skipped": True,
            "reason": "exit_in_progress",
            "employee_id": employee_id,
        }

    days_iso = [
        d.isoformat() if hasattr(d, "isoformat") else str(d)[:10]
        for d in selected_days
    ]

    existing = (
        sb.table("absence_requests")
        .select("id, selected_days, type, event_subtype")
        .eq("employee_id", employee_id)
        .eq("type", absence_type)
        .eq("status", "validated")
        .execute()
    )
    lignes_existantes = [dict(r) for r in (existing.data or [])]
    alertes: list[str] = []
    if est_conge_parental({"type": absence_type, "event_subtype": event_subtype}):
        alertes = _requalifier_en_conge_parental(employee_id, days_iso, lignes_existantes, sb)
    deja_couverts: set[str] = set()
    premiere_qui_recouvre: dict | None = None
    for row in lignes_existantes:
        existing_days = {str(j)[:10] for j in row.get("selected_days") or []}
        if existing_days == set(days_iso):
            return {**row, "alertes": alertes} if alertes else row
        if premiere_qui_recouvre is None and existing_days & set(days_iso):
            premiere_qui_recouvre = row
        deja_couverts |= existing_days

    # Un arrêt de plus d'un mois est redéclaré dans chaque DSN, et une
    # prolongation garde son dernier jour travaillé : seuls les jours qui
    # manquent sont créés, une demande par suite de jours contigus.
    morceaux = _jours_contigus(sorted(set(days_iso) - deja_couverts))
    if not morceaux:
        retour = premiere_qui_recouvre or {}
        return {**retour, "alertes": alertes} if alertes else retour

    created: dict = {}
    for jours in morceaux:
        db_data: dict[str, Any] = {
            "employee_id": employee_id,
            "company_id": company_id,
            "type": absence_type,
            "status": "validated",
            "workflow_step": "approved_rh",
            "selected_days": jours,
            "comment": comment or "Import DSN historique",
        }
        if arret_type:
            db_data["arret_type"] = arret_type
        if est_conge_parental({"type": absence_type, "event_subtype": event_subtype}):
            # DSN 65 motif 632 : un congé parental d'éducation, pas un sans solde.
            db_data["event_subtype"] = SOUS_TYPE_CONGE_PARENTAL

        try:
            created = absence_repository.create(db_data)
        except Exception as exc:
            if "processus de sortie" in str(exc).lower():
                return {
                    "skipped": True,
                    "reason": "exit_in_progress",
                    "employee_id": employee_id,
                }
            raise

        try:
            days_to_update = [date.fromisoformat(d) for d in jours]
            calendar_update_provider.update_calendar_from_days(
                employee_id,
                days_to_update,
                absence_type,
                arret_type=arret_type,
                **_meta_conge_parental({**db_data, **(created or {})}, lignes_existantes),
            )
        except Exception:
            logger.exception("Sync calendrier absence DSN échouée pour %s", created.get("id"))

    if alertes:
        created = {**(created or {}), "alertes": alertes}
    return created


def _requalifier_en_conge_parental(
    employee_id: str, jours_importes: list[str], existantes: list[dict], sb: Any
) -> list[str]:
    """Import d'un 632 : un sans solde non typé dont tous les jours sont dans la
    période déclarée devient le congé parental (sous-type, motif au planning).
    Un sans solde qui en déborde n'est pas touché (un congé fini le 15/09 suivi
    d'un sans solde posé par la RH, que l'ancien logiciel déclare jusqu'au 30/09) :
    une alerte le dit. Rend les alertes, dont une fin anticipée possible et les
    bulletins déjà calculés qui retiennent les jours requalifiés."""
    jours = set(jours_importes)
    alertes: list[str] = []
    requalifies: list[str] = []
    for row in existantes:
        jours_de_la_demande = {str(j)[:10] for j in row.get("selected_days") or []}
        if est_conge_parental(row) or not jours & jours_de_la_demande:
            continue
        if row.get("event_subtype") or not jours_de_la_demande <= jours:
            debut, fin = min(jours_de_la_demande), max(jours_de_la_demande)
            alertes.append(
                f"Congé parental déclaré en DSN : le congé sans solde du "
                f"{date.fromisoformat(debut):%d/%m/%Y} au {date.fromisoformat(fin):%d/%m/%Y} "
                "en déborde et reste un sans solde. Vérifiez lequel des deux est juste."
            )
            continue
        sb.table("absence_requests").update({"event_subtype": SOUS_TYPE_CONGE_PARENTAL}).eq(
            "id", row["id"]
        ).execute()
        row["event_subtype"] = SOUS_TYPE_CONGE_PARENTAL
        requalifies.extend(sorted(jours_de_la_demande))
        meta = _meta_conge_parental({**row, "employee_id": employee_id}, existantes)
        try:
            calendar_update_provider.poser_le_motif_du_conge_parental(
                employee_id,
                [date.fromisoformat(j) for j in sorted(jours_de_la_demande)],
                meta.get("periode_absence"),
            )
        except Exception:
            logger.exception("Motif du congé parental non posé au planning pour %s", row.get("id"))
    alertes.extend(_bulletins_qui_retiennent_deja(employee_id, requalifies, sb))
    if not jours_importes:
        return alertes
    fin_importee = max(jours_importes)
    chaine = periode_du_jour(
        periodes_chainees([*existantes, {"type": "sans_solde", "event_subtype": SOUS_TYPE_CONGE_PARENTAL,
                                         "selected_days": jours_importes}]),
        fin_importee,
    )
    fin = date.fromisoformat(fin_importee)
    fin_de_mois = (fin + timedelta(days=1)).day == 1
    if chaine and chaine["fin"] > fin_importee and not fin_de_mois:
        alertes.append(
            f"Congé parental : la DSN déclare la fin au {fin:%d/%m/%Y}, le congé saisi va "
            f"jusqu'au {date.fromisoformat(chaine['fin']):%d/%m/%Y}. Fin anticipée ? "
            "Si oui, modifiez la fin prévue du congé."
        )
    return alertes


def _bulletins_qui_retiennent_deja(employee_id: str, jours: list[str], sb: Any) -> list[str]:
    """Les bulletins Martine déjà calculés qui retiennent ces jours, devenus congé
    parental, en « Absence non rémunérée » : à recalculer (libellé, DSN 632)."""
    if not jours:
        return []
    import re as _re

    cherches = {date.fromisoformat(j).strftime("%d/%m/%y") for j in jours}
    annees = sorted({int(j[:4]) for j in jours} | {int(max(jours)[:4]) + (1 if max(jours)[5:7] == "12" else 0)})
    res = (
        sb.table("payslips")
        .select("year, month, payslip_data")
        .eq("employee_id", employee_id)
        .in_("year", annees)
        .execute()
    )
    mois = set()
    for row in getattr(res, "data", None) or []:
        donnees = row.get("payslip_data") or {}
        for cle in ("calcul_du_brut", "details_absences"):
            for ligne in donnees.get(cle) or []:
                trouve = _re.match(r"^Absence non rémunérée du (\d{2}/\d{2}/\d{2})", str((ligne or {}).get("libelle") or ""))
                if trouve and trouve.group(1) in cherches:
                    mois.add((int(row["year"]), int(row["month"])))
    if not mois:
        return []
    liste = ", ".join(f"{m:02d}/{a}" for a, m in sorted(mois))
    return [
        f"Congé parental requalifié depuis la DSN : les bulletins de {liste} retiennent ces "
        "jours en absence non rémunérée. Recalculez-les : le congé parental se retient au "
        "mois civil et se déclare en 632."
    ]


def _jours_contigus(jours: list[str]) -> list[list[str]]:
    """Les jours ISO triés, coupés là où un jour manque."""
    morceaux: list[list[str]] = []
    precedent: date | None = None
    for jour in jours:
        courant = date.fromisoformat(jour)
        if precedent is None or (courant - precedent).days != 1:
            morceaux.append([])
        morceaux[-1].append(jour)
        precedent = courant
    return morceaux


# --- Saisie RH directe au calendrier (« une saisie RH enregistre un fait ») ---

#: Marqueur des demandes auto-créées depuis le planning. Il permet de les
#: reconnaître (filtrage, annulation au retypage) — ne jamais l'utiliser pour
#: une demande saisie par un salarié ou par la RH dans le module Absences.
PLANNING_SOURCE_COMMENT = "Saisie RH au calendrier"

#: Seuls types de jour calendrier matérialisables en demande (lot 1 :
#: CP/RTT jour plein). Les arrêts restent au module Absences (arret_type
#: obligatoire, période calendaire réelle, attestation CPAM générée).
_CALENDAR_TO_REQUEST_TYPE = {"conges_payes": "conge_paye", "rtt": "rtt"}


def create_absences_from_planning(
    employee_id: str,
    company_id: str,
    *,
    year: int,
    month: int,
    jours_par_type: dict[str, list[int]],
    photos_avant: dict[str, dict] | None = None,
    aujourd_hui: date | None = None,
    demi_journees: dict[int, str] | None = None,
) -> list[dict]:
    """Matérialise en demandes VALIDÉES les jours CP/RTT saisis directement
    au calendrier par la RH.

    ``demi_journees`` : {jour du mois: "matin" | "apres_midi"} posé au
    calendrier ; la demande porte alors la demi-journée comme une saisie de
    « Saisir les congés » (0,5 jour, même projection). Refusée au forfait
    jours, décompté à la journée, comme à la création d'une demande.

    Une demande PAR JOUR (aucune API ne sait retrancher un jour d'une demande
    existante) ; no-op si une demande validée projette déjà ce type de jour —
    une récup modulation projette aussi ``conges_payes``, créer un CP
    par-dessus double-débiterait ; un jour CP antérieur à la date de reprise
    bulletin (``cp_opening_reference_date``) est laissé au calendrier seul :
    il est déjà dans le solde d'ouverture, une demande le compterait deux
    fois. Retourne des warnings à remonter au planning.
    """
    from app.modules.absences.infrastructure.planning_cp_repository import (
        get_cp_opening_reference_dates,
    )

    warnings: list[dict] = []
    ref_aujourd_hui = aujourd_hui or date.today()
    cutoff = get_cp_opening_reference_dates([employee_id]).get(employee_id)
    demi_par_jour: dict[int, str] = {
        int(j): v
        for j, v in (demi_journees or {}).items()
        if v in ("matin", "apres_midi")
    }
    if demi_par_jour and is_forfait_jour(get_employee_statut(employee_id)):
        for jour in sorted(demi_par_jour):
            warnings.append(
                {
                    "jour": jour,
                    "code": "demi_journee_forfait",
                    "detail": (
                        f"Le {jour:02d}/{month:02d} est posé en journée entière : au "
                        "forfait jours, le congé se compte à la journée."
                    ),
                }
            )
        demi_par_jour = {}

    validated = (
        supabase.table("absence_requests")
        .select("id, type, selected_days, heures_par_jour")
        .eq("employee_id", employee_id)
        .eq("status", "validated")
        .execute()
    ).data or []
    couverts_par_type: dict[str, set[str]] = {}
    couverts_tous_types: set[str] = set()
    for r in validated:
        proj = type_calendrier_projete(str(r.get("type") or ""))
        # Prise en heures : rien de projeté, la journée reste travaillée.
        if proj and not r.get("heures_par_jour"):
            couverts_par_type.setdefault(proj, set()).update(
                str(d)[:10] for d in r.get("selected_days") or []
            )
            couverts_tous_types.update(
                str(d)[:10] for d in r.get("selected_days") or []
            )

    for calendar_type, jours in jours_par_type.items():
        request_type = _CALENDAR_TO_REQUEST_TYPE.get(calendar_type)
        if not request_type:
            continue
        eligibles: list[date] = []
        for jour in sorted(jours):
            day = date(year, month, int(jour))
            iso = day.isoformat()
            if iso in couverts_par_type.get(calendar_type, set()):
                continue  # une demande validée projette déjà ce jour
            if iso in couverts_tous_types:
                # Une demande validée d'un AUTRE type (arrêt, événement
                # familial…) couvre ce jour : matérialiser un CP/RTT
                # par-dessus créerait une double trace (arrêt toujours
                # validé + CP débité). La RH doit d'abord traiter la
                # demande existante dans Gestion des congés.
                warnings.append(
                    {
                        "jour": int(jour),
                        "code": "jour_couvert_par_autre_demande",
                        "detail": (
                            f"Le {day:%d/%m} est couvert par une demande "
                            "validée d'un autre type : annulez-la d'abord "
                            "dans Gestion des congés — aucune demande créée."
                        ),
                    }
                )
                continue
            if request_type == "conge_paye" and cutoff and day <= cutoff:
                warnings.append(
                    {
                        "jour": int(jour),
                        "code": "cp_avant_reprise",
                        "detail": (
                            f"CP du {day:%d/%m} antérieur à la reprise des "
                            f"compteurs ({cutoff:%d/%m/%Y}) : déjà compté dans "
                            "le solde repris, aucune demande créée."
                        ),
                    }
                )
                continue
            eligibles.append(day)

        disponible = 0.0
        if request_type == "conge_paye" and eligibles:
            # Le solde AFFICHÉ décompte DÉJÀ les jours PASSÉS de cette rafale :
            # le mois vient d'être enregistré, ils y figurent en pseudo-CP du
            # planning (count_absence_days_taken s'arrête à AUJOURD'HUI —
            # un jour futur n'est jamais compté comme pris). On ne réintègre
            # donc que les éligibles ≤ aujourd'hui, puis on décrémente
            # localement : sans quoi la dernière journée passée d'un solde
            # juste serait payée 0, et un CP posé pour demain à solde nul
            # serait payé 1.
            deja_decomptes = sum(
                0.5 if d.day in demi_par_jour else 1.0
                for d in eligibles
                if d <= ref_aujourd_hui
            )
            disponible = float(get_cp_solde_restant(employee_id)) + deja_decomptes

        for day in eligibles:
            iso = day.isoformat()
            jour = day.day
            db_data: dict[str, Any] = {
                "employee_id": employee_id,
                "company_id": company_id,
                "type": request_type,
                "status": "validated",
                "workflow_step": "approved_rh",
                "selected_days": [iso],
                "comment": f"{PLANNING_SOURCE_COMMENT} ({day:%d/%m/%Y})",
            }
            demi = demi_par_jour.get(day.day)
            if demi:
                db_data["demi_journees"] = {iso: demi}
            quotite = 0.5 if demi else 1.0
            if request_type == "conge_paye":
                # Même règle qu'à la validation RH (décision du 12/10/2026) :
                # le jour est payé en entier et décompté, même au-delà du
                # solde ; la saisie le dit, sans promettre de sans solde.
                db_data["jours_payes"] = quotite
                if disponible < quotite:
                    warnings.append(
                        {
                            "jour": int(jour),
                            "code": "cp_au_dela_du_solde",
                            "detail": (
                                f"CP du {day:%d/%m} posé au-delà du solde : il est payé "
                                "en entier et le solde de congés passe en négatif. "
                                "S'il ne doit pas être payé, posez un congé sans "
                                "solde à la place."
                            ),
                        }
                    )
                disponible -= quotite
            created = absence_repository.create(db_data)
            couverts_par_type.setdefault(calendar_type, set()).add(iso)
            try:
                calendar_update_provider.update_calendar_from_days(
                    employee_id,
                    [day],
                    request_type,
                    adopter_jours_deja_types=True,
                    photos_avant=photos_avant or None,
                    demi_journees={iso: demi} if demi else None,
                )
            except Exception:
                logger.exception(
                    "Projection calendrier de la demande planning %s échouée",
                    created.get("id"),
                )
            warnings.append(
                {
                    "jour": int(jour),
                    "code": "demande_creee_depuis_planning",
                    "type": request_type,
                }
            )
    return warnings


def cancel_planning_absences_for_requalified_days(
    employee_id: str,
    *,
    year: int,
    month: int,
    requalifications: list[dict],
) -> list[dict]:
    """Annule les demandes AUTO-CRÉÉES depuis le planning quand la RH retype
    leur jour (congé → travail…).

    Ne touche jamais une demande saisie par le salarié ou par la RH dans le
    module Absences (marqueur absent), ni une demande multi-jours : dans ces
    cas le warning de requalification alerte, la demande se traite dans
    Absences. La restauration de l'annulation est neutre : la RH vient de
    retyper le jour et la fusion a purgé ``origine`` — le garde-fou de
    ``restore_calendar_from_days`` la saute.
    """
    warnings: list[dict] = []
    jours_par_type_avant: dict[str, list[int]] = {}
    for w in requalifications:
        if w.get("code") != "absence_validee_requalifiee":
            continue
        t_avant = w.get("type_avant")
        if t_avant in _CALENDAR_TO_REQUEST_TYPE:
            jours_par_type_avant.setdefault(t_avant, []).append(int(w["jour"]))
    if not jours_par_type_avant:
        return warnings

    validated = (
        supabase.table("absence_requests")
        .select("id, type, selected_days, comment")
        .eq("employee_id", employee_id)
        .eq("status", "validated")
        .execute()
    ).data or []

    for calendar_type, jours in jours_par_type_avant.items():
        request_type = _CALENDAR_TO_REQUEST_TYPE[calendar_type]
        for jour in jours:
            iso = date(year, month, int(jour)).isoformat()
            for r in validated:
                if r.get("type") != request_type:
                    continue
                days = [str(d)[:10] for d in r.get("selected_days") or []]
                if days != [iso]:
                    continue  # jamais rétrécir une demande multi-jours
                if not str(r.get("comment") or "").startswith(
                    PLANNING_SOURCE_COMMENT
                ):
                    continue
                try:
                    update_absence_request_status(str(r["id"]), "cancelled")
                    warnings.append(
                        {
                            "jour": int(jour),
                            "code": "demande_planning_annulee",
                            "type": request_type,
                        }
                    )
                except Exception:
                    logger.exception(
                        "Annulation de la demande planning %s échouée",
                        r.get("id"),
                    )
                break
    return warnings
