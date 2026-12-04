"""
Service applicatif saisies et avances.

Orchestration : domain (règles pures) + infrastructure (repositories, queries, providers).
Comportement strictement identique à l'ancien router.
"""
from app.core.logging import get_logger

logger = get_logger("modules.saisies_avances.application.service")

import os
import uuid
from contextlib import ExitStack, contextmanager
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from functools import partial
from typing import Any, Dict, Iterator, List, Optional

from app.modules.payroll.engine.lectures import lire_ou_arreter
from app.modules.payroll.engine.replis import (
    CODE_REPLI_RESTE_DU,
    CODE_REPLI_RETENUES_A_RECALCULER,
    ajouter_repli,
)
from app.modules.payroll.documents.verrou_generation import (
    GenerationDejaEnCours,
    verrou_de_generation,
)
from app.modules.saisies_avances.application.dto import (
    ForbiddenError,
    NotFoundError,
    SaisiesAvancesError,
    UserContext,
    ValidationError,
)
from app.modules.saisies_avances.application.regeneration import CLE_BROUILLONS_MARQUES
from app.modules.saisies_avances.domain import rules as domain_rules
from app.modules.saisies_avances.infrastructure import mappers as infra_mappers
from app.modules.saisies_avances.infrastructure.providers import advance_payment_storage
from app.modules.saisies_avances.infrastructure.enrichment import (
    brouillons_a_partir_du_mois,
    brouillons_du_mois,
    get_existing_repayment,
    marquer_recalcul_en_attente,
    insert_advance_repayment,
    insert_seizure_deduction,
    supprimer_deductions_du_bulletin,
    supprimer_remboursement_d_avance,
)
from app.modules.saisies_avances.infrastructure.queries import (
    avances_versees_restant_dues,
    build_advance_available,
    bulletins_qui_retiennent,
    completer_l_etat_de_l_avance,
    get_accounting_account,
    get_advances_to_repay,
    get_bareme_quotite_saisissable,
    get_payment_with_advance,
    get_proof_file_path,
    get_retenues_sur_le_net_du_mois,
    get_seizures_for_period,
    list_advances_with_employee_and_remaining_to_pay,
    list_salary_advance_repayments_by_payslip,
    list_salary_seizure_deductions_by_payslip,
    list_seizures_with_employee,
    retenues_des_autres_bulletins,
    retenues_des_avances,
    totaliser_les_retenues,
    total_retenu_par_saisie,
)
from app.modules.saisies_avances.infrastructure.repository import (
    advance_payment_repository,
    advance_repository,
    employee_company_provider,
    seizure_repository,
)
from app.modules.saisies_avances.schemas import (
    AdvanceAvailableAmount,
    SeizableAmountCalculation,
)



def resolve_employee_id_for_advance_account(
    user_id: str, company_id: str | None
) -> str | None:
    """Résout employees.id pour un compte collaborateur."""
    if not company_id:
        return None
    from app.modules.employees.infrastructure.queries import (
        resolve_employee_id_for_user_account,
    )

    return resolve_employee_id_for_user_account(str(user_id), str(company_id))


def _resolve_collaborator_advance_employee_id(
    ctx: UserContext, requested_employee_id: str
) -> str:
    """Accepte encore employee_id = auth uid ; enregistre sous employees.id."""
    resolved = resolve_employee_id_for_advance_account(
        str(ctx.user_id), ctx.active_company_id
    )
    if not resolved:
        raise NotFoundError("Profil collaborateur sans employé associé.")
    uid = str(ctx.user_id)
    if str(requested_employee_id) not in (str(resolved), uid):
        raise ForbiddenError(
            "Vous ne pouvez créer une demande d'avance que pour vous-même."
        )
    return str(resolved)


# ----- Requêtes (lecture) -----


def _avec_reste_du(saisies: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Ajoute à chaque saisie qui a un montant total ce qui a déjà été retenu
    (`total_retenu`) et ce qui reste dû (`reste_du`), en une lecture de
    l'historique. Une saisie sans montant total n'est pas touchée."""
    avec_total = [
        str(s["id"])
        for s in saisies
        if isinstance(s, dict) and s.get("montant_total") is not None
    ]
    if not avec_total:
        return saisies
    totaux = total_retenu_par_saisie(avec_total)
    for saisie in saisies:
        if not isinstance(saisie, dict) or saisie.get("montant_total") is None:
            continue
        deja = totaux.get(str(saisie["id"]), Decimal("0"))
        saisie["total_retenu"] = deja
        saisie["reste_du"] = domain_rules.reste_du_de_la_saisie(saisie["montant_total"], deja)
    return saisies


def get_salary_seizures(
    employee_id: Optional[str] = None,
    status: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Liste des saisies avec filtres, enrichie employee_name et reste dû."""
    return _avec_reste_du(list_seizures_with_employee(employee_id=employee_id, status=status))


def get_salary_seizure(seizure_id: str) -> Dict[str, Any]:
    """Détail d'une saisie, avec son reste dû."""
    row = seizure_repository.get_by_id(seizure_id)
    if not row:
        raise NotFoundError("Saisie non trouvée.")
    return _avec_reste_du([row])[0]


def get_employee_salary_seizures(employee_id: str) -> List[Dict[str, Any]]:
    """Saisies d'un employé, avec leur reste dû."""
    return _avec_reste_du(seizure_repository.list_(employee_id=employee_id))


def get_my_salary_advances(employee_id: str) -> List[Dict[str, Any]]:
    """Avances de l'employé (moi)."""
    return advance_repository.list_(employee_id=employee_id)


def get_my_advance_available(
    employee_id: str, advance_type: str = "avance_salaire"
) -> AdvanceAvailableAmount:
    """Montant disponible pour une avance ou un acompte (employé)."""
    today = date.today()
    data = build_advance_available(
        employee_id, today.year, today.month, advance_type=advance_type
    )
    return infra_mappers.to_advance_available_amount(data)


def get_employee_advance_available(
    employee_id: str, year: int, month: int, advance_type: str = "avance_salaire"
) -> AdvanceAvailableAmount:
    """Montant disponible pour une avance ou un acompte (RH / admin)."""
    data = build_advance_available(
        employee_id, year, month, advance_type=advance_type
    )
    return infra_mappers.to_advance_available_amount(data)


def get_salary_advances(
    employee_id: Optional[str] = None,
    status: Optional[str] = None,
    advance_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Liste des avances/acomptes avec filtres, enrichie employee_name et remaining_to_pay."""
    return list_advances_with_employee_and_remaining_to_pay(
        employee_id=employee_id, status=status, advance_type=advance_type
    )


def get_salary_advance(advance_id: str) -> Dict[str, Any]:
    """Détail d'une avance."""
    row = advance_repository.get_by_id(advance_id)
    if not row:
        raise NotFoundError("Avance non trouvée.")
    return row


def get_employee_salary_advances(employee_id: str) -> List[Dict[str, Any]]:
    """Avances d'un employé (pas 'me')."""
    if employee_id == "me":
        raise NotFoundError("Utilisez /employees/me/salary-advances")
    return advance_repository.list_(employee_id=employee_id)


def get_payslip_deductions(payslip_id: str) -> List[Dict[str, Any]]:
    """Prélèvements appliqués sur un bulletin."""
    return list_salary_seizure_deductions_by_payslip(payslip_id)


def get_payslip_advance_repayments(payslip_id: str) -> List[Dict[str, Any]]:
    """Remboursements d'avances appliqués sur un bulletin."""
    return list_salary_advance_repayments_by_payslip(payslip_id)


def get_advance_payments(advance_id: str) -> List[Dict[str, Any]]:
    """Paiements d'une avance."""
    return advance_payment_repository.list_by_advance_id(advance_id)


def calculate_seizable(
    net_salary: Decimal, dependents_count: int = 0
) -> SeizableAmountCalculation:
    """Quotité saisissable d'un net donné, au barème légal du mois en cours.

    `minimum_untouchable` : le solde toujours laissé au salarié (RSA d'une
    personne seule). Le barème légal relève les seuils par personne à charge,
    il ne majore pas le salaire : `adjusted_salary` reste le net.
    """
    today = date.today()
    bareme, _ = domain_rules.resoudre_bareme_quotite(
        get_bareme_quotite_saisissable(), today.year, today.month
    )
    if bareme is None:
        raise ValidationError(
            "Le barème de la quotité saisissable n'est pas chargé : contactez le support."
        )
    seizable = domain_rules.calculate_seizable_amount(net_salary, dependents_count, bareme)
    return infra_mappers.to_seizable_amount_calculation(
        net_salary=net_salary,
        dependents_count=dependents_count,
        adjusted_salary=net_salary,
        seizable_amount=seizable,
        minimum_untouchable=bareme["solde_insaisissable"],
    )


# ----- Commandes (écriture) -----


def create_salary_seizure(seizure_data: Any, created_by_id: Any) -> Dict[str, Any]:
    """Crée une saisie sur salaire."""
    company_id = employee_company_provider.get_company_id(seizure_data.employee_id)
    if not company_id:
        raise NotFoundError("Employé non trouvé.")
    db_data = {
        "company_id": company_id,
        "employee_id": seizure_data.employee_id,
        "type": seizure_data.type,
        "reference_legale": seizure_data.reference_legale,
        "creditor_name": seizure_data.creditor_name,
        "creditor_iban": seizure_data.creditor_iban,
        "amount": float(seizure_data.amount) if seizure_data.amount else None,
        "calculation_mode": seizure_data.calculation_mode,
        "percentage": float(seizure_data.percentage)
        if seizure_data.percentage
        else None,
        "start_date": seizure_data.start_date.isoformat(),
        "end_date": seizure_data.end_date.isoformat()
        if seizure_data.end_date
        else None,
        "priority": seizure_data.priority,
        "document_url": seizure_data.document_url,
        "notes": seizure_data.notes,
        "created_by": created_by_id,
        "status": "active",
    }
    # Personnes à charge : elles relèvent les seuils du barème légal. Écrites
    # seulement quand il y en a, pour qu'une saisie sans personne à charge reste
    # possible avant la migration qui ajoute la colonne.
    if getattr(seizure_data, "dependents_count", 0):
        db_data["dependents_count"] = int(seizure_data.dependents_count)
    # Montant total de la dette : écrit seulement quand il est donné (une
    # saisie sans total court sans fin, comme avant).
    if getattr(seizure_data, "montant_total", None) is not None:
        db_data["montant_total"] = float(seizure_data.montant_total)
    return _avec_reste_du([seizure_repository.create(db_data)])[0]


def update_salary_seizure(seizure_id: str, update_data: Any) -> Dict[str, Any]:
    """Met à jour une saisie."""
    update_dict = update_data.model_dump(exclude_none=True)
    if "amount" in update_dict:
        update_dict["amount"] = float(update_dict["amount"])
    elif "amount" in update_data.model_fields_set and update_data.amount is None:
        # Mensualité vidée (saisie au barème légal) : la quotité du mois.
        update_dict["amount"] = None
    if "percentage" in update_dict:
        update_dict["percentage"] = float(update_dict["percentage"])
    if update_dict.get("end_date"):
        update_dict["end_date"] = update_dict["end_date"].isoformat()
    # Le montant total se vide explicitement (null envoyé) : la saisie court
    # alors sans fin, comme avant.
    if "montant_total" in update_data.model_fields_set:
        total = update_data.montant_total
        update_dict["montant_total"] = None if total is None else float(total)
    row = seizure_repository.update(seizure_id, update_dict)
    if not row:
        raise NotFoundError("Saisie non trouvée.")
    return _avec_reste_du([row])[0]


def delete_salary_seizure(seizure_id: str) -> None:
    """Supprime une saisie."""
    seizure_repository.delete(seizure_id)


#: Motif posé quand la RH accorde plus que le plafond habituel sans en écrire un.
MOTIF_AU_DELA_PAR_LA_RH = "Au-delà du plafond habituel, accordé par la RH"


def _validate_advance_requested_amount(
    employee_id: str,
    requested_amount: Decimal,
    requested_date: date,
    advance_type: str = "avance_salaire",
    net_cap_override: bool = False,
    override_reason: Optional[str] = None,
    par_la_rh: bool = False,
) -> bool:
    """Vérifie que le montant demandé respecte le disponible selon la nature.

    Retourne vrai si le montant dépasse le plafond habituel. Pour la RH, ce n'est
    jamais un refus (périmètre validé par Elsa, R139, 11/11/2026 : « la RH ajuste,
    juste un message d'alerte de la loi ») : l'écran l'avertit avant l'envoi et la
    demande garde la trace du dépassement. Le salarié, lui, reste au plafond.
    """
    if advance_type == "acompte_prime":
        return False

    data = build_advance_available(
        employee_id,
        requested_date.year,
        requested_date.month,
        advance_type=advance_type,
    )
    available = data["available_amount"]
    if par_la_rh:
        return requested_amount > available

    reference_net = data.get("reference_net_salary", Decimal("0"))

    if net_cap_override:
        reason = (override_reason or "").strip()
        if not reason:
            raise ValidationError(
                "Un motif est obligatoire pour un acompte exceptionnel hors plafond."
            )
        if reference_net > 0 and requested_amount > reference_net:
            raise ValidationError(
                "Le montant demandé dépasse le net de référence "
                f"({reference_net:.2f} €)."
            )
        return True

    if requested_amount <= available:
        return False

    max_from_net = data.get("max_advance_from_net", Decimal("0"))
    outstanding = data.get("outstanding_advances", Decimal("0"))
    net_cap_remaining = max(Decimal("0"), max_from_net - outstanding)
    if advance_type == "avance_salaire" and reference_net > 0:
        raise ValidationError(
            "Le montant demandé dépasse le plafond de 50 % du salaire net "
            f"({max_from_net:.2f} €, net de référence : {reference_net:.2f} €)."
        )
    if advance_type == "acompte_salaire" and reference_net > 0 and requested_amount > net_cap_remaining:
        raise ValidationError(
            "Le montant demandé dépasse le plafond de 50 % du salaire net "
            f"({max_from_net:.2f} €, net de référence : {reference_net:.2f} €)."
        )
    raise ValidationError(
        f"Montant demandé supérieur au disponible ({available:.2f} €)"
    )


def create_salary_advance(advance_data: Any, ctx: UserContext) -> Dict[str, Any]:
    """Crée une demande d'avance ou d'acompte (employé ou RH)."""
    advance_type = getattr(advance_data, "advance_type", "avance_salaire") or "avance_salaire"
    deja_verse_le = getattr(advance_data, "deja_verse_le", None)

    if ctx.role == "collaborateur":
        if deja_verse_le is not None:
            raise ForbiddenError("Seul le service RH enregistre le versement d'une avance.")
        if advance_type == "acompte_prime":
            raise ForbiddenError(
                "Seul le service RH peut créer un acompte sur prime."
            )
        employee_id = _resolve_collaborator_advance_employee_id(
            ctx, advance_data.employee_id
        )
    else:
        employee_id = advance_data.employee_id

    if advance_type == "acompte_prime" and not advance_data.prime_label:
        raise ValidationError(
            "Le libellé de la prime est obligatoire pour un acompte sur prime."
        )

    plafond_net_override = bool(getattr(advance_data, "plafond_net_override", False))
    override_reason = getattr(advance_data, "plafond_net_override_reason", None)

    if plafond_net_override and ctx.role == "collaborateur":
        raise ForbiddenError(
            "Seul le service RH peut créer un acompte exceptionnel hors plafond."
        )
    if plafond_net_override and advance_type == "acompte_prime":
        raise ValidationError(
            "Le plafond 50 % ne s'applique pas aux acomptes sur prime."
        )

    company_id = employee_company_provider.get_company_id(employee_id)
    if not company_id:
        raise NotFoundError("Employé non trouvé.")

    par_la_rh = ctx.role != "collaborateur"
    au_dela_du_plafond = _validate_advance_requested_amount(
        employee_id,
        Decimal(str(advance_data.requested_amount)),
        advance_data.requested_date,
        advance_type=advance_type,
        net_cap_override=plafond_net_override,
        override_reason=override_reason,
        par_la_rh=par_la_rh,
    )
    if par_la_rh and au_dela_du_plafond:
        # La trace du dépassement reste sur la demande, avec un motif.
        plafond_net_override = True
        override_reason = (override_reason or "").strip() or MOTIF_AU_DELA_PAR_LA_RH
    is_employee_request = ctx.role == "collaborateur"
    initial_status = domain_rules.initial_advance_status(is_employee_request)

    accounting_account = get_accounting_account(company_id, advance_type)

    db_data = {
        "company_id": company_id,
        "employee_id": employee_id,
        "advance_type": advance_type,
        "accounting_account": accounting_account,
        "requested_amount": float(advance_data.requested_amount),
        "requested_date": advance_data.requested_date.isoformat(),
        "repayment_mode": advance_data.repayment_mode,
        "repayment_months": advance_data.repayment_months,
        "request_comment": advance_data.request_comment,
        "status": initial_status,
        "remaining_amount": 0,
        "plafond_net_override": plafond_net_override,
        "plafond_net_override_reason": (
            override_reason.strip() if plafond_net_override and override_reason else None
        ),
    }
    if advance_type == "acompte_prime":
        db_data["prime_label"] = advance_data.prime_label
        db_data["prime_id"] = advance_data.prime_id
        if advance_data.prime_expected_amount is not None:
            db_data["prime_expected_amount"] = float(advance_data.prime_expected_amount)
    if initial_status == "approved":
        approved_amount = float(advance_data.requested_amount)
        db_data["approved_amount"] = approved_amount
        db_data["remaining_amount"] = (
            0.0 if advance_type == "acompte_prime" else approved_amount
        )
        db_data["approved_by"] = ctx.user_id
        db_data["approved_at"] = datetime.now().isoformat()

    if deja_verse_le is None:
        return advance_repository.create(db_data)
    return _creer_deja_versee(
        db_data,
        deja_verse_le,
        getattr(advance_data, "mode_de_versement", None) or "virement",
        ctx.user_id,
    )


def _brouillons_qui_la_retiendront(employee_id: str, jour: date) -> Dict[str, Any]:
    """Les brouillons qu'un versement de ce jour change (celui de son mois, ou
    le premier d'après si ce mois n'en a pas) : {id : (année, mois)}."""
    return domain_rules.brouillons_qui_la_retiendront(
        brouillons_a_partir_du_mois(employee_id, jour.year, jour.month), jour.year, jour.month
    )


def _creer_deja_versee(
    db_data: Dict[str, Any], jour: date, mode: str, cree_par: Any
) -> Dict[str, Any]:
    """Avance saisie par la RH, déjà versée le `jour` (case « Déjà versé le … ») :
    l'avance « Versée » et son versement, à cette date. Le brouillon du mois du
    versement (ou du premier mois d'après qui en a un) est marqué « recalcul en
    attente » d'abord, sous le verrou de génération de ces mois : il a été
    calculé sans l'avance. Si le versement ne s'écrit pas, l'avance est retirée :
    pas d'avance « Versée » sans versement."""
    employee_id = str(db_data["employee_id"])
    montant = db_data.get("approved_amount") or db_data["requested_amount"]
    avance = {
        **db_data,
        "status": "paid",
        "payment_date": jour.isoformat(),
        "payment_method": mode,
    }

    def lire() -> tuple[Dict[str, Any], set]:
        a_marquer = _brouillons_qui_la_retiendront(employee_id, jour)
        return a_marquer, set(a_marquer.values()) | {(jour.year, jour.month)}

    ids: List[str] = []
    with _relu_sous_verrous(employee_id, lire) as a_marquer:
        marques = _marquer_les_brouillons(avance, a_marquer, "saisie", ids)
        row = advance_repository.create(avance)
        try:
            advance_payment_repository.create(
                {
                    "advance_id": row["id"],
                    "company_id": avance["company_id"],
                    "payment_amount": float(montant),
                    "payment_date": jour.isoformat(),
                    "payment_method": mode,
                    "notes": "Versement enregistré à la saisie de l'avance (déjà versée).",
                    "created_by": cree_par,
                }
            )
        except Exception:
            logger.exception("Versement de l'avance %s non écrit : l'avance est retirée", row.get("id"))
            advance_repository.delete(str(row["id"]))
            raise
    return _avec_les_brouillons_marques(
        _etat_pour_l_ecran(row, domain_rules.phrase_bulletins_a_regenerer(marques)), ids
    )


def approve_salary_advance(advance_id: str, approved_by_id: Any) -> Dict[str, Any]:
    """Approuve une avance (montant approuvé = montant demandé)."""
    advance = advance_repository.get_by_id(advance_id)
    if not advance:
        raise NotFoundError("Avance non trouvée.")
    if advance["status"] != "pending":
        raise ValidationError("Cette avance ne peut plus être approuvée.")

    requested_date_raw = advance.get("requested_date")
    if isinstance(requested_date_raw, str):
        requested_date = date.fromisoformat(requested_date_raw[:10])
    else:
        requested_date = date.today()

    # C'est la RH qui approuve : le plafond habituel l'avertit, sans refus (R139).
    _validate_advance_requested_amount(
        advance["employee_id"],
        Decimal(str(advance["requested_amount"])),
        requested_date,
        advance_type=advance.get("advance_type", "avance_salaire"),
        par_la_rh=True,
    )

    requested_amount = float(advance["requested_amount"])
    advance_type = advance.get("advance_type", "avance_salaire")
    remaining_on_approve = 0.0 if advance_type == "acompte_prime" else requested_amount
    update_dict = {
        "status": "approved",
        "approved_amount": requested_amount,
        "approved_by": approved_by_id,
        "approved_at": datetime.now().isoformat(),
        "remaining_amount": remaining_on_approve,
    }
    if advance.get("repayment_mode"):
        update_dict["repayment_mode"] = advance["repayment_mode"]
    if advance.get("repayment_months"):
        update_dict["repayment_months"] = advance["repayment_months"]
    row = advance_repository.update(advance_id, update_dict)
    if not row:
        raise NotFoundError("Avance non trouvée.")
    return row


#: Refus de « Rejeter » sur une avance déjà accordée : rejeter ne retirait ni
#: ses versements ni ses retenues, et le recalcul d'un bulletin la faisait revivre.
REFUS_REJET_AVANCE_ACCORDEE = (
    "Seule une demande en attente se refuse. Une avance déjà accordée s'annule avec "
    "« Annuler l'avance », qui retire aussi ses versements et ses retenues de brouillon."
)


def reject_salary_advance(advance_id: str, rejection_reason: str) -> Dict[str, Any]:
    """Refuse une demande en attente."""
    advance = advance_repository.get_by_id(advance_id)
    if not advance:
        raise NotFoundError("Avance non trouvée.")
    if advance.get("status") != "pending":
        raise ValidationError(REFUS_REJET_AVANCE_ACCORDEE)
    update_dict = {"status": "rejected", "rejection_reason": rejection_reason}
    row = advance_repository.update(advance_id, update_dict)
    if not row:
        raise NotFoundError("Avance non trouvée.")
    return row


def _au_dela_du_plafond_a_la_correction(
    advance: Dict[str, Any], montant: Decimal, jour: date
) -> Optional[bool]:
    """Le nouveau montant dépasse-t-il le plafond habituel ? None : on ne sait
    pas (acompte sur prime, lecture impossible), la trace ne bouge pas.

    L'avance versée compte déjà dans l'encours du salarié : on la retire, pour
    ne pas la comparer à elle-même."""
    advance_type = advance.get("advance_type") or "avance_salaire"
    if advance_type == "acompte_prime":
        return None
    try:
        data = build_advance_available(
            advance["employee_id"], jour.year, jour.month, advance_type=advance_type
        )
    except Exception:  # noqa: BLE001 — une trace en moins, jamais une correction refusée
        logger.warning("Plafond illisible à la correction de l'avance %s", advance.get("id"), exc_info=True)
        return None
    disponible = Decimal(str(data.get("available_amount") or 0))
    if advance.get("status") == "paid":
        disponible += max(Decimal("0"), Decimal(str(advance.get("remaining_amount") or 0)))
    return montant > disponible


def _etat_pour_l_ecran(
    row: Dict[str, Any], a_regenerer: Optional[str]
) -> Dict[str, Any]:
    """L'avance telle que l'écran la lit, relue avec ses versements et retenues."""
    advance_id = str(row["id"])
    try:
        versements = advance_payment_repository.list_by_advance_id(advance_id)
        retenues: Optional[List[Dict[str, Any]]] = retenues_des_avances([advance_id])
    except Exception:  # noqa: BLE001 — l'écran relit la liste de toute façon
        logger.warning("Avance %s non relue après correction", advance_id, exc_info=True)
        versements, retenues = [], None
    completer_l_etat_de_l_avance(row, versements, retenues)
    row["a_regenerer"] = a_regenerer
    return row


#: Une génération du bulletin du mois tourne : la corriger en même temps
#: croiserait ses écritures (retenue, reste dû, marque du brouillon).
MESSAGE_GENERATION_EN_COURS = (
    "Un bulletin de ce salarié est en cours de calcul pour un mois concerné par "
    "cette avance : réessayez dans une minute."
)


def _premier_versement(versements: List[Dict[str, Any]]) -> Any:
    dates = sorted(str(v.get("payment_date")) for v in versements if v.get("payment_date"))
    return dates[0] if dates else None


def _marquer_les_brouillons(
    advance: Dict[str, Any],
    brouillons: Dict[str, Any],
    geste: str,
    ids: Optional[List[str]] = None,
) -> List[Any]:
    """Pose « recalcul en attente » sur chaque brouillon concerné, avant toute
    autre écriture : si la suite échoue, aucun ne se valide sans être régénéré.
    Rend les mois effectivement marqués (un bulletin validé entre-temps ne l'est
    pas) ; leurs identifiants vont dans `ids`, pour la régénération (S1b)."""
    if not brouillons:
        return []
    marque = domain_rules.marque_recalcul_en_attente(advance, geste, datetime.now().isoformat())
    marques = []
    for payslip_id, mois in brouillons.items():
        if marquer_recalcul_en_attente(str(payslip_id), marque):
            marques.append(mois)
            if ids is not None:
                ids.append(str(payslip_id))
    return marques


def marquer_les_brouillons_apres_validation(
    employee_id: str, year: int, month: int, payslip_id: str
) -> List[Any]:
    """Le bulletin de (year, month) vient d'être validé. Une avance versée au plus
    tard ce mois-là, qu'il n'a pas retenue, revient au premier mois suivant qui a
    un brouillon calculé par Martine (règle du mois de versement) : si ce
    brouillon ne la retient pas, il est marqué « recalcul en attente » et ne se
    valide pas sans être régénéré. Jamais un bulletin importé ni validé
    (`brouillons_a_partir_du_mois`, `marquer_recalcul_en_attente`). Rend les mois
    marqués."""
    suivant = domain_rules.mois_suivant(year, month)
    brouillons = domain_rules.brouillons_qui_la_retiendront(
        brouillons_a_partir_du_mois(employee_id, *suivant), *suivant
    )
    if not brouillons:
        return []
    marques: List[Any] = []
    for advance in avances_versees_restant_dues(employee_id):
        versement = advance.get("date_de_versement")
        if versement is None or (versement.year, versement.month) > (int(year), int(month)):
            continue
        retenue_par = bulletins_qui_retiennent(str(advance["id"]))
        if str(payslip_id) in retenue_par:
            continue  # le mois validé l'a retenue : les mois suivants le savaient déjà
        a_marquer = {b: m for b, m in brouillons.items() if str(b) not in retenue_par}
        if not a_marquer:
            continue
        geste = domain_rules.geste_valide_sans_la_retenue(year, month)
        with ExitStack() as pile:
            for mois_du_brouillon in sorted(set(a_marquer.values())):
                pile.enter_context(verrou_de_generation(employee_id, *mois_du_brouillon))
            marques.extend(_marquer_les_brouillons(advance, a_marquer, geste))
    return sorted(set(marques))


def _avec_les_brouillons_marques(resultat: Dict[str, Any], ids: List[str]) -> Dict[str, Any]:
    """Les brouillons marqués, pour que la commande les régénère (S1b)."""
    resultat[CLE_BROUILLONS_MARQUES] = list(ids)
    return resultat


def _rendre_les_retenues_de_brouillon(advance_id: str, brouillons: List[Dict[str, Any]]) -> None:
    """Rend à l'avance ce que ses brouillons ont retenu, ligne par ligne, comme le
    recalcul (`annulation.defaire_remboursements_du_bulletin`) : interrompu, le
    reste dû et les lignes restantes se tiennent toujours."""
    for retenue in brouillons:
        avance = advance_repository.get_by_id(advance_id) or {}
        reste = Decimal(str(avance.get("remaining_amount") or 0)) + Decimal(
            str(retenue.get("repayment_amount") or 0)
        )
        advance_repository.update(
            advance_id, {"remaining_amount": float(reste.quantize(Decimal("0.01")))}
        )
        supprimer_remboursement_d_avance(str(retenue["id"]))


@contextmanager
def _relu_sous_verrous(employee_id: str, lire: Any) -> Iterator[Dict[str, Any]]:
    """Lit l'état de l'avance (`lire()` rend l'état et les mois de bulletin
    qu'il touche), prend les verrous de génération de ces mois, puis relit sous
    verrou : c'est cette relecture qui décide (refus, marque, écritures). Si
    elle désigne un mois de plus (une génération a retenu l'avance entre-temps),
    son verrou est pris et on relit encore."""
    with ExitStack() as pile:
        tenus: set = set()
        _etat, mois = lire()  # hors verrou : seulement pour savoir quoi verrouiller
        for _essai in range(3):
            for annee, numero in sorted(set(mois) - tenus):
                try:
                    pile.enter_context(verrou_de_generation(employee_id, annee, numero))
                except GenerationDejaEnCours as exc:
                    raise SaisiesAvancesError(MESSAGE_GENERATION_EN_COURS, status_code=409) from exc
                tenus.add((annee, numero))
            etat, mois = lire()
            if set(mois) <= tenus:
                yield etat
                return
        raise SaisiesAvancesError(MESSAGE_GENERATION_EN_COURS, status_code=409)


def _lire_pour_modifier(advance_id: str, update_data: Any) -> tuple[Dict[str, Any], set]:
    """L'avance, ses retenues et ses versements, et ce que la modification
    écrira ; refus levés ici. Rend aussi les mois des bulletins touchés."""
    advance = advance_repository.get_by_id(advance_id)
    if not advance:
        raise NotFoundError("Avance non trouvée.")
    brouillons, figees = domain_rules.separer_retenues(retenues_des_avances([advance_id]))
    refus = domain_rules.motif_non_modifiable(advance, figees)
    if refus:
        raise ValidationError(refus)

    versements = advance_payment_repository.list_by_advance_id(advance_id)
    montant = getattr(update_data, "requested_amount", None)
    maj, maj_versement, refus = domain_rules.planifier_modification(
        advance,
        versements,
        montant=Decimal(str(montant)) if montant is not None else None,
        date_versement=getattr(update_data, "date_de_versement", None),
        retenu_en_brouillon=sum(
            (Decimal(str(r.get("repayment_amount") or 0)) for r in brouillons), Decimal("0")
        ),
    )
    if refus:
        raise ValidationError(refus)

    # Le jour qui fixe le premier bulletin qui retiendra l'avance.
    jour = (
        date.fromisoformat(maj["requested_date"])
        if "requested_date" in maj
        else domain_rules.date_de_versement_de_l_avance(advance, _premier_versement(versements))
        or date.today()
    )
    a_marquer = {str(r["payslip_id"]): (int(r["year"]), int(r["month"])) for r in brouillons}
    for bulletin in brouillons_du_mois(str(advance["employee_id"]), jour.year, jour.month):
        a_marquer[str(bulletin["id"])] = (jour.year, jour.month)
    etat = {
        "advance": advance,
        "brouillons": brouillons,
        "versements": versements,
        "maj": maj,
        "maj_versement": maj_versement,
        "jour": jour,
        "a_marquer": a_marquer,
    }
    return etat, set(a_marquer.values()) | {(jour.year, jour.month)}


def update_salary_advance(advance_id: str, update_data: Any) -> Dict[str, Any]:
    """Corrige le montant ou la date de versement d'une avance (RH).

    Refusé dès qu'un bulletin validé a retenu l'avance. Les brouillons concernés
    (ceux qui la retiennent, celui du mois où elle sera retenue) sont marqués
    « recalcul en attente » : ils ne se valident plus avant d'être régénérés.
    Leurs retenues sont rendues à l'avance ; la régénération retient le nouveau
    montant, à la nouvelle date. Tout se décide sur une lecture faite sous les
    verrous de génération de ces mois."""
    advance = advance_repository.get_by_id(advance_id)
    if not advance:
        raise NotFoundError("Avance non trouvée.")
    employee_id = str(advance["employee_id"])
    ids: List[str] = []
    with _relu_sous_verrous(employee_id, lambda: _lire_pour_modifier(advance_id, update_data)) as etat:
        advance, maj, versements = etat["advance"], etat["maj"], etat["versements"]
        if "requested_amount" in maj:
            # La RH n'est jamais refusée au-delà du plafond (R139) ; la trace du
            # dépassement suit le montant corrigé.
            au_dela = _au_dela_du_plafond_a_la_correction(
                advance, Decimal(str(maj["requested_amount"])), etat["jour"]
            )
            if au_dela is True:
                maj["plafond_net_override"] = True
                maj["plafond_net_override_reason"] = (
                    advance.get("plafond_net_override_reason") or MOTIF_AU_DELA_PAR_LA_RH
                )
            elif au_dela is False:
                maj["plafond_net_override"] = False
                maj["plafond_net_override_reason"] = None

        marques = _marquer_les_brouillons(advance, etat["a_marquer"], "modification", ids)
        _rendre_les_retenues_de_brouillon(advance_id, etat["brouillons"])
        if etat["maj_versement"] and len(versements) == 1:
            advance_payment_repository.update(str(versements[0]["id"]), etat["maj_versement"])
        row = advance_repository.update(advance_id, maj)
    if not row:
        raise NotFoundError("Avance non trouvée.")
    return _avec_les_brouillons_marques(
        _etat_pour_l_ecran(row, domain_rules.phrase_bulletins_a_regenerer(marques)), ids
    )


def _lire_pour_annuler(advance_id: str) -> tuple[Dict[str, Any], set]:
    """L'avance, ses retenues de brouillon et ses versements ; refus levés ici.
    Les mois touchés : ceux des brouillons qui la retiennent, et celui de son
    versement (une génération de ce mois pourrait la retenir pendant l'annulation)."""
    advance = advance_repository.get_by_id(advance_id)
    if not advance:
        raise NotFoundError("Avance non trouvée.")
    brouillons, figees = domain_rules.separer_retenues(retenues_des_avances([advance_id]))
    refus = domain_rules.refus_d_annuler(advance, figees)
    if refus:
        raise ValidationError(refus)
    versements = advance_payment_repository.list_by_advance_id(advance_id)
    a_marquer = {str(r["payslip_id"]): (int(r["year"]), int(r["month"])) for r in brouillons}
    mois = set(a_marquer.values())
    jour = domain_rules.date_de_versement_de_l_avance(advance, _premier_versement(versements))
    if jour is not None:
        mois.add((jour.year, jour.month))
    etat = {
        "advance": advance,
        "brouillons": brouillons,
        "versements": versements,
        "a_marquer": a_marquer,
    }
    return etat, mois


def cancel_salary_advance(advance_id: str, motif: Optional[str] = None) -> Dict[str, Any]:
    """Annule une avance, quel que soit son statut (RH).

    Refusé si un bulletin validé l'a retenue, ou pour un acompte sur prime déjà
    soldé. Sinon, dans cet ordre (une annulation interrompue se reprend en
    annulant de nouveau) : les brouillons qui la retiennent sont marqués
    « recalcul en attente », l'avance passe annulée (plus rien à retenir), puis
    ses retenues de brouillon et ses versements partent. Déjà annulée, il ne
    reste que ce ménage. Tout se décide sur une lecture faite sous les verrous
    de génération des mois touchés. Ni un recalcul ni la suppression d'un
    versement ne la font revivre (`annulation.defaire_remboursements_du_bulletin`,
    `delete_advance_payment`)."""
    advance = advance_repository.get_by_id(advance_id)
    if not advance:
        raise NotFoundError("Avance non trouvée.")
    ids: List[str] = []
    with _relu_sous_verrous(str(advance["employee_id"]), lambda: _lire_pour_annuler(advance_id)) as etat:
        advance = etat["advance"]
        marques = _marquer_les_brouillons(advance, etat["a_marquer"], "annulation", ids)
        row: Optional[Dict[str, Any]] = advance
        if not domain_rules.avance_annulee(advance):
            row = advance_repository.update(
                advance_id,
                {
                    "status": domain_rules.STATUT_ANNULEE,
                    "remaining_amount": 0,
                    "rejection_reason": domain_rules.motif_d_annulation(motif),
                    "payment_date": None,
                    "payment_method": None,
                },
            )
            if not row:
                raise NotFoundError("Avance non trouvée.")
        for retenue in etat["brouillons"]:
            supprimer_remboursement_d_avance(str(retenue["id"]))
        for versement in etat["versements"]:
            if versement.get("proof_file_path"):
                try:
                    advance_payment_storage.remove(versement["proof_file_path"])
                except Exception as e:  # noqa: BLE001 — la preuve reste au stockage, le versement part
                    logger.warning(f"Erreur suppression fichier: {e}")
            advance_payment_repository.delete(str(versement["id"]))
    return _avec_les_brouillons_marques(
        _etat_pour_l_ecran(dict(row), domain_rules.phrase_bulletins_a_regenerer(marques)), ids
    )


def reconcile_acompte_prime(advance_id: str, reconcile_data: Any) -> Dict[str, Any]:
    """
    Réconcilie un acompte sur prime avec le montant définitif.
    Le solde (prime définitive - acompte versé) sera payé via la prime du bulletin ;
    l'acompte versé est récupéré via remaining_amount sur le bulletin du mois choisi.
    """
    advance = advance_repository.get_by_id(advance_id)
    if not advance:
        raise NotFoundError("Avance non trouvée.")
    if advance.get("advance_type") != "acompte_prime":
        raise ValidationError("Seul un acompte sur prime peut être réconcilié.")
    if advance.get("prime_reconciled_at"):
        raise ValidationError("Cet acompte sur prime a déjà été réconcilié.")
    if advance.get("status") not in ("approved", "paid"):
        raise ValidationError(
            "L'acompte sur prime doit être approuvé ou versé avant réconciliation."
        )

    total_paid = advance_payment_repository.get_total_paid_by_advance_id(advance_id)
    if total_paid <= 0:
        raise ValidationError(
            "Aucun versement enregistré : impossible de réconcilier l'acompte."
        )

    prime_final = Decimal(str(reconcile_data.prime_final_amount))
    solde = domain_rules.compute_prime_solde(prime_final, total_paid)

    update_dict = {
        "prime_final_amount": float(prime_final),
        "remaining_amount": float(total_paid),
        "prime_reconciled_at": datetime.now().isoformat(),
    }
    row = advance_repository.update(advance_id, update_dict)
    if not row:
        raise NotFoundError("Avance non trouvée.")
    row["prime_solde_a_payer"] = float(solde)
    return row


def get_payment_upload_url(filename: str, user_id: Any) -> Dict[str, str]:
    """Génère une URL signée pour upload de preuve de paiement."""
    _root, extension = os.path.splitext(filename)
    unique_filename = f"{datetime.now().isoformat()}-{uuid.uuid4().hex}{extension}"
    path = f"{user_id}/{unique_filename}"
    return advance_payment_storage.create_signed_upload_url(path)


def _brouillons_touches_par_les_versements(
    advance: Dict[str, Any], dates_de_versement: List[Any]
) -> Dict[str, Any]:
    """Les brouillons qui retiennent l'avance, et ceux qui la retiendront pour
    chacune des dates de premier versement données (avant et après le geste)."""
    advance_id = str(advance["id"])
    brouillons, _figees = domain_rules.separer_retenues(retenues_des_avances([advance_id]))
    a_marquer = {str(r["payslip_id"]): (int(r["year"]), int(r["month"])) for r in brouillons}
    for premier in dates_de_versement:
        if not premier:
            # Sans versement, l'avance « À verser » n'est retenue par aucun bulletin.
            continue
        jour = domain_rules.date_de_versement_de_l_avance(advance, premier)
        if jour is not None:
            a_marquer.update(_brouillons_qui_la_retiendront(str(advance["employee_id"]), jour))
    return a_marquer


def create_advance_payment(payment_data: Any, created_by_id: Any) -> Dict[str, Any]:
    """Crée un paiement d'avance (versement, preuve facultative).

    Le versement fixe le premier bulletin qui retient l'avance : les brouillons
    qu'il change (celui qui la retient déjà, celui du mois du versement) sont
    marqués « recalcul en attente », sous le verrou de génération de ces mois,
    avant l'écriture (AV3). La réponse dit lesquels régénérer."""
    advance = advance_repository.get_by_id(payment_data.advance_id)
    if not advance:
        raise NotFoundError("Avance non trouvée.")
    if advance["status"] not in ("approved", "paid"):
        raise ValidationError(
            "L'avance doit être approuvée avant de pouvoir être versée."
        )
    employee_id = str(advance.get("employee_id") or "")
    advance_id = str(payment_data.advance_id)

    def lire() -> tuple[Dict[str, Any], set]:
        versements = advance_payment_repository.list_by_advance_id(advance_id)
        dates = sorted(
            [str(v["payment_date"]) for v in versements if v.get("payment_date")]
            + [payment_data.payment_date.isoformat()]
        )
        avant = _premier_versement(versements)
        a_marquer = _brouillons_touches_par_les_versements(advance, [avant, dates[0]])
        return a_marquer, set(a_marquer.values()) | {
            (payment_data.payment_date.year, payment_data.payment_date.month)
        }

    ids: List[str] = []
    with _relu_sous_verrous(employee_id, lire) as a_marquer:
        advance = advance_repository.get_by_id(advance_id) or advance
        _montants_du_versement(advance, payment_data)  # refus avant toute écriture
        marques = _marquer_les_brouillons(advance, a_marquer, "versement enregistré", ids)
        payment = _ecrire_le_versement(advance, payment_data, created_by_id)
    payment["a_regenerer"] = domain_rules.phrase_bulletins_a_regenerer(marques)
    return _avec_les_brouillons_marques(payment, ids)


def _montants_du_versement(
    advance: Dict[str, Any], payment_data: Any
) -> tuple[Decimal, Decimal, Decimal]:
    """(déjà versé, montant accordé, ce versement) ; refus si le versement
    dépasse ce qui reste à verser."""
    total_paid = advance_payment_repository.get_total_paid_by_advance_id(
        payment_data.advance_id
    )
    approved_amount = Decimal(str(advance.get("approved_amount", 0)))
    remaining_to_pay = approved_amount - total_paid
    payment_amount = Decimal(str(payment_data.payment_amount))
    if payment_amount > remaining_to_pay:
        raise ValidationError(
            f"Le montant du paiement ({payment_amount}€) dépasse le reste à verser ({remaining_to_pay}€)."
        )
    return total_paid, approved_amount, payment_amount


def _ecrire_le_versement(
    advance: Dict[str, Any], payment_data: Any, created_by_id: Any
) -> Dict[str, Any]:
    """Le versement et le statut de l'avance : « Versée » quand les versements
    la couvrent ; une avance déjà « Versée » le reste."""
    company_id = advance["company_id"]
    total_paid, approved_amount, payment_amount = _montants_du_versement(advance, payment_data)
    db_data = {
        "advance_id": payment_data.advance_id,
        "company_id": company_id,
        "payment_amount": float(payment_amount),
        "payment_date": payment_data.payment_date.isoformat(),
        "payment_method": payment_data.payment_method,
        "proof_file_path": payment_data.proof_file_path,
        "proof_file_name": payment_data.proof_file_name,
        "proof_file_type": payment_data.proof_file_type,
        "notes": payment_data.notes,
        "created_by": created_by_id,
    }
    payment = advance_payment_repository.create(db_data)
    new_total_paid = total_paid + payment_amount
    new_remaining = approved_amount - new_total_paid
    update_data = {}
    if new_remaining <= 0 or advance.get("status") == "paid":
        update_data["status"] = "paid"
    else:
        update_data["status"] = "approved"
    if total_paid == 0:
        update_data["payment_date"] = payment_data.payment_date.isoformat()
        if payment_data.payment_method:
            update_data["payment_method"] = payment_data.payment_method
    advance_repository.update(payment_data.advance_id, update_data)
    return payment


def get_payment_proof_url(payment_id: str) -> str:
    """URL signée pour télécharger la preuve de paiement."""
    proof_path = get_proof_file_path(payment_id)
    if not proof_path:
        raise NotFoundError("Preuve de paiement non trouvée.")
    return advance_payment_storage.create_signed_download_url(proof_path, 3600)


def delete_advance_payment(payment_id: str) -> Dict[str, Any]:
    """Supprime un paiement d'avance et met à jour le statut de l'avance.

    Les brouillons qui la retiennent, et celui qui la retiendra (le premier
    versement change), sont marqués « recalcul en attente » avant, sous le
    verrou de génération de ces mois (AV3). La réponse dit lesquels régénérer."""
    payment = get_payment_with_advance(payment_id)
    if not payment:
        raise NotFoundError("Paiement non trouvé.")
    advance = payment.get("advance") or {}
    if not advance.get("id") and payment.get("advance_id"):
        advance = advance_repository.get_by_id(str(payment["advance_id"])) or {}
    if domain_rules.avance_annulee(advance) or not advance.get("id"):
        # Annulée : elle le reste, retirer un versement ne la fait pas revivre.
        _supprimer_le_versement(payment)
        return {"success": True, "a_regenerer": None}
    complete = advance_repository.get_by_id(str(advance["id"])) or {
        **advance,
        "employee_id": payment.get("employee_id"),
    }
    employee_id = str(complete.get("employee_id") or "")

    def lire() -> tuple[Dict[str, Any], set]:
        if not employee_id:
            return {}, set()
        versements = advance_payment_repository.list_by_advance_id(str(advance["id"]))
        restants = [v for v in versements if str(v.get("id")) != str(payment_id)]
        a_marquer = _brouillons_touches_par_les_versements(
            complete, [_premier_versement(versements), _premier_versement(restants)]
        )
        return a_marquer, set(a_marquer.values())

    ids: List[str] = []
    with _relu_sous_verrous(employee_id, lire) as a_marquer:
        marques = _marquer_les_brouillons(complete, a_marquer, "versement supprimé", ids)
        _supprimer_le_versement(payment)
        total_paid = advance_payment_repository.get_total_paid_by_advance_id(advance["id"])
        approved_amount = Decimal(str(advance.get("approved_amount", 0)))
        new_remaining = approved_amount - total_paid
        update_data: Dict[str, Any] = {}
        if total_paid == 0:
            update_data["status"] = "approved"
            update_data["payment_date"] = None
            update_data["payment_method"] = None
        elif new_remaining <= 0:
            update_data["status"] = "paid"
        else:
            update_data["status"] = "approved"
        advance_repository.update(advance["id"], update_data)
    return _avec_les_brouillons_marques(
        {"success": True, "a_regenerer": domain_rules.phrase_bulletins_a_regenerer(marques)}, ids
    )


def _supprimer_le_versement(payment: Dict[str, Any]) -> None:
    if payment.get("proof_file_path"):
        try:
            advance_payment_storage.remove(payment["proof_file_path"])
        except Exception as e:  # noqa: BLE001 — la preuve reste au stockage, le versement part
            logger.warning(f'Erreur suppression fichier: {e}')
    advance_payment_repository.delete(str(payment["id"]))


def _lire_bareme_quotite() -> Optional[Dict[str, Any]]:
    """Le barème de la quotité saisissable, relu sur erreur réseau passagère."""
    return lire_ou_arreter(
        lambda: get_bareme_quotite_saisissable(),
        "Le barème de la quotité saisissable n'a pas pu être lu",
    )


# Enrichissement bulletin (logique autonome, plus de dépendance legacy)
def enrich_payslip(
    payslip_json_data: Dict[str, Any],
    employee_id: str,
    year: int,
    month: int,
    payslip_id: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Enrichit le bulletin avec saisies et avances (sections retenues_saisies, remboursements_avances).
    Comportement identique au legacy services.saisies_avances_integration.
    """
    net_a_payer = Decimal(str(payslip_json_data.get("net_a_payer", 0)))
    # Ce que le net permet de retenir, saisies puis avances : jamais plus que le
    # net, rien sur un net nul ou négatif. Le net négatif reste alors tel quel,
    # et son report au mois suivant reste proposé. Le net était ramené à 0 alors
    # que l'avance était soldée et la saisie enregistrée en entier : la
    # différence n'était ni retenue ni reportée (enquête du 11/10/2026, [G8]).
    net_disponible = max(Decimal("0"), net_a_payer)

    def _signaler(code: str) -> None:
        ajouter_repli(payslip_json_data.setdefault("alertes_baremes", []), code)

    # 1. Traitement des saisies : quotité au barème légal de l'année (lu en
    # base, comme le SMIC), sur la base saisissable (sans frais, acompte non
    # déduit, avantages en nature compris), seuils relevés par personne à charge.
    seizures = lire_ou_arreter(
        lambda: get_seizures_for_period(employee_id, year, month),
        "Les saisies sur salaire du salarié n'ont pas pu être lues",
    )
    seizures = domain_rules.apply_priority_order(seizures)
    dependents_count = max(
        (int(s.get("dependents_count") or 0) for s in seizures), default=0
    )
    base_saisissable = domain_rules.base_saisissable(payslip_json_data)
    seizable_amount = Decimal("0")
    if seizures:
        bareme, messages = domain_rules.resoudre_bareme_quotite(
            _lire_bareme_quotite(), year, month
        )
        if bareme is not None:
            seizable_amount = domain_rules.calculate_seizable_amount(
                base_saisissable, dependents_count, bareme
            )
        alertes = payslip_json_data.setdefault("alertes_baremes", [])
        for message in messages:
            alertes.append(
                {
                    "code": "quotite_saisissable",
                    "severity": "warning",
                    "critique": bareme is None,
                    "message": message,
                }
            )

    total_deductions = Decimal("0")
    saisies_appliquees: List[Dict[str, Any]] = []
    remaining_seizable = seizable_amount

    # Un recalcul (correction, régénération) repasse ici sur le même bulletin :
    # la retenue est refaite sur le net du nouveau calcul. Sauter une saisie
    # déjà prélevée laissait le bulletin recalculé sans retenue.
    if payslip_id:
        try:
            supprimer_deductions_du_bulletin(payslip_id)
        except Exception:  # noqa: BLE001 — le bulletin garde sa retenue, l'historique au pire un doublon
            logger.exception(
                "Prélèvements de saisie du bulletin %s non retirés avant recalcul",
                payslip_id,
            )
            _signaler(CODE_REPLI_RETENUES_A_RECALCULER)

    # Saisies avec un montant total : ce qui a déjà été retenu sur les autres
    # bulletins (celui-ci refait sa retenue). Sans montant total, rien n'est lu.
    avec_total = [str(s["id"]) for s in seizures if s.get("montant_total") is not None]
    autres_retenues: List[Dict[str, Any]] = []
    if avec_total:
        autres_retenues = lire_ou_arreter(
            lambda: retenues_des_autres_bulletins(avec_total, sauf_bulletin=payslip_id),
            "Les retenues déjà faites sur les saisies sur salaire n'ont pas pu être lues",
        )
    deja_retenu = totaliser_les_retenues(autres_retenues)
    # Saisies retenues sur un mois plus récent : le recalcul d'un mois passé
    # n'est pas la retenue qui solde la dette, le bulletin ne le dit pas.
    retenues_plus_tard = {
        str(r.get("seizure_id"))
        for r in autres_retenues
        if (int(r.get("year") or 0), int(r.get("month") or 0)) > (year, month)
    }

    for seizure in seizures:
        net_avant = net_disponible
        # Reste dû de la dette (None sans montant total) : un plafond de plus,
        # après la quotité saisissable et le net du mois.
        reste_du = domain_rules.reste_du_de_la_saisie(
            seizure.get("montant_total"),
            deja_retenu.get(str(seizure.get("id")), Decimal("0")),
        )
        if remaining_seizable <= 0 or net_disponible <= 0:
            deduction = Decimal("0")
        else:
            deduction = domain_rules.calculate_seizure_deduction(
                seizure, base_saisissable, remaining_seizable, dependents_count
            )
            deduction = min(deduction, net_disponible)
        if reste_du is not None:
            # Au centime, comme l'historique l'enregistre : sans quoi une
            # retenue au pourcentage (12,345) ne solderait pas un reste de 12,35.
            deduction = min(deduction.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), reste_du)
        # Retenue moindre que la somme demandée : le bulletin dit combien,
        # sur combien et pourquoi (vidéo G, 11/10/2026 : 900 € demandés,
        # 230,26 € retenus, sans un mot). Le reste dû borne ce qui est demandé :
        # la dernière retenue n'est pas « plafonnée ».
        demande = domain_rules.montant_demande_de_la_saisie(seizure, base_saisissable)
        if demande is not None and reste_du is not None:
            demande = min(demande, reste_du)
        if demande is not None and deduction < demande:
            payslip_json_data.setdefault("alertes_baremes", []).append(
                {
                    "code": "saisie_sur_salaire_plafonnee",
                    "severity": "warning",
                    "message": domain_rules.message_saisie_plafonnee(
                        creancier=seizure.get("creditor_name"),
                        retenu=deduction,
                        demande=demande,
                        net_disponible=net_avant,
                        quotite_du_mois=seizable_amount,
                        base_saisissable=base_saisissable,
                        annee=year,
                        composition=domain_rules.composition_base_saisissable(
                            payslip_json_data
                        ),
                    ),
                }
            )
        # La dette est soldée par cette retenue. Rien n'est écrit sur la saisie : le reste dû nul suffit
        # à ne plus rien retenir, et il remonte de lui-même si un bulletin est
        # supprimé ou le montant total relevé.
        soldee = (
            reste_du is not None
            and reste_du - deduction <= 0
            and str(seizure.get("id")) not in retenues_plus_tard
        )
        if soldee and deduction > 0:
            payslip_json_data.setdefault("alertes_baremes", []).append(
                {
                    "code": "saisie_soldee",
                    "severity": "info",
                    "critique": False,
                    "message": domain_rules.message_saisie_soldee(
                        creancier=seizure.get("creditor_name"),
                        retenu=deduction,
                        montant_total=seizure.get("montant_total"),
                    ),
                }
            )
        if deduction > 0:
            total_deductions += deduction
            remaining_seizable -= deduction
            net_disponible -= deduction
            saisies_appliquees.append(
                {
                    "type": seizure.get("type"),
                    "montant": float(deduction),
                    "creditor_name": seizure.get("creditor_name"),
                    "reference": seizure.get("reference_legale"),
                }
            )
            if payslip_id:
                try:
                    insert_seizure_deduction(
                        seizure["id"],
                        payslip_id,
                        year,
                        month,
                        float(payslip_json_data.get("salaire_brut", 0)),
                        float(net_a_payer),
                        float(seizable_amount),
                        float(deduction),
                    )
                except Exception:  # l'historique manque, le bulletin dit de recalculer
                    logger.exception(
                        "Prélèvement de la saisie %s non enregistré pour le bulletin %s",
                        seizure.get("id"),
                        payslip_id,
                    )
                    _signaler(CODE_REPLI_RETENUES_A_RECALCULER)

    # 1 bis. Saisies entrées en variables « sur le net » : le moteur les a déjà
    # retirées du net, rien ne les plafonne. Au-delà de la quotité saisissable
    # du mois (une fois les saisies du module retenues), le bulletin le dit et
    # le montant reste retenu tel quel (décision du 12/10/2026).
    try:
        saisies_variables = domain_rules.saisies_en_variables(
            get_retenues_sur_le_net_du_mois(employee_id, year, month)
        )
    except Exception:  # noqa: BLE001 — une alerte en moins, jamais un bulletin en moins
        logger.warning("Variables du mois illisibles pour la quotité saisissable", exc_info=True)
        saisies_variables = []
    total_saisies_variables = sum((m for _n, m in saisies_variables), Decimal("0"))
    if saisies_variables:
        bareme_variables, _ = domain_rules.resoudre_bareme_quotite(
            _lire_bareme_quotite(), year, month
        )
        if bareme_variables is not None:
            quotite_restante = (
                domain_rules.calculate_seizable_amount(
                    base_saisissable, dependents_count, bareme_variables
                )
                - total_deductions
            )
            if total_saisies_variables > quotite_restante:
                payslip_json_data.setdefault("alertes_baremes", []).append(
                    {
                        "code": "saisie_en_variable_au_dela_de_la_quotite",
                        "severity": "warning",
                        "critique": False,
                        "message": domain_rules.message_saisie_en_variable_au_dela(
                            saisies_variables, quotite_restante, year
                        ),
                    }
                )

    # 2. Traitement des avances à rembourser. Le moteur ne les connaît pas : elles
    # ne sortent du net qu'ici, une fois. (Le générateur heures les retirait
    # aussi : 800 € d'avance faisaient perdre 1 600 € au net, audit 04/10/2026.)
    advances = lire_ou_arreter(
        lambda: get_advances_to_repay(employee_id, year, month),
        "Les avances à rembourser du salarié n'ont pas pu être lues",
    )
    total_repayments = Decimal("0")
    remboursements_appliques: List[Dict[str, Any]] = []
    total_par_compte: Dict[str, Decimal] = {}
    # Les acomptes sur un travail en cours ne sont pas des avances (L3251-3) :
    # seule l'avance en espèces consomme ce dixième.
    dixieme_restant = domain_rules.dixieme_du_salaire(net_a_payer)
    retenu_sur_le_dixieme = Decimal("0")
    reporte_par_le_dixieme = Decimal("0")

    for advance in advances:
        remaining = Decimal(str(advance.get("remaining_amount", 0)))
        if remaining <= 0:
            continue
        versee_le = advance.get("date_de_versement") or domain_rules.date_de_versement_de_l_avance(advance)
        if advance.get("attendue_sur"):
            # Rattachée au brouillon du mois de son versement, qui ne la retient
            # pas (point 6) : pas retenue ici, mais jamais sans un mot.
            payslip_json_data.setdefault("alertes_baremes", []).append(
                {
                    "code": "avance_attendue_sur_un_autre_brouillon",
                    "severity": "warning",
                    "critique": False,
                    "message": domain_rules.message_avance_attendue_ailleurs(
                        advance, versee_le, tuple(advance["attendue_sur"])
                    ),
                }
            )
            continue
        adv_type = advance.get("advance_type", "avance_salaire")
        compte = advance.get("accounting_account") or "425"
        prime_label = advance.get("prime_label")
        type_label = domain_rules.advance_type_label(adv_type, prime_label)
        existing_repayment = None
        if payslip_id:
            existing_repayment = lire_ou_arreter(
                partial(get_existing_repayment, advance["id"], payslip_id),
                "Les remboursements d'avance déjà enregistrés pour ce bulletin "
                "n'ont pas pu être lus",
            )
            if existing_repayment:
                repayment_already = Decimal(
                    str(existing_repayment.get("repayment_amount", 0))
                )
                remaining_after = Decimal(
                    str(existing_repayment.get("remaining_after", 0))
                )
                remboursements_appliques.append(
                    {
                        "montant": float(repayment_already),
                        "date_avance": advance.get("requested_date"),
                        "reste_apres": float(remaining_after),
                        "type": adv_type,
                        "type_label": type_label,
                        "compte": compte,
                        "prime_label": prime_label,
                    }
                )
                total_repayments += repayment_already
                total_par_compte[compte] = (
                    total_par_compte.get(compte, Decimal("0")) + repayment_already
                )
                net_disponible = max(Decimal("0"), net_disponible - repayment_already)
                if adv_type == "avance_salaire":
                    dixieme_restant = max(Decimal("0"), dixieme_restant - repayment_already)
                    retenu_sur_le_dixieme += repayment_already
                continue
        if advance.get("repayment_mode") == "single":
            repayment_to_use = remaining
        else:
            approved_amount = Decimal(str(advance.get("approved_amount", 0)))
            repayment_months = advance.get("repayment_months", 1)
            repayment_to_use = approved_amount / Decimal(str(repayment_months))
            repayment_to_use = min(repayment_to_use, remaining)
        # Versée en partie (« À verser ») : jamais plus que ce qui a été versé et
        # pas encore retenu (AV5 : 1 000 € accordés, 300 € versés, 1 000 € retenus).
        repayment_to_use = min(repayment_to_use, domain_rules.plafond_de_retenue(advance))
        # Le reste dû baisse de ce qui est réellement retenu : ce que le net ne
        # permet pas reste dû pour les bulletins suivants, et le bulletin le dit.
        voulu = repayment_to_use
        repayment_to_use = min(repayment_to_use, net_disponible)
        faute_de_net = repayment_to_use < voulu
        if adv_type == "avance_salaire":
            au_dixieme = min(repayment_to_use, dixieme_restant)
            if au_dixieme < repayment_to_use:
                reporte_par_le_dixieme += remaining - au_dixieme
            repayment_to_use = au_dixieme
            dixieme_restant -= au_dixieme
            retenu_sur_le_dixieme += au_dixieme
        remaining_after_to_use = remaining - repayment_to_use
        if faute_de_net:
            payslip_json_data.setdefault("alertes_baremes", []).append(
                {
                    "code": "avance_retenue_faute_de_net",
                    "severity": "warning",
                    "critique": False,
                    "message": domain_rules.message_avance_faute_de_net(
                        advance, versee_le, max(Decimal("0"), repayment_to_use), voulu
                    ),
                }
            )
        if repayment_to_use > 0:
            net_disponible -= repayment_to_use
            total_repayments += repayment_to_use
            remboursements_appliques.append(
                {
                    "montant": float(repayment_to_use),
                    "date_avance": advance.get("requested_date"),
                    "reste_apres": float(remaining_after_to_use),
                    "type": adv_type,
                    "type_label": type_label,
                    "compte": compte,
                    "prime_label": prime_label,
                }
            )
            total_par_compte[compte] = (
                total_par_compte.get(compte, Decimal("0")) + repayment_to_use
            )
            # La ligne de remboursement d'abord, le reste dû ensuite. Un recalcul
            # défait le bulletin d'après cette ligne
            # (`annulation.defaire_remboursements_du_bulletin`) : un reste dû
            # baissé sans elle n'était jamais rendu, et le recalcul retenait
            # l'avance une seconde fois. Sans bulletin enregistré (aperçu), rien
            # n'est écrit.
            if not payslip_id:
                continue
            try:
                insert_advance_repayment(
                    advance["id"],
                    payslip_id,
                    year,
                    month,
                    float(repayment_to_use),
                    float(remaining_after_to_use),
                )
            except Exception:  # rien n'est enregistré, le bulletin dit de recalculer
                logger.exception(
                    "Remboursement de l'avance %s non enregistré pour le bulletin %s",
                    advance.get("id"),
                    payslip_id,
                )
                _signaler(CODE_REPLI_RETENUES_A_RECALCULER)
                continue
            try:
                # Le statut suit les versements (« Versée » quand ils couvrent
                # l'avance), jamais la retenue : une avance versée en partie
                # passait « Versée », datée du 1er du mois du bulletin.
                update_data: Dict[str, Any] = {
                    "remaining_amount": float(remaining_after_to_use)
                }
                advance_repository.update(advance["id"], update_data)
            except Exception:  # remboursement enregistré, reste dû non suivi : le bulletin le dit
                logger.exception(
                    "Reste dû de l'avance %s non mis à jour (bulletin %s)",
                    advance.get("id"),
                    payslip_id,
                )
                _signaler(CODE_REPLI_RESTE_DU)

    if reporte_par_le_dixieme > 0:
        payslip_json_data.setdefault("alertes_baremes", []).append(
            {
                "code": "avance_retenue_au_dixieme",
                "severity": "info",
                "critique": False,
                "message": domain_rules.message_avance_au_dixieme(
                    retenu_sur_le_dixieme, reporte_par_le_dixieme
                ),
            }
        )

    # 3. Enrichissement du payslip_data
    payslip_json_data["retenues_saisies"] = {
        "total_preleve": float(total_deductions),
        "saisies": saisies_appliquees,
        # Le prêt de l'employeur se retient sur ce qui reste de la même quotité.
        "personnes_a_charge": dependents_count,
        "total_en_variables": float(total_saisies_variables),
    }
    payslip_json_data["remboursements_avances"] = {
        "total_rembourse": float(total_repayments),
        "avances": remboursements_appliques,
        "total_par_compte": {
            compte: float(montant) for compte, montant in total_par_compte.items()
        },
    }

    # Un acompte saisi en variable du mois (`acompte_verse`) est déjà dans le net
    # du moteur ; il n'empêche plus de retenir l'avance, que l'on marquait
    # remboursée sans la retirer du net.
    # Les retenues sont bornées par le net disponible : le net ne descend pas
    # sous 0 par elles, et un net négatif n'est pas touché.
    total_retenu = total_repayments + total_deductions
    if total_retenu > 0:
        payslip_json_data["net_a_payer"] = float(net_a_payer - total_retenu)

    return payslip_json_data
