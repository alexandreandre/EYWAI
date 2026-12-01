"""Messages utilisateur (français) pour l'import DSN."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from fastapi import HTTPException

from app.modules.employees.application.dto import EmployeeCreateValidationError


def _mask_nir(nir: Optional[str]) -> str:
    if not nir:
        return "—"
    s = str(nir).strip()
    if len(s) <= 4:
        return s
    return f"…{s[-4:]}"


def _employee_display_name(
    *,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    label: Optional[str] = None,
) -> str:
    name = f"{first_name or ''} {last_name or ''}".strip()
    return name or label or "Ce salarié"


def build_issue(
    code: str,
    message: str,
    *,
    hint: Optional[str] = None,
    severity: str = "error",
    source_ref: Optional[str] = None,
    item_label: Optional[str] = None,
    meta: Optional[Dict[str, Any]] = None,
    issue_type: Optional[str] = None,
) -> Dict[str, Any]:
    """Fabrique une issue structurée (anomalie preview ou erreur commit)."""
    return {
        "code": code,
        "type": issue_type or code,
        "message": message,
        "hint": hint,
        "severity": severity,
        "source_ref": source_ref,
        "item_label": item_label,
        "meta": meta or {},
    }


def build_anomaly(
    code: str,
    message: str,
    *,
    hint: Optional[str] = None,
    severity: str = "warning",
    source_ref: Optional[str] = None,
    meta: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return build_issue(
        code,
        message,
        hint=hint,
        severity=severity,
        source_ref=source_ref,
        meta=meta,
        issue_type=code,
    )


def employee_other_company_anomaly(
    *,
    source_ref: str,
    employee_name: str,
    nir: Optional[str],
    target_company_name: str,
    existing_company_name: str,
) -> Dict[str, Any]:
    return build_anomaly(
        "employee_other_company",
        (
            f"{employee_name} (NIR {_mask_nir(nir)}) est déjà enregistré "
            f"chez {existing_company_name}, pas dans {target_company_name}."
        ),
        hint=(
            "Aucune action requise : ce salarié sera ignoré à la création ; "
            "ses cumuls seront ajoutés sur sa fiche existante. "
            "Corrigez le rattachement entreprise uniquement si la fiche est au mauvais endroit."
        ),
        severity="warning",
        source_ref=source_ref,
        meta={
            "existing_company_name": existing_company_name,
            "target_company_name": target_company_name,
            "nir": nir,
        },
    )


def target_siret_missing_anomaly(
    *,
    target_company_name: str,
    dsn_siret: str,
) -> Dict[str, Any]:
    return build_anomaly(
        "target_siret_missing",
        (
            f"La fiche {target_company_name} n'a pas de SIRET renseigné ; "
            f"l'import utilise le SIRET de la DSN ({dsn_siret})."
        ),
        hint="Renseignez le SIRET sur la fiche entreprise pour éviter les confusions futures.",
        severity="warning",
        meta={"dsn_siret": dsn_siret, "target_company_name": target_company_name},
    )


def workforce_reconciliation_summary_anomaly(
    *,
    company_name: str,
    gap_count: int,
    period: Optional[str],
    gap_counts_by_type: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    period_label = f" ({period})" if period else ""
    counts = gap_counts_by_type or {}
    parts: List[str] = []
    if counts.get("new_hire_not_in_dsn"):
        n = counts["new_hire_not_in_dsn"]
        parts.append(f"{n} embauche(s) récente(s)")
    if counts.get("missing_from_dsn"):
        n = counts["missing_from_dsn"]
        parts.append(f"{n} départ(s) probable(s)")
    if counts.get("contract_end_in_dsn"):
        n = counts["contract_end_in_dsn"]
        parts.append(f"{n} fin(s) de contrat DSN")
    breakdown = f" — {', '.join(parts)}" if parts else ""
    return build_anomaly(
        "workforce_reconciliation_required",
        (
            f"{gap_count} écart(s) effectif(s) détecté(s) chez {company_name}{period_label}{breakdown}. "
            "Une décision est requise avant validation."
        ),
        hint=(
            "Embauches récentes : confirmez l'écart attendu. "
            "Départs probables : clôture rapide, parcours départ complet, ou ignorer avec motif."
        ),
        severity="warning",
        meta={"gap_count": gap_count, "period": period, "gap_counts_by_type": counts},
    )


def employee_workforce_gap_anomaly(*, gap: Dict[str, Any]) -> Dict[str, Any]:
    gap_type = gap.get("gap_type")
    name = gap.get("employee_name") or "Salarié"
    employee_id = gap.get("employee_id")
    period = gap.get("period")
    period_label = f" ({period})" if period else " du mois"
    if gap_type == "new_hire_not_in_dsn":
        hire = gap.get("hire_date") or "—"
        message = (
            f"{name} (NIR {gap.get('nir_masked', '—')}) : embauche récente "
            f"({hire}) absente de la DSN{period_label}."
        )
        hint = (
            "Normal si la première paie n'est pas encore dans ce fichier DSN. "
            "Confirmez l'embauche récente pour poursuivre l'import."
        )
        code = "employee_new_hire_not_in_dsn"
    elif gap_type == "missing_from_dsn":
        message = (
            f"{name} (NIR {gap.get('nir_masked', '—')}) est actif en base "
            f"mais absent de la DSN{period_label}."
        )
        hint = (
            "Le salarié était en poste ce mois-là et est peut-être sorti des effectifs. "
            "Clôturez le départ, ignorez si la DSN est incomplète, ou supprimez la fiche "
            "si elle a été créée par erreur."
        )
        code = "employee_missing_from_dsn"
    else:
        end = gap.get("contract_end_date") or gap.get("suggested_last_working_day") or "—"
        message = (
            f"{name} : fin de contrat {end} détectée dans la DSN "
            "mais le salarié est encore actif en base."
        )
        hint = "Clôturez le départ ou ouvrez le parcours départ complet."
        code = "employee_contract_end_in_dsn"
    return build_anomaly(
        code,
        message,
        hint=hint,
        severity="warning",
        source_ref=f"gap:{employee_id}" if employee_id else None,
        meta={"gap": gap},
    )


_SITUATION_LABELS = {
    "prolonged_absence": "absence prolongée",
    "post_exit_payment": "versement postérieur au départ",
    "likely_departure": "sortie probable",
}


def employee_dsn_situation_advisory(*, advisory: Dict[str, Any]) -> Dict[str, Any]:
    """Anomalie informative (non bloquante) : situation salarié détectée avant paie."""
    name = advisory.get("employee_name") or "Salarié"
    situation = str(advisory.get("situation") or "")
    label = _SITUATION_LABELS.get(situation, situation or "situation à vérifier")
    reco = advisory.get("recommendation") or ""
    employee_id = advisory.get("employee_id")
    message = f"{name} : {label} détectée avant paie. {reco}".strip()
    return build_anomaly(
        "employee_dsn_situation_advisory",
        message,
        hint="Recommandation informative — vérifiez la situation avant de générer la paie.",
        severity="warning",
        source_ref=f"situation:{employee_id}" if employee_id else None,
        meta={"advisory": advisory},
    )


def parse_warning_anomaly(message: str) -> Dict[str, Any]:
    return build_anomaly("parse_warning", message, severity="warning")


#: « Sans convention » en DSN (9999) et valeurs vides : rien à rattacher, rien à dire.
IDCC_SANS_CONVENTION = frozenset({"", "0000", "9998", "9999"})


def convention_inconnue_anomaly(idcc: str) -> Dict[str, Any]:
    """La DSN déclare une convention que Martine ne sait pas appliquer (relecture du 01/12).

    Avant, la validation l'ignorait en silence (une ligne de journal du serveur) :
    l'écran annonçait pourtant « sa convention collective »."""
    return build_anomaly(
        "convention_inconnue",
        (
            f"Convention collective IDCC {idcc} : Martine ne la connaît pas encore. "
            "La société et ses salariés seront importés sans convention, et la paie "
            "n'appliquerait que le Code du travail (minima, ancienneté, maintien de "
            "salaire et prévoyance de la branche absents)."
        ),
        hint="Ne lancez pas la paie de cette société avant que l'équipe Martine ait ajouté la convention.",
        severity="warning",
        meta={"idcc": idcc},
    )


def absence_non_reprise_anomaly(non_reprise: Dict[str, Any]) -> Dict[str, Any]:
    """Absences déclarées dans la DSN que l'import ne crée pas (motif sans équivalent)."""
    nombre = int(non_reprise.get("nombre") or 0)
    bloc = str(non_reprise.get("bloc") or "")
    nature, accord = ("arrêt", "importé") if bloc.endswith(".60") else ("suspension", "importée")
    pluriel_s = "s" if nombre > 1 else ""
    consigne = non_reprise.get("consigne")
    raison = (
        "la DSN ne dit pas tout ce qu'il faut pour les créer."
        if consigne
        else "Martine n'a pas de type d'absence qui lui corresponde."
    )
    return build_anomaly(
        "absence_non_reprise",
        (
            f"{nombre} {nature}{pluriel_s} « {non_reprise.get('libelle')} » "
            f"(motif {non_reprise.get('motif')}, bloc {bloc}) non {accord}{pluriel_s} : "
            f"{raison}"
        ),
        hint=consigne
        or "Saisissez ces absences à la main dans le module Absences si la paie doit en tenir compte.",
        severity="warning",
        meta=dict(non_reprise),
    )


def psc_warning_anomaly(*, source_ref: str, message: str, employee_label: str) -> Dict[str, Any]:
    return build_anomaly(
        "psc_warning",
        f"{employee_label} : {message}",
        hint="Vérifiez les affiliations mutuelle / prévoyance sur la fiche salarié après import.",
        severity="warning",
        source_ref=source_ref,
    )


def cumul_skipped_after_employee_error_issue(
    *,
    source_ref: str = "",
    item_label: Optional[str] = None,
    nir: Optional[str] = None,
) -> Dict[str, Any]:
    """Avertissement non bloquant : cumul ignoré car la fiche salarié a échoué avant."""
    return build_issue(
        "cumul_skipped_employee_failed",
        f"Cumuls ignorés : la fiche salarié liée au NIR {_mask_nir(nir)} n'a pas été enregistrée.",
        hint="Corrigez d'abord l'erreur de création du salarié, puis relancez l'import.",
        severity="warning",
        source_ref=source_ref or None,
        item_label=item_label,
        meta={"nir": nir},
    )


def _parse_runtime_message(msg: str) -> Optional[Dict[str, Any]]:
    m = re.match(
        r"NIR (.+) déjà enregistré chez (.+) — ignorez ce salarié",
        msg,
    )
    if m:
        nir, company = m.group(1), m.group(2)
        return build_issue(
            "employee_cross_company",
            f"Ce NIR ({_mask_nir(nir)}) est déjà enregistré chez {company}.",
            hint="Passez l'action du salarié sur « Ignorer » ou corrigez sa fiche entreprise avant de forcer la création.",
            severity="error",
            meta={"nir": nir, "existing_company_name": company},
        )

    m = re.match(r"Salarié NIR (.+) introuvable pour cumuls", msg)
    if m:
        nir = m.group(1)
        return build_issue(
            "employee_not_found_cumul",
            f"Impossible d'enregistrer les cumuls : aucun salarié trouvé pour le NIR {_mask_nir(nir)}.",
            hint="Vérifiez que le salarié est bien importé ou ignoré correctement avant les cumuls du mois.",
            severity="error",
            meta={"nir": nir},
        )

    m = re.match(r"Entreprise (.+) introuvable pour cumuls", msg)
    if m:
        siret = m.group(1)
        return build_issue(
            "establishment_not_found",
            f"L'établissement {siret} est introuvable pour l'enregistrement des cumuls.",
            hint="Vérifiez le rattachement entreprise ou importez d'abord l'établissement de la DSN.",
            severity="error",
            meta={"siret": siret},
        )

    m = re.match(r"Établissement (.+) introuvable pour le salarié", msg)
    if m:
        siret = m.group(1)
        return build_issue(
            "establishment_not_found",
            f"L'établissement {siret} est introuvable pour l'import du salarié.",
            hint="Importez ou rattachez l'établissement de la DSN à une entreprise existante.",
            severity="error",
            meta={"siret": siret},
        )

    m = re.match(r"Entreprise (.+) introuvable pour IDCC (.+)", msg)
    if m:
        siret, idcc = m.group(1), m.group(2)
        return build_issue(
            "establishment_not_found",
            f"L'établissement {siret} est introuvable pour l'IDCC {idcc}.",
            hint="Importez l'établissement avant d'assigner la convention collective.",
            severity="error",
            meta={"siret": siret, "idcc": idcc},
        )

    if msg == "Création du groupe échouée":
        return build_issue(
            "group_creation_failed",
            "La création du groupe a échoué.",
            hint="Vérifiez le SIREN et réessayez ; contactez le support si le problème persiste.",
            severity="error",
        )

    m = re.match(r"Création entreprise (.+) échouée", msg)
    if m:
        siret = m.group(1)
        return build_issue(
            "company_creation_failed",
            f"La création de l'entreprise {siret} a échoué.",
            hint="Vérifiez le SIRET et rattachez l'import à une entreprise existante si besoin.",
            severity="error",
            meta={"siret": siret},
        )

    if msg == "Impossible de créer le batch d'import":
        return build_issue(
            "batch_creation_failed",
            "Impossible d'enregistrer le lot d'import en base.",
            hint="Vérifiez votre connexion et réessayez. Si le problème persiste, contactez le support.",
            severity="error",
        )

    return None


def _parse_raw_error_message(raw: str) -> Optional[Dict[str, Any]]:
    """Détecte des motifs d'erreur courants dans le texte brut (PostgREST, réseau, etc.)."""
    lower = raw.lower()
    if "check constraint" in lower and "employees_" in lower:
        constraint_match = re.search(r'check constraint "?([^"\'} ]+)"?', raw, re.IGNORECASE)
        constraint = constraint_match.group(1) if constraint_match else None
        if constraint == "employees_salary_payment_method_check":
            message = "La fiche salarié contient un mode de paiement salaire non autorisé."
            hint = "Utilisez l'une des valeurs acceptées : virement, cheque ou especes."
        elif constraint == "employees_employment_status_check":
            message = "La fiche salarié contient un statut RH non autorisé."
            hint = "Utilisez un statut accepté par la base : actif, en_sortie, en_onboarding, parti ou inactif."
        else:
            message = "La fiche salarié contient une valeur refusée par une contrainte de base."
            hint = "Consultez le détail technique pour identifier le champ à corriger dans la preview."
        return build_issue(
            "employee_validation",
            message,
            hint=hint,
            severity="error",
            meta={"constraint": constraint, "technical": raw},
        )
    if "employee_exits_exit_type_check" in raw or (
        "23514" in raw and "fin_periode_essai" in raw
    ):
        return build_issue(
            "exit_type_not_supported",
            "Le type de sortie « fin de période d'essai » n'est pas encore autorisé en base.",
            hint=(
                "Appliquez la migration employee_exits ou clôturez ce départ manuellement "
                "depuis la fiche salarié."
            ),
            severity="error",
            meta={"technical": raw},
        )
    if "processus de sortie" in lower:
        return build_issue(
            "absence_blocked_by_exit",
            "Impossible d'importer cette absence : le salarié est déjà en cours de sortie.",
            hint=(
                "Vérifiez que les sorties DSN du lot ont bien été enregistrées, "
                "ou saisissez l'absence manuellement si elle est antérieure au départ."
            ),
            severity="error",
            meta={"technical": raw},
        )
    if "ssl" in lower or "bad_record_mac" in lower or "readerror" in lower:
        return build_issue(
            "network_error",
            "Connexion interrompue avec le serveur pendant l'import.",
            hint="Réessayez dans quelques instants.",
            severity="error",
            meta={"technical": raw},
        )
    if "n'appartient pas à la même entreprise que l'employé" in lower:
        return build_issue(
            "employee_user_company_mismatch",
            "Le compte utilisateur n'est pas encore rattaché à l'entreprise du salarié.",
            hint=(
                "Réessayez l'import : le profil et l'accès entreprise doivent être créés "
                "avant la fiche salarié."
            ),
            severity="error",
            meta={"technical": raw},
        )
    return None


def is_absence_blocked_by_exit(exc: BaseException) -> bool:
    """Indique si la création d'absence est refusée car le salarié est en sortie."""
    return "processus de sortie" in str(exc).lower()


def absence_alert_issue(
    message: str, *, source_ref: str = "", item_label: Optional[str] = None
) -> Dict[str, Any]:
    """Avertissement non bloquant posé par la reprise d'une absence (congé
    parental : fin anticipée, jours déjà payés, sans solde non requalifié)."""
    return build_issue(
        "absence_import_alert",
        message,
        severity="warning",
        source_ref=source_ref or None,
        item_label=item_label,
    )


def absence_blocked_by_exit_skip_issue(
    *,
    source_ref: str = "",
    item_label: Optional[str] = None,
) -> Dict[str, Any]:
    """Avertissement non bloquant : absence DSN ignorée (salarié déjà en sortie)."""
    return build_issue(
        "absence_blocked_by_exit",
        "Absence DSN ignorée : le salarié est déjà en cours de sortie.",
        hint=(
            "Normal si le départ du lot a déjà été enregistré — "
            "l'absence historique peut être saisie manuellement si nécessaire."
        ),
        severity="warning",
        source_ref=source_ref or None,
        item_label=item_label,
    )


def _parse_api_error(exc: Exception) -> Optional[Dict[str, Any]]:
    raw = str(exc)
    parsed = _parse_raw_error_message(raw)
    if parsed:
        return parsed
    if "employees_nir_key" in raw or (
        "23505" in raw and "nir" in raw.lower()
    ):
        nir_match = re.search(r"\(nir\)=\(([^)]+)\)", raw)
        nir = nir_match.group(1) if nir_match else None
        return build_issue(
            "duplicate_nir",
            (
                f"Ce numéro de sécurité sociale ({_mask_nir(nir)}) est déjà enregistré "
                "dans une autre fiche salarié."
            ),
            hint=(
                "Ignorez ce salarié à l'import s'il existe déjà, ou corrigez son rattachement "
                "entreprise avant de forcer la création."
            ),
            severity="error",
            meta={"nir": nir, "technical": raw},
        )
    return None


def humanize_commit_error(
    exc: Exception,
    *,
    source_ref: str = "",
    item_label: Optional[str] = None,
    context: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Traduit une exception commit en message métier structuré."""
    context = context or {}

    from app.modules.employee_exits.application.dto import EmployeeExitApplicationError

    if isinstance(exc, EmployeeExitApplicationError):
        detail = exc.detail or str(exc)
        if "Transition invalide" in detail:
            return build_issue(
                "exit_transition_invalid",
                "La clôture automatique du départ a échoué (étape de workflow incompatible).",
                hint=detail,
                severity="error",
                source_ref=source_ref or None,
                item_label=item_label,
                meta={"technical": detail},
            )
        return build_issue(
            "exit_error",
            detail,
            severity="error",
            source_ref=source_ref or None,
            item_label=item_label,
            meta={"technical": detail},
        )

    if isinstance(exc, EmployeeCreateValidationError):
        fields = getattr(exc, "field_errors", None) or {}
        detail = "; ".join(f"{k} : {v}" for k, v in fields.items()) if fields else str(exc)
        return build_issue(
            "employee_validation",
            "La fiche salarié n'a pas pu être enregistrée : données invalides.",
            hint=detail or "Corrigez les champs signalés dans la preview puis relancez l'import.",
            severity="error",
            source_ref=source_ref or None,
            item_label=item_label,
            meta={"field_errors": fields, "technical": str(exc)},
        )

    if isinstance(exc, PermissionError) and getattr(exc, "message", None):
        # Refus d'accès d'un import par un RH (`perimetre.ImportRefuse`) : son
        # message est déjà écrit pour l'écran, sans nom d'une autre société.
        return build_issue(
            "acces_refuse",
            str(exc.message),
            severity="error",
            meta={"technical": str(exc)},
        )

    if isinstance(exc, HTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        if "sécurité sociale" in detail.lower() or "nir" in detail.lower():
            return build_issue(
                "duplicate_nir",
                detail,
                hint="Ignorez ce salarié ou corrigez son rattachement entreprise.",
                severity="error",
                source_ref=source_ref or None,
                item_label=item_label,
                meta={"technical": str(exc)},
            )
        return build_issue(
            "employee_validation",
            detail,
            severity="error",
            source_ref=source_ref or None,
            item_label=item_label,
            meta={"technical": str(exc)},
        )

    parsed = _parse_api_error(exc)
    if parsed:
        parsed["source_ref"] = source_ref or parsed.get("source_ref")
        parsed["item_label"] = item_label
        return parsed

    if isinstance(exc, RuntimeError):
        parsed_rt = _parse_runtime_message(str(exc))
        if parsed_rt:
            parsed_rt["source_ref"] = source_ref or parsed_rt.get("source_ref")
            parsed_rt["item_label"] = item_label
            return parsed_rt

    if isinstance(exc, LookupError):
        return build_issue(
            "batch_not_found",
            str(exc) or "Lot d'import introuvable.",
            severity="error",
            meta={"technical": str(exc)},
        )

    if isinstance(exc, ValueError):
        return build_issue(
            "commit_invalid",
            str(exc),
            severity="error",
            meta={"technical": str(exc)},
        )

    technical = str(exc)
    parsed_raw = _parse_raw_error_message(technical)
    if parsed_raw:
        parsed_raw["source_ref"] = source_ref or parsed_raw.get("source_ref")
        parsed_raw["item_label"] = item_label
        return parsed_raw
    return build_issue(
        "unknown",
        "Une erreur inattendue est survenue pendant l'import.",
        hint="Consultez le détail technique ou contactez le support si le problème persiste.",
        severity="error",
        source_ref=source_ref or None,
        item_label=item_label,
        meta={"technical": technical, **context},
    )


def issue_to_legacy_string(issue: Dict[str, Any]) -> str:
    """Format rétrocompatible pour les clients qui lisent errors: string[]."""
    ref = issue.get("source_ref")
    prefix = f"{ref} : " if ref else ""
    msg = issue.get("message") or "Erreur inconnue"
    hint = issue.get("hint")
    if hint:
        return f"{prefix}{msg} — {hint}"
    return f"{prefix}{msg}"
