"""
Commandes (use cases en écriture) du module payslips.

Logique applicative : décision forfait jour vs heures, délégation aux providers
(services legacy). Les routers n'appellent que ces commandes.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Any

from app.core.database import supabase
from app.modules.payslips.domain.anomalies_bulletin import anomalies_critiques_actives
from app.modules.employees.infrastructure.repository import EmployeeRepository
from app.modules.onboarding.domain.profile import (
    missing_payslip_fields,
    payroll_block_reason,
)
from app.shared.domain.pluriel import phrase_jours_a_completer, pluriel
from app.modules.payslips.application.dto import (
    GeneratePayslipInput,
    GeneratePayslipResult,
    PayslipArretsIllisiblesError,
    PayslipBadRequestError,
    PayslipCalendarIncompleteError,
    PayslipAbsentATyperError,
    PayslipPlanningAPoserError,
    PayslipHeuresSurArretError,
    PayslipValidatedError,
    PayslipNotFoundError,
)
from app.modules.payslips.domain.historique import (
    AUTEUR_SYSTEME,
    chemin_pdf_de_version,
    pdfs_sortis,
    plafonner,
    prochaine_version,
    version_remise,
)
from app.modules.payslips.application import effets_du_bulletin as effets
from app.modules.payslips.application.suite_du_bulletin import (
    CODE_MOIS_SUIVANT_VALIDE,
    mois_suivant_a_recalculer,
    phrase_mois_suivant_valide,
)
from app.modules.payslips.domain.mise_a_disposition import (
    message_bulletin_remis,
    remis_le_du_bulletin,
)
from app.modules.payslips.domain.rules import is_forfait_jour
from app.modules.payslips.infrastructure.mise_a_disposition_queries import jour_de_la_societe
from app.shared.domain.temps_local import aujourd_hui_local
from app.modules.payslips.infrastructure.providers import (
    payslip_generator_provider,
)
from app.modules.payslips.infrastructure.readers import employee_statut_reader
from app.modules.payroll.documents.verrou_generation import (
    ATTENTE_GENERATION_SECONDES,
    verrou_de_generation,
)
from app.modules.notifications.application.employee_document_alerts import (
    NOTIFICATION_TYPE_PAYSLIP,
    notify_employee_new_document,
)
from app.modules.employees.application.service import enrich_employee_with_exit_context
from app.modules.employees.application.contrat_du_mois import (
    debut_du_contrat,
    fiche_du_mois,
    mois_partage,
    sortie_du_contrat_en_cours,
)
from app.shared.cle_du_bulletin import du_contrat
from app.shared.domain.employment_rules import payslip_employment_period_block_reason
from app.modules.payroll.documents.alertes_d_entree import alertes_d_entree
from app.shared.domain.dispense_mutuelle import CODE_ALERTE_MUTUELLE, alerte_mutuelle
from app.shared.domain.prevoyance_obligatoire import (
    cochee_sans_ligne,
    dernier_jour_du_mois,
    formule_non_attribuee,
    idcc_de_la_classification,
    prevoyance_manquante,
)
from app.modules.collective_agreements.application.idcc_resolution import (
    resolve_employee_idcc,
)
from app.shared.reprise_paie import (
    CLE_DEPART_A_ZERO,
    raison_de_blocage_avant_bascule,
    trace_depart_a_zero,
)

if TYPE_CHECKING:
    from app.modules.schedules.domain.periode_a_saisir import PeriodeASaisir

_employee_repository = EmployeeRepository()
logger = logging.getLogger(__name__)

_PAYSLIP_MONTH_LABELS = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)


def _payslip_notification_label(year: int, month: int) -> str:
    if 1 <= month <= 12:
        return f"Bulletin de paie — {_PAYSLIP_MONTH_LABELS[month - 1]} {year}"
    return f"Bulletin de paie — {month:02d}/{year}"


def _notify_payslip_available(
    employee_id: str,
    company_id: str,
    year: int,
    month: int,
) -> bool:
    """Notifie le salarié ; renvoie False en cas d'échec (l'appelant décide
    s'il pose le marqueur d'idempotence — jamais sur un échec, sinon le
    salarié n'est jamais notifié et jamais re-tenté)."""
    try:
        return bool(
            notify_employee_new_document(
                employee_id,
                company_id,
                _payslip_notification_label(year, month),
                page_path="payslips",
                notification_type=NOTIFICATION_TYPE_PAYSLIP,
            )
        )
    except Exception as exc:
        logger.warning(
            "[doc_notif] Bulletin non notifié pour %s (%02d/%d): %s",
            employee_id,
            month,
            year,
            exc,
        )
        return False


def _prenom(employee: dict[str, Any]) -> str:
    return (
        str(employee.get("first_name") or "").strip()
        or str(employee.get("last_name") or "").strip()
        or "La personne"
    )


def _periode_a_saisir(employee: dict[str, Any], year: int, month: int):
    """La période à saisir du salarié pour ce mois — mois civil ∪ fenêtre des variables.

    Les arrêts validés sont exigés : sans eux, la garde des heures sur un jour
    d'arrêt laisserait passer un week-end d'arrêt sans rien dire.
    """
    from app.modules.schedules.application.periode_a_saisir_service import (
        ArretsIllisibles,
        charger_periode_a_saisir,
    )

    try:
        return charger_periode_a_saisir(
            str(employee.get("company_id") or "").strip(),
            employee,
            year,
            month,
            arrets_obligatoires=True,
        )
    except ArretsIllisibles as exc:
        logger.warning(
            "[generation] Arrêts validés illisibles pour l'employé %s : %s",
            employee.get("id"),
            exc,
        )
        raise PayslipArretsIllisiblesError(
            f"Les arrêts de {_prenom(employee)} n'ont pas pu être lus : impossible de "
            "vérifier les heures saisies pendant un arrêt. Réessayez dans un instant ; "
            "rien n'a été calculé."
        ) from exc


def _check_calendar_guard(
    employee: dict[str, Any], cmd: GeneratePayslipInput, periode: "PeriodeASaisir"
) -> dict[str, Any] | None:
    """Garde « période à saisir incomplète ».

    Juge l'union du mois civil et de la fenêtre des variables — ce que lit le
    moteur — via `charger_periode_a_saisir`. Refuse (422) si un jour de la
    fenêtre manque, sauf `force_calendrier_incomplet` explicite (tracé, warning
    en réponse). Des jours manquants hors fenêtre (fin du mois civil après la
    fenêtre) ne bloquent pas et ne font pas d'alerte : c'est la règle de la
    société, vraie tous les mois, pas un problème à signaler.
    """
    from app.modules.schedules.application.periode_a_saisir_service import resume_api
    from app.modules.schedules.domain.periode_a_saisir import libelle_plages, raisons_en_clair

    details = resume_api(periode)
    debut, fin = periode.fenetre
    if periode.statut != "a_saisir":
        return None
    bloquants = [j.jour for j in periode.bloquants]
    message = (
        f"{cmd.month:02d}/{cmd.year} — "
        f"{phrase_jours_a_completer(len(bloquants), cmd.month, debut, fin)} : "
        f"{libelle_plages(bloquants)} ({raisons_en_clair(periode.bloquants)}). "
        "Complétez le planning avant de générer. Si vous forcez, ces jours sont payés à plein."
    )
    if not cmd.force_calendrier_incomplet:
        raise PayslipCalendarIncompleteError(message, details)
    logger.warning(
        "[generation] Calendrier %02d/%d incomplet pour l'employé %s (%s) : "
        "génération FORCÉE par %s (%s).",
        cmd.month,
        cmd.year,
        cmd.employee_id,
        libelle_plages(bloquants),
        cmd.requested_by or "inconnu",
        cmd.requested_by_name or "nom inconnu",
    )
    return {
        "code": "calendrier_incomplet_force",
        "message": (
            f"Généré malgré {pluriel(len(bloquants), 'jour non saisi', 'jours non saisis')} "
            f"({libelle_plages(bloquants)}) — forçage explicite."
        ),
        **details,
    }


def _check_heures_sur_jour_d_arret(
    employee: dict[str, Any], periode: "PeriodeASaisir"
) -> None:
    """Garde « heures saisies un jour d'arrêt ou d'absence non travaillée ».

    Le moteur compte ces heures comme travaillées (souvent en heures sup) et
    n'y retient plus l'absence : 70,75 h sup à 50 % pour une salariée en arrêt
    tout septembre (30/09/2026). Refus (422) dès qu'un jour de la période à
    saisir — mois civil ∪ fenêtre des variables, dans les bornes du contrat —
    est dans ce cas. Aucun forçage : la seule sortie est une correction.
    Le bac à sable (`generate_en_bac_a_sable`) ne passe pas par ici.
    """
    from app.modules.schedules.domain.conflits_arret import message_de_refus

    conflits = getattr(periode, "conflits", ()) or ()
    if not conflits:
        return
    prenom = _prenom(employee)
    jours = [c.en_detail() for c in conflits]
    logger.info(
        "[generation] Refus heures_sur_jour_d_arret pour l'employé %s : %s",
        employee.get("id"),
        jours,
    )
    raise PayslipHeuresSurArretError(message_de_refus(prenom, conflits), {"jours": jours})


def _check_absents_a_typer(employee: dict[str, Any], periode: "PeriodeASaisir") -> None:
    """Garde « jour marqué absent à l'import, sans type ».

    La case « absent » ne retire rien du salaire par elle-même : c'est le type
    du jour (congé, RTT, arrêt, absence non payée) qui le fait. Tant qu'il
    manque, le bulletin serait faux dans un sens ou dans l'autre : refus
    (422), aucun forçage, la seule sortie est de typer le jour.
    """
    from app.modules.schedules.domain.absent_a_typer import message_absents_a_typer

    jours = tuple(getattr(periode, "absents_a_typer", ()) or ())
    if not jours:
        return
    logger.info(
        "[generation] Refus absent_a_typer pour l'employé %s : %s",
        employee.get("id"),
        [d.isoformat() for d in jours],
    )
    raise PayslipAbsentATyperError(
        message_absents_a_typer(_prenom(employee), jours),
        {"jours": [d.isoformat() for d in jours]},
    )


def _check_planning_a_poser(employee: dict[str, Any], periode: "PeriodeASaisir") -> None:
    """Garde « heures pointées sans planning prévu ».

    Sans prévu, le moteur compte chaque heure pointée en heure supplémentaire :
    forcer donnerait un brut jusqu'à trois fois trop haut. Refus (422), aucun
    forçage ; le calcul lui-même ne change pas.
    """
    from app.modules.schedules.domain.periode_a_saisir import (
        SEUIL_POINTES_SANS_PREVU,
        message_planning_a_poser,
    )

    jours = tuple(getattr(periode, "pointes_sans_prevu", ()) or ())
    if len(jours) < SEUIL_POINTES_SANS_PREVU:
        return
    logger.info(
        "[generation] Refus planning_a_poser pour l'employé %s : %d jours",
        employee.get("id"),
        len(jours),
    )
    raise PayslipPlanningAPoserError(
        message_planning_a_poser(_prenom(employee), jours),
        {"jours": [d.isoformat() for d in jours]},
    )


def _fetch_existing_payslip(
    employee_id: str, year: int, month: int, contract_period_id: str | None = None
) -> dict[str, Any] | None:
    """Bulletin existant de la période et du contrat (statut + contenu), None sinon."""
    requete = (
        supabase.table("payslips")
        .select(
            "id, company_id, status, validated_at, payslip_data, url, edit_history, "
            "pdf_notes, manually_edited, pdf_storage_path, contract_period_id"
        )
        .match({"employee_id": employee_id, "year": year, "month": month})
    )
    r = du_contrat(requete, contract_period_id).maybe_single().execute()
    return r.data if r and r.data else None


def _check_contrat_du_bulletin(
    employee: dict[str, Any],
    cmd: GeneratePayslipInput,
    bulletin_existant: dict[str, Any] | None,
) -> None:
    """Le bulletin du contrat de la fiche ne remplace jamais celui d'un autre contrat [D3].

    Dans un mois partagé, « Nouveau contrat » range le bulletin de l'ancien
    contrat avec lui. Si ce marquage a manqué, le bulletin à clé nulle est
    encore celui de l'ancien contrat : il est entré avant le début du contrat de
    la fiche.
    """
    if cmd.contract_period_id or not bulletin_existant:
        return
    if not mois_partage(employee, cmd.year, cmd.month):
        return
    salarie = ((bulletin_existant.get("payslip_data") or {}).get("en_tete") or {}).get("salarie") or {}
    entree = str(salarie.get("date_entree") or "")[:10]
    debut = debut_du_contrat(employee)
    if entree and debut and entree < debut.isoformat():
        raise PayslipBadRequestError(
            f"Le bulletin de {cmd.month:02d}/{cmd.year} du contrat précédent n'est pas rangé "
            "avec le contrat précédent : il serait remplacé par celui du nouveau contrat. "
            "Contactez le support avant de générer ce bulletin."
        )


def archiver_version(
    existing: dict[str, Any],
    *,
    edited_by: str | None,
    edited_by_name: str | None,
    changes_summary: str,
    action: str,
    remis_le: date | None = None,
) -> None:
    """Garde la version courante du bulletin (données et PDF) dans l'historique.

    `remis_le` : le salarié a reçu cette version. Elle ne sort jamais de
    l'historique, et son bulletin ne se supprime plus.

    Le PDF est copié sous le numéro de la version : le lien signé seul
    expirait au bout d'une heure. Au-delà du plafond, les versions les plus
    anciennes sortent de l'historique, et leurs PDF du stockage.
    """
    from app.modules.payslips.application.impression import archiver_pdf, supprimer_pdfs

    history = existing.get("edit_history") or []
    if not isinstance(history, list):
        history = []
    version = prochaine_version(history)
    chemin_pdf = (
        archiver_pdf(
            existing.get("pdf_storage_path"),
            chemin_pdf_de_version(str(existing["pdf_storage_path"]), version),
        )
        if existing.get("pdf_storage_path")
        else None
    )
    avant = [*history, {
        "version": version,
        "edited_at": datetime.now(timezone.utc).isoformat(),
        "edited_by": edited_by,
        "edited_by_name": edited_by_name or AUTEUR_SYSTEME,
        "changes_summary": changes_summary,
        "action": action,
        "previous_payslip_data": existing.get("payslip_data") or {},
        "previous_pdf_url": existing.get("url"),
        "pdf_storage_path": chemin_pdf,
        **({"remis_le": remis_le.isoformat()} if remis_le else {}),
    }]
    # Une campagne de backtest régénère le même bulletin des dizaines de fois :
    # sans plafond, `edit_history` enflerait indéfiniment. On garde les versions
    # les plus récentes, seules utiles pour revenir en arrière.
    garde = plafonner(avant)
    supabase.table("payslips").update({"edit_history": garde}).eq(
        "id", existing["id"]
    ).execute()
    supprimer_pdfs(pdfs_sortis(avant, garde))


def _archive_before_regeneration(
    existing: dict[str, Any], cmd: GeneratePayslipInput
) -> None:
    """Archive le bulletin AVANT que le générateur ne l'écrase.

    La version précédente reste consultable (données et PDF) et restaurable.
    """
    history = existing.get("edit_history") or []
    if not isinstance(history, list):
        history = []
    # F2 : si le générateur a échoué après une première archive, la
    # re-tentative repasse ici — ne pas empiler un doublon du même état.
    if history:
        derniere = history[-1]
        if (
            isinstance(derniere, dict)
            and derniere.get("action") in ("regeneration", "correction", "deblocage")
            and derniere.get("previous_payslip_data") == existing.get("payslip_data")
            and derniere.get("previous_pdf_url") == existing.get("url")
        ):
            return
    archiver_version(
        existing,
        edited_by=cmd.requested_by,
        edited_by_name=cmd.requested_by_name,
        changes_summary=cmd.motif
        or (
            "Régénération d'un bulletin validé (forçage explicite)"
            if existing.get("status") == "valide"
            else "Régénération d'un brouillon — version précédente conservée"
        ),
        action="correction" if cmd.motif else "regeneration",
    )


def _apres_regeneration(existant: dict[str, Any]) -> None:
    """Ce que la régénération ne sait pas garder d'elle-même.

    - La note du PDF vit dans sa colonne, mais le générateur imprime le bulletin
      du moteur, qui ne la connaît pas : on réimprime le PDF avec elle.
    - Les retouches manuelles ont été archivées, pas conservées : le bulletin
      n'est plus « modifié à la main ».

    Jamais bloquant : le bulletin est déjà recalculé et enregistré.
    """
    payslip_id = str(existant["id"])
    try:
        if existant.get("manually_edited"):
            supabase.table("payslips").update({"manually_edited": False}).eq(
                "id", payslip_id
            ).execute()
        if existant.get("pdf_notes"):
            from app.modules.payslips.application.impression import reimprimer_bulletin

            reimprimer_bulletin(payslip_id)
    except Exception:  # noqa: BLE001
        logger.warning(
            "Après régénération du bulletin %s : note ou marque non reprise.",
            payslip_id,
            exc_info=True,
        )


def _signaler_documents_de_sortie(employee: dict[str, Any], year: int, month: int) -> None:
    """Le solde de tout compte et l'attestation employeur reprennent les montants
    du bulletin ; calculé après eux, il les met « à revoir » sur le départ.

    Seulement pour un salarié qui part ou est parti. Jamais bloquant : le
    bulletin est déjà enregistré.
    """
    statut = str(employee.get("employment_status") or "").lower()
    if not employee.get("current_exit_id") and statut not in _STATUTS_PARTIS:
        return
    try:
        from app.modules.employee_exits.application import bulletin_recalcule

        bulletin_recalcule.signaler_bulletin_recalcule(
            str(employee["id"]), str(employee["company_id"]), year, month
        )
    except Exception:  # noqa: BLE001
        logger.warning(
            "Documents de sortie de %s non signalés après le bulletin %02d/%d.",
            employee.get("id"),
            month,
            year,
            exc_info=True,
        )


def _conserver_avertissements_forces(
    payslip_id: str | None, avertissements: list[dict[str, Any]]
) -> None:
    """Garde sur le bulletin ce que le forçage a signalé.

    L'avertissement n'était que dans la réponse de génération : une fois le suivi
    fermé ou la page rechargée, la ligne du bulletin forcé ne portait plus aucune
    alerte. Clé propre (`avertissements_forces`), lue par la liste ; la prochaine
    génération réécrit `payslip_data` et l'efface avec lui.
    """
    if not payslip_id:
        return
    ligne = (
        supabase.table("payslips")
        .select("payslip_data")
        .eq("id", payslip_id)
        .maybe_single()
        .execute()
    )
    donnees = (ligne.data or {}).get("payslip_data") if ligne else None
    if not isinstance(donnees, dict):
        return
    supabase.table("payslips").update(
        {"payslip_data": {**donnees, "avertissements_forces": avertissements}}
    ).eq("id", payslip_id).execute()


def _depart_a_zero(
    cmd: GeneratePayslipInput, bulletin_existant: dict[str, Any] | None
) -> dict[str, Any] | None:
    """Choix « Générer quand même, en partant de cumuls à zéro » ([B12]), ou None.

    Fait à l'écran : signé et daté maintenant. Déjà fait pour ce bulletin : sa
    trace d'origine est reprise, pour qu'une correction, une régénération ou un
    recalcul en chaîne ne reposent pas la question. Le générateur ne s'en sert
    que si la reprise de ce collaborateur n'est toujours pas posée.
    """
    if cmd.partir_de_cumuls_a_zero:
        return trace_depart_a_zero(
            cmd.requested_by, cmd.requested_by_name, datetime.now(timezone.utc)
        )
    donnees = (bulletin_existant or {}).get("payslip_data")
    trace = donnees.get(CLE_DEPART_A_ZERO) if isinstance(donnees, dict) else None
    return dict(trace) if isinstance(trace, dict) else None


def _reset_payslip_flags_after_regeneration(payslip_id: str) -> None:
    """Après régénération forcée : le bulletin redevient un brouillon.

    Le statut « valide » portait sur l'ANCIEN contenu ; les acquittements
    d'alertes vivent dans payslip_data et sont déjà balayés par l'upsert du
    générateur. manually_edited est remis à False : les retouches manuelles
    ont été archivées, pas conservées.
    """
    supabase.table("payslips").update(
        {"status": "brouillon", "manually_edited": False}
    ).eq("id", payslip_id).execute()


def refuser_si_remis(existing: dict[str, Any], year: int, month: int) -> None:
    """D4 : un bulletin remis au salarié ne se modifie plus, l'erreur se corrige
    le mois suivant. Lève PayslipBadRequestError."""
    remis = remis_le_du_bulletin(
        {**existing, "year": year, "month": month},
        jour=jour_de_la_societe(existing.get("company_id")),
    )
    if remis and remis <= aujourd_hui_local():
        raise PayslipBadRequestError(message_bulletin_remis(year, month, remis))


def _check_validated_guard(
    cmd: GeneratePayslipInput,
) -> dict[str, Any] | None:
    """Garde « bulletin validé », et rend le bulletin existant s'il y en a un.

    La garde refuse (409) d'écraser un bulletin validé sans forçage explicite.
    Mais le bulletin est rendu **quel que soit son statut** : l'appelant doit
    l'archiver avant de le laisser réécrire, brouillon compris. Un brouillon
    écrasé sans copie est définitivement perdu — c'est ce qui est arrivé aux
    bulletins de Colorplast le 26/08/2026.
    """
    existing = _fetch_existing_payslip(
        cmd.employee_id, cmd.year, cmd.month, cmd.contract_period_id
    )
    if not existing:
        return None
    if existing.get("status") != "valide":
        return existing
    if not cmd.modifier_bulletin_remis:
        # Avant le refus du bulletin validé, qui proposerait « Régénérer ».
        refuser_si_remis(existing, cmd.year, cmd.month)
    if not cmd.regenerer_bulletin_valide:
        raise PayslipValidatedError(
            f"Un bulletin validé existe déjà pour {cmd.month:02d}/{cmd.year}. "
            "Le régénérer archivera la version validée et exigera une "
            "nouvelle validation."
        )
    logger.warning(
        "[generation] Bulletin validé %s (%02d/%d) régénéré par %s (%s) : "
        "version archivée, statut remis à brouillon.",
        existing.get("id"),
        cmd.month,
        cmd.year,
        cmd.requested_by or "inconnu",
        cmd.requested_by_name or "nom inconnu",
    )
    return existing


# `en_sortie` : départ créé, pas encore clos. Sans lui, « Générer le bulletin
# de sortie », proposé juste après « Créer le départ », était refusé (02/10).
_STATUTS_PARTIS = ("parti", "sorti", "inactif", "en_sortie")


def _sortie_dans_ou_apres_le_mois(employee: dict[str, Any], year: int, month: int) -> bool:
    brut = employee.get("exit_last_working_day") or employee.get("contract_end_date")
    if not brut:
        return False
    return str(brut)[:10] >= f"{year:04d}-{month:02d}-01"


def _raison_de_blocage_du_salarie(
    employee: dict[str, Any], year: int, month: int
) -> str | None:
    """Un parti garde le droit à son dernier bulletin.

    « Ce collaborateur n'est pas actif » refusait le solde de tout compte de
    salarié 086, sorti le 24/07 (retour Gaëlle 12/09). Si la sortie est datée dans
    le mois demandé ou après, seule la complétude de la fiche compte ; la
    garde de période, juste derrière, refuse toujours les mois postérieurs à
    la sortie. Sans date de sortie, le refus de statut reste entier.
    """
    statut = str(employee.get("employment_status") or "actif").lower()
    if statut in _STATUTS_PARTIS and _sortie_dans_ou_apres_le_mois(employee, year, month):
        manquants = missing_payslip_fields(employee)
        if manquants:
            return (
                "Impossible de générer un bulletin : fiche paie incomplète. "
                f"Manque : {', '.join(manquants)}."
            )
        return None
    return payroll_block_reason(employee)


def _idcc_du_salarie(
    employee: dict[str, Any], a_la_date: date | None = None
) -> str | None:
    """La convention du salarié (fiche, puis société en vigueur à la date), sinon
    celle que porte sa classification reprise de la DSN."""
    try:
        idcc = resolve_employee_idcc(
            employee, {"id": employee.get("company_id")}, a_la_date=a_la_date
        )
    except Exception:  # noqa: BLE001 — lecture du catalogue ; la classification reste
        logger.warning("Convention de l'employé %s illisible.", employee.get("id"), exc_info=True)
        idcc = None
    return idcc or idcc_de_la_classification(employee) or None


def _alertes_d_entree(employee: dict[str, Any], year: int, month: int) -> list[dict[str, Any]]:
    """Ce que la fiche oublie et que le bulletin doit dire, sans s'arrêter.

    Prévoyance que la loi impose (cadres : ANI du 17/11/2017 ; non-cadres de la
    plasturgie après trois mois : accord du 29/10/2014). Un refus jusqu'au
    11/11/2026 ; Elsa (R109, R111) : un salarié multi-employeurs peut être couvert
    ailleurs, la RH tranche. Le bulletin se calcule sans ligne et porte l'alerte.
    """
    alertes: list[dict[str, Any]] = []
    from app.shared.infrastructure.conge_parental import jours_neutralises_du_salarie
    from app.shared.seniority_reference import depart_de_l_anciennete

    prevoyance = prevoyance_manquante(
        {
            **employee,
            "jours_anciennete_neutralises": lambda: jours_neutralises_du_salarie(
                employee.get("id"),
                dernier_jour_du_mois(year, month),
                supabase,
                depart_de_l_anciennete(employee),
            ),
        },
        idcc=lambda: _idcc_du_salarie(employee, dernier_jour_du_mois(year, month)),
        fin_du_mois=dernier_jour_du_mois(year, month),
    )
    if prevoyance is None:
        # Sans prévoyance alors qu'une formule de sa catégorie existe (04/12/2026).
        from app.modules.prevoyance_formules.application.d_office import (
            lecteur_de_la_formule,
        )

        prevoyance = formule_non_attribuee(employee, lecteur_de_la_formule(employee))
    if prevoyance is None:
        # Cochée sans ligne : barème national (non-cadre) ou rien (statut cadre), dit.
        prevoyance = cochee_sans_ligne(employee)
    if prevoyance:
        logger.info(
            "[generation] Alerte %s pour l'employé %s (%02d/%d).",
            prevoyance.code,
            employee.get("id"),
            month,
            year,
        )
        alertes.append(prevoyance.alerte_du_bulletin())
    # Mutuelle absente sans dispense (R113) : la même phrase que la DSN. Un
    # salarié couvert par la mutuelle de son conjoint a sa dispense à poser.
    specificites = employee.get("specificites_paie")
    mutuelle = alerte_mutuelle(
        specificites.get("mutuelle") if isinstance(specificites, dict) else None,
        employee.get("contract_type"),
        year,
        month,
    )
    if mutuelle:
        alertes.append(
            {
                "code": CODE_ALERTE_MUTUELLE,
                "severity": "warning",
                "critique": False,
                "message": mutuelle[0].upper() + mutuelle[1:],
            }
        )
    return alertes


def salarie_generable(
    employee_id: str, year: int, month: int, contract_period_id: str | None = None
) -> dict[str, Any]:
    """Le salarié, si son bulletin du mois peut être (re)calculé ; lève sinon.

    Ces refus d'entrée valent aussi pour une correction : elle les oppose avant
    d'écrire la moindre variable du mois. `contract_period_id` : le bulletin du
    contrat rangé d'un mois partagé, calculé sur sa fiche rangée [D3].
    """
    employee = _employee_repository.get_by_id_only(employee_id)
    if not employee:
        raise PayslipNotFoundError("Employé non trouvé.")
    employee = enrich_employee_with_exit_context(employee)
    # Un mois d'un contrat rangé par « Nouveau contrat » : la fiche de ce contrat [D4].
    try:
        employee = fiche_du_mois(employee, year, month, contract_period_id)
    except ValueError as exc:
        raise PayslipBadRequestError(str(exc)) from exc
    if not employee.get("exit_last_working_day"):
        # Départ clôturé : `current_exit_id` est effacé, la sortie se lit sur
        # le départ du contrat en cours [D3].
        sortie = sortie_du_contrat_en_cours(employee)
        if sortie:
            employee = {**employee, "exit_last_working_day": sortie}
    block_reason = _raison_de_blocage_du_salarie(employee, year, month)
    if block_reason:
        raise PayslipBadRequestError(block_reason)
    period_block_reason = payslip_employment_period_block_reason(employee, year, month)
    if period_block_reason:
        raise PayslipBadRequestError(period_block_reason)
    # Reprise de paie : un mois payé par le logiciel précédent est importé, pas
    # recalculé. Le refus est ici, côté serveur, jamais dans les générateurs.
    bascule_block_reason = raison_de_blocage_avant_bascule(
        employee.get("company_id"), year, month
    )
    if bascule_block_reason:
        raise PayslipBadRequestError(bascule_block_reason)
    # La prévoyance que la loi impose n'arrête plus le bulletin (11/11/2026,
    # R109 et R111) : `_alertes_d_entree` la signale sur le bulletin.
    # Ce que le bulletin du mois a retenu (prêts…) doit pouvoir être défait avant
    # d'être refait : sinon, refus ici, avant la moindre écriture.
    if contract_period_id:
        effets.refuser_si_effets_non_defaisables(
            employee_id, year, month, contract_period_id=contract_period_id
        )
    else:
        effets.refuser_si_effets_non_defaisables(employee_id, year, month)
    return employee


def generate_payslip(cmd: GeneratePayslipInput) -> GeneratePayslipResult:
    """
    Génère un bulletin pour un employé / période.
    Logique applicative : récupère le statut employé (via port), choisit forfait jour ou heures,
    délègue au provider (services legacy).

    Gardes (lot 3 — génération sûre), côté serveur, jamais dans les générateurs :
    - prévoyance que la loi impose absente de la fiche → alerte sur le
      bulletin, plus de refus depuis le 11/11/2026 (`_alertes_d_entree`) ;
    - heures saisies un jour d'arrêt ou d'absence non travaillée →
      PayslipHeuresSurArretError (422), sans forçage possible ;
    - jour marqué « absent » à l'import sans type → PayslipAbsentATyperError
      (422), sans forçage possible ;
    - jours pointés sans aucune heure prévue → PayslipPlanningAPoserError
      (422), sans forçage possible ;
    - calendrier du mois `a_saisir` → PayslipCalendarIncompleteError (422),
      sauf `force_calendrier_incomplet` explicite (tracé, warning en réponse).

    Lectures partagées (lot 43) : une même lecture ne part qu'une fois tant que
    rien n'est écrit ; chaque écriture part et vide la mémoire.
    """
    from app.core.lecture_seule import lectures_partagees

    with lectures_partagees():
        employee = salarie_generable(
            cmd.employee_id, cmd.year, cmd.month, cmd.contract_period_id
        )
        _prolonger_le_planning(employee, cmd.year, cmd.month)

        # Une seule génération à la fois pour ce salarié et ce mois : tout ce qui
        # écrit (archive, calcul, bulletin, cumuls) se fait sous le verrou.
        # Attend quelques secondes un enregistrement de calendrier en cours
        # (il tient aussi ce verrou), au lieu de refuser aussitôt.
        with verrou_de_generation(
            cmd.employee_id, cmd.year, cmd.month, attente_secondes=ATTENTE_GENERATION_SECONDES
        ):
            return _generer_sous_verrou(cmd, employee)


def _prolonger_le_planning(employee: dict[str, Any], year: int, month: int) -> None:
    """La suite d'un planning permanent s'écrit à la paie : un an d'avance, toujours.

    Avant le calcul : le bulletin lit aussi le mois suivant, et l'écrire après le
    ferait passer aussitôt « à recalculer ». Hors du verrou, et jamais bloquant :
    sans la suite, le bulletin se calcule comme avant.
    """
    if str(employee.get("employment_status") or "actif") != "actif" or not employee.get("company_id"):
        return
    from app.modules.schedules.application.calendar_generation import (
        prolonger_le_planning_permanent,
    )

    try:
        fait = prolonger_le_planning_permanent(
            str(employee["company_id"]), str(employee["id"]), mois_du_bulletin=(year, month)
        )
        if fait["mois"]:
            logger.info("[planning] %s : planning permanent prolongé de %s à %s", employee["id"], fait["mois"][0], fait["mois"][-1])
    except Exception:  # noqa: BLE001 — la suite se fera au prochain bulletin
        logger.exception("[planning] Planning permanent non prolongé pour %s", employee.get("id"))


def _defaire_apres_un_echec(cmd: GeneratePayslipInput) -> None:
    """Génération tombée sans bulletin enregistré : ce qu'elle a déjà écrit hors
    du bulletin (crédit au compteur de modulation, CET du mois) est défait tout
    de suite. Avant, 4,02 h restaient au compteur sans bulletin (Cartol,
    03/12/2026) jusqu'à la génération suivante, qui les défait aussi.

    Un bulletin est là (l'ancien, ou le nouveau enregistré avant l'erreur) : on
    n'y touche pas, la génération suivante défait et refait tout. Le contrat
    rangé d'un mois partagé [D3] ne défait jamais le CET ni la modulation."""
    if cmd.contract_period_id:
        return
    try:
        if effets._bulletin_du_mois(cmd.employee_id, cmd.year, cmd.month):
            return
        effets.defaire_effets_du_bulletin(
            cmd.employee_id, cmd.year, cmd.month, payslip_id=None
        )
    except Exception:  # l'erreur de la génération reste celle qu'on rend
        logger.exception(
            "[generation] Effets d'une génération tombée non défaits (%s %02d/%d) : "
            "la génération suivante les défera.",
            cmd.employee_id,
            cmd.month,
            cmd.year,
        )


def _generer_sous_verrou(
    cmd: GeneratePayslipInput, employee: dict[str, Any]
) -> GeneratePayslipResult:
    """Suite de `generate_payslip`, une fois les refus d'entrée passés et le verrou pris."""
    periode = _periode_a_saisir(employee, cmd.year, cmd.month)
    # D'abord le refus sans forçage : une génération forcée pour un calendrier
    # incomplet ne doit pas s'arrêter ensuite sur lui.
    _check_heures_sur_jour_d_arret(employee, periode)
    _check_absents_a_typer(employee, periode)
    _check_planning_a_poser(employee, periode)
    calendar_warning = _check_calendar_guard(employee, cmd, periode)
    bulletin_existant = _check_validated_guard(cmd)
    _check_contrat_du_bulletin(employee, cmd, bulletin_existant)
    if bulletin_existant:
        _archive_before_regeneration(bulletin_existant, cmd)
    # Échéance de prêt, avance, CET, modulation : ce que l'ancien calcul a écrit
    # est défait, le nouveau le refait une seule fois.
    payslip_id = str(bulletin_existant["id"]) if bulletin_existant else None
    if cmd.contract_period_id:
        effets.defaire_effets_du_bulletin(
            cmd.employee_id,
            cmd.year,
            cmd.month,
            payslip_id=payslip_id,
            contract_period_id=cmd.contract_period_id,
        )
    else:
        effets.defaire_effets_du_bulletin(
            cmd.employee_id, cmd.year, cmd.month, payslip_id=payslip_id
        )
    validated_existing = (
        bulletin_existant
        if (bulletin_existant or {}).get("status") == "valide"
        else None
    )

    statut = employee_statut_reader.get_employee_statut(cmd.employee_id)
    depart_a_zero = _depart_a_zero(cmd, bulletin_existant)
    extra: dict[str, Any] = {"depart_a_zero": depart_a_zero} if depart_a_zero else {}
    if cmd.contract_period_id:
        extra["contract_period_id"] = cmd.contract_period_id
    alertes_fiche = _alertes_d_entree(employee, cmd.year, cmd.month)
    try:
        with alertes_d_entree(alertes_fiche):
            if is_forfait_jour(statut):
                result = payslip_generator_provider.generate_forfait(
                    employee_id=cmd.employee_id,
                    year=cmd.year,
                    month=cmd.month,
                    **extra,
                )
            else:
                result = payslip_generator_provider.generate_heures(
                    employee_id=cmd.employee_id,
                    year=cmd.year,
                    month=cmd.month,
                    **extra,
                )
    except Exception:
        _defaire_apres_un_echec(cmd)
        raise

    # Lot 3 : plus AUCUNE notification à la génération — le salarié n'est
    # prévenu qu'à la VALIDATION du bulletin (comparison_service), une fois.

    if bulletin_existant and str(result.get("status") or "") == "success":
        _apres_regeneration(bulletin_existant)
    if str(result.get("status") or "") == "success":
        _signaler_documents_de_sortie(employee, cmd.year, cmd.month)

    warnings: list[Any] = list(result.get("warnings") or [])
    if str(result.get("status") or "") == "success" and result.get("payslip_id"):
        warnings.extend(_alertes_de_coherence(str(result["payslip_id"])))
    if calendar_warning:
        warnings.append(calendar_warning)
        if str(result.get("status") or "") == "success":
            _conserver_avertissements_forces(result.get("payslip_id"), [calendar_warning])
    if validated_existing and str(result.get("status") or "") == "success":
        _reset_payslip_flags_after_regeneration(str(validated_existing["id"]))
        warnings.append(
            {
                "code": "bulletin_valide_regenere",
                "message": (
                    f"Le bulletin validé de {cmd.month:02d}/{cmd.year} a été "
                    "régénéré : ancienne version archivée, nouvelle version en "
                    "brouillon à revalider."
                ),
            }
        )

    # Les cumuls de ce mois ont pu changer : le mois suivant qui en part est
    # nommé (brouillon, recalculé dans le même geste par l'écran) ou signalé
    # (validé, jamais recalculé sans la RH).
    # Le bulletin d'un contrat rangé n'a pas de mois suivant : celui-ci part de
    # cumuls vides, premier mois du contrat de la fiche [D3].
    suite = None
    if str(result.get("status") or "") == "success" and not cmd.contract_period_id:
        mois_suivant = mois_suivant_a_recalculer(cmd.employee_id, cmd.year, cmd.month)
        if mois_suivant and mois_suivant.valide:
            warnings.append(
                {
                    "code": CODE_MOIS_SUIVANT_VALIDE,
                    "severity": "info",
                    "message": phrase_mois_suivant_valide(
                        mois_suivant.year,
                        mois_suivant.month,
                        compteur_seul=mois_suivant.compteur_seul,
                    ),
                }
            )
        elif mois_suivant:
            suite = mois_suivant.en_reponse()

    return GeneratePayslipResult(
        status=result["status"],
        message=result["message"],
        download_url=result["download_url"],
        payslip_id=result.get("payslip_id"),
        warnings=warnings or None,
        salaire_brut=result.get("salaire_brut"),
        net_a_payer=result.get("net_a_payer"),
        heures_sup=result.get("heures_sup"),
        mois_suivant_a_recalculer=suite,
    )


def _alertes_de_coherence(payslip_id: str) -> list[dict[str, Any]]:
    """La revue relit le bulletin qu'on vient d'écrire : un écart se voit tout de suite.

    Une aide : si la lecture échoue, la génération reste un succès, et la
    validation repassera par la même règle.
    """
    try:
        lu = (
            supabase.table("payslips")
            .select("payslip_data")
            .eq("id", payslip_id)
            .maybe_single()
            .execute()
        )
        donnees = lu.data.get("payslip_data") if lu and lu.data else None
        return [
            {"code": f"revue_{alerte.rule_id}", "message": alerte.message}
            for alerte in anomalies_critiques_actives(donnees)
        ]
    except Exception:  # noqa: BLE001 — une aide, jamais un échec de la génération
        logger.warning("Revue du bulletin %s illisible après génération.", payslip_id, exc_info=True)
        return []


def _fetch_payslip_status(
    payslip_id: str, *, avec_historique: bool = False
) -> dict[str, Any] | None:
    """Statut et origine du bulletin, pour les gardes qui n'ont que son id.

    `origine` vient de la migration de reprise (20260917090000). Tant qu'elle
    n'est pas appliquée partout, demander la colonne ferait échouer la lecture,
    donc la suppression et l'édition d'un bulletin : on retombe alors sur le
    statut seul, et la garde des bulletins importés ne s'applique simplement
    pas — la bascule de la société, elle, refuse déjà de les recalculer.
    """
    historique = ", edit_history" if avec_historique else ""
    for colonnes in (
        f"id, status, origine, contract_period_id{historique}",
        f"id, status{historique}",
    ):
        try:
            r = (
                supabase.table("payslips")
                .select(colonnes)
                .eq("id", payslip_id)
                .maybe_single()
                .execute()
            )
        except Exception as exc:  # noqa: BLE001 — colonne absente : on réessaie sans
            if "origine" not in colonnes:
                raise
            logger.warning(
                "Colonne payslips.origine absente (migration de reprise non appliquée) : "
                "lecture du statut seul. %s",
                exc,
            )
            continue
        return r.data if r and r.data else None
    return None


MESSAGE_BULLETIN_IMPORTE = (
    "Ce bulletin a été payé par le logiciel précédent et repris tel quel : il ne se "
    "modifie pas, ne se supprime pas et ne se recalcule pas."
)


def _refuser_si_importe(payslip_id: str) -> None:
    """Un bulletin repris à la bascule (origine « importe ») est intouchable : il ne
    pourrait pas être recalculé, et sa chaîne de cumuls fait foi."""
    existing = _fetch_payslip_status(payslip_id)
    if existing and str(existing.get("origine") or "") == "importe":
        raise PayslipBadRequestError(MESSAGE_BULLETIN_IMPORTE)


MESSAGE_BULLETIN_DEJA_REMIS = (
    "Le salarié a déjà reçu ce bulletin : il ne se supprime pas, la version remise doit rester. "
    "Corrigez-le, puis validez-le de nouveau."
)


def delete_payslip(payslip_id: str) -> bool:
    """
    Supprime un bulletin (BDD + storage) et déclenche recalc COR.

    Lot 3 : un bulletin VALIDÉ ne se supprime pas — sinon delete+regen
    contourne l'archive de la régénération forcée. Le protocole : régénérer
    en forçant (qui archive et repasse en brouillon), puis supprimer.

    Faux si le bulletin n'existait déjà plus (supprimé depuis un autre écran).
    """
    _refuser_si_importe(payslip_id)
    existing = _fetch_payslip_status(payslip_id, avec_historique=True)
    if existing is None:
        return False
    if existing.get("status") == "valide":
        raise PayslipValidatedError(
            "Ce bulletin est validé : il ne peut pas être supprimé directement. "
            "Ouvrez-le et cliquez sur « Débloquer » : il repasse en brouillon, que vous "
            "pouvez alors supprimer si le salarié ne l'a pas encore reçu."
        )
    if any(version_remise(e) for e in existing.get("edit_history") or []):
        raise PayslipBadRequestError(MESSAGE_BULLETIN_DEJA_REMIS)
    if existing.get("contract_period_id"):
        # Supprimé, l'écran ne saurait pas le régénérer : il n'a pas de ligne à
        # lui dans la paie du mois, seulement sous le salarié [D3].
        raise PayslipBadRequestError(
            "Ce bulletin est celui du contrat précédent, dans un mois à deux contrats : "
            "il ne se supprime pas. Régénérez-le ou corrigez-le depuis cette page."
        )
    # L'échéance de prêt redevient due, l'avance se rouvre, les dépôts CET et les
    # heures créditées en modulation reviennent : le bulletin n'existera plus.
    effets.defaire_avant_suppression(payslip_id)
    from app.modules.payslips.infrastructure.repository import payslip_repository

    return payslip_repository.delete(payslip_id)


def _set_payslip_status_brouillon(payslip_id: str) -> None:
    """Repasse un bulletin en brouillon (contenu modifié → revalidation)."""
    supabase.table("payslips").update({"status": "brouillon"}).eq(
        "id", payslip_id
    ).execute()
