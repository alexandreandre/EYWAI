"""
Requêtes Supabase complexes pour saisies et avances.

Listes enrichies (jointures, agrégations), saisies/avances par période,
salaire journalier, avances restant à rembourser. Comportement identique au legacy.
"""
from app.core.logging import get_logger

logger = get_logger("modules.saisies_avances.infrastructure.queries")

from datetime import date
from calendar import monthrange
from decimal import Decimal
from typing import Any, Dict, List, Optional

from app.core.database import supabase

from app.modules.saisies_avances.domain.enums import DEFAULT_ACCOUNTING_ACCOUNTS
from app.modules.saisies_avances.domain.rules import (
    MAX_ADVANCE_DAYS,
    MAX_ADVANCE_NET_RATIO,
    avance_retenable_sur_le_mois,
    brouillon_qui_l_attend,
    brouillons_calcules,
    compute_available_by_advance_type,
    compute_max_advance_from_net,
    date_de_versement_de_l_avance,
    is_employee_right,
    mois_echu,
    motif_non_annulable,
    motif_non_modifiable,
    remaining_to_pay_value,
    separer_retenues,
)


def get_employee_company_id(employee_id: str) -> Optional[str]:
    """Récupère le company_id d'un employé."""
    r = (
        supabase.table("employees")
        .select("company_id")
        .eq("id", employee_id)
        .single()
        .execute()
    )
    return r.data.get("company_id") if r.data else None


def list_seizures_with_employee(
    employee_id: Optional[str] = None,
    status: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Liste des saisies avec jointure employee et champ employee_name."""
    q = supabase.table("salary_seizures").select(
        "*, employee:employees(id, first_name, last_name)"
    )
    if employee_id:
        q = q.eq("employee_id", employee_id)
    if status:
        q = q.eq("status", status)
    r = q.order("created_at", desc=True).execute()
    seizures = r.data or []
    for s in seizures:
        if "employee" in s and isinstance(s["employee"], dict):
            emp = s["employee"]
            s["employee_name"] = (
                f"{emp.get('first_name', '')} {emp.get('last_name', '')}".strip()
            )
    return seizures


def get_accounting_account(company_id: str | None, advance_type: str) -> str:
    """Résout le compte PCG (override société puis global, sinon défaut domain)."""
    config_data: dict | None = None
    if company_id:
        r = (
            supabase.table("payroll_config")
            .select("config_data")
            .eq("config_key", "comptes_avances_acomptes")
            .eq("company_id", company_id)
            .eq("is_active", True)
            .limit(1)
            .execute()
        )
        if r.data:
            config_data = r.data[0].get("config_data") or {}
    if not config_data:
        r = (
            supabase.table("payroll_config")
            .select("config_data")
            .eq("config_key", "comptes_avances_acomptes")
            .is_("company_id", "null")
            .eq("is_active", True)
            .limit(1)
            .execute()
        )
        if r.data:
            config_data = r.data[0].get("config_data") or {}
    if config_data and advance_type in config_data:
        return str(config_data[advance_type])
    return DEFAULT_ACCOUNTING_ACCOUNTS.get(advance_type, "425")


_RETENUES_ILLISIBLES = (
    "Les retenues déjà faites sur cette avance n'ont pas pu être lues : rechargez la page."
)


def retenues_des_avances(advance_ids: List[str]) -> List[Dict[str, Any]]:
    """Les retenues de ces avances (`salary_advance_repayments`), chacune avec
    l'état de son bulletin (`payslip_status` : brouillon, valide)."""
    if not advance_ids:
        return []
    r = (
        supabase.table("salary_advance_repayments")
        .select("id, advance_id, payslip_id, year, month, repayment_amount")
        .in_("advance_id", [str(a) for a in advance_ids])
        .execute()
    )
    retenues = list((r.data if r else None) or [])
    bulletins = sorted({str(l["payslip_id"]) for l in retenues if l.get("payslip_id")})
    statuts: Dict[str, Any] = {}
    if bulletins:
        p = (
            supabase.table("payslips")
            .select("id, status")
            .in_("id", bulletins)
            .execute()
        )
        statuts = {str(b["id"]): b.get("status") for b in ((p.data if p else None) or [])}
    for retenue in retenues:
        retenue["payslip_status"] = statuts.get(str(retenue.get("payslip_id")))
    return retenues


def completer_l_etat_de_l_avance(
    advance: Dict[str, Any],
    versements: List[Dict[str, Any]],
    retenues: List[Dict[str, Any]] | None,
) -> Dict[str, Any]:
    """Ajoute à l'avance ce que l'écran en dit : sa date de versement (celle qui
    fixe le premier bulletin qui la retient), ses versements, ses retenues de
    brouillon, et pourquoi elle ne se modifie ou ne s'annule plus.

    `retenues` None : illisibles, les deux gestes sont dits impossibles."""
    tries = sorted(versements, key=lambda v: str(v.get("payment_date") or ""))
    premier = tries[0].get("payment_date") if tries else None
    advance["date_de_versement"] = date_de_versement_de_l_avance(advance, premier)
    advance["nb_versements"] = len(versements)
    if retenues is None:
        advance["retenues_brouillon"] = []
        advance["motif_non_modifiable"] = _RETENUES_ILLISIBLES
        advance["motif_non_annulable"] = _RETENUES_ILLISIBLES
        return advance
    brouillons, figees = separer_retenues(retenues)
    advance["retenues_brouillon"] = [
        {
            "year": int(r["year"]),
            "month": int(r["month"]),
            "montant": Decimal(str(r.get("repayment_amount") or 0)),
        }
        for r in brouillons
    ]
    advance["motif_non_modifiable"] = motif_non_modifiable(advance, figees)
    # Annulée mais versements ou retenues de brouillon encore là (annulation
    # interrompue, ou rejet d'avant le 02/12/2026) : annuler de nouveau les retire.
    advance["motif_non_annulable"] = motif_non_annulable(
        advance, figees, reste_a_retirer=bool(brouillons or versements)
    )
    return advance


def list_advances_with_employee_and_remaining_to_pay(
    employee_id: Optional[str] = None,
    status: Optional[str] = None,
    advance_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """
    Liste des avances enrichie employee_name et remaining_to_pay.
    Comportement identique au router legacy (batch employees + batch payments).
    """
    q = supabase.table("salary_advances").select("*")
    if employee_id:
        q = q.eq("employee_id", employee_id)
    if status:
        q = q.eq("status", status)
    if advance_type:
        q = q.eq("advance_type", advance_type)
    r = q.order("created_at", desc=True).execute()
    advances = r.data or []

    employee_ids = list(
        set(a.get("employee_id") for a in advances if a.get("employee_id"))
    )
    employees_map: Dict[str, str] = {}
    if employee_ids:
        try:
            ids_norm = [str(eid) for eid in employee_ids]
            emp_res = (
                supabase.table("employees")
                .select("id, first_name, last_name")
                .in_("id", ids_norm)
                .execute()
            )
            if emp_res.data:
                for emp in emp_res.data:
                    eid = emp.get("id")
                    fn, ln = emp.get("first_name", ""), emp.get("last_name", "")
                    full = f"{fn} {ln}".strip()
                    if full:
                        sid = str(eid)
                        employees_map[sid] = full
                        if eid != sid:
                            employees_map[eid] = full
        except Exception as e:
            logger.exception("Exception")
            logger.warning(f'Erreur récupération noms employés: {e}')

    advance_ids = [a.get("id") for a in advances if a.get("id")]
    payments_map: Dict[str, Decimal] = {}
    versements_par_avance: Dict[str, List[Dict[str, Any]]] = {}
    if advance_ids:
        try:
            aids_str = [str(aid) for aid in advance_ids]
            pay_res = (
                supabase.table("salary_advance_payments")
                .select("advance_id, payment_amount, payment_date")
                .in_("advance_id", aids_str)
                .execute()
            )
            if pay_res.data:
                for p in pay_res.data:
                    aid_raw = p.get("advance_id")
                    if not aid_raw:
                        continue
                    key = str(aid_raw).strip()
                    amt = Decimal(str(p.get("payment_amount", 0)))
                    payments_map[key] = payments_map.get(key, Decimal("0")) + amt
                    versements_par_avance.setdefault(key, []).append(p)
        except Exception as e:
            logger.exception("Exception")
            logger.warning(f'Erreur récupération paiements: {e}')

    # Retenues déjà faites, et l'état de leur bulletin : ce qui dit si l'avance
    # se corrige encore (bulletin validé : non) et quel brouillon régénérer.
    retenues_par_avance: Dict[str, List[Dict[str, Any]]] | None = {}
    if advance_ids:
        try:
            for retenue in retenues_des_avances([str(aid) for aid in advance_ids]):
                retenues_par_avance.setdefault(str(retenue.get("advance_id")), []).append(retenue)
        except Exception:
            # Sans les retenues, on ne sait pas si l'avance se corrige : l'écran
            # le dit, le serveur refusera de toute façon ce qui est figé.
            logger.exception("Retenues des avances illisibles")
            retenues_par_avance = None

    for advance in advances:
        try:
            eid = advance.get("employee_id")
            advance["employee_name"] = employees_map.get(str(eid)) or (
                employees_map.get(eid) if eid else None
            )
            aid = advance.get("id")
            aid_key = str(aid) if aid else None
            approved_raw = advance.get("approved_amount")
            approved = Decimal("0")
            if approved_raw is not None and approved_raw != "":
                try:
                    if isinstance(approved_raw, (int, float)):
                        approved = Decimal(str(float(approved_raw)))
                    else:
                        sv = str(approved_raw).strip()
                        if sv:
                            approved = Decimal(sv)
                except (ValueError, TypeError, Exception):
                    approved = Decimal("0")
            total_paid = (
                payments_map.get(aid_key, Decimal("0")) if aid_key else Decimal("0")
            )
            advance["remaining_to_pay"] = remaining_to_pay_value(approved, total_paid)
            versements = versements_par_avance.get(aid_key or "", [])
            completer_l_etat_de_l_avance(
                advance,
                versements,
                None if retenues_par_avance is None else retenues_par_avance.get(aid_key or "", []),
            )
        except Exception as e:
            logger.exception("Exception")
            logger.warning(f"[ERROR GET ADVANCES] {advance.get('id')}: {e}")
            if "employee_name" not in advance:
                advance["employee_name"] = None
            advance["remaining_to_pay"] = 0.0

    return advances


def retenues_des_autres_bulletins(
    seizure_ids: List[str], sauf_bulletin: Optional[str] = None
) -> List[Dict[str, Any]]:
    """Les retenues déjà faites pour ces saisies (`salary_seizure_deductions`),
    sans celles du bulletin `sauf_bulletin` : celui qu'on recalcule refait la
    sienne. Chaque ligne : seizure_id, deducted_amount, year, month."""
    if not seizure_ids:
        return []
    q = (
        supabase.table("salary_seizure_deductions")
        .select("seizure_id, deducted_amount, year, month, payslip_id")
        .in_("seizure_id", list(seizure_ids))
    )
    if sauf_bulletin:
        q = q.neq("payslip_id", sauf_bulletin)
    r = q.execute()
    return list((r.data if r else None) or [])


def totaliser_les_retenues(lignes: List[Dict[str, Any]]) -> Dict[str, Decimal]:
    """Le total retenu par saisie. Une saisie sans retenue n'y est pas."""
    totaux: Dict[str, Decimal] = {}
    for ligne in lignes:
        cle = str(ligne.get("seizure_id"))
        totaux[cle] = totaux.get(cle, Decimal("0")) + Decimal(
            str(ligne.get("deducted_amount") or 0)
        )
    return totaux


def total_retenu_par_saisie(
    seizure_ids: List[str], sauf_bulletin: Optional[str] = None
) -> Dict[str, Decimal]:
    """Ce qui a déjà été retenu pour chaque saisie, tous bulletins confondus,
    sans le bulletin `sauf_bulletin`."""
    return totaliser_les_retenues(retenues_des_autres_bulletins(seizure_ids, sauf_bulletin))


def get_seizures_for_period(
    employee_id: str, year: int, month: int
) -> List[Dict[str, Any]]:
    """Saisies actives pour une période (dates dans la période)."""
    period_start = date(year, month, 1)
    if month == 12:
        period_end = date(year + 1, 1, 1) - date.resolution
    else:
        period_end = date(year, month + 1, 1) - date.resolution
    r = (
        supabase.table("salary_seizures")
        .select("*")
        .eq("employee_id", employee_id)
        .eq("status", "active")
        .lte("start_date", period_end)
        .or_(f"end_date.is.null,end_date.gte.{period_start}")
        .execute()
    )
    return r.data or []


def get_retenues_sur_le_net_du_mois(
    employee_id: str, year: int, month: int
) -> List[Dict[str, Any]]:
    """Les variables du mois (saisies « sur le net » comprises) du salarié."""
    r = (
        supabase.table("monthly_inputs")
        .select("name, description, amount, sur_le_net")
        .match({"employee_id": employee_id, "year": year, "month": month})
        .execute()
    )
    return (r.data if r else None) or []


def get_advances_to_repay(
    employee_id: str, year: int, month: int
) -> List[Dict[str, Any]]:
    """Avances à retenir sur le bulletin de ce mois.

    Approuvées ou versées, avec un reste dû et au moins un versement, et versées
    au plus tard dans le mois du bulletin : une avance versée en octobre ne se
    retient pas sur septembre (`avance_retenable_sur_le_mois`). Ni sur décembre
    tant que le brouillon d'octobre ne l'a pas retenue : c'est lui qui la
    retiendra (`brouillon_qui_l_attend`) ; elle revient alors marquée `attendue_sur`, pour que le bulletin le dise.

    Chaque avance porte `total_verse`, la somme de ses versements enregistrés :
    une avance « À verser » versée en partie ne se retient que de ce qui a été
    versé (`plafond_de_retenue`, AV5).
    """
    r = (
        supabase.table("salary_advances")
        .select("*")
        .eq("employee_id", employee_id)
        .in_("status", ["approved", "paid"])
        .gt("remaining_amount", 0)
        .execute()
    )
    advances = r.data or []
    result = []
    brouillons: Optional[List[Dict[str, Any]]] = None
    for advance in advances:
        advance_id = advance.get("id")
        pay_r = (
            supabase.table("salary_advance_payments")
            .select("id, payment_date, payment_amount")
            .eq("advance_id", advance_id)
            .order("payment_date")
            .execute()
        )
        versements = pay_r.data or []
        if not (advance.get("status") == "paid" or versements):
            continue
        premier_versement = versements[0].get("payment_date") if versements else None
        if not avance_retenable_sur_le_mois(advance, year, month, premier_versement):
            continue
        versement = date_de_versement_de_l_avance(advance, premier_versement)
        if (
            versement is not None
            and (versement.year, versement.month) < (int(year), int(month))
            and advance.get("repayment_mode") != "multiple"
        ):
            if brouillons is None:
                brouillons = _brouillons_du_salarie(employee_id)
            attendue_sur = (
                brouillon_qui_l_attend(
                    versement,
                    year,
                    month,
                    brouillons,
                    _bulletins_qui_retiennent(str(advance_id)),
                    advance.get("repayment_mode"),
                )
                if brouillons
                else None
            )
            if attendue_sur is not None:
                # Pas retenue ici ; le bulletin le dit (`enrich_payslip`).
                advance["attendue_sur"] = attendue_sur
                advance["date_de_versement"] = versement
                result.append(advance)
                continue
        advance["total_verse"] = sum(
            (Decimal(str(v.get("payment_amount") or 0)) for v in versements), Decimal("0")
        )
        advance["date_de_versement"] = versement
        result.append(advance)
    return result


def _brouillons_du_salarie(employee_id: str) -> List[Dict[str, Any]]:
    """Les bulletins en brouillon du salarié (id, année, mois), calculés par
    Martine : un brouillon repris de l'ancien logiciel ne garde jamais une avance."""
    r = (
        supabase.table("payslips")
        .select("id, year, month, status, origine")
        .eq("employee_id", employee_id)
        .eq("status", "brouillon")
        .execute()
    )
    return brouillons_calcules(list((r.data if r else None) or []))


def avances_versees_restant_dues(employee_id: str) -> List[Dict[str, Any]]:
    """Les avances du salarié approuvées ou versées, avec un reste dû et au moins
    un versement (ou « Versée »), chacune avec `date_de_versement`."""
    r = (
        supabase.table("salary_advances")
        .select("*")
        .eq("employee_id", employee_id)
        .in_("status", ["approved", "paid"])
        .gt("remaining_amount", 0)
        .execute()
    )
    avances = []
    for advance in (r.data if r else None) or []:
        pay_r = (
            supabase.table("salary_advance_payments")
            .select("payment_date")
            .eq("advance_id", advance.get("id"))
            .order("payment_date")
            .execute()
        )
        versements = (pay_r.data if pay_r else None) or []
        if not (advance.get("status") == "paid" or versements):
            continue
        premier = versements[0].get("payment_date") if versements else None
        advance["date_de_versement"] = date_de_versement_de_l_avance(advance, premier)
        avances.append(advance)
    return avances


def bulletins_qui_retiennent(advance_id: str) -> set:
    return _bulletins_qui_retiennent(advance_id)


def _bulletins_qui_retiennent(advance_id: str) -> set:
    """Les bulletins qui ont une ligne de retenue de cette avance."""
    r = (
        supabase.table("salary_advance_repayments")
        .select("payslip_id")
        .eq("advance_id", advance_id)
        .execute()
    )
    return {str(l.get("payslip_id")) for l in ((r.data if r else None) or []) if l.get("payslip_id")}


def get_bareme_quotite_saisissable() -> Optional[Dict[str, Any]]:
    """Le barème national de la quotité saisissable (`payroll_config`).

    Il vit avec les autres barèmes annuels du moteur (SMIC, plafond de la
    Sécurité sociale) : une ligne active, clé `quotite_saisissable`, sans
    société. None s'il n'y en a pas.
    """
    r = (
        supabase.table("payroll_config")
        .select("config_data")
        .eq("config_key", "quotite_saisissable")
        .eq("is_active", True)
        .is_("company_id", "null")
        .limit(1)
        .execute()
    )
    lignes = r.data or []
    if not lignes:
        return None
    donnees = lignes[0].get("config_data")
    if isinstance(donnees, str):
        import json

        try:
            donnees = json.loads(donnees)
        except json.JSONDecodeError:
            return None
    return donnees if isinstance(donnees, dict) else None


def get_reference_net_salary_context(employee_id: str) -> Dict[str, Any]:
    """Salaire net de référence : net_a_payer du dernier bulletin ou salaire_de_base."""
    r = (
        supabase.table("payslips")
        .select("payslip_data, year, month")
        .eq("employee_id", employee_id)
        .order("year", desc=True)
        .order("month", desc=True)
        .limit(1)
        .execute()
    )
    if r.data:
        row = r.data[0]
        payslip_data = row.get("payslip_data", {})
        return {
            "reference_net_salary": Decimal(str(payslip_data.get("net_a_payer", 0))),
            "reference_payslip_year": row.get("year"),
            "reference_payslip_month": row.get("month"),
        }
    emp_r = (
        supabase.table("employees")
        .select("salaire_de_base")
        .eq("id", employee_id)
        .single()
        .execute()
    )
    if emp_r.data:
        sb = emp_r.data.get("salaire_de_base", {})
        if isinstance(sb, dict):
            net = Decimal(str(sb.get("valeur", 0)))
        else:
            net = Decimal(str(sb))
        return {
            "reference_net_salary": net,
            "reference_payslip_year": None,
            "reference_payslip_month": None,
            # Aucun bulletin : c'est le brut de la fiche, pas un net. L'écran le dit.
            "reference_depuis_fiche": True,
        }
    return {
        "reference_net_salary": Decimal("0"),
        "reference_payslip_year": None,
        "reference_payslip_month": None,
    }


def get_reference_net_salary_for_employee(employee_id: str) -> Decimal:
    return get_reference_net_salary_context(employee_id)["reference_net_salary"]


def get_daily_salary_for_employee(employee_id: str) -> Decimal:
    """Salaire journalier : net de référence / 30."""
    return get_reference_net_salary_for_employee(employee_id) / Decimal("30")


def get_outstanding_advances_sum(employee_id: str) -> Decimal:
    """Somme des remaining_amount des avances status=paid et remaining_amount > 0."""
    r = (
        supabase.table("salary_advances")
        .select("remaining_amount")
        .eq("employee_id", employee_id)
        .eq("status", "paid")
        .gt("remaining_amount", 0)
        .execute()
    )
    return sum(Decimal(str(a.get("remaining_amount", 0))) for a in (r.data or []))


#: Un mois entier, pour le salaire journalier (net de référence / 30).
JOURS_D_UN_MOIS_ENTIER = Decimal("30")


def get_days_worked_for_month(year: int, month: int) -> Decimal:
    """Jours travaillés : le jour du mois pour le mois en cours, le mois entier
    pour un mois passé (retour d'Elsa du 03/12 : un acompte d'octobre saisi le
    3 décembre n'avait que 3 jours de salaire gagné), 15 pour un mois à venir."""
    today = date.today()
    if today.month == month and today.year == year:
        return Decimal(str(today.day))
    if mois_echu(year, month, today):
        return JOURS_D_UN_MOIS_ENTIER
    return Decimal("15")


def build_advance_available(
    employee_id: str,
    year: int,
    month: int,
    advance_type: str = "avance_salaire",
) -> Dict[str, Any]:
    """
    Construit le montant disponible selon la nature (avance / acompte salaire / acompte prime).
    """
    ref = get_reference_net_salary_context(employee_id)
    reference_net_salary = ref["reference_net_salary"]
    daily_salary = reference_net_salary / Decimal("30")
    days_worked = get_days_worked_for_month(year, month)
    total_outstanding = get_outstanding_advances_sum(employee_id)
    # Acompte d'un mois passé : tout le salaire du mois est gagné. Le disponible
    # est le net de référence, moins les montants en cours, sans le plafond de
    # 10 jours ni celui de la moitié du net (faits pour un mois en cours).
    mois_complet = advance_type == "acompte_salaire" and mois_echu(year, month, date.today())
    if mois_complet:
        available_amount = max(Decimal("0"), reference_net_salary - total_outstanding)
    else:
        available_amount, _ = compute_available_by_advance_type(
            advance_type,  # type: ignore[arg-type]
            daily_salary,
            days_worked,
            total_outstanding,
            reference_net_salary,
            MAX_ADVANCE_DAYS,
        )
    max_advance_from_net = compute_max_advance_from_net(reference_net_salary)
    return {
        "advance_type": advance_type,
        "daily_salary": daily_salary,
        "days_worked": days_worked,
        "outstanding_advances": total_outstanding,
        "available_amount": available_amount,
        "max_advance_days": MAX_ADVANCE_DAYS,
        "reference_net_salary": reference_net_salary,
        "reference_payslip_year": ref.get("reference_payslip_year"),
        "reference_payslip_month": ref.get("reference_payslip_month"),
        "reference_depuis_fiche": bool(ref.get("reference_depuis_fiche")),
        "max_advance_from_net": max_advance_from_net,
        "max_advance_net_ratio": MAX_ADVANCE_NET_RATIO,
        "is_employee_right": is_employee_right(advance_type),  # type: ignore[arg-type]
        "mois_complet": mois_complet,
    }


def list_salary_seizure_deductions_by_payslip(payslip_id: str) -> List[Dict[str, Any]]:
    """Prélèvements appliqués sur un bulletin."""
    r = (
        supabase.table("salary_seizure_deductions")
        .select("*")
        .eq("payslip_id", payslip_id)
        .order("created_at", desc=True)
        .execute()
    )
    return r.data or []


def list_salary_advance_repayments_by_payslip(payslip_id: str) -> List[Dict[str, Any]]:
    """Remboursements d'avances appliqués sur un bulletin."""
    r = (
        supabase.table("salary_advance_repayments")
        .select("*")
        .eq("payslip_id", payslip_id)
        .order("created_at", desc=True)
        .execute()
    )
    return r.data or []


def get_payment_with_advance(payment_id: str) -> Optional[Dict[str, Any]]:
    """Paiement avec jointure advance (id, approved_amount, remaining_amount)."""
    r = (
        supabase.table("salary_advance_payments")
        .select("*, advance:salary_advances(id, approved_amount, remaining_amount, status)")
        .eq("id", payment_id)
        .single()
        .execute()
    )
    return r.data if r.data else None


def get_proof_file_path(payment_id: str) -> Optional[str]:
    """Chemin du fichier preuve pour un paiement."""
    r = (
        supabase.table("salary_advance_payments")
        .select("proof_file_path")
        .eq("id", payment_id)
        .single()
        .execute()
    )
    return r.data.get("proof_file_path") if r.data else None


def _load_company_advances_map(company_id: str) -> Dict[str, Dict[str, Any]]:
    """Index des avances/acomptes par id pour une société."""
    r = (
        supabase.table("salary_advances")
        .select("*")
        .eq("company_id", company_id)
        .execute()
    )
    return {str(a["id"]): a for a in (r.data or []) if a.get("id")}


def _load_employees_map(employee_ids: List[str]) -> Dict[str, str]:
    """Map employee_id -> nom complet."""
    if not employee_ids:
        return {}
    employees_map: Dict[str, str] = {}
    try:
        ids_norm = [str(eid) for eid in employee_ids]
        emp_res = (
            supabase.table("employees")
            .select("id, first_name, last_name")
            .in_("id", ids_norm)
            .execute()
        )
        for emp in emp_res.data or []:
            eid = emp.get("id")
            fn, ln = emp.get("first_name", ""), emp.get("last_name", "")
            full = f"{fn} {ln}".strip()
            if full and eid:
                employees_map[str(eid)] = full
    except Exception as e:
        logger.warning("Erreur récupération noms employés (export acomptes): %s", e)
    return employees_map


def _enrich_advance_event(
    event: Dict[str, Any],
    advance: Dict[str, Any],
    employees_map: Dict[str, str],
) -> Dict[str, Any]:
    """Enrichit une ligne versement ou remboursement pour export."""
    from app.modules.saisies_avances.domain.rules import advance_type_label

    employee_id = advance.get("employee_id")
    advance_type = advance.get("advance_type", "avance_salaire")
    prime_label = advance.get("prime_label")
    accounting_account = advance.get("accounting_account")
    if not accounting_account:
        accounting_account = get_accounting_account(
            advance.get("company_id"), advance_type
        )

    event["employee_id"] = employee_id
    event["employee_name"] = employees_map.get(str(employee_id), "")
    event["advance_type"] = advance_type
    event["advance_type_label"] = advance_type_label(advance_type, prime_label)
    event["accounting_account"] = accounting_account
    event["prime_label"] = prime_label
    event["advance_status"] = advance.get("status")
    return event


def list_advance_payments_by_period(
    company_id: str, period: str
) -> List[Dict[str, Any]]:
    """Versements d'avances/acomptes dont la date de paiement est dans la période."""
    year, month = map(int, period.split("-"))
    last_day = monthrange(year, month)[1]
    period_start = f"{year}-{month:02d}-01"
    period_end = f"{year}-{month:02d}-{last_day:02d}"

    advances_map = _load_company_advances_map(company_id)
    if not advances_map:
        return []

    pay_r = (
        supabase.table("salary_advance_payments")
        .select("*")
        .in_("advance_id", list(advances_map.keys()))
        .gte("payment_date", period_start)
        .lte("payment_date", period_end)
        .order("payment_date")
        .execute()
    )
    payments = pay_r.data or []
    employee_ids = list(
        {
            str(advances_map[str(p["advance_id"])]["employee_id"])
            for p in payments
            if p.get("advance_id")
            and str(p["advance_id"]) in advances_map
            and advances_map[str(p["advance_id"])].get("employee_id")
        }
    )
    employees_map = _load_employees_map(employee_ids)

    result: List[Dict[str, Any]] = []
    for payment in payments:
        advance_id = str(payment.get("advance_id", ""))
        advance = advances_map.get(advance_id)
        if not advance:
            continue
        row = dict(payment)
        row["event_type"] = "versement"
        row["amount_paid"] = float(payment.get("payment_amount", 0) or 0)
        row["amount_repaid"] = 0.0
        row["event_date"] = payment.get("payment_date")
        _enrich_advance_event(row, advance, employees_map)
        result.append(row)
    return result


def get_seizure_accounting_account(
    company_id: str | None, seizure_type: str
) -> str:
    """Résout le compte PCG opposition (427x) pour une saisie."""
    from app.modules.saisies_avances.domain.enums import (
        DEFAULT_SEIZURE_ACCOUNTING_ACCOUNTS,
    )

    config_data: dict | None = None
    if company_id:
        r = (
            supabase.table("payroll_config")
            .select("config_data")
            .eq("config_key", "comptes_saisies")
            .eq("company_id", company_id)
            .eq("is_active", True)
            .limit(1)
            .execute()
        )
        if r.data:
            config_data = r.data[0].get("config_data") or {}
    if not config_data:
        r = (
            supabase.table("payroll_config")
            .select("config_data")
            .eq("config_key", "comptes_saisies")
            .is_("company_id", "null")
            .eq("is_active", True)
            .limit(1)
            .execute()
        )
        if r.data:
            config_data = r.data[0].get("config_data") or {}
    if config_data and seizure_type in config_data:
        return str(config_data[seizure_type])
    return DEFAULT_SEIZURE_ACCOUNTING_ACCOUNTS.get(seizure_type, "427000")


def list_seizure_deductions_by_period(
    company_id: str, period: str
) -> List[Dict[str, Any]]:
    """Prélèvements de saisies appliqués sur les bulletins de la période."""
    from app.modules.saisies_avances.domain.rules import seizure_type_label

    year, month = map(int, period.split("-"))

    seizures_r = (
        supabase.table("salary_seizures")
        .select("*")
        .eq("company_id", company_id)
        .execute()
    )
    seizures_map = {
        str(s["id"]): s for s in (seizures_r.data or []) if s.get("id")
    }
    if not seizures_map:
        return []

    deductions_r = (
        supabase.table("salary_seizure_deductions")
        .select("*")
        .in_("seizure_id", list(seizures_map.keys()))
        .eq("year", year)
        .eq("month", month)
        .order("created_at")
        .execute()
    )
    deductions = deductions_r.data or []

    employee_ids = list(
        {
            str(seizures_map[str(d["seizure_id"])]["employee_id"])
            for d in deductions
            if d.get("seizure_id")
            and str(d["seizure_id"]) in seizures_map
            and seizures_map[str(d["seizure_id"])].get("employee_id")
        }
    )
    employees_map = _load_employees_map(employee_ids)

    result: List[Dict[str, Any]] = []
    for deduction in deductions:
        seizure_id = str(deduction.get("seizure_id", ""))
        seizure = seizures_map.get(seizure_id)
        if not seizure:
            continue
        employee_id = seizure.get("employee_id")
        seizure_type = seizure.get("type", "saisie_arret")
        row = dict(deduction)
        row["employee_id"] = employee_id
        row["employee_name"] = employees_map.get(str(employee_id), "")
        row["seizure_type"] = seizure_type
        row["seizure_type_label"] = seizure_type_label(seizure_type)
        row["creditor_name"] = seizure.get("creditor_name") or ""
        row["seizure_status"] = seizure.get("status")
        row["accounting_account"] = get_seizure_accounting_account(
            company_id, seizure_type
        )
        row["deducted_amount"] = float(deduction.get("deducted_amount", 0) or 0)
        row["seizable_amount"] = float(deduction.get("seizable_amount", 0) or 0)
        row["net_salary"] = float(deduction.get("net_salary", 0) or 0)
        row["period"] = period
        result.append(row)
    return result


def list_advance_repayments_by_period(
    company_id: str, period: str
) -> List[Dict[str, Any]]:
    """Remboursements d'avances/acomptes appliqués sur les bulletins de la période."""
    year, month = map(int, period.split("-"))

    advances_map = _load_company_advances_map(company_id)
    if not advances_map:
        return []

    rep_r = (
        supabase.table("salary_advance_repayments")
        .select("*")
        .in_("advance_id", list(advances_map.keys()))
        .eq("year", year)
        .eq("month", month)
        .execute()
    )
    repayments = rep_r.data or []
    employee_ids = list(
        {
            str(advances_map[str(r["advance_id"])]["employee_id"])
            for r in repayments
            if r.get("advance_id")
            and str(r["advance_id"]) in advances_map
            and advances_map[str(r["advance_id"])].get("employee_id")
        }
    )
    employees_map = _load_employees_map(employee_ids)

    result: List[Dict[str, Any]] = []
    for repayment in repayments:
        advance_id = str(repayment.get("advance_id", ""))
        advance = advances_map.get(advance_id)
        if not advance:
            continue
        row = dict(repayment)
        row["event_type"] = "remboursement"
        row["amount_paid"] = 0.0
        row["amount_repaid"] = float(repayment.get("repayment_amount", 0) or 0)
        row["event_date"] = f"{year}-{month:02d}-01"
        _enrich_advance_event(row, advance, employees_map)
        result.append(row)
    return result
