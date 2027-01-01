from app.core.logging import get_logger

logger = get_logger("modules.exports.infrastructure.export_ecritures_comptables")
# Implémentation locale des écritures comptables OD (ex-services.exports.ecritures_comptables).
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.core.database import supabase
from app.modules.exports.domain.etat_bulletins import MESSAGE_AUCUN_BULLETIN
from app.modules.exports.infrastructure.payslip_accounting_extract import (
    extract_cotisations_from_payslip,
    extract_elements_hors_brut,
    extract_pas_amount,
    merge_monthly_inputs_hors_brut,
    ventiler_reduction_generale,
)
from app.shared.utils.export import format_period, generate_csv, generate_xlsx

DEFAULT_MAPPINGS = {
    "salaire_brut": {
        "rubrique_code": "salaire_brut",
        "rubrique_libelle": "Salaire brut",
        "compte_comptable": "641000",
        "sens": "debit",
        "type_rubrique": "salaire",
        "journal": "OD",
    },
    # Alignés sur les défauts plateforme en base (migration du 05/08/2026) :
    # le net est une rémunération due (421), le PAS une dette envers l'État
    # (442), les parts salariales vont aux organismes (431).
    "net_a_payer": {
        "rubrique_code": "net_a_payer",
        "rubrique_libelle": "Net à payer",
        "compte_comptable": "421000",
        "sens": "credit",
        "type_rubrique": "dette_salarie",
        "journal": "OD",
    },
    "cotisation_salariale": {
        "rubrique_code": "cotisation_salariale",
        "rubrique_libelle": "Cotisations salariales",
        "compte_comptable": "431000",
        "sens": "credit",
        "type_rubrique": "dette_salarie",
        "journal": "OD",
    },
    "cotisation_patronale": {
        "rubrique_code": "cotisation_patronale",
        "rubrique_libelle": "Charges sociales patronales",
        "compte_comptable": "645000",
        "sens": "debit",
        "type_rubrique": "charge_patronale",
        "journal": "OD",
    },
    "pas": {
        "rubrique_code": "pas",
        "rubrique_libelle": "Prélèvement à la source",
        "compte_comptable": "442000",
        "sens": "credit",
        "type_rubrique": "pas",
        "journal": "OD",
    },
}


def get_accounting_mappings(company_id: str) -> Dict[str, Dict[str, Any]]:
    """Plan comptable de la société sur les défauts plateforme.

    Une lecture en échec n'est plus avalée : l'OD sortirait aux comptes par
    défaut, sans le plan de la société, et rien ne le dirait.
    """
    try:
        global_response = (
            supabase.table("accounting_mappings")
            .select("*")
            .is_("company_id", "null")
            .eq("is_active", True)
            .execute()
        )
        company_response = (
            supabase.table("accounting_mappings")
            .select("*")
            .eq("company_id", company_id)
            .eq("is_active", True)
            .execute()
        )
        by_code: Dict[str, Dict[str, Any]] = {
            m["rubrique_code"]: m for m in (global_response.data or [])
        }
        for m in company_response.data or []:
            by_code[m["rubrique_code"]] = m
        return by_code
    except Exception:
        logger.exception("Plan comptable illisible pour la société %s", company_id)
        raise


def compte_du_net_a_payer(company_id: str) -> str:
    """Compte du net à payer de la société (421000 par défaut)."""
    mapping = (
        get_accounting_mappings(company_id).get("net_a_payer")
        or DEFAULT_MAPPINGS["net_a_payer"]
    )
    return str(mapping.get("compte_comptable") or mapping.get("compte_tiers") or "421000")


def get_default_mapping(rubrique_code: str) -> Optional[Dict[str, Any]]:
    return DEFAULT_MAPPINGS.get(rubrique_code)


def comptes_des_prets_de_la_societe(company_id: str) -> Dict[str, str]:
    """Compte propre de chaque prêt de la société (`employee_loans.accounting_account`).

    Lu à l'export, comme le plan comptable : un compte posé après le bulletin
    vaut pour l'OD. Lecture en `*` : avant la migration de la colonne, aucun
    prêt n'a de compte et tous suivent celui de la société.
    """
    from app.core.database import supabase

    try:
        lignes = (
            supabase.table("employee_loans").select("*").eq("company_id", company_id).execute().data
            or []
        )
    except Exception as e:  # noqa: BLE001 — l'OD reste juste, au compte de la société
        logger.warning(f"Comptes des prêts non lus pour l'OD : {e}")
        return {}
    return {
        str(ligne["id"]): str(ligne.get("accounting_account") or "").strip()
        for ligne in lignes
        if ligne.get("id") and str(ligne.get("accounting_account") or "").strip()
    }


def ligne_od_du_bulletin(
    *,
    payslip_id: Any,
    employee: Dict[str, Any],
    payslip_data: Dict[str, Any],
    saisies_du_salarie: List[Dict[str, Any]],
    compte_de_saisie: Callable[[str], str],
    establishment_label: str = "Principal",
    compte_de_pret: Callable[[str], str] = lambda _loan_id: "",
    annee: Optional[int] = None,
) -> Dict[str, Any]:
    """Ce que l'OD lit d'un bulletin : montants, cotisations et éléments hors brut.

    `compte_de_saisie(type)` donne le compte d'opposition d'un type de saisie
    (paramétrage du module Saisies) ; il n'est appelé que s'il y a une saisie.
    `compte_de_pret(id)` donne le compte propre d'un prêt (celui où il a été
    versé, un par prêt) ; vide, le prêt suit le compte de la société.
    `annee` : celle du bulletin, pour le partage de la réduction générale.
    """
    from app.modules.exports.domain.accounting_plan import FAMILLE_PRET, FAMILLE_SAISIE

    brut = float(payslip_data.get("salaire_brut", 0) or 0)
    net_a_payer = float(payslip_data.get("net_a_payer", 0) or 0)
    pas = extract_pas_amount(payslip_data.get("synthese_net", {}))
    cotisations_salariales, cotisations_patronales, cotisations_list, _ = (
        extract_cotisations_from_payslip(payslip_data)
    )
    cotisations_list = ventiler_reduction_generale(cotisations_list, annee=annee)
    elements = merge_monthly_inputs_hors_brut(
        extract_elements_hors_brut(payslip_data), saisies_du_salarie
    )
    for element in elements:
        if (
            element.get("famille") == FAMILLE_SAISIE
            and element.get("type_saisie")
            and not element.get("compte")
        ):
            element["compte"] = compte_de_saisie(str(element["type_saisie"]))
        elif element.get("famille") == FAMILLE_PRET and element.get("loan_id"):
            compte = compte_de_pret(str(element["loan_id"]))
            if compte:
                element["compte"] = compte

    return {
        "payslip_id": payslip_id,
        "employee_id": employee.get("id"),
        "employee_name": f"{employee.get('first_name', '')} {employee.get('last_name', '')}".strip(),
        "establishment_label": establishment_label,
        "brut": brut,
        "net_a_payer": net_a_payer,
        "cotisations_salariales": cotisations_salariales,
        "cotisations_patronales": cotisations_patronales,
        "pas": pas,
        "cotisations_detail": cotisations_list,
        "elements_hors_brut": elements,
        # Repris de l'ancien logiciel : net imprimé, cotisations recalculées.
        "reprise": bool(payslip_data.get("reprise")),
    }


def get_payslip_data_for_od(
    company_id: str,
    period: str,
    employee_ids: Optional[List[str]] = None,
    od_type: str = "od_salaires",
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    year, month = map(int, period.split("-"))

    query = (
        supabase.table("payslips")
        .select(
            """
        id,
        employee_id,
        month,
        year,
        payslip_data,
        contract_period_id,
        employees!inner(
            id,
            first_name,
            last_name,
            company_id,
            companies(company_name)
        )
        """
        )
        .eq("company_id", company_id)
        .eq("year", year)
        .eq("month", month)
    )

    if employee_ids:
        query = query.in_("employee_id", employee_ids)

    response = query.execute()
    payslips = response.data or []

    # Certaines saisies non soumises entrent dans le net à payer sans être
    # recopiées dans payslip_data (indemnité d'activité partielle). Rangées par
    # bulletin : un mois à deux contrats en a deux, chacun ses saisies (D3).
    saisies_par_salarie: Dict[tuple, List[Dict[str, Any]]] = {}
    try:
        saisies_r = (
            supabase.table("monthly_inputs")
            .select("employee_id, name, amount, is_socially_taxed, contract_period_id")
            .eq("company_id", company_id)
            .eq("year", year)
            .eq("month", month)
            .eq("is_socially_taxed", False)
            .execute()
        )
        for saisie in saisies_r.data or []:
            saisies_par_salarie.setdefault(
                (str(saisie.get("employee_id") or ""), saisie.get("contract_period_id")), []
            ).append(saisie)
    except Exception as e:
        logger.warning(f"Saisies mensuelles non lues pour l'OD : {e}")

    totals = {
        "total_brut": 0.0,
        "total_net_a_payer": 0.0,
        "total_cotisations_salariales": 0.0,
        "total_cotisations_patronales": 0.0,
        "total_pas": 0.0,
        "employees_count": 0,
    }
    payslip_list = []
    salaries_vus: set[str] = set()

    comptes_de_saisie: Dict[str, str] = {}

    def compte_de_saisie(type_saisie: str) -> str:
        if type_saisie not in comptes_de_saisie:
            from app.modules.saisies_avances.infrastructure.queries import (
                get_seizure_accounting_account,
            )

            comptes_de_saisie[type_saisie] = get_seizure_accounting_account(
                company_id, type_saisie
            )
        return comptes_de_saisie[type_saisie]

    comptes_des_prets: Dict[str, str] | None = None

    def compte_de_pret(loan_id: str) -> str:
        nonlocal comptes_des_prets
        if comptes_des_prets is None:
            comptes_des_prets = comptes_des_prets_de_la_societe(company_id)
        return comptes_des_prets.get(loan_id, "")

    for payslip in payslips:
        employee = payslip.get("employees", {})
        payslip_data = payslip.get("payslip_data", {})

        if not isinstance(payslip_data, dict):
            continue

        company_info = employee.get("companies") or {}
        if isinstance(company_info, list) and company_info:
            company_info = company_info[0]
        establishment_label = (
            company_info.get("company_name")
            or company_info.get("name")
            or "Principal"
        )

        ligne = ligne_od_du_bulletin(
            payslip_id=payslip["id"],
            employee=employee,
            payslip_data=payslip_data,
            saisies_du_salarie=saisies_par_salarie.get(
                (str(employee.get("id") or ""), payslip.get("contract_period_id")), []
            ),
            compte_de_saisie=compte_de_saisie,
            establishment_label=establishment_label,
            compte_de_pret=compte_de_pret,
            annee=year,
        )
        payslip_list.append(ligne)
        totals["total_brut"] += ligne["brut"]
        totals["total_net_a_payer"] += ligne["net_a_payer"]
        totals["total_cotisations_salariales"] += ligne["cotisations_salariales"]
        totals["total_cotisations_patronales"] += ligne["cotisations_patronales"]
        totals["total_pas"] += ligne["pas"]
        # Des salariés, pas des bulletins (deux contrats le même mois : un salarié).
        salaries_vus.add(str(employee.get("id") or payslip.get("employee_id") or ""))
        totals["employees_count"] = len(salaries_vus)

    return payslip_list, totals


def generate_od_salaires(
    company_id: str,
    period: str,
    employee_ids: Optional[List[str]] = None,
    date_ecriture: Optional[str] = None,
    regroupement: str = "global",
) -> Tuple[List[Dict[str, Any]], Dict[str, float], Dict[str, Any]]:
    from app.modules.exports.infrastructure.payroll_ledger import (
        build_payroll_ledger,
        ledger_to_od_export_rows,
    )

    ecritures, od_totals, mappings = build_payroll_ledger(
        company_id,
        period,
        employee_ids,
        date_ecriture,
        regroupement=regroupement,  # type: ignore[arg-type]
        scope="salaires",
    )
    return ledger_to_od_export_rows(ecritures), od_totals, mappings


def generate_od_charges_sociales(
    company_id: str,
    period: str,
    employee_ids: Optional[List[str]] = None,
    date_ecriture: Optional[str] = None,
    regroupement: str = "global",
) -> Tuple[List[Dict[str, Any]], Dict[str, float], Dict[str, Any]]:
    from app.modules.exports.infrastructure.payroll_ledger import (
        build_payroll_ledger,
        ledger_to_od_export_rows,
    )

    ecritures, od_totals, mappings = build_payroll_ledger(
        company_id,
        period,
        employee_ids,
        date_ecriture,
        regroupement=regroupement,  # type: ignore[arg-type]
        scope="charges_sociales",
    )
    return ledger_to_od_export_rows(ecritures), od_totals, mappings


def generate_od_pas(
    company_id: str,
    period: str,
    employee_ids: Optional[List[str]] = None,
    date_ecriture: Optional[str] = None,
    regroupement: str = "global",
) -> Tuple[List[Dict[str, Any]], Dict[str, float], Dict[str, Any]]:
    from app.modules.exports.infrastructure.payroll_ledger import (
        build_payroll_ledger,
        ledger_to_od_export_rows,
    )

    ecritures, od_totals, mappings = build_payroll_ledger(
        company_id,
        period,
        employee_ids,
        date_ecriture,
        regroupement=regroupement,  # type: ignore[arg-type]
        scope="pas",
    )
    return ledger_to_od_export_rows(ecritures), od_totals, mappings


def generate_od_globale(
    company_id: str,
    period: str,
    employee_ids: Optional[List[str]] = None,
    date_ecriture: Optional[str] = None,
    regroupement: str = "global",
    refuser_si_desequilibre: bool = True,
) -> Tuple[List[Dict[str, Any]], Dict[str, float], Dict[str, Any]]:
    """OD complète unifiée via le registre paie (sans double comptabilisation).

    La génération refuse un déséquilibre (`LedgerImbalanceError`) ; l'aperçu le
    demande sans refus pour le lister en anomalies, comme les OD partielles.
    """
    from app.modules.exports.infrastructure.payroll_ledger import (
        assert_ledger_balanced,
        build_payroll_ledger,
        ledger_to_od_export_rows,
    )

    ecritures, od_totals, mappings = build_payroll_ledger(
        company_id,
        period,
        employee_ids,
        date_ecriture,
        regroupement=regroupement,  # type: ignore[arg-type]
        scope="full",
    )
    # Les scopes partiels (salaires, charges, PAS) ne s'équilibrent pas seuls :
    # seule l'OD complète doit l'être.
    if refuser_si_desequilibre:
        assert_ledger_balanced(od_totals)
    return ledger_to_od_export_rows(ecritures), od_totals, mappings


def preview_od(
    company_id: str,
    period: str,
    od_type: str,
    employee_ids: Optional[List[str]] = None,
    date_ecriture: Optional[str] = None,
    regroupement: str = "global",
) -> Dict[str, Any]:
    anomalies = []
    warnings = []

    if od_type == "od_salaires":
        ecritures, od_totals, mappings = generate_od_salaires(
            company_id, period, employee_ids, date_ecriture, regroupement
        )
    elif od_type == "od_charges_sociales":
        ecritures, od_totals, mappings = generate_od_charges_sociales(
            company_id, period, employee_ids, date_ecriture, regroupement
        )
    elif od_type == "od_pas":
        ecritures, od_totals, mappings = generate_od_pas(
            company_id, period, employee_ids, date_ecriture, regroupement
        )
    elif od_type == "od_globale":
        ecritures, od_totals, mappings = generate_od_globale(
            company_id,
            period,
            employee_ids,
            date_ecriture,
            regroupement,
            refuser_si_desequilibre=False,
        )
    else:
        return {
            "anomalies": [
                {
                    "type": "error",
                    "message": f"Type d'OD non supporté: {od_type}",
                    "severity": "blocking",
                }
            ],
            "can_generate": False,
        }

    if not od_totals["equilibre"]:
        anomalies.append(
            {
                "type": "error",
                "message": f"OD non équilibrée: écart de {od_totals['ecart']:.2f}€",
                "severity": "blocking",
            }
        )
        # Ce qui la déséquilibre : bulletin à reprendre ou compte à paramétrer.
        for anomalie in od_totals.get("anomalies") or []:
            anomalies.append(
                {
                    "type": "error",
                    "message": f"{anomalie.get('label', '')} : {anomalie.get('detail', '')}",
                    "severity": "blocking",
                }
            )
    if len(ecritures) == 0:
        anomalies.append(
            {
                "type": "error",
                "message": "Aucune écriture à générer",
                "severity": "blocking",
            }
        )
    if not mappings:
        warnings.append(
            "Utilisation des mappings par défaut. Configurez vos mappings comptables pour personnaliser."
        )

    _, payslip_totals = get_payslip_data_for_od(
        company_id, period, employee_ids, od_type
    )
    employees_count = int(payslip_totals.get("employees_count") or 0)
    if employees_count == 0:
        anomalies.append(
            {
                "type": "error",
                "message": MESSAGE_AUCUN_BULLETIN,
                "severity": "blocking",
            }
        )

    return {
        "nombre_lignes": len(ecritures),
        "total_debit": od_totals["total_debit"],
        "total_credit": od_totals["total_credit"],
        "equilibre": od_totals["equilibre"],
        "ecart": od_totals["ecart"],
        "balance_debug": od_totals.get("balance_debug"),
        "employees_count": employees_count,
        "totals": payslip_totals,
        "anomalies": anomalies,
        "warnings": warnings,
        "can_generate": len([a for a in anomalies if a.get("severity") == "blocking"])
        == 0,
        "mapping_utilise": mappings,
    }


def generate_od_export_file(
    ecritures: List[Dict[str, Any]],
    od_type: str,
    period: str,
    format: str = "csv",
) -> bytes:
    headers = [
        "Date écriture",
        "Journal",
        "Compte comptable",
        "Libellé",
        "Débit",
        "Crédit",
        "Analytique",
        "Référence export",
        "Période de paie",
    ]
    data = [
        {
            "Date écriture": e["date_ecriture"],
            "Journal": e["journal"],
            "Compte comptable": e["compte_comptable"],
            "Libellé": e["libelle"],
            "Débit": e["debit"],
            "Crédit": e["credit"],
            "Analytique": e.get("analytique", ""),
            "Référence export": e.get("reference_export", ""),
            "Période de paie": e["periode_paie"],
        }
        for e in ecritures
    ]
    type_labels = {
        "od_salaires": "OD Salaires",
        "od_charges_sociales": "OD Charges sociales",
        "od_pas": "OD PAS",
        "od_globale": "OD Globale de paie",
    }
    sheet_name = type_labels.get(od_type, "OD") + f" {format_period(period)}"
    if format == "xlsx":
        return generate_xlsx(data, headers, sheet_name)
    return generate_csv(data, headers)
